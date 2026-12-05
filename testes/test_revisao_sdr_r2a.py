"""Revisão de 05/12/2026, 2ª rodada (passo sdr-r2a): servidor, avisos e testes.

- O aviso "cópias fora do servidor atrasadas" esperava 48 h: o computador que baixa as cópias para o Google Drive fica
  desligado de sexta à tarde a segunda de manhã, e vinha um aviso falso todo fim de semana. Agora 84 h, como o do
  backup atrasado (na conferência diária do servidor e em Configurações > Integrações).
- Voltar uma cópia no servidor: o relógio fica sempre desligado depois que o banco começou a ser apagado (as tarefas
  voltam pendentes e o relógio mandaria de novo o que já saiu); a cópia automática das 06:10 fica parada enquanto a
  cópia volta; e um erro antes de apagar o banco diz que nada foi mudado.
- Os testes não usam endereços inventados em provedores de e-mail de verdade (o repositório é público).
Nada acessa a internet nem o servidor: o systemctl e o runuser do roteiro são de mentira.
"""

import importlib.util
import os
import re
import subprocess
import time
from datetime import timedelta
from pathlib import Path

import pytest

from app import alertas
from test_manutencao_servidor import ServidorDeMentira
from test_revisao_sdr_d1 import _bash, _respostas

RAIZ = Path(__file__).resolve().parent.parent
SERVIDOR = RAIZ / "servidor"


# ---------------------------------------------------------------- Cópias fora do servidor: 84 h (sdr-servidor-4)

