"""Ritmo humanizado do Grupo Certy: 3 toques em 15 dias com os textos prontos da equipe, na mesma ordem e sem a IA
(pedido da Maria em 15/12/2026: "queremos deixar o sistema mais humanizado").

- A cadência é só da marca Grupo Certy (cadencias.tenant_id): a MS não vê. Quem cria é `garantir_cadencia`
  (modelos.dados_iniciais; o nome entra em banco._versao_do_esquema para o servidor criar na publicação).
- Cada toque tem um ângulo só dele (ANGULOS): cadencias.aplicar monta o texto daqui, nunca da IA, dos tons nem dos
  modelos do segmento (que trocariam o texto ou barrariam a comissão de 30% pela trava de porcentagem). O tom e a
  pergunta final da Nova campanha não valem neste ritmo.
- O 1º contato pode ter duas versões, escritas na Nova campanha para o teste A/B (app/versoes.py, 25/12/2026): {nome} e
  {empresa} são trocados aqui. Sem o teste, vale o texto daqui, ou a versão que ganhou um teste e a marca aprovou
  (`primeiro_contato`).
- "Meu nome é ...": o nome de quem envia (nome e sobrenome do cadastro: `nome_de_apresentacao`).
- "Olá, boa tarde!": fica guardado assim e, na hora do envio (WhatsApp e e-mail), vira bom dia, boa tarde ou boa noite
  conforme a hora (`com_a_saudacao_da_hora`). No WhatsApp vale a hora em que o WhatsApp Leads manda: fora do horário
  dele, a mensagem espera a manhã (`hora_do_whatsapp`). As telas mostram o texto guardado (a Agenda, o que vai sair).
- E-mail (quando a campanha marca e-mail): o mesmo texto, com a assinatura (quem envia e o Grupo Certy) e o assunto de
  cada toque.
"""
from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import select

from . import util
from .banco import agora

MARCA = "grupo-certy"  # ars.AR_CERTY: a única marca que vê este ritmo

ANGULOS = {
    "humano_abordagem": "Abordagem inicial",
    "humano_parceria": "Como funciona a parceria",
    "humano_validacao": "Validação sem videoconferência",
}

CADENCIA_NOME = "Humanizada – 3 toques em 15 dias (D1, D8, D15)"
CADENCIA_DESCRICAO = ("Os textos prontos da equipe, sempre na mesma ordem e sem a IA: abordagem inicial, convite para "
                      "explicar a parceria e a validação sem videoconferência. O nome é o de quem envia e a saudação "
                      "segue a hora do envio.")
PASSOS = [(1, "humano_abordagem", ANGULOS["humano_abordagem"]),
          (8, "humano_parceria", ANGULOS["humano_parceria"]),
          (15, "humano_validacao", ANGULOS["humano_validacao"])]

COM_O_NOME, SEM_O_NOME = "Meu nome é {nome}, sou do", "Sou do"  # sem o nome de quem envia: "Sou do Grupo Certy, ..."

TEXTOS = {
    "humano_abordagem": {
        "assunto": "Parceria em certificados digitais",
        "texto": ("Olá, boa tarde! Tudo bem?\n\n"
                  f"{COM_O_NOME} Grupo Certy, uma Autoridade Certificadora credenciada junto ao SERPRO.\n\n"
                  "Gostaria de apresentar nosso trabalho com a emissão de certificados digitais no padrão ICP-Brasil, "
                  "oferecendo um modelo de parceria simples e sem burocracia para seu negócio.\n\n"
                  "Funciona assim:\n"
                  "- O escritório indica os clientes que precisam emitir ou renovar o certificado digital;\n"
                  "- Nossa equipe entra em contato com o cliente e conduz todo o processo;\n"
                  "- Ao finalizar você recebe uma comissão de 30% por cada certificado emitido.\n\n"
                  "Dessa forma, sua empresa pode gerar uma receita adicional, sem precisar se preocupar com o "
                  "atendimento ou com os procedimentos de emissão.\n\n"
                  "Podemos conversar sobre essa parceria?"),
    },
    "humano_parceria": {
        "assunto": "Parceria em certificados digitais",
        "texto": "Olá, boa tarde! Tudo bem?\n\nPosso te explicar rapidinho como funciona a parceria conosco?",
    },
    "humano_validacao": {
        "assunto": "Validação de certificado sem videoconferência",
        "texto": ("Olá, boa tarde! Tudo bem?\n\n"
                  "Você já ouviu falar no modelo de validação de certificado sem videoconferência?\n"
                  "Posso te explicar rapidinho como funciona?"),
    },
}

