"""Regras dos leads: deduplicação, cadastro, mudança de status (com histórico), opt-out,
conversão em parceiro e política de retenção (LGPD)."""

from datetime import date, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session, object_session

from . import autorizacao, config, isolamento, score, util
from .banco import agora, config_da_ar, ler_config_int
from .modelos import Campanha, Historico, Lead, Parceiro, Tarefa, Usuario

CAMPOS_TEXTO = ["empresa", "cnpj", "responsavel", "cargo", "telefone", "whatsapp", "email", "site",
                "instagram", "linkedin", "cidade", "estado", "endereco", "especialidade", "tipo_empresa",
                "socios", "porte", "regime", "origem", "fonte_url", "observacoes", "base_legal"]
CAMPOS_NUMERO = ["qtd_clientes_estimada", "funcionarios"]
CAMPOS_MARCA = ["equipe_comercial", "multiplos_socios", "atende_empresas", "presenca_digital_forte",
                "demonstrou_interesse", "consentimento"]


def limpar_campos(lead: Lead) -> None:
    """Padroniza os campos e recalcula as chaves de deduplicação."""
    lead.empresa = (lead.empresa or "").strip()[:200]
    lead.estado = (lead.estado or "").strip().upper()[:2]
    lead.cnpj = util.formatar_cnpj(lead.cnpj) if util.normalizar_cnpj(lead.cnpj) else ""
    lead.telefone = util.formatar_telefone(lead.telefone) if lead.telefone else ""
    lead.whatsapp = util.formatar_telefone(lead.whatsapp) if lead.whatsapp else ""
    lead.email = (lead.email or "").strip().lower()
    lead.site = util.normalizar_site(lead.site)
    lead.instagram = util.normalizar_instagram(lead.instagram)
    lead.linkedin = util.normalizar_link(lead.linkedin)
    lead.chave_cnpj = util.normalizar_cnpj(lead.cnpj) if len(util.normalizar_cnpj(lead.cnpj)) == 14 else ""
    lead.chave_dominio = util.dominio_proprio(lead.site) or util.dominio_empresarial(lead.email)
    lead.chave_telefone = util.normalizar_telefone(lead.telefone)
    lead.chave_whatsapp = util.normalizar_telefone(lead.whatsapp)
    lead.chave_email = lead.email if util.email_valido(lead.email) else ""


def _mesma_empresa(lead: Lead) -> list[tuple]:
    """(motivo, condição) que acham a empresa do lead: o mesmo CNPJ, domínio, telefone ou e-mail."""
    testes = []
    if lead.chave_cnpj:
        testes.append(("CNPJ", Lead.chave_cnpj == lead.chave_cnpj))
    if lead.chave_dominio:
        testes.append(("domínio", Lead.chave_dominio == lead.chave_dominio))
    for tel in {lead.chave_telefone, lead.chave_whatsapp} - {""}:
        testes.append(("telefone", or_(Lead.chave_telefone == tel, Lead.chave_whatsapp == tel)))
    if lead.chave_email:
        testes.append(("e-mail", Lead.chave_email == lead.chave_email))
    return testes


def achar_duplicado(db: Session, lead: Lead, ignorar_id: int | None = None) -> tuple[Lead | None, str]:
    """Procura um lead já cadastrado com o mesmo CNPJ, domínio, telefone ou e-mail, só na marca (AR) do lead: a mesma
    empresa pode ser lead de duas marcas (decisão de 14/11/2026). A marca é conferida aqui, e não só pelo filtro da
    tela, porque em segundo plano (campanha, busca) e para o Admin Master fora das marcas a sessão vê todas."""
    for motivo, condicao in _mesma_empresa(lead):
        consulta = select(Lead).where(condicao)
        if lead.tenant_id is not None:
            consulta = consulta.where(Lead.tenant_id == lead.tenant_id)
        if ignorar_id:
            consulta = consulta.where(Lead.id != ignorar_id)
        existente = db.execute(consulta.limit(1)).scalars().first()
        if existente:
            return existente, motivo
    return None, ""


