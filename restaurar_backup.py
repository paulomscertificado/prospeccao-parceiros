"""Volta uma cópia de segurança para o banco do sistema.

Só para emergência (dados apagados por engano, banco corrompido). APAGA o que está no banco hoje e coloca a
cópia no lugar. A base da Receita fica como está (ela não vai no backup).
Aceita as cópias criptografadas (nuvem_AAAA-MM-DD.db.cripto, desde 11/2026) e as antigas abertas (.db), da pasta
dados/backups e da pasta fora do computador (Google Drive). A senha vem de dados/senha_backup.txt; sem ela, o
script pede para digitar a senha guardada.
Uso: dois cliques em restaurar_backup.bat. Pergunta onde, qual cópia usar e pede para digitar SIM:
- 1 = sistema na internet (padrão): entra no servidor (o mesmo acesso das cópias de segurança: SERVIDOR_IP de
  dados/agendador.txt e a chave ~/.ssh/ms_servidor) e roda lá o servidor/restaurar_backup.sh, que para o site, o
  relógio e o WhatsApp Leads, volta uma das cópias do servidor e religa o que estava ligado. As perguntas vêm de lá.
- 2 = cópia deste computador (o banco local, dados/banco.db): para olhar uma cópia antiga sem mexer no sistema no ar.
Até 04/12/2026 o programa voltava a cópia no banco do dados/supabase.txt, o Supabase antigo (de reserva desde
17/11/2026), e o sistema no ar continuava sem os dados.
O que o servidor/restaurar_backup.sh roda lá, como o usuário do sistema:
    python servidor/com_configuracoes.py /etc/prospeccao/ambiente restaurar_backup.py --aqui [--conferir]
"""

import argparse
import getpass
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

from app import config
from enviar_para_nuvem import copiar, esvaziar
from fazer_backup import (EXTENSAO, FORA_DO_BACKUP, PASTA, SenhaErrada, copias, descriptografar, motor_da_nuvem,
                          pasta_fora_do_pc, senha_do_backup)

RAIZ = Path(__file__).resolve().parent
NO_SERVIDOR = "bash /opt/prospeccao/servidor/restaurar_backup.sh"
PELA_METADE = 3  # saída quando a cópia começou a voltar e parou: o restaurar_backup.sh deixa o relógio desligado


def restaurar(arquivo: Path, destino, avisar=print, senha: str = "", antes_de_apagar=None) -> dict[str, int]:
    """Coloca a cópia no banco `destino` (apaga o que havia nele, menos a base da Receita). `antes_de_apagar` roda
    logo antes de o banco começar a ser esvaziado: um erro antes dele (senha, disco cheio ao abrir a cópia) não mudou
    nada no banco."""
    aberta = arquivo
    temporaria = None
    if arquivo.name.endswith(EXTENSAO):
        temporaria = PASTA / f"restaurando_{arquivo.name.removesuffix(EXTENSAO)}"
        PASTA.mkdir(parents=True, exist_ok=True)
        descriptografar(arquivo, temporaria, senha or senha_do_backup(criar=False))
        aberta = temporaria
    origem = create_engine(f"sqlite:///{aberta.as_posix()}")
    try:
        if antes_de_apagar is not None:
            antes_de_apagar()
        esvaziar(destino, pular=FORA_DO_BACKUP)
        contagem = copiar(origem, destino, avisar=avisar, pular=FORA_DO_BACKUP)
        _reabrir_conversas(destino)
        return contagem
    finally:
        origem.dispose()
        if temporaria is not None:
            temporaria.unlink(missing_ok=True)