@pytest.fixture()
def manut(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("ms_manutencao_sdr_r2a", SERVIDOR / "ms_manutencao.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    for nome, caminho in (("PASTA", tmp_path), ("SITUACAO", tmp_path / "ultima.json"),
                          ("ENSAIO", tmp_path / "ensaio.json"), ("MARCA_REINICIO", tmp_path / "depois_do_reinicio"),
                          ("REGISTRO", tmp_path / "ms-manutencao.log")):
        monkeypatch.setattr(modulo, nome, caminho)
    return modulo


def test_conferencia_do_servidor_nao_avisa_no_fim_de_semana_e_avisa_com_84_h(manut):
    srv = ServidorDeMentira(manut)
    srv.idade_copias_fora = timedelta(hours=60)  # de sexta à tarde a segunda de manhã, com o computador desligado
    problemas = "\n".join(manut.conferir(srv, consertar=True, motivo="diaria")["problemas"])
    assert "fora do servidor" not in problemas
    srv.idade_copias_fora = timedelta(hours=85)
    problemas = "\n".join(manut.conferir(srv, consertar=True, motivo="diaria")["problemas"])
    assert "não vão para fora do servidor (Google Drive)" in problemas
    assert manut.COPIAS_FORA_HORAS == 84


def test_integracoes_so_marcam_a_copia_parada_depois_de_84_h(monkeypatch, tmp_path):
    monkeypatch.setattr(alertas.config, "MANUTENCAO_SITUACAO", str(tmp_path / "ultima.json"))
    marca = tmp_path / alertas.COPIAS_FORA
    marca.write_text("", encoding="utf-8")
    for horas, atrasada in ((60, False), (85, True)):
        quando = time.time() - horas * 3600
        os.utime(marca, (quando, quando))
        assert alertas.copias_fora_do_servidor()["atrasada"] is atrasada, horas
    assert alertas.COPIAS_FORA_ATRASADAS == timedelta(hours=84)


def test_textos_das_copias_fora_nao_falam_mais_de_48_h():
    for arquivo, antes in (("app/alertas.py", "marca com mais de 48 h"),
                           ("servidor/ms_manutencao.py", "servidor há mais de 48 h"),
                           ("servidor/ms_manutencao.py", "Mais velha que 48 h"),
                           ("servidor/pc/baixar_copias.py", "passa de 48 h"),
                           ("docs/manutencao-servidor.md", "Marca com mais de 48 horas"),
                           ("docs/migracao-hostinger.md", "mais velha que 48 horas")):
        texto = " ".join((RAIZ / arquivo).read_text(encoding="utf-8").split())
        assert antes not in texto, (arquivo, antes)
    tela = (RAIZ / "app" / "templates" / "configuracoes.html").read_text(encoding="utf-8")
    assert "parada há mais de 2 dias" not in tela and "parada há mais de 3 dias e meio" in tela


# ---------------------------------------------------------------- Voltar uma cópia no servidor (sdr-servidor-2)

def _uma_copia(tmp_path, monkeypatch, nome="nuvem_2026-12-01.db.cripto"):
    import restaurar_backup

    copia = tmp_path / nome
    copia.write_bytes(b"copia criptografada")
    monkeypatch.setattr(restaurar_backup, "PASTA", tmp_path)
    monkeypatch.setattr(restaurar_backup, "pasta_fora_do_pc", lambda: None)
    monkeypatch.setattr(restaurar_backup, "banco_daqui", lambda: "banco")
    monkeypatch.setattr(restaurar_backup, "senha_do_backup", lambda criar=False: "senha-de-teste")
    marca = tmp_path / "restaurando.txt"
    monkeypatch.setenv("PP_MARCA_RESTAURACAO", str(marca))
    _respostas(monkeypatch, "1", "SIM")
    return restaurar_backup, copia, marca


def test_erro_antes_de_apagar_o_banco_diz_que_nada_mudou(tmp_path, monkeypatch, capsys):
    """Disco cheio ao abrir a cópia: o banco nem foi tocado. Antes, a marca já existia (o roteiro desligava o relógio)
    e a tela dizia que o banco podia ter ficado pela metade."""
    restaurar_backup, _, marca = _uma_copia(tmp_path, monkeypatch)
    apagou = []

    def sem_espaco(*_a, **_k):
        assert not marca.exists()  # a marca só nasce logo antes de apagar o banco
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(restaurar_backup, "descriptografar", sem_espaco)
    monkeypatch.setattr(restaurar_backup, "esvaziar", lambda *a, **k: apagou.append(True))
    assert restaurar_backup.main(["--aqui"]) == 1
    saida = capsys.readouterr().out
    assert "Nada foi mudado no banco" in saida and "pela metade" not in saida
    assert apagou == [] and not marca.exists()


def test_a_marca_nasce_logo_antes_de_apagar_o_banco(tmp_path, monkeypatch, capsys):
    restaurar_backup, _, marca = _uma_copia(tmp_path, monkeypatch)
    vista = []

    def abrir(_arquivo, destino_aberto, _senha):
        vista.append(("abrindo", marca.exists()))
        destino_aberto.write_bytes(b"")

    def esvaziar(*_a, **_k):
        vista.append(("apagando", marca.exists()))
        raise RuntimeError("a conexão com o banco caiu")

    monkeypatch.setattr(restaurar_backup, "descriptografar", abrir)
    monkeypatch.setattr(restaurar_backup, "esvaziar", esvaziar)
    assert restaurar_backup.main(["--aqui"]) == restaurar_backup.PELA_METADE
    assert vista == [("abrindo", False), ("apagando", True)]
    assert marca.read_text(encoding="utf-8") == "nuvem_2026-12-01.db.cripto"  # o roteiro: pela metade
    assert "pode ter ficado pela metade" in capsys.readouterr().out


def test_copia_inteira_deixa_para_o_roteiro_a_hora_dela(tmp_path, monkeypatch):
    restaurar_backup, copia, marca = _uma_copia(tmp_path, monkeypatch)
    feita = time.mktime((2026, 12, 4, 6, 11, 0, 0, 0, -1))
    os.utime(copia, (feita, feita))
    monkeypatch.setattr(restaurar_backup, "restaurar", lambda *a, **k: (k["antes_de_apagar"](), {"leads": 3})[1])
    assert restaurar_backup.main(["--aqui"]) == 0
    assert marca.read_text(encoding="utf-8").splitlines() == ["inteira", "04/12/2026 às 06:11"]


UNIDADES = ["ms-manutencao-conferir.timer", "ms-manutencao.timer", "prospeccao-copia.timer", "prospeccao-relogio.timer",
            "whatsapp-leads.service", "prospeccao.service"]


def _rodar_roteiro(tmp_path, como: str, desligadas: tuple[str, ...] = (), copia_rodando: bool = False):
    """O servidor/restaurar_backup.sh com o systemctl e o runuser de mentira (como no test_revisao_sdr_d1)."""
    roteiro = (SERVIDOR / "restaurar_backup.sh").read_text(encoding="utf-8")
    de_mentira = r"""
systemctl() {
    echo "systemctl $*" >> "$PASTA_TESTE/chamadas.txt"
    if [ "$1" = is-active ] && [ "${@: -1}" = prospeccao-copia.service ] && [ -n "${COPIA_RODANDO:-}" ]; then
        echo activating; return 3   # oneshot rodando: o is-active responde "activating" e sai com 3
    fi
    if [ "$1" = is-active ]; then case " $DESLIGADAS " in *" ${@: -1} "*) return 3;; esac; fi
    return 0
}
runuser() {
    echo "runuser" >> "$PASTA_TESTE/chamadas.txt"
    local a marca=""
    for a in "$@"; do case "$a" in PP_MARCA_RESTAURACAO=*) marca=${a#PP_MARCA_RESTAURACAO=};; esac; done
    case "$COMO" in
        inteira) printf 'inteira\n04/12/2026 às 06:11\n' > "$marca"; return 0;;
        falhou-antes) return 1;;
        pela-metade) echo nuvem_2026-12-04.db.cripto > "$marca"; return 3;;
        conexao-caiu-no-meio) echo nuvem_2026-12-04.db.cripto > "$marca"; kill -HUP $$; return 129;;
    esac
}
"""
    texto = roteiro.replace("P=/opt/prospeccao\n", 'P="$PASTA_TESTE"\n').replace("if [ ! -t 0 ]; then", "if false; then")
    (tmp_path / "dados").mkdir(exist_ok=True)
    teste = tmp_path / "restaurar_backup.sh"
    teste.write_bytes(texto.replace("set -euo pipefail\n", de_mentira + "set -euo pipefail\n", 1).encode("utf-8"))
    r = subprocess.run([_bash(), str(teste)], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PASTA_TESTE": tmp_path.as_posix(), "COMO": como,
                            "DESLIGADAS": " ".join(desligadas), "COPIA_RODANDO": "1" if copia_rodando else ""})
    chamadas = (tmp_path / "chamadas.txt").read_text(encoding="utf-8").splitlines()
    religados = [c.removeprefix("systemctl start ") for c in chamadas if c.startswith("systemctl start ")]
    return r, chamadas, religados


