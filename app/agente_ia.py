"""A conversa do SDR Core com a IA (app/agente.py): a pergunta, as consultas ao sistema e a resposta.

A IA não abre o banco: ela pede uma consulta (app/agente_ferramentas.py), o sistema confere a marca e a permissão da
pessoa, consulta e devolve o resultado. Vai e volta até ela ter o que precisa ou acabar o tempo.

Chave: AGENTE_API_KEY (salva em Configurações > Integrações) liga só o agente. Sem ela, vale a ANTHROPIC_API_KEY, que liga
a IA do sistema inteiro: as mensagens das campanhas e a leitura das respostas dos leads também (app/ia.py).

Custo: as instruções, as ferramentas e a parte da marca são sempre iguais e a IA as guarda por 5 minutos (cache),
cobrando bem menos por elas. Rodadas, consultas, tempo e tamanho têm limite. O gasto de cada pergunta vai em `Uso`, mesmo
quando ela termina em erro.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass

from . import config
from .agente_ferramentas import Consultas, executar, para_a_ia

log = logging.getLogger(__name__)

RODADAS = 6            # quantas vezes a IA pode voltar ao sistema numa pergunta
CONSULTAS = 12         # e quantas consultas ao todo
SEGUNDOS = 90          # a pergunta inteira
POR_CHAMADA = 60       # cada resposta da IA
FOLGA = 30             # faltando menos que isso, a IA responde com o que já tem
ESPERA = 2             # antes de repetir uma chamada que falhou por um momento
MAXIMO_TOKENS = 6000   # da resposta, contando o que a IA pensa antes de escrever
MAXIMO_DA_LEITURA = 8000  # no formato fixo, a IA pode refazer um pedaço, e ele conta: o dobro da maior leitura esperada
# Quando a trava de segurança de um modelo recusa um pedido, a própria Anthropic tenta em outro modelo dela
RESERVA = "server-side-fallback-2026-07-01"

# US$ por milhão de tokens: entrada, gravar no cache, ler do cache e saída (tabela da Anthropic de 12/2026). Serve só para
# a estimativa que o Admin Master vê: a conta de verdade é a da Anthropic
PRECOS = {"claude-opus-5-6": (4, 5, 0.20, 20), "claude-opus-5-5": (4, 5, 0.20, 20),
          "claude-opus-5": (5, 6.25, 0.50, 25), "claude-opus-4-8": (5, 6.25, 0.50, 25),
          "claude-sonnet-5-6": (2, 2.50, 0.10, 10), "claude-sonnet-5-5": (2, 2.50, 0.10, 10),
          "claude-sonnet-5": (2, 2.50, 0.20, 10), "claude-haiku-5-5": (0.10, 0.125, 0.01, 0.50),
          "claude-fable-5-2": (8, 10, 0.20, 40)}
PRECO_DESCONHECIDO = (5, 6.25, 0.50, 25)  # modelo fora da lista: melhor contar a mais

INDISPONIVEL = "A IA está indisponível agora. Tente mais tarde. As opções prontas continuam funcionando."
CHEIA = "A IA está recebendo pedidos demais agora. Tente de novo em um minuto."
DEMOROU = "A IA demorou demais para responder. Tente de novo ou faça uma pergunta mais curta."
RECUSOU = "A IA preferiu não responder a esse pedido. Tente escrever de outro jeito."
SEM_TEXTO = "A IA terminou sem escrever a resposta. Tente de novo."
PEDIDO_RECUSADO = "a IA recusou o pedido"  # o `motivo`: não é a chave, o crédito nem a conexão, é o que foi neste pedido
CORTADA = "\n\n(A resposta ficou longa e parou aqui. Peça para continuar.)"
PASSAGEIROS = (429, 500, 502, 503, 504, 529)


class SemResposta(Exception):
    """A pergunta ficou sem resposta. O texto é o que a pessoa lê; `motivo`, só quando o serviço da IA falhou (chave,
    crédito, queda), é o que vai para o registro do servidor e para o aviso dos administradores."""

    def __init__(self, texto: str, motivo: str = ""):
        super().__init__(texto)
        self.motivo = motivo


@dataclass
class Uso:
    """O que uma pergunta gastou, somado a cada chamada."""
    entrada: int = 0
    cache_gravada: int = 0
    cache_lida: int = 0
    saida: int = 0
    custo: float = 0  # em milionésimos de dólar

    def somar(self, resposta) -> None:
        # iterations: uma parte por tentativa (a do modelo pedido, que recusou, e a do modelo reserva)
        for parte in getattr(resposta.usage, "iterations", None) or [resposta.usage]:
            tokens = [getattr(parte, campo, None) or 0 for campo in
                      ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")]
            precos = PRECOS.get(getattr(parte, "model", None) or resposta.model, PRECO_DESCONHECIDO)
            self.entrada += tokens[0]
            self.cache_gravada += tokens[1]
            self.cache_lida += tokens[2]
            self.saida += tokens[3]
            self.custo += sum(n * preco for n, preco in zip(tokens, precos))


def disponivel() -> bool:
    return bool(config.AGENTE_API_KEY or config.ANTHROPIC_API_KEY)


def criar_cliente():
    """Cliente da Anthropic, um por pergunta. Sem as repetições automáticas dele, que não respeitam o tempo da pergunta
    (`_chamar` repete). Os testes trocam esta função por uma IA de mentira."""
    import anthropic

    return anthropic.Anthropic(api_key=config.AGENTE_API_KEY or config.ANTHROPIC_API_KEY, max_retries=0)


def testar() -> str:
    """Faz um pedido mínimo com a chave atual (centésimos de centavo). Devolve "" se a IA respondeu, ou o motivo."""
    import anthropic

    try:
        criar_cliente().beta.messages.create(model=config.AGENTE_MODELO, max_tokens=16, timeout=30,
                                             messages=[{"role": "user", "content": "Responda só: ok"}])
    except anthropic.APIError as erro:
        return _explicar(erro)[1]
    return ""


def _explicar(erro) -> tuple[str, str]:
    """(o que a pessoa lê, o motivo de verdade)."""
    import anthropic

    codigo, detalhe = getattr(erro, "status_code", 0), " ".join(str(erro).split())[:250]
    if isinstance(erro, anthropic.APITimeoutError):
        return DEMOROU, "a IA não respondeu a tempo"
    if isinstance(erro, anthropic.APIConnectionError):
        return INDISPONIVEL, "sem conexão com a IA"
    if codigo == 402 or "credit balance" in detalhe or "usage limit" in detalhe:
        return INDISPONIVEL, f"acabaram os créditos ou o limite de gasto da conta da IA: {detalhe}"
    if "not scoped to a workspace" in detalhe:
        return INDISPONIVEL, "a chave não está presa a um workspace: crie outra escolhendo um em Scope"
    if codigo in (401, 403):
        return INDISPONIVEL, f"a chave da IA está errada ou sem permissão: {detalhe}"
    if codigo == 404:
        return INDISPONIVEL, f"o modelo {config.AGENTE_MODELO} não existe: {detalhe}"
    if codigo in PASSAGEIROS:
        return CHEIA, f"a IA está cheia ou com problema: {detalhe}"
    return INDISPONIVEL, f"{PEDIDO_RECUSADO}: {detalhe}"


def _chamar(cliente, fim: float, pedido: dict):
    """Uma resposta da IA. Se o serviço estiver cheio ou a conexão cair, repete uma vez, se ainda houver tempo."""
    import anthropic

    for tentativa in (1, 2):
        segundos = min(POR_CHAMADA, fim - time.monotonic())
        if segundos < 1:
            raise SemResposta(DEMOROU)
        try:
            return cliente.beta.messages.create(timeout=segundos, **pedido)
        except anthropic.APIError as erro:
            caiu = isinstance(erro, anthropic.APIConnectionError) and not isinstance(erro, anthropic.APITimeoutError)
            if tentativa == 2 or not (caiu or getattr(erro, "status_code", 0) in PASSAGEIROS) \
                    or fim - time.monotonic() < FOLGA:
                raise SemResposta(*_explicar(erro)) from erro
            time.sleep(ESPERA)


def _texto(resposta) -> str:
    if resposta.stop_reason == "refusal":
        raise SemResposta(RECUSOU)
    texto = "\n\n".join(b.text.strip() for b in resposta.content if b.type == "text" and b.text.strip())
    if not texto:
        raise SemResposta(SEM_TEXTO)
    if resposta.stop_reason != "max_tokens":
        return texto
    aberto = "\n```" if texto.count("```") % 2 else ""  # cortada dentro do texto a copiar: o aviso fica fora dele
    return texto + aberto + CORTADA


def ler_em_json(instrucoes: str, pedido: str, esquema: dict, uso: Uso) -> dict:
    """Uma leitura só, sem consultas: a resposta da IA no formato de `esquema`. SemResposta sem `motivo` = ela respondeu,
    mas não dá para aproveitar (recusou, foi cortada ou saiu do formato)."""
    resposta = _chamar(criar_cliente(), time.monotonic() + SEGUNDOS, {
        "model": config.AGENTE_MODELO, "max_tokens": MAXIMO_DA_LEITURA, "betas": [RESERVA], "fallbacks": "default",
        "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": esquema}},
        "system": instrucoes, "messages": [{"role": "user", "content": pedido}]})
    uso.somar(resposta)
    if resposta.stop_reason != "end_turn":
        raise SemResposta(f"A leitura parou no meio ({resposta.stop_reason}).")
    textos = [b.text for b in resposta.content if b.type == "text"]
    try:
        return json.loads(textos[-1])  # se o modelo reserva assumiu no meio, a leitura inteira é a última
    except (IndexError, ValueError) as erro:
        raise SemResposta("A IA respondeu fora do formato.") from erro


def conversar(consultas: Consultas, sistema: list, mensagens: list, uso: Uso, andamento) -> str:
    """O texto da resposta, ou SemResposta. `andamento(nome)` roda antes de cada vez que a IA pensa, com a última consulta
    feita (vazio na primeira).

    `mensagens` só cresce no fim, e o que a IA devolve volta para ela como veio: ela confere, e recusa a conversa se
    alguma parte de antes mudar no meio da pergunta."""
    cliente, fim, feitas, consultou = criar_cliente(), time.monotonic() + SEGUNDOS, 0, ""
    pedido = {"model": config.AGENTE_MODELO, "max_tokens": MAXIMO_TOKENS, "output_config": {"effort": "low"},
              "betas": [RESERVA], "fallbacks": "default", "system": sistema, "tools": para_a_ia(), "messages": mensagens}
    for rodada in range(RODADAS + 1):
        consultas.db.rollback()  # solta a conexão do banco enquanto a IA pensa
        andamento(consultou)
        so_responder = rodada == RODADAS or feitas >= CONSULTAS or fim - time.monotonic() < FOLGA
        resposta = _chamar(cliente, fim, {**pedido, **(
            {"tool_choice": {"type": "none"}} if so_responder else {"cache_control": {"type": "ephemeral"}})})
        uso.somar(resposta)
        if so_responder or resposta.stop_reason != "tool_use":
            break
        resultados = []
        for bloco in resposta.content:
            if bloco.type != "tool_use":
                continue
            feitas, consultou = feitas + 1, bloco.name
            texto, erro = executar(consultas, bloco.name, bloco.input)
            resultados.append({"type": "tool_result", "tool_use_id": bloco.id, "content": texto, "is_error": erro})
        mensagens += [{"role": "assistant", "content": resposta.content}, {"role": "user", "content": resultados}]
    return _texto(resposta)
