"""O que cada marca aprende com os próprios resultados (pedidos da Maria em 23 e 24/12/2026, "learning engine": "aprendizado
não é alteração automática").

O ciclo: uma vez por dia (`cuidar`, no relógio) e sem IA, as contas observam e comparam o que saiu com o que voltou
(app/aprendizado_contas.py); o padrão é registrado com os números e a confiança; uma pessoa com `inteligencia.aprovar`
valida na tela Inteligência; o aprovado passa a valer no SDR Core da marca (`para_a_ia`), nas conversas e na Nova campanha;
as contas medem o que ele trouxe desde então; e o que os números desmentem sai de uso. Nada muda sozinho, o recusado não
volta a ser pedido, e nada disso muda a personalidade, as regras nem a segurança do agente.

São quatro níveis. Quando um contradiz o outro, vale o mais específico:
1. o lead (app/memoria.py): o que ele contou e prefere;
2. a campanha (`aprendizado_contas.da_campanha`): o que só ela mostrou. É informação e não vira regra;
3. a marca: o que alguém dela aprovou, com os números dela;
4. o sistema (`recomendacoes`): o que o Admin Master recomenda a todas, a partir do que aprendeu uma marca que deixa
   aproveitar. Vai só uma frase escrita pelo próprio sistema (`aprendizado_contas.geral`), sem números e sem dizer de onde
   veio, e cada marca decide se usa.
"""
from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import aprendizado_contas, util
from .agente_ferramentas import sem_vazios
from .banco import agora, config_propria_da_ar, gravar_config, ler_config_json, sessao, usar_config_da_ar
from .modelos import Aprendizado, ConfiguracaoAR, Lead, Tenant, Usuario

registro = logging.getLogger(__name__)

APROVADOS_NA_IA = 12  # quantos o agente segue, do mais novo para o mais velho
# a tela de cada tipo de campanha, onde o aprovado aparece como lembrete (_aprendeu.html)
NA_TELA = {"parceiros": "na Nova campanha", "empresas_novas": "em Empresas novas", "renovacao": "em Renovação"}
INDICIOS_NA_TELA = 3
RESUMO = "resumo"     # a linha com as contas do dia (funil, toques, objeções, o que falta): não é um aprendizado
NOVO, APROVADO, RECUSADO = "novo", "aprovado", "recusado"
DAS_CONVERSAS = ("objecao", "equipe", "retomada")
JUNTOS = ("toque", "recusa", "segmento")                 # nestes, mais de um pode valer ao mesmo tempo
PERGUNTA = "pergunta|parceiros"                          # a escolha da pergunta final, de um teste A/B ou das campanhas
DE_TESTE = ("ab", "texto")                               # o que saiu de um teste A/B, que sorteia as empresas
DA_MENSAGEM_DA_IA = "equipe|sugestao|"                   # usar ou não a mensagem que a IA sugere: é só para a equipe
NAS_OPCOES = ("canal", "segmento", "tom", "cadencia")    # os que marcam uma opção da Nova campanha
UNIDADES = {"objecao": "conversas", "equipe": "conversas", "retomada": "conversas", "recusa": "respostas",
            "notas": "notas"}                            # o que cada caso é; nos outros, empresas
NO_QUE_DEU = {"recusa": "este foi recusa em"}            # o que a taxa conta; nos outros, o que deu certo
GUARDADOS = ("na_aprovacao", "depois", "mesmo_assim")    # o que a conta do dia não apaga
OFERTAS = "aprendizados_gerais"                          # da plataforma: [{chave, ar, por, em}]
COMPARTILHAR = "aprendizado_compartilhar"                # da marca: "1" = deixa o sistema aproveitar o que ela aprendeu
SEM_CONFERIR = timedelta(days=30)                        # a recomendação que ninguém confirma há mais tempo cai
NAO_MOSTRAM = "Hoje os números não mostram mais essa diferença."
CONTRARIO = "Hoje os números mostram o contrário."
SO_NO_TESTE = "Ganhou o teste, mas no conjunto das campanhas da marca ela trouxe menos resposta."
UM_INDICIO = "Ainda é um indício: pode ser sorte."
VEREDITOS = {"confirmou": "Os números confirmam.", "nao_confirmou": "Os números não confirmam.",
             "igual": "Ainda não dá para dizer que ajudou."}
DA_RECUSA = {"confirmou": "Ele continua sendo o que mais faz recusar.",
             "nao_confirmou": "Agora ele faz recusar menos que os outros.",
             "igual": "Já não dá para dizer que ele faz recusar mais que os outros."}


# ---------------------------------------------------------------- guardar

def _uma_por_vez(db, ar: int) -> None:
    """As contas do dia e as decisões da marca esperam uma pela outra até o commit. Juntas, duas pessoas deixavam valendo
    duas escolhas opostas, e a conta apagava o que alguém tinha acabado de aprovar. No SQLite não faz nada: lá só um grava
    por vez."""
    db.execute(select(Tenant.id).where(Tenant.id == ar).with_for_update(key_share=True))


