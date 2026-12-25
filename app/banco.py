"""Conexão com o banco (SQLite local ou PostgreSQL em produção) e configurações gravadas no banco."""

import asyncio
import hashlib
import json
import logging
import re
import threading
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
from weakref import WeakKeyDictionary

from fastapi import Depends
from sqlalchemy import create_engine, event, select, update
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from . import config


class Base(DeclarativeBase):
    pass


def _criar_motor(fixas: int, extras: int):
    """Um motor com as conexões dele: `fixas` ficam abertas e `extras` abrem e fecham conforme o movimento."""
    # hide_parameters: a consulta que falha vai para o registro do servidor sem os dados dela (nomes, telefones, conversas)
    opcoes = {"pool_pre_ping": True, "pool_size": fixas, "max_overflow": extras, "hide_parameters": True}
    if not config.DATABASE_URL.startswith("sqlite"):
        # Sem "prepared statements": o pooler do Supabase (porta 6543, modo transação) não aceita.
        return create_engine(config.DATABASE_URL, pool_recycle=300, connect_args={"prepare_threshold": None}, **opcoes)
    novo = create_engine(config.DATABASE_URL, connect_args={"check_same_thread": False, "timeout": 30}, **opcoes)

    @event.listens_for(novo, "connect")
    def _ajustar_sqlite(conexao, _):
        cur = conexao.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    return novo


# Dois grupos de conexões (23/12/2026). Cada tela segura a dela até a resposta sair e, no meio, abre outra por pouco
# tempo (o topo da página em web.tela, um sessao()). Com um grupo só, 8 telas no mesmo instante pegavam as 8 conexões e
# cada uma ficava esperando a segunda, que só outra tela soltaria: 30 s paradas e erro. A segunda vem agora do outro
# grupo, e quem está com uma dele nunca espera por uma das telas (docs/arquitetura.md, "Conexões com o banco").
# O PostgreSQL do servidor aceita 60 (servidor/instalar_servidor.sh): 2 processos x 18, 10 das licenças do Assinador e
# o resto para as cópias, a manutenção e os roteiros.
CONEXOES_DAS_TELAS = 4, 6  # fixas e extras
motor = _criar_motor(3, 5)  # sessao() e FabricaSessao(): rotinas, segundo plano e o topo das telas
motor_das_telas = _criar_motor(*CONEXOES_DAS_TELAS)  # obter_db: a sessão de cada pedido
FabricaSessao = sessionmaker(bind=motor, expire_on_commit=False)
_filas: WeakKeyDictionary = WeakKeyDictionary()  # a fila dos pedidos de cada laço do asyncio (no servidor, um por processo)


async def _vez_do_pedido():
    """Entram tantos pedidos quantas são as conexões das telas. Os outros esperam aqui, sem segurar nada: esperando a
    conexão, eles ocupavam todas as linhas de execução (40 por processo) e, com umas 50 telas juntas, não sobrava
    nenhuma para quem já tinha a conexão terminar (23/12/2026)."""
    fila = _filas.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(sum(CONEXOES_DAS_TELAS)))
    async with asyncio.timeout(30):  # o mesmo tempo que se espera por uma conexão
        await fila.acquire()
    try:
        yield
    finally:
        fila.release()


vez_do_pedido = asynccontextmanager(_vez_do_pedido)


def obter_db(_vez: None = Depends(_vez_do_pedido)):
    """Dependência do FastAPI: uma sessão do banco por pedido, na vez dele."""
    db = FabricaSessao(bind=motor_das_telas)
    try:
        yield db
    finally:
        db.close()


@contextmanager
def sessao(do_pedido: bool = False):
    """Para rotinas fora das telas (tarefas em segundo plano, scripts). do_pedido: para quem atende um pedido sem o
    obter_db (o webhook da Meta), com uma conexão das telas; antes, espere a vez (vez_do_pedido)."""
    db = FabricaSessao(bind=motor_das_telas) if do_pedido else FabricaSessao()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def agora() -> datetime:
    return datetime.now().replace(microsecond=0)


# ---------------------------------------------------------------- Configurações no banco

# White label, Fase 2 parte 2: as configurações que cada AR tem as suas (documento do plano, "Configurações: plataforma,
# AR ou pessoa"). Sem valor próprio, a AR usa o da plataforma (menos as de CHAVES_SO_DA_AR e CHAVES_DA_MARCA). As outras
# chaves são da plataforma: só o Admin Master muda (proteção dos números, alertas, módulos, base da Receita, estado da
# ponte...). A Renovação é de cada marca desde 24/11/2026 (cada uma com a sua planilha de clientes) e as Empresas novas
# desde 23/12/2026; delas, só a chave da CNPJá e a lista de exclusão (novas_lista_exclusao) são da plataforma, porque a
# conta é uma só.
# As que nunca caem no valor da plataforma (a AR sem valor próprio fica com o padrão da tela): a busca diária das
# Empresas novas (ligada ou não, horário, estados, dono, canais, arte e o que a tela guarda da última busca). A marca que
# ainda não configurou fica desligada e sem dono; o que valia para todas passou para a MS (empresas_novas_para_a_ms)
CHAVES_SO_DA_AR = frozenset({
    "novas_ativo", "novas_ufs", "novas_hora", "novas_maximo_dia", "novas_sem_individual", "novas_canais",
    "novas_dono_id", "novas_excluir_listas", "novas_visual_id", "novas_visual_canais", "novas_visual_toques",
    "novas_email_html", "novas_ultima_data", "novas_ultima_busca", "novas_ultimo_resultado", "novas_tentativas",
    # o teste A/B do 1º contato: ligado ou não, e a segunda versão (25/12/2026)
    "novas_teste_ab", "novas_mensagem_b",
    # deixar o sistema recomendar às outras marcas, sem números e sem o nome, o que esta aprendeu (24/12/2026)
    "aprendizado_compartilhar"})
