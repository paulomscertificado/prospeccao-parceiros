"""Entra no servidor do sistema para rodar lá o que mexe no sistema no ar (o banco só aceita conexões do próprio
servidor): o restaurar_backup.py (voltar uma cópia; servidor/restaurar_backup.sh) e o exportar_ar.py/apagar_ar.py
(dados de uma marca, LGPD; servidor/dados_da_marca.sh). Desde 04/12/2026.

Usa o mesmo acesso das cópias de segurança (SERVIDOR_IP de dados/agendador.txt e a chave ~/.ssh/ms_servidor:
baixar_copias.py). O ssh abre um terminal (-t): as perguntas do programa vêm do servidor e as respostas são digitadas
aqui. O redefinir_senha.py faz o mesmo pelo servidor/redefinir_senha.sh.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import baixar_copias as acesso


def rodar(comando: str) -> int:
    """Roda o comando no servidor, como root, com terminal. 1 = sem o acesso; 255 = o ssh não entrou."""
    ip = acesso.ip_do_servidor()
    if not ip or not acesso.CHAVE.is_file():
        falta = "o SERVIDOR_IP no arquivo dados/agendador.txt" if not ip else f"a chave do servidor ({acesso.CHAVE})"
        print(f"Este computador não tem o acesso ao servidor do sistema: falta {falta}. Nada foi mudado.")
        print("Use o computador que baixa as cópias de segurança do sistema, ou peça ajuda ao suporte.")
        return 1
    print(f"Entrando no servidor do sistema ({ip}). As perguntas a seguir vêm de lá.", flush=True)
    resultado = subprocess.run([acesso.programa("ssh"), "-t", *acesso.opcoes(), f"root@{ip}", comando])
    if resultado.returncode == 255:  # o ssh não entrou (internet, endereço ou chave)
        print("Não consegui entrar no servidor. Confira a internet deste computador e tente de novo. Nada foi mudado.")
    return resultado.returncode


def baixar(remoto: str, destino: Path) -> bool:
    """Traz um arquivo do servidor (scp) para `destino`. False = não deu (o que veio pela metade é apagado)."""
    ip = acesso.ip_do_servidor()
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run([acesso.programa("scp"), *acesso.opcoes(), f"root@{ip}:{remoto}", str(destino)],
                           capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        destino.unlink(missing_ok=True)
        print(f"Não consegui baixar {remoto}: demorou demais.")
        return False
    if r.returncode != 0:
        destino.unlink(missing_ok=True)
        print(f"Não consegui baixar {remoto}: {(r.stderr or '').strip()[:200]}")
    return r.returncode == 0