def _as_linhas(db, ar: int) -> tuple[dict[str, Aprendizado], Aprendizado | None]:
    """Os aprendizados da marca, pela chave e como estão no banco agora, e a linha das contas do dia."""
    linhas = {a.chave: a for a in db.execute(select(Aprendizado).where(Aprendizado.tenant_id == ar)
                                             .execution_options(populate_existing=True)).scalars()}
    return linhas, linhas.pop(RESUMO, None)


def recalcular(db, ar: int) -> list[str]:
    """As contas da marca `ar`: registra o que apareceu, atualiza os números do aprovado, tira de uso o que eles desmentem e
    apaga o que deixou de aparecer. Devolve as partes que falharam: o que era delas fica como estava."""
    momento = agora()
    linhas, do_dia = _as_linhas(db, ar)
    contas, resumo, feitos = aprendizado_contas.fazer(db, ar, {
        a.chave: (a.decidido_em, _ler(a.numeros).get("na_aprovacao", {})) for a in linhas.values()
        if a.status == APROVADO and a.decidido_em}, _ler(do_dia.numeros) if do_dia else {})
    _uma_por_vez(db, ar)
    linhas, do_dia = _as_linhas(db, ar)  # as contas demoram: alguém pode ter decidido enquanto isso
    no_total = {k: x for k, x in contas.achados.items() if x["firme"] or x["confianca"] >= aprendizado_contas.INDICIO}
    aparecem = _um_de_cada_escolha(no_total, linhas)
    for chave in aparecem.keys() - linhas.keys():
        linhas[chave] = Aprendizado(tenant_id=ar, chave=chave, status=NOVO, criado_em=momento)
        db.add(linhas[chave])
    for chave, a in linhas.items():
        if a.status == NOVO and chave not in aparecem:
            if a.tipo in feitos:
                db.delete(a)
            continue
        numeros, mede = _ler(a.numeros), aprendizado_contas.como_se_mede(chave)
        if achado := contas.achados.get(chave) or contas.conferidos.get(chave):
            a.tipo, a.texto, a.campanha_id = achado["tipo"], achado["texto"], achado["campanha_id"]
            a.confianca, a.firme, a.atualizado_em = achado["confianca"], achado["firme"], momento
            numeros = {**achado["numeros"], **{k: numeros[k] for k in GUARDADOS if k in numeros}}
        if chave in aparecem:
            a.titulo, a.sugestao, a.do_sistema = aparecem[chave]["titulo"], aparecem[chave]["sugestao"], False
        if chave in contas.depois:
            numeros["depois"] = {**contas.depois[chave], "no_total": mede in no_total}
        a.numeros = _json(numeros)
        if a.status == APROVADO:
            a.vale = bool(numeros.get("mesmo_assim")) or not _contra(chave, numeros, contas.desmentidos) and (
                a.vale or chave in aparecem)
    if do_dia is None:
        do_dia = Aprendizado(tenant_id=ar, chave=RESUMO, tipo=RESUMO, status=RESUMO, criado_em=momento)
        db.add(do_dia)
    do_dia.numeros, do_dia.vale, do_dia.atualizado_em = _json(resumo), not resumo["falhas"], momento
    return resumo["falhas"]


def _contra(chave: str, numeros: dict, desmentidos) -> bool:
    """Os números da marca dizem o contrário do aprovado: no total dos 180 dias ou, se no total ele já não se destaca, desde a
    aprovação. Um período ruim sozinho não tira de uso o que no total continua na frente."""
    depois = numeros.get("depois") or {}
    return bool({chave, aprendizado_contas.como_se_mede(chave)} & set(desmentidos)) or (
        depois.get("veredito") == "nao_confirmou" and not depois.get("no_total"))


def _um_de_cada_escolha(aparecem: dict, linhas: dict) -> dict:
    """A mesma pergunta final (ou o mesmo texto do 1º contato) pode ganhar em mais de um teste, e a pergunta também na
    comparação entre as campanhas: fica um cartão só, o mais certo (com preferência para o do teste, que sorteia). A que
    alguém já decidiu não volta, a não ser que um teste terminado depois da decisão mostre outra vez."""
    def escolha(chave: str) -> tuple | None:
        comparacao = _comparacao(chave)
        return (comparacao, _codigo(chave)) if comparacao == PERGUNTA or chave.startswith("texto|") else None

    decididas = [a for a in linhas.values() if a.status in (APROVADO, RECUSADO)]
    fora, novas = set(), {}
    for chave, x in aparecem.items():
        dela, terminou = escolha(chave), x["numeros"].get("terminou", "")
        if dela is None or chave in linhas and linhas[chave].status != NOVO:
            continue
        if any(dela == escolha(a.chave) and (a.status == APROVADO and a.vale or terminou <= a.decidido_em.isoformat())
               for a in decididas):
            fora.add(chave)
        else:
            novas.setdefault(dela, []).append(chave)
    for chaves in novas.values():
        fora |= set(chaves) - {max(chaves, key=lambda k: (aparecem[k]["firme"], k.split("|")[0] in DE_TESTE,
                                                          aparecem[k]["confianca"]))}
    return {k: x for k, x in aparecem.items() if k not in fora}


def _json(valor) -> str:
    return json.dumps(valor, ensure_ascii=False)


def _ler(texto: str | None) -> dict:
    try:
        valor = json.loads(texto or "{}")
    except ValueError:
        return {}
    return valor if isinstance(valor, dict) else {}


