"""Baixa do servidor (Hostinger) as cópias de segurança dos últimos dias, da Prospecção, do WhatsApp Leads e do banco
de licenças do Assinador MS (desde 26/11/2026), guarda neste computador e manda para o Google Drive, como era antes da
migração. Assim sempre existe uma cópia FORA do servidor. Desde 05/12/2026 vêm junto as chaves do servidor
(chaves_AAAA-MM-DD.cripto, feitas pelo fazer_backup.py com a mesma senha), na pasta das cópias da Prospecção. Uma cópia
só conta como baixada (e como já no Drive) com o tamanho que tem no servidor.

As cópias são feitas no servidor todo dia às 06:10 e 06:30, as das licenças a cada 6 h (criptografadas, com a senha de
dados/senha_backup.txt do servidor). Chamado 1 vez por dia pelo dados/chamar_cron.ps1 (cópia do
chamar_cron_servidor.ps1), que a tarefa do Windows "SDR MS\\Copias do servidor" roda de hora em hora. Desde 02/12/2026
quem faz isso é o computador que publica (o da MS quebrou): docs/migracao-hostinger.md, "Cópias fora do servidor".
Uso manual, na pasta prospeccao-parceiros:
    .venv\\Scripts\\python.exe servidor\\pc\\baixar_copias.py               (as 3 mais novas de cada sistema)
    .venv\\Scripts\\python.exe servidor\\pc\\baixar_copias.py --ultimas 14  (depois de dias sem rodar)
Precisa de SERVIDOR_IP em dados/agendador.txt e da chave ~/.ssh/ms_servidor.

Neste computador as cópias ficam em dados/backups (as do WhatsApp Leads e as das licenças em subpastas), nunca na
pasta de outro projeto ao lado desta: o enviar_codigo.sh mandaria uma pasta whatsapp-leads vazia para o servidor, e a
pasta assinador-ms espera o código. No Google Drive: "Meu Drive\\Backup Sistema MS", cada sistema na sua pasta. O que
já está no Drive (com o tamanho do servidor) não é baixado de novo.

Revisão de 05/12/2026:
- cada cópia é baixada (e copiada para o Drive) com o nome terminado em .parcial e só ganha o nome final inteira, com
  o tamanho que tem no servidor. Antes, um download cortado (internet lenta, computador desligado no meio) ficava com
  o nome final e ia para o Drive como se estivesse inteiro; o que tiver o tamanho errado é baixado de novo;
- rodada sem erro grava a marca /var/lib/ms-manutencao/copias_fora.ok no servidor: a conferência diária do servidor
  (servidor/ms_manutencao.py) avisa por e-mail quando ela passa de 84 h (as cópias pararam de sair do servidor).
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
CHAVE = Path.home() / ".ssh" / "ms_servidor"
SISTEMAS = (  # (pasta no servidor, prefixo dos arquivos, subpasta de dados/backups, pasta no Google Drive)
    ("/opt/prospeccao/dados/backups", "nuvem_", "", "Prospeccao"),
    # as chaves do servidor (SECRET_KEY, CHAVE_CRIPTOGRAFIA...), com a cópia da Prospecção (fazer_backup.guardar_chaves)
    ("/opt/prospeccao/dados/backups", "chaves_", "", "Prospeccao"),
    ("/opt/whatsapp-leads/dados/backups", "whatsapp_", "whatsapp-leads", "WhatsApp Leads"),
    # API de licenças do Assinador MS (cópia a cada 6 h, mesma senha e mesmo formato; assinador-ms/api_licencas)
    ("/var/backups/assinador-licencas", "licencas_", "assinador-licencas", "Assinador Licencas"),
)
PASTA_NO_DRIVE = "Backup Sistema MS"
FICAM = 14
ULTIMAS = 3  # as mais novas de cada sistema, a cada vez: cobre o computador desligado por 2 dias
PEDACO = ".parcial"  # baixando ou copiando para o Drive: só vira o nome final inteira
MARCA_NO_SERVIDOR = "/var/lib/ms-manutencao/copias_fora.ok"  # o Drive tem as mais novas (conferida no servidor)


def programa(nome: str) -> str:
    """ssh/scp do Git (aceita a chave como está no disco) ou o do Windows."""
    for pasta in (r"C:\Program Files\Git\usr\bin", r"C:\Windows\System32\OpenSSH"):
        caminho = Path(pasta) / f"{nome}.exe"
        if caminho.is_file():
            return str(caminho)
    return nome


def opcoes() -> list[str]:
    return ["-i", str(CHAVE), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=20"]


def ip_do_servidor() -> str:
    """SERVIDOR_IP de dados/agendador.txt ("" sem ele). O redefinir_senha.py também entra no servidor por aqui."""
    arquivo = RAIZ / "dados" / "agendador.txt"
    if not arquivo.is_file():
        return ""
    for linha in arquivo.read_text(encoding="utf-8-sig").splitlines():
        if linha.startswith("SERVIDOR_IP="):
            return linha.split("=", 1)[1].strip()
    return ""


def pasta_do_drive() -> Path | None:
    """A pasta das cópias no Google Drive para computador ("<letra>:\\Meu Drive\\Backup Sistema MS", a mesma do
    computador da MS). None = o Google Drive não está instalado ou não está aberto."""
    for letra in "GHIJKLMNOPQRSTUVWXYZ":
        for nome in ("Meu Drive", "My Drive"):
            drive = Path(f"{letra}:/{nome}")
            if drive.is_dir():
                return drive / PASTA_NO_DRIVE
    return None


def limpar(pasta: Path, prefixo: str) -> None:
    """Fica com as FICAM cópias mais novas daquele sistema."""
    for antiga in sorted(pasta.glob(f"{prefixo}*.cripto"), reverse=True)[FICAM:]:
        antiga.unlink(missing_ok=True)


def tamanho(arquivo: Path) -> int | None:
    try:
        return arquivo.stat().st_size
    except OSError:
        return None


def apagar_pedacos(pasta: Path) -> None:
    """Os pedaços de uma rodada que parou no meio (computador desligado, internet caída)."""
    for pedaco in pasta.glob(f"*{PEDACO}"):
        pedaco.unlink(missing_ok=True)


def baixar(ip: str, caminho: str, destino: Path, esperado: int) -> str:
    """Baixa para <nome>.parcial e só troca para o nome final se chegou inteira (o tamanho do servidor).
    '' = baixou; senão o erro."""
    parcial = destino.with_name(destino.name + PEDACO)
    try:
        b = subprocess.run([programa("scp"), *opcoes(), f"root@{ip}:{caminho}", str(parcial)],
                           capture_output=True, text=True, timeout=600)
        erro = (b.stderr.strip()[:200] or f"o scp saiu com o código {b.returncode}") if b.returncode else ""
    except subprocess.TimeoutExpired:
        erro = "o download não terminou em 10 minutos (internet lenta?)"
    if not erro and tamanho(parcial) != esperado:
        erro = f"chegou com {tamanho(parcial) or 0} de {esperado} bytes"
    if erro:
        parcial.unlink(missing_ok=True)
        return erro
    parcial.replace(destino)
    return ""


def copiar_para_o_drive(origem: Path, destino: Path) -> None:
    """Copia com o nome .parcial e troca no fim: o Drive nunca recebe uma cópia pela metade com o nome final."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(destino.name + PEDACO)
    try:
        shutil.copy2(origem, parcial)
        parcial.replace(destino)
    finally:
        parcial.unlink(missing_ok=True)