def ja_abordada_pela_marca(db: Session, lead: Lead) -> bool:
    """Uma campanha da marca do lead já abordou esta empresa pela ficha de OUTRA marca (campanha de antes de
    22/12/2026), e ela ainda não voltou para a base (app/reservas.py). O envio, a resposta e o pedido para sair ficaram
    naquela ficha: sem esta conta, a mesma marca mandaria o 1º contato outra vez, até para quem se descadastrou."""
    from . import reservas

    condicoes = [condicao for _motivo, condicao in _mesma_empresa(lead)]
    if not condicoes or lead.tenant_id is None:
        return False
    # o toque em rascunho de campanha já aprovada não conta: a aprovação na tela da marca não viu o lead da outra
    toque_da_marca = select(Tarefa.id).join(Campanha, Tarefa.campanha_id == Campanha.id).where(
        Tarefa.lead_id == Lead.id, Campanha.tenant_id == lead.tenant_id,
        or_(Tarefa.status.in_(["pendente", "feita"]), Campanha.status.in_(["gerando", "aguardando_aprovacao"])))
    de_outra = db.execute(select(Lead).where(or_(*condicoes), Lead.tenant_id != lead.tenant_id,
                                             toque_da_marca.exists())).scalars()
    return any(l.opt_out or l.perdido or l.etapa >= 1 or l.automacao_pausada or reservas.ativa(l) for l in de_outra)


def historico(db: Session, lead_id: int, tipo: str, descricao: str, usuario: Usuario | None = None,
              canal: str = "") -> None:
    db.add(Historico(lead_id=lead_id, tipo=tipo, descricao=descricao, canal=canal,
                     usuario_id=usuario.id if usuario else None, criado_em=agora()))


def criar_lead(db: Session, dados: dict, usuario: Usuario | None, origem: str = "Cadastro manual",
               checar_duplicado: bool = True, ar: int | None = None,
               prospeccao: bool = False) -> tuple[Lead | None, str]:
    """Cria o lead. Devolve (lead, "") ou (lead_existente, motivo) quando for duplicado. `ar`: a marca (AR) em que o
    lead nasce; em segundo plano, a da campanha ou da busca. Sem ela, a da tela ou a de quem é o lead. `prospeccao`: a
    campanha ou a busca está atrás de empresas novas; (None, motivo) para a que a marca já abordou pelo lead de outra
    (ja_abordada_pela_marca)."""
    lead = Lead(origem=origem, criado_em=agora())
    preencher(lead, dados)
    if not lead.empresa:
        return None, "sem nome da empresa"
    limpar_campos(lead)
    if lead.vendedor_id is None and usuario and usuario.perfil != "parceiro" and not autorizacao.ve_tudo(usuario, "leads.ver"):
        lead.vendedor_id = usuario.id
    lead.tenant_id = ar or isolamento.ar_da_nova(db, lead)  # antes de procurar a repetida: ela é a da mesma marca
    if checar_duplicado:
        existente, motivo = achar_duplicado(db, lead)
        if existente:
            return existente, motivo
        if prospeccao and ja_abordada_pela_marca(db, lead):
            return None, "já abordada por esta marca"
    if dados.get("categoria"):
        from .modelos import Categoria

        lead.categoria = db.execute(select(Categoria).where(Categoria.codigo == dados["categoria"])).scalars().first()
    score.atualizar(db, lead)
    db.add(lead)
    db.flush()
    fonte = f" Fonte: {lead.fonte_url}" if lead.fonte_url else ""
    historico(db, lead.id, "sistema", f"Lead cadastrado. Origem: {lead.origem}.{fonte}", usuario)
    return lead, ""