def cuidar() -> int:
    """Uma vez por dia, cada marca (fora as suspensas). O que falhar numa não para as outras, tenta de novo na próxima hora e
    chega ao aviso da rotina."""
    hoje, falhas = agora().date(), []
    with sessao() as db:
        conferir_recomendacoes(db)
        do_dia = set(db.execute(select(Aprendizado.tenant_id).where(
            Aprendizado.chave == RESUMO, Aprendizado.vale.is_(True),
            Aprendizado.atualizado_em >= datetime(hoje.year, hoje.month, hoje.day))).scalars())
        marcas = [ar for ar in db.execute(select(Tenant.id).where(Tenant.situacao != "suspensa").order_by(Tenant.id)).scalars()
                  if ar not in do_dia]
    for ar in marcas:
        try:
            with sessao() as db:
                usar_config_da_ar(db, ar)
                falhas += [f"marca {ar}: {parte}" for parte in recalcular(db, ar)]
        except Exception:  # noqa: BLE001
            registro.exception("Aprendizados da marca %s", ar)
            falhas.append(f"marca {ar}")
    if falhas:
        raise RuntimeError(f"aprendizados que não saíram: {'; '.join(falhas)}")
    return len(marcas)


# ---------------------------------------------------------------- mostrar e decidir

def _da_marca(ar: int, *status):
    return select(Aprendizado).where(Aprendizado.tenant_id == ar, Aprendizado.status.in_(status or (NOVO, APROVADO, RECUSADO)))


def _resumo(db, ar: int) -> tuple[dict, datetime | None]:
    linha = db.execute(select(Aprendizado.numeros, Aprendizado.atualizado_em).where(
        Aprendizado.tenant_id == ar, Aprendizado.chave == RESUMO)).first()
    return (_ler(linha.numeros), linha.atualizado_em) if linha else ({}, None)


def para_a_tela(db, ar: int) -> dict:
    """Os aprendizados da marca, por situação, o que o sistema recomenda e as contas do dia."""
    linhas = db.execute(_da_marca(ar).order_by(Aprendizado.confianca.desc(), Aprendizado.id)).scalars().all()
    contas, em = _resumo(db, ar)
    desmentidos = contas.get("desmentidos", [])
    pessoas = {i: util.primeiro_nome(n) for i, n in db.execute(select(Usuario.id, Usuario.nome).where(
        Usuario.id.in_({a.decidido_por_id for a in linhas if a.decidido_por_id})))} if linhas else {}
    grupos = {"novos": [], "indicios": [], "aprovados": [], "recusados": []}
    for a in linhas:
        n = _ler(a.numeros)
        grupos["aprovados" if a.status == APROVADO else "recusados" if a.status == RECUSADO
               else "novos" if a.firme else "indicios"].append({
            "id": a.id, "chave": a.chave, "tipo": a.tipo, "titulo": a.titulo, "texto": a.texto, "sugestao": a.sugestao, "firme": a.firme,
            "confianca": a.confianca, "vale": a.vale, "campanha_id": a.campanha_id, "alerta": n.get("alerta", ""),
            "casos": n.get("casos", 0), "unidade": UNIDADES.get(a.tipo, "empresas"),
            "taxa": f"{NO_QUE_DEU.get(a.tipo, 'esta opção deu certo em')} {taxa}"
            if (taxa := n.get("a", {}).get("taxa", "")) else "",
            "conferido": a.atualizado_em, "por": pessoas.get(a.decidido_por_id, ""), "em": a.decidido_em,
            "funil": [x for x in (n.get("a"), n.get("b")) if x and "interessadas" in x],
            "medida": _medida(n.get("depois") or {}, a.tipo), "do_sistema": a.do_sistema, "sumiu": _sumiu(a),
            "ressalva": _ressalva(a, desmentidos), "aviso": _aviso(a, desmentidos), "versao": n.get("versao")})
    return {**grupos, "indicios": grupos["indicios"][:INDICIOS_NA_TELA], "recomendacoes": recomendacoes(db, ar),
            "contas": contas or None, "em": em, "na_ia": APROVADOS_NA_IA,
            "compartilha": config_propria_da_ar(db, ar, COMPARTILHAR) == "1"}


def _sumiu(a: Aprendizado) -> bool:
    """Já decidido, e os números de hoje não mostram mais a diferença (nem o contrário dela)."""
    return a.status != NOVO and not a.do_sistema and a.tipo != "notas" and a.confianca < aprendizado_contas.INDICIO


def _hoje_e_o_contrario(a: Aprendizado, desmentidos) -> bool:
    """Do aprovado conta também o que veio desde a aprovação; do que espera decisão ou foi recusado, só o total."""
    return _contra(a.chave, _ler(a.numeros) if a.status == APROVADO else {}, desmentidos)


def _ressalva(a: Aprendizado, desmentidos) -> str:
    """O que vai junto do que os números de hoje não confirmam, com as mesmas palavras para a tela, a Nova campanha e o
    agente."""
    if _hoje_e_o_contrario(a, desmentidos):
        return SO_NO_TESTE if a.tipo == "ab" else CONTRARIO
    if a.status != APROVADO or a.firme or a.do_sistema or a.tipo == "notas":
        return ""
    return NAO_MOSTRAM if _sumiu(a) else UM_INDICIO


