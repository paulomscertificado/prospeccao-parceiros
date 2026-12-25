"""As contas do aprendizado (app/aprendizado.py), sem IA: o que cada marca enviou contra o que voltou (pedidos da Maria em
23 e 24/12/2026, "learning engine": "não considere uma resposta boa apenas porque parece boa" e "não confundir correlação
com certeza").

Cada caso é uma empresa e conta uma vez, pela primeira campanha de cada tipo, só depois de ter tido tempo para responder.
Só vale o que voltou para aquela campanha (`_o_que_voltou`): a resposta e o desfecho de outra campanha são da outra. A
resposta boa (`_boa`) é de gente e não foi recusa: robô, "não tenho interesse" e pedido para sair não contam, nem a de quem a
equipe disse que não era para ser abordado (fora do perfil, contato errado).

`_comparar` põe cada lado contra todos os outros juntos. A confiança é a chance de o melhor ser melhor mesmo, e não por
sorte, já com quatro descontos (sem eles, em 6 meses quase toda marca veria um engano como certeza):
- a campanha: a hora boa pode ser só a campanha boa. Se as campanhas misturam os lados, ele precisa ganhar também dentro
  delas; se cada uma tem um lado só, só entram as empresas abordadas pelos mesmos canais (`_comparaveis`), conta quanto as
  campanhas do mesmo lado variam entre si, e vale pouco quando são poucas (`_chance`);
- quantos lados foram comparados: com mais lados, é mais fácil um ganhar por sorte;
- quantas comparações foram feitas no dia (`_firmes`, Benjamini-Hochberg);
- que a conta é refeita todo dia (REVISOES): olhando sempre, uma hora a sorte passa.
Com FIRME% ou mais o achado espera a decisão de alguém; abaixo disso é indício, e a tela diz que pode ser sorte. Nada disso
prova a causa: para isso existe o teste A/B, que sorteia as empresas. A pergunta que ganha um teste é a mesma escolha da
comparação entre as campanhas (`como_se_mede`): é por ela que o sistema confere depois se continua dando certo.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from functools import cached_property
from itertools import takewhile
from math import atan, cos, erfc, exp, lgamma, log, pi, sin, sqrt
from statistics import NormalDist

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import aliased

from . import conexoes, config, util, versoes
from .agente_ferramentas import TIPOS_CAMPANHA, limpo
from .banco import agora
from .modelos import (Aprendizado, Cadencia, Campanha, Categoria, Certificado, Historico, Lead, MemoriaLead, Mensagem, MensagemWhatsApp,
                      Oportunidade, PassoCadencia, Tarefa, Usuario)

registro = logging.getLogger(__name__)

DIAS = 180                # as campanhas que começaram neste prazo entram nas contas
JANELA = 7                # dias para a empresa responder ao 1º contato
JANELA_DO_INTERVALO = 21  # o intervalo entre o 1º e o 2º contato: o prazo é o mesmo para quem esperou pouco ou muito
MADURA = 30               # dias do 1º contato para já dar para ver o interesse e o desfecho
MINIMO = 30               # empresas de cada lado
MINIMO_DE_BOAS = 5        # respostas boas do lado que ganha: com 1 ou 2, a taxa ainda é acaso
MINIMO_DE_CAMPANHAS = 3   # de cada lado, para ser firme quando cada campanha tem um lado só
MINIMO_DO_CANAL = 10      # respostas boas num canal, para valer a pena comparar o que saiu por ele
MINIMO_OBJECOES = 8       # conversas com a mesma objeção, de cada lado
MINIMO_DA_CAMPANHA = 15   # de cada lado, no que uma campanha sozinha mostra
OUTRA_EPOCA = 7           # dias entre a maior parte de um lado e a do outro, para dizer que foram usados em épocas diferentes
CONFIANCA = 80            # em %, a chance (antes dos descontos do dia) para a diferença ser registrada
FIRME = 90                # em %, a confiança para esperar a decisão de alguém
INDICIO = 50              # em %: abaixo disso é mais fácil ser sorte, e nem aparece
DESTAQUE = 95             # em %, no que uma campanha sozinha mostra
REVISOES = 5              # o desconto por refazer a conta todo dia
REVISOES_DO_TESTE = 10    # o mesmo, no teste A/B que soma campanhas: são só dois lados, e ele cresce por meses
DIFERENCA = 1.2           # quantas vezes melhor
QUASE_NADA = 0.02         # o toque que traz menos que isso, depois de MINIMO_DO_TOQUE empresas
MINIMO_DO_TOQUE = 60
MINIMO_DE_RESPOSTAS = 15  # respostas a um toque, para dizer que ele mais faz recusar
CURTA = 200               # letras da resposta da equipe
PARADA = 3                # dias sem ninguém escrever, para a mensagem da equipe ser uma retomada
NA_MESMA_HORA = timedelta(seconds=5)  # a anotação do sistema pode sair um instante antes da mensagem que a causou
RESTO_DO_ROBO = timedelta(seconds=20)  # o robô manda o resto dele logo em seguida; o que vem depois é a pessoa
SAIRAM = ("enviada", "entregue", "lida")
RECUSAS_DA_RESPOSTA = ("SEM INTERESSE", "OPT-OUT")
RECUSAS_DA_PERDA = ("Sem interesse", "Já possui parceiro", "Opt-out")
RECUSAS_DO_DESCARTE = ("Sem interesse", "Já tem parceiro ou fornecedor", "Pediu para não receber")
NEUTROS_DO_DESCARTE = ("Fora do perfil", "Não é a pessoa certa / contato errado")  # a equipe é que não quis: não é recusa
AVANCARAM = ("Reunião", "Negociação", "Parceiro", "Parceiro ativo")  # status do lead que a equipe levou adiante
OUTROS_ANGULOS = {"pergunta": "Pergunta rápida", "conteudo": "Dica útil", "convite": "Convite"}
NOS_CANAIS = {"whatsapp": "WhatsApp", "email": "e-mail", "dois": "WhatsApp e e-mail juntos"}
PERIODOS = {"manha": "de manhã", "tarde": "à tarde"}
FAIXAS = {7: "das 7h às 9h", 9: "das 9h às 11h", 11: "das 11h às 13h", 13: "das 13h às 15h", 15: "das 15h às 17h",
          17: "depois das 17h"}
NOS_DIAS = ("na segunda-feira", "na terça-feira", "na quarta-feira", "na quinta-feira", "na sexta-feira", "no sábado",
            "no domingo")
PORTES = {"micro": "Microempresa", "pequeno": "Empresa de pequeno porte", "demais": "Empresa maior"}
OUTRAS = "as outras opções"
# comparação do que a equipe escreve: (assunto, nome de cada lado, o que o título diz, a sugestão)
DA_EQUIPE = {
    "pergunta": ("terminar com uma pergunta", {"com": "uma pergunta no fim", "sem": "nenhuma pergunta no fim"},
                 {"com": "Terminar com uma pergunta", "sem": "Não terminar com uma pergunta"},
                 {"com": "Terminar a primeira resposta com uma pergunta curta.",
                  "sem": "Na primeira resposta, responder o que o lead perguntou antes de fazer outra pergunta."}),
    "tamanho": ("curta ou longa", {"curta": f"até {CURTA} letras", "longa": f"mais de {CURTA} letras"},
                {"curta": "Responder curto", "longa": "Responder com mais detalhes"},
                {"curta": f"Escrever a primeira resposta com até {CURTA} letras.",
                 "longa": "Explicar um pouco mais já na primeira resposta."}),
    "audio": ("com áudio ou só texto", {"com": "áudio", "sem": "só texto"},
              {"com": "Mandar áudio", "sem": "Responder só por texto"},
              {"com": "Usar um áudio curto na primeira resposta.", "sem": "Deixar o áudio para depois da primeira resposta."}),
    "rapidez": ("em quanto tempo", {"logo": "resposta em até 2 horas", "depois": "resposta depois de 2 horas"},
                {"logo": "Responder em até 2 horas", "depois": "Responder depois de 2 horas"},
                {"logo": "Responder em até 2 horas quem respondeu uma campanha.",
                 "depois": "Conferir com a equipe por que a resposta mais demorada rendeu mais."}),
}
DA_SUGESTAO = {
    "sugestao": ("a mensagem da IA ou outra", {"ia": "a mensagem que a IA sugeriu", "outra": "outra mensagem"},
                 {"ia": "Mandar a mensagem que a IA sugeriu", "outra": "Escrever outra mensagem no lugar da que a IA sugeriu"},
                 {"ia": "Partir da mensagem que a IA sugere, conferindo antes de mandar.",
                  "outra": "Escrever a própria mensagem em vez de usar a que a IA sugere."}),
}
DA_RETOMADA = {
    "pergunta": ("terminar com uma pergunta", {"com": "uma pergunta no fim", "sem": "nenhuma pergunta no fim"},
                 {"com": "Retomar com uma pergunta", "sem": "Retomar sem fazer pergunta"},
                 {"com": "Ao retomar uma conversa parada, terminar com uma pergunta curta.",
                  "sem": "Ao retomar uma conversa parada, contar uma novidade em vez de perguntar."}),
    "tamanho": ("curta ou longa", {"curta": f"até {CURTA} letras", "longa": f"mais de {CURTA} letras"},
                {"curta": "Retomar com uma mensagem curta", "longa": "Retomar com mais detalhes"},
                {"curta": f"Ao retomar uma conversa parada, escrever até {CURTA} letras.",
                 "longa": "Ao retomar uma conversa parada, explicar um pouco mais."}),
}
DOS_ATENDIMENTOS = {"equipe": {**DA_EQUIPE, **DA_SUGESTAO}, "retomada": DA_RETOMADA}
# o que fazer em cada jeito de responder a uma objeção (memoria.ABORDAGENS)
DA_OBJECAO = {"segunda_opcao": "oferecer-se como segunda opção", "complementar": "oferecer um atendimento complementar",
              "emergencia": "oferecer ajuda para uma emergência", "novos_clientes": "falar dos clientes novos dele",
              "comparacao": "propor comparar com o que ele usa hoje", "parceria": "apresentar a parceria",
              "condicoes": "falar de preço ou condições", "explicacao": "explicar melhor",
              "pergunta": "fazer uma pergunta sobre o caso dele", "retorno": "combinar um retorno"}
# o que o agente passa a fazer quando a equipe marca muito a mesma nota
DAS_NOTAS = {
    "longa": ("A equipe acha as respostas do agente longas", "Responder mais curto.",
              "Responda mais curto que o normal: só o que foi pedido, sem explicar o resto."),
    "curta": ("A equipe acha as respostas do agente curtas", "Explicar um pouco mais.",
              "Explique um pouco mais nas respostas: o porquê e o próximo passo."),
    "contexto": ("A equipe diz que o agente perde o contexto", "Reler a conversa antes de responder.",
                 "Antes de responder, releia a conversa e o que já se sabe do lead, e use isso na resposta."),
    "pessoa": ("A equipe queria que o agente passasse mais para uma pessoa", "Sugerir antes a passagem para uma pessoa.",
               "Na dúvida entre continuar e passar o lead para uma pessoa, sugira passar para uma pessoa."),
}


# ---------------------------------------------------------------- os casos

@dataclass
class Caso:
    """Uma empresa: o 1º contato da primeira campanha de um tipo e o que voltou para essa campanha."""
    lead: int
    campanha: int
    tipo: str
    cadencia: int | None
    angulo: str
    segmento: int | None
    quando: datetime
    tom: str = ""
    porte: str = ""
    toques: list = field(default_factory=list)  # (quando, canal, ângulo)
    planejados: set = field(default_factory=set)  # os canais do 1º contato dele, também o que não chegou a sair
    sem_canal: bool = False                     # um deles saiu só para a menor parte da campanha: não compara os canais
    pergunta: str = ""
    versao: str = ""                            # o código do texto que recebeu, se uma pessoa o escreveu (app/versoes.py)
    respondeu: datetime | None = None           # a primeira resposta de gente
    respondeu_por: str = ""
    resposta: tuple = ("", "")                  # (id, começo do texto): acha a mesma mensagem na cópia das conversas
    classe: str = ""                            # o que a primeira resposta foi (config.CLASSES_RESPOSTA)
    quente_em: datetime | None = None           # quando mostrou interesse
    desfecho: str = ""                          # o último resultado ou motivo que a equipe anotou
    perdido: bool = False                       # a equipe marcou que ele não quer
    avancou: bool = False                       # a equipe levou adiante
    contou: bool = False                        # a conversa já diz o que se precisa saber
    ja_tinha: bool = False                      # tinha renovado antes do aviso: nem resposta boa nem venda
    em_novas: bool = False                      # a resposta ainda espera alguém na aba Novas
    vence: date | None = None                   # Renovação: o certificado do aviso
    saiu: bool = False
    fechou: bool = False
    recusou: bool = False
    qualificou: bool = False
    interessou: bool = False

    @property
    def neutra(self) -> bool:
        """Respondeu, e a resposta não diz se a mensagem é boa ou ruim."""
        return self.ja_tinha or self.desfecho in NEUTROS_DO_DESCARTE

    @property
    def madura(self) -> bool:
        return self.quando <= agora() - timedelta(days=MADURA)

    @property
    def interessou_a_tempo(self) -> bool:
        """Mostrou interesse até o 30º dia: o mesmo prazo para quem foi abordado há um mês e há seis."""
        return self.interessou and (self.quente_em or self.respondeu or self.quando) - self.quando <= timedelta(days=MADURA)


@dataclass(frozen=True)
class Ponto:
    """Um caso numa comparação: de que lado ficou e no que deu. `campanha` é o grupo dentro do qual os lados são comparados
    (nas conversas da equipe, se o lead já chegou interessado). `canais` = por onde o 1º contato saiu (`_canal_do_primeiro`)."""
    lado: str
    boa: bool
    quando: datetime
    campanha: int | str | None = None
    madura: bool = False
    interessou: bool = False
    qualificou: bool = False
    fechou: bool = False
    canais: str = ""


def _boa(caso: Caso, dias: int = JANELA) -> bool:
    """Respondeu a tempo e não foi recusa."""
    return (caso.respondeu is not None and caso.respondeu - caso.quando <= timedelta(days=dias) and not caso.recusou
            and not caso.neutra)


def _casos(db, ar: int, campanhas: int | set[int] | None = None) -> list[Caso]:
    """As empresas da marca abordadas por campanha nos últimos DIAS, ou todas as de uma campanha (ou de algumas), com o que
    voltou. Cada consulta diz a marca: esta rotina vê todas."""
    inicio, antes = agora() - timedelta(days=DIAS), agora() - timedelta(days=DIAS + 90)
    # o que começou antes do prazo precisa aparecer, para ficar de fora
    quais = [Mensagem.campanha_id.in_({campanhas} if isinstance(campanhas, int) else campanhas)] if campanhas else [
        Mensagem.campanha_id.is_not(None), Mensagem.criado_em >= antes]
    resposta = aliased(Mensagem)
    # o e-mail para um endereço que não existe volta: a empresa não recebeu nada
    chegou = or_(Mensagem.canal != "email", Lead.email_invalido.is_(False), Mensagem.lead_id.in_(select(resposta.lead_id).where(
        resposta.tenant_id == ar, resposta.direcao == "entrada", resposta.canal == "email",
        func.coalesce(resposta.modo, "") != "robo")))
    por_chave: dict[tuple, Caso] = {}
    for lead_id, camp_id, tipo, cadencia, canal, angulo, segmento, quando, tom, porte in db.execute(
            select(Mensagem.lead_id, Mensagem.campanha_id, Campanha.tipo, Campanha.cadencia_id, Mensagem.canal, Mensagem.angulo,
                   Lead.categoria_id, Mensagem.criado_em, Campanha.tom, Lead.porte)
            .join(Campanha, Mensagem.campanha_id == Campanha.id).join(Lead, Mensagem.lead_id == Lead.id)
            .where(Mensagem.tenant_id == ar, Campanha.tenant_id == ar, Lead.tenant_id == ar, Lead.anonimizado.is_(False),
                   Mensagem.direcao == "saida", Mensagem.status.in_(SAIRAM), Mensagem.angulo != "resposta", chegou, *quais)
            .order_by(Mensagem.criado_em, Mensagem.id)):
        caso = por_chave.setdefault((lead_id, tipo or "parceiros"), Caso(
            lead_id, camp_id, tipo or "parceiros", cadencia, angulo or "", segmento, quando, tom or "", _porte(porte)))
        if caso.campanha == camp_id:
            caso.toques.append((quando, canal, angulo or ""))
    casos = [c for c in por_chave.values() if campanhas or c.quando >= inicio]
    if casos:
        _o_que_voltou(db, ar, casos, select(Mensagem.lead_id).where(
            Mensagem.tenant_id == ar, Mensagem.direcao == "saida", *quais))
        _achar_perguntas(db, ar, casos)
        _achar_versoes(db, ar, casos)
        _os_canais_do_plano(db, ar, casos)
    return casos


def _da_para_mandar():
    """O toque que tem para onde ir: quem só tem telefone fixo ou e-mail que não existe fica com ele parado para sempre."""
    return or_(and_(Tarefa.canal == "email", Lead.email != "", Lead.email_invalido.is_(False)),
               and_(Tarefa.canal == "whatsapp", Lead.whatsapp != ""))


def _os_canais_do_plano(db, ar: int, casos: list[Caso]) -> None:
    """Por onde o 1º contato de cada empresa ia sair: quem responde logo por um canal não chega a receber pelo outro. Só o
    canal que a empresa tem e que, naquela campanha, saiu para quase todas as que não responderam antes. O que saiu só para
    parte delas (o WhatsApp que espera o clique de alguém) tira a empresa da comparação: quem respondeu logo ao e-mail ficaria
    no "só e-mail", e quem só recebeu o e-mail contaria como os dois juntos."""
    planos, sairam, esperavam = defaultdict(set), Counter(), Counter()
    for lead_id, camp_id, angulo, dia, canal in db.execute(select(
            Tarefa.lead_id, Tarefa.campanha_id, Tarefa.angulo, Tarefa.data, Tarefa.canal).join(Lead, Tarefa.lead_id == Lead.id)
            .where(Tarefa.tenant_id == ar, Tarefa.campanha_id.in_({c.campanha for c in casos}), _da_para_mandar()).distinct()):
        planos[lead_id, camp_id, _mesmo_toque(angulo, dia)].add(canal)

    def do_plano(c: Caso) -> set:
        return planos.get((c.lead, c.campanha, _mesmo_toque(c.angulo, c.quando.date())), set())

    for c in casos:
        dele = _primeiro_contato(c).keys()
        sairam.update((c.campanha, canal) for canal in dele)
        if c.respondeu is None:
            esperavam.update((c.campanha, canal) for canal in do_plano(c) - dele)
    for c in casos:
        plano = do_plano(c)
        c.planejados = {canal for canal in plano if sairam[c.campanha, canal] > 4 * esperavam[c.campanha, canal]}
        c.sem_canal = any(sairam[c.campanha, canal] for canal in plano - c.planejados)


def _respostas_de_gente(db, ar: int, leads, desde: datetime) -> tuple:
    """O que cada lead respondeu (lead → [(quando, campanha, canal, id, texto)]), sem robô: nem a mensagem que o sistema marcou
    ou reconhece como de robô, nem a que uma pessoa descartou com esse motivo (do que abriu o cartão até o descarte). Devolve
    também `de_robo(lead, quando)`, para o que o sistema anotou sobre elas."""
    from . import sdr

    chegaram, robos = defaultdict(list), defaultdict(list)  # robos: lead → [(de, até)]
    for lead_id, camp_id, canal, quando, id_externo, texto in db.execute(select(
            Mensagem.lead_id, Mensagem.campanha_id, Mensagem.canal, Mensagem.criado_em, Mensagem.id_externo,
            func.substr(Mensagem.corpo, 1, 400)).where(
            Mensagem.tenant_id == ar, Mensagem.direcao == "entrada", Mensagem.lead_id.in_(leads),
            func.coalesce(Mensagem.modo, "") != "robo", Mensagem.criado_em >= desde)
            .order_by(Mensagem.criado_em, Mensagem.id)):
        dele = robos[lead_id]
        if sdr.e_de_robo(texto or ""):  # as antigas não têm a marca
            dele.append((quando, quando + timedelta(minutes=2)))
            continue
        if dele and quando - dele[-1][0] >= RESTO_DO_ROBO:  # a pessoa assumiu a conversa
            dele[-1] = (dele[-1][0], min(dele[-1][1], quando - timedelta(microseconds=1)))
        chegaram[lead_id].append((quando, camp_id, canal, id_externo or "", texto))
    for lead_id, criada, tratada in db.execute(select(
            Oportunidade.lead_id, Oportunidade.criado_em, Oportunidade.assumida_em).where(
            Oportunidade.tenant_id == ar, Oportunidade.status == "descartada", Oportunidade.motivo == config.MOTIVO_ROBO,
            Oportunidade.criado_em >= desde, Oportunidade.lead_id.in_(leads))):
        de = max((r[0] for r in chegaram.get(lead_id, ()) if r[0] <= criada + NA_MESMA_HORA), default=criada)
        robos[lead_id].append((de, max(tratada or criada, criada)))

    def de_robo(lead_id: int, quando: datetime) -> bool:
        return any(de <= quando <= ate for de, ate in robos.get(lead_id, ()))

    return {lead_id: [r for r in lista if not de_robo(lead_id, r[0])] for lead_id, lista in chegaram.items()}, de_robo


def _o_que_voltou(db, ar: int, casos: list[Caso], leads) -> None:
    """A resposta, a recusa, o interesse e o desfecho de cada caso, só do que respondeu à campanha dele: o lead pode ter
    recebido outras. `leads` = a consulta com os leads dos casos."""
    da_campanha = {(c.lead, c.campanha): c for c in casos}
    desde = min(c.quando for c in casos)
    respostas, de_robo = _respostas_de_gente(db, ar, leads, desde)
    for lead_id, lista in respostas.items():
        for quando, camp_id, canal, id_externo, texto in lista:
            c = da_campanha.get((lead_id, camp_id))
            if c is not None and c.respondeu is None and quando > c.quando:
                c.respondeu, c.respondeu_por, c.resposta = quando, canal, (id_externo, _chave_do_texto(texto))

    def respondido(lead_id: int, quando: datetime | None = None) -> Caso | None:
        """O caso da última campanha a que ele respondeu (até `quando`). A resposta a uma mensagem que a equipe mandou por
        fora da campanha continua a conversa que a campanha abriu."""
        return da_campanha.get((lead_id, next((r[1] for r in reversed(respostas.get(lead_id, ()))
                                               if r[1] and (quando is None or r[0] <= quando + NA_MESMA_HORA)), None)))

    for lead_id, quando, texto in db.execute(select(
            Historico.lead_id, Historico.criado_em, func.substr(Historico.descricao, 1, 100)).where(
            Historico.tenant_id == ar, Historico.tipo == "resposta", Historico.lead_id.in_(leads), Historico.criado_em >= desde)
            .order_by(Historico.criado_em, Historico.id)):
        c, classe = respondido(lead_id, quando), _classe(texto)
        if c is None or not classe or de_robo(lead_id, quando):
            continue
        c.classe = c.classe or classe
        c.saiu = c.saiu or classe == "OPT-OUT"
        c.perdido = c.perdido or classe in RECUSAS_DA_RESPOSTA
        c.ja_tinha = c.ja_tinha or classe == "JÁ RENOVOU"
        if classe in config.CLASSES_QUENTES:
            c.quente_em, c.perdido = c.quente_em or quando, False  # disse não e depois quis
    responderam: dict[int, list[Caso]] = defaultdict(list)
    for c in casos:
        if c.respondeu:
            responderam[c.lead].append(c)
    for lead_id, status, motivo, parceiro in db.execute(select(
            Lead.id, Lead.status, Lead.motivo_perda, Lead.parceiro_id).where(
            Lead.tenant_id == ar, Lead.id.in_(leads))):
        for c in responderam.get(lead_id, ()):
            c.fechou = bool(parceiro) and c.tipo == "parceiros"
        if (c := respondido(lead_id)) is not None:  # a situação do lead é a da última campanha que ele respondeu
            c.avancou = status in AVANCARAM
            c.perdido = (c.perdido and not c.avancou) or status in config.STATUS_PERDIDO and motivo in RECUSAS_DA_PERDA
    _sairam_sem_responder(db, ar, da_campanha, leads)
    for lead_id, situacao, motivo, temperatura, quando in db.execute(select(
            Oportunidade.lead_id, Oportunidade.status, Oportunidade.motivo, Oportunidade.temperatura, Oportunidade.criado_em)
            .where(Oportunidade.tenant_id == ar, Oportunidade.criado_em >= desde, Oportunidade.lead_id.in_(leads))
            .order_by(Oportunidade.criado_em, Oportunidade.id)):
        c = respondido(lead_id, quando)
        if c is None or de_robo(lead_id, quando):
            continue
        c.em_novas = situacao == "nova"
        if temperatura == "quente":
            c.quente_em = c.quente_em or quando
        if motivo and situacao in ("assumida", "descartada") and c.desfecho not in config.RESULTADOS_FECHADOS:
            c.desfecho = motivo  # vale o último, e uma venda fica: o "não quis" de depois é de outra oferta
            c.ja_tinha = c.ja_tinha or motivo == config.MOTIVO_JA_RENOVOU
    das_renovacoes = {c.campanha for c in casos if c.tipo == "renovacao"}
    for lead_id, camp_id, situacao, fora, vence in db.execute(select(
            Certificado.lead_id, Certificado.campanha_id, Certificado.status, Certificado.fora_motivo,
            Certificado.data_vencimento).where(Certificado.tenant_id == ar, Certificado.campanha_id.in_(das_renovacoes))
            ) if das_renovacoes else ():
        c = da_campanha.get((lead_id, camp_id))
        if c is not None:  # o aviso não pede resposta: quem renovou depois dele fechou, tenha respondido ou não
            c.fechou = c.fechou or situacao == "Renovado"
            c.saiu = c.saiu or situacao == "Avisos cancelados" and (fora or "").startswith("Pediu SAIR")
            c.vence = min(filter(None, (c.vence, vence)), default=None)
    for lead_id in _qualificados_na_conversa(db, ar, leads):
        if (c := respondido(lead_id)) is not None:
            c.contou = True
    for c in casos:
        _fechar_a_conta(c)


def _fechar_a_conta(c: Caso) -> None:
    """Junta os sinais: quem fechou não recusou, só quem mostrou interesse foi qualificado, e quem pediu para sair recusou,
    mesmo depois de a equipe dizer que ele não era para ser abordado."""
    c.fechou = (c.fechou or c.desfecho in config.RESULTADOS_FECHADOS) and not c.ja_tinha
    combinou = c.desfecho in config.RESULTADOS_ATENDIMENTO and c.desfecho != config.RESULTADO_NAO_QUIS
    nao_quis = c.desfecho == config.RESULTADO_NAO_QUIS or c.desfecho in RECUSAS_DO_DESCARTE
    c.recusou = not c.fechou and (c.saiu or not c.neutra and (nao_quis or c.perdido and not combinou))
    aberto = not c.recusou and not c.neutra
    c.qualificou = aberto and (c.fechou or combinou or c.avancou or c.contou)
    c.interessou = aberto and (c.quente_em is not None or c.qualificou)


def _sairam_sem_responder(db, ar: int, da_campanha: dict[tuple, Caso], leads) -> None:
    """O descadastro pelo link do e-mail não tem resposta: é da última campanha que falou com ele antes de ele sair."""
    saiu_em = dict(db.execute(select(Lead.id, Lead.opt_out_em).where(
        Lead.tenant_id == ar, Lead.opt_out.is_(True), Lead.opt_out_em.is_not(None), Lead.id.in_(leads))).all())
    ultima: dict[int, int] = {}
    for lead_id, camp_id, quando in db.execute(select(Mensagem.lead_id, Mensagem.campanha_id, Mensagem.criado_em).where(
            Mensagem.tenant_id == ar, Mensagem.direcao == "saida", Mensagem.campanha_id.is_not(None),
            Mensagem.status.in_(SAIRAM), Mensagem.lead_id.in_(select(Lead.id).where(
                Lead.tenant_id == ar, Lead.opt_out.is_(True), Lead.opt_out_em.is_not(None))))
            .order_by(Mensagem.criado_em, Mensagem.id)) if saiu_em else ():
        if lead_id in saiu_em and quando <= saiu_em[lead_id]:
            ultima[lead_id] = camp_id
    for chave in ultima.items():
        if chave in da_campanha:
            da_campanha[chave].saiu = True


def _classe(texto: str | None) -> str:
    """O que a resposta foi, pela linha do histórico ("Resposta (INTERESSADO): ..." ou o botão do aviso de vencimento)."""
    texto = texto or ""
    if texto.startswith("Resposta ("):
        return texto[len("Resposta ("):].split(")", 1)[0]
    if texto.startswith("Resposta pelo botão"):
        return "JÁ RENOVOU" if "Já renovei" in texto else "QUER RENOVAR" if "Quero renovar" in texto else ""
    return ""


def _chave_do_texto(texto: str | None) -> str:
    from . import memoria

    return memoria._chave(texto or "")[:100]


def _qualificados_na_conversa(db, ar: int, leads) -> list[int]:
    """Os que já contaram o bastante na conversa que a IA leu e têm interesse: a mesma conta da etapa "Qualificado"."""
    from . import memoria

    return [lead_id for lead_id, fatos in db.execute(select(MemoriaLead.lead_id, MemoriaLead.fatos).where(
        MemoriaLead.tenant_id == ar, MemoriaLead.interesse.in_(["alto", "medio"]), MemoriaLead.lead_id.in_(leads)))
        if len({f.get("campo") for f in _lista(fatos) if f.get("valor") and f.get("campo") in memoria.QUALIFICAM})
        >= memoria.QUALIFICADO]


def _no_que_deram(db, ar: int) -> tuple[set[int], set[int]]:
    """Dos leads com a conversa lida pela IA, os qualificados e os que fecharam (quem fechou também foi qualificado), como no
    funil (`_fechar_a_conta`): também os que a equipe levou adiante, menos quem recusou depois."""
    lidos = select(MemoriaLead.lead_id).where(MemoriaLead.tenant_id == ar)
    desfecho: dict[int, str] = {}
    for lead_id, motivo in db.execute(select(Oportunidade.lead_id, Oportunidade.motivo).where(
            Oportunidade.tenant_id == ar, Oportunidade.lead_id.in_(lidos), Oportunidade.motivo != "")
            .order_by(Oportunidade.criado_em, Oportunidade.id)):
        if desfecho.get(lead_id) not in config.RESULTADOS_FECHADOS:  # vale o último, e uma venda fica
            desfecho[lead_id] = motivo
    fecharam = {lead_id for lead_id, motivo in desfecho.items() if motivo in config.RESULTADOS_FECHADOS}
    qualificados = {*_qualificados_na_conversa(db, ar, lidos), *(i for i, m in desfecho.items() if m == "Combinou retorno")}
    for lead_id, status, parceiro in db.execute(select(Lead.id, Lead.status, Lead.parceiro_id).where(
            Lead.tenant_id == ar, Lead.id.in_(lidos))):
        if parceiro:
            fecharam.add(lead_id)
        elif status in AVANCARAM:
            qualificados.add(lead_id)
    recusaram = {i for i, motivo in desfecho.items() if motivo in (config.RESULTADO_NAO_QUIS, *RECUSAS_DO_DESCARTE)}
    return qualificados - recusaram | fecharam, fecharam


def _porte(texto: str | None) -> str:
    texto = (texto or "").lower()
    return "micro" if "micro" in texto or texto == "me" else "pequeno" if "pequeno" in texto or texto == "epp" \
        else "demais" if "demais" in texto else ""


def _achar_perguntas(db, ar: int, casos: list[Caso]) -> None:
    """Qual pergunta final fechou o 1º contato, pelo texto que saiu: é assim que o "Variar" e o teste A/B são medidos. O
    texto passou pela marca (marca.aplicar, com quem assinou), então vale a pergunta como foi escrita e como ela ficou."""
    from . import marca

    das_campanhas = {c.campanha for c in casos if c.tipo == "parceiros"}
    if not das_campanhas:
        return
    escritas = {i: [p for p in (a, b) if p and p != config.CTA_VARIAR] for i, a, b in db.execute(select(
        Campanha.id, Campanha.cta, Campanha.cta_b).where(Campanha.tenant_id == ar)) if i in das_campanhas}
    # quem pode ter assinado: o que sai pela fila fica sem o nome de quem clicou, e assina o vendedor do lead ou o dono da campanha
    pessoas = db.execute(select(Usuario).where(or_(
        Usuario.id.in_(select(Mensagem.usuario_id).where(Mensagem.tenant_id == ar, Mensagem.campanha_id.in_(das_campanhas))),
        Usuario.id.in_(select(Lead.vendedor_id).where(Lead.tenant_id == ar)),
        Usuario.id.in_(select(Campanha.usuario_id).where(Campanha.id.in_(das_campanhas)))))).scalars().all()
    jeitos = {p: {_simples(p)} for p in config.CTAS}
    for pergunta in {p for lista in escritas.values() for p in lista} - set(config.CTAS):
        jeitos[pergunta] = {_simples(pergunta), *(_simples(marca.aplicar(pergunta, u, ar)) for u in pessoas)} - {""}
    primeiros = {(c.lead, c.campanha): c for c in casos if c.tipo == "parceiros"}
    for lead_id, camp_id, quando, corpo in db.execute(select(
            Mensagem.lead_id, Mensagem.campanha_id, Mensagem.criado_em, Mensagem.corpo).where(
            Mensagem.tenant_id == ar, Mensagem.campanha_id.in_(das_campanhas), Mensagem.direcao == "saida",
            Mensagem.status.in_(SAIRAM), Mensagem.angulo != "resposta").order_by(Mensagem.criado_em, Mensagem.id)):
        c = primeiros.get((lead_id, camp_id))
        if c is None or c.pergunta or quando != c.quando:
            continue
        texto = _simples(corpo)
        achadas = [p for p in (*escritas.get(camp_id, ()), *config.CTAS) if any(j in texto for j in jeitos[p])]
        c.pergunta = max(achadas, key=len, default="")


def _achar_versoes(db, ar: int, casos: list[Caso]) -> None:
    """Qual versão do 1º contato cada empresa recebeu, nas campanhas com o texto escrito por uma pessoa. Fica sem versão a que
    teve o texto mudado à mão e a que recebeu outro toque antes dele."""
    das_campanhas = {i: v for i, guardadas in db.execute(select(Campanha.id, Campanha.versoes).where(
        Campanha.tenant_id == ar, Campanha.versoes.is_not(None), Campanha.id.in_({c.campanha for c in casos})))
        if (v := versoes.ler(guardadas))}
    codigos = {(i, letra): versoes.codigo(v[letra]) for i, v in das_campanhas.items() for letra in versoes.LETRAS if v[letra]}
    primeiros = {(c.lead, c.campanha): c for c in casos
                 if c.campanha in das_campanhas and c.angulo == das_campanhas[c.campanha]["angulo"]}
    for lead_id, camp_id, letra in db.execute(select(Tarefa.lead_id, Tarefa.campanha_id, Tarefa.versao).where(
            Tarefa.tenant_id == ar, Tarefa.campanha_id.in_(das_campanhas), Tarefa.versao.is_not(None)).distinct()
            ) if primeiros else ():
        if (c := primeiros.get((lead_id, camp_id))) is not None:
            c.versao = codigos.get((camp_id, letra), "")


def _simples(texto: str) -> str:
    return " ".join((texto or "").split())


def _lista(texto: str | None) -> list:
    try:
        lista = json.loads(texto or "[]")
    except ValueError:
        return []
    return lista if isinstance(lista, list) else []


# ---------------------------------------------------------------- a chance de não ser sorte

def _beta(a: float, b: float) -> float:
    return lgamma(a) + lgamma(b) - lgamma(a + b)


def chance_de_ser_melhor(x: int, n: int, y: int, m: int) -> float:
    """A chance de a taxa verdadeira de `x em n` ser maior que a de `y em m`, sem supor nada antes (conta exata)."""
    a, b, c, d = x + 1, n - x + 1, y + 1, m - y + 1
    return min(1.0, sum(exp(_beta(c + i, b + d) - log(b + i) - _beta(1 + i, b) - _beta(c, d)) for i in range(a)))


def chance_de_ser_menor_que(x: int, n: int, taxa: float) -> float:
    """A chance de a taxa verdadeira de `x em n` ser menor que `taxa`."""
    return max(0.0, 1.0 - sum(exp(lgamma(n + 2) - lgamma(k + 1) - lgamma(n + 2 - k) + k * log(taxa)
                                  + (n + 1 - k) * log(1 - taxa)) for k in range(x + 1)))


def _dentro(pontos: list[Ponto], lado: str, grupo: str, vezes: float = 1.0) -> float | None:
    """A chance de o lado ganhar também entre as empresas do mesmo `grupo` (a campanha ou os canais), por Mantel-Haenszel.
    `vezes` = quanto elas variam a mais que a sorte. None = nenhum grupo com respostas tem os dois lados."""
    grupos = defaultdict(lambda: [0, 0, 0, 0])  # do lado, boas do lado, todas, todas as boas
    for p in pontos:
        x = grupos[getattr(p, grupo)]
        x[0] += p.lado == lado
        x[1] += p.lado == lado and p.boa
        x[2] += 1
        x[3] += p.boa
    sobra = espalha = 0.0
    for n, x, total, boas in grupos.values():
        if 0 < n < total:
            taxa = boas / total
            sobra += x - n * taxa
            espalha += n * (total - n) * taxa * (1 - taxa) / (total - 1)
    return 0.5 * erfc(-sobra / sqrt(2 * vezes * espalha)) if espalha else None


def _variacao_das_campanhas(pontos: list[Ponto]) -> tuple[float, int]:
    """Quantas vezes as campanhas do mesmo lado variam mais do que a sorte explicaria (1 = nada a mais), e com quantas
    campanhas além de uma por lado isso foi medido."""
    campanhas, lados = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    for p in pontos:
        for conta in (campanhas[p.lado, p.campanha], lados[p.lado]):
            conta[0] += 1
            conta[1] += p.boa
    soma = 0.0
    for (lado, _), (n, x) in campanhas.items():
        taxa = (lados[lado][1] + 0.5) / (lados[lado][0] + 1)
        soma += (x - n * taxa) ** 2 / (n * taxa * (1 - taxa))
    livres = len(campanhas) - len(lados)
    return (max(1.0, soma / livres), livres) if livres > 0 else (1.0, 1)


def _com_poucas_campanhas(chance: float, livres: int) -> float:
    """A mesma chance quando a variação foi medida em poucas campanhas e, por isso, pode ser maior do que pareceu (a
    distribuição t de Student no lugar da normal)."""
    z = NormalDist().inv_cdf(min(max(chance, 1e-12), 1 - 1e-12))
    angulo = atan(abs(z) / sqrt(livres))
    termo, soma = (cos(angulo), 0.0) if livres % 2 else (1.0, 0.0)
    for n in range(2 + livres % 2, livres + 1, 2):
        soma += termo
        termo *= cos(angulo) ** 2 * (n - 1) / n
    dentro = 2 / pi * (angulo + sin(angulo) * soma) if livres % 2 else sin(angulo) * soma
    return 0.5 + (dentro if z > 0 else -dentro) / 2


def _entre_campanhas(pontos: list[Ponto]) -> bool:
    """A maior parte das empresas está em campanhas de um lado só?"""
    lados = defaultdict(set)
    for p in pontos:
        lados[p.campanha].add(p.lado)
    return len(lados) > 1 and 2 * sum(1 for p in pontos if len(lados[p.campanha]) > 1) < len(pontos)


def _comparaveis(pontos: list[Ponto], minimo: int, campanhas: int = 1, lado=lambda p: p.lado) -> list[Ponto]:
    """As empresas que dá para comparar (nenhuma, se os lados saíram por canais diferentes). Quem recebe o 1º contato também
    por e-mail tem mais um jeito de responder, e isso não é mérito nem culpa do tom ou da cadência: quando cada campanha tem
    um lado só, entram as abordadas pelos mesmos canais, e cada lado precisa ter neles o mínimo de empresas e de campanhas.
    Senão, 12 que só receberam o WhatsApp decidiriam por 240 que receberam os dois."""
    if not _entre_campanhas(pontos):
        return pontos
    grupos = defaultdict(list)
    for p in pontos:
        grupos[p.canais, lado(p)].append(p)
    bastam = {k: g for k, g in grupos.items() if len(g) >= minimo and len({p.campanha for p in g}) >= campanhas}
    lados = Counter(canais for canais, _ in bastam)
    return [p for (canais, _), g in bastam.items() if lados[canais] > 1 for p in g]


def _chance(pontos: list[Ponto], lado: str) -> tuple[float, float, bool]:
    """A chance de `lado` ser melhor de verdade que todos os outros juntos, descontada a campanha: a menor e a maior que os
    números sustentam (a menor para dizer que é melhor, a maior para dizer que é pior) e se há campanhas bastantes."""
    x, n = sum(p.boa for p in pontos if p.lado == lado), sum(1 for p in pontos if p.lado == lado)
    y, m = sum(p.boa for p in pontos) - x, len(pontos) - n
    chance = chance_de_ser_melhor(x, n, y, m)
    if len({p.campanha for p in pontos}) < 2:  # uma campanha só, ou conversas que não são de campanha
        return chance, chance, True
    if not _entre_campanhas(pontos):
        dentro = _dentro(pontos, lado, "campanha")
        return (min(chance, dentro), max(chance, dentro), True) if dentro is not None else (0.0, 1.0, True)
    vezes, livres = _variacao_das_campanhas(pontos)
    chance = chance_de_ser_melhor(*(round(v / vezes) for v in (x, n, y, m)))
    # um lado pode ter mais empresas com os dois canais que o outro: precisa ganhar também entre as dos mesmos canais
    dentro = _dentro(pontos, lado, "canais", vezes) if len({p.canais for p in pontos}) > 1 else None
    menor, maior = (_com_poucas_campanhas(c, livres) for c in sorted((chance, chance if dentro is None else dentro)))
    dele, dos_outros = (len({p.campanha for p in pontos if (p.lado == lado) is sim}) for sim in (True, False))
    return menor, maior, min(dele, dos_outros) >= MINIMO_DE_CAMPANHAS


def _epocas(pontos: list[Ponto], lado: str) -> tuple[str, str] | None:
    """Quando `lado` e os outros foram usados, se foi em épocas diferentes (três quartos de um depois de três quartos do outro).
    None = no mesmo período. De um mês para o outro muda muito mais do que a escolha: a lista, o texto, o número, a época do ano."""
    dele, outros = (sorted(p.quando for p in pontos if (p.lado == lado) is sim) for sim in (True, False))
    if not dele or not outros:
        return None

    def depois(novo: list, velho: list) -> tuple | None:
        comeca, acaba = novo[len(novo) // 4].date(), velho[-1 - len(velho) // 4].date()
        return (f"a partir de {comeca:%d/%m}", f"até {acaba:%d/%m}") if (comeca - acaba).days >= OUTRA_EPOCA else None

    antes = depois(outros, dele)
    return depois(dele, outros) or (antes and antes[::-1])


# ---------------------------------------------------------------- comparar

@dataclass
class Grupo:
    codigo: str
    nome: str
    empresas: int = 0
    boas: int = 0
    maduras: int = 0       # as que já tiveram MADURA dias: só nelas dá para ver o interesse e o desfecho
    interessadas: int = 0
    qualificadas: int = 0
    fechadas: int = 0
    campanhas: set = field(default_factory=set)

    @property
    def taxa(self) -> float:
        return self.boas / self.empresas if self.empresas else 0.0

    def somar(self, p: Ponto) -> None:
        self.empresas += 1
        self.boas += p.boa
        self.maduras += p.madura
        self.interessadas += p.madura and p.interessou
        self.qualificadas += p.madura and p.qualificou
        self.fechadas += p.madura and p.fechou
        self.campanhas.add(p.campanha)

    def numeros(self) -> dict:
        return {"nome": self.nome, "empresas": self.empresas, "boas": self.boas, "taxa": util.porcentagem(100 * self.taxa)}

    def funil(self) -> dict:
        return {**self.numeros(), "maduras": self.maduras, "interessadas": self.interessadas,
                "qualificadas": self.qualificadas, "fechadas": self.fechadas}


@dataclass
class Contas:
    """O que as contas do dia acharam."""
    achados: dict = field(default_factory=dict)     # chave → os campos do Aprendizado
    conferidos: dict = field(default_factory=dict)  # chave aprovada que não é (mais) um achado → os números de hoje
    desmentidos: set = field(default_factory=set)   # chaves que os números de hoje mostram ao contrário
    andamento: list = field(default_factory=list)   # o que ainda não dá para dizer, e o que falta
    duvidas: dict = field(default_factory=dict)     # de cada comparação feita, a chance de o resultado ser só sorte
    decididos: dict = field(default_factory=dict)   # chave aprovada → (quando, o que as contas mostravam naquele dia)
    depois: dict = field(default_factory=dict)      # chave aprovada → o que ela trouxe desde então

    def juntar(self, parte: "Contas") -> None:
        self.achados.update(parte.achados)
        self.conferidos.update(parte.conferidos)
        self.desmentidos |= parte.desmentidos
        self.andamento += parte.andamento
        self.duvidas.update(parte.duvidas)
        self.depois.update(parte.depois)


def _chave(tipo: str, escopo: str, codigo: str) -> str:
    return f"{tipo}|{escopo}|{codigo}"[:160]


def _pontos(casos: list[Caso], lado, dias: int = JANELA) -> list[Ponto]:
    """Cada empresa no lado que `lado(caso)` diz (vazio = fora da comparação)."""
    com_lado = [(lado(c), c) for c in casos]
    return [Ponto(str(k), _boa(c, dias), c.quando, c.campanha, c.madura, c.interessou_a_tempo, c.qualificou, c.fechou,
                  _canal_do_primeiro(c)) for k, c in com_lado if k or k == 0]


def _agrupar(pontos: list[Ponto], nome) -> dict[str, Grupo]:
    grupos: dict[str, Grupo] = {}
    for p in pontos:
        grupos.setdefault(p.lado, Grupo(p.lado, nome(p.lado) or "")).somar(p)
    return grupos


def _juntar(grupos: list[Grupo]) -> Grupo:
    return Grupo("outros", grupos[0].nome if len(grupos) == 1 else OUTRAS, *(sum(getattr(g, campo) for g in grupos) for campo in (
        "empresas", "boas", "maduras", "interessadas", "qualificadas", "fechadas")))


def _comparar(contas: Contas, tipo: str, escopo: str, assunto: str, pontos: list[Ponto], nome, escrever,
              minimo: int = MINIMO, campanhas: int = 2, campanha_id: int | None = None, mostrar_andamento: bool = True,
              funil: bool = True, experimentar: str = "") -> bool:
    """Cada lado contra todos os outros juntos: o melhor vira um achado, o aprovado é conferido e o pior é desmentido.
    `escrever(lado, outros)` devolve o título, onde vale e o que mais for guardar. `experimentar` = o que sugerir a quem só usou
    uma opção. Devolve se achou alguma coisa."""
    grupos = _agrupar(pontos, nome)
    _medir_os_aprovados(contas, tipo, escopo, pontos, nome, minimo)
    ordem = sorted(grupos.values(), key=lambda g: -g.empresas)

    def esperar(falta: str, perto: int = 10**6) -> bool:
        if mostrar_andamento:
            contas.andamento.append({"assunto": assunto, "grupos": [g.numeros() for g in ordem[:4]], "perto": perto,
                                     "falta": falta})
        return False

    if len(ordem) < 2 or ordem[1].empresas < 5:  # quase tudo foi com uma opção só: não há o que comparar
        return esperar(experimentar, 10**7) if experimentar and ordem and ordem[0].empresas >= minimo else False
    prontos = [g for g in grupos.values() if g.empresas >= minimo and len(g.campanhas) >= campanhas]
    if len(prontos) < 2:
        segundo = ordem[1]
        faltam = max(minimo - segundo.empresas, 0)
        return esperar(f"{'falta' if faltam == 1 else 'faltam'} {faltam} em \"{segundo.nome}\"" if faltam
                       else "falta outra campanha de cada lado", segundo.empresas)
    dentro = {g.codigo for g in prontos}
    todos = [p for p in pontos if p.lado in dentro]
    pontos = _comparaveis(todos, minimo, campanhas)
    if not pontos:
        return esperar("as opções saíram por canais diferentes: para comparar, use todas pelos mesmos")
    entre = ", entre as abordadas pelos mesmos canais" if len(pontos) < len(todos) else ""
    ordem, achou = sorted(_agrupar(pontos, nome).values(), key=lambda g: (-g.taxa, -g.empresas)), False
    for a in ordem:
        chave, b = _chave(tipo, escopo, a.codigo), _juntar([g for g in ordem if g is not a])
        menor, maior, bastantes = _chance(pontos, a.codigo)
        if 100 * maior <= 100 - CONFIANCA:
            contas.desmentidos.add(chave)
        if a is ordem[0]:
            achou = (100 * menor >= CONFIANCA and a.taxa >= DIFERENCA * b.taxa and a.boas >= MINIMO_DE_BOAS)
        if a is ordem[0] or chave in contas.decididos:
            contas.duvidas[chave] = min(1.0, len(ordem) * (1 - menor))
        if a is ordem[0] and achou or chave in contas.decididos:
            lista = contas.achados if a is ordem[0] and achou else contas.conferidos
            # o aprovado passa a ser usado em tudo, e os outros ficam para trás: esse é medido desde a aprovação
            epocas = None if chave in contas.decididos else _epocas(pontos, a.codigo)
            lista[chave] = _achado(tipo, a, b, {**escrever(a, b), "entre": entre}, len(ordem) == 2, campanha_id, funil,
                                   bastantes, menor, epocas)
    return achou or esperar("sem diferença clara até aqui")


def _achado(tipo: str, a: Grupo, b: Grupo, feito: dict, dois: bool, campanha_id: int | None, funil: bool, bastantes: bool,
            chance: float, epocas: tuple | None = None) -> dict:
    """O que a tela mostra de uma comparação. A confiança é a chance crua até `_firmes` descontar as comparações do dia. Em
    `epocas` diferentes, ou com poucas campanhas, não chega a firme."""
    com, sem = feito.get("com", _entre_aspas(a.nome)), feito.get("sem", _entre_aspas(b.nome) if dois else b.nome)
    alertas = [feito.get("alerta", "")]
    if epocas:
        alertas.append(f"São épocas diferentes: com {com}, a maior parte saiu {epocas[0]}; com {sem}, {epocas[1]}. A diferença pode "
                       "vir daí. Para comparar, use as opções no mesmo período.")
    if funil and a.taxa > b.taxa and min(a.maduras, b.maduras) >= MINIMO and 100 * chance_de_ser_melhor(
            b.interessadas, b.maduras, a.interessadas, a.maduras) >= CONFIANCA:
        alertas.append(f"Responderam mais, mas com menos interesse: {a.interessadas} de {a.maduras}, contra {b.interessadas} "
                       f"de {b.maduras}.")
    # nas campanhas isto está no quadro de cada lado; quem fechou também foi qualificado
    no_fim = f" Leads qualificados: {a.qualificadas}, contra {b.qualificadas}; fecharam: {a.fechadas}, contra {b.fechadas}." \
        if not funil and a.qualificadas + b.qualificadas else ""
    return _campos(
        tipo, feito["titulo"], f"{feito['onde']}{feito.get('entre', '')}, {a.boas} de {a.empresas} "
        f"{feito.get('quem', 'empresas responderam sem recusar')} com {com} ({util.porcentagem(100 * a.taxa)}); com {sem}, "
        f"{b.boas} de {b.empresas} ({util.porcentagem(100 * b.taxa)})."
        + no_fim,
        feito.get("sugestao") or sugerir(tipo, a.codigo, a.nome), chance, campanha_id,
        {"a": a.funil() if funil else a.numeros(), "b": b.funil() if funil else b.numeros(), "onde": feito["onde"],
         "casos": a.empresas + b.empresas, "alerta": " ".join(x for x in alertas if x), **feito.get("guardar", {})},
        FIRME if bastantes and not epocas else FIRME - 1)


def _campos(tipo: str, titulo: str, texto: str, sugestao: str, chance: float, campanha_id: int | None, numeros: dict,
            teto: int = 99) -> dict:
    achado = {"tipo": tipo, "campanha_id": campanha_id, "titulo": titulo[:200], "texto": texto, "sugestao": sugestao,
              "numeros": {k: v for k, v in numeros.items() if v}, "teto": 99 if teto >= FIRME else teto}
    _marcar(achado, chance)
    return achado


def _marcar(achado: dict, chance: float) -> None:
    achado["confianca"] = max(0, min(int(100 * chance + 1e-6), achado["teto"]))
    achado["firme"] = achado["confianca"] >= FIRME


def como_se_mede(chave: str) -> str:
    """A chave da comparação que confere o aprovado. O que ganhou um teste A/B é conferido no conjunto das campanhas: a do
    teste já terminou e não muda mais."""
    if chave.startswith("ab|"):
        return _chave("pergunta", "parceiros", chave.rsplit("|", 1)[1])
    if chave.startswith("texto|"):  # texto|tipo da campanha|as duas versões|a que ganhou
        return _chave("texto", chave.split("|")[1], chave.rsplit("|", 1)[1])
    return chave


def _contra_as_outras(pontos: list[Ponto], codigo: str, nome) -> tuple[Grupo, Grupo]:
    com, sem = Grupo(codigo, nome(codigo) or "a escolha aprovada"), Grupo("outros", "as outras")
    for p in pontos:
        (com if p.lado == codigo else sem).somar(p)
    return com, sem


def _medir_os_aprovados(contas: Contas, tipo: str, escopo: str, pontos: list[Ponto], nome, minimo: int = MINIMO) -> None:
    """O que cada escolha aprovada trouxe desde a aprovação, contra as outras no mesmo período. Se as outras pararam de ser
    usadas, mostra ao lado o que a marca tinha antes (os dois lados juntos: o melhor lado daquele dia sempre parece melhor do
    que é), mas sem dizer se confirmou: de um mês para o outro muda muito mais do que a escolha."""
    comeco = f"{tipo}|{escopo}|"
    for chave, (quando, antes) in contas.decididos.items():
        codigo = como_se_mede(chave).removeprefix(comeco)
        if not como_se_mede(chave).startswith(comeco) or "|" in codigo:
            continue
        novos = [p for p in pontos if p.quando > quando]
        com, sem = _contra_as_outras(novos, codigo, nome)
        if not com.empresas:
            continue
        medida = {}
        lados = [antes[k] for k in ("a", "b") if antes.get(k)]
        n, x = sum(lado["empresas"] for lado in lados), sum(lado["boas"] for lado in lados)
        if com.empresas < minimo:
            medida["faltam"] = minimo - com.empresas
        elif sem.empresas >= minimo:
            menor, maior = 0.0, 1.0  # se saíram por canais diferentes, não dá para dizer
            if mesmos := _comparaveis(novos, minimo, lado=lambda p, codigo=codigo: p.lado == codigo):
                (com, sem), (menor, maior, _) = _contra_as_outras(mesmos, codigo, nome), _chance(mesmos, codigo)
            medida["veredito"] = ("confirmou" if 100 * menor >= CONFIANCA else "nao_confirmou" if 100 * maior <= 100 - CONFIANCA
                                  else "igual")
        elif n:
            medida["antes"] = {"empresas": n, "boas": x, "taxa": util.porcentagem(100 * x / n)}
        contas.depois[chave] = {"com": com.numeros(), "sem": sem.numeros() if sem.empresas else None, **medida}


def _firmes(contas: Contas, vezes: int = REVISOES, ao_menos: int = 0) -> None:
    """A confiança de cada achado depois dos descontos do dia: o de quantas comparações foram feitas (Benjamini-Hochberg:
    comparando muita coisa, sempre aparece alguma diferença por sorte) e o de refazer a conta todo dia. `ao_menos` = quantas
    foram ontem, quando parte das contas de hoje falhou."""
    ordem = sorted(contas.duvidas.items(), key=lambda par: -par[1])
    feitas, menor = max(len(ordem), ao_menos), 1.0
    for n, (chave, duvida) in zip(range(len(ordem), 0, -1), ordem):
        menor = min(menor, duvida * feitas / n)
        for lista in (contas.achados, contas.conferidos):
            if chave in lista:
                _marcar(lista[chave], 1 - vezes * menor)


def _so_uma_hora(contas: Contas, minimo: int, visivel: int) -> None:
    """Depois dos descontos: a metade do dia só aparece se disser mais do que a faixa de horas (a faixa ficou fora da tela ou
    não chegou a `minimo`, e ela chegou)."""
    for chave in [k for k in contas.achados if k.startswith("periodo|")]:
        escopo = chave.split("|", 1)[1].rsplit("|", 1)[0]
        hora = max((a["confianca"] for k, a in contas.achados.items() if k.rsplit("|", 1)[0] == f"hora|{escopo}"), default=0)
        if hora >= visivel and (hora >= minimo or contas.achados[chave]["confianca"] < minimo):
            achado = contas.achados.pop(chave)
            if chave in contas.decididos:
                contas.conferidos[chave] = achado


def _entre_aspas(nome: str) -> str:
    return f'"{nome}"'


def _nome_do_angulo(angulo: str) -> str:
    from .web import nome_do_angulo

    return nome_do_angulo(angulo, config.ANGULOS.get(angulo) or OUTROS_ANGULOS.get(angulo, "")) or "Sem nome"


def _no_prazo(casos: list[Caso], dias: int = JANELA) -> list[Caso]:
    """As empresas que já tiveram `dias` para responder."""
    return [c for c in casos if c.quando <= agora() - timedelta(days=dias)]


def _encurtar(texto: str, letras: int = 110) -> str:
    texto = limpo(_simples(texto), 1000)
    return texto if len(texto) <= letras else texto[:letras].rsplit(" ", 1)[0] + "…"


def nomes_das_versoes(a: dict, b: dict) -> tuple[str, str]:
    """Como as telas chamam as duas versões do 1º contato: pelo que só cada uma diz (versoes.nomes)."""
    return versoes.nomes(a, b, lambda texto: _encurtar(texto, 70))


# ---------------------------------------------------------------- o que fazer com cada um

def sugerir(tipo: str, codigo: str, nome: str) -> str:
    """O que fazer, em uma frase que se entende sozinha: é a mesma no cartão, no pedido do agente e na recomendação geral."""
    if tipo in DOS_ATENDIMENTOS:
        conta, lado = codigo.split("|")
        return DOS_ATENDIMENTOS[tipo][conta][3][lado]
    if tipo == "objecao":
        return f"{DA_OBJECAO[codigo][0].upper()}{DA_OBJECAO[codigo][1:]}."
    if tipo == "canal":
        return "Usar o WhatsApp e o e-mail juntos no 1º contato." if codigo == "dois" \
            else f"Começar por {nome} quando a empresa tiver os dois."
    return {
        "abordagem": f'Começar pela abordagem "{nome}".',
        "segmento": f'Dar prioridade ao segmento "{nome}" nas próximas campanhas.',
        "hora": f"Dar preferência ao 1º contato {nome}.", "periodo": f"Dar preferência ao 1º contato {nome}.",
        "dia": f"Dar preferência ao 1º contato {nome}.",
        "tom": f'Usar o tom "{nome}" nas próximas campanhas.',
        "pergunta": f'Usar a pergunta final "{nome}" nas próximas campanhas.',
        "ab": f'Usar a pergunta final "{nome}" nas próximas campanhas.',
        "cadencia": f'Usar a cadência "{nome}" nas próximas campanhas.',
        "intervalo": f"Usar cadências com {nome} entre o 1º e o 2º contato.",
        # sem "tirar da cadência": o toque que mais traz resposta também pode ser o que mais traz recusa
        "recusa": f'Rever o texto do toque "{nome}": ele traz mais recusa que os outros.',
        "toque": f'Trocar o texto do toque "{nome}" ou tirar da cadência.'}.get(tipo, "")


def _onde(tipo: str, canal: str = "") -> str:
    nome = TIPOS_CAMPANHA.get(tipo, tipo)
    return f"Nas campanhas de {nome[0].lower()}{nome[1:]}" + (f" por {NOS_CANAIS.get(canal, canal)}" if canal else "")


def geral(chave: str) -> dict | None:
    """O que um aprendizado diz quando vira recomendação para todas as marcas, montado só pelo código dele e com os textos do
    próprio sistema: nada do que a marca escreveu, nem o nome nem os números dela, tem como sair por aqui. None = não pode
    ser geral (segmento, cadência, teste A/B, texto do 1º contato, toque, preço e o que a marca escreveu são só dela)."""
    from . import memoria

    tipo, *partes = chave.split("|")
    codigo, escopo = partes[-1], partes[:-1]
    if tipo == "objecao" and len(escopo) == 1 and codigo not in ("condicoes", "nenhuma"):
        objecao, nome = memoria.OBJECOES.get(escopo[0], ""), DA_OBJECAO.get(codigo, "")
        onde = f'Depois de "{objecao.lower()}"' if objecao else ""
    elif tipo in DOS_ATENDIMENTOS and len(escopo) == 1:
        nome = DOS_ATENDIMENTOS[tipo].get(escopo[0], (0, {}))[1].get(codigo, "")
        onde, codigo = "Nas conversas", f"{escopo[0]}|{codigo}"
    else:
        nomes, partes_do_escopo = {
            "canal": (NOS_CANAIS, 1), "tom": (config.TONS, 1), "pergunta": ({codigo: pergunta_do_codigo(codigo)}, 1),
            "intervalo": ({str(n): _dias(n) for n in range(1, 61)}, 1), "abordagem": ({**config.ANGULOS, **OUTROS_ANGULOS}, 2),
            "hora": ({f"{h:02d}": nome for h, nome in FAIXAS.items()}, 2), "periodo": (PERIODOS, 2),
            "dia": ({str(n): nome for n, nome in enumerate(NOS_DIAS)}, 2)}.get(tipo, ({}, 0))
        nome = nomes.get(codigo, "") if len(escopo) == partes_do_escopo else ""
        onde = _onde(*escopo) if nome and escopo[0] in TIPOS_CAMPANHA else ""
    return {"tipo": tipo, "onde": onde, "sugestao": sugerir(tipo, codigo, nome)} if nome and onde else None


def _dias(n: int) -> str:
    return "1 dia" if n == 1 else f"{n} dias"


def _codigo_da_pergunta(pergunta: str) -> str:
    return hashlib.sha256(pergunta.encode()).hexdigest()[:12]


def pergunta_do_codigo(codigo: str) -> str:
    """A pergunta pronta do sistema com este código. A que a marca escreveu não se acha por aqui."""
    return next((p for p in config.CTAS if _codigo_da_pergunta(p) == codigo), "")


# ---------------------------------------------------------------- as campanhas

def _faixa(quando: datetime) -> int:
    return max((h for h in FAIXAS if h <= quando.hour), default=7)


def _mesmo_toque(angulo: str, dia: date):
    """O que faz do WhatsApp e do e-mail um toque só: o ângulo, nas cadências da IA; nas da equipe, que não têm, o dia."""
    return angulo or dia


def _contatos(caso: Caso) -> list[int]:
    """O número do contato de cada mensagem: o WhatsApp e o e-mail do mesmo toque são um contato só."""
    numeros, vistos = [], []  # vistos: (o toque, canais)
    for quando, canal, angulo in caso.toques:
        toque = _mesmo_toque(angulo, quando.date())
        n = next((i for i, (outro, canais) in enumerate(vistos) if outro == toque and canal not in canais), None)
        if n is None:
            n = len(vistos)
            vistos.append((toque, set()))
        vistos[n][1].add(canal)
        numeros.append(n + 1)
    return numeros


def _primeiro_contato(caso: Caso) -> dict[str, datetime]:
    """Por onde o 1º contato saiu, e quando."""
    canais: dict[str, datetime] = {}
    for (quando, canal, _), n in zip(caso.toques, _contatos(caso)):
        if n == 1:
            canais.setdefault(canal, quando)
    return canais


def _canal_do_primeiro(caso: Caso) -> str:
    """Vale o plano: quem responde logo por um canal nem chega a receber pelo outro, e contar essa empresa como "só" dele
    faria ele sozinho parecer melhor do que é."""
    canais = set() if caso.sem_canal else _primeiro_contato(caso).keys() | caso.planejados
    return "dois" if canais == {"whatsapp", "email"} else next(iter(canais)) if len(canais) == 1 else ""


def _no_canal(casos: list[Caso], canal: str, respostas: str = "dele") -> list[Caso]:
    """Quem recebeu o 1º contato por este canal, na hora em que saiu por ele. Vale a resposta que veio por ele ("dele"), por
    qualquer canal do 1º contato ("do primeiro": o e-mail que só entra no 2º toque é da cadência, e não do tom) ou por
    qualquer um ("todas")."""
    lista = []
    for c, canais in ((c, _primeiro_contato(c)) for c in casos):
        if canal in canais:
            vale = respostas == "todas" or c.respondeu_por in (canais if respostas == "do primeiro" else (canal,))
            lista.append(replace(c, quando=canais[canal], respondeu=c.respondeu if vale else None))
    return lista


def _no_dia(casos: list[Caso], contas: Contas, escopo: str, assunto: str, onde: str, **regras) -> None:
    """Quando o 1º contato rende mais: faixa de 2 horas, manhã ou tarde (`_so_uma_hora` escolhe a que fica) e dia da semana."""
    def escrever(outros: str):
        return lambda a, b: {
            "titulo": f"O 1º contato {a.nome} trouxe mais resposta", "onde": onde, "com": f"o 1º contato {a.nome}",
            "sem": f"o 1º contato {b.nome}" if b.nome != OUTRAS else outros}

    _comparar(contas, "hora", escopo, f"{assunto}: horário do 1º contato",
              _pontos(casos, lambda c: f"{_faixa(c.quando):02d}"), lambda k: FAIXAS.get(int(k), ""),
              escrever("os outros horários"), **regras)
    _comparar(contas, "periodo", escopo, f"{assunto}: manhã ou tarde",
              _pontos(casos, lambda c: "manha" if c.quando.hour < 12 else "tarde"), PERIODOS.get, escrever("o outro período"),
              **{**regras, "mostrar_andamento": False})
    _comparar(contas, "dia", escopo, f"{assunto}: dia do 1º contato", _pontos(casos, lambda c: str(c.quando.weekday())),
              lambda k: NOS_DIAS[int(k)], escrever("os outros dias"), **regras)


def _comparar_campanhas(db, ar: int, casos: list[Caso], contas: Contas) -> dict:
    from . import textos_prontos

    segmentos = {i: limpo(n, 80) for i, n in db.execute(select(Categoria.id, Categoria.nome))}
    cadencias = {str(i): limpo(n, 80) for i, n in db.execute(select(Cadencia.id, Cadencia.nome).where(
        (Cadencia.tenant_id == ar) | Cadencia.tenant_id.is_(None)))}
    feriados = {dia for ano in {c.quando.year + n for c in casos for n in (0, 1)} for dia in util.feriados_nacionais(ano)}
    esperas = _esperas(casos, _intervalo_das_cadencias(db, cadencias), feriados)
    for tipo, nome_do_tipo in TIPOS_CAMPANHA.items():
        todos = [c for c in casos if c.tipo == tipo]
        do_tipo, onde = _no_prazo(todos), _onde(tipo)
        # aqui o canal é o que se compara, e não algo a descontar
        _comparar(contas, "canal", tipo, f"{nome_do_tipo}: canal do 1º contato",
                  [replace(p, canais="") for p in _pontos(do_tipo, _canal_do_primeiro)], lambda k: NOS_CANAIS.get(k, k),
                  lambda a, b, onde=onde: {
                      "titulo": f"O 1º contato por {a.nome} trouxe mais resposta", "onde": onde,
                      "com": f"o 1º contato por {a.nome}", "sem": f"o 1º contato por {b.nome}" if b.nome != OUTRAS
                      else "os outros jeitos", "alerta": "Quem só tem um dos dois contatos pode ser um tipo diferente de empresa."})
        por_canal = {canal: _no_canal(todos, canal) for canal in ("whatsapp", "email")}
        boas = {canal: sum(_boa(c) for c in _no_prazo(lista)) for canal, lista in por_canal.items()}
        for canal, lista in por_canal.items():
            if boas[canal] >= MINIMO_DO_CANAL:  # com tão pouca resposta, nada se destaca
                _comparar_no_canal(contas, _no_prazo(lista), tipo, canal, segmentos)
        # o que é da campanha inteira, só entre quem ela abordou pelo canal que mais traz resposta: o tom das campanhas que saem
        # só por e-mail pareceria pior, e a diferença seria do canal
        principal = max(por_canal, key=lambda canal: (boas[canal], len(por_canal[canal])))
        do_canal, onde = _no_prazo(_no_canal(todos, principal, "do primeiro")), _onde(tipo, principal)
        assunto = f"{nome_do_tipo} por {NOS_CANAIS[principal]}"

        def se_so_uma(opcao, sugestao: str, todos=todos) -> str:
            """Quem já usa outra, há poucos dias ou por outro canal, não precisa ouvir para experimentar."""
            return sugestao if len({opcao(c) for c in todos} - {None, ""}) == 1 else ""

        if tipo == "parceiros":  # nas outras, e nos textos prontos, o texto não segue o tom
            def o_tom(c: Caso) -> str:
                return c.tom if c.tom in config.TONS and c.angulo not in textos_prontos.ANGULOS else ""

            _comparar(contas, "tom", tipo, f"{assunto}: tom das mensagens", _pontos(do_canal, o_tom), config.TONS.get,
                      lambda a, _b, onde=onde: {"titulo": f'O tom "{a.nome}" trouxe mais resposta', "onde": onde},
                      experimentar=se_so_uma(o_tom, "só um tom foi usado: experimente outro em parte das próximas campanhas"))
            _comparar_perguntas(contas, "pergunta", tipo, f"{assunto}: pergunta final", onde, do_canal,
                                experimentar=se_so_uma(lambda c: c.pergunta,
                                                       "só uma pergunta foi usada: faça o teste A/B da Nova campanha"))

        def a_cadencia(c: Caso) -> int | None:
            return c.cadencia if str(c.cadencia) in cadencias else None

        _comparar(contas, "cadencia", tipo, f"{assunto}: cadência",
                  _pontos(_no_prazo(_no_canal(todos, principal, "todas"), MADURA), a_cadencia, MADURA), cadencias.get,
                  lambda a, _b, onde=onde: {"titulo": f'A cadência "{a.nome}" trouxe mais resposta', "onde": onde},
                  # nas outras campanhas a cadência é uma só, a do sistema
                  experimentar=se_so_uma(a_cadencia, "só uma cadência foi usada: experimente outra em parte das próximas campanhas")
                  if tipo == "parceiros" else "")
        com_espera = [c for c in _no_prazo(todos, JANELA_DO_INTERVALO) if c.campanha in esperas]
        # antes do menor dos intervalos nenhum fez diferença ainda: quem respondeu até ali sai dos dois lados. Em dias úteis: na
        # campanha da sexta, quem lê no trabalho só responde na segunda, e isso não é efeito do 2º contato
        corte = min((esperas[c.campanha][1] for c in com_espera), default=0)
        com_espera = _no_canal([c for c in com_espera if not c.respondeu
                                or c.respondeu >= _uteis_depois(c.quando, corte, feriados)], principal, "do primeiro")
        # quando cada cadência tem o seu intervalo, as duas contas são a mesma: fica a da cadência
        pares = {(c.cadencia, esperas[c.campanha][0]) for c in com_espera}
        if len(pares) > min(len({cadencia for cadencia, _ in pares}), len({dias for _, dias in pares})):
            _comparar(contas, "intervalo", tipo, f"{assunto}: dias entre o 1º e o 2º contato",
                      _pontos(com_espera, lambda c: esperas[c.campanha][0], JANELA_DO_INTERVALO), lambda k: _dias(int(k)),
                      lambda a, b, onde=onde, corte=corte: {
                          "titulo": f"Esperar {a.nome} até o 2º contato trouxe mais resposta",
                          "onde": onde + {0: "", 1: ", entre quem não respondeu no 1º dia útil"}.get(
                              corte, f", entre quem não respondeu nos {corte} primeiros dias úteis"),
                          "com": f"{a.nome} entre o 1º e o 2º contato", "sem": b.nome if b.nome != OUTRAS
                          else "os outros intervalos"})
    return {"funil": [{"campanhas": nome, "tipo": tipo, **_funil(lista)} for tipo, nome in TIPOS_CAMPANHA.items()
                      if (lista := [c for c in casos if c.tipo == tipo])],
            "parecidas": _parecidas(casos), "portes": _portes(casos), "quando": _quando_respondem(casos)}


def _comparar_no_canal(contas: Contas, lista: list[Caso], tipo: str, canal: str, segmentos: dict[int, str]) -> None:
    onde, escopo = _onde(tipo, canal), f"{tipo}|{canal}"
    assunto = f"{TIPOS_CAMPANHA[tipo]} por {NOS_CANAIS[canal]}"

    def da_abordagem(com: str = ""):
        return lambda a, _b: {"titulo": f'A abordagem "{a.nome}" trouxe mais resposta{com}', "onde": onde + com,
                              **({"sugestao": f'Começar pela abordagem "{a.nome}"{com}.'} if com else {})}

    # quando cada cadência tem a sua abordagem, as duas contas são a mesma: fica a da cadência
    if len({(c.cadencia, c.angulo) for c in lista}) > min(len({c.cadencia for c in lista}), len({c.angulo for c in lista})):
        _comparar(contas, "abordagem", escopo, f"{assunto}: abordagem", _pontos(lista, lambda c: c.angulo), _nome_do_angulo,
                  da_abordagem())
        for segmento in sorted({c.segmento for c in lista if c.segmento in segmentos}):
            _comparar(contas, "abordagem", f"{escopo}|{segmento}", f"{assunto}, {segmentos[segmento]}: abordagem",
                      _pontos([c for c in lista if c.segmento == segmento], lambda c: c.angulo), _nome_do_angulo,
                      da_abordagem(f' com "{segmentos[segmento]}"'), mostrar_andamento=False)
    _comparar(contas, "segmento", escopo, f"{assunto}: segmento",
              _pontos(lista, lambda c: c.segmento if c.segmento in segmentos else None), lambda k: segmentos.get(int(k), ""),
              lambda a, _b: {"titulo": f'O segmento "{a.nome}" respondeu mais', "onde": onde})
    _no_dia(lista, contas, escopo, assunto, onde)


def _intervalo_das_cadencias(db, cadencias: dict) -> dict[int, int]:
    """Cadência → dias entre o 1º e o 2º contato, como ela foi montada."""
    dias = defaultdict(set)
    for cadencia, dia in db.execute(select(PassoCadencia.cadencia_id, PassoCadencia.dia).where(
            PassoCadencia.cadencia_id.in_([int(i) for i in cadencias]))):
        dias[cadencia].add(dia)
    return {i: sorted(d)[1] - sorted(d)[0] for i, d in dias.items() if len(d) > 1}


def _util(dia: date, feriados: set[date]) -> bool:
    return dia.weekday() < 5 and dia not in feriados


def _uteis_depois(quando: datetime, quantos: int, feriados: set[date]) -> datetime:
    """A mesma hora, `quantos` dias úteis depois."""
    while quantos > 0:
        quando += timedelta(days=1)
        quantos -= _util(quando.date(), feriados)
    return quando


def _esperas(casos: list[Caso], das_cadencias: dict[int, int], feriados: set[date]) -> dict[int, tuple[int, int]]:
    """Campanha → (quantos dias entre o 1º e o 2º contato, quantos deles úteis), pelo que saiu: a cadência pode ter mudado
    depois. O fim de semana e o feriado empurram o 2º contato: quem o recebeu logo depois deles podia estar marcado para
    qualquer um dos dias parados. Senão, a mesma cadência seriam duas, a de terça e a de sexta. Vale o número que serve para
    mais empresas da campanha; no empate, para mais empresas da mesma cadência, depois o de hoje da cadência e, por fim, o que
    esperaram mesmo."""
    servem, da_cadencia = defaultdict(Counter), defaultdict(Counter)  # quantos dias → para quantas empresas esse número serve
    uteis = defaultdict(Counter)
    cadencias = {c.campanha: c.cadencia for c in casos}
    for c in casos:
        segundo = next((quando.date() for (quando, *_), n in zip(c.toques, _contatos(c)) if n == 2), None)
        if segundo:
            esperou, folga = (segundo - c.quando.date()).days, 0
            while folga < esperou - 1 and not _util(segundo - timedelta(days=folga + 1), feriados):
                folga += 1
            uteis[c.campanha][sum(_util(c.quando.date() + timedelta(days=n + 1), feriados) for n in range(esperou))] += 1
            for conta in (servem[c.campanha], da_cadencia[c.cadencia or f"campanha {c.campanha}"]):
                conta.update(range(esperou - folga, esperou + 1))
    esperas = {}
    for campanha, dias in servem.items():
        cadencia = cadencias[campanha]
        todas, hoje = da_cadencia[cadencia or f"campanha {campanha}"], das_cadencias.get(cadencia)
        esperas[campanha] = (max(dias, key=lambda n: (dias[n], todas[n], n == hoje, n)),
                             max(uteis[campanha], key=lambda n: (uteis[campanha][n], -n)))
    return esperas


def _comparar_perguntas(contas: Contas, tipo: str, escopo: str, assunto: str, onde: str, casos: list[Caso],
                        guardar: dict | None = None, **regras) -> None:
    casos = [c for c in casos if c.pergunta]
    textos = {_codigo_da_pergunta(p): p for p in {c.pergunta for c in casos}}
    _comparar(contas, tipo, escopo, assunto, _pontos(casos, lambda c: _codigo_da_pergunta(c.pergunta)),
              lambda k: _encurtar(textos.get(k, "")),
              lambda a, _b: {"titulo": f'A pergunta final "{a.nome}" trouxe mais resposta', "onde": onde,
                             "sugestao": f'Usar a pergunta final "{_encurtar(textos[a.codigo], 1000)}" nas próximas campanhas.',
                             "guardar": {"pergunta": textos[a.codigo], **(guardar or {})}}, **regras)


def _sem_o_primeiro(db, camp: Campanha, *quais) -> int:
    """Quantas empresas da campanha ainda esperam o 1º contato. `quais` = o que mais o toque precisa ter para contar."""
    return db.execute(select(func.count(Tarefa.lead_id.distinct())).join(Lead, Tarefa.lead_id == Lead.id).where(
        Tarefa.tenant_id == camp.tenant_id, Tarefa.campanha_id == camp.id, Tarefa.status.in_(("pendente", "rascunho")),
        _da_para_mandar(), *quais,
        Tarefa.lead_id.not_in(select(Mensagem.lead_id).where(
            Mensagem.tenant_id == camp.tenant_id, Mensagem.campanha_id == camp.id, Mensagem.lead_id.is_not(None),
            Mensagem.direcao == "saida", Mensagem.status.in_(SAIRAM))))).scalar() or 0


def _do_teste(contas: Contas, casos: list[Caso], camp: Campanha, faltam: int) -> tuple[list[Caso], dict | None]:
    """O teste A/B de uma campanha, só com as empresas dela: as que receberam uma das duas perguntas e a que está na frente.
    Só compara depois de o 1º contato sair para todas (`faltam` = quantas ainda esperam) e de todas terem tido o prazo para
    responder: antes, o resultado ainda muda, e olhando todo dia uma das duas sempre acaba parecendo melhor. Como o sorteio já
    tira os outros enganos, o único desconto é o de que qualquer uma das duas podia ter ganhado."""
    casos = [c for c in casos if c.pergunta in (camp.cta, camp.cta_b)]
    prontos, onde = _no_prazo(casos), f'No teste A/B da campanha "{limpo(camp.nome, 80)}"'
    parte = Contas(decididos=contas.decididos)
    if len(prontos) == len(casos) and not faltam:
        fim = max((c.quando for c in casos), default=agora()) + timedelta(days=JANELA)
        _comparar_perguntas(parte, "ab", str(camp.id), onde, onde, prontos, {"terminou": fim.isoformat()}, campanhas=1,
                            campanha_id=camp.id)
        _firmes(parte, vezes=1)
    parte.duvidas, parte.andamento = {}, []  # fica fora da conta das comparações do dia
    contas.juntar(parte)
    return casos, next(iter(parte.achados.values()), None)


def _testes(db, ar: int, _casos_da_marca, contas: Contas) -> dict:
    for camp in db.execute(select(Campanha).where(
            Campanha.tenant_id == ar, Campanha.cta_b.is_not(None), Campanha.cta_b != "",
            Campanha.criado_em >= agora() - timedelta(days=DIAS + 90))).scalars().all():
        _do_teste(contas, _casos(db, ar, camp.id), camp, _sem_o_primeiro(db, camp))
    return {}


# ---------------------------------------------------------------- as duas versões do 1º contato (app/versoes.py)

DOS_TEXTOS = {"empresas_novas": "das Empresas novas", "parceiros": "dos textos prontos"}


def _esperam_a_versao(db, camp: Campanha) -> int:
    return _sem_o_primeiro(db, camp, Tarefa.versao.is_not(None))


def _do_par(contas: Contas, tipo: str, versoes_do_teste: dict, casos: list[Caso], esperam, andamento: bool = False) -> dict:
    """O teste A/B de duas versões do 1º contato: mandar as mesmas duas em outra campanha continua o mesmo teste, e as empresas
    somam. Com uma campanha só, vale a regra da pergunta final (`_do_teste`): uma conta, depois que todas receberam
    (`esperam(campanha)` = quantas ainda não) e tiveram o prazo para responder. Se outra começou antes de ela acabar, como nas
    campanhas de todo dia, o teste não tem fim marcado e a conta é refeita todo dia: entram as que já tiveram o prazo, e o
    desconto é REVISOES_DO_TESTE. Devolve o que as telas mostram dele."""
    a, b = versoes_do_teste["a"], versoes_do_teste["b"]
    textos = {versoes.codigo(v): v for v in (a, b)}
    nomes = dict(zip(textos, nomes_das_versoes(a, b)))
    casos = [c for c in casos if c.versao in textos]
    prontos = _no_prazo(casos)
    campanhas, ultima = {c.campanha for c in prontos}, max(prontos, key=lambda c: c.quando, default=None)
    fim = ultima.quando + timedelta(days=JANELA) if ultima else agora()
    uma_so = len(campanhas) == 1 and all(c.campanha in campanhas or c.quando > fim for c in casos)
    parcial = not prontos or uma_so and (sum(c.campanha in campanhas for c in casos) > len(prontos)
                                         or esperam(ultima.campanha) > 0)
    parte, assunto = Contas(decididos=contas.decididos), f"Teste A/B do 1º contato {DOS_TEXTOS[tipo]}"
    pontos = _pontos(prontos, lambda c: c.versao)
    if not parcial:
        onde = f"No teste A/B do 1º contato {DOS_TEXTOS[tipo]}" + (
            f", em {len(campanhas)} campanhas" if len(campanhas) > 1 else "")
        _comparar(parte, "texto", f"{tipo}|{versoes.par(a, b)}", assunto, pontos, nomes.get, lambda lado, outro: {
            "titulo": f"O 1º contato {lado.nome} trouxe mais resposta", "onde": onde,
            "com": f"a versão {lado.nome}", "sem": f"a versão {outro.nome}",
            "sugestao": f"Usar no 1º contato {DOS_TEXTOS[tipo]} a versão {lado.nome}.",
            "guardar": {"versao": textos[lado.codigo], "angulo": versoes_do_teste["angulo"], "terminou": fim.isoformat()}},
            campanhas=1, campanha_id=ultima.campanha)
        _firmes(parte, vezes=1 if uma_so else REVISOES_DO_TESTE)
    achado = next(iter(parte.achados.values()), None)
    lados = {k: Grupo(k, nome) for k, nome in nomes.items()}
    for p in pontos:
        lados[p.lado].somar(p)
    bastam = all(g.empresas >= MINIMO for g in lados.values())
    parte.andamento = [] if not andamento or achado and achado["confianca"] >= INDICIO else [{
        "assunto": assunto, "grupos": [g.numeros() for g in lados.values()], "perto": 10**8, "falta":
        "todas receberem e terem 7 dias para responder" if parcial else f"{MINIMO} empresas ou mais de cada lado" if not bastam
        else "a diferença ainda pode ser sorte" if achado else "sem diferença clara até aqui"}]
    parte.duvidas = {}  # fica fora da conta das comparações do dia
    contas.juntar(parte)
    return {"campanhas": sorted(campanhas), "uma_so": uma_so, "lados": {k: g.numeros() for k, g in lados.items()},
            "na_frente": versoes.codigo(achado["numeros"]["versao"]) if achado else "",
            "titulo": achado["titulo"] if achado else "", "confianca": achado["confianca"] if achado else 0,
            "firme": bool(achado and achado["firme"]), "sem_diferenca": not achado and not parcial and bastam}


def _testes_do_dia(db, ar: int) -> dict:
    """O que `_versoes` deixou na conta de hoje da marca (aprendizado.recalcular)."""
    from .aprendizado import RESUMO

    do_dia = db.execute(select(Aprendizado.numeros).where(Aprendizado.tenant_id == ar, Aprendizado.chave == RESUMO)).scalar()
    return json.loads(do_dia or "{}").get("versoes", {})


def _versoes(db, ar: int, casos: list[Caso], contas: Contas) -> dict:
    """Os testes A/B do 1º contato e, do texto aprovado, o que ele trouxe desde a aprovação. Em "O que ainda não dá para
    saber" ficam só os 3 testes mais novos: o que alguém deixou de lado não vai mudar."""
    testes = defaultdict(list)
    for camp in db.execute(select(Campanha).where(
            Campanha.tenant_id == ar, Campanha.versoes.is_not(None), Campanha.tipo.in_(DOS_TEXTOS),
            Campanha.criado_em >= agora() - timedelta(days=DIAS + 90)).order_by(Campanha.id)).scalars().all():
        if v := versoes.em_teste(camp):
            testes[camp.tipo, versoes.par(v["a"], v["b"])].append(camp)
    resumo = {}
    for n, ((tipo, par), camps) in enumerate(sorted(testes.items(), key=lambda teste: -teste[1][-1].id)):
        por_id = {camp.id: camp for camp in camps}
        resumo[par] = _do_par(contas, tipo, versoes.em_teste(camps[-1]), _casos(db, ar, set(por_id)),
                              lambda i, por_id=por_id: _esperam_a_versao(db, por_id[i]), andamento=n < 3)
    for tipo in {chave.split("|")[1] for chave in contas.decididos if chave.startswith("texto|")}:
        _medir_os_aprovados(contas, "texto", tipo, _pontos(
            _no_prazo([c for c in casos if c.tipo == tipo]), lambda c: c.versao), lambda _codigo: "")
    return {"versoes": resumo}


