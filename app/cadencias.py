"""Cadências: transformam uma sequência (Dia 1 WhatsApp, Dia 2 ligação...) em tarefas na agenda."""

import random
from datetime import date, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import autorizacao, mensagens
from .banco import ler_config
from .leads_servico import historico
from .modelos import Cadencia, Lead, Tarefa, Usuario


def _minutos(hhmm: str, padrao: int) -> int:
    try:
        h, m = hhmm.strip().split(":")
        return int(h) * 60 + int(m)
    except (ValueError, AttributeError):
        return padrao


FOLGA_MINUTOS = 15  # toque marcado para hoje: pelo menos 15 minutos depois de agora


def hora_natural(db: Session, dia: date | None = None, minimo: str = "", maximo: str = "") -> str | None:
    """Horário "quebrado" e diferente para cada mensagem de campanha (ex.: 09:47, 14:13), dentro do horário de envio
    e fora do almoço (12:00–13:30): mensagens em horário redondo, todas juntas, parecem disparo automático.
    dia = hoje: só horários que ainda não passaram; None se o horário de envio de hoje já acabou."""
    from .banco import agora

    inicio = _minutos(ler_config(db, "horario_envio_inicio") or "08:30", 8 * 60 + 30)
    if minimo:  # ex.: Renovação "a partir das 10:00" (pedido da Maria em 13/11/2026)
        inicio = max(inicio, _minutos(minimo, inicio))
    fim = _minutos(ler_config(db, "horario_envio_fim") or "18:00", 18 * 60)
    if maximo:  # ex.: Renovação "até as 18:00" (pedido da Maria em 13/11/2026)
        fim = min(fim, _minutos(maximo, fim))
    fim -= 20  # folga para sair antes do fim
    if fim <= inicio:
        fim = inicio + 60
    if dia is not None and dia <= agora().date():
        if dia < agora().date():
            return None  # dia que já passou
        minimo = agora().hour * 60 + agora().minute + FOLGA_MINUTOS
        if minimo > fim:
            return None  # o horário de envio de hoje já acabou
        if 12 * 60 <= minimo < 13 * 60 + 30 and fim < 13 * 60 + 30:
            return None
        inicio = max(inicio, minimo)
    for _ in range(20):
        minuto = random.randint(inicio, fim)
        if minuto % 5 == 0:
            minuto += random.randint(1, 4)  # nada de 09:00, 10:15, 14:30...
        if not (12 * 60 <= minuto < 13 * 60 + 30) and minuto <= fim + 4:
            return f"{minuto // 60:02d}:{minuto % 60:02d}"
    minuto = inicio + 7 if not (12 * 60 <= inicio + 7 < 13 * 60 + 30) else 13 * 60 + 37
    return f"{minuto // 60:02d}:{minuto % 60:02d}"


def dia_e_hora_futuros(db: Session, dia: date, pular_fds: bool | None = None, minimo: str = "",
                       maximo: str = "", feriados: frozenset = frozenset()) -> tuple[date, str]:
    """O dia pedido (ou o próximo, se o horário de envio dele já passou) e um horário natural que ainda não passou."""
    from .banco import agora

    if pular_fds is None:
        pular_fds = ler_config(db, "pular_fim_de_semana") == "1"
    dia = max(dia, agora().date())
    for _ in range(15):
        if (pular_fds and dia.weekday() >= 5) or dia in feriados:  # feriados: Renovação (pedido da Maria)
            dia += timedelta(days=1)
            continue
        hora = hora_natural(db, dia, minimo, maximo)
        if hora:
            return dia, hora
        dia += timedelta(days=1)
    return dia, hora_natural(db, minimo=minimo, maximo=maximo) or "09:07"


INTERVALO_DEPOIS_DO_WHATSAPP = 120  # minutos: Empresas novas, o e-mail do toque fica para umas 2 h depois do WhatsApp


