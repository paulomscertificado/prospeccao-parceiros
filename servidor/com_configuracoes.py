"""Roda um programa do sistema com as configurações do site (/etc/prospeccao/ambiente, o EnvironmentFile do
prospeccao.service), lidas como o systemd lê (redefinir_senha.ler_configuracoes), ANTES de o programa carregar o
sistema: o app lê as configurações ao ser carregado e, sem elas, abriria um banco vazio no próprio servidor e criaria
chaves novas em dados/ (04/12/2026).

Usado pelos roteiros que o computador chama por ssh -t, sempre como o usuário do sistema (runuser -u prospeccao):
servidor/restaurar_backup.sh e servidor/dados_da_marca.sh. Uso:
    python servidor/com_configuracoes.py /etc/prospeccao/ambiente <programa> [argumentos...]
"""
from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
PROGRAMAS = ("restaurar_backup.py", "exportar_ar.py", "apagar_ar.py")  # só estes: nada de rodar qualquer arquivo


def main(argumentos: list[str]) -> int:
    if len(argumentos) < 2 or argumentos[1] not in PROGRAMAS:
        print(f"Uso: com_configuracoes.py <arquivo das configurações> <{' | '.join(PROGRAMAS)}> [argumentos]. "
              "Nada foi mudado.")
        return 1
    arquivo, programa, *resto = argumentos
    if str(RAIZ) not in sys.path:
        sys.path.insert(0, str(RAIZ))
    from redefinir_senha import ler_configuracoes  # só biblioteca padrão e dotenv: não carrega o sistema

    try:
        valores = ler_configuracoes(arquivo)
    except OSError as erro:
        print(f"Não consegui ler as configurações do sistema ({erro}). Nada foi mudado.")
        return 1
    if not valores.get("DATABASE_URL"):
        print(f"Não achei o banco do sistema (DATABASE_URL) em {arquivo}. Nada foi mudado.")
        return 1
    os.environ.update(valores)
    sys.argv = [str(RAIZ / programa), *resto]
    runpy.run_path(str(RAIZ / programa), run_name="__main__")  # o sys.exit do programa vira a saída deste
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
