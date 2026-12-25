"""Telas da IA SDR: Novas oportunidades (handoff), Campanhas (com aprovação), Inteligência de Prospecção,
Categorias de parceiros, Base de conhecimento e avisos."""

import json
import logging
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from starlette.concurrency import run_in_threadpool

from .. import (agenda_horarios, aprendizado, aprendizado_contas, autorizacao, cadencias, campanhas, config, hoje as fila_hoje, ia, marca,
               memoria, metricas, sdr, textos_prontos, util, vagas, vagas_email, versoes, visual)
from ..banco import agora, gravar_config_da_ar, ler_config, obter_db
from ..leads_servico import historico, limpar_campos
from ..modelos import (Cadencia, Campanha, Categoria, Conhecimento, Lead, Mensagem, Notificacao, Oportunidade, Tarefa,
                       Tenant, Usuario)
from ..seguranca import diferencas, exige, registrar_log, ve_tudo, verificar_csrf
from ..web import aberta_em_outra_marca, avisar, tela, voltar
from .fila import DIAS_SEMANA

rotas = APIRouter()
log = logging.getLogger(__name__)


def _lead(db: Session, lead_id: int, usuario: Usuario, permissao: str = "leads.editar") -> Lead:
    return autorizacao.garantir(usuario, permissao, db.get(Lead, lead_id))


def _equipe(db: Session):
    return list(db.execute(select(Usuario).where(Usuario.perfil.in_(["vendedor", "gestor", "admin"]),
                                                 Usuario.ativo.is_(True)).order_by(Usuario.nome)).scalars())


# ---------------------------------------------------------------- Novas oportunidades (handoff)

ABAS_OPORTUNIDADES = ("novas", "atendidas", "descartadas", "respostas")
# "assumida" no banco = Atendida na tela: desde 16/11/2026 ninguém "assume" a resposta, a equipe toda vê e atende
STATUS_DA_ABA = {"novas": "nova", "atendidas": "assumida", "descartadas": "descartada"}
ABAS_ANTIGAS = {"tratadas": "atendidas", "assumidas": "atendidas"}  # endereços antigos continuam abrindo
PERIODOS_OP = [("tudo", "Tudo"), ("hoje", "Hoje"), ("ontem", "Ontem"), ("7d", "Últimos 7 dias"),
               ("30d", "Últimos 30 dias"), ("antes", "Mais de 30 dias")]
TEMPERATURAS_OP = [("quente", "🔥 Quentes", "selo-erro"), ("morna", "Para analisar (mornas)", "selo-alerta")]
CANAIS_OP = [("whatsapp", "💬 WhatsApp", ""), ("email", "✉️ E-mail", ""), ("outro", "Outro canal", "")]
# Tipos de resposta (aba Todas as respostas), pela classificação da IA
CLASSES_OP = [("interesse", "Com interesse", "selo-ok"), ("analisar", "Para analisar", "selo-alerta"),
              ("sem_interesse", "Sem interesse", "selo-erro"), ("saiu", "Pediu para sair", "selo-erro"),
              ("robo", "Resposta automática (robô)", "selo-baixo"), ("outras", "Outras", "selo-azul")]
# Atendidas: no que deu (config.RESULTADOS_ATENDIMENTO); "falta" = ninguém anotou ainda
RESULTADOS_OP = [("falta", "Falta anotar", "selo-alerta"), *((r, r, "") for r in config.RESULTADOS_ATENDIMENTO)]
LIMITE_CARTOES = 50    # cartões completos na aba Novas (cada um junta campanha, canal e a conversa)
LIMITE_LINHAS = 200    # linhas nas outras abas (a página não pode ficar pesada; os filtros acham o resto)
LIMITE_OLHADOS = 3000  # registros olhados para os filtros e as contagens (os mais recentes)


def _no_periodo_op(quando: datetime, periodo: str, hoje: date) -> bool:
    d = quando.date()
    if periodo == "hoje":
        return d == hoje
    if periodo == "ontem":
        return d == hoje - timedelta(days=1)
    if periodo == "7d":
        return d > hoje - timedelta(days=7)
    if periodo == "30d":
        return d > hoje - timedelta(days=30)
    if periodo == "antes":
        return d <= hoje - timedelta(days=30)
    return True


def _canal_op(canal: str) -> str:
    return canal if canal in ("whatsapp", "email") else "outro"


def _classe_op(classificacao: str) -> str:
    """Tipo da resposta para o filtro da aba Todas as respostas."""
    if classificacao in config.CLASSES_QUENTES:
        return "interesse"
    if classificacao in config.CLASSES_MORNAS:
        return "analisar"
    return {"SEM INTERESSE": "sem_interesse", "OPT-OUT": "saiu", config.CLASSE_AUTOMATICA: "robo"}.get(classificacao,
                                                                                                       "outras")