CHAVES_DA_AR = CHAVES_SO_DA_AR | frozenset({
    "empresa_nome", "link_parceria", "texto_comissao", "programa_parceria", "limite_diario_whatsapp",
    "limite_diario_email", "horas_entre_contatos_whatsapp", "horas_entre_contatos_email", "pular_fim_de_semana",
    "alertas_vencimento", "dias_parceiro_parado", "dias_lead_parado", "dias_retencao_perdidos", "prioridade_canais",
    "limite_hora_email", "limite_hora_whatsapp", "limite_diario_campanha", "limite_diario_dominio",
    "horario_envio_inicio", "horario_envio_fim", "enviar_email_automatico", "sdr_resposta_automatica",
    "dias_sem_resposta", "enviar_whatsapp_automatico", "whatsapp_sozinho_padrao", "whatsapp_convite",
    "notificar_por_email", "score_pesos", "score_faixas", "receita_oculta", "feriados_locais",
    # Renovação pela API oficial (22/11/2026): cada marca liga a dela (valia para todas: ligada na MS, os avisos do
    # Grupo Certy, sem API oficial, ficariam parados esperando o número oficial)
    "renov_envio_oficial",
    "renov_agenda", "renov_agenda_usuario_id",  # o calendário do "Quero renovar" (23/11/2026): cada marca o seu
    # a página do site que desenha a arte do aviso (23/11/2026): cada marca a sua; só vale o valor próprio da AR
    # (renovacao.url_da_arte), nunca o da plataforma, para a arte de uma marca não ir com o aviso de outra
    "renov_arte_url",
    # quem assina e por qual número saem os avisos (23/11/2026): eram da plataforma, e salvar o quadro 4 dentro do Grupo
    # Certy apagou os da MS (a tela dentro de uma AR só lista as pessoas e os números dela)
    "renov_dono_id", "renov_conexao",
    # o resto da Renovação (24/11/2026, pedido da Maria: "só separe a parte de renovação, que cada uma tem a sua base
    # de dados interna"): dias dos avisos, horário, outros feriados, canais, arte, textos, campanha automática e o que
    # a tela guarda (última importação e rodada). Antes, salvar o quadro 4 numa marca mudava o das outras
    "renov_ativo", "renov_hora", "renov_maximo_dia", "renov_canais", "renov_arte", "renov_email_html", "renov_dias",
    "renov_hora_inicio", "renov_hora_fim", "renov_feriados", "renov_ativo_desde", "renov_mensagens",
    "renov_ultima_rodada", "renov_ultimo_resultado", "renov_ultima_importacao", "renov_ultima_importacao_em",
    "renov_pontos_fora",
    # Empresas novas: os textos das "Mensagens de venda" (22/12/2026). A marca que ainda não salvou os dela usa os da
    # plataforma, de antes da separação (o resto da tela é de CHAVES_SO_DA_AR)
    "novas_mensagens",
    # SDR Core, o agente do balão (23/12/2026): o jeito dele em cada marca e quanto ela pode perguntar. O nome, a
    # saudação, as respostas rápidas e as instruções só valem com o valor próprio da marca (agente.ajustes_da_marca)
    "agente_nome", "agente_saudacao", "agente_atalhos", "agente_instrucoes", "agente_limite_mes", "agente_limite_dia",
    "agente_limite_memoria",
    # módulos (autorizacao.MODULOS): cada AR tem os seus, mas só o Admin Master liga e desliga (Fase 3). Todo módulo
    # novo entra aqui E em CHAVES_SO_MASTER (testes/test_modulos_por_ar.py confere): fora daqui, o Painel master
    # gravava na plataforma e ligar/desligar em uma AR valia para todas (a Assertiva, até 19/11/2026)
    "mostrar_vendas", "mostrar_agenda", "modulo_campanhas", "modulo_prospeccao", "modulo_conversas",
    "modulo_ia_comercial", "modulo_portal", "modulo_email_html", "modulo_assertiva", "modulo_api_oficial",
    "modulo_agente"})
# Fase 5: o que fala da empresa. Sem valor próprio da AR, vem da marca dela (marca.config_da_marca), nunca da
# plataforma: até a Fase 5 os valores da plataforma eram os textos da MS (que passaram para a AR MS, marca.garantir)
CHAVES_DA_MARCA = frozenset({"empresa_nome", "link_parceria", "programa_parceria", "whatsapp_convite"})
CHAVES_SO_MASTER = frozenset({"mostrar_vendas", "mostrar_agenda", "modulo_campanhas", "modulo_prospeccao",
                              "modulo_conversas", "modulo_ia_comercial", "modulo_portal", "modulo_email_html",
                              "modulo_assertiva", "modulo_api_oficial", "modulo_agente",
                              # cada pergunta escrita e cada conversa lida é paga
                              "agente_limite_mes", "agente_limite_dia", "agente_limite_memoria"})


def _ar_da_config(db: Session) -> int | None:
    """A AR cujas configurações valem agora: a que a rotina escolheu (usar_config_da_ar) ou a da pessoa da tela."""
    if "ar_config" in db.info:
        return db.info["ar_config"]
    if db.info.get("ar_ligado"):
        ar = db.info.get("ar")
        return ar if ar and ar > 0 else None
    return None