def preencher(lead: Lead, dados: dict, so_vazios: bool = False) -> list[str]:
    """Copia os dados para o lead. Com so_vazios=True não sobrescreve o que já existe."""
    alterados = []
    for campo in CAMPOS_TEXTO:
        if campo in dados and dados[campo] is not None:
            novo = str(dados[campo]).strip()
            if so_vazios and getattr(lead, campo):
                continue
            if novo != (getattr(lead, campo) or ""):
                setattr(lead, campo, novo)
                alterados.append(campo)
    for campo in CAMPOS_NUMERO:
        if campo in dados:
            novo = util.para_int(dados[campo]) if dados[campo] not in (None, "") else None
            if so_vazios and getattr(lead, campo):
                continue
            if novo != getattr(lead, campo):
                setattr(lead, campo, novo)
                alterados.append(campo)
    for campo in CAMPOS_MARCA:
        if campo in dados:
            novo = bool(dados[campo])
            if so_vazios and not novo:
                continue
            if novo != bool(getattr(lead, campo)):
                setattr(lead, campo, novo)
                alterados.append(campo)
                if campo == "consentimento":  # LGPD: quando a autorização foi registrada
                    lead.consentimento_em = agora() if novo else None
    if "vendedor_id" in dados:
        lead.vendedor_id = dados["vendedor_id"] or None
    if "proximo_contato" in dados:
        lead.proximo_contato = util.para_data(dados["proximo_contato"])
    return alterados


def cnpj_inativo(db: Session, lead: Lead, situacao: str, usuario: Usuario | None = None) -> bool:
    """A Receita diz que o CNPJ não está ativo (baixada, inapta, suspensa...). Lead que ainda não conversou vira
    Perdido e sai das campanhas; com conversa em andamento, só fica o aviso. True = virou Perdido."""
    situacao = (situacao or "").strip()
    if not situacao or situacao.upper() == "ATIVA":
        return False
    historico(db, lead.id, "sistema", f"Atenção: situação cadastral do CNPJ na Receita: {situacao}.", usuario)
    if lead.etapa < 2 and not lead.perdido:
        return mudar_status(db, lead, "Perdido", usuario, "CNPJ inativo")
    return False


def mudar_status(db: Session, lead: Lead, novo: str, usuario: Usuario | None, motivo: str = "") -> bool:
    """Muda o status, grava as datas do funil, registra histórico e mantém o parceiro em dia."""
    if novo not in config.STATUS_LEAD or novo == lead.status:
        return False
    anterior = lead.status
    lead.status = novo
    etapa = config.ETAPA_DO_STATUS.get(novo)
    if etapa is not None:
        for numero, campo in config.DATA_DA_ETAPA.items():
            if numero <= etapa and getattr(lead, campo) is None:
                setattr(lead, campo, agora())
    if novo in config.STATUS_PERDIDO:
        lead.motivo_perda = motivo or novo
    from . import reservas

    reservas.renovar_por_status(lead)  # mexeu no lead: os 60 dias da reserva recomeçam
    texto = f"Status: {anterior} → {novo}" + (f" ({motivo})" if motivo else "")
    historico(db, lead.id, "status", texto, usuario)
    # Respondeu, avançou ou foi encerrado: as tentativas automáticas da cadência param.
    if (etapa is not None and etapa >= 2) or novo in config.STATUS_PERDIDO:
        cancelar_tarefas_de_prospeccao(db, lead.id, "lead mudou para " + novo)
    # o retorno que ele tinha pedido ("me chama em março") cai se ele recusou, se alguém encerrou ou se virou parceiro
    if novo in config.STATUS_PERDIDO and (usuario is not None or motivo == "Sem interesse") or novo.startswith("Parceiro"):
        from . import memoria

        memoria.cancelar_retorno(db, lead.id, f"Lead passou para {novo}" + (f" ({motivo})" if motivo else ""))
    if novo in ("Parceiro", "Parceiro ativo"):
        parceiro = converter_em_parceiro(db, lead, usuario)
        if novo == "Parceiro ativo" and parceiro.status != "ATIVO":
            parceiro.status = "ATIVO"
    score.atualizar(db, lead)
    return True


AVISOS_DE_RENOVACAO = ("renov_aviso", "renov_lembrete", "renov_reforco", "renov_ultimo")  # = renovacao.ANGULOS