def _aviso(a: Aprendizado, desmentidos) -> str:
    """A linha de alerta do cartão: o que os números de hoje dizem e, do aprovado, se ele continua valendo."""
    contra = _hoje_e_o_contrario(a, desmentidos)
    if a.status != APROVADO:
        return _ressalva(a, desmentidos)
    if a.vale:
        return f"{_ressalva(a, desmentidos)} Continua valendo até alguém parar de usar." if contra or _sumiu(a) else ""
    if contra:
        porque = "Os números de hoje mostram o contrário"
    elif not a.do_sistema:
        porque = "Os números já mostraram o contrário, e hoje não mostram diferença"
    else:
        porque = "O sistema parou de recomendar, e " + (
            "os números desta marca ainda não mostram diferença" if a.texto else "esta marca ainda não tem números próprios")
    return f"{porque}: saiu de uso."


def decidir(db, usuario: Usuario, ar: int, aprendizado_id: int, situacao: str) -> tuple[Aprendizado, str] | None:
    """Aprovar, recusar ou voltar atrás. Aprovar outra opção da mesma comparação troca a que valia, e o nome dela volta
    junto. None = não é um aprendizado desta marca."""
    _uma_por_vez(db, ar)
    a = db.execute(_da_marca(ar).where(Aprendizado.id == aprendizado_id)).scalars().first()
    if a is None or situacao not in (APROVADO, RECUSADO):
        return None
    trocado, numeros = "", {k: v for k, v in _ler(a.numeros).items() if k != "mesmo_assim"}
    da_mesma = [x for x in db.execute(_da_marca(ar, APROVADO).where(Aprendizado.id != a.id)).scalars().all()
                if _comparacao(x.chave) == _comparacao(a.chave)]
    if situacao == APROVADO:
        if a.status == APROVADO and a.vale:
            return a, ""  # clicou duas vezes: a conta "desde a aprovação" não recomeça
        numeros.pop("depois", None)
        numeros["na_aprovacao"] = {k: numeros[k] for k in ("a", "b") if k in numeros}
        if a.status == APROVADO or _contra(a.chave, {}, _resumo(db, ar)[0].get("desmentidos", [])) or a.do_sistema and (
                a.chave not in {o["chave"] for o in ler_config_json(db, OFERTAS, [])}):
            numeros["mesmo_assim"] = True  # tinha saído de uso, e a tela disse por quê: só sai de novo se alguém tirar
        a.vale = True
        for outro in da_mesma if a.tipo not in JUNTOS else ():
            if _codigo(outro.chave) == _codigo(a.chave) or outro.chave.rsplit("|", 1)[0] == a.chave.rsplit("|", 1)[0]:
                db.delete(outro)  # a mesma escolha, ou a mesma conta: se os números voltarem para ele, aparece de novo
            else:  # saiu de outra conta (outro teste), que não muda mais e pediria a decisão de novo amanhã
                outro.status, outro.decidido_por_id, outro.decidido_em = RECUSADO, usuario.id, agora()
            trocado = outro.titulo if outro.titulo != a.titulo else trocado
    else:
        for outro in da_mesma:  # a mesma pergunta, aprovada por outro teste: também não vale mais
            if _codigo(outro.chave) == _codigo(a.chave):
                outro.status, outro.decidido_por_id, outro.decidido_em = RECUSADO, usuario.id, agora()
    a.numeros = _json(numeros)
    a.status, a.decidido_por_id, a.decidido_em = situacao, usuario.id, agora()
    return a, trocado


def _codigo(chave: str) -> str:
    return chave.rsplit("|", 1)[1]


def _comparacao(chave: str) -> str:
    """O que o aprendizado escolhe: dois da mesma comparação não valem juntos."""
    if chave.startswith("ab|"):
        return PERGUNTA
    if chave.startswith("texto|"):  # um texto do 1º contato por tipo de campanha, seja qual for o teste em que ele ganhou
        return chave.rsplit("|", 2)[0]
    if chave.startswith("notas|"):  # respostas mais curtas ou mais completas; as outras notas não se contradizem
        return "notas|tamanho" if _codigo(chave) in ("longa", "curta") else chave
    return re.sub(r"^periodo\|", "hora|", chave.rsplit("|", 1)[0])  # à tarde ou das 9h às 11h: é um horário só


def esperando(db, ar: int | None) -> int:
    """Quantos esperam a decisão de alguém (a linha do Dashboard). O indício não chama ninguém."""
    return db.execute(select(func.count()).select_from(_da_marca(ar, NOVO).where(
        Aprendizado.firme.is_(True)).subquery())).scalar() + len(recomendacoes(db, ar)) if ar else 0