def usar_config_da_ar(db: Session, ar: int | None) -> None:
    """Rotinas (filas, respostas): daqui em diante as configurações lidas nesta sessão são as da AR `ar` (a do registro
    que está sendo tratado). None = volta ao normal."""
    if ar is None:
        db.info.pop("ar_config", None)
    else:
        db.info["ar_config"] = ar


@contextmanager
def config_da_ar(db: Session, ar: int | None):
    """Por um momento, as configurações da AR `ar` (ex.: o horário da Renovação da marca de uma campanha, 24/11/2026);
    depois volta ao que estava. None = as da plataforma (na tela: as da pessoa)."""
    tinha, antes = "ar_config" in db.info, db.info.get("ar_config")
    usar_config_da_ar(db, ar)
    try:
        yield
    finally:
        if tinha:
            db.info["ar_config"] = antes
        else:
            db.info.pop("ar_config", None)


def algum_valor(db: Session, chave: str, valor: str) -> bool:
    """A plataforma ou alguma AR usa este valor? (filas: só param de vez se nenhuma AR quer o envio)"""
    from .modelos import ConfiguracaoAR

    anterior = db.info.pop("ar_config", None)
    try:
        if ler_config(db, chave) == valor:
            return True
    finally:
        if anterior is not None:
            db.info["ar_config"] = anterior
    return db.execute(select(ConfiguracaoAR.tenant_id).where(ConfiguracaoAR.chave == chave,
                                                             ConfiguracaoAR.valor == valor).limit(1)).first() is not None


def _valores_da_ar(db: Session, ar: int) -> dict:
    """Os valores próprios da AR, lidos UMA vez por sessão (cada tela abre a sua): sem isso, cada leitura de
    configuração da AR seria uma consulta a mais (tráfego do Supabase)."""
    cache = db.info.setdefault("config_ar", {})
    if ar not in cache:
        from .modelos import ConfiguracaoAR

        cache[ar] = dict(db.execute(select(ConfiguracaoAR.chave, ConfiguracaoAR.valor)
                                    .where(ConfiguracaoAR.tenant_id == ar)).all())
    return cache[ar]


def config_propria_da_ar(db: Session, ar: int | None, chave: str) -> str | None:
    """O valor que a AR `ar` gravou para `chave` (None: ela não tem um próprio; não cai no da plataforma)."""
    return _valores_da_ar(db, ar).get(chave) if ar else None


def gravar_config_da_ar(db: Session, ar: int, chave: str, valor: str) -> None:
    """Grava `chave` na AR `ar`, seja quem for que está na tela (o Admin Master fora das ARs gravaria na plataforma)."""
    tinha, antes = "ar_config" in db.info, db.info.get("ar_config")
    usar_config_da_ar(db, ar)
    try:
        gravar_config(db, chave, valor)
    finally:
        if tinha:
            db.info["ar_config"] = antes
        else:
            db.info.pop("ar_config", None)


def ler_config(db: Session, chave: str) -> str:
    from .modelos import Configuracao

    if chave in CHAVES_DA_AR:
        ar = _ar_da_config(db)
        if ar:
            valores = _valores_da_ar(db, ar)
            if chave in valores:
                return valores[chave]
            if chave in CHAVES_SO_DA_AR:
                return ""
            if chave in CHAVES_DA_MARCA:
                from . import marca

                return marca.config_da_marca(db, ar, chave)
    item = db.get(Configuracao, chave)
    if item is not None:
        return item.valor
    return config.CONFIG_PADRAO.get(chave, "")


def ler_config_int(db: Session, chave: str, padrao: int = 0) -> int:
    try:
        return int(float(ler_config(db, chave)))
    except (ValueError, OverflowError):  # texto, ou "inf"
        return padrao


def ler_config_json(db: Session, chave: str, padrao):
    texto = ler_config(db, chave)
    if not texto:
        return padrao
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        return padrao


def gravar_config(db: Session, chave: str, valor) -> None:
    from .modelos import Configuracao, ConfiguracaoAR

    if not isinstance(valor, str):
        valor = json.dumps(valor, ensure_ascii=False)
    if chave in CHAVES_DA_AR:
        ar = _ar_da_config(db)
        if ar:  # pessoa de uma AR (ou rotina tratando um registro da AR): o valor fica só nela
            proprio = db.get(ConfiguracaoAR, (ar, chave))
            if proprio is None:
                db.add(ConfiguracaoAR(tenant_id=ar, chave=chave, valor=valor))
            else:
                proprio.valor = valor
            if ar in db.info.get("config_ar", {}):
                db.info["config_ar"][ar][chave] = valor
            return
    item = db.get(Configuracao, chave)
    if item is None:
        db.add(Configuracao(chave=chave, valor=valor))
    else:
        item.valor = valor


def _valor_padrao_sql(coluna) -> str:
    padrao = coluna.default.arg if coluna.default is not None and not callable(coluna.default.arg) else None
    if padrao is None:
        return ""
    if isinstance(padrao, bool):
        return f" DEFAULT {int(padrao)}" if motor.dialect.name == "sqlite" else f" DEFAULT {str(padrao).upper()}"
    if isinstance(padrao, (int, float)):
        return f" DEFAULT {padrao}"
    return " DEFAULT '" + str(padrao).replace("'", "''") + "'"


