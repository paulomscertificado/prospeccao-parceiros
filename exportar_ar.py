"""Exporta os dados de UMA AR para um arquivo criptografado (white label, Fase 6; LGPD: a AR é a controladora dos dados
dela e pode pedir a cópia, por exemplo ao sair da plataforma). Nada é apagado aqui (para isso, depois: apagar_ar.py).

Uso: python exportar_ar.py <apelido da AR> [--nuvem]   (sem --nuvem: o banco de TESTE)
O arquivo sai em dados/exportacoes/ar_<apelido>_<AAAA-MM-DD>.db.cripto, fechado com a senha digitada (entregue a senha
à AR por outro caminho, nunca junto do arquivo). Dentro: um banco SQLite só com as linhas da AR.
--nuvem = o sistema no ar (04/12/2026): entra no servidor (servidor/pc/entrar_no_servidor.py) e roda lá o
servidor/dados_da_marca.sh, que exporta do banco do servidor (as perguntas vêm de lá), e traz o arquivo para o
dados/exportacoes deste computador. Uma cópia fica no servidor, em /opt/prospeccao/dados/exportacoes: o apagar_ar.py
de lá exige a de hoje. Até 04/12/2026 o --nuvem usava o dados/supabase.txt, o Supabase antigo de reserva.
--aqui: o banco de onde está rodando (DATABASE_URL das configurações); é o que o servidor/dados_da_marca.sh usa.
"""
from __future__ import annotations

import getpass
import os
import re
import sys
import time
from datetime import date
from pathlib import Path

import migrar_ar

PASTA = migrar_ar.PASTA_DADOS / "exportacoes"
RAIZ = Path(__file__).resolve().parent
NO_SERVIDOR = "bash /opt/prospeccao/servidor/dados_da_marca.sh"
PASTA_NO_SERVIDOR = "/opt/prospeccao/dados/exportacoes"
APELIDO = re.compile(r"[a-z0-9][a-z0-9-]*")  # o mesmo que o dados_da_marca.sh aceita


def arquivo_de(slug: str, dia: date | None = None) -> Path:
    return PASTA / f"ar_{slug}_{(dia or date.today()).isoformat()}.db.cripto"


def no_servidor(acao: str, slug: str) -> int:
    """--nuvem num computador: exporta (ou apaga) a marca no banco do servidor, por ssh -t (dados_da_marca.sh)."""
    if not APELIDO.fullmatch(slug):
        print("Apelido de marca inválido: só letras minúsculas, números e hífen (ex.: grupo-certy). Nada foi feito.")
        return 1
    if str(RAIZ / "servidor" / "pc") not in sys.path:
        sys.path.insert(0, str(RAIZ / "servidor" / "pc"))
    import entrar_no_servidor

    codigo = entrar_no_servidor.rodar(f"{NO_SERVIDOR} {acao} {slug}")
    if codigo == 0 and acao == "exportar":
        local = arquivo_de(slug)
        if not entrar_no_servidor.baixar(f"{PASTA_NO_SERVIDOR}/{local.name}", local):
            print(f"O arquivo exportado ficou só no servidor ({PASTA_NO_SERVIDOR}/{local.name}): rode de novo ou "
                  "peça ajuda ao suporte para trazê-lo.")
            return 1
        print(f"Arquivo trazido para este computador: {local}")
    return codigo


def _banco(args: list[str]) -> str:
    """Endereço do banco escolhido: o de TESTE (dados/supabase_teste.txt) ou, com --aqui, o do lugar onde está rodando
    (no servidor, o do sistema no ar). Nunca o dados/supabase.txt (o Supabase antigo, de reserva). Vazio = não dá."""
    if "--aqui" in args:
        url = os.environ.get("DATABASE_URL", "")
        if not url:
            print("Não achei o banco do sistema (DATABASE_URL) nas configurações. Nada foi feito.")
        return url
    url = migrar_ar.endereco(migrar_ar.ARQUIVOS["teste"])
    if not url:
        print(f"Não achei o endereço do banco em {migrar_ar.ARQUIVOS['teste']}. Nada foi feito.")
        return ""
    if migrar_ar.mesmo_banco(url, migrar_ar.endereco(migrar_ar.RESERVA)):
        print("O banco de TESTE é o mesmo do Supabase antigo (dados/supabase.txt, a reserva). Nada foi feito.")
        return ""
    return url


def main(args: list[str], senha: str = "") -> int:
    slug = next((a for a in args if not a.startswith("--")), "").strip().lower()
    if not slug:
        print(__doc__)
        return 1
    if "--nuvem" in args and "--aqui" not in args:
        return no_servidor("exportar", slug)
    url = _banco(args)
    if not url:
        return 1
    os.environ["DATABASE_URL"] = url
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from sqlalchemy import create_engine, select

    from app import ars
    from app.banco import motor
    from app.modelos import Tenant
    from fazer_backup import criptografar

    with motor.connect() as con:
        ar = con.execute(select(Tenant.id, Tenant.nome).where(Tenant.slug == slug)).first()
    if ar is None:
        print(f"Não existe AR com o apelido {slug}. Nada foi feito.")
        return 1
    if not senha:
        senha = getpass.getpass(f"Senha para fechar o arquivo da {ar.nome} (mínimo 10 caracteres; não aparece): ")
        if getpass.getpass("Digite a senha de novo: ") != senha:
            print("As senhas não conferem. Nada foi feito.")
            return 1
    if len(senha) < 10:
        print("A senha precisa ter pelo menos 10 caracteres. Nada foi feito.")
        return 1
    PASTA.mkdir(parents=True, exist_ok=True)
    aberto = PASTA / f"exportando_{slug}.db"
    aberto.unlink(missing_ok=True)
    inicio = time.time()
    destino = create_engine(f"sqlite:///{aberto.as_posix()}")
    try:
        contagem = ars.exportar(motor, ar.id, destino)
    finally:
        destino.dispose()
    final = arquivo_de(slug)
    try:
        criptografar(aberto, final, senha)
    finally:
        aberto.unlink(missing_ok=True)  # nada fica aberto no computador
    print(f"\nDados da {ar.nome} exportados em {(time.time() - inicio) / 60:.1f} min: {final}")
    for tabela, n in contagem.items():
        if n:
            print(f"  {tabela:<24} {n:,}".replace(",", "."))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