def efeito(chave: str) -> str:
    """O que passa a acontecer com o aprovado (o aviso depois do clique)."""
    tipo, escopo = chave.split("|")[:2]
    if tipo == "notas":
        return "O agente do balão passa a responder assim."
    if chave.startswith(DA_MENSAGEM_DA_IA):  # a IA não lê (para_as_conversas): é sobre usar ou não a mensagem dela
        return "Aparece em Oportunidades, para a equipe."
    if tipo in DAS_CONVERSAS:
        return "Aparece em Oportunidades, e a IA usa ao sugerir a próxima mensagem."
    return f"O agente do balão passa a sugerir, e aparece {NA_TELA['parceiros' if tipo == 'ab' else escopo]}." + {
        "hora": " O horário de envio da marca não muda sozinho: ele fica em Configurações.",
        "periodo": " O horário de envio da marca não muda sozinho: ele fica em Configurações.",
        "toque": " O texto e a cadência não mudam sozinhos.", "recusa": " O texto e a cadência não mudam sozinhos.",
        "texto": " O texto não muda sozinho: em Mensagens de venda, deixe só essa versão." if escopo == "empresas_novas"
        else " A Nova campanha passa a vir com essa versão no 1º contato dos textos prontos.",
    }.get(tipo, "")


# ---------------------------------------------------------------- o que o sistema recomenda a todas as marcas

def recomendacoes(db, ar: int) -> list[dict]:
    """O que o Admin Master recomenda e a marca ainda não decidiu. Fica de fora o que compete com uma escolha que ela
    aprovou e está em uso, o que ela mesma acabou de descobrir e o que os números dela desmentem."""
    ofertas = ler_config_json(db, OFERTAS, [])
    if not ofertas:
        return []
    dela = db.execute(_da_marca(ar).with_only_columns(
        Aprendizado.chave, Aprendizado.tipo, Aprendizado.status, Aprendizado.firme, Aprendizado.vale)).all()
    fora = {aprendizado_contas.como_se_mede(x.chave) for x in dela if x.status != NOVO or x.firme} | set(
        _resumo(db, ar)[0].get("desmentidos", []))
    escolhidas = {_comparacao(x.chave) for x in dela if x.status == APROVADO and x.vale and x.tipo not in JUNTOS}
    return [{"chave": o["chave"], **g} for o in ofertas
            if o["chave"] not in fora and _comparacao(o["chave"]) not in escolhidas and (g := _geral(o["chave"]))]


def _geral(chave: str) -> dict | None:
    g = aprendizado_contas.geral(chave)
    return {**g, "frase": f"{g['onde']}: {g['sugestao'][0].lower()}{g['sugestao'][1:]}"} if g else None


def decidir_recomendacao(db, usuario: Usuario, ar: int, chave: str, sim: bool) -> tuple[Aprendizado, str] | None:
    """"Usar nesta marca" ou "Não usar": a decisão fica guardada como uma da própria marca, e dá para voltar atrás."""
    _uma_por_vez(db, ar)
    dela, situacao = select(Aprendizado).where(Aprendizado.tenant_id == ar, Aprendizado.chave == chave), \
        APROVADO if sim else RECUSADO
    a = db.execute(dela).scalars().first()
    if a is not None and a.status == situacao:
        return a, ""  # clicou duas vezes
    r = next((r for r in recomendacoes(db, ar) if r["chave"] == chave), None)
    if r is None:
        return None
    if a is None:
        a = Aprendizado(tenant_id=ar, chave=chave, tipo=r["tipo"], titulo=r["frase"][:200], sugestao=r["frase"], do_sistema=True)
        try:
            with db.begin_nested():
                db.add(a)
        except IntegrityError:  # duas pessoas decidiram na mesma hora: vale a última
            a = db.execute(dela).scalars().first()
    return decidir(db, usuario, ar, a.id, situacao)


def que_compartilham(db) -> list[int]:
    """As marcas ativas que deixam o sistema aproveitar o que elas aprenderam."""
    return db.execute(select(ConfiguracaoAR.tenant_id).join(Tenant, Tenant.id == ConfiguracaoAR.tenant_id).where(
        ConfiguracaoAR.chave == COMPARTILHAR, ConfiguracaoAR.valor == "1", Tenant.situacao != "suspensa")
        .execution_options(sem_filtro_de_ar=True)).scalars().all()


def _que_sustentam(db) -> dict[str, dict[int, int]]:
    """Chave → marca → confiança: o aprovado, com números próprios, das marcas que deixam aproveitar. É a única leitura
    deste módulo que passa de uma marca para outra: só a do Painel master e a do relógio."""
    sustentam: dict[str, dict[int, int]] = defaultdict(dict)
    for x in db.execute(select(Aprendizado.chave, Aprendizado.tenant_id, Aprendizado.confianca).where(
            Aprendizado.status == APROVADO, Aprendizado.vale.is_(True), Aprendizado.do_sistema.is_(False),
            Aprendizado.confianca >= aprendizado_contas.INDICIO, Aprendizado.atualizado_em >= agora() - SEM_CONFERIR,
            Aprendizado.tenant_id.in_(que_compartilham(db))).execution_options(sem_filtro_de_ar=True)):
        sustentam[x.chave][x.tenant_id] = x.confianca
    return sustentam