def maior_no_codigo(coluna, no_banco: dict) -> bool:
    """Coluna de texto com tamanho maior no código que no banco (String(500) no código e VARCHAR(200) no banco): o
    PostgreSQL recusaria o texto que passa do tamanho antigo. `no_banco` = a coluna como o inspetor do banco devolve."""
    from sqlalchemy import String

    novo, atual = getattr(coluna.type, "length", None), getattr(no_banco.get("type"), "length", None)
    return isinstance(coluna.type, String) and bool(novo) and bool(atual) and novo > atual


def migrar_colunas() -> list[str]:
    """Acrescenta nas tabelas existentes as colunas novas do código (atualização de versão sem perder dados). No
    PostgreSQL, a coluna de texto que cresceu no código cresce no banco também (campanhas.cta: 200 -> 500 em 04/12/2026, 500 -> 5000 em 07/12/2026)."""
    from sqlalchemy import inspect, text

    inspetor = inspect(motor)
    adicionadas = []
    with motor.begin() as con:
        if motor.dialect.name == "postgresql":
            # várias cópias da nuvem sobem juntas depois de uma publicação: uma migra por vez, as outras esperam
            con.execute(text("SELECT pg_advisory_xact_lock(724501)"))
            inspetor = inspect(con)
        for tabela in Base.metadata.tables.values():
            if not inspetor.has_table(tabela.name):
                continue
            existentes = {c["name"]: c for c in inspetor.get_columns(tabela.name)}
            for coluna in tabela.columns:
                if coluna.name in existentes:
                    if motor.dialect.name == "postgresql" and maior_no_codigo(coluna, existentes[coluna.name]):
                        # só aumenta (VARCHAR maior não reescreve a tabela); o SQLite não confere o tamanho
                        con.execute(text(f'ALTER TABLE {tabela.name} ALTER COLUMN "{coluna.name}" TYPE '
                                         f'{coluna.type.compile(dialect=motor.dialect)}'))
                        adicionadas.append(f"{tabela.name}.{coluna.name} (até {coluna.type.length})")
                    continue
                tipo = coluna.type.compile(dialect=motor.dialect)
                # Postgres: IF NOT EXISTS evita erro quando duas cópias na nuvem migram ao mesmo tempo
                se_nao_existe = "IF NOT EXISTS " if motor.dialect.name == "postgresql" else ""
                con.execute(text(f'ALTER TABLE {tabela.name} ADD COLUMN {se_nao_existe}"{coluna.name}" {tipo}'
                                 f'{_valor_padrao_sql(coluna)}'))
                adicionadas.append(f"{tabela.name}.{coluna.name}")
        if "usuarios.senha_provisoria" in adicionadas:  # uma vez só, quando a coluna nasce
            marcar_senhas_provisorias(con)
    return adicionadas


def marcar_senhas_provisorias(con) -> int:
    """Troca de senha no primeiro login (26/11/2026): quem foi cadastrado e ainda não entrou está com a senha que o
    administrador escolheu, então troca no primeiro login. Quem já usa o sistema não é obrigado, nem o Admin Master
    (escolheu a própria senha no /primeiro-acesso)."""
    from sqlalchemy import text

    return con.execute(text("UPDATE usuarios SET senha_provisoria = :sim WHERE ultimo_login IS NULL AND master = :nao"),
                       {"sim": True, "nao": False}).rowcount or 0


def migrar_status(db: Session) -> int:
    """Status da versão 1 do CRM → status do CRM da IA SDR."""
    from .modelos import Lead

    total = 0
    for antigo, (novo, motivo) in config.MIGRACAO_STATUS.items():
        for lead in db.execute(select(Lead).where(Lead.status == antigo)).scalars():
            lead.status = novo
            if motivo and not lead.motivo_perda:
                lead.motivo_perda = motivo
            total += 1
    return total


def migrar_conversas_com_nono(db: Session) -> int:
    """Cópia das conversas do WhatsApp: celular guardado sem o 9 (como o WhatsApp entrega os números antigos)
    passa a ter o 9, igual ao que se digita na tela Conversas (util.com_nono_digito). Sem isso, a mensagem enviada
    pela tela ia para outra conversa e não aparecia. Pode rodar de novo: só mexe no que ainda está sem o 9."""
    from sqlalchemy import text

    from .modelos import ContatoWhatsApp

    sem_nove = "length(telefone) = 10 AND substr(telefone, 3, 1) IN ('6', '7', '8', '9')"
    total = db.execute(text("UPDATE mensagens_whatsapp SET telefone = substr(telefone, 1, 2) || '9' || "
                            f"substr(telefone, 3) WHERE {sem_nove}")).rowcount or 0
    for contato in db.execute(select(ContatoWhatsApp).where(text(sem_nove))).scalars().all():
        novo = contato.telefone[:2] + "9" + contato.telefone[2:]
        existente = db.get(ContatoWhatsApp, novo)
        if existente is None:
            db.add(ContatoWhatsApp(telefone=novo, nome=contato.nome, atualizado_em=contato.atualizado_em))
        elif not existente.nome:
            existente.nome = contato.nome
        db.delete(contato)
    return total


def marcar_conversas_respondidas(db: Session) -> int:
    """Cópia das conversas do WhatsApp (23/11/2026): a recebida que alguém já respondeu pelo celular ou por uma tela
    passa a contar como lida, para o número vermelho do menu Conversas não começar com as conversas respondidas pelo
    celular, que ninguém abriu na tela. Daqui em diante isso é feito quando a resposta chega pela ponte
    (conexoes.marcar_respondidas). Pode rodar de novo: só mexe no que ainda está como não lido."""
    from . import conexoes

    return conexoes.marcar_respondidas(db)


