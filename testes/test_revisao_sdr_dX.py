"""Revisão de 05/12/2026 (decisão do dono: as chaves do servidor vão na cópia de segurança).

A cópia diária da Prospecção levava só o banco. As chaves que abrem parte dele (CHAVE_CRIPTOGRAFIA: senhas das contas
de e-mail, Meta, Assertiva, chaves Pix, 2 etapas) e que assinam os links de descadastro (SECRET_KEY) ficavam só no
/etc/prospeccao/ambiente.base do servidor: perdido o servidor, a cópia voltaria com esses dados ilegíveis. Agora o
fazer_backup.py grava também chaves_AAAA-MM-DD.cripto (com a senha das cópias), o baixar_copias.py traz junto (só
conta baixada a que chega com o tamanho do servidor) e o preparar_migracao.py --da-copia monta as configurações de um
servidor novo a partir dela.

Tudo com valores de mentira, em pastas temporárias: nada lê as chaves de verdade nem sai deste computador.
"""

import importlib.util
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine

import fazer_backup
from app import config
from app.banco import gravar_config, ler_config_json, sessao

RAIZ = Path(__file__).resolve().parent.parent
SERVIDOR = RAIZ / "servidor"
IP = "192.0.2.10"  # endereço de documentação: não existe
SEGREDOS = ("sessao-de-mentira-123", "cripto-de-mentira-456", "cron-de-mentira-789", "ponte-de-mentira-000")
AMBIENTE = ("# Configurações do sistema no servidor (servidor/pc/preparar_migracao.py). TEM SENHAS.\n"
            "AMBIENTE=producao\n"
            f"SECRET_KEY={SEGREDOS[0]}\n"
            f"CHAVE_CRIPTOGRAFIA={SEGREDOS[1]}=\n"
            f"CRON_SECRET={SEGREDOS[2]}\n"
            f"WHATSAPP_PONTE_TOKEN={SEGREDOS[3]}\n"
            "URL_PUBLICA=https://sistema.exemplo.com.br\n"
            "MODO_NUVEM=1\n")