# ---------------------------------------------------------------- os toques (follow-ups)

def _creditar(c: Caso) -> int | None:
    """De qual mensagem foi a resposta: a última que saiu antes dela no mesmo canal (ou, se não houve, em qualquer um)."""
    antes = [n for n, t in enumerate(c.toques) if c.respondeu and t[0] < c.respondeu]
    return max([n for n in antes if c.toques[n][1] == c.respondeu_por] or antes, default=None)


def _toques(_db, _ar: int, casos: list[Caso], contas: Contas) -> dict:
    """O que cada toque trouxe (respostas e recusas), em que contato as empresas respondem e os aprendizados que saem daí: o
    canal ou o toque que quase não traz resposta e o toque que mais faz recusar. O que saiu há menos de uma semana não conta:
    a empresa ainda pode responder."""
    grupos: dict[tuple, list] = {}
    canais: dict[tuple, list] = {}
    tentativas: dict[str, dict[int, list]] = defaultdict(dict)
    respostas: dict[tuple, list[Ponto]] = defaultdict(list)
    limite = agora() - timedelta(days=JANELA)
    for c in casos:
        deu, contatos, vistos, usados = _creditar(c), _contatos(c), set(), set()
        boa, ruim = not c.recusou and not c.neutra, c.recusou
        for n, (quando, canal, angulo) in enumerate(c.toques):
            if quando > limite:
                continue
            for conta in (grupos.setdefault((c.tipo, canal, angulo), [0, 0, 0]), *(
                    [canais.setdefault((c.tipo, canal), [0, 0, 0])] if canal not in usados else [])):
                conta[0] += 1
            usados.add(canal)
            if c.madura and contatos[n] not in vistos:  # quem começou há pouco só teve o 1º: pareceria que insistir não adianta
                vistos.add(contatos[n])
                tentativas[c.tipo].setdefault(contatos[n], [0, 0, 0])[0] += 1
            if n == deu:
                for conta in (grupos[c.tipo, canal, angulo], canais[c.tipo, canal],
                              *([tentativas[c.tipo][contatos[n]]] if c.madura else [])):
                    conta[1] += boa
                    conta[2] += ruim
                respostas[c.tipo, canal].append(Ponto(angulo, ruim, quando, c.campanha))
    fracos = set()
    for (tipo, canal), (empresas, boas, _) in canais.items():
        if _quase_nada(contas, _chave("toque", f"{tipo}|{canal}", "*"), tipo, empresas, boas,
                       f"{_onde(tipo)}, o {NOS_CANAIS.get(canal, canal)} quase não trouxe resposta",
                       f"{_onde(tipo)}, {boas} de {empresas} empresas responderam por {NOS_CANAIS.get(canal, canal)} sem recusar",
                       "Conferir se as mensagens estão chegando (no e-mail, a caixa de spam) e dar preferência ao outro canal."):
            fracos.add((tipo, canal))
    for (tipo, canal, angulo), (empresas, boas, _) in grupos.items():
        if (tipo, canal) not in fracos:  # se o canal inteiro não traz resposta, o texto do toque não tem culpa
            nome = _nome_do_angulo(angulo)
            _quase_nada(contas, _chave("toque", f"{tipo}|{canal}", angulo), tipo, empresas, boas,
                        f'O toque "{nome}" quase não trouxe resposta',
                        f"{_onde(tipo, canal)}, {boas} de {empresas} empresas responderam sem recusar depois dele",
                        sugerir("toque", angulo, nome))
    for (tipo, canal), lista in sorted(respostas.items()):  # entre quem respondeu: o 1º contato recebe mais de tudo
        _comparar(contas, "recusa", f"{tipo}|{canal}", "", lista, _nome_do_angulo,
                  lambda a, b, onde=_onde(tipo, canal): {
                      "titulo": f'O toque "{a.nome}" é o que mais fez recusar ou pedir para sair', "onde": onde,
                      "quem": "respostas foram recusa ou pedido para sair", "com": f'o toque "{a.nome}"',
                      "sem": f'o toque "{b.nome}"' if b.nome != OUTRAS else "os outros toques"},
                  minimo=MINIMO_DE_RESPOSTAS, campanhas=1, funil=False, mostrar_andamento=False)
    return {
        "toques": [{"campanhas": TIPOS_CAMPANHA.get(tipo, tipo), "canal": config.CANAIS.get(canal, canal),
                    "nome": _nome_do_angulo(angulo), "empresas": n, "boas": boas, "recusas": recusas,
                    "taxa": util.porcentagem(100 * boas / n)}
                   for (tipo, canal, angulo), (n, boas, recusas) in sorted(
                       grupos.items(), key=lambda par: (par[0][0], par[0][1], -par[1][0]))],
        "tentativas": [{"campanhas": TIPOS_CAMPANHA.get(tipo, tipo), **_acumular(contatos)}
                       for tipo, contatos in sorted(tentativas.items()) if tipo != "renovacao"]}


