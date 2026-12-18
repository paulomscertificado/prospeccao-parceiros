"""Revisão de 05/12/2026 (passo sdr-a2): os avisos por e-mail falam do servidor (não mais da Vercel, do Supabase e do
computador da plataforma), o /api/saude responde 503 com o relógio das filas parado, a conferência diária do servidor
avisa do relógio desabilitado ou falhando e das cópias que pararam de ir para o Google Drive, e o computador que baixa
as cópias nunca deixa uma cópia pela metade com o nome final. Nada acessa a internet nem o servidor."""

import importlib.util
import os
import shutil
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete

from app import alertas, relogio
from app.banco import agora, gravar_config, sessao
from app.modelos import Configuracao
from test_manutencao_servidor import ServidorDeMentira

RAIZ = Path(__file__).resolve().parent.parent
SERVIDOR = RAIZ / "servidor"
DE_ANTES = ("Supabase", "Vercel", "fazer_backup.bat", "computador da plataforma")  # de antes do servidor (18/11/2026)
CHAVES = (relogio.CHAVE, relogio.ULTIMA_RODADA, "limite_banco_mb", "backup_ultimo", alertas.ESTADO, alertas.FALHAS)


@pytest.fixture(autouse=True)
def config_restaurada(cliente):
    """Devolve as configurações mexidas aqui (a que não existia volta a não existir), mesmo se o teste falhar."""
    with sessao() as db:
        antes = {c: getattr(db.get(Configuracao, c), "valor", None) for c in CHAVES}
    yield
    with sessao() as db:
        for chave, valor in antes.items():
            if valor is None:
                db.execute(delete(Configuracao).where(Configuracao.chave == chave))
            else:
                gravar_config(db, chave, valor)


def _caixa(monkeypatch) -> list:
    """Liga os avisos (no teste não é o servidor) e guarda os e-mails em vez de enviar."""
    from app.integracoes import email_smtp

    enviados = []
    monkeypatch.setattr(alertas.config, "ALERTAS_LIGADOS", True)
    monkeypatch.setattr(email_smtp, "configurado", lambda: True)
    monkeypatch.setattr(email_smtp, "enviar", lambda para, assunto, corpo, **_: enviados.append((para, assunto, corpo)))
    return enviados


def _ha(tempo: timedelta) -> str:
    return (agora() - tempo).isoformat(timespec="seconds")


# ---------------------------------------------------------------- Textos dos avisos (sdr-filas-8 e infra-n1)

def test_avisos_falam_do_servidor_e_nao_da_vercel_nem_do_supabase(monkeypatch):
    """Os e-mails do relógio, do banco, da rotina com erro e da cópia mandavam conferir o painel da Vercel, passar o
    Supabase para o plano pago e dar dois cliques no fazer_backup.bat: nada disso existe desde a migração."""
    monkeypatch.setattr(alertas.config, "ALERTAS_LIGADOS", True)
    monkeypatch.setattr(alertas, "tamanho_do_banco_mb", lambda db: 9000.0)
    with sessao() as db:
        db.execute(delete(Configuracao).where(Configuracao.chave == "limite_banco_mb"))  # vale o padrão
        gravar_config(db, relogio.CHAVE, {"nuvem_desde": _ha(timedelta(days=8)),
                                          "nuvem_em": _ha(timedelta(minutes=12))})
        gravar_config(db, alertas.FALHAS, {"fila_email": {"seguidas": 3, "erro": "SMTP recusou a senha",
                                                          "desde": _ha(timedelta(minutes=20))}})
        gravar_config(db, "backup_ultimo", {"em": _ha(timedelta(days=4))})
        achados = alertas.problemas_agora(db)
    forcados = {chave: achados.get(chave) for chave in ("relogio", "banco", "rotina:fila_email", "backup")}
    assert all(forcados.values()), [c for c, p in forcados.items() if not p]
    for chave, p in forcados.items():
        for antes in DE_ANTES:
            assert antes not in p["titulo"] + p["texto"], (chave, antes)
    assert "prospeccao-relogio" in forcados["relogio"]["texto"]
    assert forcados["banco"]["titulo"] == "Banco de dados quase cheio: 9000 de 10000 MB"  # o padrão novo
    assert "disco do servidor" in forcados["banco"]["texto"]
    assert "journalctl -u prospeccao" in forcados["rotina:fila_email"]["texto"]
    assert "06:10" in forcados["backup"]["texto"] and "prospeccao-copia" in forcados["backup"]["texto"]