def ondas_ja_avisadas(db: Session, lead_id: int) -> set[tuple]:
    """As ondas de avisos de renovação (campanha + certificado guia) das quais o lead já recebeu algum aviso."""
    return set(db.execute(select(Tarefa.campanha_id, Tarefa.certificado_id).where(
        Tarefa.lead_id == lead_id, Tarefa.status == "feita", Tarefa.angulo.in_(AVISOS_DE_RENOVACAO))).all())


def aviso_de_certificado_novo(t: Tarefa, avisadas: set[tuple]) -> bool:
    """Aviso de renovação de um certificado do qual o cliente ainda não recebeu nenhum aviso (outra onda)."""
    return t.angulo in AVISOS_DE_RENOVACAO and (t.campanha_id, t.certificado_id) not in avisadas


def cancelar_tarefas_de_prospeccao(db: Session, lead_id: int, motivo: str, tudo: bool = False,
                                   ondas: set[tuple] | None = None) -> int:
    """Cancela os toques pendentes do lead (respondeu, mudou de etapa, foi assumido, opt-out). Avisos de renovação
    (pedido da Maria em 26/11/2026: "você para de mandar os avisos referente àquela determinada empresa, mas não deixe
    de avisar das novas que vem para frente"): param só os da onda de que o cliente já recebeu algum aviso (e os das
    `ondas` informadas, ex.: a do aviso cujo botão ele tocou); os de um certificado de que ele ainda não foi avisado
    (outra campanha ou outra onda) continuam. tudo=True (SAIR para tudo, exclusão de dados): cancela todos. Devolve
    quantos cancelou."""
    pendentes = db.execute(select(Tarefa).where(
        Tarefa.lead_id == lead_id, Tarefa.status == "pendente", Tarefa.tipo == "prospeccao")).scalars().all()
    avisadas = set() if tudo else ondas_ja_avisadas(db, lead_id) | set(ondas or ())
    canceladas = 0
    for t in pendentes:
        if not tudo and aviso_de_certificado_novo(t, avisadas):
            continue
        t.status = "cancelada"
        t.resultado = f"Cancelada automaticamente: {motivo}"
        t.concluida_em = agora()
        canceladas += 1
    return canceladas


def converter_em_parceiro(db: Session, lead: Lead, usuario: Usuario | None) -> Parceiro:
    if lead.parceiro_id:
        existente = db.get(Parceiro, lead.parceiro_id)
        if existente:
            return existente
    parceiro = Parceiro(
        escritorio=lead.empresa, responsavel=lead.responsavel, cnpj=lead.cnpj,
        telefone=lead.whatsapp or lead.telefone, email=lead.email, cidade=lead.cidade, estado=lead.estado,
        data_entrada=date.today(), status="EM ATIVAÇÃO", vendedor_id=lead.vendedor_id, lead_id=lead.id,
        ultimo_contato=lead.ultimo_contato,
    )
    db.add(parceiro)
    db.flush()
    lead.parceiro_id = parceiro.id
    if lead.convertido_em is None:
        lead.convertido_em = agora()
    historico(db, lead.id, "sistema", f"Convertido em parceiro (cadastro de parceiro nº {parceiro.id}).", usuario)
    return parceiro


def registrar_opt_out(db: Session, lead: Lead, usuario: Usuario | None, origem: str = "pedido do contato"):
    if lead.opt_out:
        return
    lead.opt_out = True
    lead.opt_out_em = agora()
    cancelar_tarefas_de_prospeccao(db, lead.id, "opt-out", tudo=True)
    from . import memoria

    memoria.cancelar_retorno(db, lead.id, "O contato pediu para sair")
    historico(db, lead.id, "lgpd", f"Opt-out registrado ({origem}). O sistema não vai sugerir novos contatos.", usuario)
    with config_da_ar(db, lead.tenant_id):  # o SAIR e o link do e-mail chegam fora da tela da marca: os pesos são os dela
        score.atualizar(db, lead)


