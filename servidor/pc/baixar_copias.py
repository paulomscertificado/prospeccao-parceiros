"""Baixa do servidor (Hostinger) as cópias de segurança dos últimos dias, da Prospecção, do WhatsApp Leads e do banco
de licenças do Assinador MS (desde 26/11/2026), guarda neste computador e manda para o Google Drive, como era antes da
migração. Assim sempre existe uma cópia FORA do servidor.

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
já está no Drive não é baixado de novo.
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
    ("/opt/whatsapp-leads/dados/backups", "whatsapp_", "whatsapp-leads", "WhatsApp Leads"),
    # API de licenças do Assinador MS (cópia a cada 6 h, mesma senha e mesmo formato; assinador-ms/api_licencas)
    ("/var/backups/assinador-licencas", "licencas_", "assinador-licencas", "Assinador Licencas"),
)
PASTA_NO_DRIVE = "Backup Sistema MS"
FICAM = 14
ULTIMAS = 3  # as mais novas de cada sistema, a cada vez: cobre o computador desligado por 2 dias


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
        r = subprocess.run([programa("ssh"), *opcoes(), f"root@{ip}",
                            f"ls -1t {remota}/{prefixo}*.cripto 2>/dev/null | head -{quantas}"],
                           capture_output=True, text=True, timeout=60)
        if r.returncode not in (0, 2) and r.stderr:
            erros.append(f"{prefixo}: {r.stderr.strip()[:200]}")
            continue
        local.mkdir(parents=True, exist_ok=True)
        for caminho in [l.strip() for l in r.stdout.splitlines() if l.strip()]:
            nome = caminho.rsplit("/", 1)[-1]
            destino = local / nome
            ja_no_drive = drive is not None and (drive / nome).is_file()
            if not destino.is_file() and not ja_no_drive:
                b = subprocess.run([programa("scp"), *opcoes(), f"root@{ip}:{caminho}", str(destino)],
                                   capture_output=True, text=True, timeout=600)
                if b.returncode != 0:
                    erros.append(f"{nome}: {b.stderr.strip()[:200]}")
                    destino.unlink(missing_ok=True)
                    continue
                baixadas.append(nome)
            if drive is not None and not ja_no_drive:
                try:
                    drive.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(destino, drive / nome)
                except OSError as erro:
                    erros.append(f"Google Drive: {str(erro)[:200]}")
        if drive is not None:
            try:
                limpar(drive, prefixo)
            except OSError as erro:
                erros.append(f"Google Drive: {str(erro)[:200]}")
        limpar(local, prefixo)
    print(f"Baixadas: {', '.join(baixadas) or 'nenhuma nova'}.")
    for erro in erros:
        print("ERRO", erro)
    return 1 if erros else 0


if __name__ == "__main__":
    sys.exit(main())
