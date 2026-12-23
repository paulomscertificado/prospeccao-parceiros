"""SDR Core dentro do sistema: o agente do balão e da tela /agente (pedido da Maria em 23/12/2026: "quero que você crie um
balãozinho e fique flutuante [...] com a identidade visual de cada marca, além disso, faça um módulo").

Aqui fica o serviço: conversas, limites, jeito de cada marca e o caminho de uma pergunta. As outras partes:
app/agente_instrucoes.py (o que ele sabe), app/agente_ferramentas.py (o que ele consulta), app/agente_atalhos.py
(respostas rápidas, sem IA), app/agente_ia.py (a conversa com a IA) e app/rotas/agente.py (tela e endereços do balão).

- Uma marca por vez: a da pessoa ou a em que o Admin Master entrou. Fora de uma marca o agente não responde.
- Cada pessoa vê só as próprias conversas, que duram DIAS_GUARDA dias. Anonimizar um lead apaga as que o consultaram.
- A pergunta para a IA roda em segundo plano: o pedido volta na hora com a resposta "pensando" e o balão pergunta por ela
  até ficar pronta, mesmo se a pessoa trocar de tela. Não pode ser um pedido demorado: toda resposta do site regrava o
  cookie da sessão, e uma que chega minutos depois traria de volta quem já saiu ou a marca de onde o Admin Master saiu.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from . import (agente_atalhos, agente_ferramentas, agente_ia, agente_instrucoes, alertas, arquivo_env, autorizacao,
               isolamento, marca, util)
from .banco import (FabricaSessao, agora, config_da_ar, config_propria_da_ar, ler_config_int, sessao,
                    usar_config_da_ar)
from .modelos import ConversaAgente, MensagemAgente, UsoAgente, Usuario
from .trabalhos import pegar_trava, soltar_trava

log = logging.getLogger(__name__)

NOME = "SDR Core"          # até a marca dar outro nome (tela do agente, "Configurar")
DIAS_GUARDA = 90           # as conversas saem sozinhas depois disso (rotina de hora em hora)
LETRAS_DA_PERGUNTA = 2000
LEMBRA = 6                 # perguntas já respondidas que vão junto da nova, com a resposta
LETRAS_LEMBRADAS = 1500    # de cada uma; a última resposta vai quase inteira ("encurte a segunda mensagem")
LETRAS_DA_ULTIMA = 6000
SEGUNDOS_PENSANDO = 150    # mais que isso (agente_ia.SEGUNDOS e uma folga), a resposta não vem: o servidor reiniciou
MOSTRAR_CONVERSAS = 40
MOSTRAR_MENSAGENS = 100
LETRAS_DAS_INSTRUCOES = 4000
ATALHOS_DA_MARCA = 2  # elas gastam do limite: as opções do sistema, sem custo, continuam à vista


class NaoDeu(Exception):
    """A pergunta não foi aceita: texto pronto para o balão e o código da resposta."""

    def __init__(self, texto: str, codigo: int = 400):
        super().__init__(texto)
        self.codigo = codigo


# ---------------------------------------------------------------- o jeito de cada marca

def ajustes_da_marca(db: Session, ar: int | None) -> dict:
    """Nome, saudação, respostas rápidas e instruções que a marca escreveu. Só o valor da própria marca vale: o da
    plataforma, se existir, nunca passa para todas."""
    def da_marca(chave: str) -> str:
        return (config_propria_da_ar(db, ar, chave) or "").strip()

    try:
        atalhos = [str(t) for t in json.loads(da_marca("agente_atalhos") or "[]")]
    except (ValueError, TypeError):
        atalhos = []
    return {"nome": da_marca("agente_nome") or NOME, "saudacao": da_marca("agente_saudacao"),
            "atalhos": atalhos[:ATALHOS_DA_MARCA], "instrucoes": da_marca("agente_instrucoes")[:LETRAS_DAS_INSTRUCOES]}


def limites(db: Session, ar: int) -> tuple[int, int]:
    """Perguntas para a IA por mês (a marca toda) e por dia (cada pessoa). Só o Admin Master muda; 0 = nenhuma."""
    with config_da_ar(db, ar):
        return max(ler_config_int(db, "agente_limite_mes", 0), 0), max(ler_config_int(db, "agente_limite_dia", 0), 0)


def saudacao(usuario: Usuario, ajustes: dict) -> str:
    return ajustes["saudacao"] or f"👋 Oi, {util.primeiro_nome(usuario.nome)}! Como posso ajudar?"


def para_o_balao(db: Session, usuario: Usuario | None, ar: int | None, pagina: str) -> dict | None:
    """O que o balão precisa para aparecer, em toda tela da equipe (web.tela; não faz consulta além das configurações da
    marca, que a tela já leu). None = sem balão: parceiro, quem não tem a permissão ou módulo desligado na marca."""
    if usuario is None or usuario.perfil == "parceiro" or not autorizacao.pode(usuario, "agente.usar"):
        return None
    from .web import telas_da_equipe

    ajustes = ajustes_da_marca(db, ar)
    base = {"nome": ajustes["nome"], "pessoa": usuario.id, "ar": ar or 0, "ia": agente_ia.disponivel(),
            "telas": telas_da_equipe(usuario) + (["/master"] if usuario.master else [])}
    if not ar:
        return {**base, "saudacao": "👋 Oi! Eu trabalho dentro de uma marca por vez. Entre numa delas pelo "
                                    "[Painel master](/master) para conversar comigo.", "atalhos": [], "fora": True}
    return {**base, "saudacao": saudacao(usuario, ajustes), "fora": False,
            "atalhos": agente_atalhos.para_mostrar(usuario, pagina, ajustes["atalhos"])}


# ---------------------------------------------------------------- conversas da pessoa

def _minhas(usuario: Usuario, ar: int):
    return select(ConversaAgente).where(ConversaAgente.usuario_id == usuario.id, ConversaAgente.tenant_id == ar)


def achar_conversa(db: Session, usuario: Usuario, ar: int, conversa_id: int | None) -> ConversaAgente | None:
    if not conversa_id:
        return None
    return db.execute(_minhas(usuario, ar).where(ConversaAgente.id == conversa_id)).scalars().first()


def conversas(db: Session, usuario: Usuario, ar: int) -> list[dict]:
    lista = db.execute(_minhas(usuario, ar).order_by(ConversaAgente.atualizado_em.desc(), ConversaAgente.id.desc())
                       .limit(MOSTRAR_CONVERSAS)).scalars()
    return [{"id": c.id, "titulo": c.titulo, "quando": _quando(c.atualizado_em)} for c in lista]


def _quando(momento: datetime) -> str:
    dias = (agora().date() - momento.date()).days
    return f"{momento:%H:%M}" if dias == 0 else "ontem" if dias == 1 else f"{momento:%d/%m}"


def _da_conversa(conversa: ConversaAgente):
    return select(MensagemAgente).where(MensagemAgente.conversa_id == conversa.id,
                                        MensagemAgente.tenant_id == conversa.tenant_id)


def _para_a_tela(m: MensagemAgente) -> dict:
    """Uma mensagem para o balão. A que ficou "pensando" além do tempo aparece como erro (o servidor reiniciou)."""
    situacao, texto = m.situacao, m.texto
    if situacao == "pensando" and m.criado_em < agora() - timedelta(seconds=SEGUNDOS_PENSANDO):
        situacao, texto = "erro", "A resposta não chegou. Tente de novo."
    return {"id": m.id, "papel": m.papel, "texto": texto, "situacao": situacao}


def mensagens(db: Session, conversa: ConversaAgente) -> list[dict]:
    ultimas = db.execute(_da_conversa(conversa).order_by(MensagemAgente.id.desc()).limit(MOSTRAR_MENSAGENS)).scalars()
    return [_para_a_tela(m) for m in reversed(ultimas.all())]


def mensagem(db: Session, usuario: Usuario, ar: int, mensagem_id: int) -> dict | None:
    """Uma mensagem de uma conversa da pessoa (o balão pergunta por ela até ficar pronta)."""
    m = db.execute(select(MensagemAgente).join(ConversaAgente, MensagemAgente.conversa_id == ConversaAgente.id)
                   .where(MensagemAgente.id == mensagem_id, MensagemAgente.tenant_id == ar,
                          ConversaAgente.tenant_id == ar, ConversaAgente.usuario_id == usuario.id)).scalars().first()
    return _para_a_tela(m) if m is not None else None


def apagar(db: Session, conversa: ConversaAgente) -> None:
    """Quem chama faz o commit. O uso do mês não muda: a pergunta já foi paga."""
    db.execute(delete(MensagemAgente).where(MensagemAgente.conversa_id == conversa.id))
    db.delete(conversa)


def apagar_antigas(db: Session) -> int:
    """LGPD: as conversas paradas há mais de DIAS_GUARDA dias, de todas as marcas (rotinas._rotina_hora)."""
    velhas = select(ConversaAgente.id).where(ConversaAgente.atualizado_em < agora() - timedelta(days=DIAS_GUARDA))
    return _apagar_estas(db, velhas)


def esquecer_lead(db: Session, lead_id: int) -> int:
    """LGPD: anonimizou o lead, saem as conversas que o consultaram (a resposta seguinte pode repetir o nome dele sem
    consultar de novo, então sai a conversa inteira)."""
    citam = select(MensagemAgente.conversa_id).where(MensagemAgente.leads.contains(f"|{lead_id}|"))
    return _apagar_estas(db, citam)


def _apagar_estas(db: Session, ids) -> int:
    ids = db.execute(ids.distinct().execution_options(sem_filtro_de_ar=True)).scalars().all()
    if ids:
        for tabela, coluna in ((MensagemAgente, MensagemAgente.conversa_id), (ConversaAgente, ConversaAgente.id)):
            db.execute(delete(tabela).where(coluna.in_(ids)).execution_options(sem_filtro_de_ar=True,
                                                                               synchronize_session=False))
    return len(ids)


# ---------------------------------------------------------------- quanto foi usado (cada pergunta para a IA é paga)

def usadas_no_mes(db: Session, ar: int) -> int:
    return db.execute(select(func.coalesce(func.sum(UsoAgente.perguntas), 0))
                      .where(UsoAgente.tenant_id == ar, UsoAgente.dia >= agora().date().replace(day=1))).scalar() or 0


def usadas_hoje(db: Session, usuario: Usuario, ar: int) -> int:
    return db.execute(select(func.coalesce(func.sum(UsoAgente.perguntas), 0))
                      .where(UsoAgente.tenant_id == ar, UsoAgente.usuario_id == usuario.id,
                             UsoAgente.dia == agora().date())).scalar() or 0


def custo_do_mes(db: Session, ar: int) -> float:
    """Em dólares, pelo preço de tabela (estimativa: a conta de verdade é a da Anthropic)."""
    return (db.execute(select(func.coalesce(func.sum(UsoAgente.custo), 0))
                       .where(UsoAgente.tenant_id == ar, UsoAgente.dia >= agora().date().replace(day=1))).scalar()
            or 0) / 1_000_000


def _somar_uso(usuario_id: int, ar: int, uso: agente_ia.Uso) -> None:
    """Num commit só dele: o que foi gasto fica registrado mesmo se a conversa sumiu. Não há duas somas da mesma linha
    ao mesmo tempo: é uma pergunta por vez por pessoa (a trava)."""
    chave = {"tenant_id": ar, "usuario_id": usuario_id, "dia": agora().date()}
    gastou = {"perguntas": 1, "entrada": uso.entrada, "cache_gravada": uso.cache_gravada, "cache_lida": uso.cache_lida,
              "saida": uso.saida, "custo": round(uso.custo)}
    with sessao() as db:
        if not db.execute(update(UsoAgente).filter_by(**chave).values(
                {campo: getattr(UsoAgente, campo) + valor for campo, valor in gastou.items()})).rowcount:
            db.add(UsoAgente(**chave, **gastou))


def _conferir_limites(db: Session, usuario: Usuario, ar: int) -> None:
    por_mes, por_dia = limites(db, ar)
    if usadas_hoje(db, usuario, ar) >= por_dia:
        raise NaoDeu(f"Você já fez as {por_dia} perguntas de hoje. As opções prontas continuam funcionando.", 429)
    if usadas_no_mes(db, ar) >= por_mes:
        raise NaoDeu(f"A marca já fez as {por_mes} perguntas deste mês. As opções prontas continuam funcionando; quem "
                     "aumenta o limite é o administrador da plataforma.", 429)


# ---------------------------------------------------------------- a pergunta

SEM_IA = ("Ainda não consigo responder perguntas escritas: a IA não está ligada neste sistema (quem liga é o administrador "
          "da plataforma). Enquanto isso, use as opções prontas aqui embaixo.")


def perguntar(db: Session, usuario: Usuario, ar: int | None, texto: str, atalho: str = "", conversa_id: int | None = None,
              pagina: str = "", no_lugar_de: int | None = None) -> dict:
    """Guarda a pergunta e devolve {conversa, mensagens}. A opção pronta já volta respondida; a pergunta para a IA volta
    "pensando" e é respondida em segundo plano. `no_lugar_de` = a resposta que deu erro e está sendo tentada de novo."""
    if not ar:
        raise NaoDeu("Entre numa marca pelo Painel master para conversar comigo.", 409)
    arquivo_env.carregar_do_banco(forcar=True)  # no servidor: a chave da IA que acabou de ser salva já vale aqui
    pronta = None
    consultas = agente_ferramentas.Consultas(db, usuario, ar)
    if atalho:
        try:
            pronta = agente_atalhos.responder(consultas, atalho, pagina)
        except agente_ferramentas.ErroDaConsulta as erro:
            raise NaoDeu(str(erro), 409) from None
        texto = agente_atalhos.POR_CODIGO[atalho].texto
    texto = (texto or "").strip()
    if not texto:
        raise NaoDeu("Escreva a sua pergunta.")
    if len(texto) > LETRAS_DA_PERGUNTA:
        raise NaoDeu(f"A pergunta passou de {LETRAS_DA_PERGUNTA} letras. Encurte e tente de novo.")
    if pronta is None and not agente_ia.disponivel():
        pronta = SEM_IA
    db.rollback()  # a opção pronta só lê, como as consultas da IA (agente_ferramentas.executar)
    dono = None
    if pronta is None:
        _conferir_limites(db, usuario, ar)
        db.commit()
        dono = pegar_trava(_trava(usuario.id), SEGUNDOS_PENSANDO)
        if dono is None:
            raise NaoDeu("Ainda estou respondendo à sua pergunta anterior. Espere um instante.", 409)
    try:
        conversa = achar_conversa(db, usuario, ar, conversa_id)
        if conversa is None:
            conversa = ConversaAgente(usuario_id=usuario.id, tenant_id=ar, titulo=" ".join(texto.split())[:120])
            db.add(conversa)
            db.flush()
        elif no_lugar_de:
            _tirar_a_que_falhou(db, conversa, no_lugar_de)
        conversa.atualizado_em = agora()
        pergunta = MensagemAgente(conversa_id=conversa.id, tenant_id=ar, papel="pessoa", texto=texto, situacao="pronta")
        resposta = MensagemAgente(conversa_id=conversa.id, tenant_id=ar, papel="agente", texto=pronta or "",
                                  situacao="pronta" if pronta is not None else "pensando",
                                  leads=_citados(consultas.leads))
        db.add(pergunta)
        db.flush()  # a pergunta primeiro: a ordem da conversa é a do id
        db.add(resposta)
        db.commit()
    except Exception:
        if dono is not None:
            soltar_trava(_trava(usuario.id), dono)
        raise
    if pronta is None:
        em_segundo_plano(_responder, resposta.id, usuario.id, ar, pagina, dono)
    return {"conversa": {"id": conversa.id, "titulo": conversa.titulo},
            "mensagens": [_para_a_tela(pergunta), _para_a_tela(resposta)]}


def _trava(usuario_id: int) -> str:
    return f"agente:{usuario_id}"


def _citados(leads: set[int]) -> str:
    """Os leads que entraram na resposta, no formato que `esquecer_lead` procura."""
    return f"|{'|'.join(str(i) for i in sorted(leads))}|" if leads else ""


def _tirar_a_que_falhou(db: Session, conversa: ConversaAgente, resposta_id: int) -> None:
    """"Tentar de novo": a pergunta e a resposta que deu erro saem, e a mesma pergunta entra no fim da conversa."""
    falhou = db.execute(_da_conversa(conversa).where(MensagemAgente.id == resposta_id,
                                                     MensagemAgente.papel == "agente")).scalars().first()
    if falhou is None or _para_a_tela(falhou)["situacao"] != "erro":
        return
    dela = db.execute(_da_conversa(conversa).where(MensagemAgente.id < falhou.id, MensagemAgente.papel == "pessoa")
                      .order_by(MensagemAgente.id.desc()).limit(1)).scalars().first()
    db.delete(falhou)
    if dela is not None:
        db.delete(dela)


def em_segundo_plano(funcao, *args) -> None:
    """Roda depois que o pedido volta. Os testes trocam por uma chamada comum."""
    threading.Thread(target=funcao, args=args, daemon=True, name=f"agente-{args[0]}").start()


def _responder(resposta_id: int, usuario_id: int, ar: int, pagina: str, dono) -> None:
    """A pergunta com a IA, do começo ao fim, com uma sessão do banco só dela, presa à marca `ar`."""
    uso, leads, situacao = agente_ia.Uso(), set(), "erro"
    db = FabricaSessao()
    try:
        usuario = db.get(Usuario, usuario_id)
        isolamento.ligar(db, usuario, ar if usuario.master else None)
        usar_config_da_ar(db, ar)
        if not autorizacao.pode(usuario, "agente.usar"):
            raise agente_ia.SemResposta("Você não tem mais acesso ao agente. Se precisar, fale com o administrador.")
        consultas = agente_ferramentas.Consultas(db, usuario, ar)
        leads = consultas.leads
        texto = agente_ia.conversar(consultas, _sistema(db, ar), _mensagens(db, consultas, resposta_id, pagina), uso,
                                    lambda consultou: _andamento(resposta_id, consultou, leads))
        situacao = "pronta"
        alertas.funcionou("agente_ia")
    except agente_ia.SemResposta as erro:
        texto = str(erro)
        if erro.motivo:
            log.warning("SDR Core: %s", erro.motivo)
            alertas.falhou("agente_ia", Exception(erro.motivo))
    except Exception:  # noqa: BLE001 - a pessoa precisa de uma resposta, e a trava precisa ser solta
        log.exception("SDR Core: a pergunta %s falhou", resposta_id)
        texto = "Não consegui responder agora. Tente de novo."
    finally:
        db.close()
    try:
        if uso.saida or uso.entrada:
            _somar_uso(usuario_id, ar, uso)
        _guardar(resposta_id, texto, situacao, leads)
    finally:
        soltar_trava(_trava(usuario_id), dono)


def _sistema(db: Session, ar: int) -> list[dict]:
    """As duas camadas que não mudam a cada pergunta, cada uma guardada pela IA (cache): a global serve às marcas todas
    e a da marca só a ela."""
    guardar = {"type": "ephemeral"}
    da_marca = agente_instrucoes.da_marca(db, ar, marca.da_ar(db, ar), ajustes_da_marca(db, ar))
    return [{"type": "text", "text": agente_instrucoes.INSTRUCOES, "cache_control": guardar},
            {"type": "text", "text": da_marca, "cache_control": guardar}]


def _mensagens(db: Session, consultas: agente_ferramentas.Consultas, resposta_id: int, pagina: str) -> list[dict]:
    """O que já foi conversado (só o texto, e só o que teve resposta) e a pergunta de agora, com o contexto dela."""
    resposta = db.get(MensagemAgente, resposta_id)
    if resposta is None:
        raise agente_ia.SemResposta("Esta conversa foi apagada.")
    pergunta, *antes = db.execute(select(MensagemAgente).where(
        MensagemAgente.conversa_id == resposta.conversa_id, MensagemAgente.tenant_id == consultas.ar,
        MensagemAgente.id < resposta_id).order_by(MensagemAgente.id.desc()).limit(2 * LEMBRA + 1)).scalars()
    historico, letras = [], LETRAS_DA_ULTIMA
    for r, p in zip(antes, antes[1:]):  # da mais nova para a mais velha
        if p.papel == "pessoa" and r.papel == "agente" and r.situacao == "pronta" and r.texto:
            historico = [{"role": "user", "content": p.texto[:LETRAS_LEMBRADAS]},
                         {"role": "assistant", "content": r.texto[:letras]}] + historico
            letras = LETRAS_LEMBRADAS
    lead = consultas.achar_lead(agente_atalhos.lead_da_pagina(pagina))
    campanha = consultas.achar_campanha(agente_atalhos.campanha_da_pagina(pagina))
    if lead is not None:
        consultas.leads.add(lead.id)
    contexto = agente_instrucoes.contexto(consultas.usuario, marca.da_ar(db, consultas.ar), agora(),
                                          nome_da_tela(pagina), lead, campanha)
    return historico + [{"role": "user", "content": [
        {"type": "text", "text": f"Contexto do sistema (JSON): {contexto}"}, {"type": "text", "text": pergunta.texto}]}]


def nome_da_tela(pagina: str) -> str:
    """O nome no menu da tela aberta. O endereço em si vem do navegador e não vai para a IA."""
    from .web import MENU_EQUIPE, item_marcado

    marcado = item_marcado(MENU_EQUIPE, (pagina or "")[:200])
    return next((nome for link, nome, _icone in MENU_EQUIPE if link == marcado), "")


def _andamento(resposta_id: int, ferramenta: str, leads: set[int]) -> None:
    """Enquanto a resposta não vem: o que foi consultado (o balão mostra) e os leads que já entraram nela. Se um deles for
    anonimizado nesse meio-tempo, `esquecer_lead` acha a conversa e ela sai inteira."""
    f = agente_ferramentas.POR_NOME.get(ferramenta)
    with sessao() as db:
        db.execute(update(MensagemAgente).where(MensagemAgente.id == resposta_id, MensagemAgente.situacao == "pensando")
                   .values(texto=f"{f.andamento}…" if f else "", leads=_citados(leads)))


def _guardar(resposta_id: int, texto: str, situacao: str, leads: set[int]) -> None:
    """A resposta pronta, ou o erro. Se a conversa foi apagada no meio (pela pessoa, ou porque um lead dela foi
    anonimizado), não há o que guardar e nada falha."""
    with sessao() as db:
        db.execute(update(MensagemAgente).where(MensagemAgente.id == resposta_id)
                   .values(texto=texto, situacao=situacao, leads=_citados(leads)))