def depois_de(db: Session, dia: date, hora: str, minutos: int = INTERVALO_DEPOIS_DO_WHATSAPP,
              pular_fds: bool | None = None, minimo: str = "", maximo: str = "",
              feriados: frozenset = frozenset(), mesmo_dia: bool = False) -> tuple[date, str]:
    """Dia e horário natural pelo menos `minutos` depois de dia/hora: no mesmo dia, se couber no horário de envio
    (fora do almoço); senão no próximo dia de envio. Empresas novas (pedido da Maria em 12/11/2026): o e-mail de cada
    toque fica para depois do WhatsApp do mesmo toque, que tem prioridade.
    mesmo_dia=True (avisos da Renovação, pedido da Maria em 26/11/2026): nunca o dia seguinte; se os `minutos` passarem
    do horário de envio, fica logo depois de dia/hora (no máximo 5 minutos antes do fim do horário)."""
    from .banco import agora

    fim = _minutos(ler_config(db, "horario_envio_fim") or "18:00", 18 * 60)
    if maximo:
        fim = min(fim, _minutos(maximo, fim))
    fim -= 20
    base = _minutos(hora or "09:00", 9 * 60)
    minuto = base + minutos + random.randint(0, 40)
    if 12 * 60 <= minuto < 13 * 60 + 30:
        minuto = 13 * 60 + 30 + random.randint(1, 25)  # nada no horário de almoço
    if minuto % 5 == 0:
        minuto += random.randint(1, 4)  # nada de 14:30, 15:15...
    if minuto > fim + 4:
        if not mesmo_dia:
            return dia_e_hora_futuros(db, dia + timedelta(days=1), pular_fds, minimo, maximo, feriados)  # próximo dia
        # o e-mail do aviso não vai para o dia útil seguinte (no último aviso, às vezes o do vencimento): sai logo depois
        # do WhatsApp; a fila de e-mail espera o WhatsApp do aviso sair (campanhas.TIPOS_WHATSAPP_PRIMEIRO)
        minuto = max(base, min(base + random.randint(3, 8), fim + 15))
    hhmm = f"{minuto // 60:02d}:{minuto % 60:02d}"
    if f"{dia:%Y-%m-%d} {hhmm}" <= agora().strftime("%Y-%m-%d %H:%M"):
        return dia_e_hora_futuros(db, dia, pular_fds, minimo, maximo, feriados)  # o WhatsApp já passou: fica para já
    return dia, hhmm


def marca_da_campanha(db: Session, dono: Usuario | None = None, campanha=None) -> int | None:
    """A marca (AR) de uma campanha nova ou corrigida: a da própria campanha (na correção), a que a tela está vendo
    (o Admin Master dentro de uma marca) ou a de quem é a campanha; a do Admin Master na plataforma é a AR MS
    (ars.PADRAO: as campanhas dele são da MS)."""
    from . import ars, isolamento

    if campanha is not None and getattr(campanha, "tenant_id", None):
        return campanha.tenant_id
    ar = isolamento.ar_da_sessao(db)
    if ar and ar > 0:
        return ar
    return getattr(dono, "tenant_id", None) or isolamento._id_da_ar(db, ars.AR_MS)


def ativas_da_marca(db: Session, ar: int | None) -> list[Cadencia]:
    """As cadências ligadas que valem para a marca `ar`: as da plataforma (sem marca) e as dela. Quem é de uma marca
    já só enxerga essas; o Admin Master enxerga todas e não pode levar a cadência de uma marca (o ritmo humanizado é
    só do Grupo Certy) para as empresas de outra (15/12/2026)."""
    return db.execute(select(Cadencia).where(Cadencia.ativa.is_(True), or_(Cadencia.tenant_id.is_(None),
                                                                           Cadencia.tenant_id == ar))
                      .order_by(Cadencia.id)).scalars().all()


def angulo_do_primeiro_toque(cadencia: Cadencia | None) -> str:
    """O ângulo do 1º toque da cadência: é ele que termina na pergunta final escolhida na campanha."""
    passos = cadencia.passos if cadencia is not None else []
    return (passos[0].angulo if passos else "") or "apresentacao"