def registrar_contato(db: Session, lead: Lead, canal: str, descricao: str, usuario: Usuario | None):
    lead.ultimo_contato = agora()
    if lead.status in ("Novo", "Pesquisando", "Abordagem criada"):
        mudar_status(db, lead, "Contatado", usuario)
    elif lead.status == "Contatado":
        mudar_status(db, lead, "Aguardando resposta", usuario)
    historico(db, lead.id, "contato", descricao, usuario, canal)
    if lead.parceiro_id:
        parceiro = db.get(Parceiro, lead.parceiro_id)
        if parceiro:
            parceiro.ultimo_contato = agora()


def registrar_resposta(db: Session, lead: Lead, canal: str, texto: str, usuario: Usuario | None):
    lead.ultimo_contato = agora()
    historico(db, lead.id, "resposta", texto or "O lead respondeu.", usuario, canal)
    if lead.etapa < 2:
        mudar_status(db, lead, "Respondeu", usuario)
    else:
        cancelar_tarefas_de_prospeccao(db, lead.id, "o lead respondeu")


def filtrar_por_usuario(consulta, usuario: Usuario, permissao: str = "leads.ver"):
    """Só os leads que a pessoa alcança (todos, os da equipe ou os próprios; ver app/autorizacao.py)."""
    return autorizacao.filtrar(consulta, usuario, permissao, Lead.vendedor_id)


def pode_ver(usuario: Usuario, lead: Lead, permissao: str = "leads.ver") -> bool:
    return autorizacao.pode(usuario, permissao, lead)


def anonimizar(lead: Lead, manter_bloqueio: bool = False) -> None:
    """Política de retenção: apaga dados de contato e pessoais, mantém só números para estatística.

    Com manter_bloqueio=True (lead que pediu opt-out) ficam só as chaves de deduplicação, o mínimo
    necessário para o sistema não cadastrar e contatar o mesmo escritório de novo.
    """
    for campo in ("responsavel", "cargo", "telefone", "whatsapp", "email", "instagram", "linkedin",
                  "endereco", "socios", "observacoes", "qualificacao", "cnpj", "site", "sinais"):
        setattr(lead, campo, "")
    lead.empresa = f"Lead anonimizado nº {lead.id}"
    lead.anonimizado = True
    if not manter_bloqueio:
        lead.chave_cnpj = lead.chave_dominio = lead.chave_telefone = lead.chave_whatsapp = lead.chave_email = ""
    db = object_session(lead)
    if db is not None and lead.id:
        from . import agente, memoria

        agente.esquecer_lead(db, lead.id)  # as conversas da equipe com o SDR Core que consultaram este lead
        memoria.esquecer(db, lead.id)  # o que a IA anotou das conversas com ele e o retorno marcado


