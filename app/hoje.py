"""Quem precisa de mim hoje (auditoria de 11/11/2026, P1.7): uma lista de trabalho só, no topo do Painel.

- Respostas quentes esperando atendimento, com prazo de 2 horas úteis (horário de envio do sistema, dias úteis).
  Em 3 semanas a mediana até alguém atender foi de 18,6 h: o lead quente esfria. Desde 16/11/2026 a equipe toda vê
  todas as respostas da AR (pedido da Maria: quem estiver livre atende, sem "assumir" o lead).
- Respostas mornas para decidir (insistir ou descartar, com motivo).
- Retornos combinados: o lead pediu para falar num dia ("me chama mês que vem"), e a mensagem já vem pronta
  (app/memoria.py, 23/12/2026). Os da pessoa e os de quem ela acompanha, até 7 dias à frente.
- Quem escreveu de novo e ninguém respondeu: a equipe já cuida dele, então a mensagem não vira resposta nova nas
  Oportunidades. A equipe toda vê, como as respostas.
- Tarefas de hoje e atrasadas da pessoa (reunião, ligação, follow-up; os toques de campanha ficam na Minha fila).
- Leads da pessoa em negociação sem movimento há dias e sem nada agendado ("esfriando"). Cada um tem "Ver conversa"
  (a tela Conversas ou, para quem conversou pelo número oficial, a API Oficial) e "Excluir", que marca o lead como
  Perdido com o motivo, para quem pode editar o lead (pedido da Maria em 01/12/2026).
- Parceiros sem venda há muito tempo.
"""

from datetime import date, datetime, time, timedelta

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import selectinload

from . import autorizacao, config, metricas, sdr, util
from .banco import agora, ler_config, ler_config_int
from .modelos import Historico, Lead, Mensagem, Oportunidade, Tarefa, Usuario

PRAZO_HORAS_UTEIS = 2
STATUS_COM_HUMANO = ["Respondeu", "Interessado", "Humano assumiu", "Reunião", "Negociação"]
MOSTRAR = 8  # itens por grupo (o resto fica no link "ver todos")
DIAS_DE_RETORNO = 7     # até quantos dias à frente o retorno combinado já aparece
DIAS_SEM_RESPOSTA = 14  # até quando a mensagem que ninguém respondeu fica na lista


def _horario(db) -> tuple[time, time]:
    def ler(chave: str, padrao: str) -> time:
        try:
            return time.fromisoformat(util.hora_hhmm(ler_config(db, chave), padrao))
        except ValueError:
            return time.fromisoformat(padrao)

    return ler("horario_envio_inicio", "08:30"), ler("horario_envio_fim", "18:00")


def somar_horas_uteis(inicio: datetime, horas: float, abre: time, fecha: time) -> datetime:
    """inicio + N horas contando só o horário de trabalho (segunda a sexta, de `abre` a `fecha`).
    Ex.: resposta às 17:30 com prazo de 2 h úteis (08:30–18:00) → 10:00 do dia útil seguinte."""
    restante = timedelta(hours=horas)
    atual = inicio
    for _ in range(30):  # no máximo algumas semanas de pulos (feriados não são considerados)
        if atual.weekday() >= 5:
            atual = datetime.combine(atual.date() + timedelta(days=7 - atual.weekday()), abre)
            continue
        if atual.time() < abre:
            atual = datetime.combine(atual.date(), abre)
        if atual.time() >= fecha:
            atual = datetime.combine(atual.date() + timedelta(days=1), abre)
            continue
        fim_do_dia = datetime.combine(atual.date(), fecha)
        if atual + restante <= fim_do_dia:
            return atual + restante
        restante -= fim_do_dia - atual
        atual = datetime.combine(atual.date() + timedelta(days=1), abre)
    return atual + restante


def prazo_para_assumir(db, criado_em: datetime) -> datetime:
    abre, fecha = _horario(db)
    return somar_horas_uteis(criado_em, PRAZO_HORAS_UTEIS, abre, fecha)