def test_limite_do_banco_padrao_nao_e_mais_o_do_supabase_gratis(monkeypatch):
    """O padrão era 500 MB (o plano grátis do Supabase): com o banco de 400 MB o aviso de "quase cheio" saía à toa."""
    monkeypatch.setattr(alertas.config, "ALERTAS_LIGADOS", True)
    monkeypatch.setattr(alertas, "tamanho_do_banco_mb", lambda db: 400.0)
    with sessao() as db:
        db.execute(delete(Configuracao).where(Configuracao.chave == "limite_banco_mb"))
        assert "banco" not in alertas.problemas_agora(db)
        gravar_config(db, "limite_banco_mb", "450")  # quem muda em Configurações > Geral continua valendo
        assert alertas.problemas_agora(db)["banco"]["titulo"] == "Banco de dados quase cheio: 400 de 450 MB"


def test_aviso_do_agendador_que_voltou_fala_do_relogio_do_servidor(monkeypatch):
    enviados = _caixa(monkeypatch)
    with sessao() as db:
        gravar_config(db, relogio.ULTIMA_RODADA, _ha(timedelta(hours=2)))
    alertas.marcar_rodada()
    assert enviados and all("agendador ficou parado" in e[1] for e in enviados)
    corpo = enviados[0][2]
    assert "prospeccao-relogio" in corpo and not [antes for antes in DE_ANTES if antes in corpo]


# ---------------------------------------------------------------- /api/saude com o relógio parado (sdr-servidor-5)

def test_saude_responde_503_com_o_relogio_parado_ha_mais_de_30_minutos(cliente, monkeypatch):
    """Com o relógio parado, os avisos de dentro do sistema também param: o /api/saude responde 503 e o vigia do
    GitHub (que só aceita "ok": true) avisa."""
    monkeypatch.setattr(alertas.config, "ALERTAS_LIGADOS", True)
    with sessao() as db:
        gravar_config(db, relogio.ULTIMA_RODADA, _ha(timedelta(minutes=5)))
    r = cliente.get("/api/saude")
    assert r.status_code == 200 and r.json() == {"ok": True}
    with sessao() as db:
        gravar_config(db, relogio.ULTIMA_RODADA, _ha(timedelta(hours=2)))
    r = cliente.get("/api/saude")
    assert r.status_code == 503 and r.json()["ok"] is False and "relógio das filas não roda desde" in r.json()["erro"]
    monkeypatch.setattr(alertas.config, "ALERTAS_LIGADOS", False)  # fora do servidor a rodada não é anotada
    assert cliente.get("/api/saude").status_code == 200
    vigia = (RAIZ / ".github" / "workflows" / "vigia.yml").read_text(encoding="utf-8")
    # só "ok": true passa: o 503 faz o vigia falhar e mandar e-mail (testes/test_vigia.py roda o passo do vigia)
    assert "grep -q '\"ok\":true'" in vigia and 'if [ "$respondeu" = sim ]' in vigia


# ---------------------------------------------------------------- Quadro dos avisos em Integrações (sdr-servidor-n1)