def _quase_nada(contas: Contas, chave: str, tipo: str, empresas: int, boas: int, titulo: str, texto: str, sugestao: str) -> bool:
    """O que quase não traz resposta (menos de QUASE_NADA). Fica fora da conta das comparações do dia, que uma certeza fácil
    como esta afrouxaria, e leva o desconto de ser refeita todo dia. O aviso de vencimento não pede resposta."""
    if tipo == "renovacao" or empresas < MINIMO_DO_TOQUE:
        return False
    chance = chance_de_ser_menor_que(boas, empresas, QUASE_NADA)
    if 100 * chance <= 100 - CONFIANCA:
        contas.desmentidos.add(chave)
    achado = _campos("toque", titulo, f"{texto} ({util.porcentagem(100 * boas / empresas)}).", sugestao,
                     1 - REVISOES * (1 - chance), None, {"casos": empresas})
    if 100 * chance >= CONFIANCA and achado["confianca"] >= INDICIO:
        contas.achados[chave] = achado
    elif chave in contas.decididos:
        contas.conferidos[chave] = achado
    return achado["firme"]


def _acumular(contatos: dict[int, list]) -> dict:
    """Por número do contato: quantas empresas ele alcançou, quantas responderam e que parte de todas as respostas já tinha
    vindo até ele; e a frase de quanto rende insistir depois que quase todas já vieram."""
    todas, ate_aqui, linhas, frase = sum(x[1] for x in contatos.values()), 0, [], ""
    ordem = sorted(contatos.items())
    for i, (n, (empresas, boas, recusas)) in enumerate(ordem):
        ate_aqui += boas
        linhas.append({"n": n, "empresas": empresas, "boas": boas, "recusas": recusas,
                       "taxa": util.porcentagem(100 * boas / empresas),
                       "ate_aqui": f"{round(100 * ate_aqui / todas)}%" if todas else ""})
        if not frase and todas >= MINIMO_DO_CANAL and ate_aqui >= 0.9 * todas and i + 1 < len(ordem):
            frase = (f"Depois do {n}º contato, só mais {todas - ate_aqui} de {ordem[i + 1][1][0]} empresas responderam."
                     if todas > ate_aqui else f"Depois do {n}º contato, nenhuma das {ordem[i + 1][1][0]} empresas respondeu.")
    return {"contatos": linhas, "frase": frase}