def apagar_conversas_antigas(db: Session, lote: int = 5000) -> int:
    """LGPD (decisão de 14/11/2026): tira da cópia na nuvem as conversas do WhatsApp mais antigas que o prazo de guarda
    (configuração guarda_conversas_meses; 0 = sem prazo). As originais ficam nos celulares e no WhatsApp Leads. Um lote
    por vez (a rotina de hora em hora chama de novo); vale para todas as ARs."""
    from .modelos import ArquivoEnvio, MensagemWhatsApp
    from .seguranca import registrar_log

    # arquivo da tela Conversas que nunca saiu (o WhatsApp Leads não confirmou em 7 dias): não fica guardado à toa
    db.execute(delete(ArquivoEnvio).where(ArquivoEnvio.criado_em < agora() - timedelta(days=7))
               .execution_options(sem_filtro_de_ar=True))
    meses = ler_config_int(db, "guarda_conversas_meses", 0)
    if meses <= 0:
        return 0
    limite = agora() - timedelta(days=round(meses * 30.44))
    velhas = (select(MensagemWhatsApp.id).where(MensagemWhatsApp.criado_em < limite).limit(lote)
              .execution_options(sem_filtro_de_ar=True))
    apagadas = db.execute(delete(MensagemWhatsApp).where(MensagemWhatsApp.id.in_(velhas.scalar_subquery()))
                          .execution_options(sem_filtro_de_ar=True)).rowcount or 0
    from .modelos import MensagemOficial  # as conversas do número oficial (tela API Oficial): o mesmo prazo

    oficiais = (select(MensagemOficial.id).where(MensagemOficial.criado_em < limite).limit(lote)
                .execution_options(sem_filtro_de_ar=True))
    apagadas += db.execute(delete(MensagemOficial).where(MensagemOficial.id.in_(oficiais.scalar_subquery()))
                           .execution_options(sem_filtro_de_ar=True)).rowcount or 0
    from . import memoria  # a memória do lead que nunca mais escreveu: sai com a conversa que ela resume
    from .modelos import MemoriaLead

    for m in db.execute(select(MemoriaLead).where(func.coalesce(MemoriaLead.lida_ate, MemoriaLead.atualizado_em) < limite)
                        .limit(lote).execution_options(sem_filtro_de_ar=True)).scalars().all():
        memoria.sair_do_prazo(db, m, limite)
    from .modelos import AgendamentoOficial, ImagemOficial  # a imagem e o calendário: saem junto com a conversa

    db.execute(delete(AgendamentoOficial).where(AgendamentoOficial.id.in_(
        select(AgendamentoOficial.id).where(AgendamentoOficial.criado_em < limite).limit(lote)
        .execution_options(sem_filtro_de_ar=True).scalar_subquery())).execution_options(sem_filtro_de_ar=True))

    imagens = (select(ImagemOficial.id).where(ImagemOficial.criado_em < limite).limit(lote)
               .execution_options(sem_filtro_de_ar=True))
    db.execute(delete(ImagemOficial).where(ImagemOficial.id.in_(imagens.scalar_subquery()))
               .execution_options(sem_filtro_de_ar=True))
    from .modelos import AnexoWhatsApp  # as fotos e os áudios das Conversas: o mesmo prazo

    anexos = (select(AnexoWhatsApp.id).where(AnexoWhatsApp.criado_em < limite).limit(lote)
              .execution_options(sem_filtro_de_ar=True))
    db.execute(delete(AnexoWhatsApp).where(AnexoWhatsApp.id.in_(anexos.scalar_subquery()))
               .execution_options(sem_filtro_de_ar=True))
    if apagadas:
        registrar_log(db, None, "apagou_conversas_antigas", "mensagens_whatsapp", None,
                      f"{apagadas} mensagens com mais de {meses} meses saíram da cópia na nuvem (prazo de guarda)")
    return apagadas


def dias_de_retencao(db: Session, ar: int | None) -> int:
    """O prazo da retenção na marca `ar`, em dias: o dela (Configurações > Geral, dentro da marca) ou, sem ele, o da
    plataforma. 0 = sem prazo: nada é anonimizado."""
    with config_da_ar(db, ar):
        return min(max(ler_config_int(db, "dias_retencao_perdidos", 365), 0), 36500)


def aplicar_retencao(db: Session, ar: int | None) -> int:
    """Anonimiza os leads da marca `ar` encerrados (ou com opt-out) e sem movimento há mais tempo que o prazo dela. Só os
    dela, e nenhum se ela está sem prazo: anonimizar não tem volta. Quem tem um retorno marcado para a frente espera."""
    dias = dias_de_retencao(db, ar)
    if not ar or not dias:
        return 0
    limite = agora() - timedelta(days=dias)
    candidatos = db.execute(select(Lead).where(
        Lead.tenant_id == ar, Lead.anonimizado.is_(False),
        or_(Lead.status.in_(config.STATUS_PERDIDO), Lead.opt_out.is_(True)),
        Lead.atualizado_em < limite,
        ~select(Tarefa.id).where(Tarefa.lead_id == Lead.id, Tarefa.status == "pendente", Tarefa.tipo == "followup",
                                 Tarefa.data >= agora().date()).exists(),
    )).scalars().all()
    for lead in candidatos:
        anonimizar(lead, manter_bloqueio=lead.opt_out)
        historico(db, lead.id, "lgpd", f"Dados anonimizados pela política de retenção ({dias} dias).")
    return len(candidatos)