def test_copia_inteira_deixa_o_relogio_desligado_e_explica_o_que_conferir(tmp_path):
    r, chamadas, religados = _rodar_roteiro(tmp_path, "inteira")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "systemctl disable --quiet prospeccao-relogio.timer" in chamadas
    assert religados == [u for u in UNIDADES[::-1] if u != "prospeccao-relogio.timer"]  # o site e o WhatsApp Leads voltam
    assert "DESLIGADO de propósito" in r.stdout and "04/12/2026 às 06:11" in r.stdout
    assert "Minha fila" in r.stdout and "cancele" in r.stdout
    assert "systemctl enable --now prospeccao-relogio.timer" in r.stdout
    assert "pela metade" not in r.stdout
    assert not (tmp_path / "dados" / "restaurando.txt").exists()


def test_relogio_fica_desligado_mesmo_se_estava_desligado_antes(tmp_path):
    r, chamadas, religados = _rodar_roteiro(tmp_path, "inteira", desligadas=("prospeccao-relogio.timer",))
    assert r.returncode == 0 and "systemctl disable --quiet prospeccao-relogio.timer" in chamadas
    assert "prospeccao-relogio.timer" not in religados


@pytest.mark.parametrize("como, codigo", [("inteira", 0), ("falhou-antes", 1), ("pela-metade", 3),
                                          ("conexao-caiu-no-meio", 130)])