def devolver_linhas_da_plataforma(db: Session) -> int:
    """Papel e cadência da plataforma valem para todas as marcas, e as linhas deles (as permissões do papel, os passos da
    cadência) também (isolamento.DO_PAI, 23/12/2026). As que tinham ficado com uma marca voltam a ser da plataforma:
    - permissões do papel: juntam-se às que ele já tem, sem repetir (da repetida fica a gravada por último);
    - passos da cadência: ficam os gravados por último, de uma vez só (a cadência é uma sequência inteira); os outros
      saem, e o toque que apontava para um deles continua como está, só sem o passo.
    Devolve quantos papéis e cadências mudaram. Pode rodar de novo."""
    from .modelos import Cadencia, Papel, PassoCadencia, PermissaoPapel, Tarefa

    registro, mudaram = logging.getLogger(__name__), 0
    for papel in db.execute(select(Papel).where(Papel.tenant_id.is_(None), Papel.id.in_(
            select(PermissaoPapel.papel_id).where(PermissaoPapel.tenant_id.is_not(None))))).scalars().all():
        vistas = set()
        for linha in db.execute(select(PermissaoPapel).where(PermissaoPapel.papel_id == papel.id)
                                .order_by(PermissaoPapel.id.desc())).scalars().all():
            if linha.permissao in vistas:
                db.delete(linha)
                continue
            vistas.add(linha.permissao)
            linha.tenant_id = None
        registro.warning("Papel %s: as permissões salvas dentro de uma marca voltaram a valer para todas (%s)",
                         papel.codigo, len(vistas))
        mudaram += 1
    for cad in db.execute(select(Cadencia).where(Cadencia.tenant_id.is_(None), Cadencia.id.in_(
            select(PassoCadencia.cadencia_id).where(PassoCadencia.tenant_id.is_not(None))))).scalars().all():
        passos = db.execute(select(PassoCadencia).where(PassoCadencia.cadencia_id == cad.id)
                            .order_by(PassoCadencia.id)).scalars().all()
        ultima = passos[-1].tenant_id
        for passo in passos:
            if passo.tenant_id == ultima:
                continue
            db.execute(update(Tarefa).where(Tarefa.passo_id == passo.id).values(passo_id=None))
            db.delete(passo)
        for passo in passos:
            if passo.tenant_id == ultima:
                passo.tenant_id = None
        registro.warning("Cadência %s: os passos salvos dentro de uma marca voltaram a valer para todas", cad.id)
        mudaram += 1
    if mudaram:
        db.flush()
    return mudaram


def empresas_novas_para_a_ms(db: Session) -> int:
    """Empresas novas: cada marca tem a sua configuração (CHAVES_SO_DA_AR, 23/12/2026). A que valia para todas fica com a
    MS, com o que a tela guardava da última busca; as outras marcas começam desligadas, até alguém de lá configurar. A
    linha da plataforma fica onde está, sem uso. Só preenche o que a MS ainda não tem: pode rodar de novo. Devolve quantas
    chaves passaram."""
    from . import marca
    from .modelos import Configuracao

    ms, passaram = marca.ar_padrao(db), 0
    for item in db.execute(select(Configuracao).where(Configuracao.chave.in_(sorted(CHAVES_SO_DA_AR)))).scalars().all():
        if ms and config_propria_da_ar(db, ms, item.chave) is None:
            gravar_config_da_ar(db, ms, item.chave, item.valor)
            passaram += 1
    if passaram:
        logging.getLogger(__name__).info("Empresas novas: %s configurações que valiam para todas ficaram com a MS", passaram)
    return passaram


# Frase de saída: fechava o 1º contato da prospecção até 15/12/2026 (tons, sdr.mensagens_por_regras, os modelos de
# cada segmento e o modelo "Primeiro contato – WhatsApp"; no tom formal, a segunda). Saiu dos textos do código a pedido
# de 15/12/2026 ("tire essa fala no final das mensagens"); fica aqui por extenso para sair também do que estava
# guardado (tirar_frase_de_saida) e do que for enviado de novo (marca.aplicar).
FRASES_DE_SAIDA = (
    "(Se não fizer sentido para vocês, é só me avisar que não envio mais mensagens.)",
    "(Caso não seja de interesse, basta responder esta mensagem e não enviaremos novos contatos.)",
)
# A frase sozinha na linha, com as quebras de linha antes dela. Linha = o que fica entre dois \n (\r\n no texto salvo
# pela tela); os outros brancos (espaço, tab, espaço sem quebra...) contam como espaço, os mesmos que o strip() tira
# (assim, rodar de novo não muda nada). O \r do \r\n depois da frase fica no texto (um texto todo em \r\n não ganha \n
# solto). Frases seguidas (só linhas em branco entre elas) saem num pedaço só; no meio de uma linha, a frase fica. O
# pedaço só começa no começo do texto ou logo depois de um caractere que não é branco: numa sequência longa de linhas
# em branco, o regex não recomeça em cada posição (sem isso, 20.000 quebras de linha levavam 40 s, travando o processo).
_ESPACO = r"(?:[^\S\r\n]|\r(?!\n))"
_FRASE = _ESPACO + r"*(?:" + "|".join(map(re.escape, FRASES_DE_SAIDA)) + r")" + _ESPACO + r"*"
_RE_FRASE_DE_SAIDA = re.compile(r"(?:\A|(?<=\S))(?P<antes>(?:[^\S\n]*\n)*)(?<![^\n])" + _FRASE
                                + r"(?:(?:[^\S\n]*\n)+" + _FRASE + r")*(?=\r?\n|\Z)")