# ---------------------------------------------------------------- as conversas: objeções e o jeito da equipe

def _objecoes(db, ar: int, _casos_da_marca, contas: Contas) -> dict:
    """O que as conversas que a IA leu mostram: as objeções e o jeito de responder que levou a conversa adiante, o que os
    leads mais querem e os produtos citados, com quantos desses leads foram qualificados e fecharam. Só códigos e contagens:
    nunca o texto que alguém escreveu. O nome do produto é o que a IA anotou, e só aparece se veio de dois leads ou mais."""
    from . import memoria

    vezes, superadas, intencoes, produtos = Counter(), Counter(), Counter(), defaultdict(Counter)
    respostas: dict[str, list[Ponto]] = defaultdict(list)
    (qualificados, fecharam), no_que_deu = _no_que_deram(db, ar), defaultdict(lambda: [0, 0])
    com_prazo = agora() - timedelta(days=JANELA)
    for lead_id, objecoes, citados, intencao, lida in db.execute(select(
            MemoriaLead.lead_id, MemoriaLead.objecoes, MemoriaLead.produtos, MemoriaLead.intencao,
            MemoriaLead.atualizado_em).join(Lead, MemoriaLead.lead_id == Lead.id).where(
            MemoriaLead.tenant_id == ar, Lead.tenant_id == ar, MemoriaLead.atualizado_em >= agora() - timedelta(days=DIAS))):
        for chave, produto in {memoria._chave(str(p)): str(p) for p in reversed(_lista(citados))}.items():
            produtos[chave][produto] += 1  # "E-CNPJ A1" e "e-cnpj a1" são o mesmo
            no_que_deu[chave][0] += lead_id in qualificados
            no_que_deu[chave][1] += lead_id in fecharam
        intencoes.update([intencao] if intencao in memoria.INTENCOES else [])
        for o in _lista(objecoes):
            tipo, jeito = o.get("tipo"), o.get("abordagem")
            if tipo not in memoria.OBJECOES:
                continue
            passou, quando = o.get("situacao") == "superada", _hora(o.get("quando")) or lida
            vezes[tipo] += 1
            superadas[tipo] += passou
            if memoria.ABORDAGENS.get(jeito) and quando <= com_prazo:  # a de ontem ainda está em aberto: não é fracasso
                respostas[tipo].append(Ponto(jeito, passou, quando, madura=True, qualificou=lead_id in qualificados,
                                             fechou=lead_id in fecharam))
    for tipo, pontos in respostas.items():
        nome = memoria.OBJECOES[tipo].lower()
        _comparar(contas, "objecao", tipo, f'Objeção "{nome}": como responder', pontos, memoria.ABORDAGENS.get,
                  lambda a, b, nome=nome: {
                      "titulo": f'Depois de "{nome}", responder com "{a.nome}" levou a conversa adiante',
                      "onde": f'Depois de "{nome}"', "com": f'a resposta "{a.nome}"',
                      "sem": f'a resposta "{b.nome}"' if b.nome != OUTRAS else "as outras respostas",
                      "quem": "conversas seguiram", "sugestao": f'Depois de "{nome}", {DA_OBJECAO[a.codigo]}.'},
                  minimo=MINIMO_OBJECOES, campanhas=0, funil=False)
    return {"objecoes": [{"nome": memoria.OBJECOES[t], "vezes": n, "superadas": superadas[t]} for t, n in vezes.most_common()],
            "intencoes": [{"nome": memoria.INTENCOES[i], "vezes": n} for i, n in intencoes.most_common(6)],
            "produtos": [{"nome": limpo(jeitos.most_common(1)[0][0], 60), "vezes": n, "qualificadas": no_que_deu[chave][0],
                          "fecharam": no_que_deu[chave][1]} for n, chave, jeitos in sorted(
                ((c.total(), chave, c) for chave, c in produtos.items() if chave), key=lambda x: -x[0])[:5] if n > 1]}