# ---------------------------------------------------------------- Quem envia

PARTICULAS = {"de", "da", "do", "das", "dos", "e", "di", "du", "del", "della", "van", "von"}


def _maiuscula(palavra: str) -> str:
    """Só arruma a palavra toda em minúscula ou toda em maiúscula ("ana", "JOSÉ", "d'ávila": "D'Ávila"); a que já
    mistura as duas fica como foi escrita ("McCartney", "Dall'Agnol", "DeLuca")."""
    if palavra != palavra.lower() and palavra != palavra.upper():
        return palavra
    return re.sub(r"[^\W\d_]+", lambda m: m.group(0).capitalize(), palavra.lower())


def nome_de_apresentacao(nome: str) -> str:
    """Como a pessoa se apresenta: o primeiro nome e o seguinte do cadastro ("Ana Clara", "Bruno Souza"). A
    partícula leva junto a palavra depois dela ("Ana de Souza"); a inicial fica de fora ("Bruno A. Lima" e "Bruno A
    Lima": "Bruno Lima"); só um nome no cadastro, só ele."""
    partes = (nome or "").split()
    if not partes:
        return ""
    escolhidas = partes[:1]
    for palavra in partes[1:]:
        if len(palavra.rstrip(".")) <= 1 and palavra.lower() not in PARTICULAS:
            continue  # inicial: "Meu nome é Bruno A" não soa como apresentação
        escolhidas.append(palavra)
        if palavra.lower() not in PARTICULAS:
            break
    while len(escolhidas) > 1 and escolhidas[-1].lower() in PARTICULAS:
        escolhidas.pop()  # cadastro que termina em "de", "da"...
    return " ".join(p.lower() if i and p.lower() in PARTICULAS else _maiuscula(p) for i, p in enumerate(escolhidas))


def quem_se_apresenta(db, lead, usuario) -> str:
    """O nome do 1º toque: de quem envia (o responsável pelo lead na montagem, como a assinatura dos outros ritmos:
    mensagens.valores_variaveis). Parceiro não aparece pelo nome: vale o vendedor do lead, se houver."""
    from .modelos import Usuario

    nome = usuario.nome if usuario is not None and usuario.perfil != "parceiro" else ""
    if not nome and lead is not None and lead.vendedor_id and (usuario is None or usuario.id != lead.vendedor_id):
        dono = db.get(Usuario, lead.vendedor_id)
        nome = dono.nome if dono is not None and dono.perfil != "parceiro" else ""
    return nome_de_apresentacao(nome)


def empresa_da_assinatura(db) -> str:
    """A empresa na assinatura do e-mail: o Grupo Certy, com o site da marca (Configurações > Marca), qualquer que seja
    a marca de quem envia. O texto diz "sou do Grupo Certy": o Admin Master (que fala pela MS) e quem representa outra
    empresa (Minha conta) também assinam como Grupo Certy, senão o e-mail se contradiz."""
    from . import marca

    ar = id_da_marca(db)
    m = marca.da_ar(db, ar) if ar else marca.MS
    return m["nome"] + (f" · {m['site']}" if m.get("site") else "")