def test_quadro_mostra_a_copia_e_o_relogio_do_servidor(cliente, monkeypatch, tmp_path):
    """O quadro dizia que a cópia estava "só no computador da plataforma" (instale o Google Drive) e que o relógio era
    o Agendador do Windows. Agora: a cópia do servidor, a última vez que ela foi para o Google Drive (a marca que o
    computador grava no servidor) e a última rodada do relógio, com selo vermelho quando param."""
    monkeypatch.setattr(alertas.config, "MANUTENCAO_SITUACAO", str(tmp_path / "ultima.json"))
    marca = tmp_path / alertas.COPIAS_FORA
    marca.write_text("", encoding="utf-8")
    velha = time.time() - 85 * 3600  # mais de 84 h (alertas.COPIAS_FORA_ATRASADAS)
    os.utime(marca, (velha, velha))
    with sessao() as db:
        db.execute(delete(Configuracao).where(Configuracao.chave == relogio.CHAVE))  # nada do tempo da Vercel
        gravar_config(db, "backup_ultimo", {"em": _ha(timedelta(hours=3)), "tamanho_mb": 12.5,
                                            "criptografado": True, "conferido": True})  # sem "fora_do_pc"
        gravar_config(db, relogio.ULTIMA_RODADA, _ha(timedelta(minutes=2)))

    def quadro() -> str:
        return cliente.get("/configuracoes?aba=integracoes").text.split('id="avisos"', 1)[1].split('id="cnpja"', 1)[0]

    texto = quadro()
    for antes in ("instale o Google Drive", "Agendador do Windows", "só no computador da plataforma", *DE_ANTES):
        assert antes not in texto, antes
    assert "o servidor faz todo dia às 06:10" in texto and "fora do servidor (Google Drive)" in texto
    assert "parada há mais de 3 dias e meio" in texto and "agendamento prospeccao-relogio" in texto and "rodando" in texto
    os.utime(marca, None)  # o computador acabou de levar as cópias para o Drive
    with sessao() as db:
        gravar_config(db, relogio.ULTIMA_RODADA, _ha(timedelta(hours=2)))
    texto = quadro()
    assert "em dia" in texto and "parada há mais de 3 dias e meio" not in texto and "parado há mais de 30 min" in texto
    marca.unlink()  # o computador nunca confirmou (ou fora do servidor)
    assert '(Google Drive): <span class="selo selo-alerta">sem registro</span>' in quadro()


# ---------------------------------------------------------------- Conferência diária do servidor (sdr-servidor-4 e 5)