def _hora(texto) -> datetime | None:
    try:
        return datetime.fromisoformat(str(texto or ""))
    except ValueError:
        return None


@dataclass
class _Fala:
    quando: datetime
    dele: bool
    de_gente: bool  # da equipe, escrita por uma pessoa
    texto: str
    audio: bool


def _conversas(db, ar: int, casos: list[Caso]) -> list[tuple[Caso, list[_Fala]]]:
    """A conversa de WhatsApp de quem respondeu a uma campanha sem recusar, da resposta dele em diante e no mesmo número: é
    onde fica o que a equipe escreve no celular. A resposta é achada na cópia das conversas pelo número da mensagem ou, nas
    antigas, pelo texto, até 36 horas antes de o sistema registrar; sem achar, a conversa fica de fora."""
    from .sdr import e_de_robo

    alvo = [c for c in casos if c.respondeu_por == "whatsapp" and c.classe not in RECUSAS_DA_RESPOSTA and not c.neutra]
    telefones: dict[int, set[str]] = {}
    ids = sorted({c.lead for c in alvo})
    for i in range(0, len(ids), 300):
        for lead_id, whatsapp, telefone in db.execute(select(Lead.id, Lead.whatsapp, Lead.telefone).where(
                Lead.tenant_id == ar, Lead.id.in_(ids[i:i + 300]))):
            telefones[lead_id] = {util.com_nono_digito(whatsapp), util.com_nono_digito(telefone)} - {""}
    numeros, linhas = sorted({n for quais in telefones.values() for n in quais}), defaultdict(list)
    for i in range(0, len(numeros), 300):
        for m in db.execute(select(
                MensagemWhatsApp.id_wl, MensagemWhatsApp.telefone, MensagemWhatsApp.conexao, MensagemWhatsApp.criado_em,
                MensagemWhatsApp.direcao, MensagemWhatsApp.origem, MensagemWhatsApp.texto, MensagemWhatsApp.anexo).where(
                MensagemWhatsApp.tenant_id == ar, MensagemWhatsApp.telefone.in_(numeros[i:i + 300]),
                MensagemWhatsApp.criado_em >= min(c.quando for c in alvo), MensagemWhatsApp.apagada_em.is_(None),
                MensagemWhatsApp.status.not_in(["erro", "cancelada"]))
                .order_by(MensagemWhatsApp.criado_em, MensagemWhatsApp.id_wl)):
            linhas[m.telefone].append(m)
    conversas = []
    for c in alvo:
        recebidas = [m for numero in telefones.get(c.lead, ()) for m in linhas[numero] if m.direcao == "entrada"]
        dele = next((m for m in recebidas if str(m.id_wl) == c.resposta[0]), None) or min(
            (m for m in recebidas if _chave_do_texto(m.texto) == c.resposta[1] and abs(c.respondeu - m.criado_em)
             < (timedelta(hours=36) if c.resposta[1] else timedelta(minutes=10))),
            key=lambda m: abs(c.respondeu - m.criado_em), default=None)
        if dele is not None:
            conversas.append((c, [_Fala(
                m.criado_em, m.direcao == "entrada", m.direcao != "entrada" and m.origem in conexoes.ORIGENS_DE_GENTE,
                m.texto or "", m.anexo == "audio" or (m.texto or "").strip() == "[áudio]")
                for m in linhas[dele.telefone] if m.conexao == dele.conexao and m.criado_em >= dele.criado_em
                and not (m.direcao == "entrada" and m is not dele and e_de_robo(m.texto or ""))]))
    return conversas