_RE_QUEBRAS = re.compile(r"(?:[^\S\n]*\n)*")
# filtro no banco: pedaços sem acento (acham também o JSON gravado com o acento escapado)
_PEDACOS_DA_FRASE = ("%envio mais mensagens.)%", "%enviaremos novos contatos.)%")


def _sem_a_frase(achado: re.Match) -> str:
    """No começo ou no fim do texto, a frase sai com as quebras de linha antes dela (o strip leva as de depois). No
    meio, entre o texto de antes e o de depois fica a maior das duas separações: o de depois não gruda no de antes."""
    texto, fim = achado.string, achado.end()
    if achado.start() == 0 or not texto[fim:].strip():
        return ""
    antes = achado["antes"].count("\n")
    depois = _RE_QUEBRAS.match(texto, fim).group(0).count("\n")  # ficam no texto
    return ("\r\n" if "\r\n" in texto else "\n") * max(0, antes - depois)


def sem_frase_de_saida(texto: str) -> str:
    """O texto sem a frase de saída sozinha na linha (e sem as linhas em branco que sobrariam). Texto que ficaria vazio
    fica como está."""
    if not texto or not any(f in texto for f in FRASES_DE_SAIDA):
        return texto
    novo = _RE_FRASE_DE_SAIDA.sub(_sem_a_frase, texto)
    if novo == texto:  # só no meio de uma linha: o texto fica como está, até os espaços nas pontas
        return texto
    return novo.strip() or texto