def _reabrir_conversas(destino) -> None:
    """As conversas do WhatsApp não vão no backup (são cópia das do WhatsApp Leads, que tem o próprio). Se o banco
    restaurado tem menos conversas do que a configuração diz já ter recebido, o marcador volta para a maior que ficou
    e o WhatsApp Leads manda de novo o que falta (as repetidas são ignoradas: api._guardar_conversas)."""
    with destino.begin() as d:
        if not inspect(destino).has_table("mensagens_whatsapp"):
            return
        maior = d.execute(text("SELECT COALESCE(MAX(id_wl), 0) FROM mensagens_whatsapp")).scalar() or 0
        atual = d.execute(text("SELECT valor FROM configuracoes WHERE chave = 'wl_conv_ultimo_id'")).scalar()
        if atual is not None and str(atual).strip().isdigit() and int(atual) > maior:
            d.execute(text("UPDATE configuracoes SET valor = :v WHERE chave = 'wl_conv_ultimo_id'"), {"v": str(maior)})


def escolher_onde() -> str:
    resposta = input("Onde? 1 = sistema na internet (padrão), 2 = cópia deste computador: ").strip() or "1"
    return "servidor" if resposta == "1" else "aqui"


def no_servidor(so_conferir: bool = False) -> int:
    """Opção 1: entra no servidor e roda lá a restauração (servidor/restaurar_backup.sh)."""
    if str(RAIZ / "servidor" / "pc") not in sys.path:
        sys.path.insert(0, str(RAIZ / "servidor" / "pc"))
    import entrar_no_servidor

    return entrar_no_servidor.rodar(NO_SERVIDOR + (" --conferir" if so_conferir else ""))


def banco_daqui():
    """O banco de onde o programa está rodando: no servidor (com as configurações do site), o do sistema no ar; num
    computador, só a cópia local (SQLite, dados/banco.db). None = nenhum dos dois. Nunca o dados/supabase.txt."""
    if config.NA_NUVEM and config.DATABASE_URL.startswith("postgresql"):
        return motor_da_nuvem(config.DATABASE_URL)
    if not config.NA_NUVEM and config.DATABASE_URL.startswith("sqlite"):
        return create_engine(config.DATABASE_URL)
    return None


def conferir(destino) -> int:
    """--conferir: o banco abre? quantas cópias há? Não muda nada (é o que se roda depois de publicar)."""
    try:
        with destino.connect() as con:
            usuarios = con.execute(text("SELECT COUNT(*) FROM usuarios")).scalar()
    except Exception as erro:  # noqa: BLE001 - só conferindo: mostra o motivo e para
        print(f"O banco não abriu: {str(erro).splitlines()[0][:200]}. Nada foi mudado.")
        return 1
    lista = copias(PASTA)
    print(f"O banco respondeu ({usuarios} usuários). Cópias em {PASTA}: {len(lista)}"
          + (f", a mais nova de {lista[0].name[6:16]}" if lista else "")
          + (". A senha das cópias está no lugar." if senha_do_backup(criar=False) else ". FALTA a senha das cópias.")
          + " Nada foi mudado.")
    return 0