def _tempo_curto(delta: timedelta) -> str:
    """12 min, 3 h, 2 dias (para "esperando há..." e "levou...")."""
    minutos = max(int(delta.total_seconds() // 60), 0)
    if minutos < 60:
        return f"{minutos} min"
    horas = minutos // 60
    return f"{horas} h" if horas < 48 else f"{horas // 24} dias"


def _grupos_por_dia(itens: list[dict], hoje: date) -> list[dict]:
    """Um grupo por dia, do mais recente: Hoje, Ontem, o dia da semana (últimos 7 dias) e depois a data.
    Os itens já chegam em ordem (do mais recente para o mais antigo); cada um traz "quando"."""
    grupos: list[dict] = []
    for item in itens:
        d = item["quando"].date()
        if not grupos or grupos[-1]["data"] != d:
            semana = DIAS_SEMANA[d.weekday()]
            if d == hoje:
                titulo, detalhe = "Hoje", f"{semana}, {d:%d/%m}"
            elif d == hoje - timedelta(days=1):
                titulo, detalhe = "Ontem", f"{semana}, {d:%d/%m}"
            elif d > hoje - timedelta(days=7):
                titulo, detalhe = semana.capitalize(), f"{d:%d/%m}"
            else:
                titulo, detalhe = f"{d:%d/%m/%Y}", semana
            grupos.append({"data": d, "titulo": titulo, "detalhe": detalhe, "itens": []})
        grupos[-1]["itens"].append(item)
    return grupos


@rotas.get("/oportunidades")
def oportunidades(request: Request, ver: str = "novas", periodo: str = "tudo", temperatura: str = "", canal: str = "",
                  classe: str = "", resultado: str = "", busca: str = "",
                  usuario: Usuario = Depends(exige("oportunidades.ver")), db: Session = Depends(obter_db)):
    hoje, momento, ate = date.today(), agora(), memoria.ultima_mensagem(db)
    ve_respostas = autorizacao.pode(usuario, "oportunidades.respostas")
    ver = ABAS_ANTIGAS.get(ver, ver)
    if ver not in ABAS_OPORTUNIDADES or (ver == "respostas" and not ve_respostas):
        ver = "novas"
    periodo = periodo if periodo in dict(PERIODOS_OP) else "tudo"
    temperatura = temperatura if temperatura in {c for c, *_ in TEMPERATURAS_OP} else ""
    canal = canal if canal in {c for c, *_ in CANAIS_OP} else ""
    classe = classe if classe in {c for c, *_ in CLASSES_OP} else ""
    resultado = resultado if ver == "atendidas" and resultado in {c for c, *_ in RESULTADOS_OP} else ""
    busca = busca.strip()[:100]
    termo = util.chave_texto(busca)

    # Avisos sobre oportunidades contam como lidos ao abrir a tela.
    for n in db.execute(select(Notificacao).where(Notificacao.usuario_id == usuario.id, Notificacao.lida.is_(False),
                                                  Notificacao.link.like("/oportunidades%"))).scalars():
        n.lida = True
    db.commit()

    def visiveis(*colunas):
        """Todas as oportunidades da AR (a AR já vem filtrada pelo isolamento). Pedido da Maria em 16/11/2026: "deixe
        aberto para toda equipe ver" (antes cada pessoa via só as dos leads dela)."""
        return select(*colunas).join(Lead, Oportunidade.lead_id == Lead.id)

    por_status = dict(db.execute(visiveis(Oportunidade.status, func.count(Oportunidade.id))
                                 .group_by(Oportunidade.status)).all())
    respostas_q = (select(Mensagem.id, Mensagem.criado_em, Mensagem.canal, Lead.empresa, Lead.classificacao_resposta)
                   .join(Lead, Mensagem.lead_id == Lead.id).where(Mensagem.status == "recebida"))
    abas = {"novas": por_status.get("nova", 0), "atendidas": por_status.get("assumida", 0),
            "descartadas": por_status.get("descartada", 0),
            "respostas": db.execute(select(func.count()).select_from(respostas_q.subquery())).scalar() or 0
            if ve_respostas else 0}

    # Números do topo: o que espera alguém, quanto tempo levou para alguém atender e quantas respostas chegaram.
    # "Últimos N dias" = hoje e os N-1 dias antes (igual ao botão de filtro, para o número bater com a lista).
    desde_7d = datetime.combine(hoje - timedelta(days=6), datetime.min.time())
    desde_30d = datetime.combine(hoje - timedelta(days=29), datetime.min.time())
    novas_leves = db.execute(visiveis(Oportunidade.temperatura, Oportunidade.criado_em)
                             .where(Oportunidade.status == "nova")).all()
    tratadas_30 = db.execute(visiveis(Oportunidade.criado_em, Oportunidade.assumida_em)
                             .where(Oportunidade.status != "nova", Oportunidade.assumida_em.is_not(None),
                                    Oportunidade.assumida_em >= desde_30d)).all()
    esperas = sorted(max((a - c).total_seconds(), 0) for c, a in tratadas_30)
    resumo = {
        "novas": len(novas_leves),
        "quentes": sum(1 for t, _ in novas_leves if t == "quente"),
        "esperando_demais": sum(1 for _, c in novas_leves if momento > fila_hoje.prazo_para_assumir(db, c)),
        "tratadas_30": len(esperas),
        "tempo_mediano": _tempo_curto(timedelta(seconds=esperas[len(esperas) // 2])) if esperas else "",
        "respostas_7": db.execute(select(func.count()).select_from(
            respostas_q.where(Mensagem.criado_em >= desde_7d).subquery())).scalar() or 0
        if ve_respostas else 0,
    }

    contexto = {"ate": ate, "ver": ver, "periodo": periodo, "temperatura": temperatura, "canal": canal, "classe": classe,
                "resultado": resultado, "busca": busca, "abas": abas, "resumo": resumo, "ve_tudo": ve_respostas,
                "cor_classe": {c: cor for c, _, cor in CLASSES_OP},
                "filtrando": bool(periodo != "tudo" or temperatura or canal or classe or resultado or termo)}
    filtros = {"periodo": lambda i: _no_periodo_op(i["quando"], periodo, hoje),
               "canal": lambda i: not canal or i["canal"] == canal}

    if ver == "respostas":
        # Admin/gestor: TODAS as respostas que chegaram (inclusive sem interesse e opt-out, que não viram oportunidade)
        linhas = db.execute(respostas_q.order_by(Mensagem.criado_em.desc(), Mensagem.id.desc())
                            .limit(LIMITE_OLHADOS)).all()
        itens = [{"id": mid, "quando": criado, "canal": _canal_op(c), "classe": _classe_op(cl or "")}
                 for mid, criado, c, empresa, cl in linhas if not termo or termo in util.chave_texto(empresa)]
        filtros["classe"] = lambda i: not classe or i["classe"] == classe
        limite = LIMITE_LINHAS
    else:
        linhas = db.execute(visiveis(Oportunidade.id, Oportunidade.temperatura, Oportunidade.canal,
                                     Oportunidade.criado_em, Oportunidade.assumida_em, Oportunidade.motivo, Lead.empresa)
                            .where(Oportunidade.status == STATUS_DA_ABA[ver])
                            .order_by((Oportunidade.criado_em if ver == "novas" else
                                       func.coalesce(Oportunidade.assumida_em, Oportunidade.criado_em)).desc())
                            .limit(LIMITE_OLHADOS)).all()
        # Novas: pela data da resposta. Atendidas e descartadas: pela data em que alguém atendeu ou descartou
        itens = [{"id": oid, "temperatura": temp, "canal": _canal_op(c), "criado": criado, "resultado": motivo or "falta",
                  "quando": criado if ver == "novas" else (assumida or criado)}
                 for oid, temp, c, criado, assumida, motivo, empresa in linhas
                 if not termo or termo in util.chave_texto(empresa)]
        filtros["temperatura"] = lambda i: not temperatura or i["temperatura"] == temperatura
        if ver == "atendidas":
            filtros["resultado"] = lambda i: not resultado or i["resultado"] == resultado
        limite = LIMITE_CARTOES if ver == "novas" else LIMITE_LINHAS
        # Em cada dia, as quentes primeiro; depois da mais nova para a mais antiga
        itens.sort(key=lambda i: (i["quando"].date(), ver == "novas" and i["temperatura"] == "quente", i["quando"]),
                   reverse=True)

    def quantos(chave: str, nesta_opcao) -> int:
        """O número em cada botão de filtro: quantos passam nesta opção e nos OUTROS filtros (como na Minha fila)."""
        return sum(1 for i in itens if nesta_opcao(i) and all(f(i) for nome, f in filtros.items() if nome != chave))

    # Botões de filtro: (opção, nome, quantos, cor do ponto). Canal e tipo de resposta sem nenhum ficam escondidos.
    chips = {"periodo": [(c, nome, quantos("periodo", lambda i, c=c: _no_periodo_op(i["quando"], c, hoje)), "")
                         for c, nome in PERIODOS_OP]}
    for chave, opcoes, escolhida in (("canal", CANAIS_OP, canal), ("temperatura", TEMPERATURAS_OP, temperatura),
                                     ("classe", CLASSES_OP, classe), ("resultado", RESULTADOS_OP, resultado)):
        if chave in filtros:
            chips[chave] = [(c, nome, n, ponto) for c, nome, ponto in opcoes
                            for n in [quantos(chave, lambda i, c=c, k=chave: i[k] == c)]
                            if n or escolhida == c or chave == "temperatura"]
    contexto["chips"] = chips
    filtrados = [i for i in itens if all(f(i) for f in filtros.values())]
    mostrados = filtrados[:limite]
    ids = [i["id"] for i in mostrados]
    contexto.update({"total_filtrados": len(filtrados), "limite": limite, "olhou_tudo": len(linhas) < LIMITE_OLHADOS,
                     "ids_mostrados": ids})

    if ver == "respostas":
        mensagens_por_id = {m.id: m for m in db.execute(select(Mensagem).where(Mensagem.id.in_(ids))).scalars()} if ids else {}
        ids_leads = {m.lead_id for m in mensagens_por_id.values()}
        ops_do_lead: dict[int, Oportunidade] = {}
        for o in db.execute(select(Oportunidade).where(Oportunidade.lead_id.in_(ids_leads))
                            .order_by(Oportunidade.criado_em.desc())).scalars() if ids_leads else []:
            ops_do_lead.setdefault(o.lead_id, o)  # a mais recente de cada lead
        ids_camp = {m.campanha_id for m in mensagens_por_id.values() if m.campanha_id}
        for i in mostrados:
            i["m"] = mensagens_por_id[i["id"]]
        leads_resposta = ({l.id: l for l in db.execute(select(Lead).where(Lead.id.in_(ids_leads))).scalars()}
                          if ids_leads else {})
        contexto.update({
            "leads_resposta": leads_resposta,
            "abre_lead": {l.id for l in leads_resposta.values() if autorizacao.pode(usuario, "leads.ver", l)},
            "ops_do_lead": ops_do_lead,
            "nomes_camp": {c.id: c.nome for c in db.execute(select(Campanha).where(Campanha.id.in_(ids_camp))).scalars()}
            if ids_camp else {},
        })
    else:
        ops = {o.id: o for o in db.execute(select(Oportunidade).where(Oportunidade.id.in_(ids)).options(
            selectinload(Oportunidade.lead), selectinload(Oportunidade.responsavel))).scalars()} if ids else {}
        for i in mostrados:
            o = i["o"] = ops[i["id"]]
            i["espera"] = _tempo_curto(momento - o.criado_em)
            i["prazo"] = fila_hoje.prazo_para_assumir(db, o.criado_em)  # 2 horas úteis
            i["esperando_demais"] = momento > i["prazo"]
            i["levou"] = _tempo_curto(o.assumida_em - o.criado_em) if o.assumida_em else ""
        # Resumo completo (campanha, dono, canal, o que enviamos) só nos cartões da aba Novas
        contexto["resumos"] = {i["o"].id: sdr.resumo_handoff(db, i["o"].lead) for i in mostrados} if ver == "novas" else {}
        # o que a IA guardou da conversa inteira (app/memoria.py): a equipe toda vê, como a resposta
        contexto["memorias"] = memoria.visoes(db, usuario, [i["o"].lead for i in mostrados]) if ver == "novas" else {}
        contexto["esperam"] = memoria.esperam(db, [i["o"].lead for i in mostrados]) if ver == "atendidas" else {}
        # o que a marca aprovou sobre responder aos leads (Inteligência, 24/12/2026)
        contexto["dicas"] = aprendizado.para_as_conversas(db, marca.ar_da_tela(request, usuario)) if ver == "novas" else []
        # A equipe toda vê as respostas, mas a ficha do lead segue o alcance de leads.ver: o nome da empresa só vira
        # link para quem pode abrir a ficha (senão daria "não encontrada")
        contexto["abre_lead"] = {i["o"].lead_id for i in mostrados
                                 if i["o"].lead is not None and autorizacao.pode(usuario, "leads.ver", i["o"].lead)}
    contexto["grupos"] = _grupos_por_dia(mostrados, hoje)
    # "Ver conversa" abre a tela certa (pedido da Maria em 27/11/2026: "quando eu clico em ver conversa não aparece
    # nada pra mim"): quem conversa pelo número oficial (API da Meta) tem a conversa na tela API Oficial, não nas
    # Conversas (números QR)
    contexto["conversa_oficial"] = sdr.conversa_pelo_oficial(
        db, {m.lead_id for m in mensagens_por_id.values()} if ver == "respostas" else {i["o"].lead_id for i in mostrados})

    atuais = {"ver": ver, "periodo": periodo, "temperatura": temperatura, "canal": canal, "classe": classe,
              "resultado": resultado, "busca": busca}

    def url_op(**mudancas) -> str:
        """Endereço desta tela com os filtros atuais e as mudanças pedidas (valor padrão fica fora do endereço)."""
        params = {k: v for k, v in {**atuais, **mudancas}.items()
                  if v and not (k == "ver" and v == "novas") and not (k == "periodo" and v == "tudo")}
        return "/oportunidades" + ("?" + urlencode(params) if params else "")

    contexto["url_op"] = url_op
    contexto["voltar"] = url_op()
    resposta = tela(request, "oportunidades.html", contexto)
    resposta.headers["Cache-Control"] = "no-store"  # voltar no navegador recarrega (sem cartão já atendido)
    return resposta


def _destino_seguro(destino: str, padrao: str = "/oportunidades") -> str:
    """Só volta para uma tela do próprio sistema."""
    return destino if destino.startswith("/") and not destino.startswith("//") else padrao


def _descartar(db: Session, op: Oportunidade, usuario: Usuario, motivo: str) -> None:
    """Descarta a oportunidade (e os cartões repetidos do mesmo lead que ainda estão em Novas), com o motivo. O aviso
    dela sai do sininho da equipe toda."""
    ids = [op.id]
    for o in db.execute(select(Oportunidade).where(Oportunidade.lead_id == op.lead_id,
                                                   Oportunidade.status == "nova")).scalars():
        o.status, o.responsavel_id, o.assumida_em, o.motivo = "descartada", usuario.id, agora(), motivo
        ids.append(o.id)
    op.status, op.responsavel_id, op.assumida_em, op.motivo = "descartada", usuario.id, agora(), motivo
    sdr.avisos_resolvidos(db, ids)
    memoria.descartaram(db, op, motivo)
    historico(db, op.lead_id, "sistema", f"Oportunidade descartada por {usuario.nome} ({motivo}).", usuario)


def _tela_velha(request: Request, db: Session, op: Oportunidade, voltar_para: str, ate: str):
    """A tela ficou aberta e outra pessoa já tirou a resposta das Novas, ou o lead escreveu depois (`ate`: a última mensagem que
    a tela mostrava): avisa e não muda nada. None = pode tirar."""
    if op.status == "nova":
        if aviso := memoria.escreveu_depois(db, op.lead, ate) if op.lead is not None else "":
            avisar(request, aviso, "alerta")
            return voltar(_destino_seguro(voltar_para))
        return None
    quem = op.responsavel.nome if op.responsavel else "alguém da equipe"
    avisar(request, f"{op.lead.empresa if op.lead else 'Lead'}: {quem} já tinha "
                    f"{'atendido' if op.status == 'assumida' else 'descartado'} esta resposta.", "alerta")
    return voltar(_destino_seguro(voltar_para))


SEM_MOTIVO = "Escolha o motivo do descarte (ele ensina o que ajustar nas campanhas). Nada foi descartado."


def _ja_renovou(request: Request, db: Session, op: Oportunidade, usuario: Usuario) -> str:
    """Descartada com o motivo "Já renovou" (pedido da Maria em 16/11/2026): o certificado do cliente vira Renovado na
    tela Renovação e os avisos dele que ainda não saíram param. Com mais de um certificado ativo no contato, a pessoa
    escolhe lá qual foi renovado. Devolve o complemento do aviso da tela."""
    from .. import renovacao

    ativos = renovacao.ativos_do_lead(db, op.lead) if op.lead is not None else []
    if not ativos:
        return ""
    if len(ativos) > 1:
        return (f" Este contato tem {len(ativos)} certificados ativos na tela Renovação: marque lá qual foi renovado "
                "(botão Renovado).")
    if not autorizacao.pode(usuario, "campanhas.gerenciar"):
        return " Peça a quem cuida da Renovação para marcar o certificado deste cliente como Renovado."
    cert = ativos[0]
    vence = f", vence {cert.data_vencimento:%d/%m/%Y}" if cert.data_vencimento else ""
    cancelados = renovacao.mudar_situacao(db, cert, "Renovado", usuario)
    registrar_log(db, usuario, "situacao_certificado", "certificado", cert.id,
                  f"Renovado ({cert.cliente_nome}{vence}): oportunidade descartada com o motivo \"Já renovou\"", request)
    historico(db, op.lead_id, "sistema", f"Certificado de {cert.cliente_nome}{vence} marcado como Renovado "
                                         "(oportunidade descartada com o motivo \"Já renovou\").", usuario)
    return (f" O certificado de {cert.cliente_nome} ficou como Renovado na tela Renovação"
            + (f" e {cancelados} aviso(s) que ainda não tinham saído foram cancelados." if cancelados else "."))


@rotas.post("/oportunidades/{oid:int}/descartar", dependencies=[Depends(verificar_csrf)])
def descartar(request: Request, oid: int, voltar_para: str = Form("/oportunidades"), motivo: str = Form(""),
              ate: str = Form(""), usuario: Usuario = Depends(exige("oportunidades.ver")), db: Session = Depends(obter_db)):
    op = db.get(Oportunidade, oid)  # a equipe toda vê e trata as oportunidades da AR (16/11/2026)
    if not op:
        raise HTTPException(404)
    if motivo not in config.MOTIVOS_DESCARTE:
        avisar(request, SEM_MOTIVO, "erro")
        return voltar(_destino_seguro(voltar_para))
    if velha := _tela_velha(request, db, op, voltar_para, ate):
        return velha
    _descartar(db, op, usuario, motivo)
    extra = _ja_renovou(request, db, op, usuario) if motivo == config.MOTIVO_JA_RENOVOU else ""
    db.commit()
    avisar(request, f"Oportunidade de {op.lead.empresa if op.lead else 'lead'} descartada (está na aba Descartadas; "
                    "lá dá para voltar com ela para Novas)." + extra)
    return voltar(_destino_seguro(voltar_para))


# o que o resultado não faz sozinho, e onde se faz
FALTA_FAZER = {"Virou parceiro": " Para criar o parceiro, use \"Converter em parceiro\" na ficha do lead.",
               "Renovou": " Para parar os avisos, marque o certificado como Renovado na tela Renovação.",
               "Combinou retorno": " Marque o dia na ficha do lead."}


def _falta_fazer(db: Session, op: Oportunidade, usuario: Usuario) -> str:
    """O próximo passo, na tela que a pessoa abre; se ela não abre, quem faz."""
    if op.motivo == config.RESULTADO_NAO_QUIS:
        dele = memoria.esperam(db, [op.lead]).get(op.lead_id)
        return (" A última mensagem dele ainda espera resposta." if dele and (op.motivo_em is None or dele > op.motivo_em)
                else "") + (" O dia que ele pediu para chamar continua marcado." if memoria.retorno_marcado(db, op.lead_id)
                            else "")
    if op.motivo == "Combinou retorno" and memoria.retorno_marcado(db, op.lead_id):
        return " O dia que ele pediu já está marcado."
    if op.motivo == "Renovou" and not autorizacao.pode(usuario, "renovacao.ver"):
        return " Peça a quem cuida da Renovação para marcar o certificado como Renovado: aí os avisos param."
    if op.motivo == "Vendeu" and autorizacao.pode(usuario, "vendas.criar"):  # a tela só existe com o módulo ligado
        return " Para entrar na comissão, lance a venda em Vendas."
    if op.motivo in ("Virou parceiro", "Combinou retorno") and not autorizacao.pode(usuario, "leads.editar", op.lead):
        return " Avise o responsável pelo lead: é ele quem " + (
            "cria o parceiro." if op.motivo == "Virou parceiro" else "marca o dia.")
    return FALTA_FAZER.get(op.motivo, "")


@rotas.post("/oportunidades/{oid:int}/resultado", dependencies=[Depends(verificar_csrf)])
def resultado_do_atendimento(request: Request, oid: int, resultado: str = Form(""), viu: str = Form(""),
                             voltar_para: str = Form("/oportunidades?ver=atendidas"),
                             usuario: Usuario = Depends(exige("oportunidades.ver")), db: Session = Depends(obter_db)):
    """Aba Atendidas: no que deu a conversa, com um clique. É com isso que o sistema aprende o que funciona."""
    op = db.get(Oportunidade, oid)
    if not op or op.lead is None or resultado and resultado not in config.RESULTADOS_ATENDIMENTO:
        raise HTTPException(404)
    if op.status != "assumida":
        avisar(request, "Só dá para anotar o resultado de uma resposta atendida.", "alerta")
        return voltar(_destino_seguro(voltar_para))
    sdr.anotar_resultado(db, op, resultado, usuario, viu)
    registrar_log(db, usuario, "resultado_oportunidade", "oportunidade", op.id,
                  f"{op.lead.empresa}: {resultado or 'ainda conversando'}", request)
    db.commit()
    avisar(request, f"{op.lead.empresa}: anotado como \"{resultado or 'Ainda conversando'}\"."
                    + _falta_fazer(db, op, usuario))
    return voltar(_destino_seguro(voltar_para))


@rotas.post("/oportunidades/{oid:int}/atendida", dependencies=[Depends(verificar_csrf)])
def atendida(request: Request, oid: int, voltar_para: str = Form("/oportunidades"), resultado: str = Form(""),
             ate: str = Form(""), usuario: Usuario = Depends(exige("oportunidades.ver")), db: Session = Depends(obter_db)):
    """Botão "Marcar como atendido": qualquer pessoa da equipe tira a resposta das Novas, sem virar dona do lead
    (pedido da Maria em 16/11/2026). `resultado`: no que deu, se a pessoa já souber."""
    op = db.get(Oportunidade, oid)
    if not op or op.lead is None:
        raise HTTPException(404)
    empresa = op.lead.empresa
    if velha := _tela_velha(request, db, op, voltar_para, ate):
        return velha
    sdr.marcar_atendida(db, op.lead, usuario)
    if resultado in config.RESULTADOS_ATENDIMENTO:
        sdr.anotar_resultado(db, op, resultado, usuario)
    registrar_log(db, usuario, "atendeu_oportunidade", "oportunidade", op.id, empresa, request)
    db.commit()
    avisar(request, f"{empresa}: marcada como atendida por você (está na aba Atendidas). A automação deste lead parou."
                    + (f" Resultado anotado: {op.motivo}." if op.motivo else "") + _falta_fazer(db, op, usuario))
    return voltar(_destino_seguro(voltar_para))


@rotas.post("/oportunidades/descartar-varias", dependencies=[Depends(verificar_csrf)])
def descartar_varias(request: Request, ids: str = Form(""), voltar_para: str = Form("/oportunidades"),
                     motivo: str = Form(""), ate: str = Form(""),
                     usuario: Usuario = Depends(exige("oportunidades.ver")), db: Session = Depends(obter_db)):
    """Botão "Descartar as N mostradas" (aba Novas, só com algum filtro escolhido), com um motivo para todas."""
    if motivo not in config.MOTIVOS_DESCARTE:
        avisar(request, SEM_MOTIVO, "erro")
        return voltar(_destino_seguro(voltar_para))
    escolhidas = [i for i in (util.para_int(x) for x in ids.split(",")) if i][:LIMITE_CARTOES]
    total = escreveram = 0
    for op in db.execute(select(Oportunidade).where(Oportunidade.id.in_(escolhidas))).scalars().all() if escolhidas else []:
        if op.status == "nova" and op.lead is not None and memoria.escreveu_depois(db, op.lead, ate):
            escreveram += 1
        elif op.status == "nova":
            _descartar(db, op, usuario, motivo)
            total += 1
    ficou = (f" {escreveram} {'continua' if escreveram == 1 else 'continuam'} em Novas: o lead escreveu depois que esta tela "
             "abriu.") if escreveram else ""
    if total:
        registrar_log(db, usuario, "descartou_oportunidades", "oportunidade", None,
                      f"{total} oportunidades descartadas de uma vez", request)
        avisar(request, f"{total} oportunidade(s) descartada(s). Estão na aba Descartadas, se precisar voltar com alguma."
                        + ficou)
    else:
        avisar(request, ficou.strip() or "Nenhuma oportunidade para descartar (já foram atendidas ou descartadas).", "alerta")
    db.commit()
    return voltar(_destino_seguro(voltar_para))


@rotas.post("/oportunidades/{oid:int}/reabrir", dependencies=[Depends(verificar_csrf)])
def reabrir(request: Request, oid: int, voltar_para: str = Form("/oportunidades?ver=descartadas"),
            usuario: Usuario = Depends(exige("oportunidades.ver")), db: Session = Depends(obter_db)):
    """Desfaz um descarte: a oportunidade volta para a aba Novas."""
    op = db.get(Oportunidade, oid)
    if not op:
        raise HTTPException(404)
    if op.status != "descartada":
        avisar(request, "Só dá para voltar com uma oportunidade descartada.", "alerta")
    else:
        renovou = op.motivo == config.MOTIVO_JA_RENOVOU
        memoria.desfizeram(db, op)
        op.status, op.responsavel_id, op.assumida_em, op.motivo = "nova", None, None, ""
        historico(db, op.lead_id, "sistema", f"Oportunidade voltou para Novas ({usuario.nome} desfez o descarte).",
                  usuario)
        db.commit()
        avisar(request, f"A oportunidade de {op.lead.empresa if op.lead else 'lead'} voltou para Novas."
                        + (" Se o certificado foi marcado como Renovado, ele continua assim: para desfazer, use Reabrir "
                           "na tela Renovação." if renovou else ""))
    return voltar(_destino_seguro(voltar_para))


@rotas.post("/leads/{lead_id:int}/assumir", dependencies=[Depends(verificar_csrf)])
def assumir(request: Request, lead_id: int, voltar_para: str = Form(""), usuario: Usuario = Depends(exige("oportunidades.ver")),
            db: Session = Depends(obter_db)):
    """Botão "Assumir lead" da ficha: a pessoa vira a responsável pelo lead. As oportunidades são da equipe toda
    (oportunidades.ver sem alcance), então quem pode assumir segue o alcance de leads.editar (o dela ou sem dono)."""
    lead = autorizacao.garantir(usuario, "leads.editar", db.get(Lead, lead_id), sem_dono=True)
    sdr.assumir_lead(db, lead, usuario)
    registrar_log(db, usuario, "assumiu_lead", "lead", lead.id, request=request)
    db.commit()
    avisar(request, f"Você assumiu {lead.empresa}. A automação deste lead foi parada"
                    + (" e a resposta saiu das novas (está na aba Atendidas)." if voltar_para.startswith("/oportunidades")
                       else "."))
    return voltar(voltar_para if voltar_para.startswith("/") and not voltar_para.startswith("//")
                  else f"/leads/{lead_id}#handoff")


@rotas.get("/leads/{lead_id:int}/agendar")
def agendar_tela(request: Request, lead_id: int, responsavel: int | None = None, usuario: Usuario = Depends(exige("leads.editar")),
                 db: Session = Depends(obter_db)):
    lead = _lead(db, lead_id, usuario)
    resp = db.get(Usuario, responsavel or lead.humano_id or lead.vendedor_id or usuario.id) or usuario
    return tela(request, "agendar.html", {"lead": lead, "responsavel": resp, "equipe": _equipe(db),
                                          "horarios": agenda_horarios.horarios_livres(db, resp, dias=10, quantidade=30),
                                          "nomes_dia": agenda_horarios.NOMES_DIA})


@rotas.post("/leads/{lead_id:int}/agendar", dependencies=[Depends(verificar_csrf)])
def agendar(request: Request, lead_id: int, responsavel_id: int = Form(...), quando: str = Form(...),
            canal: str = Form("video"), pauta: str = Form(""), usuario: Usuario = Depends(exige("leads.editar")),
            db: Session = Depends(obter_db)):
    lead = _lead(db, lead_id, usuario)  # antes não conferia de quem era o lead
    resp = db.get(Usuario, responsavel_id)
    if not resp:
        raise HTTPException(404)
    try:
        momento = datetime.fromisoformat(quando)
        agenda_horarios.agendar(db, lead, resp, momento, canal, usuario, pauta)
    except (ValueError, agenda_horarios.HorarioIndisponivel) as erro:
        avisar(request, str(erro) if isinstance(erro, agenda_horarios.HorarioIndisponivel) else "Horário inválido.", "erro")
        return voltar(f"/leads/{lead_id}/agendar?responsavel={responsavel_id}")
    if not lead.humano_id:
        sdr.assumir_lead(db, lead, resp)
    db.commit()
    avisar(request, f"Reunião marcada com {lead.empresa} em {momento:%d/%m às %H:%M} ({resp.nome}).")
    return voltar(f"/leads/{lead_id}")


# ---------------------------------------------------------------- Pesquisa e abordagem de um lead

@rotas.post("/leads/{lead_id:int}/enviar-whatsapp", dependencies=[Depends(verificar_csrf)])
def enviar_whatsapp(request: Request, lead_id: int, texto: str = Form(...), angulo: str = Form(""),
                    usuario: Usuario = Depends(exige("leads.editar")), db: Session = Depends(obter_db)):
    lead = _lead(db, lead_id, usuario)
    try:
        msg = sdr.enviar_whatsapp_conectado(db, texto, usuario, lead=lead)
        msg.angulo = angulo[:20]
        db.commit()
        avisar(request, "Mensagem colocada na fila do WhatsApp conectado. Ela sai respeitando as pausas e o horário.")
    except sdr.EnvioRecusado as erro:
        avisar(request, str(erro), "erro")
    return voltar(f"/leads/{lead_id}")


@rotas.post("/leads/{lead_id:int}/pesquisar", dependencies=[Depends(verificar_csrf)])
def pesquisar(request: Request, lead_id: int, usuario: Usuario = Depends(exige("leads.editar")), db: Session = Depends(obter_db)):
    from ..pesquisa import pesquisar_lead

    lead = _lead(db, lead_id, usuario)
    pesquisar_lead(db, lead, usuario)
    db.commit()
    avisar(request, f"Pesquisa concluída: {lead.fit}, score {lead.score}.")
    return voltar(f"/leads/{lead_id}#perfil")


@rotas.post("/leads/{lead_id:int}/abordagem-sdr", dependencies=[Depends(verificar_csrf)])
def abordagem_sdr(request: Request, lead_id: int, cta: str = Form(""), tom: str = Form("consultivo"),
                  usuario: Usuario = Depends(exige("leads.editar")), db: Session = Depends(obter_db)):
    lead = _lead(db, lead_id, usuario)
    if not lead.pesquisado_em:
        from ..pesquisa import pesquisar_lead

        pesquisar_lead(db, lead, usuario)
    msgs = sdr.gerar_mensagens(db, lead, usuario, cta, tom)
    q = json.loads(lead.qualificacao) if lead.qualificacao else {}
    q["sdr"] = {"mensagens": msgs, "canal": sdr.escolher_canal(db, lead), "em": agora().strftime("%d/%m/%Y %H:%M")}
    lead.qualificacao = json.dumps(q, ensure_ascii=False)
    if lead.status in ("Novo", "Pesquisando"):
        lead.status = "Abordagem criada"
    historico(db, lead.id, "ia", "Abordagem SDR criada (4 toques: apresentação, praticidade, receita, encerramento).",
              usuario)
    db.commit()
    return voltar(f"/leads/{lead_id}#sdr")


# ---------------------------------------------------------------- Campanhas

FILTROS_CAMPANHA = {"todas": "Todas", "aprovacao": "Aguardando aprovação", "ativas": "Em andamento",
                    "erro": "Com erro", "arquivadas": "Arquivadas"}


def _campanha(db: Session, cid: int, usuario: Usuario, permissao: str = "campanhas.ver") -> Campanha:
    """A campanha, se a pessoa pode vê-la: o dono e quem está acima dele (hierarquia); o administrador vê todas."""
    camp = db.get(Campanha, cid)
    if not camp or not autorizacao.pode(usuario, permissao, camp):
        raise HTTPException(404)
    return camp


AREAS_DAS_CAMPANHAS = {"renovacao": ("/renovacao", "Renovação"), "empresas_novas": ("/empresas-novas", "Empresas novas")}


def _sem_as_da_renovacao(consulta, usuario: Usuario):
    """As campanhas de Renovação ficam na tela Renovação (pedido da Maria em 13/11/2026: "preciso dela como
    renovação"); quem não abre aquela tela (sem a permissão "Ver a Renovação") vê na lista as que alcança."""
    if autorizacao.pode(usuario, "renovacao.ver"):
        return consulta.where(Campanha.tipo != "renovacao")
    return consulta


@rotas.get("/campanhas")
def lista_campanhas(request: Request, ver: str = "todas", de: str = "", usuario: Usuario = Depends(exige("campanhas.ver")),
                    db: Session = Depends(obter_db)):
    # cada um com as suas campanhas; quem está acima vê também as de quem está abaixo (o administrador, todas) e
    # escolhe de quem
    consulta = autorizacao.filtrar(select(Campanha), usuario, "campanhas.ver", Campanha.usuario_id)
    if autorizacao.escolhe_de_quem(usuario, "campanhas.ver"):
        if de in ("", "minhas"):
            de = "minhas"  # padrão: as campanhas de quem está usando a conta
            consulta = consulta.where(Campanha.usuario_id == usuario.id)
        elif util.para_int(de):
            consulta = consulta.where(Campanha.usuario_id == util.para_int(de))
    consulta = _sem_as_da_renovacao(consulta.where(Campanha.arquivada.is_(ver == "arquivadas")), usuario)
    if ver == "aprovacao":
        consulta = consulta.where(Campanha.status == "aguardando_aprovacao")
    elif ver == "ativas":
        consulta = consulta.where(Campanha.status.in_(["ativa", "pausada", "gerando"]))
    elif ver == "erro":
        consulta = consulta.where(Campanha.status == "erro")
    lista = db.execute(consulta.order_by(Campanha.criado_em.desc()).limit(200)).scalars().all()
    contagens = {}
    for c in lista:
        contagens[c.id] = dict(db.execute(select(Tarefa.status, func.count()).where(Tarefa.campanha_id == c.id)
                                          .group_by(Tarefa.status)).all())
    nomes_cat = {c.codigo: c.nome for c in db.execute(select(Categoria)).scalars()}
    pessoas = {u.id: u.nome for u in db.execute(select(Usuario)).scalars()}
    donos = autorizacao.filtrar(select(Campanha.usuario_id).distinct(), usuario, "campanhas.ver", Campanha.usuario_id)
    equipe_ = ([] if not autorizacao.escolhe_de_quem(usuario, "campanhas.ver") else
               sorted({uid for (uid,) in db.execute(donos) if uid}, key=lambda i: pessoas.get(i, "")))
    # lista vazia de quem vê as campanhas de outras pessoas: o aviso diz quantas a equipe tem e leva a elas ("Todas" +
    # "Toda a equipe"). Pedido da Maria em 26/11/2026: o usuário novo do Jefferson abriu em "Só as minhas", ainda sem
    # campanhas, e achou que não via as da equipe. Contadas pelo id (o filtro da marca vale para colunas da Campanha)
    da_equipe = 0
    if not lista and equipe_ and not (ver == "todas" and de == "todos"):
        da_equipe = len(db.execute(_sem_as_da_renovacao(autorizacao.filtrar(
            select(Campanha.id).where(Campanha.arquivada.is_(False)), usuario, "campanhas.ver", Campanha.usuario_id),
            usuario)).all())
    # quanto cabe por dia na marca: quantas empresas novas as campanhas comportam (pedido da Maria em 25/11/2026)
    from .. import capacidade

    return tela(request, "campanhas.html", {"campanhas": lista, "contagens": contagens, "ver": ver, "de": de,
                                            "filtros": FILTROS_CAMPANHA, "nomes_cat": nomes_cat, "pessoas": pessoas,
                                            "equipe_campanhas": equipe_, "da_equipe": da_equipe,
                                            "capacidade": capacidade.para_tela(db, usuario)})


def _cadencias_da_ia(db: Session, dono: Usuario | None = None, campanha: Campanha | None = None) -> list[Cadencia]:
    """Cadências que servem para campanha da IA SDR: todo toque tem um ângulo (a mensagem certa para cada toque).
    As da Agenda (com ligação e LinkedIn, sem ângulo) ficam de fora: a campanha não faz ligação nem LinkedIn.
    Só as da plataforma e as da marca da campanha (`dono` = de quem é; `campanha` = a que está sendo corrigida, que
    fica na marca dela): o ritmo humanizado é só do Grupo Certy, e o Admin Master, que enxerga todas as marcas, não o
    leva para uma campanha da MS (15/12/2026)."""
    from .. import empresas_novas, renovacao

    ativas, nomes = [], set()
    for c in cadencias.ativas_da_marca(db, cadencias.marca_da_campanha(db, dono, campanha)):
        if c.nome not in nomes:  # uma de cada nome (a nuvem já criou cadência em dobro)
            nomes.add(c.nome)
            ativas.append(c)
    da_ia = [c for c in ativas if c.passos and all(p.angulo for p in c.passos)
             and c.nome not in (empresas_novas.CADENCIA_NOME, renovacao.CADENCIA_NOME)]  # de venda / renovação
    return da_ia or ativas


TODAS_AS_CIDADES = "__todas__"  # "Todas as cidades do estado" na Nova campanha: só vale para lista importada


def _contexto_da_tela_nova(db: Session, usuario: Usuario, dono: Usuario, base: str, entendido: dict | None,
                           ultima: Campanha | None, envio_de: Campanha | None, corrigindo: Campanha | None = None) -> dict:
    """O que a tela da Nova campanha precisa, para criar ou para corrigir uma campanha (`dono` = de quem é a campanha:
    os números e as vagas de WhatsApp são os dele). `entendido` = o que já vem marcado (cidade, estado, categorias,
    quantidade); `envio_de` = a campanha de onde vem o "Como enviar a campanha"; `corrigindo` = a campanha que está
    sendo corrigida (os ritmos são os da marca dela)."""
    from .. import bases_importadas

    cidade = (entendido or {}).get("cidade") or (ultima.cidade if ultima else "Recife")
    uf = (entendido or {}).get("estado") or (ultima.estado if ultima else "PE")
    lista = _cadencias_da_ia(db, dono, corrigindo)
    prontas = [c for c in lista if textos_prontos.e_de_textos_prontos(c)]  # ritmo humanizado (15/12/2026)
    ar = cadencias.marca_da_campanha(db, dono, corrigindo)
    aprendeu = aprendizado.para_a_campanha(db, ar)  # o que alguém aprovou na Inteligência (23/12/2026)
    return {
        "aprendeu": aprendeu, "entendido": entendido, "base": base, "bases": bases_importadas.opcoes(db),
        "contagem": bases_importadas.contar(db, base, uf, "" if cidade == TODAS_AS_CIDADES else cidade),
        "numeros_admin": _numeros_para_admin(db, usuario, dono, ar),
        "ultima_cidade": ultima.cidade if ultima else "", "ultima_uf": ultima.estado if ultima else "",
        "categorias": db.execute(select(Categoria).where(Categoria.ativa.is_(True)).order_by(Categoria.prioridade)).scalars().all(),
        "cadencias": lista, "cadencia_sdr": campanhas.cadencia_sdr(db), "ia_ligada": ia.disponivel(),
        "cadencias_prontas": [c.id for c in prontas],
        "previas_prontas": {c.id: textos_prontos.previa(db, dono, c, aprendeu["texto"]) for c in prontas},  # os textos de cada uma
        "versoes_prontas": {c.id: _versoes_da_tela(c, aprendeu["texto"], corrigindo) for c in prontas},
        "visuais": visual.disponiveis(db, "sdr"),
        "email_html_liberado": visual.html_da_marca_ligado(db), "envio": visual.envio_da_campanha(db, envio_de),
        "whatsapp_sozinho_padrao": ler_config(db, "whatsapp_sozinho_padrao") != "0",
        "vagas": vagas.para_tela(db, dono, ar=ar),  # as vagas de WhatsApp do número de quem é a campanha (23/11/2026)
        "vagas_email": vagas_email.para_tela(db, dono, ar=ar),  # e as de e-mail da marca, com a conta dele (25/11/2026)
        "corrigir": None, "trocar_dono": "", **_cta_da_tela(aprendeu["pergunta"]), **_cta_da_tela("", "cta_b"),
        "dono_id": dono.id, "dono_nome": dono.nome if dono.id != usuario.id else "",
        # as mesmas regras de sdr.pergunta_segura (porcentagem pode desde 14/12/2026), para a tela avisar antes de
        # enviar (sem perder o que foi preenchido)
        "regras_cta": {"regex": sdr.RE_PERGUNTA.pattern, "frases": sdr.FRASES_PROIBIDAS},
    }


def _com(endereco: str, **valores) -> str:
    """O endereço com os `valores` que não estão vazios."""
    resto = urlencode({k: v for k, v in valores.items() if v})
    return f"{endereco}?{resto}" if resto else endereco


def _perguntar_o_dono(request: Request, db: Session, quem: Usuario, ar: int | None, endereco: str,
                      corrigir: Campanha | None = None, **pedido):
    """A tela que vem antes dos passos da campanha quando `quem` não é da marca dela: de quem é a campanha
    (campanhas.pedir_dono). Cada pessoa leva a `endereco`, com o que já tinha sido pedido."""
    pedir = campanhas.pedir_dono(db, quem, ar)
    return tela(request, "campanha_dono.html", {
        "da_marca": pedir["da_marca"], "corrigir": corrigir,
        "pessoas": [(p.nome, _com(endereco, dono=p.id, **pedido)) for p in pedir["pessoas"]]})


@rotas.get("/campanhas/nova")
def nova_campanha(request: Request, pedido: str = "", base: str = "", dono: str = "",
                  usuario: Usuario = Depends(exige("campanhas.criar")), db: Session = Depends(obter_db)):
    """A tela da Nova campanha. `dono`: a pessoa da marca escolhida pelo Admin Master que está dentro dela (23/12/2026):
    os números, as vagas e o que já vem marcado são os dela."""
    from .. import bases_importadas

    ar = cadencias.marca_da_campanha(db, usuario)
    pessoa, falta = campanhas.dono_escolhido(db, usuario, ar, dono)
    if falta:
        return _perguntar_o_dono(request, db, usuario, ar, "/campanhas/nova", pedido=pedido, base=base)
    trocar = _com("/campanhas/nova", pedido=pedido, base=base) if pessoa.id != usuario.id else ""
    entendido = campanhas.interpretar_pedido(db, pedido) if pedido else None
    ultima = db.execute(select(Campanha).where(Campanha.cidade != "", Campanha.usuario_id == pessoa.id)
                        .order_by(Campanha.criado_em.desc()).limit(1)).scalars().first()
    # base: a pedida, senão a da última campanha da pessoa, senão a primeira disponível
    ultima_base = db.execute(select(Campanha.base).where(Campanha.usuario_id == pessoa.id, Campanha.tipo == "parceiros")
                             .order_by(Campanha.criado_em.desc()).limit(1)).scalar()
    base = bases_importadas.escolher(db, base or ultima_base or "")
    # "Como enviar a campanha" vem com a escolha da última campanha da IA SDR da pessoa (23/11/2026)
    ultima_sdr = db.execute(select(Campanha).where(Campanha.usuario_id == pessoa.id, Campanha.tipo == "parceiros")
                            .order_by(Campanha.criado_em.desc(), Campanha.id.desc()).limit(1)).scalars().first()
    return tela(request, "campanha_nova.html", {
        **_contexto_da_tela_nova(db, usuario, pessoa, base, entendido, ultima, ultima_sdr), "pedido": pedido,
        "trocar_dono": trocar})


def _cta_da_tela(cta: str | None, campo: str = "cta") -> dict:
    """Que opção da "Pergunta final" vem marcada na tela (e o texto da "Escrever a minha"). `campo` "cta_b" = a segunda, do
    teste A/B."""
    cta = (cta or "").strip()
    if not cta or cta == config.CTA_VARIAR or cta in config.CTAS:
        return {f"{campo}_marcada": cta, f"{campo}_livre": ""}
    return {f"{campo}_marcada": "__minha__", f"{campo}_livre": cta}


def _versoes_da_tela(cadencia: Cadencia, aprovado: dict, camp: Campanha | None = None) -> dict:
    """O teste A/B do 1º contato no ritmo dos textos prontos (25/12/2026): a versão A é o texto que já sairia, e a B, a
    segunda, que uma pessoa escreve. Na campanha que está sendo corrigida, as duas que ela tinha."""
    angulo, texto = textos_prontos.primeiro_contato(cadencia, aprovado)
    escritas = versoes.em_teste(camp)
    if escritas and escritas["angulo"] != angulo:
        escritas = None
    return {"testar": escritas is not None, "da_equipe": textos_prontos.TEXTOS[angulo], "a": (escritas or {}).get("a") or texto,
            "b": (escritas or {}).get("b") or {}}


def _versoes_do_formulario(form, cadencia: Cadencia, aprovado: dict, canais: list[str]) -> tuple[str, str]:
    """(o valor de Campanha.versoes, o que impede o teste). Cada ritmo tem os seus campos: valem os do escolhido. Sem o teste,
    vale o texto que já sairia, e não o que ficou escrito na tela."""
    angulo, a = textos_prontos.primeiro_contato(cadencia, aprovado)
    if not form.get(f"teste_versoes_{cadencia.id}"):
        return versoes.guardar(angulo, a), ""
    a, b = ({"texto": str(form.get(f"{letra}_texto_{cadencia.id}") or "").strip()[:5000],
             "assunto": str(form.get(f"{letra}_assunto_{cadencia.id}") or "").strip()[:200]} for letra in versoes.LETRAS)
    falta = versoes.o_que_falta(a, b, canais)
    return ("", falta) if falta else (versoes.guardar(angulo, a, versoes.que_sai(a, b, canais)), "")


def _cta_do_formulario(form, campo: str = "cta") -> str:
    """A pergunta final escolhida: a opção marcada ou a que a pessoa escreveu. A caixa manda cada quebra de linha como
    \\r\\n (2 caracteres, e a tela conta 1): sem trocar por \\n, um texto no limite e com várias linhas perdia o fim no
    corte de CTA_MAXIMO (07/12/2026)."""
    escolha = str(form.get(campo) or "")
    livre = str(form.get(f"{campo}_livre") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if escolha in ("", "__minha__") and livre:
        return livre
    return "" if escolha == "__minha__" else escolha.strip()


@rotas.get("/campanhas/{cid:int}/corrigir")
def corrigir_campanha(request: Request, cid: int, dono: str = "", usuario: Usuario = Depends(exige("campanhas.criar")),
                      db: Session = Depends(obter_db)):
    """Campanha que não foi montada (cidade sem empresas na base, segmento vazio...): a tela da Nova campanha com tudo
    o que foi escolhido nela, para trocar o que precisa e montar a MESMA campanha de novo (pedido da Maria em
    24/11/2026: "sugiro uma opção para editar ou refazer campanha"). Quem salva é o POST de /campanhas/nova. A que está
    no nome de quem não é da marca passa para a pessoa escolhida (`dono`), como na Nova campanha."""
    from .. import bases_importadas

    camp = _campanha(db, cid, usuario, "campanhas.gerenciar")
    if not campanhas.pode_corrigir(camp):
        avisar(request, "Só dá para corrigir uma campanha que não conseguiu ser montada.", "alerta")
        return voltar(f"/campanhas/{cid}")
    base = bases_importadas.escolher(db, camp.base or "")
    antigo = (db.get(Usuario, camp.usuario_id) if camp.usuario_id else None) or usuario
    ar = cadencias.marca_da_campanha(db, antigo, camp)
    pessoa, falta = campanhas.dono_escolhido(db, antigo, ar, dono)
    if falta:
        return _perguntar_o_dono(request, db, antigo, ar, f"/campanhas/{cid}/corrigir", camp)
    entendido = {"cidade": camp.cidade or (TODAS_AS_CIDADES if bases_importadas.e_lista(base) else ""),
                 "estado": camp.estado, "quantidade": camp.quantidade,
                 "categorias": [c for c in (camp.categorias or "").split(",") if c]}
    hoje_ = date.today()
    return tela(request, "campanha_nova.html", {
        **_contexto_da_tela_nova(db, usuario, pessoa, base, entendido, None, camp, corrigindo=camp),
        "pedido": camp.pedido or "", "trocar_dono": f"/campanhas/{cid}/corrigir" if pessoa.id != antigo.id else "",
        **_cta_da_tela(camp.cta), **_cta_da_tela(camp.cta_b, "cta_b"),
        "corrigir": {"id": camp.id, "nome": camp.nome, "erro": camp.erro or camp.etapa, "tom": camp.tom,
                     "cadencia_id": camp.cadencia_id, "canais": [c for c in (camp.canais or "").split(",") if c],
                     "inicio": max(camp.inicio or hoje_, hoje_), "conexao_id": camp.conexao_id or "",
                     "objetivo": camp.objetivo or "Encontrar parceiros"},
    })


@rotas.get("/api/contagem")
def contagem_cidade(cidade: str = "", uf: str = "", base: str = "", usuario: Usuario = Depends(exige("campanhas.criar")),
                    db: Session = Depends(obter_db)):
    """Quantas empresas de cada categoria existem na cidade, na base escolhida (para a tela de nova campanha).
    Lista importada sem cidade = o estado inteiro."""
    from .. import bases_importadas

    base = bases_importadas.escolher(db, base)
    if uf not in config.UFS or (not cidade.strip() and not bases_importadas.e_lista(base)):
        return {}
    return bases_importadas.contar(db, base, uf, cidade.strip())


@rotas.post("/campanhas/nova", dependencies=[Depends(verificar_csrf)])
async def criar_campanha(request: Request, usuario: Usuario = Depends(exige("campanhas.criar")), db: Session = Depends(obter_db)):
    """Cria a campanha da IA SDR e começa a montá-la. Com `corrigir` (o id de uma campanha que não foi montada), troca
    as escolhas DELA e monta de novo: "Corrigir e montar de novo" (24/11/2026). A campanha continua de quem era. Quem não
    é da marca (o Admin Master dentro dela) manda em `dono_id` a pessoa de lá de quem é a campanha (23/12/2026)."""
    from .. import bases_importadas

    form = await request.form()
    corrigida = None
    if util.para_int(form.get("corrigir")):
        corrigida = _campanha(db, util.para_int(form.get("corrigir")), usuario, "campanhas.gerenciar")
        if not campanhas.pode_corrigir(corrigida):  # outra aba já mandou montar de novo, por exemplo
            avisar(request, "Esta campanha não está mais com erro: confira a situação dela aqui.", "alerta")
            return voltar(f"/campanhas/{corrigida.id}")
    elif aberta_em_outra_marca(request, db, form.get("marca"), marca.ar_da_tela(request, usuario), nada="Nada foi criado"):
        return voltar("/campanhas/nova")
    endereco = f"/campanhas/{corrigida.id}/corrigir" if corrigida else "/campanhas/nova"
    pedido = "" if corrigida else util.chave_texto(str(form.get("pedido", "")))[:200]
    quem = (db.get(Usuario, corrigida.usuario_id) if corrigida and corrigida.usuario_id else None) or usuario
    ar = cadencias.marca_da_campanha(db, quem, corrigida)
    dono, falta = campanhas.dono_escolhido(db, quem, ar, form.get("dono_id"))
    if falta:
        avisar(request, falta, "erro")
        return voltar(_com(endereco, pedido=pedido))
    de_volta = _com(endereco, pedido=pedido, dono=dono.id if dono.id != quem.id else "")
    cats = [c for c in form.getlist("categorias") if c]
    cidade, uf = str(form.get("cidade", "")).strip(), str(form.get("estado", "")).strip().upper()
    base = bases_importadas.escolher(db, str(form.get("base") or ""))
    if cidade == TODAS_AS_CIDADES:
        cidade = ""  # "Todas as cidades": só vale para lista importada (a da Receita exige a cidade)
    if not cats or (not cidade and not bases_importadas.e_lista(base)) or uf not in config.UFS:
        avisar(request, "Informe a região (cidade e estado) e pelo menos um segmento.", "erro")
        return voltar(de_volta)
    canais = [c for c in form.getlist("canais") if c in ("whatsapp", "email", "linkedin")] or ["whatsapp", "email"]
    cadencia_id = util.para_int(form.get("cadencia_id"))
    escolhida = next((c for c in _cadencias_da_ia(db, dono, corrigida) if c.id == cadencia_id), None)
    if cadencia_id and escolhida is None:  # de outra marca, ou desligada depois que a tela abriu
        avisar(request, "Escolha de novo o ritmo dos contatos (cadência).", "erro")
        return voltar(de_volta)
    prontos = textos_prontos.e_de_textos_prontos(escolhida)  # ritmo humanizado: textos prontos, sem a pergunta final
    cta = "" if prontos else _cta_do_formulario(form)  # o 1º texto pronto já termina na pergunta dele
    teste = bool(form.get("teste_ab")) and not prontos  # teste A/B: a segunda pergunta vai para metade das empresas
    cta_b = _cta_do_formulario(form, "cta_b") if teste else ""
    if teste and (cta in ("", config.CTA_VARIAR) or cta_b in ("", config.CTA_VARIAR)
                  or " ".join(cta.split()) == " ".join(cta_b.split())):
        avisar(request, "Para o teste A/B, escolha duas perguntas finais diferentes. A primeira não pode ser a "
                        "\"Automática\" nem a \"Variar\".", "erro")
        return voltar(de_volta)
    escritas = None  # o 1º contato do ritmo dos textos prontos, em uma versão ou em duas
    if prontos:
        escritas, falta = _versoes_do_formulario(form, escolhida, aprendizado.para_a_campanha(db, ar)["texto"], canais)
        if falta:
            avisar(request, falta, "erro")
            return voltar(de_volta)
    if any(p and p != config.CTA_VARIAR and not sdr.pergunta_segura(p) for p in (cta, cta_b)):  # porcentagem pode (14/12/2026)
        avisar(request, "A pergunta final não pode ter valores em R$, desconto, exclusividade, contrato nem frase "
                        "de propaganda. Escreva de outro jeito.", "erro")
        return voltar(de_volta)
    if "envio_html" in form:  # "Como enviar a campanha" (23/11/2026): texto ou HTML, com o modelo deste envio
        escolha = visual.escolha_do_envio(db, form, "sdr")
        if escolha is None:
            avisar(request, "Escolha o modelo de HTML deste envio (ou \"Apenas mensagens de texto\").", "erro")
            return voltar(de_volta)
    else:  # formulário de antes: as caixinhas do visual e do e-mail com a marca; o botão do e-mail com a marca só
        # aparecia com o módulo liberado para a marca (sem ele, a campanha segue o que a marca tiver depois)
        escolha = (*visual.escolha_do_formulario(db, form, "sdr"),
                   bool(form.get("email_html")) if visual.html_da_marca_ligado(db) else True)
    valores = {
        "nome": str(form.get("nome") or _nome_automatico(db, cats, cidade or uf)).strip()[:160],
        "categorias": ",".join(cats), "cidade": cidade, "estado": uf, "base": base,
        "quantidade": max(1, min(util.para_int(form.get("quantidade")) or util.para_int(form.get("quantidade_outra")) or 20, 500)),
        "canais": ",".join(canais), "objetivo": str(form.get("objetivo") or "Encontrar parceiros")[:200],
        "tom": str(form.get("tom")) if str(form.get("tom")) in config.TONS else "consultivo",
        "cta": cta[:config.CTA_MAXIMO], "cta_b": cta_b[:config.CTA_MAXIMO] or None, "versoes": escritas, "cadencia_id": cadencia_id,
        # só um número do dono (regra de 13/11/2026), da marca da campanha
        "conexao_id": _numero_escolhido(db, usuario, form, dono, ar),
        "inicio": util.para_data(form.get("inicio")) or date.today(),
        "personalizar_ia": ia.disponivel() and not prontos,
    }
    valores["visual_id"], valores["visual_canais"], valores["visual_toques"], valores["email_html"] = escolha
    onde = f"{valores['categorias']} {cidade or 'todas as cidades'}/{uf} ({bases_importadas.nome(db, base)})"
    if dono.id != quem.id:
        valores["usuario_id"] = dono.id
        onde += f", em nome de {dono.nome}"
    if corrigida:
        camp = corrigida
        mudou = diferencas({campo: getattr(camp, campo) for campo in valores}, valores)
        if "versoes" in mudou:  # os textos inteiros não cabem no registro
            mudou["versoes"] = ["com teste A/B" if (versoes.ler(v) or {}).get("b") else "sem teste" for v in mudou["versoes"]]
        for campo, valor in valores.items():
            setattr(camp, campo, valor)
        camp.status, camp.erro, camp.etapa, camp.so_fixo = "gerando", "", "", ""
        registrar_log(db, usuario, "corrigiu_campanha", "campanha", camp.id, f"{camp.nome}: montada de novo com {onde}",
                      request, mudancas=mudou)
        avisar(request, "Campanha corrigida: ela está sendo montada de novo com as novas escolhas.")
    else:
        camp = Campanha(pedido=str(form.get("pedido", ""))[:2000], status="gerando",
                        whatsapp_sozinho=ler_config(db, "whatsapp_sozinho_padrao") != "0",  # regra desde 12/11/2026
                        **{"usuario_id": usuario.id, **valores})
        db.add(camp)
        db.flush()
        registrar_log(db, usuario, "criou_campanha", "campanha", camp.id, f"{camp.nome}: {onde}", request)
    db.commit()
    campanhas.gerar_em_segundo_plano(camp.id)
    return voltar(f"/campanhas/{camp.id}")


def _numeros_para_admin(db: Session, usuario: Usuario, dono: Usuario | None = None, ar: int | None = None) -> list[dict]:
    """Números de WhatsApp que o administrador pode escolher para disparar a campanha (com a situação de cada um): só
    os do dono da campanha ou compartilhados com ele (regra de 13/11/2026: nunca misturar os disparos), e da
    marca dela (`ar`)."""
    from .. import conexoes
    from ..integracoes import whatsapp_leads

    if not autorizacao.pode(usuario, "campanhas.escolher_numero"):
        return []
    base = whatsapp_leads.status()
    return [{"id": c.id, "nome": c.nome, "conectado": bool(conexoes.situacao(c.id, base).get("conectado")),
             "teste": conexoes.em_modo_teste(c.id, base)} for c in conexoes.todas(db)
            if conexoes.da_marca(c, ar) and (dono is None or conexoes.pode_disparar(dono, c))]


def _numero_escolhido(db: Session, usuario: Usuario, form, dono: Usuario | None = None, ar: int | None = None) -> str:
    """Só o administrador escolhe o número; vazio = automático (número do responsável pelo lead). Só vale um número do
    dono da campanha ou compartilhado com ele (regra de 13/11/2026), e da marca dela (`ar`)."""
    from .. import conexoes

    escolhido = str(form.get("conexao_id") or "")
    c = db.get(conexoes.ConexaoWhatsApp, escolhido) if escolhido else None
    if not autorizacao.pode(usuario, "campanhas.escolher_numero") or c is None or not conexoes.da_marca(c, ar):
        return ""
    if dono is not None and not conexoes.pode_disparar(dono, c):
        return ""
    return escolhido


def _pessoas_para_passar(db: Session, camp: Campanha) -> list[Usuario]:
    """Para quem a campanha pode passar: quando o dono não é da marca dela (o Admin Master, que fez a campanha dentro da
    marca), as pessoas da marca que criam campanhas. Vazio = o dono é da marca, ou não falta sair nada."""
    from .. import conexoes

    dono = db.get(Usuario, camp.usuario_id) if camp.usuario_id else None
    if (dono is None or camp.status not in ("aguardando_aprovacao", "ativa", "pausada")
            or not conexoes.marca_de_fora(db, dono, camp.tenant_id)):
        return []
    return autorizacao.quem_tem(db, "campanhas.criar", camp.tenant_id)


def _nome_automatico(db: Session, cats: list[str], cidade: str) -> str:
    nomes = [n for (n,) in db.execute(select(Categoria.nome).where(Categoria.codigo.in_(cats)))]
    segmento = nomes[0] if len(nomes) == 1 else f"{len(nomes)} segmentos"
    return f"{segmento} – {cidade} – {date.today():%d/%m}"


@rotas.get("/campanhas/{cid:int}")
def ver_campanha(request: Request, cid: int, usuario: Usuario = Depends(exige("campanhas.ver")), db: Session = Depends(obter_db)):
    from .. import conexoes

    camp = _campanha(db, cid, usuario)
    nomes = {c.codigo: c.nome for c in db.execute(select(Categoria)).scalars()}
    whatsapp_hoje = campanhas.whatsapp_de_hoje(db, camp) if camp.status == "ativa" else []
    numero, sem_numero, numero_simulado = "", "", ""
    if whatsapp_hoje:
        try:
            numero_id = conexoes.do_envio(db, whatsapp_hoje[0].lead, usuario, whatsapp_hoje[0])
            numero = (db.get(conexoes.ConexaoWhatsApp, numero_id).nome if db.get(conexoes.ConexaoWhatsApp, numero_id)
                      else numero_id)
        except conexoes.SemNumero as erro:
            sem_numero = str(erro)
    if camp.conexao_id and camp.status in ("aguardando_aprovacao", "ativa", "pausada"):
        try:  # número escolhido para a campanha em MODO TESTE: as mensagens não chegam (só simula)
            if conexoes.em_modo_teste(camp.conexao_id):
                fixo = db.get(conexoes.ConexaoWhatsApp, camp.conexao_id)
                numero_simulado = fixo.nome if fixo else camp.conexao_id
        except Exception:  # noqa: BLE001 - a tela abre mesmo sem a situação dos números
            numero_simulado = ""
    ids_fixo = [int(i) for i in (camp.so_fixo or "").split(",") if i.isdigit()]
    so_fixo = db.execute(select(Lead).where(Lead.id.in_(ids_fixo))).scalars().all() if ids_fixo else []
    testaveis_q = (select(Campanha).where(Campanha.arquivada.is_(False),
                                          Campanha.status.in_(["aguardando_aprovacao", "ativa", "pausada"]))
                   .order_by(Campanha.criado_em.desc()).limit(50))
    testaveis_q = autorizacao.filtrar(testaveis_q, usuario, "campanhas.ver", Campanha.usuario_id)
    testaveis = db.execute(testaveis_q).scalars().all()
    if camp not in testaveis:
        testaveis.insert(0, camp)
    contagem = campanhas.mensagens_para_teste(db, [t.id for t in testaveis])
    marca_ligada = visual.html_da_marca_ligado(db)
    from .. import bases_importadas

    # Renovação e Empresas novas têm área própria (só para quem abre aquela tela): o menu marca a área e o "Voltar"
    # leva para lá; para os outros, a lista de Campanhas
    abre_a_area = {"renovacao": "renovacao.ver", "empresas_novas": "campanhas.configurar"}.get(camp.tipo)
    area = AREAS_DAS_CAMPANHAS.get(camp.tipo) if abre_a_area and autorizacao.pode(usuario, abre_a_area) else None
    pode_gerenciar = autorizacao.pode(usuario, "campanhas.gerenciar", camp)
    passar_para = _pessoas_para_passar(db, camp) if pode_gerenciar else []
    resumo = campanhas.resumo_aprovacao(db, camp)
    sozinha = _o_que_ja_mostrou(db, camp)
    return tela(request, "campanha.html", {
        "nome_base": bases_importadas.nome(db, camp.base or "receita"),
        # área de mensagens: se o e-mail de cada toque vai em texto ou em HTML, com a prévia (23/11/2026)
        "html_dos_toques": visual.html_dos_toques(db, camp, resumo["tarefas"]),
        # com o aviso de cada uma: em que toque o HTML do e-mail e a imagem do WhatsApp começam (23/11/2026)
        "testaveis": [{"id": t.id, "nome": t.nome, **contagem[t.id], "dicas": visual.dicas_do_teste(db, t, marca_ligada)}
                      for t in testaveis],
        "so_fixo": so_fixo,
        "emails_invalidos": campanhas.emails_invalidos(db, camp),
        "responsaveis_diferentes": campanhas.responsaveis_diferentes(db, camp),
        # o dono não é da marca da campanha (23/12/2026): passar para uma pessoa dela
        "passar_para": passar_para,
        "da_marca": conexoes.marca_de_fora(db, db.get(Usuario, camp.usuario_id), camp.tenant_id) if passar_para else "",
        "andamento": campanhas.andamento(db, camp) if camp.status not in ("gerando", "erro") else [],
        "whatsapp_hoje": whatsapp_hoje, "numero_whatsapp": numero, "sem_numero": sem_numero,
        "numero_simulado": numero_simulado,
        "disparar": {k: len(v) for k, v in campanhas.para_disparar(db, camp).items()},
        "numeros_admin": _numeros_para_admin(db, usuario, db.get(Usuario, camp.usuario_id) if camp.usuario_id else None,
                                             camp.tenant_id),
        "visual_resumo": visual.resumo_da_campanha(db, camp),
        "pode_whatsapp_sozinho": autorizacao.pode(usuario, "campanhas.whatsapp_sozinho"),
        "pode_gerenciar": pode_gerenciar,
        # não foi montada: "Corrigir e montar de novo" (24/11/2026)
        "pode_corrigir": (pode_gerenciar and campanhas.pode_corrigir(camp)
                          and autorizacao.pode(usuario, "campanhas.criar")),
        "dono": db.get(Usuario, camp.usuario_id) if camp.usuario_id else None,
        "c": camp, "resumo": resumo, "nomes_categorias": nomes, "sozinha": sozinha,
        "teste_ab": sozinha["teste"] if sozinha else aprendizado_contas.resultado_do_teste([], camp),
        "teste_versoes": sozinha["versoes"] if sozinha else aprendizado_contas.resultado_das_versoes(db, camp),
        "rodando": camp.status == "gerando", "pode_aprovar": pode_gerenciar,
        "aprovador": db.get(Usuario, camp.aprovado_por_id) if camp.aprovado_por_id else None,
        "caminho": area[0] if area else request.url.path,
        "voltar_para": area[0] if area else "/campanhas",
        "nome_da_area": area[1] if area else "IA SDR",
        # aprovação: as vagas de WhatsApp do número e quanto a campanha pede (23/11/2026)
        "vagas": vagas.da_campanha(db, camp) if camp.status == "aguardando_aprovacao" else None,
        # e as vagas de e-mail da marca, com a conta de quem é a campanha (25/11/2026)
        "vagas_email": vagas_email.da_campanha(db, camp) if camp.status == "aguardando_aprovacao" else None,
    })


@rotas.get("/campanhas/{cid:int}/toque/{tid:int}/html")
def html_do_toque(cid: int, tid: int, usuario: Usuario = Depends(exige("campanhas.ver")), db: Session = Depends(obter_db)):
    """O e-mail em HTML de um toque, do jeito que a empresa vai receber: a prévia da área de mensagens (pedido da Maria
    em 23/11/2026). O descadastro vai com um endereço de exemplo: clicar na prévia não pode tirar a empresa da lista."""
    from fastapi.responses import HTMLResponse

    from .. import conexoes, marca

    camp = _campanha(db, cid, usuario)
    t = db.get(Tarefa, tid)
    if t is None or t.campanha_id != camp.id or t.canal != "email" or t.lead is None:
        raise HTTPException(404)
    quem = conexoes.responsavel(db, t.lead, usuario, t)
    html = visual.html_do_email(db, t, t.lead, quem, marca.aplicar(t.mensagem, quem, camp.tenant_id),
                                f"{config.URL_PUBLICA}/descadastrar/exemplo")
    if not html:
        html = ('<p style="font-family:Arial,sans-serif;font-size:14px;color:#555;margin:16px">Este e-mail vai só em '
                'texto, sem HTML.</p>')
    # numa moldura da própria tela (sandbox: nada do e-mail roda como página do sistema)
    return HTMLResponse(html, headers={"X-Frame-Options": "SAMEORIGIN",
                                       "Content-Security-Policy": "sandbox; frame-ancestors 'self'"})


def _texto_das_vagas(nas_vagas: dict) -> str:
    """O que a aprovação fez com as vagas do número (campanhas.aprovar -> vagas.planejar) e com as vagas de e-mail da
    marca (vagas_email.planejar, em "email"), para o aviso da tela."""
    texto = ""
    if nas_vagas.get("de"):
        de, ate = nas_vagas["de"], nas_vagas["ate"]
        periodo = f"no dia {de:%d/%m}" if de == ate else f"de {de:%d/%m} a {ate:%d/%m}"
        texto = f" Primeiro WhatsApp de cada empresa {periodo}, dentro das vagas do número"
        movidos = nas_vagas.get("movidos") or 0
        if movidos:
            texto += (f" ({movidos} {'WhatsApp foi' if movidos == 1 else 'WhatsApps foram'} para o próximo dia com "
                      "vaga, para não acumular com as outras campanhas)")
        texto += "."
    email = nas_vagas.get("email") or {}
    if email.get("de"):
        de, ate = email["de"], email["ate"]
        periodo = f"no dia {de:%d/%m}" if de == ate else f"de {de:%d/%m} a {ate:%d/%m}"
        texto += f" Primeiro e-mail de cada empresa {periodo}, dentro das vagas de e-mail"
        movidos = email.get("movidos") or 0
        if movidos:
            texto += (f" ({movidos} {'e-mail foi' if movidos == 1 else 'e-mails foram'} para o próximo dia com vaga, "
                      "para não passar do limite de e-mails)")
        texto += "."
    return texto


@rotas.post("/campanhas/{cid:int}/{acao}", dependencies=[Depends(verificar_csrf)])
async def acao_campanha(request: Request, cid: int, acao: str, usuario: Usuario = Depends(exige("campanhas.gerenciar")),
                        db: Session = Depends(obter_db)):
    form = await request.form()
    # Conferir e-mails (DNS), testar, disparar e-mails e corrigir e-mail falam com a internet: tudo roda fora do laço de
    # eventos, para não parar as outras telas, o webhook e o relógio enquanto espera (revisão de 05/12/2026)
    return await run_in_threadpool(_acao_campanha, request, cid, acao, usuario, db, form)


def _acao_campanha(request: Request, cid: int, acao: str, usuario: Usuario, db: Session, form):
    camp = _campanha(db, cid, usuario, "campanhas.gerenciar")
    if acao in ("arquivar", "desarquivar", "excluir"):
        if not autorizacao.pode(usuario, "campanhas.gerenciar", camp):
            avisar(request, "Só quem criou a campanha (ou o administrador/gestor) pode arquivar ou excluir.", "erro")
            return voltar(f"/campanhas/{cid}")
        if acao == "excluir":
            if camp.status in ("ativa", "pausada") and not autorizacao.pode(usuario, "campanhas.excluir_andamento"):
                avisar(request, "Esta campanha está em andamento: peça ao administrador ou gestor para excluir.", "erro")
                return voltar(f"/campanhas/{cid}")
            nome = camp.nome
            campanhas.excluir(db, camp, usuario)
            registrar_log(db, usuario, "excluiu_campanha", "campanha", cid, nome, request)
            db.commit()
            avisar(request, f"Campanha \"{nome}\" excluída. As empresas continuam em Leads.")
            return voltar("/campanhas")
        camp.arquivada = acao == "arquivar"
        registrar_log(db, usuario, acao + "_campanha", "campanha", cid, camp.nome, request)
        db.commit()
        avisar(request, "Campanha arquivada (veja em Arquivadas)." if camp.arquivada else "Campanha de volta à lista.")
        return voltar("/campanhas" if camp.arquivada else f"/campanhas/{cid}")
    if acao == "assumir-empresas":
        r = campanhas.assumir_empresas(db, camp, usuario)
        registrar_log(db, usuario, "assumiu_empresas_campanha", "campanha", cid, f"{r['empresas']} empresas", request)
        db.commit()
        dono = db.get(Usuario, camp.usuario_id) if camp.usuario_id else None
        texto = (f"{r['empresas']} empresa(s) passaram para {dono.nome if dono else 'quem criou a campanha'} e "
                 f"{r['mensagens']} mensagem(ns) tiveram a assinatura trocada.")
        if r["mantidas"]:
            texto += (f" {r['mantidas']} empresa(s) continuam com o responsável atual porque ele já conversou com elas "
                      "(tire da campanha se não for para enviar).")
        avisar(request, texto)
        return voltar(f"/campanhas/{cid}")
    if acao == "passar-campanha":
        novo = next((p for p in _pessoas_para_passar(db, camp) if p.id == util.para_int(form.get("dono_id"))), None)
        if novo is None:
            avisar(request, "Escolha uma pessoa da marca da campanha para ficar com ela.", "erro")
            return voltar(f"/campanhas/{cid}#passar-campanha")
        r = campanhas.passar_para(db, camp, novo, usuario)
        registrar_log(db, usuario, "passou_campanha", "campanha", cid, f"para {novo.nome}: {r['empresas']} empresas",
                      request)
        db.commit()
        avisar(request, f"A campanha agora é de {novo.nome}: {r['empresas']} empresa(s) passaram junto e {r['mensagens']} "
                        "mensagem(ns) tiveram a assinatura trocada. O que falta sai pelo WhatsApp e pelo e-mail dessa "
                        "pessoa: confira se ela já conectou os dois.")
        return voltar(f"/campanhas/{cid}")
    if acao == "conferir-emails":
        r = campanhas.conferir_emails(db, camp)
        registrar_log(db, usuario, "conferiu_emails_campanha", "campanha", cid,
                      f"{r['invalidos']} de {r['conferidos']} inválidos", request)
        db.commit()
        if r["invalidos"]:
            avisar(request, f"Conferi {r['conferidos']} e-mails: {r['invalidos']} não existem (domínio sem e-mail ou "
                            f"endereço mal escrito) e saíram da campanha ({r['toques_cancelados']} envios cancelados). "
                            "As devoluções \"Endereço não encontrado\" também tiram o e-mail sozinhas.")
        else:
            avisar(request, f"Conferi {r['conferidos']} e-mails: nenhum com domínio inexistente. Endereços que só "
                            "falham na entrega (caixa que não existe) saem sozinhos quando a devolução chega.")
        return voltar(f"/campanhas/{cid}")
    if acao == "aprovar" and camp.status == "aguardando_aprovacao":
        nas_vagas: dict = {}
        n = campanhas.aprovar(db, camp, usuario, nas_vagas)
        registrar_log(db, usuario, "aprovou_campanha", "campanha", cid, f"{n} tarefas", request)
        if camp.whatsapp_sozinho:
            avisar(request, f"Campanha aprovada: {n} contatos programados. Os e-mails e os WhatsApps entram na fila e "
                            "saem sozinhos, cada um no seu horário (WhatsApp: um de cada vez em cada número, com "
                            f"{campanhas.texto_do_intervalo(db)} entre um e outro e os limites do número)."
                            + _texto_das_vagas(nas_vagas))
        else:
            avisar(request, f"Campanha aprovada: {n} contatos programados. Os WhatsApps de cada dia aparecem aqui na "
                            "campanha para enviar com um clique (para quem já conversou com a empresa, saem sozinhos); "
                            "e-mails saem pela fila." + _texto_das_vagas(nas_vagas))
    elif acao == "cancelar" and camp.status in ("aguardando_aprovacao", "ativa", "gerando", "erro"):
        n = campanhas.cancelar(db, camp, usuario)
        registrar_log(db, usuario, "cancelou_campanha", "campanha", cid, f"{n} tarefas", request)
        avisar(request, "Campanha cancelada. Nenhuma mensagem pendente será enviada.")
    elif acao == "pausar" and camp.status == "ativa":
        camp.status = "pausada"
        avisar(request, "Campanha pausada: a fila não envia nada desta campanha até retomar.")
    elif acao == "retomar" and camp.status == "pausada":
        camp.status = "ativa"
        avisar(request, "Campanha retomada.")
    elif acao == "editar-mensagem":
        t = db.get(Tarefa, util.para_int(form.get("tarefa_id")) or 0)
        if t and t.campanha_id == cid and t.status in ("rascunho", "pendente"):
            novo = str(form.get("mensagem", "")).strip()
            # a pergunta final escrita na campanha pode ter porcentagem (14/12/2026), só no toque que ela fecha (o que já
            # leva a pergunta); fora dela, a regra de sempre
            # a marca do texto é a de quem era responsável pelo lead na montagem: o do toque, o vendedor do lead ou o dono
            ids = {camp.usuario_id, t.usuario_id, t.lead.vendedor_id if t.lead else None} - {None}
            pessoas = [p for p in (db.get(Usuario, i) for i in ids) if p]
            perguntas = tuple(p for cta in (camp.cta, camp.cta_b or "") for p in sdr.perguntas_do_toque(
                cta, pessoas, t.mensagem, t.mensagem_whatsapp, t.mensagem_email, ar=camp.tenant_id))
            # o texto pronto do ritmo humanizado (15/12/2026) é da equipe e tem a comissão de 30%: só sem spam
            regra = (sdr.texto_sem_spam if camp.tipo in ("empresas_novas", "renovacao") or textos_prontos.do_ritmo(t)
                     else lambda texto: sdr.texto_seguro(texto, perguntas))
            if not regra(novo):
                avisar(request, "A mensagem tem termos que a SDR não pode usar (valores, % fora da pergunta final da "
                                "campanha, desconto, exclusividade, contrato ou frases de spam). Ajuste o texto.", "erro")
            else:
                antes = campanhas.texto_do_canal(t, "whatsapp") + campanhas.texto_do_canal(t, "email")
                t.mensagem, t.assunto = novo, str(form.get("assunto", t.assunto))[:200]
                outro = str(form.get("outro_modelo", "")).strip()
                if outro and regra(outro):
                    if t.canal == "email":
                        t.mensagem_whatsapp = outro
                    else:
                        t.mensagem_email, t.assunto_email = outro, str(form.get("outro_assunto", t.assunto_email))[:200]
                if t.canal == "email":
                    t.mensagem_email, t.assunto_email = t.mensagem, t.assunto
                else:
                    t.mensagem_whatsapp = t.mensagem
                depois = campanhas.texto_do_canal(t, "whatsapp") + campanhas.texto_do_canal(t, "email")
                saiu = campanhas.mudou_de_verdade(antes, depois) and versoes.escrita_a_mao(db, t)
                avisar(request, "Mensagens atualizadas." + (campanhas.FORA_DO_TESTE if saiu else ""))
    elif acao == "trocar-canal":
        t = db.get(Tarefa, util.para_int(form.get("tarefa_id")) or 0)
        if t and t.campanha_id == cid and t.status in ("rascunho", "pendente") and t.canal in ("email", "whatsapp"):
            if t.canal == "whatsapp" and t.mensagem_email:
                t.canal, t.mensagem, t.assunto = "email", t.mensagem_email, t.assunto_email
            elif t.canal == "email" and t.mensagem_whatsapp:
                t.canal, t.mensagem, t.assunto = "whatsapp", t.mensagem_whatsapp, ""
            t.acao = f"Contato por {t.canal}"
            avisar(request, f"Este toque agora vai por {'e-mail' if t.canal == 'email' else 'WhatsApp'}.")
    elif acao == "whatsapp-lead":
        lead = db.get(Lead, util.para_int(form.get("lead_id")))
        digitos = util.normalizar_telefone(str(form.get("whatsapp", "")))
        if not lead or not db.execute(select(Tarefa.id).where(Tarefa.campanha_id == cid, Tarefa.lead_id == lead.id)).first():
            avisar(request, "Empresa não encontrada nesta campanha.", "erro")
        elif len(digitos) < 10:
            avisar(request, "Digite o WhatsApp com DDD, por exemplo (81) 99999-0000.", "erro")
        else:
            lead.whatsapp = digitos
            limpar_campos(lead)  # formata e recalcula a chave: sem ela, a resposta pelo WhatsApp não acha a empresa
            historico(db, lead.id, "contato", f"WhatsApp encontrado pelo time e cadastrado: {util.formatar_telefone(digitos)}",
                      usuario)
            avisar(request, f"WhatsApp de {lead.empresa} salvo. As mensagens da campanha vão para este número.")
        db.commit()
        return voltar(f"/campanhas/{cid}#ligacoes")
    elif acao == "corrigir-email":
        lead = db.get(Lead, util.para_int(form.get("lead_id")) or 0)
        if not lead or not db.execute(select(Tarefa.id).where(Tarefa.campanha_id == cid, Tarefa.lead_id == lead.id)).first():
            avisar(request, "Empresa não encontrada nesta campanha.", "erro")
        else:
            try:
                r = campanhas.corrigir_email(db, camp, lead, str(form.get("email", "")), usuario)
            except ValueError as erro:
                texto = str(erro)
                avisar(request, f"{lead.empresa}: {texto[:1].upper()}{texto[1:]}.", "erro")
            else:
                partes = []
                if r["reenvio"]:
                    partes.append("o e-mail que tinha voltado será reenviado hoje")
                if r["reativados"]:
                    partes.append(f"{r['reativados']} envio(s) parado(s) voltaram para o cronograma")
                resumo = "; ".join(partes)
                avisar(request, f"E-mail de {lead.empresa} corrigido." + (f" {resumo[:1].upper()}{resumo[1:]}."
                                                                          if resumo else ""))
        db.commit()
        return voltar(f"/campanhas/{cid}#emails-invalidos")
    elif acao == "testar":
        alvo = _campanha(db, util.para_int(form.get("campanha_teste")) or cid, usuario)
        canal = "whatsapp" if form.get("canal_teste") == "whatsapp" else "email"
        if canal == "email":
            destino = str(form.get("email_teste", "")).strip()
            invalido = "Digite um e-mail de teste válido." if not util.email_valido(destino) else ""
        else:
            digitos = util.normalizar_telefone(str(form.get("whatsapp_teste", "")))
            destino = "55" + digitos if digitos else ""
            invalido = "Digite o seu celular com DDD para receber o teste no WhatsApp." if not digitos else ""
        if invalido:
            avisar(request, invalido, "erro")
        else:
            todos = form.get("toques") == "todos"
            r = campanhas.enviar_teste(db, alvo, usuario, canal, destino, util.para_int(form.get("empresas")) or 1,
                                       todos)
            registrar_log(db, usuario, "testou_campanha", "campanha", alvo.id,
                          f"{r['enviadas']} mensagens de {canal} de teste para {destino}", request)
            if r["enviadas"]:
                para = destino if canal == "email" else util.formatar_telefone(destino[2:])
                # quantos foram com o HTML (ou a imagem) e, se foi só texto, por que e como ver (23/11/2026)
                junto, alerta = visual.depois_do_teste(db, alvo, canal, r["enviadas"], r["com_visual"], todos)
                avisar(request, f"Teste da campanha \"{alvo.nome}\" enviado: {r['enviadas']} "
                                f"{'e-mail(s)' if canal == 'email' else 'WhatsApp(s)'} para {para}"
                                + (f" ({junto})" if junto else "") + ". Nenhum lead recebeu nada.")
                if alerta:
                    avisar(request, alerta, "alerta")
            for erro in r["erros"]:
                avisar(request, erro, "erro")
            if not r["enviadas"] and not r["erros"]:
                avisar(request, f"A campanha \"{alvo.nome}\" não tem mensagens de "
                                f"{'e-mail' if canal == 'email' else 'WhatsApp'} para testar. Escolha o outro canal.", "alerta")
        db.commit()
        return voltar(f"/campanhas/{cid}#testar")
    elif acao in ("disparar-whatsapp", "disparar-email"):
        canal = acao.split("-")[1]
        nome = "WhatsApp" if canal == "whatsapp" else "e-mail"
        if camp.status != "ativa":
            avisar(request, "Só dá para disparar uma campanha aprovada e ativa.", "erro")
            return voltar(f"/campanhas/{cid}")
        r = campanhas.disparar(db, camp, usuario, canal)
        partes = [f"{r['enviados']} mensagem(ns) de {nome} "
                  + ("na fila do WhatsApp (sai uma por vez, com pausas)" if canal == "whatsapp" else "enviada(s)")]
        motivos = campanhas.resumo_dos_motivos(r["motivos"])
        if r["bloqueados"]:
            partes.append(f"{r['bloqueados']} não saíram agora" + (f": {motivos}" if motivos else ""))
        if r["parou"]:
            partes.append("Parou: " + r["parou"])
        partes += r["erros"]
        # o motivo fica no registro: dá para entender depois por que um disparo saiu com 0
        detalhes = f"{r['enviados']} enviadas" + (f"; não saíram: {motivos}" if motivos else "") \
            + (f"; parou: {r['parou']}" if r["parou"] else "")
        registrar_log(db, usuario, f"disparou_campanha_{canal}", "campanha", cid, detalhes[:1000], request)
        avisar(request, ". ".join(partes) + ".", "ok" if r["enviados"] and not (r["parou"] or r["erros"]) else "alerta")
        db.commit()
        return voltar(f"/campanhas/{cid}#disparar")
    elif acao == "numero":
        if not autorizacao.pode(usuario, "campanhas.escolher_numero"):
            avisar(request, "Só o administrador escolhe o número da campanha.", "erro")
        else:
            dono = db.get(Usuario, camp.usuario_id) if camp.usuario_id else None
            camp.conexao_id = _numero_escolhido(db, usuario, form, dono, camp.tenant_id)
            if form.get("conexao_id") and not camp.conexao_id:
                avisar(request, "Esse número não é de " + (dono.nome if dono else "quem é dono da campanha")
                       + " nem está compartilhado com ele, ou é de outra marca: pela regra do sistema, os disparos de "
                         "cada pessoa saem só pelo WhatsApp dela (ou um compartilhado com ela), da marca da campanha. "
                         "A campanha ficou no automático.", "erro")
            else:
                avisar(request, "Número da campanha atualizado.")
    elif acao == "whatsapp-sozinho":
        if not autorizacao.pode(usuario, "campanhas.whatsapp_sozinho"):
            avisar(request, "Só o administrador liga ou desliga o WhatsApp automático da campanha.", "erro")
        elif camp.tipo in campanhas.TIPOS_QUE_SAEM_SOZINHOS:
            avisar(request, "Nas campanhas de Empresas novas o WhatsApp já sai sozinho depois da aprovação.", "alerta")
        else:
            ligar = form.get("ligar") == "1"
            camp.whatsapp_sozinho = ligar
            registrar_log(db, usuario, "ligou_whatsapp_sozinho" if ligar else "desligou_whatsapp_sozinho", "campanha",
                          cid, "WhatsApp sai sozinho depois da aprovação, também para contato frio" if ligar
                          else "Contato frio volta a esperar o clique", request)
            if not ligar:
                avisar(request, "WhatsApp automático desligado: quem nunca conversou com a empresa volta a esperar o seu clique.")
            elif camp.status == "ativa" and camp.aprovado_em:
                avisar(request, "WhatsApp automático ligado: as mensagens desta campanha saem sozinhas, uma de cada "
                                f"vez em cada número, com {campanhas.texto_do_intervalo(db)} entre uma e outra, no "
                                "horário de envio e com os limites do número.")
            else:
                avisar(request, "WhatsApp automático ligado: começa quando a campanha for aprovada.")
        db.commit()
        return voltar(f"/campanhas/{cid}#whatsapp-sozinho")
    elif acao == "remover-lead":
        lead_id = util.para_int(form.get("lead_id"))
        motivo = str(form.get("motivo", ""))
        if motivo not in config.MOTIVOS_RETIRADA:
            avisar(request, "Escolha o motivo para tirar a empresa da campanha.", "erro")
            return voltar(f"/campanhas/{cid}")
        from ..leads_servico import historico as registrar_historico

        registrar_historico(db, lead_id, "campanha", f"Tirada da campanha \"{camp.nome}\". Motivo: {motivo}", usuario)
        for t in db.execute(select(Tarefa).where(Tarefa.campanha_id == cid, Tarefa.lead_id == lead_id,
                                                 Tarefa.status.in_(["rascunho", "pendente"]))).scalars():
            t.status, t.concluida_em, t.resultado = "cancelada", agora(), f"Removido da campanha: {motivo}"
            if t.lead and t.lead.status == "Abordagem criada":
                t.lead.status = "Pesquisando" if t.lead.pesquisado_em else "Novo"
        avisar(request, "Empresa removida da campanha.")
    db.commit()
    # aprovada na tela Renovação (ou Empresas novas): volta para ela (só esses endereços, nunca um qualquer)
    destino = str(form.get("voltar") or "")
    return voltar(destino if destino in {area[0] for area in AREAS_DAS_CAMPANHAS.values()} else f"/campanhas/{cid}")


# ---------------------------------------------------------------- Inteligência de Prospecção

DOS_APRENDIZADOS = "/inteligencia#sugestoes"


def _o_que_ja_mostrou(db: Session, camp: Campanha) -> dict:
    """A memória da campanha (24/12/2026): o funil dela, os horários, os segmentos e o teste A/B. Um erro nas contas não
    impede de abrir a campanha."""
    if camp.status not in ("ativa", "pausada", "concluida", "cancelada"):
        return {}
    try:
        with db.begin_nested():
            return aprendizado_contas.da_campanha(db, camp)
    except Exception:  # noqa: BLE001
        log.exception("As contas da campanha %s", camp.id)
        return {}


@rotas.get("/inteligencia")
def inteligencia(request: Request, periodo: str = "90d", uf: str = "", cidade: str = "",
                 usuario: Usuario = Depends(exige("inteligencia.ver")), db: Session = Depends(obter_db)):
    p = metricas.periodo(periodo)
    ar = marca.ar_da_tela(request, usuario)
    # os números são de uma marca só: fora das marcas, o Admin Master não vê nenhum
    aprendizados = aprendizado.para_a_tela(db, ar) if ar else None
    if aprendizados:  # "Ver a campanha" só para quem abre a campanha
        ids = {a["campanha_id"] for g in ("novos", "indicios", "aprovados", "recusados") for a in aprendizados[g]} - {None}
        aprendizados["abre_campanha"] = autorizacao.ids_que_pode(usuario, "campanhas.ver", db.execute(
            select(Campanha).where(Campanha.id.in_(ids))).scalars().all()) if ids else set()
    return tela(request, "inteligencia.html", {
        "aprendizados": aprendizados, "ar_da_tela": ar or 0,
        "p": p, "periodo": periodo, "uf": uf, "cidade": cidade, **metricas.inteligencia(db, usuario, p),
        "oportunidades": metricas.oportunidades_de_parceria(db, uf, cidade),
        "ia_ligada": ia.disponivel(), "sugestoes_ia": request.session.pop("sugestoes_categorias", None),
    })


@rotas.post("/inteligencia/aprendizados/{aid:int}/{situacao}", dependencies=[Depends(verificar_csrf)])
def decidir_aprendizado(request: Request, aid: int, situacao: str, da_tela: str = Form("?", alias="marca"),
                        usuario: Usuario = Depends(exige("inteligencia.aprovar")), db: Session = Depends(obter_db)):
    """Aprovar, recusar ou voltar atrás: só o aprovado vale para o SDR Core da marca, as conversas e a Nova campanha."""
    ar = marca.ar_da_tela(request, usuario)
    if aberta_em_outra_marca(request, db, da_tela, ar):
        return voltar(DOS_APRENDIZADOS)
    feito = aprendizado.decidir(db, usuario, ar, aid, {"aprovar": aprendizado.APROVADO, "recusar": aprendizado.RECUSADO}.get(
        situacao, "")) if ar else None
    return _decidiu(request, db, usuario, feito, "Este aprendizado não existe mais: os números mudaram. Confira a lista de hoje.")


def _decidiu(request: Request, db: Session, usuario: Usuario, feito: tuple | None, sumiu: str):
    if feito is None:
        avisar(request, sumiu, "alerta")
        return voltar(DOS_APRENDIZADOS)
    a, trocado = feito
    aprovou = a.status == aprendizado.APROVADO
    registrar_log(db, usuario, "aprovou_aprendizado" if aprovou else "recusou_aprendizado", "aprendizado", a.id, a.titulo,
                  request)
    db.commit()
    avisar(request, " ".join(x for x in ("Aprovado.", aprendizado.efeito(a.chave),
                                         f'Ele entra no lugar de "{trocado}".' if trocado else "") if x) if aprovou
           else "Certo: não vale para o agente, as conversas nem as campanhas. Está em Recusados, se mudar de ideia.")
    return voltar(DOS_APRENDIZADOS)


@rotas.post("/inteligencia/recomendacoes", dependencies=[Depends(verificar_csrf)])
def decidir_recomendacao(request: Request, chave: str = Form(...), sim: str = Form(...), da_tela: str = Form("?", alias="marca"),
                         usuario: Usuario = Depends(exige("inteligencia.aprovar")), db: Session = Depends(obter_db)):
    """O que o sistema recomenda a todas as marcas só vale nesta depois que alguém dela aceita (24/12/2026)."""
    ar = marca.ar_da_tela(request, usuario)
    if aberta_em_outra_marca(request, db, da_tela, ar):
        return voltar(DOS_APRENDIZADOS)
    feito = aprendizado.decidir_recomendacao(db, usuario, ar, chave, sim == "1") if ar else None
    return _decidiu(request, db, usuario, feito, "Esta recomendação não vale mais.")


@rotas.post("/inteligencia/compartilhar", dependencies=[Depends(verificar_csrf)])
def compartilhar_aprendizados(request: Request, sim: str = Form(...), da_tela: str = Form("?", alias="marca"),
                              usuario: Usuario = Depends(exige("configuracoes.alterar")), db: Session = Depends(obter_db)):
    """Deixar (ou não) o Admin Master recomendar às outras marcas o que esta aprendeu: só a frase pronta do sistema, sem os
    números e sem dizer de quem veio. Começa desligado."""
    ar, ligar = marca.ar_da_tela(request, usuario), sim == "1"
    if aberta_em_outra_marca(request, db, da_tela, ar) or not ar:
        return voltar(DOS_APRENDIZADOS)
    gravar_config_da_ar(db, ar, aprendizado.COMPARTILHAR, "1" if ligar else "0")
    db.flush()
    aprendizado.conferir_recomendacoes(db)  # desligou: o que só esta marca sustentava deixa de ser recomendado
    registrar_log(db, usuario, "aprendizados_no_sistema", "tenant", ar, "ligou" if ligar else "desligou", request)
    db.commit()
    avisar(request, "Ligado: o que for aprovado aqui pode virar recomendação para as outras marcas, sem os números e sem dizer "
                    "de quem veio." if ligar else "Desligado: o que esta marca aprende fica só com ela.")
    return voltar(DOS_APRENDIZADOS)


ESQUEMA_CATEGORIAS = {
    "type": "object",
    "properties": {"sugestoes": {"type": "array", "items": {"type": "object", "properties": {
        "nome": {"type": "string"}, "motivo": {"type": "string"}, "potencial": {"type": "string",
                                                                              "enum": ["Alto", "Médio", "Baixo"]},
        "palavras_chave": {"type": "string"}, "estrategia": {"type": "string"}},
        "required": ["nome", "motivo", "potencial", "palavras_chave", "estrategia"], "additionalProperties": False}}},
    "required": ["sugestoes"], "additionalProperties": False,
}


@rotas.post("/inteligencia/sugerir-categorias", dependencies=[Depends(verificar_csrf)])
def sugerir_categorias(request: Request, usuario: Usuario = Depends(exige("categorias.sugerir")), db: Session = Depends(obter_db)):
    if not ia.disponivel():
        avisar(request, "Para a IA sugerir novas categorias, configure ANTHROPIC_API_KEY no .env.", "alerta")
        return voltar("/inteligencia")
    dados = metricas.inteligencia(db, usuario, metricas.periodo("tudo"))
    atuais = [c.nome for c in db.execute(select(Categoria)).scalars()]
    numeros = [f"{s['nome']}: {s['contatados']} contatados, resposta {s['taxa_resposta']}%, {s['parceiros']} parceiros"
               for s in dados["segmentos"]]
    pedido = ("Sugira até 5 NOVAS categorias de empresas que poderiam ser parceiras comerciais de uma Autoridade de "
              "Registro de certificados digitais (indicando certificados digitais aos próprios clientes). Não repita as atuais: "
              f"{', '.join(atuais)}.\nResultados até agora: {'; '.join(numeros) or 'ainda sem dados'}.\n"
              "Para cada uma: motivo (por que os clientes dela precisam de certificado), potencial, palavras_chave "
              "para achar no nome da empresa (separadas por vírgula) e estratégia de abordagem.")
    try:
        request.session["sugestoes_categorias"] = ia.perguntar(db, pedido, ESQUEMA_CATEGORIAS, 2500)["sugestoes"]
    except ia.ErroDaIA as erro:
        avisar(request, str(erro), "erro")
    return voltar("/inteligencia#sugestoes")


# ---------------------------------------------------------------- Categorias e base de conhecimento

@rotas.get("/categorias")
def categorias(request: Request, usuario: Usuario = Depends(exige("categorias.ver")), db: Session = Depends(obter_db)):
    from .. import base_receita

    return tela(request, "categorias.html", {"secao": "categorias",
        "categorias": db.execute(select(Categoria).order_by(Categoria.prioridade)).scalars().all(),
        "contagem": base_receita.contar(db), "nova": request.query_params.get("nova", ""),
        "motivo_novo": request.query_params.get("motivo", ""), "palavras_novas": request.query_params.get("palavras", ""),
        "estrategia_nova": request.query_params.get("estrategia", ""),
    })


@rotas.post("/categorias/{cid:int}", dependencies=[Depends(verificar_csrf)])
async def salvar_categoria(request: Request, cid: int, usuario: Usuario = Depends(exige("categorias.editar")), db: Session = Depends(obter_db)):
    if not autorizacao.e_master(usuario):  # white label: as categorias valem para todas as ARs
        avisar(request, "As categorias de parceiros são da plataforma: só o admin master muda.", "erro")
        return voltar("/categorias")
    form = await request.form()
    c = Categoria() if cid == 0 else db.get(Categoria, cid)
    if c is None:
        raise HTTPException(404)
    nome = str(form.get("nome", "")).strip()
    if not nome:
        avisar(request, "Informe o nome da categoria.", "erro")
        return voltar("/categorias")
    if cid == 0:
        c.codigo = util.chave_texto(nome).replace(" ", "_")[:40]
        if db.execute(select(Categoria.id).where(Categoria.codigo == c.codigo)).first():
            c.codigo = f"{c.codigo[:34]}_{agora():%H%M%S}"
        c.sugerida_pela_ia = form.get("sugerida") == "1"
    cnaes = [x for x in re.split(r"[^\d]+", str(form.get("cnaes", ""))) if x]
    cnaes_palavra = [x for x in re.split(r"[^\d]+", str(form.get("cnaes_com_palavra", ""))) if x]
    invalidos = [x for x in cnaes + cnaes_palavra if len(x) != 7]
    if invalidos:
        avisar(request, f"CNAE deve ter 7 números (ex.: 6920601). Confira: {', '.join(invalidos)}.", "erro")
        return voltar("/categorias")
    c.nome, c.cnaes, c.cnaes_com_palavra = nome[:120], ",".join(cnaes), ",".join(cnaes_palavra)
    c.palavras_chave = str(form.get("palavras_chave", ""))[:500]
    c.prioridade = util.para_int(form.get("prioridade")) or 50
    c.aderencia = max(0, min(util.para_int(form.get("aderencia")) or 0, 25))
    c.recorrente = form.get("recorrente") == "on"
    c.ativa = form.get("ativa") == "on"
    for campo in ("motivo", "estrategia", "abertura", "gancho"):
        setattr(c, campo, str(form.get(campo, "")).strip())
    if cid == 0:
        db.add(c)
    registrar_log(db, usuario, "salvou_categoria", "categoria", c.id, c.nome, request)
    db.commit()
    avisar(request, "Categoria salva." + (" Para buscar empresas com os CNAEs novos, importe a base da Receita de novo "
                                          "(Configurações > Integrações)." if cnaes or cnaes_palavra else ""))
    return voltar("/categorias")


@rotas.get("/conhecimento")
def conhecimento(request: Request, usuario: Usuario = Depends(exige("conhecimento.ver")), db: Session = Depends(obter_db)):
    """As respostas da marca da tela. O Admin Master fora das marcas vê as de todas: cada uma diz de qual é."""
    return tela(request, "conhecimento.html", {
        "secao": "conhecimento", "itens": db.execute(select(Conhecimento).order_by(Conhecimento.id)).scalars().all(),
        "nome_da_marca": dict(db.execute(select(Tenant.id, Tenant.nome)).all())})


@rotas.post("/conhecimento/{kid:int}", dependencies=[Depends(verificar_csrf)])
def salvar_conhecimento(request: Request, kid: int, pergunta: str = Form(...), resposta: str = Form(...),
                        ativa: str = Form(""), excluir: str = Form(""), usuario: Usuario = Depends(exige("conhecimento.editar")),
                        db: Session = Depends(obter_db)):
    item = Conhecimento() if kid == 0 else db.get(Conhecimento, kid)
    if item is None:
        raise HTTPException(404)
    if excluir and kid:
        db.delete(item)
        db.commit()
        avisar(request, "Item excluído.")
        return voltar("/conhecimento")
    if not sdr.texto_seguro(resposta):
        avisar(request, "A resposta não pode ter valores, percentuais, desconto, exclusividade ou contrato: esses "
                        "assuntos são sempre do time humano.", "erro")
        return voltar("/conhecimento")
    item.pergunta, item.resposta, item.ativa = pergunta.strip()[:250], resposta.strip(), ativa == "on" or kid == 0
    if kid == 0:
        db.add(item)
    db.commit()
    avisar(request, "Base de conhecimento atualizada.")
    return voltar("/conhecimento")


@rotas.get("/notificacoes")
def notificacoes(request: Request, usuario: Usuario = Depends(exige("painel.ver")), db: Session = Depends(obter_db)):
    lista = db.execute(select(Notificacao).where(Notificacao.usuario_id == usuario.id)
                       .order_by(Notificacao.criado_em.desc()).limit(100)).scalars().all()
    for n in lista:
        n.lida = True
    db.commit()
    return tela(request, "notificacoes.html", {"lista": lista})

