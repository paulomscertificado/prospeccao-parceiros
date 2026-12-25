"""IA SDR: a IA NÃO é o vendedor. Ela encontra, chama a atenção, gera resposta, qualifica e ENTREGA
a oportunidade ao time humano.

- escolher_canal: canal com mais chance de resposta, na ordem definida pelo administrador.
- gerar_mensagens: mensagem ÚNICA por empresa para cada toque da cadência (4 ângulos diferentes).
- classificar_resposta / processar_resposta: entende a resposta (15 classes) e decide o que fazer.
- Interesse → PARA a automação, cria OPORTUNIDADE, avisa o responsável (handoff).
- assumir_lead: o humano assume e toda automação daquele lead para na hora.
- marcar_atendida: alguém da equipe atendeu a resposta (sem virar dono do lead; a equipe toda vê as oportunidades).

Limites da IA (prompt + conferência depois): não negocia preço nem comissão, não dá desconto,
não promete exclusividade, não aceita condições, não fecha parceria. Nesses casos: humano.
"""

import hashlib
import json
import logging
import re

from sqlalchemy import func, select, update

from . import config, ia, mensagens, pedido_de_saida, util
from .banco import agora, ler_config, sem_frase_de_saida
from .leads_servico import cancelar_tarefas_de_prospeccao, historico, mudar_status, registrar_opt_out
from .modelos import Campanha, Conhecimento, Lead, Mensagem, Notificacao, Oportunidade, Parceiro, Tarefa, Usuario

log = logging.getLogger(__name__)

FRASES_PROIBIDAS = ["gostaria de apresentar nossa empresa", "excelente oportunidade", "líderes de mercado",
                    "lideres de mercado", "oportunidade imperdível", "oportunidade unica", "oportunidade única",
                    "promoção", "não perca", "nao perca"]
# Negociação: valores em R$, porcentagem, desconto, exclusividade, contrato e "garantimos" (texto_seguro). A pergunta
# final escrita na campanha ("Escrever a minha") pode ter porcentagem (pedido da Maria em 14/12/2026, "20% de
# comissão"): RE_PERGUNTA é a mesma regra sem ela (pergunta_segura).
_VALORES, _PORCENTAGEM = r"R\$\s*\d", r"\d+\s*%"
_TERMOS = r"\bdesconto|\bexclusiv|\bcontrato\b|\bgarant[oi]mos\b"
RE_NEGOCIACAO = re.compile(f"{_VALORES}|{_PORCENTAGEM}|{_TERMOS}", re.I)
RE_PERGUNTA = re.compile(f"{_VALORES}|{_TERMOS}", re.I)
ASSUNTOS = {
    "apresentacao": "Possível parceria — MS Certificação Digital + {empresa}",
    "praticidade": "Certificado digital para os clientes da {empresa}, sem trabalho para vocês",
    "receita": "Receita recorrente com os certificados dos seus clientes",
    "encerramento": "Encerrando meu contato — MS Certificação Digital",
}
TEXTO_HANDOFF = ("Claro! Para não te passar informações incompletas, vou pedir para nosso time comercial falar "
                 "diretamente com você. Você prefere que eles entrem em contato por WhatsApp, ligação ou que a gente "
                 "marque uma conversa rápida?")


# ---------------------------------------------------------------- Canal

def ordem_canais(db) -> list[str]:
    ordem = [c.strip() for c in ler_config(db, "prioridade_canais").split(",") if c.strip()]
    return ordem or ["whatsapp", "email", "linkedin"]


def conversa_pelo_oficial(db, ids_leads) -> set[int]:
    """Dos leads, os que conversam pelo número oficial (API da Meta): o último WhatsApp que saiu para eles foi por ele
    (Mensagem.conexao "oficial:..."). A conversa deles fica na tela API Oficial, não nas Conversas (números QR): o
    "Ver conversa" das Oportunidades (27/11/2026) e dos Leads esfriando do Dashboard (01/12/2026) abre a tela certa.
    Uma consulta só para a tela toda."""
    ids = {i for i in ids_leads if i}
    if not ids:
        return set()
    ultima = (select(Mensagem.lead_id, func.max(Mensagem.id).label("ultima"))
              .where(Mensagem.lead_id.in_(ids), Mensagem.direcao == "saida", Mensagem.canal == "whatsapp")
              .group_by(Mensagem.lead_id).subquery())
    return set(db.execute(select(Mensagem.lead_id).join(ultima, Mensagem.id == ultima.c.ultima)
                          .where(Mensagem.conexao.like("oficial:%"))).scalars())


def escolher_canal(db, lead: Lead, permitidos: list[str] | None = None) -> str:
    """Primeiro canal da prioridade configurada que o lead tem (e que a campanha permite)."""
    if lead.canal_preferido and (not permitidos or lead.canal_preferido in permitidos):
        disponivel = {"whatsapp": lead.whatsapp, "email": lead.email, "linkedin": lead.linkedin,
                      "ligacao": lead.telefone}.get(lead.canal_preferido)
        if disponivel:
            return lead.canal_preferido
    for canal in ordem_canais(db):
        if permitidos and canal not in permitidos:
            continue
        if {"whatsapp": lead.whatsapp, "email": lead.email, "linkedin": lead.linkedin}.get(canal):
            return canal
    return "ligacao" if lead.telefone else "manual"


# ---------------------------------------------------------------- Mensagens

def ramo_confirmado(lead: Lead) -> bool:
    """A categoria descreve mesmo o negócio desta empresa? Categorias com palavras-chave (ex.: condomínios)
    têm atividades na Receita que misturam outros ramos: só confirmamos com a palavra no nome ou no site."""
    cat = lead.categoria
    if not cat or cat.codigo == "outros":
        return False
    palavras = [util.chave_texto(p) for p in cat.lista("palavras_chave")]
    if not palavras:
        return True  # a atividade (CNAE) já descreve o ramo (ex.: contabilidade)
    perfil = json.loads(lead.perfil) if lead.perfil else {}
    especialidade = "" if util.chave_texto(lead.especialidade or "") == util.chave_texto(cat.nome) else lead.especialidade
    # Evidência só do que foi lido de verdade: nome, especialidade informada, público achado no site e,
    # quando a IA leu o site, o segmento descrito por ela.
    segmento = perfil.get("segmento", "") if perfil.get("fonte") == "ia" else ""
    texto = util.chave_texto(" ".join([lead.empresa or "", especialidade or "", segmento or "",
                                      perfil.get("publico", "") or ""]))
    return any(p in texto for p in palavras)


def _valores(db, lead: Lead, usuario) -> dict:
    from . import marca

    v = mensagens.valores_variaveis(db, lead, usuario)
    cat = lead.categoria
    if ramo_confirmado(lead):
        v["abertura"] = mensagens.do_modelo(cat.abertura, v, usuario, lead.tenant_id)
        v["gancho"] = marca.aplicar(cat.gancho, usuario, lead.tenant_id, modelo=True)
    else:  # modelo de negócio não confirmado: abordagem genérica (não inventa)
        v["abertura"] = mensagens.aplicar_variaveis(
            "Conheci a {{empresa}} e vi que vocês trabalham diretamente com empresas.", v)
        v["gancho"] = "estamos ampliando nossa rede de parceiros B2B."
    return v


def cta_do_lead(cta: str, lead: Lead) -> str:
    """A pergunta final da campanha para esta empresa. "Variar": uma de cada tipo, escolhida pelo número da empresa
    (sempre a mesma para a mesma empresa), para descobrir qual traz mais resposta."""
    if cta == config.CTA_VARIAR:
        return config.CTAS_VARIAR[(lead.id or 0) % len(config.CTAS_VARIAR)]
    return cta