def mensagem(db, lead, usuario, angulo: str, escrito: dict | None = None) -> dict:
    """O toque deste ritmo para a empresa, no formato das mensagens da IA SDR (sdr.mensagens_por_regras): WhatsApp,
    e-mail (o mesmo texto com a assinatura) e assunto. O marca.aplicar que vem depois não muda nada: os textos não
    citam a MS, e a assinatura já é a do Grupo Certy. `escrito` = o texto e o assunto escritos na Nova campanha."""
    nome = quem_se_apresenta(db, lead, usuario)
    modelo = escrito or TEXTOS[angulo]
    valores = {"nome": nome or "a equipe",
               "empresa": util.nome_para_mensagem(lead.empresa) if lead is not None else "(nome da empresa)"}

    def trocar(texto: str) -> str:
        return re.sub(r"\{(nome|empresa)\}", lambda m: valores[m.group(1)],
                      texto if nome else texto.replace(COM_O_NOME, SEM_O_NOME))

    texto = trocar(modelo["texto"])
    assinatura = "\n\n" + (f"{nome}\n" if nome else "") + empresa_da_assinatura(db)
    return {"whatsapp": texto, "email": texto + assinatura, "assunto": trocar(modelo["assunto"])[:200],
            "fonte": "textos prontos"}


def primeiro_contato(cadencia, aprovado: dict | None = None) -> tuple[str, dict]:
    """O ângulo do 1º contato da cadência e o texto dele: o da equipe, ou o que ganhou um teste A/B e alguém aprovou na
    Inteligência (`aprovado` = aprendizado.para_a_campanha(...)["texto"])."""
    from . import cadencias

    angulo = cadencias.angulo_do_primeiro_toque(cadencia)
    return angulo, (aprovado["versao"] if aprovado and aprovado.get("angulo") == angulo else TEXTOS[angulo])


def previa(db, usuario, cadencia, aprovado: dict | None = None) -> list[dict]:
    """Os toques da cadência como sairiam pela pessoa (para a tela da Nova campanha): os dias e os toques gravados nela
    (a equipe pode mudar os dias ou tirar um toque em Cadências). `aprovado` = o de `primeiro_contato`."""
    from . import marca

    primeiro, texto = primeiro_contato(cadencia, aprovado)
    return [{"dia": p.dia, "acao": p.acao or ANGULOS[p.angulo], "aprovado": p.angulo == primeiro and texto != TEXTOS[primeiro],
             "texto": marca.aplicar(mensagem(db, None, usuario, p.angulo, texto if p.angulo == primeiro else None)["whatsapp"],
                                    usuario, cadencia.tenant_id)}
            for p in sorted(getattr(cadencia, "passos", None) or [], key=lambda p: (p.dia, p.id or 0))
            if (p.angulo or "") in ANGULOS]


# ---------------------------------------------------------------- Saudação conforme a hora do envio

# A saudação do começo da mensagem: "Boa tarde!", "Olá, boa tarde!", "Oi Ana, boa tarde!", "Olá, Carla! Boa tarde!",
# "Olá, Carla!\nBoa tarde!", "*Olá, boa tarde!*", "Olá! 👋 Boa tarde!". Antes dela, só símbolos, emojis, espaços e
# quebras de linha, "Olá"/"Oi" e até 3 palavras de nome (com apóstrofo, hífen ou ponto de abreviação) terminadas em
# vírgula, exclamação ou ponto. Um "bom dia" no meio da frase ("Tenha um bom dia!") não é a saudação e fica como está.
# Cada separador é um [\W_]* só: alternativas que se sobrepõem ((?:[\s,!.]|[^\w\s])*) travariam com "!!!!...".
_NOME = r"[^\W\d_]+(?:['’-][^\W\d_]+)*\.?"
_RE_SAUDACAO = re.compile(r"^([\W_]*(?:(?:olá|ola|oi)\b[\W_]*)?(?:" + _NOME + r"(?:[ \t]+" + _NOME
                          + r"){0,2}[ \t]*[,!.][\W_]*)?)(bom dia|boa tarde|boa noite)\b", re.IGNORECASE)


def saudacao_da_hora(quando: datetime | None = None) -> str:
    """Bom dia até 11:59, boa tarde das 12:00 às 17:59 e boa noite a partir das 18:00 (hora de Brasília)."""
    hora = (quando or agora()).hour
    return "bom dia" if hora < 12 else "boa tarde" if hora < 18 else "boa noite"


