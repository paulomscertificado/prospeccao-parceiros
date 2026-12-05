"""Manutenção programada do servidor (28/11/2026, pedido da Maria: "crie uma agenda de manutenções programada, dentro
do servidor, para sempre estar fazendo"): servidor/ms_manutencao.py testado com um servidor de mentira (nada roda no
Linux de verdade) e os avisos que leem a situação dela (app/alertas.py)."""

import importlib.util
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import alertas
from app.banco import gravar_config, sessao

RAIZ = Path(__file__).resolve().parent.parent
SERVIDOR = RAIZ / "servidor"
MOMENTO = datetime(2026, 11, 29, 3, 0, 0)


@pytest.fixture()
def manut(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("ms_manutencao", SERVIDOR / "ms_manutencao.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    monkeypatch.setattr(modulo, "PASTA", tmp_path)
    monkeypatch.setattr(modulo, "SITUACAO", tmp_path / "ultima.json")
    monkeypatch.setattr(modulo, "ENSAIO", tmp_path / "ensaio.json")
    monkeypatch.setattr(modulo, "MARCA_REINICIO", tmp_path / "depois_do_reinicio")
    monkeypatch.setattr(modulo, "REGISTRO", tmp_path / "ms-manutencao.log")
    return modulo


class ServidorDeMentira:
    """Finge o Linux: serviços, apt, needrestart, reinício e endereços."""

    def __init__(self, modulo):
        self.relogio = MOMENTO
        self.ligado_seg = 10 ** 6
        nomes = (list(modulo.SERVICOS) + modulo.AGENDAMENTOS + [f"{s}.service" for s, _ in modulo.COPIAS])
        self.unidades = {n: {"existe": True, "ativo": True, "habilitado": True} for n in nomes}
        self.nao_voltam: set[str] = set()
        self.falhas_: list[str] = []
        self.codigo_das_copias: dict[str, int] = {}
        self.apt_respostas: dict[tuple, tuple[int, str]] = {}
        self.comandos: list[tuple] = []
        self.pedido = None
        self.saida_needrestart = "NEEDRESTART-VER: 3.11\nNEEDRESTART-KCUR: 7.0.0-44-generic\nNEEDRESTART-KSTA: 1\n"
        self.ocupado_ate = None
        self.reiniciou = False
        self.reiniciados: list[str] = []
        self.erros_de_endereco: dict[str, str] = {}
        self.cadeado = 80
        self.disco_ = (8, 88.0)
        self.idade_das_copias = timedelta(hours=2)
        self.idade_copias_fora: timedelta | None = timedelta(hours=20)  # None = falta a marca copias_fora.ok
        self.relogio_falhando = False  # o registro do relógio tem rodada boa nos últimos 10 minutos
        self.kernel_ = "7.0.0-44-generic"
        self.dpkg_metade = False

    def agora(self):
        return self.relogio

    def dormir(self, segundos):
        self.relogio += timedelta(seconds=segundos)

    def kernel(self):
        return self.kernel_

    def segundos_ligado(self):
        return self.ligado_seg

    def ligado_desde(self):
        return self.relogio - timedelta(seconds=self.ligado_seg)

    def existe(self, unidade):
        return self.unidades.get(unidade, {}).get("existe", False)

    def ativo(self, unidade):
        return self.unidades.get(unidade, {}).get("ativo", False)

    def habilitado(self, unidade):
        return self.unidades.get(unidade, {}).get("habilitado", False)

    def relogio_sem_rodada_boa(self):
        return self.relogio_falhando

    def reiniciar_servico(self, unidade):
        self.reiniciados.append(unidade)
        voltou = unidade not in self.nao_voltam
        self.unidades[unidade]["ativo"] = voltou
        return voltou

    ligar_agendamento = reiniciar_servico

    def falhas(self):
        return list(self.falhas_)

    def copia(self, servico):
        self.comandos.append(("copia", servico))
        return self.codigo_das_copias.get(servico, 0), ""

    def apt(self, *argumentos, tempo=0):
        self.comandos.append(("apt",) + argumentos)
        return self.apt_respostas.get(argumentos, (0, ""))

    def dpkg_pela_metade(self):
        return self.dpkg_metade

    def dpkg_terminar(self):
        self.comandos.append(("dpkg_terminar",))

    def limpar_registros(self):
        self.comandos.append(("registros",))

    def needrestart(self):
        return self.saida_needrestart

    def reinicio_pedido(self):
        return self.pedido

    def ocupado(self):
        if self.ocupado_ate and self.relogio < self.ocupado_ate:
            return "alguém está conectado no servidor (SSH)"
        return ""

    def reiniciar(self):
        self.reiniciou = True

    def dominio(self):
        return "sistema.exemplo.com.br"

    def endereco(self, url):
        return self.erros_de_endereco.get(url, "")

    def cadeado_dias(self, dominio):
        return self.cadeado

    def disco(self):
        return self.disco_

    def pasta_existe(self, pasta):
        return True

    def copia_mais_nova(self, pasta, padrao):
        return self.relogio - self.idade_das_copias

    def copias_fora(self):
        return None if self.idade_copias_fora is None else self.relogio - self.idade_copias_fora


def _simulacao_de_atualizacao(*pacotes):
    return "\n".join(f"Inst {p} [1.0] (1.1 Ubuntu:26.04/resolute-updates [amd64])" for p in pacotes)


def _situacao(manut) -> dict:
    return json.loads(manut.SITUACAO.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- Leitura das saídas

def test_le_as_saidas_do_apt_e_do_needrestart(manut):
    nr = manut.ler_needrestart("NEEDRESTART-VER: 3.11\nNEEDRESTART-KCUR: 7.0.0-44-generic\n"
                               "NEEDRESTART-KEXP: 7.0.0-45-generic\nNEEDRESTART-KSTA: 3\n"
                               "NEEDRESTART-SVC: caddy.service\nNEEDRESTART-SVC: prospeccao.service\n")
    assert nr["KSTA"] == "3" and nr["servicos"] == ["caddy.service", "prospeccao.service"]
    motivos = manut.motivos_para_reiniciar(["linux-image-7.0.0-45-generic"], nr)
    assert len(motivos) == 3 and "7.0.0-45-generic" in motivos[1] and "caddy.service" in motivos[2]
    assert manut.motivos_para_reiniciar(None, manut.ler_needrestart("NEEDRESTART-KSTA: 1\n")) == []
    assert manut.motivos_para_reiniciar([], {}) == ["o sistema operacional pediu"]

    assert manut.pacotes_da_simulacao(_simulacao_de_atualizacao("libpq5", "sqlite3") + "\nConf libpq5 (1.1)") == [
        "libpq5", "sqlite3"]
    assert manut.pacotes_da_simulacao("Purg linux-image-7.0.0-38-generic [7.0.0-38.38]\nRemv x [1]",
                                      ("Purg", "Remv")) == ["linux-image-7.0.0-38-generic", "x"]
    assert manut.contagem_do_apt("13 upgraded, 1 newly installed, 0 to remove and 2 not upgraded.") == {
        "atualizados": 13, "novos": 1, "removidos": 0, "segurados": 2}
    assert manut.contagem_do_apt("nada") == {}

    antigos = ["linux-image-7.0.0-38-generic", "linux-modules-7.0.0-38-generic", "linux-headers-7.0.0-38"]
    assert manut.so_kernels_antigos(antigos, "7.0.0-44-generic")
    assert not manut.so_kernels_antigos(["linux-image-7.0.0-44-generic"], "7.0.0-44-generic")  # nunca o em uso
    assert not manut.so_kernels_antigos(antigos + ["python3-foo"], "7.0.0-44-generic")
    assert not manut.so_kernels_antigos(["linux-image-virtual"], "7.0.0-44-generic")
    assert not manut.so_kernels_antigos([], "7.0.0-44-generic")

    assert manut.ler_dominio("SECRET_KEY=abc\nURL_PUBLICA=https://sistema.exemplo.com.br\n") == "sistema.exemplo.com.br"
    assert manut.ler_dominio("URL_PUBLICA='https://outro.com.br/'") == "outro.com.br"
    assert manut.ler_dominio("") == manut.DOMINIO_PADRAO


def test_reinicio_nao_espera_pelo_unattended_upgrade_shutdown_que_roda_sempre(manut):
    """O unattended-upgrade-shutdown fica rodando o tempo todo: se ele contasse como "atualizando", o servidor nunca
    reiniciaria. A atualização de verdade (/usr/bin/unattended-upgrade) conta."""
    sempre = "/usr/bin/python3 /usr/share/unattended-upgrades/unattended-upgrade-shutdown --wait-for-signal"
    assert not any(re.search(p, sempre) for p in manut.PUBLICANDO)
    assert any(re.search(p, "/usr/bin/python3 /usr/bin/unattended-upgrade") for p in manut.PUBLICANDO)
    assert any(re.search(p, "bash /opt/prospeccao/servidor/instalar_sistema.sh sistema.x") for p in manut.PUBLICANDO)


# ---------------------------------------------------------------- Manutenção semanal

def test_semanal_sem_reinicio_faz_copias_antes_e_confere_na_hora(manut):
    srv = ServidorDeMentira(manut)
    srv.apt_respostas[("-s", "upgrade", "--with-new-pkgs")] = (0, _simulacao_de_atualizacao("libpq5", "sqlite3"))
    srv.apt_respostas[("-y", "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold",
                       "upgrade", "--with-new-pkgs")] = (0, "2 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.")
    registro = manut.semanal(srv)
    assert not srv.reiniciou
    assert [c[1] for c in srv.comandos[:3]] == ["prospeccao-copia", "whatsapp-leads-copia", "assinador-licencas-copia"]
    assert srv.comandos[3] == ("apt", "update")  # as cópias vêm antes de qualquer atualização
    assert registro["situacao"] == "ok" and registro["atualizacoes"]["atualizados"] == 2
    assert registro["atualizacoes"]["pacotes"] == ["libpq5", "sqlite3"]
    assert ("apt", "clean") in srv.comandos and ("registros",) in srv.comandos
    dados = _situacao(manut)
    assert dados["semanal"]["situacao"] == "ok" and dados["conferencia"]["motivo"] == "semanal"
    assert dados["conferencia"]["problemas"] == [] and dados["historico"][-1]["atualizados"] == 2
    assert "Manutenção semanal terminada: ok" in manut.REGISTRO.read_text(encoding="utf-8")


def test_semanal_sem_atualizacao_nao_roda_o_upgrade(manut):
    srv = ServidorDeMentira(manut)
    manut.semanal(srv)
    assert not [c for c in srv.comandos if "-y" in c and "upgrade" in c]


def test_semanal_reinicia_quando_precisa_e_a_conferencia_do_boot_termina_o_registro(manut):
    srv = ServidorDeMentira(manut)
    srv.pedido = ["linux-image-7.0.0-45-generic"]
    registro = manut.semanal(srv)
    assert srv.reiniciou and registro["situacao"] == "reiniciando"
    assert manut.MARCA_REINICIO.read_text(encoding="utf-8") == registro["inicio"]
    assert _situacao(manut)["semanal"]["situacao"] == "reiniciando"
    # o servidor ligou de novo: 3 minutos depois a conferência do boot termina a manutenção
    srv.relogio += timedelta(minutes=4)
    srv.ligado_seg, srv.pedido, srv.kernel_ = 180, None, "7.0.0-45-generic"
    conferencia = manut.depois_de_ligar(srv, consertar=True, motivo_padrao="diaria")
    assert conferencia["motivo"] == "depois_do_reinicio" and conferencia["problemas"] == []
    dados = _situacao(manut)
    assert dados["semanal"]["situacao"] == "ok" and dados["semanal"]["kernel_depois"] == "7.0.0-45-generic"
    assert dados["historico"][-1]["reiniciou"] is True and not manut.MARCA_REINICIO.exists()


def test_semanal_nao_reinicia_com_alguem_publicando_e_fica_para_o_proximo_domingo(manut):
    srv = ServidorDeMentira(manut)
    srv.pedido = []
    srv.ocupado_ate = MOMENTO + timedelta(hours=2)
    registro = manut.semanal(srv)
    assert not srv.reiniciou and "alguém está conectado" in registro["reinicio"]["adiado"]
    assert registro["situacao"] == "ok"  # adiar não é problema: o aviso fica no registro
    assert any("próximo domingo" in a for a in registro["avisos"])
    assert srv.relogio - MOMENTO >= manut.ESPERA_OCUPADO  # esperou os 30 minutos


def test_semanal_espera_quem_esta_conectado_e_reinicia_quando_libera(manut):
    srv = ServidorDeMentira(manut)
    srv.pedido = []
    srv.ocupado_ate = MOMENTO + timedelta(minutes=10)
    manut.semanal(srv)
    assert srv.reiniciou


def test_limpeza_so_tira_kernels_antigos(manut):
    srv = ServidorDeMentira(manut)
    srv.apt_respostas[("-s", "autoremove", "--purge")] = (0, "Purg linux-image-7.0.0-38-generic [7.0.0-38.38]")
    registro = manut.semanal(srv)
    assert ("apt", "-y", "autoremove", "--purge") in srv.comandos
    assert registro["limpeza"]["kernels_antigos"] == ["linux-image-7.0.0-38-generic"]

    srv = ServidorDeMentira(manut)
    srv.apt_respostas[("-s", "autoremove", "--purge")] = (0, "Remv python3-foo [1.0]")
    registro = manut.semanal(srv)
    assert ("apt", "-y", "autoremove", "--purge") not in srv.comandos
    assert any("python3-foo" in a for a in registro["avisos"])


def test_passo_que_nao_termina_vira_problema_da_semanal(manut):
    srv = ServidorDeMentira(manut)
    srv.codigo_das_copias["prospeccao-copia"] = 1
    srv.apt_respostas[("update",)] = (100, "E: Some index files failed to download")
    srv.dpkg_metade = True
    registro = manut.semanal(srv)
    assert registro["situacao"] == "com_problemas"
    assert any("cópia de segurança da Prospecção" in p for p in registro["problemas"])
    assert any("lista de atualizações (erro 100)" in p for p in registro["problemas"])
    assert ("dpkg_terminar",) in srv.comandos and any("pela metade" in p for p in registro["problemas"])


# ---------------------------------------------------------------- Conferência

def test_conferencia_conserta_o_que_pode_e_respeita_o_desligado_de_proposito(manut):
    srv = ServidorDeMentira(manut)
    srv.unidades["prospeccao"]["ativo"] = False                        # parado: reinicia e volta
    srv.unidades["caddy"]["ativo"] = False                             # parado: reinicia e não volta
    srv.nao_voltam.add("caddy")
    srv.unidades["whatsapp-leads"].update(ativo=False, habilitado=False)  # desligado de propósito: fica
    srv.unidades["prospeccao-copia.timer"]["ativo"] = False            # agendamento parado: liga de novo
    srv.unidades["apt-daily.timer"].update(ativo=False, habilitado=False)
    srv.falhas_ = ["prospeccao-relogio.service", "assinador-licencas-copia.service"]
    srv.erros_de_endereco["https://sistema.exemplo.com.br/api/saude"] = "erro 502"
    srv.cadeado, srv.disco_, srv.idade_das_copias = 5, (91, 7.5), timedelta(hours=40)
    conferencia = manut.conferir(srv, consertar=True, motivo="diaria")
    assert srv.reiniciados == ["prospeccao", "caddy", "prospeccao-copia.timer"]
    assert any("sistema (site) estava parado e voltou" in c for c in conferencia["consertado"])
    assert any("prospeccao-copia.timer" in c for c in conferencia["consertado"])
    texto = "\n".join(conferencia["problemas"])
    assert "Caddy" in texto and "não voltou" in texto
    assert "serviço do WhatsApp Leads" not in texto and any("de propósito" in a for a in conferencia["avisos"])
    assert "assinador-licencas-copia.service terminou com erro" in texto
    assert "prospeccao-relogio" not in texto  # roda a cada minuto: a falha some sozinha
    assert "/api/saude não abre (erro 502)" in texto and "vence em 5 dia(s)" in texto and "91% cheio" in texto
    assert texto.count("não é feita desde") == 3


def test_conferencia_sem_consertar_so_olha(manut):
    srv = ServidorDeMentira(manut)
    srv.unidades["prospeccao"]["ativo"] = False
    conferencia = manut.conferir(srv, consertar=False)
    assert srv.reiniciados == [] and any("sistema (site) está parado." in p for p in conferencia["problemas"])


def test_conferencia_espera_os_servicos_subirem_depois_de_ligar(manut):
    srv = ServidorDeMentira(manut)
    srv.ligado_seg = 30
    manut.conferir(srv)
    assert srv.relogio - MOMENTO == timedelta(seconds=manut.ESPERA_SERVICOS_SEG - 30)


def test_servidor_que_ligou_fora_da_manutencao_e_conferido_como_tal(manut):
    srv = ServidorDeMentira(manut)
    srv.ligado_seg = 200
    assert manut.depois_de_ligar(srv, consertar=True, motivo_padrao="diaria")["motivo"] == "ligou"
    srv.ligado_seg = 10 ** 6
    assert manut.depois_de_ligar(srv, consertar=True, motivo_padrao="diaria")["motivo"] == "diaria"
    assert _situacao(manut)["conferencia"]["motivo"] == "diaria" and "semanal" not in _situacao(manut)


def test_ensaio_nao_muda_nada(manut):
    srv = ServidorDeMentira(manut)
    srv.pedido = ["linux-image-7.0.0-45-generic"]
    srv.ocupado_ate = MOMENTO + timedelta(hours=1)
    srv.unidades["prospeccao"]["ativo"] = False
    srv.apt_respostas[("-s", "upgrade", "--with-new-pkgs")] = (0, _simulacao_de_atualizacao("libpq5"))
    srv.apt_respostas[("-s", "autoremove", "--purge")] = (0, "Purg linux-image-7.0.0-38-generic [7.0.0-38.38]")
    resultado = manut.ensaio(srv)
    assert not srv.reiniciou and srv.reiniciados == []
    assert all(c[0] == "apt" and c[1] == "-s" for c in srv.comandos)  # só simulações
    assert resultado["atualizaria"] == ["libpq5"] and resultado["limparia"] == ["linux-image-7.0.0-38-generic"]
    assert resultado["reiniciaria_por"] and resultado["ocupado_agora"]
    texto = manut.texto_do_ensaio(resultado)
    assert "nada foi mudado" in texto and "Reiniciaria: sim" in texto and "agora esperaria" in texto
    assert not manut.SITUACAO.exists()


def test_situacao_em_texto_para_quem_olha_no_servidor(manut):
    srv = ServidorDeMentira(manut)
    srv.codigo_das_copias["whatsapp-leads-copia"] = 2
    manut.semanal(srv)
    texto = manut.texto_da_situacao(_situacao(manut))
    assert "Última semanal: 29/11/2026 03:00 -> com_problemas" in texto and "WhatsApp Leads" in texto
    assert "Última conferência" in texto and "cadeado vence em 80 dia(s)" in texto
    assert "Nenhuma semanal ainda" in manut.texto_da_situacao({"instalada_em": "2026-11-28T10:00:00"})


# ---------------------------------------------------------------- Agenda no servidor

def test_agenda_e_instalacao_no_servidor():
    semanal = (SERVIDOR / "ms-manutencao.timer").read_text(encoding="utf-8")
    assert "OnCalendar=Sun *-*-* 03:00:00" in semanal and "Persistent=false" in semanal
    conferir = (SERVIDOR / "ms-manutencao-conferir.timer").read_text(encoding="utf-8")
    assert "OnBootSec=3min" in conferir and "OnCalendar=*-*-* 07:15:00" in conferir
    assert "ms_manutencao.py semanal" in (SERVIDOR / "ms-manutencao.service").read_text(encoding="utf-8")
    assert "ms_manutencao.py conferir --consertar" in (SERVIDOR / "ms-manutencao-conferir.service").read_text(
        encoding="utf-8")
    instalar = (SERVIDOR / "instalar_sistema.sh").read_text(encoding="utf-8")
    for unidade in ("ms-manutencao.service", "ms-manutencao.timer", "ms-manutencao-conferir.service",
                    "ms-manutencao-conferir.timer"):
        assert unidade in instalar
    assert "/usr/local/sbin/ms_manutencao.py instalar" in instalar and "/etc/logrotate.d/ms-manutencao" in instalar
    assert re.search(r"systemctl enable [^\n]*\\\n\s+ms-manutencao\.timer ms-manutencao-conferir\.timer", instalar)
    assert "sed 's/\\r$//' $S/ms_manutencao.py" in instalar  # o .py sai do Windows com \r: tirado ao instalar


# ---------------------------------------------------------------- Avisos (app/alertas.py)

def _gravar(caminho: Path, dados: dict) -> None:
    caminho.write_text(json.dumps(dados), encoding="utf-8")


def _tudo_certo(agora_: datetime) -> dict:
    return {"versao": 1, "instalada_em": (agora_ - timedelta(days=30)).isoformat(),
            "semanal": {"inicio": (agora_ - timedelta(days=2)).isoformat(),
                        "fim": (agora_ - timedelta(days=2) + timedelta(minutes=3)).isoformat(),
                        "situacao": "ok", "problemas": []},
            "conferencia": {"quando": (agora_ - timedelta(hours=3)).isoformat(), "motivo": "diaria", "problemas": [],
                            "consertado": []}}


@pytest.fixture()
def arquivo(tmp_path, monkeypatch):
    caminho = tmp_path / "ultima.json"
    monkeypatch.setattr(alertas.config, "MANUTENCAO_SITUACAO", str(caminho))
    return caminho


def test_sem_arquivo_so_avisa_no_servidor(arquivo, monkeypatch):
    agora_ = datetime(2026, 11, 30, 9, 0)
    assert alertas._problemas_da_manutencao(agora_) == {}  # no computador (testes, cópia local) não existe
    monkeypatch.setattr(alertas.config, "PRODUCAO", True)
    assert "não está instalada" in alertas._problemas_da_manutencao(agora_)["manutencao:instalacao"]["texto"]
    arquivo.write_text("{quebrado", encoding="utf-8")
    monkeypatch.setattr(alertas.config, "PRODUCAO", False)
    assert "Não consegui ler" in alertas._problemas_da_manutencao(agora_)["manutencao:instalacao"]["texto"]


def test_tudo_certo_nao_avisa(arquivo):
    agora_ = datetime(2026, 11, 30, 9, 0)
    _gravar(arquivo, _tudo_certo(agora_))
    assert alertas._problemas_da_manutencao(agora_) == {}


def test_agenda_parada_avisa(arquivo):
    agora_ = datetime(2026, 12, 10, 9, 0)
    dados = _tudo_certo(agora_)
    dados["semanal"]["inicio"] = (agora_ - timedelta(days=9)).isoformat()
    dados["conferencia"]["quando"] = (agora_ - timedelta(days=3)).isoformat()
    _gravar(arquivo, dados)
    texto = alertas._problemas_da_manutencao(agora_)["manutencao:parada"]["texto"]
    assert "manutenção de domingo (03:00) não roda desde 01/12" in texto and "conferência diária (07:15)" in texto
    # recém-instalada: conta da instalação, sem avisar antes do primeiro domingo
    _gravar(arquivo, {"versao": 1, "instalada_em": (agora_ - timedelta(hours=5)).isoformat()})
    assert alertas._problemas_da_manutencao(agora_) == {}


def test_manutencao_presa_avisa(arquivo):
    agora_ = datetime(2026, 11, 29, 8, 0)
    dados = _tudo_certo(agora_)
    dados["semanal"] = {"inicio": (agora_ - timedelta(hours=5)).isoformat(), "situacao": "reiniciando", "problemas": []}
    _gravar(arquivo, dados)
    assert "a conferência de depois do reinício não rodou" in alertas._problemas_da_manutencao(agora_)[
        "manutencao:presa"]["texto"]
    dados["semanal"]["inicio"] = (agora_ - timedelta(hours=1)).isoformat()  # ainda dentro das 3 horas
    _gravar(arquivo, dados)
    assert "manutencao:presa" not in alertas._problemas_da_manutencao(agora_)


def test_conferencia_com_problema_avisa_enquanto_vale(arquivo):
    agora_ = datetime(2026, 11, 30, 9, 0)
    dados = _tudo_certo(agora_)
    dados["conferencia"].update(problemas=["O disco está 91% cheio (sobram 7.5 GB)."],
                                consertado=["O serviço do sistema (site) estava parado e voltou depois de reiniciado."])
    _gravar(arquivo, dados)
    problema = alertas._problemas_da_manutencao(agora_)["manutencao:servidor"]
    assert "91% cheio" in problema["texto"] and "Já resolvido sozinho" in problema["texto"]
    assert "conferência diária" in problema["texto"] and problema["link"] == alertas.LINK_MANUTENCAO


@pytest.fixture()
def caixa(monkeypatch):
    from app.integracoes import email_smtp

    enviados = []
    monkeypatch.setattr(alertas.config, "ALERTAS_LIGADOS", True)
    monkeypatch.setattr(email_smtp, "configurado", lambda: True)
    monkeypatch.setattr(email_smtp, "enviar", lambda para, assunto, corpo, **_: enviados.append((para, assunto, corpo)))
    with sessao() as db:
        gravar_config(db, alertas.ESTADO, {})
    yield enviados
    with sessao() as db:
        gravar_config(db, alertas.ESTADO, {})


def test_passo_da_semanal_avisa_uma_vez_sem_lembrete_nem_resolvido(cliente, caixa, arquivo, monkeypatch):
    agora_ = datetime(2026, 11, 29, 3, 30)
    dados = _tudo_certo(agora_)
    dados["semanal"] = {"inicio": (agora_ - timedelta(minutes=30)).isoformat(),
                        "fim": (agora_ - timedelta(minutes=25)).isoformat(), "situacao": "com_problemas",
                        "problemas": ["Não consegui baixar a lista de atualizações (erro 100)."]}
    dados["conferencia"].update(quando=(agora_ - timedelta(minutes=25)).isoformat(),
                                problemas=["O serviço que atende o endereço do site (Caddy) está parado."])
    _gravar(arquivo, dados)
    monkeypatch.setattr(alertas, "agora", lambda: agora_)
    assert alertas.verificar()["novos"] == 2
    assunto_do_passo = [e for e in caixa if "um passo da manutenção de 29/11" in e[1]]
    assert len(assunto_do_passo) == 1 and "erro 100" in assunto_do_passo[0][2]
    assert assunto_do_passo[0][0] == "admin@teste.com.br"  # vai para a plataforma (Admin Master)
    # 13 horas depois: lembrete só do que continua errado (a conferência), não do passo que já passou
    monkeypatch.setattr(alertas, "agora", lambda: agora_ + timedelta(hours=13))
    feito = alertas.verificar()
    assert feito["lembretes"] == 1 and "Continua" in caixa[-1][1] and "conferência automática" in caixa[-1][1]
    # dia seguinte: a conferência diária deu tudo certo e o passo passou de 24 h: só a conferência vira "resolvido"
    depois = agora_ + timedelta(hours=28)
    dados["conferencia"].update(quando=(depois - timedelta(minutes=5)).isoformat(), problemas=[])
    _gravar(arquivo, dados)
    monkeypatch.setattr(alertas, "agora", lambda: depois)
    antes = len(caixa)
    assert alertas.verificar()["resolvidos"] == 1
    assert len(caixa) == antes + 1 and "Resolvido" in caixa[-1][1] and "conferência automática" in caixa[-1][1]
    with sessao() as db:
        assert alertas.ativos(db) == []