# "Não, obrigado" recusa a oferta; depois de "precisa de mais alguma coisa?" (7 em cada 10, nas conversas de verdade), só encerra.
# "Não precisamos desse serviço" recusa; "não precisamos do cartão" e "não preciso de cartão, só do arquivo" escolhem
NAO_QUER = re.compile(
    r"(?<!\w)(?:(?<!ainda )(?:nao|n),? (?:muito )?obrigad|dispens(?:o|amos)\b|"
    r"(?:nao|n) (?:(?:vou|vamos) )?(?:quer(?:o|emos|er)|precis(?:o|amos|ar))\b"
    r"(?=$|[.;!]|,(?! (?:so|mas|faz)\b)| (?:nao|mais|nada|obrigad|agora|no momento)"
    r"| (?:de (?!mais\b)|des[st][ea]|disso|isso|parceria|nenhum)(?![^.;!]*\b(?:so|apenas|mas|faz)\b)))")
DE_CORTESIA = re.compile(
    r"\bmais alg|\balgo mais|\balguma outra|\bajud\w*(?: (?:em|com) alg|\?)|\bduvida|\bprecisa\w* de ajuda|"
    r"\b(?:como|em que|no que) (?:posso|podemos) (?:\w+ )?ajudar")
DESPEDIDA = re.compile(r"\bqualquer (?:coisa|duvida)|\bso (?:me )?(?:chamar|avisar|falar)\b|\bme (?:chama|avisa)\b|"
                       r"^ ?tudo (?:certo|bem|ok)\b")


