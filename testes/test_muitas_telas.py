"""Muitas telas no mesmo instante (23/12/2026). Com um grupo só de conexões, 8 telas juntas pegavam uma cada e ficavam
esperando a segunda, que só outra delas soltaria: 30 segundos paradas e erro. Agora são dois (banco.motor_das_telas e
banco.motor), e nenhuma tela trava enquanto valer a regra daqui: quem está com uma conexão do segundo não pede outra.
E só entram tantos pedidos quantas são as conexões das telas (banco._vez_do_pedido); os outros esperam sem segurar nada."""

import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace
from weakref import WeakKeyDictionary

import anyio
import pytest
from sqlalchemy import event

from app import banco
from app.integracoes import whatsapp_leads
from app.web import MENU_EQUIPE

TELAS = [link for link, _nome, _icone in MENU_EQUIPE] + [
    "/minha-conta", "/notificacoes", "/campanhas/nova", "/leads/novo", "/configuracoes?aba=integracoes",
    "/configuracoes?aba=email", "/configuracoes?aba=usuarios", "/login",
    "/nao-existe", "/leads/0", "/exportar/0.0"]  # e as páginas de erro


@pytest.fixture()
def pedidas():
    """Cada conexão pedida enquanto o teste roda: (o grupo, os que a mesma linha de execução já segurava, quantas desse
    grupo ficaram em uso)."""
    lista, abertas, de_quem = [], defaultdict(list), {}

    def ligar(motor, grupo):
        def saiu(_dbapi, registro, _conexao):
            if threading.current_thread().name.startswith("asyncio_"):
                return  # o relógio, que roda em segundo plano de minuto em minuto (main._relogio)
            linha = de_quem[registro] = threading.get_ident()
            lista.append((grupo, list(abertas[linha]), motor.pool.checkedout()))
            abertas[linha].append(grupo)

        def voltou(_dbapi, registro):
            if registro in de_quem:
                abertas[de_quem.pop(registro)].remove(grupo)

        ouvintes = [(motor, "checkout", saiu), (motor, "checkin", voltou)]
        for o in ouvintes:
            event.listen(*o)
        return ouvintes

    todos = ligar(banco.motor, "do sistema") + ligar(banco.motor_das_telas, "da tela")
    yield lista
    for o in todos:
        event.remove(*o)


@pytest.mark.parametrize("ponte", [False, True])
def test_nenhuma_tela_espera_por_outra(cliente, monkeypatch, pedidas, ponte):
    from app import config

    monkeypatch.setattr(config, "WHATSAPP_PONTE", ponte)  # no servidor, a situação dos números vem do banco
    monkeypatch.setattr(config, "WHATSAPP_PONTE_TOKEN", "token-muitas-telas")
    usados = set()
    for tela in TELAS:
        whatsapp_leads._cache["status"] = None  # como na primeira tela depois de 15 s
        pedidas.clear()
        assert cliente.get(tela).status_code < 500, tela
        assert not [grupo for grupo, segurava, _ in pedidas if "do sistema" in segurava], tela
        assert all(em_uso == 1 for grupo, _, em_uso in pedidas if grupo == "da tela"), tela  # uma por pedido: a fila conta
        usados.update(grupo for grupo, *_ in pedidas)
    assert usados == {"da tela", "do sistema"}


def test_mais_pedidos_que_linhas_de_execucao(cliente, monkeypatch):
    """No servidor cada processo tem 40 linhas de execução e 10 conexões para as telas; aqui são 4 e 2, com 12 telas
    juntas. Quem esperava a conexão ocupava as linhas, e quem já tinha a conexão não terminava."""
    monkeypatch.setattr(banco, "CONEXOES_DAS_TELAS", (2, 0))
    monkeypatch.setattr(banco, "motor_das_telas", banco._criar_motor(2, 0))
    monkeypatch.setattr(banco, "_filas", WeakKeyDictionary())

    def linhas(total):
        limite = anyio.to_thread.current_default_thread_limiter()
        antes, limite.total_tokens = limite.total_tokens, total
        return antes

    antes = cliente.portal.call(linhas, 4)
    try:
        with ThreadPoolExecutor(12) as grupo:
            respostas = list(grupo.map(lambda _: cliente.get("/minha-conta").status_code, range(12)))
    finally:
        cliente.portal.call(linhas, antes)
        banco.motor_das_telas.dispose()
    assert respostas == [200] * 12


# ---------------------------------------------------------------- o preparo do banco depois de uma publicação
@pytest.fixture()
def publicacao(monkeypatch):
    """O site acabou de ligar numa versão nova. Devolve o que foi feito no banco."""
    feito, versao = [], "versao-de-teste"
    monkeypatch.setattr(banco, "_banco_pronto", False)
    monkeypatch.setattr(banco, "_versao_do_esquema", lambda: versao)
    monkeypatch.setattr(banco, "criar_tabelas", lambda: feito.append("tabelas"))
    monkeypatch.setattr(banco, "proteger_tabelas", lambda: feito.append("proteção"))
    with banco.sessao() as db:
        antes = banco.ler_config(db, "versao_esquema")
    yield SimpleNamespace(feito=feito, versao=versao)
    with banco.sessao() as db:
        banco.gravar_config(db, "versao_esquema", antes)


def test_o_banco_e_preparado_uma_vez_por_versao(publicacao, monkeypatch):
    banco.preparar_banco_na_nuvem()
    assert publicacao.feito == ["tabelas", "proteção"]
    monkeypatch.setattr(banco, "_banco_pronto", False)  # outro processo, ou o mesmo ligado de novo
    banco.preparar_banco_na_nuvem()
    assert publicacao.feito == ["tabelas", "proteção"]


def test_quem_esperou_a_vez_nao_prepara_o_banco_de_novo(publicacao, monkeypatch):
    """Os dois processos chegam juntos. Se o segundo mexesse nas tabelas com o primeiro já atendendo, as telas e ele ficariam
    esperando um pelo outro para sempre (24/12/2026)."""
    @contextmanager
    def depois_do_outro():
        with banco.sessao() as db:
            banco.gravar_config(db, "versao_esquema", publicacao.versao)
        yield

    monkeypatch.setattr(banco, "_um_processo_por_vez", depois_do_outro)
    banco.preparar_banco_na_nuvem()
    assert publicacao.feito == [] and banco._banco_pronto


def test_no_servidor_a_vez_dura_o_preparo_inteiro(monkeypatch):
    passos = []

    @contextmanager
    def transacao():
        yield SimpleNamespace(exec_driver_sql=passos.append)
        passos.append("solta")

    monkeypatch.setattr(banco, "motor", SimpleNamespace(dialect=SimpleNamespace(name="postgresql"), begin=transacao))
    with banco._um_processo_por_vez():
        passos.append("prepara")
    assert passos == ["SELECT pg_advisory_xact_lock(724504)", "prepara", "solta"]