def para_o_painel_master(db) -> list[dict]:
    """O que pode ser recomendado a todas as marcas (o firme, aprovado numa que deixa aproveitar) e o que já é."""
    ofertas = {o["chave"] for o in ler_config_json(db, OFERTAS, [])}
    podem = {chave: max(marcas.values()) for chave, marcas in _que_sustentam(db).items()
             if max(marcas.values()) >= aprendizado_contas.FIRME}
    usam = dict(db.execute(select(Aprendizado.chave, func.count()).where(
        Aprendizado.status == APROVADO, Aprendizado.vale.is_(True), Aprendizado.chave.in_(ofertas | podem.keys()))
        .group_by(Aprendizado.chave).execution_options(sem_filtro_de_ar=True)).all())
    return [{"chave": chave, **g, "recomendada": chave in ofertas, "confianca": podem.get(chave, 0), "usam": usam.get(chave, 0)}
            for chave in sorted(ofertas | podem.keys(), key=lambda c: (c not in ofertas, c)) if (g := _geral(chave))]


def recomendar(db, usuario: Usuario, chave: str, sim: bool) -> tuple[str, str] | None:
    """O Admin Master passa a recomendar (ou deixa de recomendar) a todas as marcas. Devolve a frase (vazia = já estava
    assim) e a que saiu para ela entrar: duas opções da mesma escolha diriam o contrário uma da outra. None = não pode."""
    ofertas = ler_config_json(db, OFERTAS, [])
    if sim == any(o["chave"] == chave for o in ofertas):
        return "", ""  # clicou duas vezes, ou foi em outra aba
    achado = next((x for x in para_o_painel_master(db) if x["chave"] == chave), None)
    if achado is None:
        return None
    if not sim:
        gravar_config(db, OFERTAS, [o for o in ofertas if o["chave"] != chave])
        return achado["frase"], ""
    marcas, opostas = _que_sustentam(db)[chave], [o for o in ofertas if _comparacao(o["chave"]) == _comparacao(chave)]
    gravar_config(db, OFERTAS, [*(o for o in ofertas if o not in opostas), {
        "chave": chave, "ar": max(marcas, key=marcas.get), "por": usuario.id, "em": agora().isoformat()}])
    conferir_recomendacoes(db)
    return achado["frase"], next((g["frase"] for o in opostas if (g := _geral(o["chave"]))), "")


def conferir_recomendacoes(db) -> None:
    """A recomendação dura enquanto alguma marca que deixa aproveitar a sustenta com números. Quando ela cai, as marcas que a
    usam sem números próprios param de usar, a não ser que alguém delas decida manter. Quando ela volta, elas voltam a usar, a
    não ser que os números delas digam o contrário."""
    ofertas = ler_config_json(db, OFERTAS, [])
    ficam = []
    if ofertas:
        sustentam = _que_sustentam(db)
        ficam = [o for o in ofertas if sustentam.get(o["chave"])]
        if len(ficam) < len(ofertas):
            gravar_config(db, OFERTAS, ficam)
    valem, desmentidos = {o["chave"] for o in ficam}, {ar: _ler(numeros).get("desmentidos", []) for ar, numeros in db.execute(
        select(Aprendizado.tenant_id, Aprendizado.numeros).where(Aprendizado.chave == RESUMO)
        .execution_options(sem_filtro_de_ar=True))}
    for a in db.execute(select(Aprendizado).where(Aprendizado.do_sistema.is_(True), Aprendizado.status == APROVADO)
                        .execution_options(sem_filtro_de_ar=True)).scalars():
        numeros = _ler(a.numeros)
        a.vale = bool(numeros.get("mesmo_assim")) or a.chave in valem and not _contra(
            a.chave, numeros, desmentidos.get(a.tenant_id, []))


# ---------------------------------------------------------------- usar

def _em_uso(db, ar: int) -> list[Aprendizado]:
    """Do aprovado mais novo para o mais velho."""
    return db.execute(_da_marca(ar, APROVADO).where(Aprendizado.vale.is_(True)).order_by(
        Aprendizado.decidido_em.desc(), Aprendizado.id.desc())).scalars().all()


def para_a_ia(db, ar: int) -> tuple[list[str], list[str]]:
    """O que o SDR Core da marca segue: o que ela aprovou, com os números que o sustentam, e as recomendações do sistema que
    ela aceitou, que não têm número nenhum."""
    dela, do_sistema, desmentidos = [], [], _resumo(db, ar)[0].get("desmentidos", [])
    for a in [a for a in _em_uso(db, ar) if not a.chave.startswith(DA_MENSAGEM_DA_IA)][:APROVADOS_NA_IA]:
        if a.do_sistema:
            do_sistema.append(" ".join(x for x in (a.titulo, _ressalva(a, desmentidos)) if x))
        elif a.tipo == "notas":
            dela.append(aprendizado_contas.DAS_NOTAS[_codigo(a.chave)][2])
        else:
            dela.append(" ".join(x for x in (
                a.sugestao, a.texto, _ler(a.numeros).get("alerta", ""), _ressalva(a, desmentidos),
                f"Confiança de {a.confianca}%." if a.confianca else "",
                f"Números de {util.so_data_br(a.atualizado_em)}.") if x))
    return dela, do_sistema