def de_cortesia(texto: str) -> bool:
    """Vale a última pergunta, sem contar a despedida ("qualquer coisa me chama, tá?"). "Posso te mandar a proposta? Qualquer
    dúvida estou à disposição" é uma oferta. O ponto de "Dr." não acaba a frase."""
    perguntas = [util.chave_texto(p) for p in re.findall(r"[^.!?\n]+\?", re.sub(r"(?i)\b([ds]ra?)\.", r"\1", texto))]
    while len(perguntas) > 1 and DESPEDIDA.search(perguntas[-1]):
        perguntas.pop()
    return bool(perguntas) and bool(DE_CORTESIA.search(perguntas[-1]))


def _recusou(texto: str, cortesia: bool) -> bool:
    """Ele recusou o que a equipe escreveu? `cortesia`: era só "posso ajudar em algo mais?"."""
    from .sdr import recusa_ou_sai

    texto = util.chave_texto(texto)
    # "não precisamos" fica com NAO_QUER, que separa "não precisamos do cartão" de "não precisamos, obrigado"
    return recusa_ou_sai(texto.replace("nao precisamos", ""), False) \
        or not cortesia and "?" not in texto and bool(NAO_QUER.search(texto))


def _bloco(falas: list[_Fala], n: int) -> tuple[list[_Fala], list[_Fala]]:
    """As mensagens seguidas da equipe a partir da `n`, com até um dia entre elas, e as seguidas dele em resposta (nenhuma =
    não voltou antes de a equipe insistir)."""
    bloco = [falas[n]]
    for i, f in enumerate(falas[n + 1:], n + 1):
        if f.dele:
            return bloco, [*takewhile(lambda x: x.dele, falas[i:])]
        if f.de_gente and f.quando - bloco[-1].quando > timedelta(days=1):
            break
        if f.de_gente:
            bloco.append(f)
    return bloco, []


def _jeito(bloco: list[_Fala]) -> dict[str, str]:
    """De que lado das comparações a mensagem fica. O áudio não diz se terminou com pergunta nem se foi longo."""
    escritas = [f.texto.strip() for f in bloco if f.texto.strip() and not f.audio]
    return {"audio": "com" if any(f.audio for f in bloco) else "sem", **({
        "pergunta": "com" if "?" in escritas[-1][-30:] else "sem",
        "tamanho": "curta" if sum(map(len, escritas)) <= CURTA else "longa"} if escritas else {})}