def _modulo(caminho: str, nome: str):
    spec = importlib.util.spec_from_file_location(nome, RAIZ / caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _bash() -> str:
    candidatos = (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash") or "")
    bash = next((b for b in candidatos if b and Path(b).is_file()), "")
    if not bash:
        pytest.skip("sem bash neste computador")
    return bash


# ---------------------------------------------------------------- A cópia do servidor (fazer_backup.py)

@pytest.fixture()
def servidor(tmp_path, monkeypatch):
    """A cópia de todo dia com o banco de teste no lugar do servidor e um ambiente.base de mentira."""
    ambiente = tmp_path / "etc" / "ambiente.base"
    ambiente.parent.mkdir()
    ambiente.write_text(AMBIENTE, encoding="utf-8", newline="\n")
    monkeypatch.setattr(fazer_backup, "PASTA", tmp_path / "backups")
    monkeypatch.setattr(fazer_backup, "TENTATIVA", tmp_path / "backups" / "ultima_tentativa.txt")
    monkeypatch.setattr(fazer_backup, "ARQUIVO_SENHA", tmp_path / "senha_backup.txt")
    monkeypatch.setattr(fazer_backup, "AMBIENTE_DO_SERVIDOR", ambiente)
    monkeypatch.setattr(fazer_backup, "endereco_da_nuvem", lambda: config.DATABASE_URL)
    monkeypatch.setattr(fazer_backup, "motor_da_nuvem", lambda endereco: create_engine(endereco))
    monkeypatch.setattr(fazer_backup, "pasta_fora_do_pc", lambda: None)
    monkeypatch.setattr("sys.argv", ["fazer_backup.py", "--automatico"])  # como o prospeccao-copia.service
    yield tmp_path / "backups"
    with sessao() as db:  # os outros testes não herdam o "último backup" daqui
        gravar_config(db, "backup_ultimo", "")


def test_copia_do_servidor_leva_as_chaves_criptografadas_e_conferidas(cliente, servidor, capsys):
    servidor.mkdir()
    for dia in range(1, 21):  # de dias antigos: ficam as dos últimos 14 dias, como as do banco
        (servidor / f"chaves_2026-10-{dia:02d}.cripto").write_bytes(b"x")
    assert fazer_backup.main() == 0
    hoje = f"{datetime.now():%Y-%m-%d}"
    chaves = sorted(servidor.glob("chaves_*.cripto"))
    assert len(chaves) == fazer_backup.FICAM and chaves[0].name == "chaves_2026-10-08.cripto"
    assert chaves[-1].name == f"chaves_{hoje}.cripto"
    bruto = chaves[-1].read_bytes()
    assert bruto.startswith(fazer_backup.CABECALHO)
    senha = fazer_backup.senha_do_backup(criar=False)
    assert fazer_backup.abrir(chaves[-1], senha) == AMBIENTE.encode()  # abre com a senha das cópias, inteiro
    with pytest.raises(fazer_backup.SenhaErrada):
        fazer_backup.abrir(chaves[-1], "senha-errada")
    saida = capsys.readouterr().out
    assert "Chaves do servidor" in saida and chaves[-1].name in saida
    for segredo in SEGREDOS:  # ninguém lê sem a senha, e nada vai para a tela (nem para o registro do serviço)
        assert segredo.encode() not in bruto and segredo not in saida
    # nada aberto na pasta, e a restauração continua vendo só as cópias do banco
    assert sorted(a.name for a in servidor.iterdir() if not a.name.startswith("chaves_")) == [
        f"nuvem_{hoje}.db.cripto", "ultima_tentativa.txt"]
    assert [c.name for c in fazer_backup.copias(servidor)] == [f"nuvem_{hoje}.db.cripto"]
    with sessao() as db:
        assert ler_config_json(db, "backup_ultimo", {})["erro_chaves"] == ""


@pytest.mark.parametrize("problema", ["sem_arquivo", "sem_chave"])
def test_sem_as_chaves_a_copia_do_banco_fica_e_o_servico_termina_com_erro(cliente, servidor, capsys, problema):
    if problema == "sem_arquivo":
        fazer_backup.AMBIENTE_DO_SERVIDOR.unlink()
    else:
        fazer_backup.AMBIENTE_DO_SERVIDOR.write_text(AMBIENTE.replace("CHAVE_CRIPTOGRAFIA=", "#CHAVE_CRIPTOGRAFIA="),
                                                     encoding="utf-8")
    assert fazer_backup.main() == 1  # o prospeccao-copia termina com erro: a conferência diária avisa
    saida = capsys.readouterr().out
    assert "NÃO foram guardadas" in saida and "ambiente.base" in saida
    assert problema == "sem_arquivo" or "CHAVE_CRIPTOGRAFIA" in saida
    for segredo in SEGREDOS:
        assert segredo not in saida
    assert not list(servidor.glob("chaves_*")) and list(servidor.glob("nuvem_*.db.cripto"))  # a do banco foi feita
    with sessao() as db:
        assert "ambiente.base" in ler_config_json(db, "backup_ultimo", {})["erro_chaves"]


# ---------------------------------------------------------------- O computador que baixa as cópias (baixar_copias.py)

class _Servidor:
    """O ssh e o scp do baixar_copias.py, de mentira: lista as cópias da pasta com o prefixo pedido, da mais nova para
    a mais antiga, com o tamanho ("bytes caminho"), e entrega o conteúdo (ou só a metade, com o scp sem erro). Outro
    comando no ssh (uma marca no servidor, por exemplo) dá certo sem fazer nada."""

    def __init__(self, copias: dict[str, bytes]):
        self.copias = copias  # caminho no servidor -> conteúdo
        self.pela_metade: set[str] = set()
        self.baixadas: list[str] = []

    def run(self, comando, **_):
        if Path(comando[0]).stem == "ssh":
            pedido = re.search(r"ls -1t (\S+)/(\w+_)\*\.cripto", comando[-1])
            if not pedido:
                return subprocess.CompletedProcess(comando, 0, "", "")
            quantas = int(re.search(r"head -(\d+)", comando[-1]).group(1))
            achadas = sorted((c for c in self.copias if c.startswith(f"{pedido[1]}/{pedido[2]}")), reverse=True)
            linhas = [f"{len(self.copias[c])} {c}\n" for c in achadas[:quantas]]
            return subprocess.CompletedProcess(comando, 0, "".join(linhas), "")
        caminho = comando[-2].split(":", 1)[1]
        self.baixadas.append(caminho.rsplit("/", 1)[-1])
        dados = self.copias[caminho]
        Path(comando[-1]).write_bytes(dados[: len(dados) // 2] if caminho in self.pela_metade else dados)
        return subprocess.CompletedProcess(comando, 0, "", "")


PASTA_DA_PROSPECCAO = "/opt/prospeccao/dados/backups"
COPIA = b"banco criptografado " * 30
CHAVES = b"chaves criptografadas " * 5


@pytest.fixture()
def computador(tmp_path, monkeypatch):
    """O baixar_copias.py num computador de mentira: (módulo, pasta das cópias aqui, pasta da Prospecção no Drive)."""
    baixar = _modulo("servidor/pc/baixar_copias.py", "baixar_copias_sdr_dx")
    raiz, drive = tmp_path / "prospeccao-parceiros", tmp_path / "Meu Drive" / "Backup Sistema MS"
    (raiz / "dados").mkdir(parents=True)
    (raiz / "dados" / "agendador.txt").write_text(f"SERVIDOR_IP={IP}\n", encoding="utf-8")
    monkeypatch.setattr(baixar, "RAIZ", raiz)
    monkeypatch.setattr(baixar, "pasta_do_drive", lambda: drive)
    return baixar, raiz / "dados" / "backups", drive / "Prospeccao"


def test_baixar_traz_as_chaves_junto_com_as_copias_da_prospeccao(computador, monkeypatch):
    baixar, local, drive = computador
    assert (PASTA_DA_PROSPECCAO, "chaves_", "", "Prospeccao") in baixar.SISTEMAS  # mesma pasta das do banco
    copias = {f"{PASTA_DA_PROSPECCAO}/nuvem_2026-12-05.db.cripto": COPIA,
              f"{PASTA_DA_PROSPECCAO}/chaves_2026-12-05.cripto": CHAVES,
              f"{PASTA_DA_PROSPECCAO}/chaves_2026-12-04.cripto": CHAVES + b"!"}
    servidor = _Servidor(copias)
    monkeypatch.setattr(baixar.subprocess, "run", servidor.run)
    assert baixar.main([]) == 0
    for caminho, dados in copias.items():
        nome = caminho.rsplit("/", 1)[-1]
        assert (local / nome).read_bytes() == dados == (drive / nome).read_bytes()
    assert sorted(servidor.baixadas) == sorted(c.rsplit("/", 1)[-1] for c in copias)  # cada uma uma vez só


def test_chaves_so_contam_como_baixadas_com_o_tamanho_do_servidor(computador, monkeypatch, capsys):
    baixar, local, drive = computador
    nome = "chaves_2026-12-05.cripto"
    servidor = _Servidor({f"{PASTA_DA_PROSPECCAO}/{nome}": CHAVES})
    servidor.pela_metade.add(f"{PASTA_DA_PROSPECCAO}/{nome}")
    monkeypatch.setattr(baixar.subprocess, "run", servidor.run)
    assert baixar.main([]) == 1  # erro: a tarefa do Windows tenta de novo mais tarde
    assert f"chegou com {len(CHAVES) // 2} de {len(CHAVES)} bytes" in capsys.readouterr().out
    assert not (local / nome).exists() and not (drive / nome).exists()

    # de antes da revisão: uma pela metade aqui e outra no Drive, com o nome final
    servidor.pela_metade.clear()
    local.mkdir(parents=True, exist_ok=True)
    drive.mkdir(parents=True, exist_ok=True)
    (local / nome).write_bytes(CHAVES[:10])
    (drive / nome).write_bytes(CHAVES[:10])
    assert baixar.main([]) == 0
    assert (local / nome).read_bytes() == CHAVES == (drive / nome).read_bytes()


# ---------------------------------------------------------------- Servidor novo (preparar_migracao.py --da-copia)

def test_servidor_novo_monta_as_configuracoes_pela_copia_das_chaves(tmp_path, monkeypatch, capsys):
    preparar = _modulo("servidor/pc/preparar_migracao.py", "preparar_migracao_sdr_dx")
    dados = tmp_path / "dados"
    saida = dados / "migracao"
    monkeypatch.setattr(preparar, "DADOS", dados)
    monkeypatch.setattr(preparar, "SAIDA", saida)
    monkeypatch.setattr(preparar.getpass, "getpass", lambda _pergunta="": "senha-das-copias")
    original = tmp_path / "ambiente.base"

    def copia(nome: str, texto: str) -> Path:  # como o servidor grava (fazer_backup.guardar_chaves)
        original.write_text(texto, encoding="utf-8", newline="\n")
        arquivo = tmp_path / nome
        fazer_backup.criptografar(original, arquivo, "senha-das-copias")
        return arquivo

    sem_chave = copia("chaves_2026-12-04.cripto", AMBIENTE.replace("SECRET_KEY=", "#SECRET_KEY="))
    monkeypatch.setattr("sys.argv", ["preparar_migracao.py", "--da-copia", str(sem_chave)])
    assert preparar.main() == 1 and "não tem SECRET_KEY" in capsys.readouterr().out and not saida.exists()

    boa = copia("chaves_2026-12-05.cripto", AMBIENTE)
    monkeypatch.setattr("sys.argv", ["preparar_migracao.py", "--da-copia", str(boa)])
    monkeypatch.setattr(preparar.getpass, "getpass", lambda _pergunta="": "senha-errada")
    assert preparar.main() == 1 and "a senha não abre esta cópia" in capsys.readouterr().out and not saida.exists()

    monkeypatch.setattr(preparar.getpass, "getpass", lambda _pergunta="": "senha-das-copias")
    assert preparar.main() == 0
    assert (saida / "ambiente.base").read_bytes() == AMBIENTE.encode()  # o do servidor de antes, igual
    assert f"PROSPECCAO_TOKEN={SEGREDOS[3]}" in (saida / "wl_ambiente").read_text(encoding="utf-8")
    assert (saida / "senha_backup.txt").read_text(encoding="utf-8").splitlines()[0] == "senha-das-copias"
    assert not (saida / "supabase_sessao.url").exists()
    mostrado = capsys.readouterr().out
    assert "SECRET_KEY" in mostrado and "CHAVE_CRIPTOGRAFIA" in mostrado and "enviar_configuracao.sh" in mostrado
    for segredo in (*SEGREDOS, "senha-das-copias"):  # só os nomes
        assert segredo not in mostrado


def test_enviar_configuracao_sem_o_endereco_do_supabase(tmp_path):
    """Roda o enviar_configuracao.sh no bash com o ssh e o scp de mentira (nada sai daqui) e depois a parte que roda no
    servidor, com o install e o id de mentira. O supabase_sessao.url só existe na migração de 17/11/2026: sem ele
    (servidor novo pela cópia das chaves) o resto vai; com ele, vai também."""
    bash = _bash()
    de_mentira = r"""
ssh() {
    echo "ssh ${*: -1}" >> "$PASTA_TESTE/chamadas.txt"
    if [ "${*: -1}" = "bash -s" ]; then cat > "$PASTA_TESTE/remoto.sh"; fi
    return 0
}
scp() { echo "scp $*" >> "$PASTA_TESTE/chamadas.txt"; return 0; }
"""
    roteiro = (SERVIDOR / "pc" / "enviar_configuracao.sh").read_text(encoding="utf-8")
    pc = tmp_path / "raiz" / "servidor" / "pc"
    pc.mkdir(parents=True)
    (pc / "enviar_configuracao.sh").write_bytes(
        roteiro.replace("set -euo pipefail\n", de_mentira + "set -euo pipefail\n", 1).encode("utf-8"))
    migracao = tmp_path / "raiz" / "dados" / "migracao"
    migracao.mkdir(parents=True)
    for nome in ("ambiente.base", "wl_ambiente", "senha_backup.txt"):
        (migracao / nome).write_text("valor de mentira\n", encoding="utf-8")
    ambiente = {**os.environ, "PASTA_TESTE": tmp_path.as_posix()}
    r = subprocess.run([bash, (pc / "enviar_configuracao.sh").as_posix(), IP], capture_output=True, text=True,
                       encoding="utf-8", env=ambiente)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not migracao.exists()  # a pasta com as senhas foi apagada daqui
    assert "/root/migracao-config/" in (tmp_path / "chamadas.txt").read_text(encoding="utf-8")

    no_servidor = r"""
id() { return 0; }
install() { echo "install ${*: -1}" >> "$PASTA_TESTE/instalados.txt"; return 0; }
rm() { return 0; }
"""
    recebido = tmp_path / "recebido"
    recebido.mkdir()
    remoto = tmp_path / "no_servidor.sh"
    remoto.write_bytes((no_servidor + (tmp_path / "remoto.sh").read_text(encoding="utf-8").replace(
        "C=/root/migracao-config", f"C={recebido.as_posix()}")).encode("utf-8"))
    for com_supabase in (False, True):
        extras = ("supabase_sessao.url",) if com_supabase else ()
        for nome in ("ambiente.base", "wl_ambiente", "senha_backup.txt") + extras:
            (recebido / nome).write_text("valor de mentira\n", encoding="utf-8")
        (tmp_path / "instalados.txt").unlink(missing_ok=True)
        r = subprocess.run([bash, remoto.as_posix()], capture_output=True, text=True, encoding="utf-8", env=ambiente)
        assert r.returncode == 0, r.stdout + r.stderr
        instalados = (tmp_path / "instalados.txt").read_text(encoding="utf-8").splitlines()
        for destino in ("/etc/prospeccao/ambiente.base", "/etc/whatsapp-leads/ambiente",
                        "/opt/prospeccao/dados/senha_backup.txt", "/opt/whatsapp-leads/dados/senha_backup.txt"):
            assert f"install {destino}" in instalados
        assert ("install /root/migracao/supabase_sessao.url" in instalados) is com_supabase


def test_manual_diz_onde_estao_as_chaves_e_como_montar_o_servidor_novo():
    texto = (RAIZ / "docs" / "migracao-hostinger.md").read_text(encoding="utf-8")
    assert "chaves_AAAA-MM-DD.cripto" in texto and "**Servidor novo**" in texto
    assert "preparar_migracao.py --da-copia" in texto