def test_copia_automatica_fica_parada_enquanto_a_copia_volta_e_volta_no_fim(tmp_path, como, codigo):
    r, chamadas, religados = _rodar_roteiro(tmp_path, como)
    assert r.returncode == codigo, r.stdout + r.stderr
    parada = next(c for c in chamadas if c.startswith("systemctl stop "))
    assert "prospeccao-copia.timer" in parada.split()
    assert "prospeccao-copia.timer" in religados  # religada também quando dá erro (pelo trap)


def test_copia_automatica_desligada_antes_continua_desligada(tmp_path):
    r, chamadas, religados = _rodar_roteiro(tmp_path, "falhou-antes", desligadas=("prospeccao-copia.timer",))
    assert r.returncode == 1
    assert "prospeccao-copia.timer" not in religados
    assert "prospeccao-copia.timer" not in next(c for c in chamadas if c.startswith("systemctl stop ")).split()


def test_nao_comeca_com_a_copia_automatica_rodando(tmp_path):
    """Parar o prospeccao-copia.timer não interrompe a cópia das 06:10 já em andamento (oneshot, "activating"): uma
    cópia feita no meio da volta (pela metade) tomaria o lugar das boas. Então o roteiro nem começa."""
    r, chamadas, religados = _rodar_roteiro(tmp_path, "inteira", copia_rodando=True)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "cópia automática do banco está sendo feita agora" in r.stdout and "Nada foi mudado" in r.stdout
    assert not any(c.startswith(("systemctl stop", "systemctl disable")) for c in chamadas)
    assert "runuser" not in chamadas and religados == []
    # com a cópia automática parada, o roteiro segue (os outros testes cobrem o resto)
    parada = tmp_path / "parada"
    parada.mkdir()
    r, chamadas, _ = _rodar_roteiro(parada, "inteira")
    assert r.returncode == 0 and "runuser" in chamadas


def test_erro_antes_de_apagar_religa_tudo_como_estava(tmp_path):
    r, chamadas, religados = _rodar_roteiro(tmp_path, "falhou-antes")
    assert r.returncode == 1
    assert religados == UNIDADES[::-1] and not any("disable" in c for c in chamadas)
    assert "DESLIGADO" not in r.stdout


def test_passo_a_passo_da_restauracao_atualizado():
    doc = (RAIZ / "docs" / "migracao-hostinger.md").read_text(encoding="utf-8")
    assert "prospeccao-copia.timer" in doc and "Parou antes de apagar" in doc
    assert "Antes de voltar a cópia, desligar o relógio" not in doc  # o roteiro desliga sozinho


# ---------------------------------------------------------------- E-mails dos testes (sdr-servidor-12)

PROVEDORES = re.compile(r"[\w.+-]+@(?:gmail|googlemail|hotmail|outlook|live|yahoo|terra|uol|bol|ig|icloud|msn|globo|"
                        r"globomail)\.com(?:\.br)?\b", re.I)
# remetentes de sistema que os provedores usam de verdade nas devoluções (o teste confere que são reconhecidos) e o
# "fulano@gmail.com" onde o provedor gratuito é o que se testa
PERMITIDOS = {"mailer-daemon@googlemail.com": None, "postmaster@outlook.com": None,
              "fulano@gmail.com": {"test_sistema.py", "test_email_dominio_proprio.py"}}


def test_testes_nao_inventam_enderecos_em_provedores_de_verdade():
    achados = []
    for arquivo in sorted((RAIZ / "testes").glob("*.py")):
        for endereco in PROVEDORES.findall(arquivo.read_text(encoding="utf-8")):
            onde = PERMITIDOS.get(endereco.lower(), set())
            if onde is not None and arquivo.name not in onde and arquivo.name != Path(__file__).name:
                achados.append(f"{arquivo.name}: {endereco}")
    assert achados == [], "use @exemplo.com.br (ou um subdomínio dele): " + ", ".join(achados)