def _equipe(db, ar: int, casos: list[Caso], contas: Contas) -> dict:
    """O que funciona quando uma pessoa da equipe escreve: na primeira resposta a quem respondeu uma campanha (a conversa
    continuou?), ao retomar uma conversa parada (ele voltou?) e no lugar da mensagem que a IA sugeriu (`_no_lugar_da_ia`).
    Compara quem chegou interessado com quem chegou interessado: a equipe capricha mais com ele. Quem respondeu para recusar
    ou pedir para sair não continuou a conversa. Sem dizer de quem é nem guardar o que foi escrito."""
    limite, uma_semana = agora() - timedelta(days=JANELA), timedelta(days=JANELA)
    lados: dict[tuple, list[Ponto]] = defaultdict(list)
    esperas, seguiram, retomadas, voltaram, esperando = [], 0, 0, 0, 0
    for c, falas in _conversas(db, ar, casos):
        n = next((i for i, f in enumerate(falas) if f.de_gente), None)
        if n is None:
            esperando += c.em_novas and falas[0].quando <= agora() - timedelta(days=1)
            continue
        chegou = "quente" if c.classe in config.CLASSES_QUENTES else "morna"

        def anotar(tipo: str, jeito: dict, bloco: list[_Fala], voltou: list[_Fala]) -> bool:
            cortesia = any(de_cortesia(f.texto) for f in bloco)
            deu = c.fechou or (bool(voltou) and voltou[0].quando - bloco[-1].quando <= uma_semana and not c.recusou
                               and not any(_recusou(f.texto, cortesia) for f in voltou))  # "Boa tarde" e, depois, "não quero"
            for conta, lado in jeito.items():
                lados[tipo, conta].append(Ponto(lado, deu, bloco[0].quando, chegou, madura=True, qualificou=c.qualificou,
                                                fechou=c.fechou))
            return deu

        espera = falas[n].quando - falas[0].quando
        esperas.append(espera.total_seconds() / 3600)
        bloco, voltou = _bloco(falas, n)
        if bloco[-1].quando <= limite:
            seguiram += anotar("equipe", {**_jeito(bloco), "rapidez": "logo" if espera <= timedelta(hours=2) else "depois"},
                               bloco, voltou)
        m = next((i for i in range(n + len(bloco), len(falas)) if falas[i].de_gente
                  and falas[i].quando - falas[i - 1].quando >= timedelta(days=PARADA)), None)
        if m is not None and falas[m].quando <= limite:
            bloco, voltou = _bloco(falas, m)
            retomadas += 1
            voltaram += anotar("retomada", {k: v for k, v in _jeito(bloco).items() if k in DA_RETOMADA}, bloco, voltou)
    lados["equipe", "sugestao"] = _no_lugar_da_ia(db, ar)
    for tipo, comparacoes, onde, fim, quem in (
            ("equipe", DA_EQUIPE, "Na primeira resposta da equipe a quem respondeu uma campanha",
             "fez a conversa continuar mais", "conversas continuaram"),
            ("equipe", DA_SUGESTAO, "Quando a IA tinha uma mensagem pronta para o lead", "trouxe mais resposta",
             "leads responderam sem recusar"),
            ("retomada", DA_RETOMADA, "Quando a equipe retomou uma conversa parada", "trouxe mais gente de volta",
             "conversas voltaram")):
        for conta, (_, nomes, titulos, sugestoes) in comparacoes.items():
            _comparar(contas, tipo, conta, "", lados[tipo, conta], nomes.get,
                      lambda a, b, titulos=titulos, sugestoes=sugestoes, onde=onde, fim=fim, quem=quem: {
                          "titulo": f"{titulos[a.codigo]} {fim}", "onde": onde, "com": a.nome, "sem": b.nome, "quem": quem,
                          "sugestao": sugestoes[a.codigo]}, campanhas=0, funil=False, mostrar_andamento=False)
    esperas.sort()
    com_a_da_ia = _agrupar(lados["equipe", "sugestao"], lambda _: "")
    return {"equipe": {"respostas": len(lados["equipe", "rapidez"]), "seguiram": seguiram, "retomadas": retomadas,
                       "voltaram": voltaram, "esperando": esperando,
                       **{nome: [g.boas, g.empresas, g.qualificadas, g.fechadas] for lado, nome in (
                           ("ia", "com_a_da_ia"), ("outra", "com_outra")) if (g := com_a_da_ia.get(lado))},
                       **({"metade_em": _tempo(esperas[len(esperas) // 2]), "atendidas": len(esperas),
                           "mais_de_um_dia": sum(1 for h in esperas if h > 24) + esperando} if esperas else {})}}


def _escrevemos(db, ar: int, lead_id: int, de: datetime, ate: datetime) -> bool:
    """A equipe escreveu para o lead nesse meio-tempo, pelo sistema ou no celular (a cópia das conversas)?"""
    fones = db.execute(select(Lead.whatsapp, Lead.telefone).where(Lead.id == lead_id)).one()
    numeros = {util.com_nono_digito(x) for x in fones} - {""}
    return any(db.execute(select(onde.id).where(
        para_ele, onde.tenant_id == ar, onde.direcao == "saida", onde.criado_em > de, onde.criado_em < ate).limit(1)).first()
        for onde, para_ele in ((Mensagem, Mensagem.lead_id == lead_id), (MensagemWhatsApp, MensagemWhatsApp.telefone.in_(numeros))))


def _no_lugar_da_ia(db, ar: int) -> list[Ponto]:
    """Depois que a IA deixou uma mensagem pronta, a pessoa mandou aquela (com ou sem retoques) ou escreveu outra, e o lead
    respondeu em uma semana sem recusar? A memória guarda só a hora e qual das duas foi (`memoria._o_que_mandaram`)."""
    com_sugestao = select(MemoriaLead.lead_id).join(Lead, MemoriaLead.lead_id == Lead.id).where(
        MemoriaLead.tenant_id == ar, Lead.tenant_id == ar, func.coalesce(MemoriaLead.sugestoes, "").not_in(["", "[]"]))
    desde, limite = agora() - timedelta(days=DIAS), agora() - timedelta(days=JANELA)
    respostas, _ = _respostas_de_gente(db, ar, com_sugestao, desde)
    (qualificados, fecharam), pontos, contados = _no_que_deram(db, ar), [], set()
    for lead_id, sugestoes in db.execute(select(MemoriaLead.lead_id, MemoriaLead.sugestoes).where(
            MemoriaLead.tenant_id == ar, MemoriaLead.lead_id.in_(com_sugestao))):
        for s in _lista(sugestoes):
            quando = _hora(s.get("quando"))
            if quando is None or not desde <= quando <= limite:
                continue
            dele = [(r[0], r[4] or "") for r in respostas.get(lead_id, ()) if quando < r[0] <= quando + timedelta(days=JANELA)]
            # "não, obrigada" dias depois, ou depois que a equipe escreveu de novo, já é a resposta a outra mensagem
            deu = bool(dele) and not any(
                _recusou(texto, True) or not s.get("cortesia") and _recusou(texto, False)
                and hora <= dele[0][0] + timedelta(days=1) and not _escrevemos(db, ar, lead_id, dele[0][0], hora)
                for hora, texto in dele)
            lado = "ia" if s.get("usou") else "outra"
            # o mesmo lead pode ter recebido várias: qualificado ou fechado, ele conta uma vez de cada lado
            pontos.append(Ponto(lado, deu, quando, madura=(lead_id, lado) not in contados, qualificou=lead_id in qualificados,
                                fechou=lead_id in fecharam))
            contados.add((lead_id, lado))
    return pontos


def _tempo(horas: float) -> str:
    minutos = max(1, round(60 * horas))
    if minutos < 60:
        return "1 minuto" if minutos == 1 else f"{minutos} minutos"
    if horas < 48:
        return "1 hora" if round(horas) == 1 else f"{round(horas)} horas"
    return f"{round(horas / 24)} dias"


def _notas(db, ar: int, _casos_da_marca, contas: Contas) -> dict:
    """O motivo que a equipe mais marca nas notas do agente do balão (👍 e 👎) e, se já foi aprovado, se ele diminuiu. É o que
    as pessoas disseram, e não uma conta de sorte: não tem confiança e espera a decisão direto."""
    from . import agente

    notas = agente.notas_da_marca(db, ar)
    total = notas["boas"] + notas["ruins"]
    for codigo, (titulo, sugestao, _) in DAS_NOTAS.items():
        n, chave = notas["motivos"].get(codigo, 0), _chave("notas", "", codigo)
        contrario = notas["motivos"].get({"longa": "curta", "curta": "longa"}.get(codigo), 0)
        if total >= 10 and n >= 5 and n >= 0.3 * total and n >= 3 * contrario:
            contas.achados[chave] = {
                "tipo": "notas", "campanha_id": None, "titulo": titulo, "sugestao": sugestao, "confianca": 0, "firme": True,
                "texto": f'"{agente.MOTIVOS_DA_NOTA[False][codigo]}" foi marcado em {n} de {total} notas dos últimos '
                         f"{agente.DIAS_DAS_NOTAS} dias.", "numeros": {"casos": total}}
        if chave in contas.decididos:
            novas = agente.notas_da_marca(db, ar, desde=contas.decididos[chave][0])
            todas = novas["boas"] + novas["ruins"]
            if todas:
                contas.depois[chave] = {"marcadas": novas["motivos"].get(codigo, 0), "notas": todas}
    return {}


# ---------------------------------------------------------------- no que deu

def _funil(casos: list[Caso]) -> dict:
    """De quantas empresas abordadas até quantas fecharam, até hoje. Cada etapa conta quem chegou nela ou passou dela."""
    n = len(casos)

    def etapa(quantas: int) -> list:
        return [quantas, util.porcentagem(100 * quantas / n) if n else ""]

    return {"empresas": n, "responderam": etapa(sum(1 for c in casos if c.respondeu)),
            "interessadas": etapa(sum(c.interessou for c in casos)), "qualificadas": etapa(sum(c.qualificou for c in casos)),
            "fecharam": etapa(sum(c.fechou for c in casos)), "ja_tinham": sum(c.ja_tinha for c in casos),
            "recusaram": sum(1 for c in casos if c.recusou and not c.saiu), "sairam": sum(c.saiu and c.recusou for c in casos),
            "sem_anotar": sum(1 for c in casos if c.respondeu and not (
                c.recusou or c.fechou or c.ja_tinha or c.avancou or c.desfecho or c.em_novas))}


def _parecidas(casos: list[Caso]) -> dict:
    """No que deram as empresas de cada segmento, por tipo de campanha: é a base para dizer a chance de uma parecida. Só as
    que já tiveram tempo de mostrar."""
    grupos = defaultdict(list)
    for c in casos:
        if c.segmento and c.madura:
            grupos[f"{c.tipo}|{c.segmento}"].append(c)
    return {k: _funil(lista) for k, lista in grupos.items() if len(lista) >= MINIMO}


def _tabela(casos: list[Caso], lado, nome, minimo: int = MINIMO_DA_CAMPANHA) -> list[dict]:
    """O que cada lado trouxe, sem dizer que um é melhor. Com um lado só, não há o que ver."""
    grupos = [g for g in _agrupar(_pontos(casos, lado), nome).values() if g.empresas >= minimo]
    return [g.numeros() for g in sorted(grupos, key=lambda g: g.codigo)] if len(grupos) > 1 else []


def _portes(casos: list[Caso]) -> list[dict]:
    return [{"campanhas": nome, "linhas": linhas} for tipo, nome in TIPOS_CAMPANHA.items()
            if (linhas := _tabela([c for c in _no_prazo(casos) if c.tipo == tipo], lambda c: c.porte, PORTES.get))]


def _quando_respondem(casos: list[Caso]) -> list[dict]:
    """Quanto tempo depois da mensagem a resposta chega, a que horas e, na Renovação, quantos dias antes do vencimento."""
    linhas = []
    for tipo, nome in TIPOS_CAMPANHA.items():
        deles = [(c, n) for c in casos if c.tipo == tipo and c.respondeu and (n := _creditar(c)) is not None]
        if len(deles) < 20:
            continue
        horas = sorted((c.respondeu - c.toques[n][0]).total_seconds() / 3600 for c, n in deles)
        [(faixa, vezes)] = Counter(_faixa(c.respondeu) for c, _ in deles).most_common(1)
        faltavam = sorted((c.vence - c.respondeu.date()).days for c, _ in deles if c.vence)
        linhas.append({"campanhas": nome, "respostas": len(deles), "metade_em": _tempo(horas[len(horas) // 2]),
                       "faixa": FAIXAS[faixa], "da_faixa": f"{round(100 * vezes / len(deles))}%",
                       **({"faltavam": faltavam[len(faltavam) // 2]} if len(faltavam) >= 20 else {})})
    return linhas


# cada bloco de contas: o nome na tela, a função, os tipos de aprendizado que só ele acha e o que ele põe no resumo
BLOCOS = (
    ("campanhas", _comparar_campanhas, ("canal", "abordagem", "segmento", "hora", "periodo", "dia", "tom", "pergunta",
                                        "cadencia", "intervalo"), ("funil", "parecidas", "portes", "quando")),
    ("toques", _toques, ("toque", "recusa"), ("toques", "tentativas")),
    ("objeções", _objecoes, ("objecao",), ("objecoes", "intencoes", "produtos")),
    ("respostas da equipe", _equipe, ("equipe", "retomada"), ("equipe",)),
    ("testes A/B", _testes, ("ab",), ()),
    ("versões do 1º contato", _versoes, ("texto",), ("versoes",)),
    ("notas do agente", _notas, ("notas",), ()),
)


class _DaMarca:
    def __init__(self, db, ar: int):
        self.db, self.ar = db, ar

    @cached_property
    def casos(self) -> list[Caso]:
        return _casos(self.db, self.ar)


def fazer(db, ar: int, decididos: dict | None = None, ontem: dict | None = None) -> tuple[Contas, dict, set[str]]:
    """Todas as contas da marca `ar`: os achados, o resumo do dia e os tipos de aprendizado que foram conferidos.
    `decididos` = chave aprovada → (quando, os números daquele dia). O erro de um bloco não leva os outros: o que era dele
    fica como estava `ontem` (o resumo anterior) e o nome dele vai em `falhas`."""
    contas, resumo, feitos, falhas = Contas(decididos=decididos or {}), {}, set(), []
    marca, ontem = _DaMarca(db, ar), ontem or {}
    for nome, bloco, tipos, chaves in BLOCOS:
        parte = Contas(decididos=contas.decididos)
        try:
            with db.begin_nested():
                usa_casos = bloco in (_comparar_campanhas, _toques, _equipe, _versoes)
                resumo.update(bloco(db, ar, marca.casos if usa_casos else None, parte))
        except Exception:  # noqa: BLE001
            registro.exception("Aprendizados da marca %s: %s", ar, nome)
            falhas.append(nome)
            resumo.update({k: ontem[k] for k in chaves if k in ontem})
            contas.desmentidos |= {k for k in ontem.get("desmentidos", []) if k.split("|")[0] in tipos}
            continue
        contas.juntar(parte)
        feitos |= set(tipos)
    _firmes(contas, ao_menos=ontem.get("comparacoes", 0) if falhas else 0)
    _so_uma_hora(contas, FIRME, INDICIO)
    resumo["falhas"] = falhas
    resumo["comparacoes"] = max(len(contas.duvidas), ontem.get("comparacoes", 0) if falhas else 0)
    resumo["desmentidos"] = sorted(contas.desmentidos)
    resumo["andamento"] = [{k: v for k, v in item.items() if k != "perto"} for item in sorted(
        contas.andamento, key=lambda i: -i["perto"])][:8]
    return contas, resumo, feitos


# ---------------------------------------------------------------- uma campanha só (a memória dela)

def da_campanha(db, camp: Campanha) -> dict:
    """O que uma campanha sozinha já mostrou: o funil dela, o que cada horário, segmento e pergunta final ("Variar") trouxe, os
    testes A/B, se houver, e o que se destacou (com DESTAQUE% de confiança, já descontadas as comparações desta página). Vale só
    para ela: é informação, e não vira regra das outras."""
    casos, contas = _casos(db, camp.tenant_id, camp.id), Contas()
    prontos = _no_prazo(casos)
    segmentos = {i: limpo(n, 80) for i, n in db.execute(select(Categoria.id, Categoria.nome).where(
        Categoria.id.in_({c.segmento for c in casos if c.segmento})))} if casos else {}
    canal = "whatsapp" if any("whatsapp" in _primeiro_contato(c) for c in casos) else "email"
    lista, onde = _no_prazo(_no_canal(casos, canal)), "Nesta campanha"
    regras = {"minimo": MINIMO_DA_CAMPANHA, "campanhas": 1, "campanha_id": camp.id, "mostrar_andamento": False}

    def do_segmento(c):
        return c.segmento if c.segmento in segmentos else None

    _no_dia(lista, contas, f"{camp.id}|{canal}", "", f"{onde}, por {NOS_CANAIS[canal]}", **regras)
    _comparar(contas, "segmento", f"{camp.id}", "", _pontos(prontos, do_segmento), lambda k: segmentos.get(int(k), ""),
              lambda a, _b: {"titulo": f'O segmento "{a.nome}" respondeu mais', "onde": onde}, **regras)
    com_pergunta = [] if camp.cta_b else [c for c in prontos if c.pergunta]  # o teste A/B tem o quadro dele
    _comparar_perguntas(contas, "pergunta", f"{camp.id}", "", onde, com_pergunta, **regras)
    _firmes(contas, vezes=1)
    _so_uma_hora(contas, DESTAQUE, DESTAQUE)
    faixas = _tabela(lista, lambda c: f"{_faixa(c.quando):02d}", lambda k: FAIXAS[int(k)])
    return {"funil": _funil(casos), "no_prazo": len(prontos),
            "teste": resultado_do_teste(casos, camp, _sem_o_primeiro(db, camp) if camp.cta_b else 0),
            "versoes": resultado_das_versoes(db, camp, casos),
            "horarios": faixas or _tabela(lista, lambda c: "manha" if c.quando.hour < 12 else "tarde", PERIODOS.get),
            "canal": NOS_CANAIS[canal], "segmentos": _tabela(prontos, do_segmento, lambda k: segmentos.get(int(k), "")),
            "perguntas": _tabela(com_pergunta, lambda c: c.pergunta, _encurtar),
            "destaques": [{k: a[k] for k in ("titulo", "texto", "confianca")} for a in sorted(
                contas.achados.values(), key=lambda a: -a["confianca"]) if a["confianca"] >= DESTAQUE]}


def resultado_do_teste(casos: list[Caso], camp: Campanha, faltam: int = 0) -> dict | None:
    """O teste A/B na tela da campanha: o que cada pergunta trouxe e se já dá para dizer qual é a melhor (`melhor`, só quando
    é firme; antes disso, `achado` diz qual está na frente). As contas são as mesmas da Inteligência. `faltam` = quantas
    empresas ainda esperam o 1º contato. None: a campanha não tem teste."""
    if not camp.cta_b:
        return None
    casos, achado = _do_teste(Contas(), casos, camp, faltam)
    lados = []
    for letra, pergunta in (("A", camp.cta), ("B", camp.cta_b)):
        dela = [c for c in casos if c.pergunta == pergunta]
        prontas = _no_prazo(dela)
        boas = sum(_boa(c) for c in prontas)
        lados.append({"letra": letra, "pergunta": pergunta, "enviadas": len(dela), "empresas": len(prontas), "boas": boas,
                      "taxa": util.porcentagem(100 * boas / len(prontas)) if prontas else ""})
    return {"lados": lados, "achado": achado, "faltam": faltam,
            "melhor": achado["numeros"]["pergunta"] if achado and achado["firme"] else "",
            "na_frente": next((x["letra"] for x in lados if achado and x["pergunta"] == achado["numeros"]["pergunta"]), ""),
            "sem_diferenca": achado is None and not faltam and all(
                lado["empresas"] >= MINIMO and lado["empresas"] == lado["enviadas"] for lado in lados)}


def resultado_das_versoes(db, camp: Campanha, casos: list[Caso] | None = None) -> dict | None:
    """O teste A/B do 1º contato na tela da campanha: o que cada versão trouxe nela e se já dá para dizer qual é a melhor. Se
    outras campanhas mandaram as mesmas duas versões, quem diz é o que elas somam (`somadas`), que a conta do dia deixou
    pronto. None: a campanha não tem teste."""
    v = versoes.em_teste(camp)
    if v is None:
        return None
    codigos = {letra: versoes.codigo(v[letra]) for letra in versoes.LETRAS}
    faltam, casos = _esperam_a_versao(db, camp), [c for c in casos or [] if c.versao in codigos.values()]
    dela = _do_par(Contas(), camp.tipo, v, casos, lambda _: faltam)
    soma = _testes_do_dia(db, camp.tenant_id).get(versoes.par(v["a"], v["b"]), {})
    vale = soma if soma.get("campanhas") and (not soma["uma_so"] or camp.id not in soma["campanhas"]) else dela
    na_frente = {codigo: letra.upper() for letra, codigo in codigos.items()}.get(vale["na_frente"], "")
    if vale["firme"]:
        frase = f"{vale['titulo']}. Confiança: {vale['confianca']}%."
    elif vale["confianca"] >= INDICIO:
        frase = f"A versão {na_frente} está na frente, mas ainda pode ser sorte (confiança {vale['confianca']}%)."
    elif na_frente:
        frase = f"A versão {na_frente} está na frente por pouco: a diferença ainda pode ser só sorte."
    elif vale["sem_diferenca"]:
        frase = "Sem diferença clara entre as duas."
    elif faltam and vale is dela:
        frase = (f"Resultado parcial: {'falta 1 empresa receber' if faltam == 1 else f'faltam {faltam} empresas receberem'} o 1º "
                 f"contato. Só dá para dizer qual é a melhor depois que todas receberem e tiverem {JANELA} dias para responder.")
    else:
        frase = (f"Resultado parcial: só dá para dizer qual é a melhor com {MINIMO} empresas ou mais de cada lado e depois dos "
                 f"{JANELA} dias para responder. Outras campanhas com estas mesmas duas versões somam.")
    return {"firme": vale["firme"], "na_frente": na_frente, "frase": frase, "fora": versoes.fora_da_conta(db, camp),
            "somadas": {"campanhas": len(soma["campanhas"]), "lados": [
                {"letra": letra.upper(), **soma["lados"][codigo]} for letra, codigo in codigos.items()]}
            if vale is soma and soma["campanhas"] != [camp.id] else None,
            "lados": [{"letra": letra.upper(), "nome": dela["lados"][codigo]["nome"], "versao": v[letra],
                       "enviadas": sum(c.versao == codigo for c in casos),
                       **{k: dela["lados"][codigo][k] for k in ("empresas", "boas", "taxa")}}
                      for letra, codigo in codigos.items()]}