@pytest.fixture()
def manut(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("ms_manutencao_sdr_a2", SERVIDOR / "ms_manutencao.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    monkeypatch.setattr(modulo, "PASTA", tmp_path)
    monkeypatch.setattr(modulo, "SITUACAO", tmp_path / "ultima.json")
    monkeypatch.setattr(modulo, "ENSAIO", tmp_path / "ensaio.json")
    monkeypatch.setattr(modulo, "MARCA_REINICIO", tmp_path / "depois_do_reinicio")
    monkeypatch.setattr(modulo, "REGISTRO", tmp_path / "ms-manutencao.log")
    return modulo


def _problemas(manut, srv, consertar: bool = True) -> str:
    return "\n".join(manut.conferir(srv, consertar=consertar, motivo="diaria")["problemas"])


def test_conferencia_avisa_do_relogio_desabilitado_e_nao_religa(manut):
    srv = ServidorDeMentira(manut)
    assert "relógio" not in _problemas(manut, srv)  # tudo certo: nada a dizer do relógio
    srv.unidades["prospeccao-relogio.timer"].update(ativo=False, habilitado=False)
    texto = _problemas(manut, srv)
    assert "relógio da Prospecção (prospeccao-relogio.timer) está desabilitado" in texto
    assert srv.reiniciados == []  # desligado de propósito numa intervenção: quem decide é quem cuida do servidor


def test_conferencia_avisa_do_relogio_sem_rodada_boa(manut):
    srv = ServidorDeMentira(manut)
    srv.falhas_ = ["prospeccao-relogio.service"]  # uma rodada com erro (o site reiniciando) some sozinha
    assert "relógio" not in _problemas(manut, srv)
    srv.relogio_falhando = True  # nenhuma rodada boa nos últimos 10 minutos
    assert "não terminou bem nenhuma rodada nos últimos 10 minutos" in _problemas(manut, srv)


def test_conferencia_explica_o_503_do_api_saude_sem_repetir_o_relogio(manut):
    srv = ServidorDeMentira(manut)
    srv.erros_de_endereco["https://sistema.exemplo.com.br/api/saude"] = "erro 503"
    texto = _problemas(manut, srv)
    assert "/api/saude responde 503: o relógio das filas não roda há mais de 30 minutos" in texto
    assert "não abre" not in texto
    srv.unidades["prospeccao-relogio.timer"]["ativo"] = False  # parado: a conferência religa e o 503 passa sozinho
    conferencia = manut.conferir(srv, consertar=True, motivo="diaria")
    assert any("prospeccao-relogio.timer" in c for c in conferencia["consertado"])
    assert "responde 503" not in "\n".join(conferencia["problemas"])
    srv.unidades["prospeccao-relogio.timer"].update(ativo=False, habilitado=False)
    assert _problemas(manut, srv).count("relógio") == 1  # desabilitado: um problema só


def test_conferencia_avisa_quando_as_copias_param_de_ir_para_o_google_drive(manut):
    srv = ServidorDeMentira(manut)
    assert "fora do servidor" not in _problemas(manut, srv)  # 20 h: em dia
    srv.idade_copias_fora = timedelta(hours=85)  # mais de 84 h (COPIAS_FORA_HORAS)
    assert "não vão para fora do servidor (Google Drive) desde 25/11 às 14:00" in _problemas(manut, srv)
    srv.idade_copias_fora = None
    assert "Falta a marca das cópias levadas para fora do servidor" in _problemas(manut, srv, consertar=False)


def test_servidor_de_verdade_le_o_registro_do_relogio(manut, monkeypatch):
    srv = manut.Servidor()
    resposta, pedidos = {}, []

    def rodar(comando, tempo=120, ambiente=None):
        pedidos.append(comando)
        return resposta["agora"]

    monkeypatch.setattr(srv, "rodar", rodar)
    erro = ("curl: (22) The requested URL returned error: 500\n"
            "prospeccao-relogio.service: Main process exited, code=exited, status=22/n/a\n"
            "prospeccao-relogio.service: Failed with result 'exit-code'.\n"
            "Failed to start prospeccao-relogio.service - Relógio da Prospecção.\n")
    bom = "prospeccao-relogio.service: Deactivated successfully.\nFinished prospeccao-relogio.service.\n"
    resposta["agora"] = (0, erro * 5)
    assert srv.relogio_sem_rodada_boa()
    assert pedidos[0][:3] == ["journalctl", "-u", "prospeccao-relogio.service"] and "--since=-10min" in pedidos[0]
    resposta["agora"] = (0, erro * 4 + bom)  # uma rodada boa no meio: está andando
    assert not srv.relogio_sem_rodada_boa()
    resposta["agora"] = (0, "")  # nenhuma rodada (agendamento parado: conferido à parte)
    assert not srv.relogio_sem_rodada_boa()
    resposta["agora"] = (1, erro)  # journal fora do ar: não inventa problema
    assert not srv.relogio_sem_rodada_boa()


def test_servidor_de_verdade_le_a_marca_das_copias_fora(manut):
    srv = manut.Servidor()
    assert srv.copias_fora() is None
    marca = manut.PASTA / manut.NOME_COPIAS_FORA
    marca.touch()
    quando = datetime(2026, 12, 3, 9, 30, 0)
    os.utime(marca, (quando.timestamp(), quando.timestamp()))
    assert srv.copias_fora() == quando


def test_instalar_cria_a_marca_que_falta_sem_recomecar_a_conta(manut, monkeypatch):
    """A cada publicação o instalar_sistema.sh roda o modo "instalar": a marca nasce na 1ª vez (a conta das 84 h começa
    ali) e as publicações seguintes não a renovam (senão escondiam as cópias paradas)."""
    @contextmanager
    def trava_de_mentira():  # a de verdade usa o fcntl, que só existe no Linux
        yield True

    monkeypatch.setattr(manut, "trava", trava_de_mentira)
    if hasattr(os, "geteuid"):
        monkeypatch.setattr(manut.os, "geteuid", lambda: 0)
    srv = ServidorDeMentira(manut)
    marca = manut.PASTA / manut.NOME_COPIAS_FORA
    assert manut.main(["instalar"], srv=srv) == 0 and marca.is_file()
    velha = time.time() - 72 * 3600
    os.utime(marca, (velha, velha))
    assert manut.main(["instalar"], srv=srv) == 0
    assert abs(marca.stat().st_mtime - velha) < 2


def test_a_marca_e_a_mesma_no_computador_no_servidor_e_no_sistema(manut):
    baixar = _modulo("servidor/pc/baixar_copias.py", "baixar_copias_marca")
    assert baixar.MARCA_NO_SERVIDOR == f"/var/lib/ms-manutencao/{manut.NOME_COPIAS_FORA}"
    assert manut.NOME_COPIAS_FORA == alertas.COPIAS_FORA
    assert timedelta(hours=manut.COPIAS_FORA_HORAS) == alertas.COPIAS_FORA_ATRASADAS
    assert '"/var/lib/ms-manutencao/ultima.json"' in (RAIZ / "app" / "config.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------- Cópias baixadas para o computador (sdr-servidor-3)

def _modulo(caminho: str, nome: str):
    spec = importlib.util.spec_from_file_location(nome, RAIZ / caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class _ServidorDasCopias:
    """Finge o ssh e o scp do baixar_copias.py: lista as cópias com o tamanho ("bytes caminho"), entrega o conteúdo
    (ou um pedaço, como um download cortado) e conta as marcas das cópias fora do servidor."""

    def __init__(self, copias: dict[str, bytes]):
        self.copias = copias  # caminho no servidor -> conteúdo
        self.cortadas: set[str] = set()      # chegam pela metade e o scp não termina em 10 minutos
        self.um_byte_a_menos: set[str] = set()  # chegam com 1 byte a menos e o scp sai sem erro
        self.marcas = 0

    def run(self, comando, **_):
        if Path(comando[0]).stem == "ssh":
            if "ls -1t" not in comando[-1]:
                assert comando[-1].endswith("touch /var/lib/ms-manutencao/copias_fora.ok")
                self.marcas += 1
                return subprocess.CompletedProcess(comando, 0, "", "")
            linhas = [f"{len(dados)} {caminho}\n" for caminho, dados in self.copias.items()
                      if f"ls -1t {caminho.rsplit('/', 1)[0]}/" in comando[-1]]
            return subprocess.CompletedProcess(comando, 0, "".join(linhas), "")
        caminho = comando[-2].split(":", 1)[1]
        nome, dados, destino = caminho.rsplit("/", 1)[-1], self.copias[caminho], Path(comando[-1])
        if nome in self.cortadas:
            destino.write_bytes(dados[: len(dados) // 2])
            raise subprocess.TimeoutExpired(comando, 600)
        destino.write_bytes(dados[:-1] if nome in self.um_byte_a_menos else dados)
        return subprocess.CompletedProcess(comando, 0, "", "")


NOME = "nuvem_2026-12-05.db.cripto"
COPIA = b"cripto" * 200


@pytest.fixture()
def copias(tmp_path, monkeypatch):
    """O baixar_copias.py com o servidor de mentira: (módulo, servidor, pasta neste computador, pasta no Drive)."""
    baixar = _modulo("servidor/pc/baixar_copias.py", "baixar_copias_sdr_a2")
    raiz, drive = tmp_path / "prospeccao-parceiros", tmp_path / "Meu Drive" / "Backup Sistema MS"
    (raiz / "dados").mkdir(parents=True)
    (raiz / "dados" / "agendador.txt").write_text("SERVIDOR_IP=192.0.2.10\n", encoding="utf-8")  # IP de exemplo
    servidor = _ServidorDasCopias({f"/opt/prospeccao/dados/backups/{NOME}": COPIA})
    monkeypatch.setattr(baixar, "RAIZ", raiz)
    monkeypatch.setattr(baixar, "pasta_do_drive", lambda: drive)
    monkeypatch.setattr(baixar.subprocess, "run", servidor.run)
    return baixar, servidor, raiz / "dados" / "backups", drive / "Prospeccao"


def _pedacos(*pastas: Path) -> list[Path]:
    return [a for pasta in pastas if pasta.is_dir() for a in pasta.rglob("*.parcial")]


def test_download_cortado_nao_fica_com_o_nome_final_e_e_baixado_de_novo(copias, capsys):
    baixar, servidor, local, drive = copias
    servidor.cortadas.add(NOME)
    assert baixar.main([]) == 1  # erro: a tarefa do Windows tenta de novo em 2 horas
    assert "não terminou em 10 minutos" in capsys.readouterr().out
    assert not (local / NOME).exists() and not (drive / NOME).exists() and not _pedacos(local, drive)
    assert servidor.marcas == 0  # com erro, a marca no servidor não é renovada (a conferência avisa com 84 h)

    servidor.cortadas.clear()  # 2 horas depois
    assert baixar.main([]) == 0
    assert (local / NOME).read_bytes() == COPIA == (drive / NOME).read_bytes()
    assert servidor.marcas == 1 and not _pedacos(local, drive)


def test_copia_com_tamanho_errado_nao_e_guardada(copias, capsys):
    baixar, servidor, local, drive = copias
    servidor.um_byte_a_menos.add(NOME)
    assert baixar.main([]) == 1
    assert f"chegou com {len(COPIA) - 1} de {len(COPIA)} bytes" in capsys.readouterr().out
    assert not (local / NOME).exists() and not (drive / NOME).exists() and servidor.marcas == 0


def test_copia_pela_metade_de_antes_e_trocada_pela_inteira(copias):
    """Antes da revisão, um download cortado ficava com o nome final e ia para o Drive como se estivesse inteiro."""
    baixar, servidor, local, drive = copias
    local.mkdir(parents=True)
    drive.mkdir(parents=True)
    (local / NOME).write_bytes(COPIA[:100])
    (drive / NOME).write_bytes(COPIA[:100])
    (drive / f"{NOME}.parcial").write_bytes(b"sobra")  # cópia para o Drive interrompida (computador desligado)
    assert baixar.main([]) == 0
    assert (local / NOME).read_bytes() == COPIA == (drive / NOME).read_bytes()
    assert not _pedacos(local, drive) and servidor.marcas == 1


def test_copia_para_o_drive_interrompida_nao_fica_com_o_nome_final(copias, monkeypatch, capsys):
    baixar, servidor, local, drive = copias
    copiar = shutil.copy2

    def drive_cheio(origem, destino, **_):
        Path(destino).write_bytes(Path(origem).read_bytes()[:10])
        raise OSError("Não há espaço suficiente no disco")

    monkeypatch.setattr(baixar.shutil, "copy2", drive_cheio)
    assert baixar.main([]) == 1 and "Google Drive: Não há espaço" in capsys.readouterr().out
    assert (local / NOME).read_bytes() == COPIA  # inteira neste computador
    assert not (drive / NOME).exists() and not _pedacos(local, drive) and servidor.marcas == 0
    monkeypatch.setattr(baixar.shutil, "copy2", copiar)
    assert baixar.main([]) == 0 and (drive / NOME).read_bytes() == COPIA and servidor.marcas == 1


def test_servidor_que_nao_responde_vira_erro_e_nao_quebra(copias, monkeypatch, capsys):
    baixar = copias[0]

    def sem_resposta(comando, **_):
        raise subprocess.TimeoutExpired(comando, 60)

    monkeypatch.setattr(baixar.subprocess, "run", sem_resposta)
    assert baixar.main([]) == 1 and "não respondeu em 60 segundos" in capsys.readouterr().out


# ---------------------------------------------------------------- Tarefa do Windows (sdr-servidor-4)

PS1 = SERVIDOR / "pc" / "chamar_cron_servidor.ps1"


def test_tarefa_do_windows_registra_quando_falta_o_python():
    """Sem o .venv, a tarefa pulava as cópias sem escrever nada no agendador.log (e elas paravam em silêncio)."""
    texto = PS1.read_bytes().decode("ascii")
    condicao = next(linha for linha in texto.splitlines() if linha.startswith("if ((Get-Date).Hour -ge 8"))
    assert "Test-Path $python" not in condicao  # antes: sem o python, nem entrava (e não registrava nada)
    assert '$resultado = "ERRO (nao achei o .venv\\Scripts\\python.exe' in texto


def test_tarefa_do_windows_de_verdade_sem_o_python(tmp_path):
    """Roda o .ps1 numa pasta de mentira (sem .venv e sem SITE/CRON_SECRET: não chama nada de fora)."""
    powershell = shutil.which("powershell.exe") or shutil.which("powershell")
    if not powershell:
        pytest.skip("sem PowerShell neste computador")
    dados = tmp_path / "dados"
    dados.mkdir()
    texto = PS1.read_text(encoding="ascii")
    hora = "(Get-Date).Hour -ge 8 -and "  # as cópias só são baixadas depois das 08:00: o teste roda a qualquer hora
    assert hora in texto
    (dados / "chamar_cron.ps1").write_text(texto.replace(hora, "", 1), encoding="ascii")
    (dados / "agendador.txt").write_text("SERVIDOR_IP=192.0.2.10\n", encoding="utf-8")
    r = subprocess.run([powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",  # como a tarefa do Windows
                        str(dados / "chamar_cron.ps1")], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    registro = (dados / "agendador.log").read_text(encoding="utf-8-sig")
    assert "copias: ERRO (nao achei o .venv" in registro
    assert (dados / "backups" / "ultima_tentativa_baixar.txt").is_file()  # tenta de novo só daqui a 2 horas
    assert not list((dados / "backups").glob("baixada_*.txt"))
