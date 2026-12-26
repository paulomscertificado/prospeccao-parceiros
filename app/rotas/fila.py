"""Tela Minha fila: os disparos da pessoa num lugar só. O que está na fila do WhatsApp agora, o que ainda vai sair
(e por que ainda não saiu), o que saiu ou falhou e o registro (log) dos disparos. Cada um vê os próprios; admin e
gestor podem ver a fila de outra pessoa ou da equipe toda."""

from collections import Counter
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session, selectinload
from starlette.concurrency import run_in_threadpool

from .. import autorizacao, campanhas, config, mensagens, sdr, util
from ..banco import agora, ler_config, obter_db
from ..modelos import Campanha, Lead, LogAuditoria, Mensagem, Tarefa, Usuario
from ..seguranca import exige, registrar_log, ve_tudo, verificar_csrf
from ..web import avisar, tela, voltar
from .envios import STATUS_ENVIO

rotas = APIRouter()


def _numero_da_pessoa(db, usuario: Usuario) -> str:
    """O WhatsApp da pessoa (o limite diário é de cada número); sem número próprio, o principal."""
    from .. import conexoes

    proprio = conexoes.em_uso(db, usuario)
    return proprio.id if proprio else conexoes.PRINCIPAL


ABAS = ("proximos", "fila", "historico", "registro")
# Quando: cada toque fica em um só (a soma dá o Todos). Atrasado = passou mais de campanhas.TOLERANCIA_ATRASO da hora
# marcada e ainda não saiu, ou foi remarcado pelo sistema porque estava atrasado; fica só em Atrasados. Pedido da Maria
# em 30/11/2026 ("você está misturando os programados com os atrasados.... está calculando errado"): antes havia "Hoje
# e atrasados" (os de hoje que ainda iam sair junto com os atrasados) e "Próximos dias" contava também os de amanhã.
PERIODOS = [("todos", "Todos"), ("atrasados", "Atrasados"), ("hoje", "Hoje"), ("amanha", "Amanhã"),
            ("proximos", "Próximos dias")]
# Situação de cada toque que ainda não saiu: (rótulo curto do filtro, cor do selo). Nesta ordem na tela.
# "Programado" é só o que ainda vai sair no horário marcado; o atrasado que o sistema remarcou é "Remarcado".
SITUACOES = {
    "clique": ("Aguardando seu clique", "selo-alerta"),
    "sem_whatsapp": ("WhatsApp em branco", "selo-erro"),
    "sem_email": ("Sem e-mail", "selo-erro"),
    "email_manual": ("E-mail só pelo Disparar", "selo-alerta"),
    "horario": ("Fora do horário", "selo-baixo"),
    "remarcado": ("Remarcado", "selo-alerta"),
    "programado": ("Programado", "selo-azul"),
    "rodada": ("Sai na próxima rodada", "selo-ok"),
    "sozinho": ("Sai sozinho", "selo-ok"),
    "parado": ("Automação parada", "selo-baixo"),
}
DIAS_SEMANA = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
# Situações da aba Histórico: o que saiu ou falhou (o que está na fila do WhatsApp tem a aba dele)
SITUACOES_HISTORICO = {k: v for k, v in STATUS_ENVIO.items() if k not in ("na_fila", "recebida")}
LIMITE_PENDENTES = 10000  # trava: numa fila maior que isto, as telas contam só os primeiros (atrasados antes) e avisam
LIMITE_MOSTRAR = 200      # toques mostrados de uma vez (a página não pode ficar pesada; os filtros acham o resto)
LIMITE_HISTORICO = 300    # mensagens mostradas em cada aba, as mais novas (os números contam todas)
LIMITE_REGISTRO = 50      # disparos e testes mostrados no Registro, os mais novos
# Ordem dos toques nas telas (Minha fila e Envios): pelo dia e pela hora que o toque perdeu ou, se não perdeu, pelos
# marcados. Assim todos os atrasados vêm primeiro, o mais antigo antes, e os limites acima nunca cortam um atrasado no
# lugar de um que está no horário (no dia de hoje, quem passou da hora vem antes de quem ainda está no horário). O
# remarcado pelo sistema (atrasado_desde, numa vaga nova às vezes dias à frente) entra pela hora que perdeu; os outros
# seguem pelo dia e pela hora marcados, como antes. "HH:MM" de atrasado_desde: o texto da data e hora (AAAA-MM-DD
# HH:MM:SS, no SQLite e no PostgreSQL), a partir do 12º caractere.
ORDEM_DA_FILA = (func.coalesce(func.date(Tarefa.atrasado_desde), Tarefa.data),
                 func.coalesce(func.substr(cast(Tarefa.atrasado_desde, String), 12, 5), Tarefa.hora), Tarefa.id)


# O e-mail das Empresas novas espera o WhatsApp da empresa só até acabar o dia dele (_previsao)
SEM_ESPERAR = "se o WhatsApp não sair até o fim do dia do e-mail, o e-mail sai sem esperar"


def _marcado(t: Tarefa) -> datetime:
    """Data e hora marcadas do toque (sem hora: o começo do dia; a janela leva para o horário de envio)."""
    try:
        hora = time(int((t.hora or "")[:2]), int((t.hora or "")[3:5]))
    except ValueError:
        hora = time(0, 0)
    return datetime.combine(t.data, hora)