def _tempo(delta: timedelta) -> str:
    minutos = max(int(delta.total_seconds() // 60), 0)
    if minutos < 60:
        return f"{minutos} min"
    horas = minutos // 60
    return f"{horas} h" if horas < 48 else f"{horas // 24} dias"


def _da_memoria(db, usuario: Usuario, momento: datetime) -> dict:
    """Os retornos combinados e quem escreveu de novo. Vazio com o módulo do agente desligado: os retornos já marcados
    aparecem então nas tarefas da pessoa, como as outras."""
    from . import memoria

    grupos = {"retomar": [], "retomar_depois": [], "escreveram": []}
    if not autorizacao.modulos_ligados(db)["agente"]:
        return grupos
    hoje = momento.date()
    retornos = db.execute(autorizacao.filtrar(select(Tarefa).join(Lead, Tarefa.lead_id == Lead.id).where(
        Tarefa.angulo == memoria.RETORNO, Tarefa.status == "pendente", Lead.opt_out.is_(False),
        Tarefa.data <= hoje + timedelta(days=DIAS_DE_RETORNO)), usuario, "tarefas.editar", Tarefa.usuario_id)
        .options(selectinload(Tarefa.lead), selectinload(Tarefa.usuario))
        .order_by(Tarefa.data, Tarefa.hora, Tarefa.id).limit(50)).scalars().all()
    escreveram = []
    if autorizacao.pode(usuario, "oportunidades.ver"):
        ids = db.execute(select(Mensagem.lead_id).join(Lead, Mensagem.lead_id == Lead.id).where(
            Mensagem.direcao == "entrada", Mensagem.criado_em >= momento - timedelta(days=DIAS_SEM_RESPOSTA),
            func.coalesce(Mensagem.modo, "") != "robo", Lead.opt_out.is_(False), Lead.anonimizado.is_(False),
            ~exists().where(Oportunidade.lead_id == Lead.id, Oportunidade.status == "nova"))
            .group_by(Mensagem.lead_id).order_by(func.max(Mensagem.criado_em).desc()).limit(500)).scalars().all()
        por_id = {lead.id: lead for lead in db.execute(select(Lead).where(Lead.id.in_(ids)).options(
            selectinload(Lead.humano), selectinload(Lead.vendedor))).scalars()} if ids else {}
        escreveram = [por_id[i] for i in ids if i in por_id]
    vistas = memoria.visoes(db, usuario, [t.lead for t in retornos] + escreveram)
    # o Admin Master vê os leads de todas as marcas: os de uma com o módulo desligado ficam de fora
    for t in (t for t in retornos if t.lead_id in vistas):
        v = vistas[t.lead_id]
        marcado = v["retorno"] or {}
        se_for_este = marcado if marcado.get("tarefa_id") == t.id else {}  # a equipe pode ter marcado outro dia antes
        texto = se_for_este.get("mensagem") or (t.mensagem if v["inteira"] else memoria.texto_neutro(t.lead, v["nome"]))
        grupos["retomar" if t.data <= hoje else "retomar_depois"].append({
            "t": t, "lead": t.lead, "atrasada": t.data < hoje, "texto": texto,
            "motivo": se_for_este.get("motivo", ""), "periodo": se_for_este.get("periodo", ""),
            "com": t.usuario.nome if t.usuario and t.usuario_id != usuario.id else ""})
    ja_estao = {i["lead"].id for i in grupos["retomar"]}
    for lead in (lead for lead in escreveram if lead.id in vistas):
        v, dono = vistas[lead.id], lead.humano or lead.vendedor
        if v["espera"] and lead.id not in ja_estao:
            grupos["escreveram"].append({"lead": lead, "v": v, "espera": _tempo(momento - v["ultima_dele"]),
                                         "com": dono.nome if dono and dono.id != usuario.id else ""})
    return grupos


def itens(db, usuario: Usuario) -> dict:
    """Tudo o que espera a pessoa agora, já em ordem de urgência."""
    from . import memoria

    momento = agora()
    resultado = {"ate": memoria.ultima_mensagem(db), "quentes": [], "mornas": 0, "morna_mais_antiga": "", "tarefas": [],
                 "esfriando": [], "conversa_oficial": set(), "pode_excluir": set(), "parceiros": [], "total": 0,
                 "abre_lead": set(), "pode_responder": set(), **_da_memoria(db, usuario, momento)}
    da_memoria = [i["lead"] for grupo in ("retomar", "retomar_depois", "escreveram") for i in resultado[grupo]]
    nos_retornos = {i["t"].id for grupo in ("retomar", "retomar_depois") for i in resultado[grupo]}

    if autorizacao.pode(usuario, "oportunidades.ver"):
        novas = db.execute(
            select(Oportunidade).join(Lead, Oportunidade.lead_id == Lead.id).where(Oportunidade.status == "nova")
            .options(selectinload(Oportunidade.lead)).order_by(Oportunidade.criado_em)).scalars().all()
        for o in novas:
            if o.temperatura != "quente":
                continue
            prazo = prazo_para_assumir(db, o.criado_em)
            resultado["quentes"].append({"o": o, "prazo": prazo, "atrasada": momento > prazo,
                                         "espera": _tempo(momento - o.criado_em),
                                         "falta": _tempo(prazo - momento) if prazo > momento else "",
                                         "passou": _tempo(momento - prazo) if momento > prazo else ""})
        # o nome da empresa só vira link para quem pode abrir a ficha do lead (senão a ficha dá "não encontrada")
        resultado["abre_lead"] = autorizacao.ids_que_pode(usuario, "leads.ver", [q["o"].lead for q in resultado["quentes"]])
        mornas = [o for o in novas if o.temperatura != "quente"]
        resultado["mornas"] = len(mornas)
        resultado["morna_mais_antiga"] = _tempo(momento - mornas[0].criado_em) if mornas else ""

    tarefas = db.execute(select(Tarefa).where(
        Tarefa.usuario_id == usuario.id, Tarefa.status == "pendente", Tarefa.tipo != "prospeccao",
        Tarefa.data <= date.today()).options(selectinload(Tarefa.lead))
        .order_by(Tarefa.data, Tarefa.hora).limit(50)).scalars().all()
    resultado["tarefas"] = [{"t": t, "atrasada": t.data < date.today(), "dias": (date.today() - t.data).days}
                            for t in tarefas if t.id not in nos_retornos]

    resultado["abre_lead"] |= autorizacao.ids_que_pode(usuario, "leads.ver", da_memoria)
    resultado["pode_responder"] = autorizacao.ids_que_pode(usuario, "leads.editar", da_memoria)
    com_whatsapp = {lead.id for lead in da_memoria if lead.whatsapp}
    if autorizacao.pode(usuario, "leads.ver"):
        dias = ler_config_int(db, "dias_lead_parado", 7)
        meus = db.execute(select(Lead).where(
            Lead.status.in_(STATUS_COM_HUMANO), Lead.opt_out.is_(False), Lead.anonimizado.is_(False),
            or_(Lead.vendedor_id == usuario.id, Lead.humano_id == usuario.id))).scalars().all()
        ids = [l.id for l in meus]
        ultimo = dict(db.execute(select(Historico.lead_id, func.max(Historico.criado_em))
                                 .where(Historico.lead_id.in_(ids)).group_by(Historico.lead_id)).all()) if ids else {}
        agendados = set(db.execute(select(Tarefa.lead_id).where(
            Tarefa.lead_id.in_(ids), Tarefa.status == "pendente", Tarefa.data >= date.today())).scalars()) if ids else set()
        limite = momento - timedelta(days=dias)
        for lead in meus:
            movimento = max(filter(None, [ultimo.get(lead.id), lead.ultimo_contato, lead.criado_em]))
            if movimento < limite and lead.id not in agendados:
                resultado["esfriando"].append({"lead": lead, "dias": (momento - movimento).days})
        # a equipe já encerrou (vendeu, não quis, descartou): ninguém cobra retomar

        ultimas = memoria._ultimas(db, [e["lead"] for e in resultado["esfriando"]])
        resultado["esfriando"] = [e for e in resultado["esfriando"] if not ultimas[e["lead"].id][2]
                                  and ultimas[e["lead"].id][3] not in config.RESULTADOS_FECHADOS]
        resultado["esfriando"].sort(key=lambda e: -e["dias"])
        esfriando = [e["lead"] for e in resultado["esfriando"]]
        # "Ver conversa" abre a tela em que o cliente conversou (número oficial ou números QR), como nas Oportunidades;
        # "Excluir" (marcar como Perdido) só aparece para quem pode editar o lead (a rota confere de novo)
        com_whatsapp |= {l.id for l in esfriando if l.whatsapp}
        resultado["pode_excluir"] = autorizacao.ids_que_pode(usuario, "leads.editar", esfriando)
    resultado["conversa_oficial"] = sdr.conversa_pelo_oficial(db, com_whatsapp)

    if autorizacao.pode(usuario, "parceiros.ver"):
        resultado["parceiros"] = metricas.parceiros_parados(db, usuario)[:MOSTRAR]

    resultado["total"] = resultado["mornas"] + sum(len(resultado[grupo]) for grupo in (
        "quentes", "retomar", "escreveram", "tarefas", "esfriando", "parceiros"))
    resultado["atrasadas"] = sum(1 for grupo in ("quentes", "retomar", "tarefas") for i in resultado[grupo] if i["atrasada"])
    return resultado