def com_a_saudacao_da_hora(texto: str, quando: datetime | None = None) -> str:
    """A saudação do começo da mensagem ("Olá, boa tarde! Tudo bem?") conforme a hora em que ela sai. Só ela muda (no
    começo, ou logo depois do "Olá"/"Oi" e do nome): o resto do texto fica como está."""
    if not texto:
        return texto
    nova = saudacao_da_hora(quando)
    return _RE_SAUDACAO.sub(lambda m: m.group(1) + (nova.capitalize() if m.group(2)[:1].isupper() else nova), texto,
                            count=1)


def _minutos(hhmm: str) -> int | None:
    try:
        hora, minuto = hhmm.strip().split(":")
        return int(hora) * 60 + int(minuto)
    except ValueError:
        return None


def _janela_do_whatsapp() -> tuple[int, int] | None:
    """O horário em que o WhatsApp Leads manda as mensagens de campanha (origem "sdr"), em minutos do dia: o "horario"
    ("08:00–20:00") do sinal que ele dá a cada troca. None sem o horário (sem sinal, formato estranho)."""
    from .integracoes import whatsapp_leads

    try:
        horario = str(whatsapp_leads.status().get("horario") or "")
    except Exception:  # noqa: BLE001  (a saudação nunca impede o envio)
        return None
    partes = re.split(r"\s*[–—-]\s*", horario.strip())
    inicio, fim = (_minutos(partes[0]), _minutos(partes[1])) if len(partes) == 2 else (None, None)
    if inicio is None or fim is None or not (0 <= inicio < 24 * 60 and 0 <= fim < 24 * 60):
        return None
    return inicio, fim


def _dentro(minuto: int, inicio: int, fim: int) -> bool:
    return inicio <= minuto <= fim if inicio <= fim else (minuto >= inicio or minuto <= fim)  # passa da meia-noite