def _previsao(t: Tarefa, recentes, recentes_email, espera_whatsapp, automaticas, janela,
              previsto_zap) -> tuple[datetime | None, str]:
    """(horário previsto de saída, por que mudou) do toque automático: o marcado (nunca antes de agora), ou quando
    completam as 20 h do último envio do canal para a empresa, ou depois do WhatsApp da empresa (e-mail das Empresas
    novas), levado para o próximo horário de envio (campanhas.JanelaDeEnvio). A fila manda um por vez em cada número, a
    cada 8 a 12 minutos: com muitos na mesma hora, alguns saem uns minutos depois."""
    if janela is None:
        return None, ""
    base, mudou = max(_marcado(t), agora()), ""
    ultimos = recentes if t.canal == "whatsapp" else recentes_email
    ultimo = ultimos.get(t.lead_id) if isinstance(ultimos, dict) else None
    horas = janela.horas(t.canal)
    if ultimo and ultimo + timedelta(hours=horas) > base:
        base = ultimo + timedelta(hours=horas)
        mudou = (f"sai quando completar {horas} h do último {'e-mail' if t.canal == 'email' else 'WhatsApp'} para a "
                 "empresa (nunca dois no mesmo dia)")
    if t.canal == "email" and t.id in espera_whatsapp:
        antes = [(m, p) for m, p in (previsto_zap or {}).get((t.campanha_id, t.lead_id), []) if m <= _marcado(t)]
        if not antes:
            return None, ""  # os WhatsApps da empresa não estão na lista: sem como saber quando ele sai
        # a fila de e-mail segura o e-mail enquanto a empresa tem WhatsApp antes dele (com até 2 dias de atraso no dia
        # do e-mail), mas só até acabar o dia do e-mail: depois disso ele sai sem esperar
        # (campanhas._whatsapp_da_empresa_pendente). O WhatsApp sem horário (espera um clique ou um ajuste) segura o
        # e-mail até lá (30/11/2026)
        limite = t.data - timedelta(days=campanhas.DIAS_ATRASO_AUTOMATICO)
        saidas = [p for m, p in antes if m.date() >= limite]
        if saidas:
            fim_do_dia = datetime.combine(t.data + timedelta(days=1), time(0, 0))
            espera_ate = min(fim_do_dia, max(p or fim_do_dia for p in saidas))
            if espera_ate > base:  # quem dá a hora é o WhatsApp (ou o fim do dia), não as 20 h do e-mail
                base, mudou = espera_ate, (SEM_ESPERAR if espera_ate == fim_do_dia else "")
    renovacao = isinstance(automaticas, dict) and automaticas.get(t.campanha_id) == "renovacao"
    previsto = janela.proxima(base, renovacao, t.canal)
    if previsto and previsto > base + timedelta(minutes=1) and not mudou:
        mudou = "fica para o próximo horário de envio" + (" da Renovação" if renovacao else "")
    return previsto, mudou


def quando_sai(momento: datetime, hoje: date) -> str:
    """"hoje às 15:00", "amanhã às 08:41" ou "18/11 às 10:00"."""
    if momento.date() == hoje:
        return f"hoje às {momento:%H:%M}"
    if momento.date() == hoje + timedelta(days=1):
        return f"amanhã às {momento:%H:%M}"
    return f"{momento:%d/%m} às {momento:%H:%M}"


