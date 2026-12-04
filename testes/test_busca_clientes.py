"""Busca de Clientes pelo responsável (pedido da Maria em 03/12/2026): achar a empresa pelo nome do responsável (a
"Pessoa de contato" do cadastro), além do nome e do CNPJ/CPF. Mesma regra da pesquisa da Renovação: sem acento, sem
diferença de maiúscula, cada palavra em algum campo; só números procura no CNPJ/CPF e no telefone. E também na
Renovação e nos Leads (mais abaixo)."""

import html as html_lib
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app import renovacao
from app.banco import sessao
from app.main import app
from app.modelos import Certificado, Cliente, Lead, Tenant, Usuario
from app.seguranca import limite_pedidos, resumir_senha
from conftest import SENHA, csrf_de

PADARIA = "Padaria Busca Responsável Ltda"
MERCADO = "Mercado Busca Responsável Ltda"


def test_acha_a_empresa_pelo_responsavel_sem_acento_e_pelos_numeros(cliente):
    with sessao() as db:
        db.add_all([
            Cliente(nome=PADARIA, cnpj="11.222.333/0001-81", contato="Joana Araújo de Souza",
                    telefone="(81) 3333-4444", email="compras@padaria-exemplo.com.br", origem="Direto"),
            Cliente(nome=MERCADO, contato="Carlos Lima", origem="Direto"),
        ])

    def achados(q: str) -> set[str]:
        pagina = cliente.get("/clientes", params={"q": q, "parceiro": "", "status": ""})
        assert pagina.status_code == 200
        return {nome for nome in (PADARIA, MERCADO) if nome in pagina.text}

    try:
        assert achados("araujo souza") == {PADARIA}       # pelo responsável, sem acento
        assert achados("JOANA ARAÚJO") == {PADARIA}       # com acento e em maiúsculas
        assert achados("souza joana") == {PADARIA}        # as palavras em qualquer ordem
        assert achados("carlos lima") == {MERCADO}
        assert achados("araujo lima") == set()            # cada palavra precisa estar no mesmo cliente
        assert achados("padaria-exemplo") == {PADARIA}    # pelo e-mail
        assert achados("11222333") == {PADARIA}           # CNPJ sem pontos
        assert achados("11.222.333/0001-81") == {PADARIA}  # e com pontos
        assert achados("3333-4444") == {PADARIA}          # telefone
        assert achados("busca responsavel") == {PADARIA, MERCADO}  # pelo nome, como antes
    finally:
        with sessao() as db:
            db.execute(delete(Cliente).where(Cliente.nome.in_([PADARIA, MERCADO])))


def test_campo_de_busca_explica_onde_procura(cliente):
    pagina = cliente.get("/clientes").text
    assert 'placeholder="Empresa, responsável, CNPJ/CPF, telefone ou e-mail"' in pagina
    assert "Responsável (pessoa de contato)" in pagina


# ---------------------------------------------------------------- também na Renovação e nos Leads
# Pedido da Maria em 03/12/2026: a tabela de clientes do servidor está vazia; as empresas e os responsáveis estão nos
# certificados da Renovação e nos Leads. A busca de Clientes procura também lá, só para quem pode ver cada tela e só na
# marca (AR) da pessoa. Dados inventados.
OFICINA = "Oficina Busca Junto Ltda"                 # certificado da Renovação, AR MS
ESCRITORIO = "Escritório Busca Junto"                # lead do administrador da MS (a pessoa está nos sócios)
DO_VENDEDOR = "Contabilidade Busca Junto Vendedor"  # lead do vendedor da MS
DA_CERTY = "Certy Busca Junto Ltda"                  # certificado e lead de outra marca (Grupo Certy)
ADMIN_MS, ADMIN_CERTY = "admin.buscajunto@ms.com.br", "admin.buscajunto@grupocerty.com.br"
VENDEDOR = "vendedor.buscajunto@ms.com.br"
PESSOA = "Gertrudes Ávila Prado"


def _entrar(email: str) -> TestClient:
    for chave in list(limite_pedidos._eventos):
        limite_pedidos.zerar(chave)
    c = TestClient(app)
    c.post("/login", data={"csrf": csrf_de(c.get("/login").text), "email": email, "senha": SENHA})
    return c


