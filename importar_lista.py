"""Importa uma lista de empresas exportada da CNPJá (.xlsx) no banco DESTE computador (dados/banco.db).

No sistema na internet a lista entra pela tela Configurações > Integrações > Listas de empresas: desde 04/12/2026 o
servidor aceita arquivos de até 50 MB (o limite de 4 MB era da Vercel), e o banco do sistema só aceita conexões do
próprio servidor. Até 04/12/2026 este programa gravava no banco do dados/supabase.txt, o Supabase antigo de reserva,
e dizia que a lista estava no sistema.

Uso: python importar_lista.py "C:\\caminho\\arquivo.xlsx" "nome da lista" --local
Sem o --local (dois cliques em importar_lista.bat) ele só explica isso.
"""

import sys
import time
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app import bases_importadas, config, modelos  # noqa: F401  (registra as tabelas)
from app.banco import Base

PELA_TELA = ("No sistema na internet, a lista entra pela tela: Configurações > Integrações > Listas de empresas "
             "(arquivo de até 50 MB, como a lista de 24 MB).")


def perguntar(texto: str, padrao: str = "") -> str:
    resposta = input(f"{texto}{f' [{padrao}]' if padrao else ''}: ").strip().strip('"')
    return resposta or padrao


def main() -> int:
    argumentos = [a for a in sys.argv[1:] if not a.startswith("--")]
    local = "--local" in sys.argv
    print("=" * 60)
    print(" Importar lista de empresas da CNPJá")
    print("=" * 60)
    if not local:
        print(f"\n{PELA_TELA}\n\nPara importar só na cópia deste computador: "
              "python importar_lista.py \"arquivo.xlsx\" \"nome da lista\" --local\nNada foi feito.")
        return 1
    caminho = argumentos[0] if argumentos else perguntar("Arraste aqui o arquivo .xlsx da CNPJá e aperte Enter")
    arquivo = Path(caminho.strip().strip('"'))
    if not arquivo.is_file() or arquivo.suffix.lower() != ".xlsx":
        print(f"\nNão achei o arquivo .xlsx: {arquivo}\nConfira o caminho e tente de novo.")
        return 1
    nome = argumentos[1] if len(argumentos) > 1 else perguntar("Nome da lista", "contabilidades e adm cond PE & MG")

    from app.banco import motor
    destino, onde = motor, "neste computador"
    Base.metadata.create_all(destino, tables=[bases_importadas.BaseDados.__table__,
                                              bases_importadas.EmpresaBase.__table__])
    print(f"\nLendo {arquivo.name} (pode levar 1 a 2 minutos)...")
    inicio = time.monotonic()
    with sessionmaker(bind=destino)() as db:
        try:
            resumo = bases_importadas.importar(db, nome, str(arquivo), arquivo.name)
            db.commit()
        except bases_importadas.ErroImportacao as erro:
            print(f"\n{erro}")
            return 1
    print(f"\nPronto ({time.monotonic() - inicio:.0f} s). Lista \"{resumo['nome']}\" {onde}:")
    print(f"  {resumo['importadas']} empresas ativas importadas")
    if resumo["inativas"]:
        print(f"  {resumo['inativas']} inativas/suspensas ficaram de fora")
    if resumo["repetidas"]:
        print(f"  {resumo['repetidas']} repetidas ignoradas")
    print("\nNa cópia deste computador (iniciar.bat), ela aparece para escolher em Nova campanha e em Encontrar novos "
          f"parceiros. {PELA_TELA}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