def situacao_e_previsao(t: Tarefa, hoje: date, no_horario: bool, conversaram: set[int], email_auto: bool,
                        whats_auto: bool, automaticas: set[int] = frozenset(), com_anterior: set[int] = frozenset(),
                        recentes=frozenset(), espera_whatsapp: set[int] = frozenset(), recentes_email=frozenset(),
                        janela=None, previsto_zap=None) -> tuple[str, str, datetime | None]:
    """(situação, explicação, horário previsto de saída) do toque que ainda não saiu, em linguagem simples. O que pede
    uma ação da pessoa (WhatsApp ou e-mail em branco) aparece também nos toques dos próximos dias, para dar tempo de
    corrigir.
    automaticas = campanhas cujo WhatsApp sai sozinho depois da aprovação (campanhas.campanhas_que_saem_sozinhas);
    com_anterior = toques que esperam o toque anterior da mesma empresa sair (campanhas.toques_com_anterior_pendente);
    recentes = leads que receberam WhatsApp há menos de 20 h (campanhas.leads_com_whatsapp_recente);
    espera_whatsapp = e-mails de Empresas novas que esperam o WhatsApp da empresa sair primeiro
    (campanhas.emails_que_esperam_whatsapp);
    recentes_email = leads que receberam e-mail há menos de 20 h (campanhas.leads_com_contato_recente).
    Com recentes/recentes_email como {lead: hora do último envio} (campanhas.ultimos_envios_recentes) e a janela
    (campanhas.janela_de_envio), o toque que sai sozinho ganha o horário previsto (pedido da Maria em 17/11/2026:
    "coloque o horário exato que vai sair o disparo"); previsto_zap = {(campanha, lead): [(marcado, previsto)]} dos
    WhatsApps, para o e-mail das Empresas novas que espera o WhatsApp da empresa."""
    lead = t.lead
    if not sdr.recebe_automatico(lead, t):
        return "parado", "Automação parada para este lead (respondeu, opt-out ou está com alguém)", None
    if t.canal == "email" and not lead.email:
        return "sem_email", "Sem e-mail cadastrado", None
    if t.canal == "whatsapp" and not (lead.whatsapp or "").strip():
        return "sem_whatsapp", "WhatsApp em branco: cadastre o número na ficha da empresa para a mensagem sair", None
    da_campanha_automatica = campanhas.toque_sai_sozinho(t, automaticas, hoje)
    sozinho = t.canal == "whatsapp" and whats_auto and (
        da_campanha_automatica or bool(lead.consentimento) or lead.id in conversaram)
    espera_anterior = t.canal == "whatsapp" and t.id in com_anterior
    automatico = email_auto if t.canal == "email" else (sozinho and not espera_anterior)
    previsto, mudou = (_previsao(t, recentes, recentes_email, espera_whatsapp, automaticas, janela, previsto_zap)
                       if automatico else (None, ""))
    depois = f"; {mudou}" if mudou else ""
    # sai sozinho, mas não agora (horário da Renovação, ou as 20 h desde o último envio do canal)
    fora_da_hora = bool(previsto and previsto > agora() + timedelta(minutes=1))
    if t.data > hoje:
        quando = f"Programado para {t.data:%d/%m} às {t.hora or '09:00'}"
        if t.canal == "whatsapp":
            quando += (" (espera o toque anterior sair)" if espera_anterior
                       else " (sai sozinho)" if sozinho else " (vai esperar o seu clique)")
        elif t.id in espera_whatsapp:
            quando += " (depois do WhatsApp desta empresa)"
        return "programado", quando + depois, previsto
    if t.canal == "email":
        if not email_auto:
            return "email_manual", "Envio automático de e-mail desligado: use Disparar campanha e-mail", None
        if not no_horario:
            espera = f" e o WhatsApp desta empresa; {SEM_ESPERAR}" if mudou == SEM_ESPERAR else ""
            return "horario", "Aguardando o horário de envio" + espera, previsto
        if t.data == hoje and (t.hora or "00:00") > agora().strftime("%H:%M"):
            depois_do_zap = " (depois do WhatsApp desta empresa)" if t.id in espera_whatsapp else ""
            return "programado", f"Programado para hoje às {t.hora}{depois_do_zap}{depois}", previsto
        if t.id in espera_whatsapp:
            return ("programado", "Sai sozinho depois do WhatsApp desta empresa (o WhatsApp tem prioridade)" + depois,
                    previsto)
        if lead.id in recentes_email:
            return "programado", ("Sai sozinho depois: a empresa recebeu e-mail há menos de "
                                  f"{campanhas.HORAS_MINIMAS_FILA_AUTOMATICA} h (nunca dois no mesmo dia)"), previsto
        if fora_da_hora:
            return "horario", "Aguardando o horário de envio" + (f" ({mudou})" if mudou else ""), previsto
        return "rodada", "Sai na próxima rodada da fila (a cada minuto)", None
    if espera_anterior:
        return "clique", "Aguardando: o toque anterior desta empresa ainda não saiu (envie o anterior primeiro)", None
    if sozinho:
        if not no_horario:
            return "horario", "Aguardando o horário de envio", previsto
        if t.data == hoje and (t.hora or "00:00") > agora().strftime("%H:%M"):
            return "programado", f"Programado para hoje às {t.hora} (sai sozinho){depois}", previsto
        if lead.id in recentes:
            return "programado", ("Sai sozinho depois: a empresa recebeu WhatsApp há menos de "
                                  f"{campanhas.HORAS_MINIMAS_FILA_AUTOMATICA} h (nunca dois no mesmo dia)"), previsto
        if fora_da_hora:
            return "horario", "Aguardando o horário de envio" + (f" ({mudou})" if mudou else ""), previsto
        if da_campanha_automatica:
            return "sozinho", f"Sai sozinho: {campanhas.motivo_automatico(automaticas, t.campanha_id)} (um por vez, com pausas)", None
        return "sozinho", "Sai sozinho (contato já conversou com a empresa)", None
    if t.campanha_id in automaticas:
        if not whats_auto:  # não é atraso: a fila automática do WhatsApp está desligada (30/11/2026)
            return "clique", ('Aguardando seu clique: "A fila manda o WhatsApp sozinha" está desligado em '
                              "Configurações"), None
        return "clique", (f"Aguardando seu clique: atrasado mais de {campanhas.DIAS_ATRASO_AUTOMATICO} dias, "
                          "não sai sozinho"), None
    return "clique", "Aguardando seu clique (WhatsApp de hoje ou Disparar campanha WhatsApp)", None


def _situacao(t: Tarefa, hoje: date, no_horario: bool, conversaram: set[int], email_auto: bool,
              whats_auto: bool, automaticas: set[int] = frozenset(),
              com_anterior: set[int] = frozenset(), recentes: set[int] = frozenset(),
              espera_whatsapp: set[int] = frozenset(), recentes_email: set[int] = frozenset()) -> tuple[str, str]:
    """(situação, explicação) de por que o toque ainda não saiu: situacao_e_previsao sem o horário previsto."""
    chave, motivo, _ = situacao_e_previsao(t, hoje, no_horario, conversaram, email_auto, whats_auto, automaticas,
                                           com_anterior, recentes, espera_whatsapp, recentes_email)
    return chave, motivo