def para_as_conversas(db, ar: int | None, da_ia: bool = False) -> list[str]:
    """O que foi aprovado sobre responder aos leads, e o que os números de hoje dizem se não confirmam: a tela Oportunidades e
    (`da_ia`) a IA que sugere a próxima mensagem."""
    if not ar:
        return []
    desmentidos = _resumo(db, ar)[0].get("desmentidos", [])
    return [" ".join(x for x in (a.sugestao, _ressalva(a, desmentidos)) if x) for a in _em_uso(db, ar)
            if a.tipo in DAS_CONVERSAS and not (da_ia and a.chave.startswith(DA_MENSAGEM_DA_IA))]


def para_a_campanha(db, ar: int | None, tipo_da_campanha: str = "parceiros") -> dict:
    """Na tela de cada tipo de campanha (NA_TELA), o que foi aprovado sobre ele. Na Nova campanha da IA SDR, também as opções
    que ele marca (tipo → códigos) e a pergunta final. `texto` = o 1º contato que ganhou um teste ({"angulo", "versao"})."""
    avisos, selos, pergunta, texto = [], {tipo: set() for tipo in NAS_OPCOES}, "", {}
    desmentidos = _resumo(db, ar)[0].get("desmentidos", []) if ar else []
    for a in _em_uso(db, ar) if ar else ():
        tipo, *escopo, codigo = a.chave.split("|")
        if tipo in (*DAS_CONVERSAS, "notas") or ("parceiros" if tipo == "ab" else escopo[0]) != tipo_da_campanha:
            continue
        avisos.append({"sugestao": a.sugestao, "texto": a.texto, "do_sistema": a.do_sistema,
                       "ressalva": _ressalva(a, desmentidos)})
        if tipo in NAS_OPCOES:
            selos[tipo].add(codigo)
        elif tipo in ("ab", "pergunta"):
            pergunta = pergunta or _ler(a.numeros).get("pergunta") or aprendizado_contas.pergunta_do_codigo(codigo)
        elif tipo == "texto":
            texto = texto or {k: v for k, v in _ler(a.numeros).items() if k in ("angulo", "versao")}
    return {"avisos": avisos, "selos": selos, "pergunta": pergunta, "texto": texto}


def _confianca(a: dict) -> str:
    """Como o pedido mostra: a confiança, quantos casos, a taxa do melhor lado e quando os números confirmaram."""
    if not a["confianca"]:
        return ""
    return ", ".join(x for x in (
        f"{a['confianca']}%", f"{a['casos']} {a['unidade']}" + (" comparadas" if a["taxa"] else ""), a["taxa"],
        f"conferido em {util.so_data_br(a['conferido'])}", "" if a["firme"] else "indício: pode ser sorte") if x)


def para_a_consulta(db, ar: int) -> dict:
    """Para o SDR Core responder o que está dando resultado na marca: as contas do dia e o que espera aprovação."""
    tudo = para_a_tela(db, ar)
    contas = tudo["contas"] or {}

    def do_grupo(nome: str) -> list[dict]:
        return [a for a in tudo[nome] if not a["chave"].startswith(DA_MENSAGEM_DA_IA)]

    def linha(a: dict) -> dict:
        return sem_vazios({"titulo": a["titulo"], "numeros": a["texto"],
                           "atencao": " ".join(x for x in (a["alerta"], a["ressalva"]) if x), "sugestao": a["sugestao"],
                           "confianca": _confianca(a)})

    def funil(f: dict) -> dict:
        etapas = (("responderam", "responderam"), ("com_interesse", "interessadas"), ("qualificadas", "qualificadas"),
                  ("fecharam", "fecharam")) if f["tipo"] != "renovacao" else (("responderam", "responderam"),
                                                                              ("renovaram", "fecharam"))
        return {"campanhas": f["campanhas"], "empresas_abordadas": f["empresas"],
                **{nome: f"{f[campo][0]} ({f[campo][1]})" for nome, campo in etapas},
                **sem_vazios({"responderam_sem_resultado_anotado": f["sem_anotar"]})}

    return sem_vazios({
        "conferido_em": util.so_data_br(tudo["em"]) if tudo["em"] else "",
        "nao_deu_para_conferir_hoje": contas.get("falhas", []),
        "esperando_aprovacao": [linha(a) for a in do_grupo("novos")[:6]],
        "indicios_que_podem_ser_sorte": [linha(a) for a in do_grupo("indicios")],
        "aprovados_em_uso": [sem_vazios({
            "titulo": a["titulo"], "confianca": _confianca(a), "atencao": a["ressalva"], "desde_a_aprovacao": a["medida"],
            "origem": "" if not a["do_sistema"] else "recomendação geral do sistema, " + (
                "ainda não confirmada pelos números desta marca" if a["texto"] else "sem números desta marca")})
            for a in do_grupo("aprovados") if a["vale"]][:APROVADOS_NA_IA],
        "recomendacoes_do_sistema_esperando_decisao": [r["frase"] for r in tudo["recomendacoes"]],
        "ainda_sem_dados_para_comparar": [f"{i['assunto']}: {i['falta']}" for i in contas.get("andamento", [])[:5]],
        "objecoes_mais_comuns": contas.get("objecoes", [])[:5], "o_que_os_leads_mais_querem": contas.get("intencoes", [])[:5],
        "funil_das_campanhas": [funil(f) for f in contas.get("funil", [])],
        "em_que_contato_respondem": [sem_vazios({"campanhas": t["campanhas"], "resumo": t["frase"], "contatos": [
            f"{c['n']}º contato: {c['boas']} de {c['empresas']} responderam ({c['taxa']}), {c['recusas']} recusaram"
            for c in t["contatos"][:6]]}) for t in contas.get("tentativas", [])],
        "quando_respondem": [
            f"{q['campanhas']}: metade das {q['respostas']} respostas chega em até {q['metade_em']} depois da mensagem; o horário "
            f"em que mais respondem é {q['faixa']} ({q['da_faixa']})" for q in contas.get("quando", [])],
        "pelo_tamanho_da_empresa": [{"campanhas": p["campanhas"], "responderam": [
            f"{g['nome']}: {g['boas']} de {g['empresas']} ({g['taxa']})" for g in p["linhas"]]} for p in contas.get("portes", [])],
        "produtos_mais_citados": [f"{p['nome']}: {p['vezes']} conversas, {p.get('qualificadas', 0)} qualificadas, "
                                  f"{p.get('fecharam', 0)} fecharam" for p in contas.get("produtos", [])],
        "atendimento_da_equipe": _atendimento(contas.get("equipe") or {}),
        "tela": "/inteligencia"})