def metade_do_teste(campanha_id: int, leads: list[int]) -> set[int]:
    """Teste A/B: as empresas da campanha que recebem a segunda pergunta final. Metade certa e por sorteio: a ordem dos
    leads (nota, data de cadastro) não decide quem fica em qual lado. O sorteio é sempre o mesmo para a mesma lista, porque
    a campanha é montada em etapas."""
    sorteio = sorted(leads, key=lambda i: hashlib.sha256(f"{campanha_id}:{i}".encode()).digest())
    return set(sorteio[:len(sorteio) // 2])


def toque_da_pergunta(primeiro: str) -> str:
    """O toque que a pergunta final escolhida na campanha fecha: o 1º da cadência (`primeiro` = o ângulo dele). Ângulo
    sem modelo nos tons (cadência antiga, sem ângulo): a apresentação, como sempre foi."""
    from . import tons

    return primeiro if primeiro in tons.ASSUNTOS else "apresentacao"


def _assinatura(v: dict, tom: str = "consultivo") -> str:
    inicio = "\n\nAtenciosamente,\n" if tom == "formal" else "\n\n"
    return f"{inicio}{v['vendedor']}\nMS Certificação Digital · mscertificados.com.br"


def _fechar_com_a_pergunta(db, lead: Lead, usuario, resultado: dict, angulo: str, pergunta: str, tom: str) -> None:
    """O 1º toque da cadência, quando não é a apresentação, passa a terminar na pergunta escolhida (tons.primeiro_toque):
    na pergunta rápida ela é a pergunta; no convite, vem antes do "Se quiser conversar"."""
    from . import tons

    tom = tom if tom in config.TONS else "consultivo"
    v = _valores(db, lead, usuario)
    feito = tons.primeiro_toque(db, lead, usuario, v, tom, angulo, pergunta, ramo_confirmado(lead))
    if feito is None or not texto_seguro(feito[0], pergunta):
        return
    texto, assunto = feito
    resultado[angulo] = {"whatsapp": texto, "assunto": assunto, "email": texto + _assinatura(v, tom),
                         "fonte": f"tom {config.TONS[tom].lower()}"}


def mensagens_por_regras(db, lead: Lead, usuario, cta: str = "", tom: str = "consultivo",
                         primeiro: str = "apresentacao") -> dict:
    """Mensagens de cada ângulo montadas com os dados reais do lead e da categoria (sem IA), no tom escolhido
    (app/tons.py). Inclui os toques novos (pergunta rápida, dica útil, convite) usados pelas cadências novas.
    `primeiro` = o ângulo do 1º toque da cadência: a pergunta final escolhida na campanha (cta) fecha esse toque."""
    pergunta = cta_do_lead(cta, lead)
    alvo = toque_da_pergunta(primeiro)
    if pergunta and alvo != "apresentacao":
        # cadência que começa por outro toque ("Pergunta primeiro", "Convite por e-mail"): antes a pergunta escolhida
        # ia para a apresentação (2º toque) ou se perdia. Agora a apresentação sai como sem pergunta escolhida e o 1º
        # toque termina nela (pedido da Maria em 04/12/2026)
        resultado = mensagens_por_regras(db, lead, usuario, "", tom)
        _fechar_com_a_pergunta(db, lead, usuario, resultado, alvo, pergunta, tom)
        return resultado
    v = _valores(db, lead, usuario)
    generico = not ramo_confirmado(lead)
    cta = pergunta
    escolhida = bool(cta)  # pergunta escolhida na campanha: vale no 1º contato em qualquer tom
    cta = cta or ("Queria entender com quem posso falar sobre possíveis parcerias comerciais na empresa."
                  if generico else config.CTAS[0])
    ola = f"Olá, {v['nome']}! Tudo bem?" if v["nome"] else "Olá! Tudo bem?"
    textos = {
        "apresentacao": f"{ola}\n\n{v['abertura']}\n\nSou {v['vendedor']}, da MS Certificação Digital, e {v['gancho']}"
                        f"\n\n{cta}",
        "praticidade": f"Olá{', ' + v['nome'] if v['nome'] else ''}! Retomando meu contato sobre a parceria com a MS "
                       f"Certificação Digital: a ideia é tirar esse assunto das costas de vocês. Quando um cliente da "
                       f"{v['empresa']} precisar de certificado, basta indicar — nossa equipe faz o atendimento, a "
                       f"validação (presencial em Recife ou por videoconferência) e avisa antes do vencimento.\n\n"
                       f"Faz sentido conversarmos sobre isso?",
        "receita": f"Olá{', ' + v['nome'] if v['nome'] else ''}! Um ponto que costuma chamar a atenção dos nossos "
                   f"parceiros: cada certificado indicado gera remuneração para o parceiro, e as renovações dos anos "
                   f"seguintes também — a MS controla os vencimentos.\n\nQuem seria a pessoa responsável por "
                   f"parcerias aí na {v['empresa']}?",
        "encerramento": f"Olá{', ' + v['nome'] if v['nome'] else ''}! Para não ficar insistindo, este é meu último "
                        f"contato sobre a parceria com a MS Certificação Digital. Se em algum momento fizer sentido "
                        f"oferecer certificado digital aos clientes da {v['empresa']}, é só responder esta mensagem. "
                        f"Obrigado!",
    }
    assinatura = _assinatura(v)
    resultado = {a: {"whatsapp": t, "assunto": ASSUNTOS[a].format(empresa=v["empresa"]), "email": t + assinatura,
                     "fonte": "regras"} for a, t in textos.items()}
    from . import tons

    tom = tom if tom in config.TONS else "consultivo"
    assinatura = _assinatura(v, tom)
    for angulo, (texto, assunto) in tons.textos(db, lead, usuario, v, tom, cta, not generico, escolhida).items():
        if tom == "consultivo" and angulo in resultado:
            continue  # consultivo: os textos de sempre (e os modelos do segmento, logo abaixo)
        if texto_seguro(texto, pergunta if angulo == "apresentacao" else ""):  # a pergunta fecha só o 1º contato
            resultado[angulo] = {"whatsapp": texto, "assunto": assunto, "email": texto + assinatura,
                                 "fonte": f"tom {config.TONS[tom].lower()}"}
    if not generico and lead.categoria and tom == "consultivo":
        # com a pergunta final escolhida, o 1º contato fica com o texto que termina nela (o modelo tem a própria)
        _usar_modelos_do_segmento(db, lead, usuario, v, resultado, manter={"apresentacao"} if escolhida else set())
    return resultado


def _usar_modelos_do_segmento(db, lead: Lead, usuario, v: dict, resultado: dict, manter: set | None = None) -> None:
    """Troca os textos-base pelos modelos do segmento (Cadências > Templates), escolhendo um modelo por toque de
    acordo com a empresa: assim cada empresa da campanha recebe uma variação diferente."""
    from .modelos import Template

    modelos = db.execute(select(Template).where(Template.ativo.is_(True), Template.categoria == lead.categoria.codigo,
                                                Template.angulo != "").order_by(Template.id)).scalars().all()
    for angulo, msgs in resultado.items():
        if angulo in (manter or set()):
            continue
        for canal in ("whatsapp", "email"):
            opcoes = [m for m in modelos if m.angulo == angulo and m.canal == canal]
            if not opcoes:
                continue
            m = opcoes[(lead.id or 0) % len(opcoes)]
            # modelo salvo antes de 15/12/2026 que ainda tenha a frase de saída (o ajuste do banco tira) sai sem ela
            corpo = sem_frase_de_saida(mensagens.do_modelo(m.corpo, v, usuario, lead.tenant_id))
            if not texto_seguro(corpo):
                continue
            msgs[canal] = corpo
            if canal == "email" and m.assunto:
                msgs["assunto"] = mensagens.do_modelo(m.assunto, v, usuario, lead.tenant_id)
        msgs["fonte"] = "modelos do segmento"


ESQUEMA_MENSAGENS = {
    "type": "object",
    "properties": {
        a: {"type": "object", "properties": {"whatsapp": {"type": "string"}, "assunto": {"type": "string"},
                                             "email": {"type": "string"}},
            "required": ["whatsapp", "assunto", "email"], "additionalProperties": False}
        for a in config.ANGULOS
    } | {"fatos_usados": {"type": "array", "items": {"type": "string"}}},
    "required": list(config.ANGULOS) + ["fatos_usados"],
    "additionalProperties": False,
}


def texto_sem_spam(texto: str) -> bool:
    """Campanha de VENDA (Empresas novas): pode ter preço; só não pode frase de spam."""
    t = (texto or "").lower()
    return bool(texto) and not any(f in t for f in FRASES_PROIBIDAS)


def pergunta_segura(texto: str) -> bool:
    """A pergunta final escrita na campanha ("Escrever a minha"): as regras de texto_seguro, menos a da porcentagem
    (pedido da Maria em 14/12/2026). Valores em R$, desconto, exclusividade, contrato, "garantimos" e as frases de
    propaganda continuam barrados."""
    t = (texto or "").lower()
    return bool(texto) and not any(f in t for f in FRASES_PROIBIDAS) and not RE_PERGUNTA.search(texto or "")


def _quebras(texto: str) -> str:
    """Quebras de linha num jeito só: a caixa de texto da tela manda \\r\\n."""
    return (texto or "").replace("\r\n", "\n").replace("\r", "\n")


def _trechos_da_pergunta(texto: str, perguntas) -> list[tuple[int, int]]:
    """Onde a pergunta final da campanha aparece no texto (início e fim de cada vez). Pergunta que não passa na regra
    dela (pergunta_segura) não conta."""
    trechos = []
    for p in perguntas:
        p = _quebras(p).strip()
        if not p or not pergunta_segura(p):
            continue
        i = texto.find(p)
        while i >= 0:
            trechos.append((i, i + len(p)))
            i = texto.find(p, i + 1)
    return trechos


def perguntas_do_toque(cta: str, usuarios, *textos: str, ar: int | None = None) -> tuple[str, ...]:
    """A pergunta final escrita na campanha nos jeitos em que ela pode estar num toque já montado: como foi escrita e
    como a marca deixou (marca.aplicar, que a montagem passa com a marca da campanha, `ar`, e o responsável pelo lead: o
    vendedor dele ou o dono da campanha; `usuarios` = as pessoas que podem ter sido). Vazio quando o toque não leva a
    pergunta: a exceção da porcentagem vale só no toque que ela fecha (14/12/2026)."""
    from . import marca

    if not cta or cta == config.CTA_VARIAR:
        return ()
    lidos = [_quebras(x) for x in textos if x]
    jeitos = {cta} | {marca.aplicar(cta, u, ar) for u in usuarios}
    return tuple(p for p in jeitos if _quebras(p).strip() and any(_quebras(p).strip() in x for x in lidos))


def texto_seguro(texto: str, pergunta: str | tuple = "") -> bool:
    """Texto que a SDR pode mandar: sem frase de propaganda e sem negociação (RE_NEGOCIACAO). `pergunta` = a pergunta
    final escrita na campanha (ou os jeitos em que ela pode estar no texto), só no toque que ela fecha: ela pode ter
    porcentagem (pergunta_segura, 14/12/2026), então a porcentagem que fica inteira dentro dela passa. A porcentagem no
    resto do texto continua barrada, e as outras regras valem para o texto todo, a pergunta junto."""
    perguntas = [pergunta] if isinstance(pergunta, str) else list(pergunta or ())
    if not any(perguntas):
        t = (texto or "").lower()
        return bool(texto) and not any(f in t for f in FRASES_PROIBIDAS) and not RE_NEGOCIACAO.search(texto or "")
    if not texto:
        return False
    texto = _quebras(texto)
    if any(f in texto.lower() for f in FRASES_PROIBIDAS) or RE_PERGUNTA.search(texto):
        return False
    trechos = _trechos_da_pergunta(texto, perguntas)
    return all(any(a <= m.start() and m.end() <= b for a, b in trechos) for m in re.finditer(_PORCENTAGEM, texto))


def gerar_mensagens(db, lead: Lead, usuario, cta: str = "", tom: str = "consultivo",
                    primeiro: str = "apresentacao") -> dict:
    """Mensagens únicas da empresa para os 4 toques. IA quando houver chave; senão, regras (no tom escolhido).
    `primeiro` = o ângulo do 1º toque da cadência, que termina na pergunta final escolhida (cta)."""
    base = mensagens_por_regras(db, lead, usuario, cta, tom, primeiro)
    if not ia.disponivel():
        return base
    cta = cta_do_lead(cta, lead)
    alvo = toque_da_pergunta(primeiro)
    # a pergunta escolhida vai como está, no 1º toque; com ele fora da apresentação, a IA escolhe a dela
    pergunta_pedida = (f"A mensagem apresentacao termina com esta pergunta, palavra por palavra: \"{cta}\". "
                       "Nas outras, a pergunta mais natural." if cta and alvo == "apresentacao"
                       else "CTA preferido: escolha o mais natural.")
    if cta and alvo == "apresentacao" and re.search(_PORCENTAGEM, cta):
        # a pergunta escrita na campanha pode ter porcentagem (14/12/2026): a IA copia como está e não põe outras
        pergunta_pedida += (" A porcentagem dessa pergunta foi escrita pela equipe: copie como está. Fora dela, "
                            "continua proibido citar percentuais.")
    perfil = json.loads(lead.perfil) if lead.perfil else {}
    fatos = {k: perfil.get(k) for k in ("segmento", "publico", "produtos", "servicos", "clientes_estimados",
                                        "perfil_clientes", "programa_parceiros", "integracoes", "diferenciais",
                                        "motivo_para_indicar_certificado") if perfil.get(k)}
    cat = lead.categoria
    vendedor = util.primeiro_nome(usuario.nome) if usuario and usuario.perfil != "parceiro" else "a equipe"
    from . import marca

    da_empresa = marca.frase(marca.da_pessoa(usuario, lead.tenant_id), "de", nome=True)
    pedido = (
        f"Você é a SDR virtual {da_empresa}. Objetivo do contato: CONSEGUIR UMA RESPOSTA, não vender.\n"
        "Escreva 4 mensagens (uma por toque da cadência) para ESTA empresa, cada uma com ângulo diferente:\n"
        + "\n".join(f"- {a}: {d}" for a, d in config.ANGULOS.items()) +
        "\nCada mensagem: contexto real da empresa + motivo do contato + benefício potencial + UMA pergunta simples "
        "(CTA de baixa fricção). WhatsApp até 600 caracteres; e-mail curto (até 900) com assunto.\n"
        "Nenhuma mensagem oferece parar os contatos (nada de 'se não fizer sentido, é só me avisar que não envio mais "
        "mensagens'): a primeira termina na pergunta. Follow-ups NUNCA perguntam 'viu minha mensagem?'. O último "
        "encerra com educação.\n"
        "PROIBIDO: 'Gostaria de apresentar nossa empresa', 'excelente oportunidade', 'líderes de mercado', valores, "
        "percentuais, comissão em números, desconto, exclusividade, prazos não informados. Não invente fatos: use só "
        "os FATOS abaixo; se o modelo de negócio não estiver claro, use uma abordagem genérica perguntando com quem "
        "falar sobre parcerias. Liste em fatos_usados os fatos da empresa que você citou.\n"
        f"Tom: {config.TONS.get(tom, tom)}. {pergunta_pedida} Assinatura: {vendedor}.\n\n"
        f"EMPRESA: {lead.empresa} ({lead.cidade}/{lead.estado}). Responsável: {lead.responsavel or 'não identificado'}.\n"
        f"CATEGORIA: {cat.nome if cat else 'não definida'}. Por que pode ser parceira: {cat.motivo if cat else '-'}\n"
        f"Estratégia sugerida: {cat.estrategia if cat else '-'}\n"
        f"FATOS (pesquisa pública): {json.dumps(fatos, ensure_ascii=False) if fatos else 'nenhum além do nome e cidade'}")
    try:
        dados = ia.perguntar(db, pedido, ESQUEMA_MENSAGENS, max_tokens=4000)
    except ia.ErroDaIA as erro:
        log.warning("Mensagens por IA falharam (%s): %s", lead.empresa, erro)
        return base
    resultado = {}
    for angulo in config.ANGULOS:
        m = dados.get(angulo) or {}
        m = {k: (marca.aplicar(v, usuario, lead.tenant_id) if isinstance(v, str) else v) for k, v in m.items()}
        pergunta = cta if angulo == alvo else ""  # a porcentagem da pergunta só vale no toque que ela fecha
        if texto_seguro(m.get("whatsapp"), pergunta) and texto_seguro(m.get("email"), pergunta):
            assunto = (m.get("assunto") or "").strip()
            if not texto_seguro(assunto):  # o assunto também segue a regra (sem a exceção da pergunta)
                assunto = base[angulo]["assunto"]
            resultado[angulo] = {"whatsapp": m["whatsapp"].strip(), "assunto": assunto, "email": m["email"].strip(),
                                 "fonte": "ia"}
        else:
            resultado[angulo] = base[angulo]  # a IA saiu das regras: usa a versão segura
    for angulo, m in base.items():
        resultado.setdefault(angulo, m)  # toques novos (pergunta, dica, convite) saem das regras do tom
    escrita = resultado.get(alvo) or {}
    if cta and escrita.get("fonte") == "ia" and not all(cta in (escrita.get(c) or "") for c in ("whatsapp", "email")):
        resultado[alvo] = base[alvo]  # a IA mudou a pergunta escolhida: vale a versão que termina nela
    return resultado


# ---------------------------------------------------------------- Respostas dos leads

_ME_LIGA = re.compile(r"(?<!\w)(?<!nao )(?<!nem )(?<!nunca )(?<!nao precisa )me liga")  # e não "não me liga mais"
# ele pede que chamem depois; "nunca mais me ligue", "n me chame", "é a terceira vez que me chama" são o contrário
_ME_CHAMA = re.compile(r"(?<!\w)(?<!nao )(?<!\bn )(?<!nem )(?<!nunca )(?<!nunca mais )(?<!ninguem )(?<!nao quero que )(?<!vez que )"
                       r"(?<!nao precisa )me (?:liga|ligue|chama|chame|procur[ae])\b")
# "não estamos interessados", "não há interesse", "não me interessa": diz "interess", e é o contrário
_SEM_INTERESSE = re.compile(
    r"(?<!\w)(?<!se )(?<!se voce )(?<!caso )(?:nao|n) (?:(?:ha|tem|temos|tenho|vejo|vemos|estou|estamos|to|me|nos|e|seria)"
    r"(?:,? (?:mais|muito|nenhum|nada|qualquer|tanto|no momento|por enquanto|agora|hoje))*,? )?interess")

_QUANTO_SAI = re.compile(  # "quanto vai sair o A1?", "sairia por quanto?", "sai mais barato se fizer 5?"
    r"(?<!\w)(?:(?:quanto|qto|qnt)(?: \w+){0,2} sai(?:r|ria)?\b|sai(?:r|ria)? (?:por )?(?:quanto|qto|qnt)\b|sai(?:r|ria)? mais (?:barato|em conta))")

# cada classe com as palavras dela, ou com uma função que lê o texto
REGRAS_RESPOSTA = [
    # o pedido para sair (OPT-OUT) é do pedido_de_saida.py
    ("QUER PREÇO", ["quanto custa", "qual o valor", "qual valor", "preço", "preco", "tabela de", _QUANTO_SAI.search]),
    ("QUER PROPOSTA", ["proposta", "manda as condi", "quais as condi", "condições", "condicoes"]),
    ("QUER REUNIÃO", ["reuni", "marcar uma conversa", "agendar", "call", "videochamada", "vamos conversar",
                      "podemos conversar", "quero conversar", "bora conversar", "vamos marcar", "pode marcar"]),
    ("QUER LIGAÇÃO", [_ME_LIGA.search, "pode ligar", "liga pra", "ligação", "ligacao", "telefona"]),
    ("PEDIU PARA ENVIAR E-MAIL", ["manda por email", "manda por e-mail", "envia por email", "envia por e-mail",
                                  "meu email", "meu e-mail", "por e-mail", "por email"]),
    ("PEDIU PARA ENVIAR WHATSAPP", ["manda no whats", "pelo whats", "no whatsapp", "meu whats"]),
    ("JÁ POSSUI PARCEIRO", ["ja temos parceiro", "já temos parceiro", "ja trabalhamos com", "já trabalhamos com",
                            "temos uma certificadora", "ja temos certificadora", "já temos certificadora", "já temos",
                            "ja temos"]),
    ("NÃO É RESPONSÁVEL", ["nao sou o responsavel", "não sou o responsável", "não sou responsável", "falar com o",
                           "falar com a", "responsavel e o", "responsável é", "nao cuido", "não cuido"]),
    ("SEM INTERESSE", ["sem interesse", "nao tenho interesse", "não tenho interesse", "nao temos interesse",
                       "não temos interesse", "nao precisamos", "não precisamos", "nao faz sentido", "não faz sentido"]),
    ("MUITO INTERESSADO", ["tenho muito interesse", "muito interess", "quero muito", "vamos fechar", "bora"]),
    ("QUER SABER MAIS", ["como funciona", "me explica", "explica melhor", "mais detalhes", "saber mais", "como seria"]),
    ("INTERESSADO", ["tenho interesse", "temos interesse", "interessante", "interessa", "pode ser", "sim", "faz sentido",
                     "gostaria"]),
    ("OBJEÇÃO", ["mas ", "porem", "porém", "agora nao", "agora não", "sem tempo", "depois", "caro"]),
]


def _classe(t: str, fora: tuple = ()) -> str:
    """A primeira classe com uma palavra no texto (já em `chave_texto`)."""
    for nome, chaves in REGRAS_RESPOSTA:
        # (?<!\w): a palavra-chave precisa começar uma palavra ("sim" não casa com "assim")
        if nome not in fora and any(
                c(t) if callable(c) else re.search(r"(?<!\w)" + re.escape(util.chave_texto(c)), t)
                for c in chaves):
            return nome
    return "RESPOSTA INDEFINIDA"


def classificar_por_regras(texto: str) -> dict:
    """Sem a IA. Quem diz duas coisas ("não temos interesse na parceria, mas manda a proposta", "não precisamos agora, me chama
    em março") fica para uma pessoa ler: nem lead quente, nem Perdido."""
    t = pedido_de_saida.texto_dele(texto)
    classe = "OPT-OUT" if mensagens.pede_opt_out(texto) else _classe(t)
    if classe in ("QUER PROPOSTA", "MUITO INTERESSADO", "INTERESSADO") and _SEM_INTERESSE.search(t) \
            or classe == "SEM INTERESSE" and _ME_CHAMA.search(t):
        classe = "RESPOSTA INDEFINIDA"
    objecoes = [o for o, chaves in (("Já possui parceiro", ["ja temos", "ja trabalhamos"]),
                                    ("Falta de tempo", ["sem tempo", "depois", "agora nao"]),
                                    ("Preço", ["caro", "preco", "valor"])) if any(c in t for c in chaves)]
    interesse = {"MUITO INTERESSADO": "muito alto", "QUER REUNIÃO": "alto", "QUER LIGAÇÃO": "alto",
                 "QUER PROPOSTA": "alto", "QUER PREÇO": "alto", "INTERESSADO": "alto", "QUER SABER MAIS": "médio",
                 "SEM INTERESSE": "nenhum", "OPT-OUT": "nenhum"}.get(classe, "baixo")
    return {"classe": classe, "interesse": interesse, "objecoes": objecoes, "resumo": texto.strip()[:300],
            "proximo_passo": PROXIMO_PASSO.get(classe, "Ler a resposta e decidir o próximo passo"),
            "pergunta_basica": "", "contato_indicado": "", "fonte": "regras"}


PROXIMO_PASSO = {
    "INTERESSADO": "Ligar para o lead e apresentar a parceria", "MUITO INTERESSADO": "LIGAR AGORA para o lead",
    "QUER SABER MAIS": "Ligar e explicar como funciona a parceria", "QUER REUNIÃO": "Agendar a reunião",
    "QUER LIGAÇÃO": "Ligar para o lead", "QUER PROPOSTA": "Preparar e enviar a proposta comercial",
    "QUER PREÇO": "Apresentar as condições comerciais (time humano)",
    "JÁ POSSUI PARCEIRO": "Entender o parceiro atual e mostrar o diferencial (renovação, atendimento)",
    "NÃO É RESPONSÁVEL": "Pedir o contato do responsável por parcerias",
    "PEDIU PARA ENVIAR E-MAIL": "Enviar apresentação por e-mail", "PEDIU PARA ENVIAR WHATSAPP": "Enviar apresentação pelo WhatsApp",
    config.CLASSE_CHAMAR_DEPOIS: "Confirmar o retorno na data que ele pediu",
    "OBJEÇÃO": "Tratar a objeção (time humano)", "SEM INTERESSE": "Encerrar com educação",
    "OPT-OUT": "Não contatar mais", "RESPOSTA INDEFINIDA": "Ler a resposta e decidir o próximo passo",
}

ESQUEMA_RESPOSTA = {
    "type": "object",
    "properties": {
        "classe": {"type": "string", "enum": config.CLASSES_RESPOSTA},
        "interesse": {"type": "string", "enum": ["muito alto", "alto", "médio", "baixo", "nenhum"]},
        "objecoes": {"type": "array", "items": {"type": "string"}},
        "resumo": {"type": "string"},
        "proximo_passo": {"type": "string"},
        "pergunta_basica": {"type": "string"},
        "contato_indicado": {"type": "string"},
    },
    "required": ["classe", "interesse", "objecoes", "resumo", "proximo_passo", "pergunta_basica", "contato_indicado"],
    "additionalProperties": False,
}


# Frases típicas de chatbot, URA de WhatsApp Business e resposta de ausência (comparadas sem acento e em minúsculas)
FRASES_AUTOMATICAS = [
    "recebemos sua mensagem", "recebemos a sua mensagem", "aguarde um momento", "aguarde um instante",
    "aguarde alguns instantes", "em breve retornaremos", "retornaremos em breve", "retornaremos o contato",
    "logo retornaremos", "em breve um de nossos", "em breve um atendente", "um atendente ira", "um de nossos atendentes",
    "mensagem automatica", "resposta automatica", "atendimento automatico", "assistente virtual", "sou a assistente",
    "sou o assistente", "sou um robo", "chatbot", "nosso horario de atendimento", "horario de atendimento e",
    "fora do horario de atendimento", "estamos fora do horario", "no momento nao estamos", "no momento estamos ausentes",
    "estou ausente", "estou de ferias", "out of office", "digite 1", "digite o numero", "digite a opcao",
    "escolha uma das opcoes", "escolha uma opcao", "selecione uma opcao", "responda com o numero",
    "obrigado por entrar em contato", "obrigada por entrar em contato", "agradecemos o seu contato",
    "agradecemos seu contato", "agradecemos o contato", "seja bem-vindo", "seja bem vindo", "seja muito bem-vindo",
    # 17/11/2026 (pedido da Maria): robôs que viraram oportunidade nas Empresas novas e nos parceiros em 03-17/11
    "agradece seu contato", "agradece o seu contato", "agradece sua mensagem", "agradece a sua mensagem",
    "agradecemos sua mensagem", "agradecemos a sua mensagem", "nao estamos disponiveis", "responderemos assim que",
    "entraremos em contato assim que", "retornaremos assim que", "hoje nao teremos atendimento", "voce sera atendido",
    "voce sera atendida", "sera atendido por", "sera atendida por", "falta de interacao", "ausencia de interacao",
    "por inatividade", "removido do menu", "transferido para um atendente", "encaminhado para um atendente",
    "numero do departamento", "departamento desejado", "depto desejado", "escolha o numero", "como voce avalia",
    "avalia este atendimento", "avalie nosso atendimento", "avalie o nosso atendimento", "pesquisa de satisfacao",
    "canal e exclusivo", "canal exclusivo para", "favor chamar no numero", "caso queira iniciar um novo atendimento",
    "iniciar um novo atendimento", "basta enviar uma nova mensagem", "atendimento foi encerrado",
    "atendimento encerrado", "protocolo de atendimento", "para oferecer o melhor atendimento", "seu nome e o assunto",
    "bem vindo(a)", "bem-vindo(a)", "nao estou agora por aqui", "deixe sua mensagem", "deixe seu recado",
    "digite uma das opcoes", "selecione uma das opcoes", "para agilizar seu atendimento", "para agilizar o seu atendimento",
    "atendimento finalizado", "finalizando nosso atendimento", "finalizando o atendimento", "finalizando seu atendimento",
    "nao estamos atendendo no momento", "assim que retornarmos", "responderemos em breve",
]

# Frases que uma pessoa também poderia escrever: só contam juntas (duas ou mais na mesma mensagem). "Como posso
# ajudar?" saiu da lista de cima em 17/11/2026: atendente de verdade respondeu "boa tarde, em que posso ajudar?".
FRASES_AUTOMATICAS_FRACAS = [
    "como posso ajuda", "como podemos ajuda", "como podemos te ajuda", "como podemos lhe ajuda", "como poderemos lhe ajuda",
    "em que posso ajuda", "em que podemos ajuda",
    "voce esta falando com", "estamos prontos para", "e um prazer atende", "prazer em atende", "volte sempre",
    "esperamos ter ajudado", "por gentileza aguarde", "informe seu nome", "digite seu nome", "qualquer urgencia",
    "melhor atendimento",
]
# A mensagem automática do WhatsApp Business põe uma marca invisível (U+200E) em volta do nome da empresa ("O Depto
# Pessoal da \u200eExemplo agradece seu contato"): conta como uma frase fraca.
MARCA_DE_AUTOMACAO = re.compile("[\u200e\u200f]")

# Menu de opções: 3 ou mais linhas que começam com o número da opção ("1 - Fiscal", "*2* *-* Pessoal", "3) Contábil",
# "(4) RH", "5️⃣ Societário"). Hora ("16:00") não conta.
OPCAO_DE_MENU = re.compile(r"^[ \t]*(?:\(\d{1,2}\)|\d{1,2}[ \t]*(?:\ufe0f?\u20e3|[-\u2013\u2014).]))[ \t]*\S", re.M)


# Assinatura de agente de IA no começo da mensagem, colada na marca invisível que a automação põe ("\u200e*Sofia:*").
# Sem a marca, "*Nome:*" é o nome do atendente que as plataformas de atendimento põem também em mensagens de gente
# ("*Gabi:* Boa tarde!", "*MILENE OLIVEIRA:* por enquanto não tenho interesse"; revisão de 17/11/2026).
ASSINATURA_DE_AGENTE = re.compile(r"^[ \t\r\n]*[\u200e\u200f\u200b]+[ \t\r\n]*\*[^*\n]{2,40}:\*")


# prontas uma vez só: as contas do aprendizado passam por dezenas de milhares de mensagens
_AUTOMATICAS, _FRACAS = ([util.chave_texto(f) for f in frases] for frases in (FRASES_AUTOMATICAS, FRASES_AUTOMATICAS_FRACAS))


def _agente_ou_devolucao(texto: str) -> bool:
    """Agente de IA, ou aviso de e-mail não entregue que chegou como resposta."""
    from . import email_validacao

    return bool(ASSINATURA_DE_AGENTE.match(texto or "")) or email_validacao.texto_de_devolucao(texto)


def e_resposta_automatica(texto: str) -> bool:
    """Parece mensagem de robô/chatbot/agente de IA/ausência (e não de uma pessoa)?"""
    if _agente_ou_devolucao(texto):
        return True
    t = util.chave_texto(texto)
    if any(f in t for f in _AUTOMATICAS):
        return True
    fracas = sum(f in t for f in _FRACAS)
    return fracas + bool(MARCA_DE_AUTOMACAO.search(texto or "")) >= 2 or _menu_de_opcoes(texto)


def _menu_de_opcoes(texto: str) -> bool:
    return len(OPCAO_DE_MENU.findall(re.sub(r"[*_~]", "", texto or ""))) >= 3  # menu de departamentos


def recusa_ou_sai(texto: str, ja_tem: bool = True) -> bool:
    """A pessoa recusou ou pediu para parar, mesmo com uma frase de robô junto ("Agradecemos o contato, mas não temos
    interesse"). `ja_tem`: "já temos parceiro" também conta."""
    t = pedido_de_saida.texto_dele(texto)
    return mensagens.pede_opt_out(texto) or bool(_SEM_INTERESSE.search(t)) \
        or _classe(t, () if ja_tem else ("JÁ POSSUI PARCEIRO",)) in ("OPT-OUT", "SEM INTERESSE", "JÁ POSSUI PARCEIRO")


def e_de_robo(texto: str) -> bool:
    """A mensagem parece de um robô? Quem recusa ou fala em sair fica para alguém ler."""
    return (e_resposta_automatica(texto) or pedido_de_saida.robo_oferece_a_saida(texto)) and not recusa_ou_sai(texto) \
        and not pedido_de_saida.fala_em_sair(texto)


# Nas campanhas, a pessoa que escrevia uma frase de robô era tomada por robô, e a sequência continuava (25/12/2026): "Você é um
# chatbot?", "Estou de férias, me chama em janeiro", "Agradecemos o contato, quanto custa o A1?". Estas frases não provam nada sozinhas
_GENTE_TAMBEM_ESCREVE = re.compile(
    r"agradec|por entrar em contato|recebemos|aguarde um|retornaremos|automatic|assistente virtual$|chatbot|horario|no momento nao|estou |digite 1|"
    r"seja |sera atendid|disponive|avalia\b|canal|protocolo|inatividade|encerrado|finalizado")
_SO_DE_ROBO = [f for f in _AUTOMATICAS if not _GENTE_TAMBEM_ESCREVE.search(f)]
# o que o robô escreve junto com palavras de gente ("não", "mas", "por favor", "?"): sai do texto antes de procurar gente nele
_RETORNA = r"(?:retorn|respond|atend|cham|entrar|falar|ligar)"
_CONVERSA_DE_ROBO = re.compile("|".join((
    r"\baguard\w+(?: \w+){0,4},? por (?:favor|gentileza)(?= ?(?:[.!]|$))",
    r"\b(?:eu )?sou (?:[oa] |uma? )?(?:\w+,? )?(?:(?:[oa]|su?a|uma?) )?(?:robo|chatbot|bot|assistente)\b",
    r"\b(?:mas|porem)(?= (?:no momento|estamos fora|nao se|fique|deixe|retorn|respond))",
    r"\btudo (?:bem|bom)(?: com (?:voces?|vcs?))?\b ?\??",
    r"\b(?:como|(?:em|no) que)(?: \w+)? (?:posso|podemos|poderemos|poder\w+)(?: (?:te|lhe|a|ser))? ?"
    r"(?:ajud|auxili|atend|util)\w*(?: (?:voces?|hoje))? ?\??",
    r"\b(?:qual(?: e)?|inform\w+|digit\w+|deix\w+|escrev\w+|descrev\w+|envi\w+|mand\w+|me diga)(?: \w+){0,3} "
    r"(?:nome|assunto|cpf|cnpj|duvidas?|mensagem|recado|solicitacao|demanda|motivo)\b"
    r"(?: (?:completo|do|da|de|e|o|a|seu|sua|contato|empresa|para que|possamos))* ?\??",
    r"\bnao (?:e possivel|estamos|estou|posso|podemos|consigo|conseguimos|estar\w+|teremos|havera|temos|ha)(?: \w+){0,4}? (?:disponive|atend|respond|"
    r"expediente|funcion|online)\w*",
    r"\bnao (?:se preocupe|respond\w+ (?:a )?(?:est[ae] |ess[ae] )?(?:mensagem|e-?mail)|(?:atend|receb)\w+ ligac\w+|"
    r"atend\w+ (?:aos?|n[ao]s?|sabado|domingo))\b",
    rf"\b(?:(?:mas|porem|e|que|pois) )?(?:ja|logo|em breve|brevemente|assim que(?: \w+){{1,4}}?|o mais \w+ possivel),?(?: \w+){{0,4}}? {_RETORNA}\w*",
    r"\b(?:por favor|por gentileza|favor),? (?:aguard|inform|deix|digit|selecion|escolh|descrev|acess|entr\w+ em contato|lig(?:ue|ar)|nao respond)\w*",
    r"\b(?:precisamos d[aeo]|para (?!de\b|com\b)\w+|(?:eu )?meu nome e|voces? gostaria\w*|gostaria de (?:ser atendid|falar com (?:qual|quem))\w*|"
    r"(?:caso|se)(?: (?:voces?|ainda|ja))? nao \w+)\b",
)))
_SINAL_DE_GENTE = re.compile("|".join((
    r"\?|\b(?:mas|porem|contudo|entretanto|no entanto|so que|ja que|pois|porque|pq|nao|n|nem|nunca|sem|nada|ninguem|chega|basta|tempo)\b",
    r"\b(?:peco|pedi(?:mos)?|solicit(?:o|amos|ei)|gentileza|favor|queiram?|podem?|poderia\w*|da pra|tem como|consegu\w+|ess[ae]s mensage\w+)\b",
    r"\b(?:quer(?:o|emos|ia|endo)|preciso|precisamos|precisando|buscando|gost\w+|prefer\w+|dispens\w+|vou|vamos|tenho|temos|ja|"
    r"ach(?:o|ei|amos)|interess\w+|fech(?:ei|amos)|trabalh(?:o|amos)|somos|sou|eu|me|meu|minha|comigo|passei|vi|vimos|entend\w+|parece|resolv\w+)\b",
    r"\b(?:k{2,}|(?:rs)+|ne|e que|pra|pro|ta|to|vcs|voces|cara|querid[ao]|blz|show|top|legal|otimo|combinado)\b",
    r"\b(?:(?:tir|remov|retir[ae]|apag|exclu(?!siv)|risc|par[ae]|vaz|mand|fal[ae]|lig[ae]|tent|cancel)\w*|(?:volto|somem?|sumam?|sumir|a gente)\b)",
    r"\b(?:parceir\w*|parceria|certificad\w*|comiss\w+|contador\w*|soci[oa]s?|propost\w+|renov\w+|preco|custo)\b",
)))


def robo_com_certeza(texto: str) -> bool:
    """Nas campanhas, em que para o robô a sequência continua: é de robô e não tem nada que uma pessoa escreveria? Na dúvida a IA lê
    (ela também sabe dizer que é robô) e, sem ela, uma pessoa."""
    if not e_de_robo(texto):
        return False
    t, sem_opcoes = pedido_de_saida.texto_dele(texto), " ".join(pedido_de_saida.frases_dele(texto))
    return not t or pedido_de_saida.robo_oferece_a_saida(texto) or _agente_ou_devolucao(texto) or any(f in t for f in _SO_DE_ROBO) \
        or bool(sem_opcoes) and not _SINAL_DE_GENTE.search(_CONVERSA_DE_ROBO.sub(" ", sem_opcoes))


def so_robo(texto: str, repetida: bool) -> bool:
    """Do lead que já conversa com a equipe: quem escreveu foi a automação dele? Só a frase de robô que ele já tinha mandado
    igual (`repetida`). Na primeira vez ela aparece, porque uma pessoa também escreve "agradecemos o contato, está aprovado",
    "o link expirou por inatividade" ou a lista dos clientes por números, e isso não pode sumir. Nas campanhas, em que ninguém
    conversou ainda, vale a regra mais dura (`classificar_resposta`)."""
    return repetida and e_resposta_automatica(texto) and not mensagens.pede_opt_out(texto)


def _rajada_de_mensagens(db, lead: Lead) -> bool:
    """3+ mensagens do lead em 2 minutos (menu de robô) ou 4+ em 10 minutos (agente de IA conversando sem parar).
    Se alguma delas foi de gente (não ficou como robô), é a pessoa escrevendo em várias mensagens curtas ("Sim" /
    "Bom dia" / "Vamos agendar"): 17/11/2026, duas respostas de clientes da Renovação tinham ficado como robô."""
    from datetime import timedelta

    def contar(minutos: int, so_de_gente: bool = False) -> int:
        consulta = select(func.count(Mensagem.id)).where(
            Mensagem.lead_id == lead.id, Mensagem.status == "recebida",
            Mensagem.criado_em >= agora() - timedelta(minutes=minutos))
        if so_de_gente:
            consulta = consulta.where(func.coalesce(Mensagem.modo, "") != "robo")
        return db.execute(consulta).scalar() or 0

    if contar(10, so_de_gente=True):
        return False
    return contar(2) >= 3 or contar(10) >= 4


def classificar_resposta(db, lead: Lead, texto: str) -> dict:
    regras = classificar_por_regras(texto)
    # recusa educada ("Agradecemos o contato, mas não temos interesse") é de gente: vale a recusa, não a frase de robô
    if robo_com_certeza(texto) or not recusa_ou_sai(texto) and not pedido_de_saida.fala_em_sair(texto) and _rajada_de_mensagens(db, lead):
        regras.update(classe=config.CLASSE_AUTOMATICA, interesse="nenhum", fonte="regras",
                      resumo="Resposta automática (robô/chatbot ou ausência) do lado da empresa.",
                      proximo_passo="Nada: a SDR não responde robô; a sequência continua")
        return regras
    if regras["classe"] == "OPT-OUT" or mensagens.pede_opt_out(texto):
        regras["classe"] = "OPT-OUT"
        return regras  # pedido de saída é respeitado sem depender da IA
    if not ia.disponivel():
        return regras
    ultimas = db.execute(select(Mensagem).where(Mensagem.lead_id == lead.id, Mensagem.direcao == "saida")
                         .order_by(Mensagem.criado_em.desc()).limit(2)).scalars().all()
    pedido = (
        "Classifique a resposta de um possível parceiro a uma prospecção de uma Autoridade de Registro de "
        "certificados digitais.\n"
        f"Classes possíveis: {', '.join(config.CLASSES_RESPOSTA)}.\n"
        f"Use {config.CLASSE_AUTOMATICA} quando a mensagem for de robô/chatbot/URA/ausência (ex.: 'recebemos sua "
        "mensagem, aguarde', menu de opções, horário de atendimento), e não de uma pessoa. Quem pergunta se fala com um robô, ou "
        "avisa que está de férias e pede para chamar depois, é uma pessoa.\n"
        "Use OPT-OUT só quando a pessoa pede para não receber mais mensagens, sair da lista ou ter o contato apagado, mesmo com uma "
        "frase de robô junto. A palavra 'sair' em outro assunto ('quanto vai sair o A1?', 'vou sair agora, me liga amanhã', 'quando "
        "sair o certificado') e a opção 'sair' do menu de um robô não são esse pedido.\n"
        f"Use {config.CLASSE_CHAMAR_DEPOIS} quando ela não recusa, mas pede para falar em outra época (ex.: 'me chama mês "
        "que vem', 'me procura em março'). Se marcou para já (hoje, amanhã), é QUER LIGAÇÃO ou QUER REUNIÃO.\n"
        "resumo: 1–2 frases para o time humano (só com o que a pessoa disse e o que sabemos da empresa). "
        "pergunta_basica: se a pessoa fez uma pergunta simples (o que é a empresa, como funciona, como valida), copie a "
        "pergunta; senão vazio. contato_indicado: se indicou outra pessoa/contato, copie; senão vazio.\n\n"
        f"EMPRESA: {lead.empresa} ({lead.categoria.nome if lead.categoria else 'sem categoria'}).\n"
        f"NOSSAS ÚLTIMAS MENSAGENS: {' | '.join(m.corpo[:400] for m in ultimas) or '-'}\n"
        f"RESPOSTA DA PESSOA: \"\"\"{texto[:2000]}\"\"\"")
    try:
        dados = ia.perguntar(db, pedido, ESQUEMA_RESPOSTA, max_tokens=1500)
        dados["fonte"] = "ia"
        if dados["classe"] == config.CLASSE_AUTOMATICA and pedido_de_saida.fala_em_sair(texto):
            dados["classe"] = "RESPOSTA INDEFINIDA"  # na dúvida uma pessoa lê: para um robô a sequência continuaria
        return dados
    except ia.ErroDaIA as erro:
        log.warning("Classificação por IA falhou: %s", erro)
        return regras


def resposta_da_base(db, pergunta: str, ar: int | None) -> str:
    """Resposta da base de conhecimento da marca `ar` para perguntas básicas (por palavras em comum). Quem chama diz a
    marca: as respostas que chegam são tratadas em segundo plano, onde a sessão vê a base de todas."""
    if not pergunta:
        return ""
    palavras = {p for p in re.split(r"\W+", util.chave_texto(pergunta)) if len(p) > 3}
    melhor, pontos = "", 0
    for item in db.execute(select(Conhecimento).where(Conhecimento.ativa.is_(True),
                                                      Conhecimento.tenant_id == ar)).scalars():
        comuns = len(palavras & {p for p in re.split(r"\W+", util.chave_texto(item.pergunta)) if len(p) > 3})
        if comuns > pontos:
            melhor, pontos = item.resposta, comuns
    return melhor if pontos >= 1 else ""


# "agora não" não é um não: quem diz isso não quer ouvir que alguém vai ligar
_AGORA_NAO = re.compile(r"\b(?:agora (?:ainda )?nao|nao agora|(?:no|nesse|neste) momento(?: ainda)? nao|por enquanto(?: ainda)? nao|"
                        r"nao (?:e|seria) (?:o|um bom) momento|(?:em )?outro momento|(?:estou|estamos|to) sem tempo|mais para frente)\b")


def resposta_sugerida(db, lead: Lead, analise: dict, ar: int | None = None, texto_dele: str = "") -> str:
    """O que a SDR responde. Nunca negocia: interesse → transfere para o time humano. `ar`: a marca que escreveu para
    ele, quando pode não ser a do lead. `texto_dele`: a mensagem do lead."""
    from .agenda_horarios import horarios_livres, texto_horarios

    classe = analise["classe"]
    nome = util.primeiro_nome(lead.responsavel)
    ola = f"{nome}, " if nome else ""
    if classe == "OPT-OUT":
        return "Combinado, não enviaremos mais mensagens. Obrigado pelo retorno!"
    if classe == "SEM INTERESSE":
        return "Entendido, obrigado pelo retorno! Se no futuro fizer sentido, fico à disposição."
    if classe == "NÃO É RESPONSÁVEL":
        return f"Obrigado, {ola}e desculpe o incômodo! Com quem posso falar sobre parcerias comerciais aí na empresa?"
    if classe in ("PEDIU PARA ENVIAR E-MAIL", "PEDIU PARA ENVIAR WHATSAPP"):
        return "Combinado! Nosso time comercial vai te enviar os detalhes por lá. Obrigado!"
    if classe == config.CLASSE_CHAMAR_DEPOIS:  # sem outra pergunta: ele já disse quando
        return "Combinado! Voltamos a falar mais para frente, então. Obrigado pelo retorno!"
    if classe in config.CLASSES_QUENTES:
        base = resposta_da_base(db, analise.get("pergunta_basica", ""), ar or lead.tenant_id)
        texto = (base + "\n\n" if base and classe == "QUER SABER MAIS" else "") + TEXTO_HANDOFF
        responsavel = lead.vendedor or lead.humano
        if classe == "QUER REUNIÃO" and responsavel:
            horarios = horarios_livres(db, responsavel, quantidade=3)
            if horarios:
                texto = ("Perfeito! Posso agendar uma conversa rápida com nosso time para explicar a parceria e as "
                         f"condições comerciais. Tenho estes horários: {texto_horarios(horarios)}. Algum fica bom?")
        return texto
    if classe == "JÁ POSSUI PARCEIRO":
        return ("Que bom que vocês já têm isso resolvido! Muitos parceiros trabalham com mais de uma opção. Posso pedir "
                "para alguém do nosso time te mostrar em poucos minutos como funciona o nosso controle de renovações?")
    if _AGORA_NAO.search(util.chave_texto(texto_dele)):
        return "Sem problema, obrigado pelo retorno! Fico à disposição por aqui quando fizer sentido para vocês."
    return "Obrigado pelo retorno! Vou pedir para alguém do nosso time comercial falar com você."


def ultima_mensagem_enviada(db, lead_id: int) -> Mensagem | None:
    return db.execute(select(Mensagem).where(Mensagem.lead_id == lead_id, Mensagem.direcao == "saida",
                                             Mensagem.angulo != "resposta", Mensagem.status.in_(mensagens.ENVIADAS))
                      .order_by(Mensagem.criado_em.desc(), Mensagem.id.desc()).limit(1)).scalars().first()


# Mensagem só de mídia, como o WhatsApp Leads entrega ("[áudio]", "[imagem] legenda" tem texto e é classificada)
SO_MIDIA = re.compile(r"^\[(áudio|imagem|vídeo|documento|figurinha|contato|localização)\]$")
NOME_DA_MIDIA = {"áudio": "um áudio", "imagem": "uma imagem", "vídeo": "um vídeo", "documento": "um documento",
                 "figurinha": "uma figurinha", "contato": "um contato", "localização": "uma localização"}


def parceiro_do_lead(db, lead: Lead) -> Parceiro | None:
    return db.execute(select(Parceiro).where(Parceiro.lead_id == lead.id).limit(1)).scalars().first()


def _registrar_entrada(db, lead: Lead, texto: str, canal: str, usuario, id_externo: str = "",
                       modo: str = "manual") -> Mensagem | None:
    """Guarda a mensagem recebida e marca a última enviada como respondida. Devolve a última enviada."""
    enviada = ultima_mensagem_enviada(db, lead.id)
    if enviada:
        enviada.respondida = True
    entrada = mensagens.registrar(db, lead.id, canal, texto, usuario, status="recebida", id_externo=id_externo, modo=modo)
    entrada.direcao = "entrada"
    entrada.campanha_id = enviada.campanha_id if enviada else None
    entrada.categoria_id = lead.categoria_id
    return enviada


def com_humano(lead: Lead) -> bool:
    """Alguém da equipe já cuida do lead (assumiu, reunião, negociação ou já é parceiro)."""
    return bool(lead.humano_id) or lead.etapa >= config.ETAPA_DO_STATUS["Humano assumiu"]


def contato_frio(db, lead: Lead) -> bool:
    """WhatsApp para quem nunca conversou com a MS: não autorizou, nunca respondeu de verdade (resposta de robô não
    conta), não é parceiro e ninguém da equipe cuida dele. Estes contam no teto de frios de cada número."""
    from . import campanhas

    return not (campanhas.whatsapp_liberado(db, lead) or lead.parceiro_id or com_humano(lead))


def processar_resposta(db, lead: Lead, texto: str, canal: str, usuario: Usuario | None = None,
                       registrar_entrada: bool = True, id_externo: str = "", conexao: str = "") -> dict:
    """Registra e interpreta a resposta do lead. Interesse → para tudo e entrega ao humano. `conexao`: por onde chegou
    a resposta de WhatsApp ("oficial:<phone_number_id>" ou um número QR), para o SAIR olhar o aviso dessa conversa.
    Mensagens que chegam sozinhas (usuario=None) de parceiros ou de leads com alguém da equipe não passam pela
    IA: só registram e avisam. Mensagem só de mídia (áudio, imagem...) não é classificada às cegas."""
    if usuario is None:
        parceiro = parceiro_do_lead(db, lead)
        if parceiro or com_humano(lead):
            return _mensagem_para_o_humano(db, lead, texto, canal, registrar_entrada, id_externo, parceiro)
        midia = SO_MIDIA.match((texto or "").strip())
        if midia:
            return _so_midia(db, lead, texto, canal, registrar_entrada, id_externo, midia.group(1))
    analise = classificar_resposta(db, lead, texto)
    classe = analise["classe"]
    if classe == config.CLASSE_AUTOMATICA:
        return _resposta_de_robo(db, lead, texto, canal, usuario, registrar_entrada, analise, id_externo)
    if registrar_entrada:
        enviada = _registrar_entrada(db, lead, texto, canal, usuario, id_externo)
    else:
        enviada = ultima_mensagem_enviada(db, lead.id)
        if enviada:
            enviada.respondida = True
    lead.ultimo_contato = agora()
    lead.classificacao_resposta = classe
    historico(db, lead.id, "resposta", f"Resposta ({classe}): {texto[:1500]}", usuario, canal)
    if lead.etapa < 2:
        mudar_status(db, lead, "Respondeu", usuario)
    cancelar_tarefas_de_prospeccao(db, lead.id, "o lead respondeu")
    # no WhatsApp, o lead já é o da marca do número que recebeu; por e-mail, vale a marca da campanha a que ele
    # respondeu: as de antes de 22/12/2026 podiam usar a ficha de outra marca
    campanha = db.get(Campanha, enviada.campanha_id) if canal == "email" and enviada and enviada.campanha_id else None
    analise["resposta_sugerida"] = resposta_sugerida(db, lead, analise, campanha.tenant_id if campanha else None, texto)
    analise["oportunidade_id"] = None
    if classe == "OPT-OUT":
        from . import renovacao

        # SAIR em resposta a um aviso de renovação: param só os avisos daquela renovação (pedido da Maria em
        # 26/11/2026, "SAIR só do certificado"); os certificados que vencerem depois continuam recebendo aviso. Vale o
        # aviso do canal da resposta (o e-mail do aviso não é a mensagem a que ele respondeu no WhatsApp) e da mesma
        # conversa (número oficial ou números QR, revisão de 05/12/2026)
        if not renovacao.sair_dos_avisos(db, lead, "respondeu SAIR", canal=canal, conexao=conexao):
            registrar_opt_out(db, lead, usuario, "pediu na resposta")
            mudar_status(db, lead, "Perdido", usuario, "Opt-out")
    elif classe == "SEM INTERESSE":
        mudar_status(db, lead, "Perdido", usuario, "Sem interesse")
    else:
        if classe in ("PEDIU PARA ENVIAR E-MAIL", "PEDIU PARA ENVIAR WHATSAPP"):
            lead.canal_preferido = "email" if "E-MAIL" in classe else "whatsapp"
        quente = classe in config.CLASSES_QUENTES
        if quente:
            lead.demonstrou_interesse = True
            if lead.etapa < config.ETAPA_DO_STATUS["Interessado"]:  # nunca volta uma etapa
                mudar_status(db, lead, "Interessado", usuario)
        lead.automacao_pausada = True
        oportunidade = criar_oportunidade(db, lead, analise, texto, canal, enviada, "quente" if quente else "morna")
        analise["oportunidade_id"] = oportunidade.id
    historico(db, lead.id, "ia", f"Classificação: {classe} · interesse {analise.get('interesse')} · "
                                 f"próximo passo: {analise.get('proximo_passo')}\nResposta sugerida: "
                                 f"{analise['resposta_sugerida']}", None)
    from . import score

    score.atualizar(db, lead)
    return analise


def _mensagem_para_o_humano(db, lead: Lead, texto: str, canal: str, registrar_entrada: bool, id_externo: str,
                            parceiro: Parceiro | None) -> dict:
    """Parceiro ou lead com alguém da equipe: a IA não classifica, não responde e não mexe na etapa (ex.: "cancelar
    a indicação do João" não pode virar opt-out). Só registra e avisa quem cuida (1 aviso a cada 2 horas por lead,
    fora pedidos para parar, que avisam sempre)."""
    from datetime import timedelta

    if registrar_entrada:
        # a automação dele não é ele escrevendo de novo: não entra nas listas nem paga leitura da IA
        dele = db.execute(select(Mensagem.corpo).where(Mensagem.lead_id == lead.id, Mensagem.status == "recebida")
                          .order_by(Mensagem.id.desc()).limit(50)).scalars().all() if e_resposta_automatica(texto) else []
        robo = so_robo(texto, util.chave_texto(texto) in map(util.chave_texto, dele))
        _registrar_entrada(db, lead, texto, canal, None, id_externo, modo="robo" if robo else "manual")
    lead.ultimo_contato = agora()
    quem = f"Parceiro {parceiro.escritorio}" if parceiro else lead.empresa
    historico(db, lead.id, "resposta", f"Mensagem recebida (a IA não respondeu: {'é parceiro' if parceiro else 'lead com a equipe'}): "
                                       f"{texto[:1500]}", None, canal)
    link = f"/leads/{lead.id}"
    pede_para_parar = mensagens.pede_opt_out(texto)
    recente = db.execute(select(Notificacao.id).where(Notificacao.link == link,
                                                      Notificacao.criado_em >= agora() - timedelta(hours=2))
                         .limit(1)).first()
    if pede_para_parar or not recente:
        aviso = f"💬 {quem} mandou mensagem ({'e-mail' if canal == 'email' else canal})"
        if pede_para_parar:
            aviso += ": parece pedir para parar de receber mensagens. Confira e, se for o caso, marque o opt-out"
        notificar(db, lead, aviso, link)
    return {"classe": "", "interesse": "", "resposta_sugerida": "", "oportunidade_id": None, "com_humano": True}


def _so_midia(db, lead: Lead, texto: str, canal: str, registrar_entrada: bool, id_externo: str, tipo: str) -> dict:
    """Só áudio/imagem/documento: ninguém sabe o que diz. A sequência para, sem resposta automática, e nasce uma
    oportunidade para alguém ouvir/ver no WhatsApp e responder."""
    enviada = (_registrar_entrada(db, lead, texto, canal, None, id_externo) if registrar_entrada
               else ultima_mensagem_enviada(db, lead.id))
    lead.ultimo_contato = agora()
    nome = NOME_DA_MIDIA.get(tipo, "um arquivo")
    historico(db, lead.id, "resposta", f"O lead mandou {nome}: a IA não classifica nem responde. Confira no WhatsApp.",
              None, canal)
    if lead.etapa < 2:
        mudar_status(db, lead, "Respondeu", None)
    cancelar_tarefas_de_prospeccao(db, lead.id, f"o lead mandou {nome}")
    lead.automacao_pausada = True
    verbo = "Ouvir o áudio" if tipo == "áudio" else f"Ver {nome}"
    analise = {"classe": "RESPOSTA INDEFINIDA", "interesse": "", "objecoes": [], "resposta_sugerida": "",
               "resumo": f"O lead respondeu com {nome}. A IA não abre arquivos: {verbo.lower()} no WhatsApp antes "
                         "de responder (pode ser interesse, dúvida ou pedido para parar).",
               "proximo_passo": f"{verbo} no WhatsApp e responder"}
    if lead.classificacao_resposta not in config.CLASSES_QUENTES:  # o interesse que ele já mostrou continua valendo; a
        lead.classificacao_resposta = analise["classe"]  # recusa de antes não vale para o que ninguém ouviu
    analise["oportunidade_id"] = criar_oportunidade(db, lead, analise, texto, canal, enviada, "morna").id
    return analise


def _resposta_de_robo(db, lead: Lead, texto: str, canal: str, usuario, registrar_entrada: bool, analise: dict,
                      id_externo: str = "") -> dict:
    """Robô/chatbot/ausência respondeu: só registra. Sem resposta da SDR, sem oportunidade e a sequência continua
    (a próxima mensagem pode chegar numa pessoa)."""
    if registrar_entrada:
        enviada = ultima_mensagem_enviada(db, lead.id)
        entrada = mensagens.registrar(db, lead.id, canal, texto, usuario, status="recebida", id_externo=id_externo,
                                      modo="robo")  # "robo": não conta como conversa (não libera WhatsApp sozinho)
        entrada.direcao = "entrada"
        entrada.campanha_id = enviada.campanha_id if enviada else None
        entrada.categoria_id = lead.categoria_id
    historico(db, lead.id, "resposta", f"Resposta automática (robô/ausência), ignorada pela SDR: {texto[:500]}",
              usuario, canal)
    analise["resposta_sugerida"] = ""  # nunca responder robô (evita conversa de robô com robô)
    analise["oportunidade_id"] = None
    analise["automatica"] = True
    return analise


def criar_oportunidade(db, lead: Lead, analise: dict, texto: str, canal: str, enviada: Mensagem | None,
                       temperatura: str) -> Oportunidade:
    aberta = db.execute(select(Oportunidade).where(Oportunidade.lead_id == lead.id, Oportunidade.status == "nova")
                        .order_by(Oportunidade.criado_em.desc()).limit(1)).scalars().first()
    if aberta:  # o lead mandou mais mensagens: junta na mesma oportunidade (sem cartão repetido)
        aberta.resposta = (aberta.resposta + "\n---\n" + texto)[-3000:]
        aberta.resumo = analise.get("resumo", "")[:2000] or aberta.resumo
        aberta.classificacao, aberta.interesse = analise["classe"], analise.get("interesse", "") or aberta.interesse
        aberta.proximo_passo = analise.get("proximo_passo", "")[:250] or aberta.proximo_passo
        if temperatura == "quente" and aberta.temperatura != "quente":
            aberta.temperatura = "quente"
            notificar(db, lead, f"🔥 NOVO LEAD QUENTE: {lead.empresa} ({analise['classe'].lower()})",
                      f"/oportunidades#op-{aberta.id}", equipe_toda=True)
        return aberta
    oportunidade = Oportunidade(
        lead_id=lead.id, temperatura=temperatura, classificacao=analise["classe"], canal=canal,
        mensagem_enviada=enviada.corpo if enviada else "", resposta=texto[:3000],
        resumo=analise.get("resumo", "")[:2000], objecoes=", ".join(analise.get("objecoes", []))[:500],
        interesse=analise.get("interesse", ""), proximo_passo=analise.get("proximo_passo", "")[:250],
    )
    db.add(oportunidade)
    db.flush()
    emoji = "🔥 NOVO LEAD QUENTE" if temperatura == "quente" else "Nova resposta para analisar"
    notificar(db, lead, f"{emoji}: {lead.empresa} ({analise['classe'].lower()})", f"/oportunidades#op-{oportunidade.id}",
              equipe_toda=True)
    return oportunidade


def _da_mesma_ar(db, pessoas: list[Usuario], lead: Lead | Campanha) -> list[Usuario]:
    """Só as pessoas da AR do lead ou da campanha (white label: o aviso traz o nome dele). O Admin Master, que é da
    plataforma (sem AR), conta na AR MS, onde ficam os leads dele (ars.PADRAO); lead sem AR também conta como da MS."""
    from . import ars
    from .modelos import Tenant

    ar_ms = db.execute(select(Tenant.id).where(Tenant.slug == ars.PADRAO["do_master"])).scalar()
    ar_do_lead = lead.tenant_id if lead.tenant_id is not None else ar_ms
    if ar_do_lead is None:  # instalação sem ARs
        return list(pessoas)
    return [u for u in pessoas if (u.tenant_id if u.tenant_id is not None or not u.master else ar_ms) == ar_do_lead]


def destinatarios(db, lead: Lead) -> list[Usuario]:
    """Quem cuida do lead: quem assumiu, senão o vendedor dele, senão os administradores e gestores da AR do lead
    (antes iam os de todas as ARs, e o nome da empresa aparecia no aviso de outra AR)."""
    for uid in (lead.humano_id, lead.vendedor_id):  # quem assumiu o lead; senão o vendedor dele
        dono = db.get(Usuario, uid) if uid else None
        if dono and dono.ativo:
            return [dono]
    return chefes(db, lead)


def chefes(db, lead: Lead) -> list[Usuario]:
    """Os administradores e gestores da AR do lead."""
    return _da_mesma_ar(db, db.execute(select(Usuario).where(
        Usuario.perfil.in_(["admin", "gestor"]), Usuario.ativo.is_(True)).order_by(Usuario.id)).scalars().all(), lead)


def equipe_do_lead(db, lead: Lead) -> list[Usuario]:
    """A equipe toda da AR do lead que vê as Oportunidades: recebe o aviso de resposta nova (pedido da Maria em
    16/11/2026, "avisar todos": quem estiver livre atende rápido). Parceiros (portal) e as outras ARs ficam de fora."""
    from . import autorizacao

    pessoas = db.execute(select(Usuario).where(Usuario.ativo.is_(True)).order_by(Usuario.id)).scalars().all()
    return [u for u in _da_mesma_ar(db, pessoas, lead) if autorizacao.pode(u, "oportunidades.ver")]


def notificar(db, lead: Lead, texto: str, link: str, equipe_toda: bool = False) -> None:
    """Aviso no sininho para quem cuida do lead (destinatarios) e, com equipe_toda, para a equipe toda da AR (resposta
    nova nas Oportunidades). O e-mail (configuração notificar_por_email) continua indo só para quem cuida do lead, para
    não encher a caixa de todos."""
    from .integracoes import email_smtp

    responsaveis = destinatarios(db, lead)
    pessoas = {u.id: u for u in responsaveis}
    if equipe_toda:
        for u in equipe_do_lead(db, lead):
            pessoas.setdefault(u.id, u)
    for usuario in pessoas.values():
        db.add(Notificacao(usuario_id=usuario.id, texto=texto[:300], link=link))
    if ler_config(db, "notificar_por_email") == "1" and email_smtp.configurado():
        for usuario in responsaveis:
            try:
                email_smtp.enviar(usuario.email, texto[:150], f"{texto}\n\nAbra no sistema: {config.URL_PUBLICA}{link}",
                                  com_rodape=False)
            except email_smtp.ErroEmail as erro:
                log.warning("Aviso por e-mail falhou: %s", erro)


def avisos_resolvidos(db, ids_oportunidades) -> None:
    """Alguém atendeu ou descartou a resposta: o aviso dela sai do sininho de todos (a equipe toda foi avisada; resolvida
    por uma pessoa, ninguém mais precisa correr para ela)."""
    links = [f"/oportunidades#op-{i}" for i in ids_oportunidades if i]
    if links:
        db.execute(update(Notificacao).where(Notificacao.link.in_(links), Notificacao.lida.is_(False))
                   .values(lida=True).execution_options(sem_filtro_de_ar=True, synchronize_session=False))


# ---------------------------------------------------------------- Handoff humano

def _equipe_cuida(db, lead: Lead, usuario: Usuario, motivo: str, resultado: str) -> tuple[int, int]:
    """Uma pessoa da equipe cuida da resposta: a automação do lead para na hora (tarefas automáticas e rascunhos
    cancelados), o lead passa para "Humano assumiu" (as próximas mensagens dele não passam pela IA) e as oportunidades
    dele saem das Novas (status "assumida", que a tela chama de Atendida, por esta pessoa).
    Devolve (tarefas canceladas, oportunidades que saíram das Novas)."""
    lead.automacao_pausada = True
    canceladas = cancelar_tarefas_de_prospeccao(db, lead.id, motivo)
    from .leads_servico import aviso_de_certificado_novo, ondas_ja_avisadas

    avisadas = ondas_ja_avisadas(db, lead.id)
    for t in db.execute(select(Tarefa).where(Tarefa.lead_id == lead.id, Tarefa.status == "rascunho")).scalars():
        if aviso_de_certificado_novo(t, avisadas):
            continue  # aviso de renovação de um certificado novo (outra campanha): continua (26/11/2026)
        t.status, t.concluida_em, t.resultado = "cancelada", agora(), resultado
    if lead.etapa < 4 and not lead.perdido:
        mudar_status(db, lead, "Humano assumiu", usuario)
    resolvidas = []
    for op in db.execute(select(Oportunidade).where(Oportunidade.lead_id == lead.id,
                                                    Oportunidade.status == "nova")).scalars():
        op.status, op.responsavel_id, op.assumida_em = "assumida", usuario.id, agora()
        resolvidas.append(op.id)
    avisos_resolvidos(db, resolvidas)
    from . import memoria

    memoria.passar_retorno(db, lead)  # o "me chama mês que vem" dele fica com quem cuida agora
    return canceladas, len(resolvidas)


def assumir_lead(db, lead: Lead, usuario: Usuario) -> None:
    """O humano assume (botão "Assumir lead" da ficha e reunião marcada): vira o responsável pelo lead e toda
    automação deste lead para imediatamente."""
    lead.humano_id = usuario.id
    if lead.vendedor_id is None:
        lead.vendedor_id = usuario.id
    canceladas, _ = _equipe_cuida(db, lead, usuario, f"{usuario.nome} assumiu o lead", "Lead assumido por humano")
    historico(db, lead.id, "sistema", f"{usuario.nome} assumiu o lead. Automação parada ({canceladas} tarefas "
                                      f"automáticas canceladas).", usuario)


def anotar_resultado(db, op: Oportunidade, resultado: str, usuario: Usuario, viu: str = "") -> None:
    """No que deu a resposta atendida (config.RESULTADOS_ATENDIMENTO; vazio = ainda conversando). Vale para a conversa até onde
    a equipe respondeu, com a última palavra dele logo depois ("ok, vou ver"); no "Não quis", só se ela estava na tela (`viu`, a
    hora dela) de quem anotou. O que ele escreveu além disso continua esperando alguém. Num atendimento antigo, não mexe na
    conversa do mais novo. "Não quis" cancela o retorno que ele tinha pedido nessa conversa; trocar o resultado devolve. A nota
    do lead acompanha."""
    from datetime import timedelta

    from . import memoria

    if op.motivo == resultado:
        return
    nao_quis = resultado == config.RESULTADO_NAO_QUIS
    if op.motivo == config.RESULTADO_NAO_QUIS:
        memoria.desfizeram(db, op)
    op.motivo, op.motivo_em = resultado, None
    mais_novo = select(Oportunidade.id).where(Oportunidade.lead_id == op.lead_id, Oportunidade.id > op.id).limit(1)
    if resultado and not db.execute(mais_novo).first():
        dele, nossa = memoria._ultimas(db, [op.lead])[op.lead_id][:2]
        ate = max((x for x in (op.assumida_em, nossa) if x), default=agora())
        op.motivo_em = agora()
        if dele and dele > ate and not (viu == dele.isoformat() if nao_quis
                                        else dele <= ate + timedelta(days=memoria.CONVERSA_NOVA)):
            op.motivo_em = ate
        m = memoria.da(db, op.lead) if nao_quis else None
        # o dia que ele pediu em outra conversa, semanas depois deste atendimento, continua valendo
        ate = min(op.motivo_em, (op.assumida_em or op.motivo_em) + timedelta(days=memoria.CONVERSA_NOVA))
        if nao_quis and (m is None or m.retorno_pedido_em is None or m.retorno_pedido_em <= ate):
            memoria.cancelar_retorno(db, op.lead_id, memoria.NAO_QUIS)
    memoria.refazer_nota(db, op.lead, memoria.da(db, op.lead))
    historico(db, op.lead_id, "sistema", f"Resultado do atendimento: {resultado or 'ainda conversando'} ({usuario.nome}).",
              usuario)


def marcar_atendida(db, lead: Lead, usuario: Usuario) -> int:
    """Botão "Marcar como atendido" (Oportunidades e Painel). Pedido da Maria em 16/11/2026: a resposta é da equipe
    toda, ninguém "assume" o lead; quem atendeu o cliente tira a resposta das Novas e o responsável pelo lead continua
    o mesmo. Devolve quantas oportunidades saíram das Novas."""
    canceladas, oportunidades = _equipe_cuida(db, lead, usuario, f"{usuario.nome} atendeu o lead",
                                              "Lead atendido pela equipe")
    historico(db, lead.id, "sistema", f"{usuario.nome} marcou a resposta como atendida. Automação parada "
                                      f"({canceladas} tarefas automáticas canceladas).", usuario)
    return oportunidades


def resumo_handoff(db, lead: Lead) -> dict:
    """Tudo o que o humano precisa saber ao assumir."""
    op = db.execute(select(Oportunidade).where(Oportunidade.lead_id == lead.id)
                    .order_by(Oportunidade.criado_em.desc()).limit(1)).scalars().first()
    enviada = ultima_mensagem_enviada(db, lead.id)
    return {
        "nome": lead.responsavel or "não identificado", "empresa": lead.empresa,
        "categoria": lead.categoria.nome if lead.categoria else "-", "site": lead.site or "-",
        "cidade": f"{lead.cidade}/{lead.estado}".strip("/"), "responsavel": lead.responsavel or "-",
        "score": lead.score, "fit": lead.fit, "motivo": lead.motivo_potencial or (lead.categoria.motivo if lead.categoria else ""),
        "mensagem_enviada": (op.mensagem_enviada if op else "") or (enviada.corpo if enviada else ""),
        "resposta": op.resposta if op else "", "resumo": op.resumo if op else "",
        "objecoes": op.objecoes if op else "", "interesse": op.interesse if op else "",
        "proximo_passo": op.proximo_passo if op else "", "classificacao": op.classificacao if op else "",
        **origem_do_contato(db, lead, enviada, op),
    }


def origem_do_contato(db, lead: Lead, enviada: Mensagem | None, op: Oportunidade | None) -> dict:
    """De onde veio a resposta: campanha, dono da campanha, canal, por qual número/e-mail saiu e quando."""
    from .modelos import ConexaoWhatsApp

    campanha = db.get(Campanha, enviada.campanha_id) if enviada and enviada.campanha_id else None
    dono = db.get(Usuario, campanha.usuario_id) if campanha and campanha.usuario_id else None
    quem_enviou = db.get(Usuario, enviada.usuario_id) if enviada and enviada.usuario_id else None
    canal = (op.canal if op and op.canal else "") or (enviada.canal if enviada else "")
    saiu_por = ""
    if enviada and enviada.conexao:
        if canal == "whatsapp" and enviada.conexao.startswith("oficial:"):
            saiu_por = "WhatsApp oficial (API da Meta)"
        elif canal == "whatsapp":
            conexao = db.get(ConexaoWhatsApp, enviada.conexao)  # (dentro de uma marca, só acha os dela)
            existe = conexao or db.execute(select(ConexaoWhatsApp.id).where(ConexaoWhatsApp.id == enviada.conexao)
                                           .execution_options(sem_filtro_de_ar=True)).scalar()
            saiu_por = (conexao.nome if conexao and conexao.nome
                        else "um número de outra marca" if existe else "um número removido")
        else:
            saiu_por = enviada.conexao.split(":", 1)[-1]  # conta de e-mail ("u3:fulano@..." → "fulano@...")
    return {
        "campanha_id": campanha.id if campanha else None,
        "campanha_nome": campanha.nome if campanha else "",
        "campanha_dono": dono.nome if dono else "",
        "enviado_por": (quem_enviou.nome if quem_enviou else "") or (dono.nome if dono else "IA SDR (automático)"),
        "canal": canal,
        "canal_nome": {"whatsapp": "WhatsApp", "email": "E-mail", "linkedin": "LinkedIn"}.get(canal, canal or "-"),
        "saiu_por": saiu_por,
        "enviada_em": enviada.criado_em if enviada else None,
        "vendedor": lead.vendedor.nome if lead.vendedor else "",
    }


def automacao_ativa(lead: Lead) -> bool:
    return not (lead.automacao_pausada or lead.opt_out or lead.anonimizado or lead.perdido or lead.etapa >= 2)


def recebe_automatico(lead: Lead | None, tarefa: Tarefa | None = None) -> bool:
    """O lead recebe a mensagem automática deste toque? Aviso de renovação (pedido da Maria em 26/11/2026: "se eu mandei
    746, é para você criar campanha para os 746 certificados, tanto de CPF quanto de CNPJ"): todo cliente da planilha,
    menos quem pediu SAIR (ou foi anonimizado), mesmo atendido por alguém da equipe, que já respondeu ou marcado como
    Perdido. Quem responde, é assumido ou é encerrado tem os avisos pendentes cancelados na hora
    (leads_servico.cancelar_tarefas_de_prospeccao): o aviso que ainda existe é de um certificado que ninguém tratou.
    Os outros toques: automacao_ativa."""
    if lead is None:
        return False
    from .renovacao import ANGULOS as AVISOS_DE_RENOVACAO

    if tarefa is not None and tarefa.campanha_id and tarefa.angulo in AVISOS_DE_RENOVACAO:
        return not (lead.opt_out or lead.anonimizado)
    return automacao_ativa(lead)


# ---------------------------------------------------------------- WhatsApp conectado (WhatsApp Leads)

class EnvioRecusado(Exception):
    """Motivo pronto para mostrar na tela."""


SEM_WHATSAPP = ("O campo WhatsApp desta empresa está em branco: cadastre o número na ficha dela e a mensagem "
                "fica liberada para envio.")


def enviar_whatsapp_conectado(db, texto: str, usuario: Usuario | None, lead: Lead | None = None,
                              telefone: str = "", nome: str = "", tarefa: Tarefa | None = None,
                              conexao: str | None = None) -> Mensagem:
    """Envia UMA mensagem pelo WhatsApp conectado no WhatsApp Leads (clique de uma pessoa ou fila da IA SDR).
    Sai pelo número do responsável pelo lead (app/conexoes.py). Aplica as regras daqui (opt-out, frequência,
    limites) antes de colocar na fila de lá."""
    from . import conexoes
    from .integracoes import whatsapp_leads
    from .leads_servico import registrar_contato

    from . import marca

    texto = (texto or "").strip()
    if not texto:
        raise EnvioRecusado("A mensagem está vazia.")
    texto = marca.aplicar(texto, usuario or (lead.vendedor if lead is not None else None),
                          conexoes.marca_do_envio(db, lead, tarefa))
    from . import textos_prontos

    if textos_prontos.do_ritmo(tarefa):  # ritmo humanizado: "Olá, bom dia/boa tarde/boa noite!" pela hora em que o
        # WhatsApp Leads manda (fora do horário dele, a mensagem espera a manhã)
        texto = textos_prontos.com_a_saudacao_da_hora(texto, textos_prontos.hora_do_whatsapp())
    if lead is not None:
        if tarefa is not None and tarefa.campanha_id and not (lead.whatsapp or "").strip():
            # pedido da Maria: toque de campanha só sai com o campo WhatsApp preenchido (nada de usar o fixo)
            raise EnvioRecusado(SEM_WHATSAPP)
        telefone = lead.whatsapp or lead.telefone
        nome = lead.responsavel or lead.empresa
    if not telefone:
        raise EnvioRecusado("Este contato não tem WhatsApp/telefone cadastrado.")
    bloqueio = mensagens.bloqueio_de_envio(db, lead, "whatsapp", tarefa.campanha_id if tarefa else None)
    if bloqueio:
        raise EnvioRecusado(bloqueio)
    if textos_prontos.do_ritmo(tarefa):  # nos últimos 10 min do WhatsApp Leads, ele pode só mandar de manhã
        perto_do_fim = textos_prontos.perto_do_fim_do_whatsapp()
        if perto_do_fim:
            raise EnvioRecusado(perto_do_fim)
    if not conexao:
        try:
            conexao = conexoes.do_envio(db, lead, usuario, tarefa)  # o de quem é o disparo (nunca o de outra pessoa)
        except conexoes.SemNumero as erro:
            raise EnvioRecusado(str(erro)) from None
    bloqueio = mensagens.limite_do_numero(db, conexao)
    if not bloqueio and lead is not None and contato_frio(db, lead):
        bloqueio = mensagens.limite_de_frios(db, conexao)  # teto de contatos frios do número e pausa por SAIR
    if bloqueio:
        raise EnvioRecusado(bloqueio)
    from . import renovacao, visual

    imagem = visual.imagem_do_whatsapp(db, tarefa, lead)  # só para quem já conversou (proteção do número)
    # Renovação: a arte do aviso (a do site) vai para todos, também para quem nunca conversou (a Maria aceitou o
    # risco em 12/11/2026); quem desenha é o computador do WhatsApp Leads, com os dados do certificado (só pela ponte:
    # sem ela, sai só o texto)
    arte = None if imagem or not config.WHATSAPP_PONTE else renovacao.arte_do_toque(db, tarefa)
    try:
        id_externo = whatsapp_leads.enviar(telefone, nome, texto, db=db, conexao=conexao,
                                           midia_id=imagem.id if imagem else None, arte=arte)
    except whatsapp_leads.ErroWhatsAppLeads as erro:
        raise EnvioRecusado(str(erro)) from None
    msg = mensagens.registrar(db, lead.id if lead else None, "whatsapp", texto, usuario, modo="whatsapp-leads",
                              status="na_fila", tarefa_id=tarefa.id if tarefa else None, id_externo=str(id_externo),
                              campanha_id=tarefa.campanha_id if tarefa else None, angulo=tarefa.angulo if tarefa else "",
                              categoria_id=lead.categoria_id if lead else None,
                              assunto=(f"[com imagem: {imagem.nome}]"[:200] if imagem
                                       else "[com a arte do aviso de vencimento]" if arte else ""))
    msg.conexao = conexao
    if tarefa is not None:
        tarefa.status, tarefa.concluida_em, tarefa.resultado = "feita", agora(), "Enviada pelo WhatsApp conectado"
    if lead is not None:
        registrar_contato(db, lead, "whatsapp", "Mensagem enviada pelo WhatsApp conectado"
                          + (f" ({textos_prontos.nome_do_toque(tarefa.angulo, tarefa.acao)})" if tarefa else "") + ".",
                          usuario)
    return msg


def sincronizar_whatsapp_conectado(db) -> dict:
    """Busca no WhatsApp Leads: respostas dos parceiros (→ IA SDR), status dos envios e opt-outs."""
    from .banco import gravar_config, ler_config_int
    from .integracoes import whatsapp_leads

    if config.WHATSAPP_PONTE or not whatsapp_leads.configurado():
        return {"respostas": 0, "status": 0, "opt_out": 0}  # na nuvem as novidades chegam pela ponte
    desde = ler_config_int(db, "wl_ultimo_id", 0)
    try:
        dados = whatsapp_leads.novidades(desde)
    except whatsapp_leads.ErroWhatsAppLeads:
        return {"respostas": 0, "status": 0, "opt_out": 0}  # WhatsApp Leads fechado: tenta na próxima rodada
    resultado = aplicar_novidades_whatsapp(db, dados)
    gravar_config(db, "wl_ultimo_id", str(dados.get("ultimo_id", desde)))
    return resultado


def variantes_do_telefone(telefone: str) -> set[str]:
    """O WhatsApp às vezes entrega celulares antigos sem o nono dígito: o número com e sem ele."""
    numero = util.normalizar_telefone(telefone)
    if not numero:
        return set()
    candidatos = {numero}
    if len(numero) == 11 and numero[2] == "9":
        candidatos.add(numero[:2] + numero[3:])
    elif len(numero) == 10 and numero[2] in "6789":
        candidatos.add(numero[:2] + "9" + numero[2:])
    return candidatos


def leads_pelo_telefone(db, telefone: str, ar: int | None = None, limite: int | None = None,
                        conexao: str = "") -> list[Lead]:
    """Os leads com este telefone (WhatsApp ou fixo), do que recebeu o último WhatsApp ao que nunca recebeu (empate:
    o mais novo). `ar`: só os daquela AR (white label: duas ARs podem chamar a mesma empresa, decisão de 14/11/2026, e
    cada resposta é da AR que recebeu). O mesmo celular pode estar em vários leads da AR (as Empresas novas não juntam
    o celular do contador): a resposta é da empresa que recebeu a mensagem. Antes era a que o banco devolvesse
    primeiro, e a resposta cancelava os toques e abria a oportunidade na empresa errada (revisão de 04/12/2026).
    `conexao`: por onde a resposta chegou ("oficial:<phone_number_id>" ou um número QR). No celular, o número oficial
    e os números QR são conversas separadas: vem antes o lead que recebeu o último WhatsApp por essa conversa (como
    renovacao.aviso_respondido). Sem isso, a resposta às Empresas novas pelo número QR ia para o cliente da
    Renovação que recebeu depois o aviso pelo número oficial, e cancelava o lembrete dele (revisão de 05/12/2026)."""
    candidatos = variantes_do_telefone(telefone)
    if not candidatos:
        return []

    def ultimo_whatsapp(*filtros):
        return (select(func.max(Mensagem.criado_em)).where(
            Mensagem.lead_id == Lead.id, Mensagem.direcao == "saida", Mensagem.canal == "whatsapp",
            Mensagem.status.in_(mensagens.ENVIADAS), *filtros).correlate(Lead).scalar_subquery())

    ordem = []
    if conexao:
        pela_conversa = ultimo_whatsapp(Mensagem.conexao == conexao if conexao.startswith("oficial:")
                                        else ~func.coalesce(Mensagem.conexao, "").like("oficial:%"))
        ordem += [pela_conversa.is_(None), pela_conversa.desc()]
    qualquer = ultimo_whatsapp()
    consulta = (select(Lead).where(Lead.chave_whatsapp.in_(candidatos) | Lead.chave_telefone.in_(candidatos))
                .order_by(*ordem, qualquer.is_(None), qualquer.desc(), Lead.id.desc()))
    if ar:
        consulta = consulta.where(Lead.tenant_id == ar)
    if limite:
        consulta = consulta.limit(limite)
    return list(db.execute(consulta).scalars())


def lead_pelo_telefone(db, telefone: str, ar: int | None = None, conexao: str = "") -> Lead | None:
    achados = leads_pelo_telefone(db, telefone, ar, limite=1, conexao=conexao)
    return achados[0] if achados else None


def ar_da_conexao(db, conexao: str | None) -> int | None:
    """A AR do número do WhatsApp Leads que recebeu a mensagem (vazio: não se sabe)."""
    if not conexao:
        return None
    from .modelos import ConexaoWhatsApp

    return db.execute(select(ConexaoWhatsApp.tenant_id).where(ConexaoWhatsApp.id == conexao)
                      .execution_options(sem_filtro_de_ar=True)).scalar()


def lead_que_recebeu_por(db, telefone: str, conexao: str) -> Lead | None:
    """O lead deste telefone que recebeu o último WhatsApp por este número, de qualquer marca: quem responde ali fala
    da mensagem que recebeu por ele, mesmo que o número seja de outra marca que a do lead."""
    candidatos = variantes_do_telefone(telefone)
    if not candidatos or not conexao:
        return None
    return db.execute(select(Lead).join(Mensagem, Mensagem.lead_id == Lead.id).where(
        Lead.chave_whatsapp.in_(candidatos) | Lead.chave_telefone.in_(candidatos), Mensagem.conexao == conexao,
        Mensagem.direcao == "saida", Mensagem.canal == "whatsapp", Mensagem.status.in_(mensagens.ENVIADAS))
        .order_by(Mensagem.criado_em.desc(), Mensagem.id.desc()).limit(1)).scalars().first()


def leads_do_sair_no_qr(db, telefone: str, leads: list[Lead], recebidas: list) -> list[Lead] | None:
    """Os leads deste telefone a que vale o SAIR que um número QR recebeu: os da AR (marca) desse número (decisão de
    05/12/2026) e os que receberam WhatsApp por um número dela (o pedido é sobre a mensagem que receberam). O WhatsApp
    Leads bloqueia o contato para todos os números dele e a lista de bloqueados não diz qual recebeu o pedido. Vale a
    última mensagem dele que pede para parar, nas respostas deste lote (a conexão) ou na cópia das conversas
    (mensagens_whatsapp guarda a AR do número por onde a mensagem passou); sem ela (ex.: bloqueado à mão no WhatsApp
    Leads), a AR do lead que recebeu o último WhatsApp pelos números QR (a conversa a que ele respondeu, como em
    renovacao.aviso_respondido); sem nada disso, todos (como antes: na dúvida, o pedido para parar vale). None: não dá
    para saber agora (com a cópia das conversas ainda chegando, espera a próxima troca)."""
    from .banco import ler_config_int
    from .modelos import ConexaoWhatsApp, MensagemWhatsApp

    def da_ar(ar: int) -> list[Lead]:
        por_ela = set(db.execute(select(Mensagem.lead_id).join(ConexaoWhatsApp, ConexaoWhatsApp.id == Mensagem.conexao)
                                 .where(Mensagem.lead_id.in_([l.id for l in leads]), Mensagem.direcao == "saida",
                                        Mensagem.canal == "whatsapp", Mensagem.status.in_(mensagens.ENVIADAS),
                                        ConexaoWhatsApp.tenant_id == ar)
                                 .execution_options(sem_filtro_de_ar=True)).scalars())
        return [l for l in leads if l.tenant_id == ar or l.id in por_ela]

    candidatos = variantes_do_telefone(telefone)
    if not candidatos:
        return None
    for r in reversed(recebidas):
        if variantes_do_telefone(r.get("telefone", "")) & candidatos and mensagens.pede_opt_out(r.get("texto") or ""):
            ar = ar_da_conexao(db, r.get("conexao") or "principal")
            if ar is not None:
                return da_ar(ar)
            break
    for texto, ar in db.execute(select(MensagemWhatsApp.texto, MensagemWhatsApp.tenant_id).where(
            MensagemWhatsApp.telefone.in_(candidatos), MensagemWhatsApp.direcao == "entrada",
            func.coalesce(MensagemWhatsApp.origem, "") != "historico")
            .order_by(MensagemWhatsApp.criado_em.desc(), MensagemWhatsApp.id_wl.desc()).limit(50)).all():
        if mensagens.pede_opt_out(texto or ""):
            if ar is not None:
                return da_ar(ar)
            break
    if ler_config_int(db, "wl_conv_pendente", 0):
        return None  # com a cópia das conversas ainda chegando, o SAIR pode estar nela: espera a próxima troca
    ultimo = db.execute(select(Mensagem.lead_id).where(
        Mensagem.lead_id.in_([l.id for l in leads]), Mensagem.direcao == "saida", Mensagem.canal == "whatsapp",
        Mensagem.status.in_(mensagens.ENVIADAS), ~func.coalesce(Mensagem.conexao, "").like("oficial:%"))
        .order_by(Mensagem.criado_em.desc(), Mensagem.id.desc()).limit(1)).scalar()
    ar = next((l.tenant_id for l in leads if l.id == ultimo), None)
    return da_ar(ar) if ar is not None else list(leads)


def aplicar_novidades_whatsapp(db, dados: dict) -> dict:
    """Respostas dos parceiros (→ IA SDR), status dos envios e opt-outs vindos do WhatsApp Leads."""
    from .leads_servico import registrar_opt_out

    resultado = {"respostas": 0, "status": 0, "opt_out": 0}

    ars_das_conexoes: dict = {}

    def lead_do_telefone(telefone: str, conexao: str | None = None) -> Lead | None:
        """O lead da AR do número que recebeu a mensagem (número sem AR conhecida: de qualquer AR); com vários, o que
        recebeu o último WhatsApp pelos números QR (leads_pelo_telefone: o do número oficial é outra conversa). Se a
        última mensagem que saiu por este número foi para o lead de outra AR, a resposta é dele."""
        if conexao not in ars_das_conexoes:
            ars_das_conexoes[conexao] = ar_da_conexao(db, conexao)
        ar = ars_das_conexoes[conexao]
        recebeu = lead_que_recebeu_por(db, telefone, conexao or "principal")
        if recebeu is not None and ar is not None and recebeu.tenant_id != ar:
            return recebeu
        return lead_pelo_telefone(db, telefone, ar, conexao=conexao or "principal")

    situacao = {"enviada": "enviada", "erro": "falhou", "cancelada": "falhou"}
    # Status dos envios: UMA consulta, só com o que muda (antes era uma por envio, com a mensagem inteira, a cada
    # troca com o computador do WhatsApp Leads: o 2º maior gasto de tráfego do Supabase, 14/11/2026).
    envios = {str(e["id"]): e for e in dados.get("envios", [])}
    if envios:
        for mid, id_externo, atual in db.execute(select(Mensagem.id, Mensagem.id_externo, Mensagem.status).where(
                Mensagem.modo == "whatsapp-leads", Mensagem.id_externo.in_(list(envios)))).all():
            envio = envios[id_externo]
            novo = situacao.get(envio["status"])
            if novo and atual != novo:
                db.execute(update(Mensagem).where(Mensagem.id == mid)
                           .values(status=novo, erro=str(envio.get("erro") or "")[:500]))
                resultado["status"] += 1
    from . import renovacao

    for telefone in dados.get("bloqueados", []):
        todos = leads_pelo_telefone(db, telefone)
        if all(l.opt_out for l in todos):
            continue  # nada a fazer (todos já saíram, ou o número não é de um lead)
        # SAIR vale só para a marca do número QR que recebeu o pedido (decisão do dono em 05/12/2026; antes valia para
        # todas as ARs): os leads deste telefone na AR desse número; os das outras marcas continuam
        # recebidas_do_lote: as respostas da troca, que a ponte trata depois, uma por vez (api._aplicar_novidades)
        do_numero = leads_do_sair_no_qr(db, telefone, todos,
                                        dados.get("recebidas") or dados.get("recebidas_do_lote") or [])
        if do_numero is None:
            continue
        # SAIR em resposta a um aviso de renovação (pedido da Maria em 26/11/2026, "SAIR só do certificado"): param só
        # os avisos daquela renovação e o WhatsApp Leads tira o bloqueio, para os avisos dos certificados novos saírem.
        # Quem já tinha saído de tudo (SAIR de antes) continua bloqueado. O bloqueio vem de um número QR: vale o último
        # WhatsApp que saiu por eles (nem o e-mail nem o número oficial; revisão de 04/12/2026)
        respondido = (None if any(l.opt_out for l in do_numero)
                      else renovacao.aviso_respondido(db, do_numero, "whatsapp", pelo_qr=True))
        if respondido is not None:
            renovacao.sair_dos_avisos(db, respondido[0], "respondeu SAIR no WhatsApp", respondido[1])
            renovacao.pedir_desbloqueio(db, telefone)
            continue
        # o opt-out é só na marca do número; lá no WhatsApp Leads o bloqueio continua valendo para todos os números
        for lead in do_numero:
            if not lead.opt_out:
                registrar_opt_out(db, lead, None, "respondeu SAIR no WhatsApp")
                resultado["opt_out"] += 1
    from .banco import usar_config_da_ar

    for recebida in dados.get("recebidas", []):
        lead = lead_do_telefone(recebida["telefone"], recebida.get("conexao"))
        if lead is None or not recebida.get("texto"):
            continue
        usar_config_da_ar(db, lead.tenant_id)  # white label: a resposta segue as configurações da AR do lead
        analise = processar_resposta(db, lead, recebida["texto"], "whatsapp",
                                     id_externo=str(recebida.get("id") or "")[:120],  # a mesma na cópia das conversas
                                     conexao=recebida.get("conexao") or "principal")  # número QR
        from .rotinas import responder_automaticamente

        responder_automaticamente(db, lead, "whatsapp", analise, conexao=recebida.get("conexao"))  # pelo mesmo número
        resultado["respostas"] += 1
    usar_config_da_ar(db, None)
    return resultado