def texto_do_atraso(desde: datetime, momento: datetime) -> str:
    """"atrasado há 3 dias" (de outro dia), "atrasado há 2 h" ou "atrasado há 45 min" (de hoje)."""
    dias = (momento.date() - desde.date()).days
    if dias > 0:
        return f"atrasado há {dias} dia{'s' if dias > 1 else ''}"
    minutos = max(0, int((momento - desde).total_seconds()) // 60)
    return f"atrasado há {minutos // 60} h" if minutos >= 60 else f"atrasado há {minutos} min"


def itens_da_fila(tarefas, hoje: date, no_horario: bool, conversaram, email_auto: bool, whats_auto: bool, automaticas,
                  com_anterior, recentes, espera_whatsapp, recentes_email, janela=None) -> list[dict]:
    """Situação, explicação e horário previsto de saída de cada toque (Minha fila e Envios), na ordem recebida. Os
    WhatsApps são calculados primeiro: o e-mail das Empresas novas que espera o WhatsApp da empresa sai depois dele.
    Atrasado (pedido da Maria em 30/11/2026): passou mais de campanhas.TOLERANCIA_ATRASO da hora marcada e ainda não
    saiu, de hoje ou de outro dia, ou foi remarcado pelo sistema porque estava atrasado (campanhas.atrasado_desde).
    "Programado" fica só para o que ainda vai sair no horário: o atrasado que espera as 20 h ou o WhatsApp da empresa
    aparece como "Sai sozinho" (com o horário previsto ao lado) e o remarcado pelo sistema como "Remarcado"."""
    calculado, previsto_zap = {}, {}
    momento = agora()
    for t in sorted(tarefas, key=lambda t: t.canal != "whatsapp"):
        chave, motivo, previsto = situacao_e_previsao(
            t, hoje, no_horario, conversaram, email_auto, whats_auto, automaticas, com_anterior, recentes,
            espera_whatsapp, recentes_email, janela, previsto_zap)
        if t.canal == "whatsapp" and t.data >= hoje - timedelta(days=campanhas.DIAS_ATRASO_AUTOMATICO):
            # quando o WhatsApp sai, para o e-mail das Empresas novas que espera por ele (a fila de e-mail segura o
            # e-mail enquanto a empresa tem WhatsApp antes dele, com até 2 dias de atraso): o previsto, agora (sai na
            # próxima rodada da fila) ou None (espera um clique ou um ajuste: o e-mail também espera) (30/11/2026)
            saida = previsto or (max(_marcado(t), momento) if chave in SAEM_NA_RODADA else None)
            previsto_zap.setdefault((t.campanha_id, t.lead_id), []).append((_marcado(t), saida))
        calculado[t.id] = (chave, motivo, previsto)
    itens = []
    for t in tarefas:
        calculada, motivo, previsto = calculado[t.id]
        chave = calculada
        desde = campanhas.atrasado_desde(t, momento)
        if desde is not None and t.atrasado_desde is not None:  # estava atrasado e o sistema remarcou
            agora_sai = quando_sai(campanhas.momento_do_toque(t.data, t.hora), hoje)
            era = f"Era para {desde:%d/%m} às {desde:%H:%M} e não saiu: o sistema remarcou para {agora_sai}"
            marcado = next((m for m in (f"Programado para hoje às {t.hora}",
                                        f"Programado para {t.data:%d/%m} às {t.hora or '09:00'}")
                            if calculada == "programado" and motivo.startswith(m)), None)
            motivo = (era + motivo[len(marcado):]) if marcado else f"{era}. {motivo}"
            if chave in REMARCADO_SAI_SOZINHO:  # o que depende de você (clique, contato em branco...) fica à mostra
                chave = "remarcado"
        elif desde is not None and chave == "programado":
            chave = "sozinho"  # passou da hora: sai sozinho depois (20 h do último envio ou depois do WhatsApp)
        rotulo, classe = SITUACOES[chave]
        itens.append({"t": t, "situacao": chave, "rotulo": rotulo, "classe": classe, "motivo": motivo,
                      "previsto": quando_sai(previsto, hoje) if previsto else "", "previsto_em": previsto,
                      "atrasado": desde is not None, "atrasado_desde": desde,
                      "atraso": texto_do_atraso(desde, momento) if desde is not None else "",
                      "dias": (hoje - desde.date()).days if desde is not None else 0,
                      # sem horário previsto, o "Quantos saem por hora" conta agora só o que sai na próxima rodada
                      # (pela situação calculada: o atrasado que vira "Sai sozinho" sem horário continua sem hora)
                      "sai_na_rodada": calculada in SAEM_NA_RODADA})
    return itens


# Remarcado pelo sistema, com uma destas situações, aparece como "Remarcado" (vai sair sozinho na vaga nova); com as
# outras (clique, WhatsApp ou e-mail em branco, automação parada...) a situação mostra o que falta para ele sair.
REMARCADO_SAI_SOZINHO = {"programado", "horario", "rodada", "sozinho"}


SAEM_NA_RODADA = {"rodada", "sozinho"}  # saem sozinhos na próxima rodada da fila, sem horário calculado


def proximos_envios(db: Session, hoje: date, canal: str, alvos, lead_id: int = 0) -> tuple[list[dict], bool]:
    """Os toques das campanhas ativas que ainda não saíram (atrasados, de hoje e dos próximos 7 dias), na ORDEM_DA_FILA e
    já com a situação de cada um (itens_da_fila). A Minha fila e a tela Envios contam por aqui, e a fila vem inteira: os
    números, os filtros e a busca valem para todos os envios (24/12/2026: só os 600 primeiros entravam na conta). O
    segundo valor diz se ela passou de LIMITE_PENDENTES: aí vêm só os primeiros, e a tela avisa.
    alvos: de quem (donos da campanha ou responsáveis pelo lead); None = de todos."""
    canais = [canal] if canal in ("email", "whatsapp") else ["email", "whatsapp"]
    consulta = (select(Tarefa).join(Campanha, Tarefa.campanha_id == Campanha.id).outerjoin(Lead, Tarefa.lead_id == Lead.id)
                .where(Tarefa.status == "pendente", Campanha.status == "ativa", Tarefa.canal.in_(["email", "whatsapp"]),
                       # toque do canal, ou de outro canal mas com a versão reserva deste canal pronta
                       or_(Tarefa.canal.in_(canais),
                           *([Tarefa.mensagem_whatsapp != ""] if "whatsapp" in canais else []),
                           *([Tarefa.mensagem_email != ""] if "email" in canais else [])),
                       # o atrasado que o sistema remarcou aparece em Atrasados mesmo com a vaga nova longe (30/11/2026)
                       or_(Tarefa.data <= hoje + timedelta(days=7), Tarefa.atrasado_desde.is_not(None))))
    if alvos is not None:
        consulta = consulta.where(or_(Campanha.usuario_id.in_(alvos), Lead.vendedor_id.in_(alvos)))
    if lead_id:
        consulta = consulta.where(Tarefa.lead_id == lead_id)
    tarefas = db.execute(consulta.options(selectinload(Tarefa.lead))  # o lead junto: sem 1 consulta por toque
                         .order_by(*ORDEM_DA_FILA).limit(LIMITE_PENDENTES + 1)).scalars().all()
    cortou = len(tarefas) > LIMITE_PENDENTES
    tarefas = tarefas[:LIMITE_PENDENTES]
    no_horario = mensagens.dentro_do_horario(db)
    conversaram = campanhas.leads_que_conversaram(db, [t.lead_id for t in tarefas if t.canal == "whatsapp"])
    email_auto = ler_config(db, "enviar_email_automatico") == "1"
    whats_auto = ler_config(db, "enviar_whatsapp_automatico") == "1"
    automaticas = campanhas.campanhas_que_saem_sozinhas(db)
    com_anterior = campanhas.toques_com_anterior_pendente(db, tarefas)
    # com a hora do último envio de cada empresa: a tela mostra quando o toque sai (17/11/2026)
    recentes = campanhas.ultimos_envios_recentes(db, [t.lead_id for t in tarefas if t.canal == "whatsapp"], "whatsapp")
    espera_whatsapp = campanhas.emails_que_esperam_whatsapp(db, tarefas)
    recentes_email = campanhas.ultimos_envios_recentes(db, [t.lead_id for t in tarefas if t.canal == "email"], "email")
    return itens_da_fila(tarefas, hoje, no_horario, conversaram, email_auto, whats_auto, automaticas, com_anterior,
                         recentes, espera_whatsapp, recentes_email, campanhas.janela_de_envio(db)), cortou


def por_hora(itens: list[dict], hoje: date) -> dict:
    """Quantos WhatsApps e quantos e-mails saem em cada hora, dia a dia, pela previsão de saída de cada envio (a mesma
    do "sai amanhã às 08:41"), e quantos não têm hora para sair (esperam um clique ou um ajuste, como o WhatsApp em
    branco). Pedido da Maria em 23/11/2026: "coloque dados de quantas mensagens vão sair por hora, quantos e-mails
    também". A fila manda um por vez, com pausas: numa hora cheia, parte sai na hora seguinte. Mostra os próximos 7
    dias, como a lista: o que sai depois (um remarcado para uma vaga longe, ou um e-mail do 7º dia que fica para o dia
    seguinte) não entra, para não fazer um dia pela metade (30/11/2026)."""
    dias: dict[date, dict[int, dict[str, int]]] = {}
    sem_hora = {"whatsapp": 0, "email": 0}
    agora_ = agora()
    ate = hoje + timedelta(days=7)
    for p in itens:
        t = p["t"]
        if t.canal not in sem_hora:
            continue
        momento = p.get("previsto_em")
        if momento is None and p.get("sai_na_rodada", p["situacao"] in SAEM_NA_RODADA):
            momento = max(_marcado(t), agora_)
        if momento is None:
            sem_hora[t.canal] += 1
            continue
        if momento.date() > ate:
            continue
        dias.setdefault(momento.date(), {}).setdefault(momento.hour, {"whatsapp": 0, "email": 0})[t.canal] += 1
    blocos = []
    for d in sorted(dias):
        horas = dias[d]
        linhas = [(h, horas.get(h, {"whatsapp": 0, "email": 0})) for h in range(min(horas), max(horas) + 1)]
        titulo, detalhe = _titulo_do_dia(d, hoje)
        blocos.append({"dia": d, "titulo": titulo, "detalhe": detalhe, "horas": linhas,
                       "total": {c: sum(v[c] for _, v in linhas) for c in ("whatsapp", "email")}})
    return {"dias": blocos, "sem_hora": sem_hora}


def _no_periodo(p: dict, periodo: str, hoje: date) -> bool:
    """Atrasados, Hoje, Amanhã e Próximos dias não se repetem: cada toque fica em um só e a soma dá o Todos (30/11/2026).
    O atrasado (passou da hora marcada, ou o sistema o remarcou porque estava atrasado) fica só em Atrasados, mesmo
    que a vaga nova seja hoje ou num dia seguinte."""
    if periodo == "todos":
        return True
    if p["atrasado"]:
        return periodo == "atrasados"
    d = p["t"].data
    if periodo == "hoje":
        return d <= hoje
    if periodo == "amanha":
        return d == hoje + timedelta(days=1)
    if periodo == "proximos":
        return d > hoje + timedelta(days=1)
    return periodo != "atrasados"  # opção desconhecida: sem filtro


def _agrupar_por_dia(itens: list[dict], hoje: date, mostrar: int | None = None) -> list[dict]:
    """Atrasados num grupo só (o mais antigo primeiro); depois um grupo por dia (Hoje, Amanhã, Quinta-feira...), na
    ordem do envio. Com mostrar, só os primeiros aparecem, e o "total" de cada grupo conta também os que não couberam."""
    atrasados, por_dia, total = [], {}, Counter()
    for n, p in enumerate(itens):
        # de ontem perto da meia-noite, ainda na folga: fica em Hoje, como no filtro
        d = None if p["atrasado"] else max(p["t"].data, hoje)
        total[d] += 1
        if mostrar is None or n < mostrar:
            (atrasados if d is None else por_dia.setdefault(d, [])).append(p)
    grupos = []
    if atrasados:
        grupos.append({"titulo": "Atrasados", "detalhe": "passaram da hora marcada e ainda não saíram", "atrasado": True,
                       "itens": sorted(atrasados, key=lambda p: p["atrasado_desde"]), "total": total[None]})
    for d in sorted(por_dia):
        titulo, detalhe = _titulo_do_dia(d, hoje)
        grupos.append({"titulo": titulo, "detalhe": detalhe, "atrasado": False, "itens": por_dia[d], "total": total[d]})
    return grupos


def _titulo_do_dia(d: date, hoje: date) -> tuple[str, str]:
    """("Hoje", "segunda-feira, 23/11"), ("Amanhã", ...) ou ("Quarta-feira", "25/11")."""
    semana = DIAS_SEMANA[d.weekday()]
    if d == hoje:
        return "Hoje", f"{semana}, {d:%d/%m}"
    if d == hoje + timedelta(days=1):
        return "Amanhã", f"{semana}, {d:%d/%m}"
    return semana.capitalize(), f"{d:%d/%m}"


@rotas.get("/fila")
def minha_fila(request: Request, de: str = "", canal: str = "", aba: str = "proximos", periodo: str = "todos",
               situacao: str = "", campanha: str = "", busca: str = "", status: str = "",
               usuario: Usuario = Depends(exige("fila.ver")), db: Session = Depends(obter_db)):
    hoje = date.today()
    aba = aba if aba in ABAS else "proximos"
    periodo = periodo if periodo in dict(PERIODOS) else "todos"
    situacao = situacao if situacao in SITUACOES else ""
    status = status if status in SITUACOES_HISTORICO else ""  # filtro da aba Histórico
    # de quem: a própria pessoa; quem está acima (ou vê tudo, ou a equipe) escolhe uma das pessoas que alcança ou
    # "todos" (hierarquia, 17/11/2026)
    visiveis = autorizacao.donos_visiveis(usuario, "fila.ver")  # None = todas as pessoas
    escolhe = autorizacao.escolhe_de_quem(usuario, "fila.ver")
    alvos: set[int] | None = {usuario.id}
    if escolhe and de == "todos":
        alvos = visiveis
    elif escolhe and util.para_int(de) and (visiveis is None or util.para_int(de) in visiveis):
        alvos = {util.para_int(de)}

    # 1) Pendentes: toques das campanhas ativas que ainda não saíram (atrasados, hoje e próximos 7 dias)
    pendentes, fila_cortada = proximos_envios(db, hoje, canal, alvos)

    # Filtros da aba Próximos envios: campanha e busca valem para tudo; o período e a situação mostram quantos há
    # em cada opção, já com os outros filtros aplicados
    todas_camp = db.execute(select(Campanha)).scalars().all()
    nomes_camp = {c.id: c.nome for c in todas_camp}
    abre_campanha = autorizacao.ids_que_pode(usuario, "campanhas.ver", todas_camp)  # o nome leva à campanha
    camp_id = util.para_int(campanha) or 0
    termo = util.chave_texto(busca)
    base = [p for p in pendentes if (not camp_id or p["t"].campanha_id == camp_id)
            and (not termo or termo in util.chave_texto(p["t"].lead.empresa if p["t"].lead else ""))]
    na_situacao = [p for p in base if not situacao or p["situacao"] == situacao]
    contagem_periodo = {chave: sum(1 for p in na_situacao if _no_periodo(p, chave, hoje)) for chave, _ in PERIODOS}
    no_periodo = [p for p in base if _no_periodo(p, periodo, hoje)]
    contagem_situacao = {chave: sum(1 for p in no_periodo if p["situacao"] == chave) for chave in SITUACOES}
    filtrados = [p for p in no_periodo if not situacao or p["situacao"] == situacao]
    por_campanha: dict[int, int] = {}
    for p in pendentes:
        por_campanha[p["t"].campanha_id] = por_campanha.get(p["t"].campanha_id, 0) + 1
    opcoes_campanha = sorted(((cid, nomes_camp.get(cid, f"Campanha {cid}"), n) for cid, n in por_campanha.items()),
                             key=lambda o: o[1].lower())
    atuais = {"de": de, "canal": canal, "aba": aba, "periodo": periodo, "situacao": situacao,
              "campanha": str(camp_id or ""), "busca": busca.strip(), "status": status}

    def url_fila(**mudancas) -> str:
        """Endereço desta tela com os filtros atuais e as mudanças pedidas (valor padrão fica fora do endereço)."""
        params = {k: v for k, v in {**atuais, **mudancas}.items()
                  if v and not (k == "aba" and v == "proximos") and not (k == "periodo" and v == "todos")}
        return "/fila" + ("?" + urlencode(params) if params else "")

    # 2) Na fila do WhatsApp agora e 3) histórico (últimos 7 dias): saiu, falhou, foi lida... Os números contam todas as
    # mensagens; cada lista mostra as mais novas, e o filtro de situação do histórico acha as outras
    desde = agora().replace(hour=0, minute=0, second=0) - timedelta(days=7)
    msg_q = (select(Mensagem).outerjoin(Lead, Mensagem.lead_id == Lead.id)
             .outerjoin(Campanha, Mensagem.campanha_id == Campanha.id)
             .where(Mensagem.canal.in_([canal] if canal in ("email", "whatsapp") else ["email", "whatsapp"]),
                    Mensagem.status != "recebida", Mensagem.criado_em >= desde))
    if alvos is not None:
        msg_q = msg_q.where(or_(Mensagem.usuario_id.in_(alvos), Lead.vendedor_id.in_(alvos),
                                Campanha.usuario_id.in_(alvos)))
    contas = db.execute(msg_q.with_only_columns(Mensagem.status, Mensagem.criado_em)).all()
    por_status = Counter(m.status for m in contas)

    def mais_novas(condicao) -> list[Mensagem]:
        return db.execute(msg_q.where(condicao).order_by(Mensagem.criado_em.desc(), Mensagem.id.desc())
                          .limit(LIMITE_HISTORICO)).scalars().all()

    na_fila, historico = [], []  # cada lista só é aberta na aba dela
    if aba == "fila":
        na_fila = mais_novas(Mensagem.status == "na_fila")
    elif aba == "historico":
        historico = mais_novas(Mensagem.status == status if status else Mensagem.status != "na_fila")

    # 4) Log dos disparos e testes feitos pela pessoa (na aba dele)
    logs, total_logs = [], 0
    if aba == "registro":
        log_q = select(LogAuditoria).where(or_(LogAuditoria.acao.like("disparou_campanha%"),
                                               LogAuditoria.acao == "testou_campanha"),
                                           LogAuditoria.criado_em >= agora() - timedelta(days=30))
        if alvos is not None:
            log_q = log_q.where(LogAuditoria.usuario_id.in_(alvos))
        total_logs = db.execute(log_q.with_only_columns(func.count(LogAuditoria.id))).scalar()
        logs = db.execute(log_q.order_by(LogAuditoria.criado_em.desc()).limit(LIMITE_REGISTRO)).scalars().all()

    inicio_hoje = agora().replace(hour=0, minute=0, second=0)
    resumo = {
        "hoje": sum(1 for p in pendentes if _no_periodo(p, "hoje", hoje)),  # de hoje, ainda no horário
        "atrasados": sum(1 for p in pendentes if p["atrasado"]),
        "na_fila": por_status["na_fila"], "historico": len(contas) - por_status["na_fila"],
        "enviadas_hoje": sum(1 for m in contas if m.criado_em >= inicio_hoje and m.status not in ("na_fila", "falhou")),
        "falharam": por_status["falhou"],
        "email_hoje": mensagens.enviadas_hoje(db, "email"), "email_limite": mensagens.limite_diario(db, "email"),
        "whats_hoje": mensagens.enviadas_hoje(db, "whatsapp", _numero_da_pessoa(db, usuario)),
        "whats_limite": mensagens.limite_diario(db, "whatsapp"),
    }
    ids_t = {m.tarefa_id for m in historico if m.tarefa_id}
    tarefas_por_id = {t.id: t for t in db.execute(select(Tarefa).where(Tarefa.id.in_(ids_t))).scalars()} if ids_t else {}
    ids = {m.lead_id for m in (*na_fila, *historico) if m.lead_id}
    leads_por_id = {l.id: l for l in db.execute(select(Lead).where(Lead.id.in_(ids))).scalars()} if ids else {}
    pessoas = autorizacao.pessoas_visiveis(usuario, "fila.ver", db.execute(
        select(Usuario).where(Usuario.ativo.is_(True)).order_by(Usuario.nome)).scalars().all()) if escolhe else []
    return tela(request, "fila.html", {
        "pendentes": pendentes, "na_fila": na_fila, "historico": historico, "logs": logs, "total_logs": total_logs,
        "resumo": resumo,
        "leads_por_id": leads_por_id, "nomes_camp": nomes_camp, "abre_campanha": abre_campanha, "STATUS_ENVIO": STATUS_ENVIO, "hoje": hoje,
        "no_horario": mensagens.dentro_do_horario(db), "pessoas": pessoas, "filtro_de": "todos" if (escolhe and de == "todos") else str(next(iter(alvos))),
        "filtro_canal": canal, "horario": (ler_config(db, "horario_envio_inicio"), ler_config(db, "horario_envio_fim")),
        "CANAIS": config.CANAIS, "canais_do_toque": campanhas.canais_do_toque,
        "texto_do_canal": campanhas.texto_do_canal, "tarefas_por_id": tarefas_por_id,
        # aba Próximos envios: filtros, contagens e grupos por dia
        "aba": aba, "periodo": periodo, "situacao": situacao, "campanha": camp_id, "busca": busca.strip(),
        "PERIODOS": PERIODOS, "SITUACOES": SITUACOES, "contagem_periodo": contagem_periodo,
        "contagem_situacao": contagem_situacao, "grupos": _agrupar_por_dia(filtrados, hoje, LIMITE_MOSTRAR),
        "por_hora": por_hora(filtrados, hoje),  # quantos saem em cada hora (todos os filtrados, não só os mostrados)
        "limite_mostrar": LIMITE_MOSTRAR, "ids_mostrados": [p["t"].id for p in filtrados[:LIMITE_MOSTRAR]],
        "total_filtrados": len(filtrados), "opcoes_campanha": opcoes_campanha, "url_fila": url_fila,
        "filtrando": bool(situacao or camp_id or termo or periodo != "todos"), "fila_cortada": fila_cortada,
        # aba Histórico: o filtro de situação
        "status": status, "total_historico": por_status[status] if status else resumo["historico"],
        "op_status": [(k, nome, por_status[k], cor) for k, (nome, cor) in SITUACOES_HISTORICO.items()
                      if por_status[k] or status == k],
    })


def _de_volta(form) -> str:
    """Para onde a tela volta depois de um botão da Minha fila (os mesmos de Envios): só para uma tela do próprio sistema."""
    from .sdr import _destino_seguro  # aqui dentro: rotas/sdr.py também importa desta tela

    return _destino_seguro(str(form.get("voltar_para") or ""), "/fila")


@rotas.post("/fila/enviar/{tid:int}", dependencies=[Depends(verificar_csrf)])
async def enviar_agora(request: Request, tid: int, usuario: Usuario = Depends(exige("fila.enviar")), db: Session = Depends(obter_db)):
    """Botão "Enviar agora" (pendente) ou "Enviar de novo" (não saiu) da Minha fila."""
    form = await request.form()
    t = db.get(Tarefa, tid)
    camp = db.get(Campanha, t.campanha_id) if t and t.campanha_id else None
    if t is None or camp is None:
        raise HTTPException(404)
    lead = t.lead
    if not autorizacao.pode(usuario, "fila.enviar", dono={camp.usuario_id, lead.vendedor_id if lead else None}):
        raise HTTPException(404)
    if t.status not in ("pendente", "feita") or camp.status != "ativa":
        avisar(request, "Este toque não pode mais ser enviado (campanha parada ou toque cancelado).", "erro")
        return voltar(_de_volta(form))
    canal = str(form.get("canal") or "")
    canal = canal if canal in ("email", "whatsapp") else ""
    texto, saiu = str(form.get("texto") or "").strip(), False
    if texto and canal:  # popup do Histórico: o texto editado vale para este reenvio
        saiu = campanhas.editar_texto_do_canal(db, t, canal, texto[:5000], str(form.get("assunto") or ""))
    # o e-mail sai na hora (SMTP): fora do laço de eventos, para não parar as outras telas enquanto espera a internet
    erro = await run_in_threadpool(campanhas.enviar_toque_agora, db, t, usuario, canal)
    fora = campanhas.FORA_DO_TESTE if saiu else ""
    if erro:
        avisar(request, f"Não saiu: {erro}{fora}", "alerta")
    else:
        registrar_log(db, usuario, f"disparou_campanha_{t.canal}", "campanha", camp.id,
                      f"1 envio manual ({lead.empresa if lead else ''})", request)
        avisar(request, ("Mensagem colocada na fila do WhatsApp." if t.canal == "whatsapp" else "E-mail enviado.") + fora)
    db.commit()
    return voltar(_de_volta(form))


def _toque_permitido(db, usuario: Usuario, tid: int) -> Tarefa | None:
    """O toque de campanha, se a pessoa pode mexer nele (o dono da campanha ou o responsável pelo lead)."""
    t = db.get(Tarefa, tid)
    camp = db.get(Campanha, t.campanha_id) if t and t.campanha_id else None
    if t is None or camp is None:
        return None
    lead = t.lead
    if not autorizacao.pode(usuario, "fila.enviar", dono={camp.usuario_id, lead.vendedor_id if lead else None}):
        return None
    return t


@rotas.post("/fila/cancelar/{tid:int}", dependencies=[Depends(verificar_csrf)])
async def cancelar_envio(request: Request, tid: int, usuario: Usuario = Depends(exige("fila.enviar")),
                         db: Session = Depends(obter_db)):
    """Botão Cancelar de um envio que ainda não saiu (Minha fila e Envios)."""
    form = await request.form()
    destino = _de_volta(form)
    t = _toque_permitido(db, usuario, tid)
    if t is None:
        raise HTTPException(404)
    if t.status != "pendente":
        avisar(request, "Este envio já saiu ou já foi cancelado.", "alerta")
        return voltar(destino)
    nome = t.lead.empresa if t.lead else "a empresa"
    campanhas.cancelar_toques(db, [t], usuario)
    registrar_log(db, usuario, "cancelou_envio", "tarefa", t.id, f"{t.canal} de {t.data:%d/%m} ({nome})", request)
    avisar(request, f"Envio para {nome} cancelado: ele não vai mais sair.")
    db.commit()
    return voltar(destino)


@rotas.post("/fila/cancelar-varios", dependencies=[Depends(verificar_csrf)])
async def cancelar_varios(request: Request, usuario: Usuario = Depends(exige("fila.enviar")),
                          db: Session = Depends(obter_db)):
    """Botão "Cancelar os N envios mostrados": cancela os envios que estão na tela com os filtros escolhidos."""
    form = await request.form()
    destino = _de_volta(form)
    ids = [i for i in (util.para_int(x) for x in str(form.get("ids") or "").split(",")) if i][:LIMITE_MOSTRAR]
    tarefas = [t for t in (_toque_permitido(db, usuario, i) for i in ids) if t is not None and t.status == "pendente"]
    total = campanhas.cancelar_toques(db, tarefas, usuario)
    if total:
        registrar_log(db, usuario, "cancelou_envios", "fila", None, f"{total} envios cancelados de uma vez", request)
        avisar(request, f"{total} envio(s) cancelado(s): eles não vão mais sair.")
    else:
        avisar(request, "Nenhum envio para cancelar (já saíram ou já foram cancelados).", "alerta")
    db.commit()
    return voltar(destino)


@rotas.post("/fila/mensagem/{tid:int}", dependencies=[Depends(verificar_csrf)])
async def editar_mensagem(request: Request, tid: int, usuario: Usuario = Depends(exige("fila.enviar")), db: Session = Depends(obter_db)):
    """Popup da Minha fila: altera o texto da versão de e-mail ou de WhatsApp de um toque que ainda não saiu."""
    form = await request.form()
    t = db.get(Tarefa, tid)
    camp = db.get(Campanha, t.campanha_id) if t and t.campanha_id else None
    if t is None or camp is None:
        raise HTTPException(404)
    lead = t.lead
    if not autorizacao.pode(usuario, "fila.enviar", dono={camp.usuario_id, lead.vendedor_id if lead else None}):
        raise HTTPException(404)
    canal = str(form.get("canal") or "")
    texto = str(form.get("texto") or "")
    destino = _de_volta(form)
    if canal not in ("email", "whatsapp") or t.status not in ("pendente", "rascunho"):
        avisar(request, "Esta mensagem não pode mais ser alterada (já saiu ou foi cancelada).", "erro")
        return voltar(destino)
    if not texto.strip():
        avisar(request, "A mensagem não pode ficar vazia.", "erro")
        return voltar(destino)
    saiu = campanhas.editar_texto_do_canal(db, t, canal, texto[:5000], str(form.get("assunto") or ""))
    registrar_log(db, usuario, "editou_mensagem", "tarefa", t.id, f"{canal} ({lead.empresa if lead else ''})", request)
    avisar(request, f"Mensagem de {'e-mail' if canal == 'email' else 'WhatsApp'} alterada."
                    + (campanhas.FORA_DO_TESTE if saiu else ""))
    db.commit()
    return voltar(destino)