def _sem_frase_no_json(valor):
    if isinstance(valor, str):
        return sem_frase_de_saida(valor)
    if isinstance(valor, dict):
        return {k: _sem_frase_no_json(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_sem_frase_no_json(v) for v in valor]
    return valor


def tirar_frase_de_saida(db: Session) -> int:
    """A frase de saída sai também do que estava guardado e ainda vai sair, de todas as marcas (sessão sem AR): os
    modelos (Cadências > Templates), os toques que ainda não saíram (rascunho, pendente e o e-mail parado que volta com
    a correção do e-mail, campanhas.corrigir_email), as campanhas sendo montadas e as sugestões da ficha do lead. O que
    já saiu fica (toque feito, mensagens, histórico, conversas, fila da ponte). Pode rodar de novo: só mexe no que
    ainda tem a frase. Devolve quantas linhas mudaram."""
    from sqlalchemy import and_, or_, update

    from .modelos import Lead, Tarefa, Template, Trabalho

    def com_a_frase(coluna):
        return or_(*(coluna.like(p) for p in _PEDACOS_DA_FRASE))

    mudou = 0
    for modelo in db.execute(select(Template).where(com_a_frase(Template.corpo))).scalars().all():
        novo = sem_frase_de_saida(modelo.corpo)
        if novo != modelo.corpo:
            modelo.corpo = novo
            mudou += 1
    campos = ("mensagem", "mensagem_whatsapp", "mensagem_email")
    vai_sair = or_(Tarefa.status.in_(("rascunho", "pendente")),
                   and_(Tarefa.status == "cancelada", Tarefa.canal == "email", Tarefa.resultado.like("E-mail n%")))
    com_frase = or_(*(com_a_frase(getattr(Tarefa, c)) for c in campos))
    for tarefa in db.execute(select(Tarefa).where(vai_sair, com_frase)).scalars().all():
        trocou = False
        for c in campos:
            novo = sem_frase_de_saida(getattr(tarefa, c))
            if novo != getattr(tarefa, c):
                setattr(tarefa, c, novo)
                trocou = True
        mudou += trocou
    # campanha sendo montada na publicação: os textos já escritos esperam em estado["textos"] (campanhas._montar)
    for trabalho in db.execute(select(Trabalho).where(Trabalho.status == "na_fila",
                                                      com_a_frase(Trabalho.estado))).scalars().all():
        try:
            estado = json.loads(trabalho.estado or "{}")
        except ValueError:
            continue
        limpo = _sem_frase_no_json(estado)
        if limpo != estado:
            trabalho.estado = json.dumps(limpo, ensure_ascii=False)
            mudou += 1
    # sugestões da ficha do lead (Qualificar, Abordagem SDR), enviadas com um clique. Sem mexer no atualizado_em: ele
    # conta o "lead parado"
    for lead_id, qualificacao in db.execute(select(Lead.id, Lead.qualificacao)
                                            .where(com_a_frase(Lead.qualificacao))).all():
        try:
            dados = json.loads(qualificacao)
        except ValueError:
            continue
        limpo = _sem_frase_no_json(dados)
        if limpo != dados:
            db.execute(update(Lead).where(Lead.id == lead_id)
                       .values(qualificacao=json.dumps(limpo, ensure_ascii=False), atualizado_em=Lead.atualizado_em)
                       .execution_options(synchronize_session=False))
            mudou += 1
    return mudou


def tirar_frase_de_saida_se_faltar() -> int | None:
    """tirar_frase_de_saida uma vez por banco (configuracoes.frase_de_saida_retirada); None = já tinha sido feito.
    Roda na preparação do banco (tirar_frase_de_saida_uma_vez; na nuvem, só na publicação que mudou a versão do banco)
    e na rotina de hora (rotinas._rotina_hora), que tenta de novo se lá falhou e avisa o erro repetido. Depois de
    feito, só lê a configuração."""
    with sessao() as db:
        if ler_config(db, "frase_de_saida_retirada") == "1":
            return None
        if motor.dialect.name == "postgresql":
            from sqlalchemy import text

            db.execute(text("SELECT pg_advisory_xact_lock(724502)"))  # uma cópia da nuvem por vez
            if ler_config(db, "frase_de_saida_retirada") == "1":  # a outra cópia acabou de fazer
                return None
        total = tirar_frase_de_saida(db)
        gravar_config(db, "frase_de_saida_retirada", "1")
    logging.getLogger(__name__).info("Frase de saída: %s textos guardados ficaram sem ela", total)
    return total


def tirar_frase_de_saida_uma_vez() -> None:
    """Na preparação do banco, em sessão própria: se falhar, o resto da preparação já foi gravado, o site sobe do mesmo
    jeito e a rotina de hora tenta de novo. Até lá, a frase sai do texto montado (sdr._usar_modelos_do_segmento,
    marca.aplicar) e do enviado (marca.aplicar)."""
    try:
        tirar_frase_de_saida_se_faltar()
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("Frase de saída: o ajuste dos textos guardados falhou")


# Índices parciais (só as linhas que interessam), criados também em tabelas que já existem (o create_all só cria os
# índices de tabela nova): (nome, tabela, colunas, condição)
INDICES_PARCIAIS = (
    # o número vermelho do menu Conversas (conexoes.mensagens_nao_lidas) conta só as recebidas não lidas, a cada tela
    ("ix_mensagens_whatsapp_nao_lidas", "mensagens_whatsapp", "conexao", "direcao = 'entrada' AND NOT lida"),
    # os toques de uma campanha: sem ele, cada conta da página dela (umas 10) percorria a tabela inteira (25/12/2026)
    ("ix_tarefas_da_campanha", "tarefas", "campanha_id", "campanha_id IS NOT NULL"),
)


def criar_indices_parciais() -> None:
    from sqlalchemy import text

    with motor.begin() as con:
        if motor.dialect.name == "postgresql":
            con.execute(text("SELECT pg_advisory_xact_lock(724501)"))  # uma cópia da nuvem por vez
        for nome, tabela, colunas, condicao in INDICES_PARCIAIS:
            con.execute(text(f"CREATE INDEX IF NOT EXISTS {nome} ON {tabela} ({colunas}) WHERE {condicao}"))


def criar_tabelas() -> None:
    from . import base_receita, bases_importadas, modelos  # noqa: F401  (registra as tabelas)

    if motor.dialect.name == "postgresql":
        from sqlalchemy import text

        # várias cópias da nuvem sobem juntas: uma cria as tabelas novas por vez (senão "already exists")
        with motor.begin() as con:
            con.execute(text("SELECT pg_advisory_xact_lock(724501)"))
            Base.metadata.create_all(con)
    else:
        Base.metadata.create_all(motor)
    migrar_colunas()
    criar_indices_parciais()
    from . import ars

    with motor.begin() as con:  # white label: as ARs de hoje existem desde o início (isolamento.py)
        ars.garantir_ars(con)
    with sessao() as db:
        if motor.dialect.name == "postgresql":
            from sqlalchemy import text

            # uma cópia da nuvem por vez cria os dados iniciais (antes duas juntas criaram cadências em dobro)
            db.execute(text("SELECT pg_advisory_xact_lock(724502)"))
        modelos.dados_iniciais(db)
        from . import autorizacao

        autorizacao.preparar(db)
        migrar_status(db)
        base_receita.ajustar_base_antiga(db)
        migrar_conversas_com_nono(db)
        marcar_conversas_respondidas(db)
        devolver_linhas_da_plataforma(db)
        from . import whatsapp_oficial

        whatsapp_oficial.guardar_imagens_que_faltam(db)  # 23/11/2026: a arte dos avisos que já tinham saído
        from . import marca

        marca.garantir(db)  # white label, Fase 5: a marca da AR MS e os textos da MS só nela
        empresas_novas_para_a_ms(db)  # 23/12/2026: uma configuração das Empresas novas por marca
        from . import score

        score.incluir_a_conversa_uma_vez(db)  # 23/12/2026: o comportamento na conversa entra na nota do lead
    tirar_frase_de_saida_uma_vez()  # 15/12/2026: a frase de saída sai dos textos guardados (sessão própria)


_banco_pronto = False
_trava_preparo = threading.Lock()
# Ajustes de dados: um nome novo aqui faz o servidor preparar o banco de novo na publicação, e criar_tabelas roda o ajuste
AJUSTES_DE_DADOS = (
    "dados:conversas-com-nono",           # migrar_conversas_com_nono
    "dados:cadencias-sem-repeticao",      # modelos._remover_cadencias_repetidas
    "dados:conversas-respondidas-lidas",  # marcar_conversas_respondidas
    "dados:imagens-dos-avisos-oficiais",  # whatsapp_oficial.guardar_imagens_que_faltam
    "dados:marca-das-ars",                # marca.garantir: a marca da AR MS e os textos da MS só nela (Fase 5)
    "dados:sem-frase-de-saida",           # tirar_frase_de_saida_uma_vez (15/12/2026)
    "dados:linhas-da-plataforma",         # devolver_linhas_da_plataforma (23/12/2026)
    "dados:empresas-novas-por-marca",     # empresas_novas_para_a_ms (23/12/2026)
    "dados:modelos-dos-clientes",         # modelos_segmento.garantir: "de os clientes" vira "dos clientes" (23/12/2026)
    "dados:nota-com-a-conversa",          # score.incluir_a_conversa_uma_vez (23/12/2026)
    "dados:followup-sem-cobranca",        # modelos.trocar_o_followup_antigo (25/12/2026)
)


def _versao_do_esquema() -> str:
    from . import base_receita, bases_importadas, modelos  # noqa: F401

    from . import config, modelos_segmento

    # o tamanho das colunas de texto também conta: coluna que cresceu faz a nuvem preparar o banco (migrar_colunas)
    partes = sorted(f"{t.name}.{c.name}" + (f":{c.type.length}" if getattr(c.type, "length", None) else "")
                    for t in Base.metadata.tables.values() for c in t.columns)
    # dados padrão também contam: segmento ou modelo novo faz a nuvem preparar o banco de novo
    partes += [c["codigo"] for c in config.CATEGORIAS_PADRAO] + sorted(modelos_segmento.SEGMENTOS)
    from .autorizacao import CATALOGO

    partes += [f"{p.codigo}:{p.padrao}" for p in CATALOGO]  # permissão nova: a nuvem dá o padrão aos papéis
    partes += AJUSTES_DE_DADOS
    partes += [f"indice:{nome}" for nome, *_ in INDICES_PARCIAIS]  # índice parcial novo: a nuvem cria na publicação
    from .modelos import CADENCIAS_SDR_EXTRAS

    partes += [f"cadencia:{nome}" for nome, _, _ in CADENCIAS_SDR_EXTRAS]  # cadência nova: a nuvem cria na publicação
    from .textos_prontos import CADENCIA_NOME

    partes += [f"cadencia:{CADENCIA_NOME}"]  # o ritmo humanizado do Grupo Certy (15/12/2026): idem
    return hashlib.sha256("|".join(partes).encode()).hexdigest()[:16]


def proteger_tabelas() -> int:
    """Supabase: liga o RLS (sem regras = ninguém entra) e tira o acesso das chaves públicas (anon/authenticated) em
    todas as tabelas. O sistema entra como dono do banco, que não depende do RLS. Devolve quantas tabelas viu."""
    if not config.DATABASE_URL.startswith("postgres"):
        return 0
    with motor.begin() as con:
        # várias cópias da nuvem preparam o banco juntas depois de uma publicação: REVOKE/ALTER ao mesmo tempo na mesma
        # tabela dá "tuple concurrently updated" (um erro 500 passageiro em 14/11/2026). Uma cópia por vez.
        con.exec_driver_sql("SELECT pg_advisory_xact_lock(724503)")
        tabelas = [t for (t,) in con.exec_driver_sql(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
        papeis = {r for (r,) in con.exec_driver_sql(
            "SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated')")}
        for t in tabelas:
            con.exec_driver_sql(f'ALTER TABLE public."{t}" ENABLE ROW LEVEL SECURITY')
            for papel in papeis:
                con.exec_driver_sql(f'REVOKE ALL ON public."{t}" FROM {papel}')
        for papel in papeis:  # tabelas criadas no futuro também nascem fechadas para as chaves públicas
            con.exec_driver_sql(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {papel}")
            con.exec_driver_sql(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {papel}")
            con.exec_driver_sql(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM {papel}")
    return len(tabelas)


@contextmanager
def _um_processo_por_vez():
    """Os processos do site não preparam o banco juntos (24/12/2026). Antes, o que terminava primeiro já atendia enquanto o
    outro ainda mexia nas tabelas, e cada ALTER TABLE quer a tabela só para ele: a tela, que lê por duas conexões, esperava
    o ALTER, o ALTER esperava a tela, e o site ficava parado até alguém reiniciar (no ensaio, em 2 de 14 vezes). A trava
    fica numa conexão só dela, e o PostgreSQL a solta se o processo cair."""
    if motor.dialect.name != "postgresql":
        yield
        return
    with motor.begin() as con:
        con.exec_driver_sql("SELECT pg_advisory_xact_lock(724504)")
        yield


def _ja_preparado(versao: str) -> bool:
    try:
        with sessao() as db:
            return ler_config(db, "versao_esquema") == versao
    except Exception:  # noqa: BLE001 - banco novo, ainda sem tabelas
        return False


def preparar_banco_na_nuvem() -> None:
    """Na nuvem: cria/atualiza as tabelas uma vez por versão do sistema (e não a cada cópia que liga). Nenhum pedido é
    atendido antes disso (main.cabecalhos_de_seguranca)."""
    global _banco_pronto
    if _banco_pronto:
        return
    with _trava_preparo:
        if _banco_pronto:
            return
        versao = _versao_do_esquema()
        if not _ja_preparado(versao):
            with _um_processo_por_vez():
                if not _ja_preparado(versao):  # quem esperou a vez já encontra o banco pronto
                    criar_tabelas()
                    proteger_tabelas()
                    with sessao() as db:
                        gravar_config(db, "versao_esquema", versao)
        _banco_pronto = True


def primeiro(db: Session, consulta):
    return db.execute(consulta).scalars().first()


def todos(db: Session, consulta):
    return list(db.execute(consulta).scalars().all())


__all__ = ["Base", "motor", "obter_db", "sessao", "agora", "ler_config", "gravar_config", "select"]

from . import isolamento  # noqa: E402,F401  (registra o filtro e a AR das linhas novas)