def hora_do_whatsapp(quando: datetime | None = None) -> datetime:
    """A hora em que o WhatsApp Leads deve mandar uma mensagem de campanha posta na fila agora. Ele só manda essas
    mensagens dentro do horário dele; fora dele, a mensagem fica na fila de lá até ele abrir, de manhã: "Enviar pelo
    WhatsApp conectado" da Agenda às 21:30 sai às 08:00, e com "Olá, boa noite!" a empresa a receberia de manhã. Sem
    o horário (WhatsApp Leads sem sinal), vale agora."""
    quando = quando or agora()
    janela = _janela_do_whatsapp()
    if janela is None:
        return quando
    inicio, fim = janela
    if _dentro(quando.hour * 60 + quando.minute, inicio, fim):
        return quando
    return quando.replace(hour=inicio // 60, minute=inicio % 60)


# Os últimos minutos do horário do WhatsApp Leads: a ponte leva a fila de 1 em 1 min (de 5 em 5 min à noite, com as
# telas fechadas), e a mensagem posta agora pode chegar lá depois do fim (como renovacao.MARGEM_WHATSAPP_MINUTOS)
MARGEM_DO_WHATSAPP = 10


def perto_do_fim_do_whatsapp(quando: datetime | None = None) -> str:
    """O motivo para o toque do ritmo NÃO ir agora para a fila do WhatsApp (vazio: pode ir): nos últimos
    MARGEM_DO_WHATSAPP minutos do horário do WhatsApp Leads, ele pode chegar lá depois do fim e só sair quando o
    WhatsApp Leads abrir de novo, com a saudação de outra hora. O toque fica pendente e sai depois, com a saudação da
    hora em que for. A mensagem não sugere o Copiar / Abrir no WhatsApp da Agenda: eles não concluem o toque, e a fila
    o mandaria de novo depois das 20 h do controle de frequência."""
    quando = quando or agora()
    janela = _janela_do_whatsapp()
    if janela is None:
        return ""
    inicio, fim = janela
    minuto = quando.hour * 60 + quando.minute
    if not _dentro(minuto, inicio, fim) or (fim - minuto) % (24 * 60) > MARGEM_DO_WHATSAPP:  # 19:50 já não vai
        return ""
    abre, fecha = f"{inicio // 60:02d}:{inicio % 60:02d}", f"{fim // 60:02d}:{fim % 60:02d}"
    # sem "WhatsApp Leads", "limite" nem "desligado": com essas palavras, a fila e o Disparar parariam para todos
    return (f"O WhatsApp para de mandar as mensagens de campanha às {fecha}. Este toque do ritmo humanizado chegaria "
            f"depois disso e só sairia às {abre}, com a saudação de outra hora. Ele fica pendente: envie a partir das "
            f"{abre}.")


def nome_do_toque(angulo: str | None, padrao: str = "") -> str:
    """O nome do toque nas telas e no histórico: o da IA SDR (config.ANGULOS) ou o deste ritmo; senão `padrao` (a ação
    do toque). A cópia do outro canal (e-mail e WhatsApp no mesmo toque) tem a ação "Contato por email": sem isto, a
    tela mostrava isso no lugar de "Abordagem inicial"."""
    from . import config

    return config.ANGULOS.get(angulo or "") or ANGULOS.get(angulo or "") or padrao


def acao_na_tela(acao: str | None, angulo: str | None) -> str:
    """A ação do toque nas telas que mostram a ação (Agenda, quadro Tarefas da ficha do lead, "contatar hoje" da IA
    Comercial) e no histórico do Feito da Agenda: no toque deste ritmo, a cópia do outro canal (ação "Contato por
    email", de cadencias.aplicar ou depois de trocar o canal) aparece com o nome do toque. As outras ficam como estão."""
    acao = acao or ""
    if (angulo or "") in ANGULOS and (not acao or acao.startswith("Contato por ")):
        return ANGULOS[angulo]
    return acao


def do_ritmo(tarefa) -> bool:
    """O toque é deste ritmo (pelo ângulo, que fica no toque mesmo depois de enviado ou editado)."""
    return tarefa is not None and (getattr(tarefa, "angulo", "") or "") in ANGULOS


def como_sai_agora(texto: str, angulo: str | None) -> str:
    """O texto do toque como sairia agora (para a Agenda: o "Copiar" e o "Abrir no WhatsApp" levam este texto, que a
    pessoa manda na hora pelo celular dela)."""
    return com_a_saudacao_da_hora(texto) if (angulo or "") in ANGULOS else texto


# ---------------------------------------------------------------- A cadência

def e_de_textos_prontos(cadencia) -> bool:
    """Cadência deste ritmo: todo toque com um ângulo de texto pronto (aí a montagem não chama a IA)."""
    passos = list(getattr(cadencia, "passos", None) or [])
    return bool(passos) and all((p.angulo or "") in ANGULOS for p in passos)


def id_da_marca(db) -> int | None:
    from .modelos import Tenant

    return db.execute(select(Tenant.id).where(Tenant.slug == MARCA)).scalar()


def garantir_cadencia(db) -> None:
    """Cria o ritmo na marca Grupo Certy uma vez só. Já existe (com o nome, ou algum toque com um destes ângulos, em
    qualquer marca: renomeado, desligado ou com os dias mudados na tela Cadências), fica como a equipe deixou e não
    volta outro na publicação seguinte. Sem a marca no banco, não cria."""
    from sqlalchemy import or_

    from .modelos import Cadencia, PassoCadencia

    ar = id_da_marca(db)
    if ar is None:
        return
    if db.execute(select(Cadencia.id).where(or_(Cadencia.nome == CADENCIA_NOME, Cadencia.id.in_(
            select(PassoCadencia.cadencia_id).where(PassoCadencia.angulo.in_(list(ANGULOS))))))).first():
        return
    cad = Cadencia(nome=CADENCIA_NOME, descricao=CADENCIA_DESCRICAO, tenant_id=ar)
    for dia, angulo, acao in PASSOS:
        cad.passos.append(PassoCadencia(dia=dia, canal="auto", acao=acao, angulo=angulo, tenant_id=ar))
    db.add(cad)