def main(argumentos: list[str] | None = None) -> int:
    opcoes = argparse.ArgumentParser(description="Volta uma cópia de segurança para o banco do sistema.")
    opcoes.add_argument("--aqui", action="store_true", help="no banco de onde está rodando, sem perguntar onde")
    opcoes.add_argument("--conferir", action="store_true", help="só confere se o banco abre e lista as cópias")
    args = opcoes.parse_args(argumentos)
    if not args.aqui and escolher_onde() == "servidor":
        return no_servidor(so_conferir=args.conferir)
    destino = banco_daqui()
    if destino is None:
        print("Aqui só dá para voltar a cópia no banco deste computador (dados/banco.db), e este computador usa outro "
              "banco (DATABASE_URL no .env). Para o sistema na internet, escolha a opção 1. Nada foi feito.")
        return 1
    if args.conferir:
        return conferir(destino)
    para, onde = (("o sistema no ar", "no sistema no ar") if config.NA_NUVEM else
                  ("a cópia deste computador (dados/banco.db)", "na cópia deste computador (dados/banco.db)"))
    print(f"Voltar uma cópia de segurança para {para}\n")
    fora = pasta_fora_do_pc()
    lista = [(c, "no servidor" if config.NA_NUVEM else "neste computador") for c in copias(PASTA)]
    lista += [(c, "fora do computador") for c in copias(fora)] if fora else []
    if not lista:
        print(f"Nenhuma cópia encontrada em {PASTA}" + (f" nem em {fora}" if fora else "") + ". Nada foi feito.")
        return 1
    for n, (c, lugar) in enumerate(lista, start=1):
        tipo = "criptografada" if c.name.endswith(EXTENSAO) else "aberta (antiga)"
        print(f"  {n}) {c.name[6:16]}  {c.stat().st_size / 1_000_000:.1f} MB  {tipo}, {lugar}")
    escolha = input("\nNúmero da cópia (Enter = a primeira da lista): ").strip() or "1"
    if not escolha.isdigit() or not 1 <= int(escolha) <= len(lista):
        print("Número inválido. Nada foi feito.")
        return 1
    arquivo = lista[int(escolha) - 1][0]
    senha = ""
    if arquivo.name.endswith(EXTENSAO):
        senha = senha_do_backup(criar=False) or getpass.getpass("Digite a senha das cópias (não aparece na tela): ")
    print(f"\nATENÇÃO: tudo o que está hoje {onde} (menos a base da Receita) será APAGADO e trocado "
          f"pela cópia de {arquivo.name[6:16]}. O que foi feito depois dessa data se perde.")
    if input("Para continuar, digite SIM: ").strip() != "SIM":
        print("Nada foi feito.")
        return 0
    inicio = time.time()
    # no servidor, o restaurar_backup.sh passa o arquivo que marca "a cópia começou a voltar", criado só logo antes de
    # o banco começar a ser apagado. Se ele sobrar com o nome da cópia (erro, Ctrl+C ou a conexão caiu no meio), o
    # banco pode ter ficado pela metade; com "inteira", a cópia voltou. Nos dois casos o roteiro deixa o relógio
    # desligado (revisão de 05/12/2026: as tarefas voltam como pendentes e o relógio mandaria de novo o que já saiu).
    marca = Path(os.environ["PP_MARCA_RESTAURACAO"]) if os.environ.get("PP_MARCA_RESTAURACAO") else None
    apagando = []

    def antes_de_apagar() -> None:
        if marca:
            marca.write_text(arquivo.name, encoding="utf-8")
        apagando.append(True)

    try:
        contagem = restaurar(arquivo, destino, senha=senha, antes_de_apagar=antes_de_apagar)
    except SenhaErrada as erro:  # a senha é conferida antes de apagar qualquer coisa
        if marca:
            marca.unlink(missing_ok=True)
        print(f"{erro} Nada foi feito.")
        return 1
    except Exception as erro:  # noqa: BLE001 - mostra o motivo; o que foi mudado depende de onde parou
        motivo = str(erro).splitlines()[0][:200] if str(erro) else type(erro).__name__
        if not apagando:  # parou antes de esvaziar o banco (senha errada, disco cheio ao abrir a cópia...)
            if marca:
                marca.unlink(missing_ok=True)
            print(f"\nA cópia não voltou ({motivo}). Nada foi mudado no banco.")
            return 1
        print(f"\nA cópia NÃO voltou inteira ({motivo}). O banco pode ter ficado pela metade: "
              "rode de novo a restauração (a mesma cópia ou outra).")
        return PELA_METADE
    if marca:  # para o roteiro: voltou inteira; a 2ª linha é a hora da cópia (o que saiu depois dela volta pendente)
        feita = datetime.fromtimestamp(arquivo.stat().st_mtime)
        marca.write_text(f"inteira\n{feita:%d/%m/%Y às %H:%M}\n", encoding="utf-8")
    print(f"\nPronto em {(time.time() - inicio) / 60:.1f} min: {contagem.get('leads', 0)} leads, "
          f"{contagem.get('usuarios', 0)} usuários.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
