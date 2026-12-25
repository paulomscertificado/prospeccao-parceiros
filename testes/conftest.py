"""Prepara um banco temporário para os testes (não mexe nos dados reais em dados/)."""

import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

PASTA_TESTE = tempfile.mkdtemp(prefix="pp_teste_")
os.environ["PP_PASTA_DADOS"] = PASTA_TESTE
os.environ["DATABASE_URL"] = f"sqlite:///{Path(PASTA_TESTE, 'teste.db').as_posix()}"
os.environ["ANTHROPIC_API_KEY"] = ""          # testes nunca chamam a IA de verdade
os.environ["AGENTE_API_KEY"] = ""             # nem a do SDR Core (o agente do balão)
os.environ["GOOGLE_PLACES_API_KEY"] = ""
os.environ["WHATSAPP_TOKEN"] = ""
os.environ["SMTP_HOST"] = ""
os.environ["CONFERIR_DOMINIO_EMAIL"] = "0"                    # testes nunca consultam o DNS de verdade
os.environ["LISTA_EXCLUSAO_CNPJA"] = "0"                       # nunca fala com a CNPJá de verdade
os.environ["ESPACAR_ENVIOS"] = "0"                             # a regra de 3-4 min tem teste próprio
os.environ["EXIGIR_2FA"] = "0"                                 # os testes do 2FA ligam só neles
os.environ["WHATSAPP_LEADS_TOKEN"] = ""                       # nunca fala com o WhatsApp Leads de verdade
os.environ["LICENCAS_READY_URL"] = ""                          # nunca confere a API de licenças de verdade (test_alertas simula)
os.environ["MANUTENCAO_SITUACAO"] = str(Path(PASTA_TESTE, "sem-manutencao.json"))  # nunca lê a do servidor
os.environ["WHATSAPP_LEADS_PASTA"] = str(Path(PASTA_TESTE, "sem-whatsapp-leads"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import String, event  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402
from sqlalchemy.ext.compiler import compiles  # noqa: E402
from sqlalchemy.schema import CreateColumn  # noqa: E402

from app import memoria  # noqa: E402
from app.main import app  # noqa: E402

SENHA = "senhaTeste123"
# o relógio do sistema roda também durante os testes: sem isto, a cada 2 minutos ele leria as conversas do teste que estivesse
# com uma chave da IA de mentira
memoria.em_segundo_plano = lambda funcao: None


@compiles(CreateColumn, "sqlite")
def _tamanho_como_no_servidor(criacao, compilador, **k):
    """O PostgreSQL do servidor recusa o texto maior que o String(n) da coluna, e o SQLite aceita qualquer um: o tipo do
    Word (71 letras) numa coluna de 40 passava nos testes e travava a ponte no servidor (23/12/2026). Aqui também recusa."""
    coluna, sql = criacao.element, compilador.visit_create_column(criacao, **k)
    if isinstance(coluna.type, String) and coluna.type.length:
        sql += f' CHECK (length("{coluna.name}") <= {coluna.type.length})'
    return sql


def _tem_nulo(valor) -> bool:
    if isinstance(valor, dict):
        valor = list(valor.values())
    return "\x00" in valor if isinstance(valor, str) else isinstance(valor, (list, tuple)) and any(map(_tem_nulo, valor))


@event.listens_for(Engine, "before_cursor_execute")
def _nulo_como_no_servidor(conexao, cursor, comando, valores, contexto, varios):
    """O PostgreSQL do servidor recusa todo texto com o caractere nulo (\\x00), e o SQLite aceita: uma mensagem de WhatsApp
    com ele parava a cópia das conversas de todos os números (25/12/2026). Aqui também recusa, com o mesmo erro."""
    if _tem_nulo(valores):
        raise sqlite3.DataError("PostgreSQL text fields cannot contain NUL (0x00) bytes")


def csrf_de(html: str) -> str:
    m = re.search(r'name="csrf" content="([^"]+)"', html) or re.search(r'name="csrf" value="([^"]+)"', html)
    assert m, "token CSRF não encontrado na página"
    return m.group(1)


@pytest.fixture(scope="session")
def cliente():
    with TestClient(app) as c:
        pagina = c.get("/primeiro-acesso")
        c.post("/primeiro-acesso", data={"csrf": csrf_de(pagina.text), "nome": "Maria Admin",
                                         "email": "admin@teste.com.br", "senha": SENHA, "senha2": SENHA})
        ligar_modulos("vendas", "agenda")  # na MS vêm desligados; os testes passam por todas as telas
        yield c


def no_horario_de_envio(monkeypatch):
    """Finge que agora é horário de envio para a fila (mensagens.dentro_do_horario) E para a previsão de saída da Minha
    fila (campanhas.JanelaDeEnvio): sem a segunda, depois das 18 h ou no fim de semana a previsão manda o toque para o
    próximo horário e o teste passa ou falha conforme a hora em que roda."""
    from app import campanhas, mensagens

    monkeypatch.setattr(mensagens, "dentro_do_horario", lambda db, momento=None: True)
    monkeypatch.setattr(campanhas.JanelaDeEnvio, "proxima",
                        lambda self, momento, renovacao=False, canal="whatsapp": momento)


def ligar_modulos(*modulos: str, ligado: bool = True):
    from app import autorizacao
    from app.banco import gravar_config, sessao

    with sessao() as db:
        for m in modulos:
            gravar_config(db, autorizacao.MODULOS[m][1], "1" if ligado else "0")


def config_da_ms(db) -> int:
    """Liga a sessão à configuração da MS: a da Renovação e a das Empresas novas são de cada marca, e o Admin Master fora
    delas (o `cliente` dos testes) mexe na da MS. Devolve a marca."""
    from app import marca
    from app.banco import usar_config_da_ar

    ms = marca.ar_padrao(db)
    usar_config_da_ar(db, ms)
    return ms


@pytest.fixture()
def csrf(cliente):
    return csrf_de(cliente.get("/minha-conta").text)


@pytest.fixture(autouse=True)
def _limites_de_pedidos_zerados():
    """Os pedidos de um teste não contam para o seguinte: a bateria inteira num processo só faz mais de 240 em um minuto
    com a mesma pessoa, e a partir daí o sistema recusa (seguranca.limite_pessoa)."""
    from app import seguranca

    for limite in (seguranca.limite_pedidos, seguranca.limite_pessoa, seguranca.limite_ar):
        limite._eventos.clear()


# Desde 24/11/2026 toda a Renovação é de cada marca, e desde 23/12/2026 as Empresas novas também: o que um teste salva
# pela tela (quadro 4, textos, importação, busca diária) fica na AR MS ou no Grupo Certy. Antes ficava na plataforma, e
# cada teste limpava o dele; agora, depois de cada teste, as marcas ficam sem nada gravado delas (na Renovação, o dono, o
# número, a API oficial, o calendário e a arte já eram de cada marca antes e os testes deles cuidam disso).
RENOVACAO_DA_MARCA = ("renov_ativo", "renov_hora", "renov_maximo_dia", "renov_canais", "renov_arte", "renov_email_html",
                      "renov_dias", "renov_hora_inicio", "renov_hora_fim", "renov_feriados", "renov_ativo_desde",
                      "renov_mensagens", "renov_ultima_rodada", "renov_ultimo_resultado", "renov_ultima_importacao",
                      "renov_ultima_importacao_em", "renov_pontos_fora")


@pytest.fixture(autouse=True)
def _configuracao_das_marcas_limpa():
    yield
    from sqlalchemy import delete, or_
    from sqlalchemy.exc import OperationalError, ProgrammingError

    from app.banco import sessao
    from app.modelos import ConfiguracaoAR

    try:
        with sessao() as db:
            db.execute(delete(ConfiguracaoAR).where(or_(ConfiguracaoAR.chave.in_(RENOVACAO_DA_MARCA),
                                                        ConfiguracaoAR.chave.like("novas_%"))))
    except (OperationalError, ProgrammingError):  # o banco ainda não foi criado (teste que não usa o sistema)
        pass