def _atendimento(eq: dict) -> dict:
    def de(campo: str) -> str:
        if not eq.get(campo):
            return ""
        boas, vezes, qualificados, fecharam = eq[campo]
        return f"{boas} de {vezes}" + (f" (qualificados: {qualificados}; fecharam: {fecharam})" if qualificados else "")

    return sem_vazios({
        "metade_recebe_a_primeira_resposta_em_ate": eq.get("metade_em", ""),
        "esperaram_mais_de_1_dia": f"{eq['mais_de_um_dia']} de {eq['atendidas'] + eq['esperando']}" if eq.get("atendidas") else "",
        "ainda_sem_resposta_ha_mais_de_1_dia": eq.get("esperando", 0),
        "a_conversa_continuou_depois_da_primeira_resposta": f"{eq['seguiram']} de {eq['respostas']}" if eq.get("respostas") else "",
        "conversas_paradas_que_voltaram": f"{eq['voltaram']} de {eq['retomadas']}" if eq.get("retomadas") else "",
        "responderam_a_mensagem_que_a_ia_sugeriu": de("com_a_da_ia"), "responderam_a_outra_mensagem": de("com_outra")})


def _medida(d: dict, tipo: str = "") -> str:
    """O que o aprovado trouxe desde a aprovação."""
    if "notas" in d:
        return f"o motivo foi marcado em {d['marcadas']} de {d['notas']} {'nota' if d['notas'] == 1 else 'notas'}."
    if not d:
        return ""
    com, sem, antes, veredito = d["com"], d.get("sem"), d.get("antes"), d.get("veredito", "")
    if tipo == "recusa":  # aqui a taxa é a de recusa: quanto maior, pior
        partes = [f"{com['boas']} de {com['empresas']} respostas a este toque foram recusa ou pedido para sair"
                  + (f"; nos outros, {sem['boas']} de {sem['empresas']}." if sem else ".")]
    else:
        partes = [f"{com['boas']} de {com['empresas']} ({com['taxa']}) com esta escolha"
                  + (f"; {sem['boas']} de {sem['empresas']} ({sem['taxa']}) com as outras." if sem else ".")]
    if d.get("faltam"):
        de = UNIDADES.get(tipo, "empresas")
        partes.append(f"Ainda é cedo para dizer: {f'falta 1 {de[:-1]}' if d['faltam'] == 1 else f'faltam {d['faltam']} {de}'}.")
    elif not veredito:
        partes.append("Com as outras ainda são poucas para comparar." if sem else "Tudo foi com ela, e falta com o que comparar.")
        if antes and tipo != "recusa":  # do teste A/B, só se conhece o que as duas opções trouxeram nele
            tinha = f"{antes['boas']} de {antes['empresas']} ({antes['taxa']})"
            partes.append(f"No teste, as duas {'perguntas' if tipo == 'ab' else 'versões'} juntas tiveram {tinha}."
                          if tipo in DE_TESTE else f"Antes da aprovação, a marca tinha {tinha}.")
        if tipo not in (*DAS_CONVERSAS, "recusa"):
            partes.append("Para ter certeza, deixe uma parte das campanhas com outra opção.")
    elif veredito == "nao_confirmou" and d.get("no_total") and tipo != "recusa":
        partes.append("Neste período as outras foram melhores; no total dos 180 dias ela continua na frente.")
    else:
        partes.append((DA_RECUSA if tipo == "recusa" else VEREDITOS)[veredito])
    return " ".join(partes)


def parecidas(db, lead: Lead, tipo: str = "parceiros") -> dict | None:
    """No que deram as outras empresas do segmento deste lead, nas campanhas deste tipo (a chance dele, pelo que já
    aconteceu). None = ainda são poucas."""
    if not lead.tenant_id or not lead.categoria_id:
        return None
    contas, em = _resumo(db, lead.tenant_id)
    achadas = contas.get("parecidas", {}).get(f"{tipo}|{lead.categoria_id}")
    return {**achadas, "segmento": lead.categoria.nome, "em": em} if achadas else None