def aplicar(db: Session, cadencia: Cadencia, leads: list[Lead], usuario: Usuario, inicio: date | None = None,
            campanha_id: int | None = None, mensagens_sdr: dict | None = None, canais: list[str] | None = None,
            status_tarefa: str = "pendente", cta: str = "", tom: str = "consultivo",
            foco_whatsapp: bool = False, datas_por_lead: dict | None = None, permitir_em_andamento: bool = False,
            hora_minima: str = "", hora_maxima: str = "", feriados: frozenset = frozenset(),
            letras: dict[int, str] | None = None) -> dict:
    """Cria as tarefas da cadência para cada lead. Pula quem tem opt-out, está encerrado, foi assumido
    por um humano ou já tem uma cadência em andamento.

    Passos com canal "auto" (cadência da IA SDR): o canal sai da prioridade configurada e a mensagem é a
    do ângulo do passo (mensagens_sdr[lead_id][angulo], ou geradas na hora). status_tarefa="rascunho"
    deixa tudo esperando a aprovação da campanha. `letras` = a versão do 1º contato de cada lead (app/versoes.py)."""
    # Campanha da IA SDR: só e-mail e WhatsApp (ligação é o usuário quem faz, por conta própria)
    da_ia = bool(campanha_id) and mensagens_sdr is not None
    from . import campanhas, conexoes, sdr, textos_prontos, versoes, visual
    from .modelos import Campanha

    campanha = db.get(Campanha, campanha_id) if campanha_id else None
    escritos = versoes.ler(campanha.versoes) if campanha is not None else None

    mensagens_sdr = mensagens_sdr or {}
    primeiro = angulo_do_primeiro_toque(cadencia)  # o toque que termina na pergunta final escolhida (cta)
    inicio = inicio or date.today()
    pular_fds = ler_config(db, "pular_fim_de_semana") == "1"
    resultado = {"leads": 0, "tarefas": 0, "pulados": []}
    # Aviso de renovação (pedido da Maria em 26/11/2026: "se eu mandei 746, é para você criar campanha para os 746
    # certificados, tanto de CPF quanto de CNPJ"): só quem pediu SAIR fica de fora. O cliente atendido por alguém da
    # equipe, que já respondeu, marcado como Perdido ou que já recebe os avisos de outro certificado (ex.: na campanha
    # piloto) recebe também os do certificado novo (na hora do envio: sdr.recebe_automatico)
    aviso_de_renovacao = campanha is not None and campanha.tipo == "renovacao"
    for lead in leads:
        if lead.opt_out or lead.anonimizado:
            resultado["pulados"].append(f"{lead.empresa}: pediu para não ser contatado")
            continue
        if not aviso_de_renovacao and (lead.perdido or lead.etapa >= 2):
            resultado["pulados"].append(f"{lead.empresa}: já respondeu ou foi encerrado ({lead.status})")
            continue
        if not aviso_de_renovacao and lead.automacao_pausada:
            resultado["pulados"].append(f"{lead.empresa}: atendimento assumido por uma pessoa")
            continue
        em_andamento = None if (permitir_em_andamento or aviso_de_renovacao) else db.execute(select(Tarefa.id).where(
            Tarefa.lead_id == lead.id, Tarefa.tipo == "prospeccao",
            Tarefa.status.in_(["pendente", "rascunho"])).limit(1)).first()
        if em_andamento:  # (Renovação: 2ª onda de avisos do mesmo contato e avisos de outro certificado)
            resultado["pulados"].append(f"{lead.empresa}: já está em uma cadência")
            continue
        responsavel = db.get(Usuario, lead.vendedor_id) if lead.vendedor_id else usuario
        # em nome da marca da campanha, seja quem for o responsável (o Admin Master também monta dentro das marcas)
        ar = (campanha.tenant_id if campanha is not None else None) or lead.tenant_id
        if (responsavel is not None and conexoes.marca_de_fora(db, responsavel, ar)
                and not conexoes.marca_de_fora(db, usuario, ar)):
            # quem não é da marca não envia por ela: a empresa e os toques que faltavam passam para o dono da campanha
            campanhas.passar_empresa(db, lead, responsavel, usuario,
                                     f" (entrou na campanha \"{campanha.nome}\")" if campanha is not None else "", usuario)
            responsavel = usuario
        letra = (letras or {}).get(lead.id)  # a mesma em todos os toques dela, no WhatsApp e no e-mail
        dia_anterior = None
        # Renovação (app/renovacao.py): a data de cada aviso vem pronta, contada do vencimento do certificado do
        # contato (None = aviso que não cabe mais antes do vencimento)
        datas_lead = (datas_por_lead or {}).get(lead.id)
        for indice, passo in enumerate(cadencia.passos):
            com_visual = visual.no_toque(campanha, indice)  # e-mail em HTML / imagem no WhatsApp (app/visual.py)
            if datas_lead is not None:
                data = datas_lead[indice] if indice < len(datas_lead) else None
                if data is None:
                    continue
            else:
                data = inicio + timedelta(days=passo.dia - 1)
                if pular_fds:
                    while data.weekday() >= 5 or (dia_anterior and data <= dia_anterior):
                        data += timedelta(days=1)
            if dia_anterior and data < dia_anterior:
                data = dia_anterior  # o toque anterior pulou para outro dia: este não fica antes dele
            hora = passo.hora or "09:00"
            if campanha_id:
                # nunca num horário que já passou: hoje, só daqui a 15 min em diante; sem tempo hoje, amanhã
                data, hora = dia_e_hora_futuros(db, data, pular_fds, hora_minima, hora_maxima, feriados)
            dia_anterior = data
            canal = passo.canal
            modelos = {}
            canal_extra = ""  # o outro canal do mesmo toque (e-mail E WhatsApp)
            if passo.canal == "auto" or passo.angulo:
                canal = sdr.escolher_canal(db, lead, canais) if passo.canal == "auto" else passo.canal
                if foco_whatsapp and passo.canal == "auto" and lead.whatsapp and "whatsapp" in (canais or []):
                    canal = "whatsapp"  # Empresas novas: o WhatsApp é sempre o principal (o e-mail vem depois dele)
                if da_ia and canal not in ("email", "whatsapp"):
                    if "whatsapp" not in (canais or ["whatsapp"]):
                        continue  # campanha só de e-mail e empresa sem e-mail: não entra
                    canal = "whatsapp"  # só fixo: WhatsApp a pesquisar (o time acha o número e cadastra na campanha)
                if passo.angulo in textos_prontos.ANGULOS:
                    # ritmo humanizado (15/12/2026): o texto pronto da equipe, sem IA, tom nem pergunta final
                    msg = textos_prontos.mensagem(db, lead, responsavel, passo.angulo,
                                                  versoes.do_toque(escritos, letra, passo.angulo))
                else:
                    if lead.id not in mensagens_sdr:
                        mensagens_sdr[lead.id] = sdr.mensagens_por_regras(db, lead, responsavel, cta, tom, primeiro)
                    msg = mensagens_sdr[lead.id].get(passo.angulo or "apresentacao") or {}
                    if not msg:  # toque que a IA não escreveu (ex.: pergunta rápida): sai das regras do tom
                        msg = sdr.mensagens_por_regras(db, lead, responsavel, cta, tom, primeiro).get(passo.angulo) or {}
                assunto = msg.get("assunto", "") if canal == "email" else ""
                corpo = msg.get("email", "") if canal == "email" else msg.get("whatsapp", "")
                modelos = {"mensagem_whatsapp": msg.get("whatsapp", ""), "mensagem_email": msg.get("email", ""),
                           "assunto_email": (msg.get("assunto", "") or "")[:200]}
                # pedido da Maria: campanha com WhatsApp cria a mensagem de WhatsApp para todas as empresas; quem está
                # com o campo WhatsApp em branco fica com ela pronta, esperando cadastrarem o número (não sai antes)
                # (renovação não: o contato vem só da planilha, pedido da Maria em 12/11/2026)
                if (da_ia and canal != "whatsapp" and "whatsapp" in (canais or [])
                        and not (lead.whatsapp or "").strip() and (msg.get("whatsapp") or "").strip()
                        and not (campanha is not None and campanha.tipo == "renovacao")):
                    canal_extra = "whatsapp"
                # pedido da Maria: quem tem WhatsApp e e-mail recebe os dois em cada toque. Empresas novas também
                # (12/11/2026), mas com o WhatsApp primeiro: o e-mail fica para depois dele (ver data_extra abaixo)
                elif (da_ia and canal == "whatsapp" and "email" in (canais or [])
                        and lead.email and not lead.email_invalido and (msg.get("email") or "").strip()):
                    canal_extra = "email"
            elif da_ia and canal not in ("email", "whatsapp"):
                continue  # campanha da IA só manda e-mail e WhatsApp: ligação/LinkedIn o usuário faz por conta própria
            else:
                template = passo.template or mensagens.template_padrao(db, passo.canal)
                assunto, corpo = mensagens.montar(db, template, lead, responsavel)
            from . import marca

            assunto, corpo = marca.aplicar(assunto, responsavel, ar), marca.aplicar(corpo, responsavel, ar)
            modelos = {k: marca.aplicar(v, responsavel, ar) for k, v in modelos.items()}
            if canal_extra:
                # cada mensagem fica num canal só (sem reserva do outro), para o mesmo toque nunca sair duas vezes
                if canal_extra == "whatsapp":
                    extra = {"assunto": "", "mensagem": modelos["mensagem_whatsapp"],
                             "mensagem_whatsapp": modelos["mensagem_whatsapp"]}
                    modelos["mensagem_whatsapp"] = ""
                else:
                    extra = {"assunto": modelos["assunto_email"], "mensagem": modelos["mensagem_email"],
                             "mensagem_email": modelos["mensagem_email"], "assunto_email": modelos["assunto_email"]}
                    modelos["mensagem_email"] = modelos["assunto_email"] = ""
                data_extra, hora_extra = data, hora
                if foco_whatsapp and canal_extra == "email":
                    # Empresas novas: o WhatsApp tem prioridade. O e-mail do toque fica para umas 2 h depois dele (e a
                    # fila de e-mail ainda espera o WhatsApp da empresa sair: campanhas.TIPOS_WHATSAPP_PRIMEIRO)
                    data_extra, hora_extra = depois_de(db, data, hora, pular_fds=pular_fds, minimo=hora_minima,
                                                       maximo=hora_maxima, feriados=feriados)
                db.add(Tarefa(
                    tipo="prospeccao", lead_id=lead.id, passo_id=passo.id, campanha_id=campanha_id,
                    usuario_id=responsavel.id if responsavel else None, canal=canal_extra, data=data_extra,
                    hora=hora_extra, acao=f"Contato por {canal_extra}", angulo=passo.angulo or "", status=status_tarefa,
                    versao=letra, com_visual=com_visual, **extra,
                ))
                resultado["tarefas"] += 1
            db.add(Tarefa(
                tipo="prospeccao", lead_id=lead.id, passo_id=passo.id, campanha_id=campanha_id,
                usuario_id=responsavel.id if responsavel else None, canal=canal, data=data,
                hora=hora, acao=passo.acao or f"Contato por {canal}",
                assunto=assunto, mensagem=corpo, angulo=passo.angulo or "", status=status_tarefa,
                versao=letra, com_visual=com_visual, **modelos,
            ))
            resultado["tarefas"] += 1
        if lead.vendedor_id is None and usuario.perfil != "parceiro" and not autorizacao.ve_tudo(usuario, "leads.ver"):
            lead.vendedor_id = usuario.id
        if lead.status in ("Novo", "Pesquisando"):
            lead.status = "Abordagem criada"
        lead.proximo_contato = inicio
        texto = "preparada (aguardando aprovação)" if status_tarefa == "rascunho" else f"iniciada em {inicio:%d/%m/%Y}"
        historico(db, lead.id, "sistema", f"Cadência \"{cadencia.nome}\" {texto}.", usuario)
        resultado["leads"] += 1
    return resultado


def atualizar_proximo_contato(db: Session, lead: Lead) -> None:
    proxima = db.execute(select(Tarefa.data).where(
        Tarefa.lead_id == lead.id, Tarefa.status == "pendente").order_by(Tarefa.data).limit(1)).scalar()
    lead.proximo_contato = proxima
