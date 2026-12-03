"""Busca de Clientes pelo responsável (pedido da Maria em 03/12/2026): achar a empresa pelo nome do responsável (a
"Pessoa de contato" do cadastro), além do nome e do CNPJ/CPF. Mesma regra da pesquisa da Renovação: sem acento, sem
diferença de maiúscula, cada palavra em algum campo; só números procura no CNPJ/CPF e no telefone."""

from sqlalchemy import delete

from app.banco import sessao
from app.modelos import Cliente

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