def main(argumentos: list[str] | None = None) -> int:
    linha = argparse.ArgumentParser(description="Baixa as cópias do servidor e manda para o Google Drive.")
    linha.add_argument("--ultimas", type=int, default=ULTIMAS,
                       help=f"quantas cópias mais novas de cada sistema (padrão {ULTIMAS}, no máximo {FICAM})")
    quantas = max(1, min(linha.parse_args(argumentos).ultimas, FICAM))
    ip = ip_do_servidor()
    if not ip:
        print("Falta SERVIDOR_IP em dados/agendador.txt. Nada foi feito.")
        return 1
    no_drive = pasta_do_drive()
    baixadas, erros = [], []
    if no_drive is None:
        erros.append('Google Drive: não achei o "Meu Drive" (o Google Drive para computador está aberto?). '
                     "As cópias ficaram só neste computador.")
    for remota, prefixo, subpasta, pasta_drive in SISTEMAS:
        local = RAIZ / "dados" / "backups" / subpasta
        drive = no_drive / pasta_drive if no_drive is not None else None
        try:  # as mais novas, com o tamanho de cada uma ("bytes caminho"), do mesmo ssh
            r = subprocess.run([programa("ssh"), *opcoes(), f"root@{ip}",
                                f"ls -1t {remota}/{prefixo}*.cripto 2>/dev/null | xargs -r stat -c '%s %n' "
                                f"| head -{quantas}"],
                               capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            erros.append(f"{prefixo}: o servidor não respondeu em 60 segundos")
            continue
        if r.returncode not in (0, 2) and r.stderr:
            erros.append(f"{prefixo}: {r.stderr.strip()[:200]}")
            continue
        local.mkdir(parents=True, exist_ok=True)
        apagar_pedacos(local)
        try:
            if drive is not None and drive.is_dir():
                apagar_pedacos(drive)
        except OSError as erro:
            erros.append(f"Google Drive: {str(erro)[:200]}")
        for item in [l.strip() for l in r.stdout.splitlines() if l.strip()]:
            bytes_, _, caminho = item.partition(" ")
            if not bytes_.isdigit() or not caminho:
                erros.append(f"{prefixo}: resposta inesperada do servidor ({item[:80]})")
                continue
            esperado, nome = int(bytes_), caminho.rsplit("/", 1)[-1]
            destino = local / nome
            if tamanho(destino) not in (None, esperado):
                destino.unlink(missing_ok=True)  # pela metade (de antes da revisão de 05/12/2026): baixa de novo
            ja_no_drive = drive is not None and tamanho(drive / nome) == esperado
            if not destino.is_file() and not ja_no_drive:
                erro = baixar(ip, caminho, destino, esperado)
                if erro:
                    erros.append(f"{nome}: {erro}")
                    continue
                baixadas.append(nome)
            if drive is not None and not ja_no_drive:
                try:
                    copiar_para_o_drive(destino, drive / nome)
                except OSError as erro:
                    erros.append(f"Google Drive: {str(erro)[:200]}")
        if drive is not None:
            try:
                limpar(drive, prefixo)
            except OSError as erro:
                erros.append(f"Google Drive: {str(erro)[:200]}")
        limpar(local, prefixo)
    if not erros:  # o Drive tem as mais novas de todos: o servidor fica sabendo (a conferência diária avisa sem ela)
        pasta_da_marca = MARCA_NO_SERVIDOR.rsplit("/", 1)[0]
        try:
            m = subprocess.run([programa("ssh"), *opcoes(), f"root@{ip}",
                                f"mkdir -p {pasta_da_marca} && touch {MARCA_NO_SERVIDOR}"],
                               capture_output=True, text=True, timeout=60)
            if m.returncode:
                erros.append(f"Marca no servidor (código {m.returncode}): {m.stderr.strip()[:200]}")
        except subprocess.TimeoutExpired:
            erros.append("Marca no servidor: o servidor não respondeu em 60 segundos")
    print(f"Baixadas: {', '.join(baixadas) or 'nenhuma nova'}.")
    for erro in erros:
        print("ERRO", erro)
    return 1 if erros else 0


if __name__ == "__main__":
    sys.exit(main())