@pytest.fixture(scope="module")
def busca_junto(cliente):
    with sessao() as db:
        ar = {slug: i for i, slug in db.execute(select(Tenant.id, Tenant.slug))}
        pessoas = [Usuario(nome="Admin Busca Junto", email=ADMIN_MS, perfil="admin", senha_hash=resumir_senha(SENHA),
                           empresa_nome="MS Certificação Digital"),
                   Usuario(nome="Admin Busca Junto Certy", email=ADMIN_CERTY, perfil="admin",
                           senha_hash=resumir_senha(SENHA), empresa_nome="Grupo Certy"),
                   Usuario(nome="Vendedor Busca Junto", email=VENDEDOR, perfil="vendedor",
                           senha_hash=resumir_senha(SENHA), empresa_nome="MS Certificação Digital")]
        db.add_all(pessoas)
        db.flush()
        admin_ms, admin_certy, vendedor = pessoas
        assert [p.tenant_id for p in pessoas] == [ar["ms"], ar["grupo-certy"], ar["ms"]]
        vencido = date.today() - timedelta(days=400)  # longe dos avisos: nenhuma rotina monta campanha com eles
        db.add_all([
            Certificado(cliente_nome=OFICINA, cnpj="22.333.444/0001-55", tipo="e-CNPJ A1", data_vencimento=vencido,
                        origem=renovacao.ORIGEM, protocolo="77001122", responsavel=PESSOA,
                        whatsapp="(81) 98888-1111", email="financeiro@oficina-exemplo.com.br", tenant_id=ar["ms"]),
            Certificado(cliente_nome=DA_CERTY, data_vencimento=vencido, origem=renovacao.ORIGEM, protocolo="77003344",
                        responsavel=PESSOA, tenant_id=ar["grupo-certy"]),
            Lead(empresa=ESCRITORIO, cnpj="44.555.666/0001-77", responsavel="Roberto Nunes", vendedor_id=admin_ms.id,
                 socios="Roberto Nunes (Sócio)\nGertrudes Avila Prado (Sócia-Administradora)",
                 email="contato@escritorio-exemplo.com.br"),
            Lead(empresa=DO_VENDEDOR, responsavel=PESSOA, vendedor_id=vendedor.id),
            Lead(empresa=DA_CERTY, responsavel=PESSOA, vendedor_id=admin_certy.id),
        ])
    yield
    with sessao() as db:
        db.execute(delete(Certificado).where(Certificado.cliente_nome.in_([OFICINA, DA_CERTY])))
        db.execute(delete(Lead).where(Lead.empresa.in_([ESCRITORIO, DO_VENDEDOR, DA_CERTY])))
        for p in db.execute(select(Usuario).where(Usuario.email.in_([ADMIN_MS, ADMIN_CERTY, VENDEDOR]))).scalars():
            p.ativo = False


def _busca(c: TestClient, q: str) -> tuple[str, str, str]:
    """(clientes, Renovação, Leads): os pedaços da tela, para saber em que parte cada empresa apareceu."""
    r = c.get("/clientes", params={"q": q, "parceiro": "", "status": ""})
    assert r.status_code == 200
    pagina = html_lib.unescape(r.text)
    inicio_renovacao, inicio_leads = pagina.find('id="na-renovacao"'), pagina.find('id="nos-leads"')
    fim = pagina.find('action="/clientes/0"')
    renov = pagina[inicio_renovacao:inicio_leads if inicio_leads > 0 else fim] if inicio_renovacao > 0 else ""
    leads = pagina[inicio_leads:fim] if inicio_leads > 0 else ""
    return pagina[:min(i for i in (inicio_renovacao, inicio_leads, fim) if i > 0)], renov, leads


def test_acha_na_renovacao_e_nos_leads_pelo_responsavel_e_pelos_socios(busca_junto):
    c = _entrar(ADMIN_MS)
    clientes, renov, leads = _busca(c, "avila prado")  # sem acento; nos leads, também nos sócios
    assert "Nenhum cliente com “avila prado”. Veja abaixo o que a busca achou na Renovação e nos Leads." in clientes
    assert OFICINA in renov and PESSOA in renov and "e-CNPJ A1" in renov and "1 certificado da planilha" in renov
    assert "venceu" in renov or "Vencido" in renov
    assert "/renovacao?q=77001122#certificados" in renov       # abre o certificado na Renovação
    assert "/renovacao?q=avila%20prado#certificados" in renov  # e a mesma busca lá
    assert ESCRITORIO in leads and DO_VENDEDOR in leads and "2 leads" in leads
    assert "Sócio: Gertrudes Avila Prado (Sócia-Administradora)" in leads  # por que o escritório apareceu
    assert DA_CERTY not in renov + leads                      # outra marca: nunca
    with sessao() as db:
        escritorio = db.execute(select(Lead.id).where(Lead.empresa == ESCRITORIO)).scalar_one()
    assert f'href="/leads/{escritorio}"' in leads

    _, renov, leads = _busca(c, "GERTRUDES ÁVILA")            # com acento e em maiúsculas
    assert OFICINA in renov and ESCRITORIO in leads
    _, renov, leads = _busca(c, "77001122")                    # só números: protocolo, CNPJ, telefone
    assert OFICINA in renov and "Nenhum lead com “77001122”." in leads
    _, renov, leads = _busca(c, "44.555.666/0001-77")          # CNPJ do lead, com pontos
    assert ESCRITORIO in leads and DO_VENDEDOR not in leads and "Nenhum certificado da Renovação" in renov
    _, renov, leads = _busca(c, "roberto gertrudes")           # cada palavra em algum campo do mesmo lead
    assert ESCRITORIO in leads and DO_VENDEDOR not in leads and OFICINA not in renov
    _, renov, leads = _busca(c, "")                            # sem busca: só a lista de clientes, como antes
    assert not renov and not leads


def test_cada_parte_so_para_quem_pode_ver(busca_junto):
    # o vendedor não tem a Renovação e vê só os próprios leads
    _, renov, leads = _busca(_entrar(VENDEDOR), "avila prado")
    assert not renov
    assert DO_VENDEDOR in leads and ESCRITORIO not in leads and "1 lead," in leads
    # a outra marca vê só o que é dela
    _, renov, leads = _busca(_entrar(ADMIN_CERTY), "avila prado")
    assert DA_CERTY in leads
    assert all(nome not in renov + leads for nome in (OFICINA, ESCRITORIO, DO_VENDEDOR))
    assert not renov or DA_CERTY in renov  # a Renovação, se ligada na marca, só com o certificado dela


def test_a_busca_aparece_como_texto(busca_junto):
    pagina = _entrar(ADMIN_MS).get("/clientes", params={"q": "<b>avila</b>"}).text
    assert "<b>avila</b>" not in pagina and "&lt;b&gt;avila&lt;/b&gt;" in pagina
