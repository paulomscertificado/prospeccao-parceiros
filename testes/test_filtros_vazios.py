"""Filtros com a opção "Todos" (02/12/2026): a tela manda o campo vazio (?parceiro=, ?pessoa=) e o sistema respondia
com um erro em inglês (422, "Input should be a valid integer") em vez de mostrar a lista. Aconteceu na busca de
Clientes ("pontes filho") e valia também para Comissões, Vencimentos e Permissões."""

import pytest
from sqlalchemy import delete, select

from app.banco import sessao
from app.modelos import Cliente, Parceiro, Usuario


@pytest.mark.parametrize("endereco", [
    "/clientes?q=pontes+filho&parceiro=&status=",
    "/comissoes?situacao=a_pagar&parceiro=",
    "/vencimentos?janela=30&parceiro=",
    "/permissoes?aba=usuarios&pessoa=",
])
def test_filtro_vazio_mostra_a_tela_em_vez_do_erro(cliente, endereco):
    r = cliente.get(endereco)
    assert r.status_code == 200, r.text[:300]
    assert "int_parsing" not in r.text


def test_busca_de_clientes_com_todos_os_parceiros_e_com_um_parceiro(cliente):
    with sessao() as db:
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin").order_by(Usuario.id)).scalars().first()
        parceiro = Parceiro(escritorio="Escritório Filtro Vazio", vendedor_id=admin.id, status="ATIVO")
        db.add(parceiro)
        db.flush()
        db.add_all([Cliente(nome="Pontes Filho Filtro Vazio", parceiro_id=parceiro.id, origem="Indicação"),
                    Cliente(nome="Pontes Neto Filtro Vazio", origem="Direto")])
        pid = parceiro.id
    try:
        todos = cliente.get("/clientes?q=filtro+vazio&parceiro=&status=")
        assert todos.status_code == 200
        assert "Pontes Filho Filtro Vazio" in todos.text and "Pontes Neto Filtro Vazio" in todos.text

        do_parceiro = cliente.get(f"/clientes?q=filtro+vazio&parceiro={pid}&status=").text
        assert "Pontes Filho Filtro Vazio" in do_parceiro and "Pontes Neto Filtro Vazio" not in do_parceiro
        assert f'<option value="{pid}" selected>' in do_parceiro  # o parceiro escolhido continua marcado

        # Comissões e Vencimentos também mantêm o parceiro escolhido
        for tela in ("/comissoes", "/vencimentos"):
            assert f'<option value="{pid}" selected>' in cliente.get(f"{tela}?parceiro={pid}").text, tela
    finally:
        with sessao() as db:
            db.execute(delete(Cliente).where(Cliente.nome.like("% Filtro Vazio")))
            db.execute(delete(Parceiro).where(Parceiro.id == pid))


def test_permissoes_com_a_pessoa_escolhida_continua_mostrando_as_excecoes(cliente):
    with sessao() as db:
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin").order_by(Usuario.id)).scalars().first()
        admin_id, nome = admin.id, admin.nome
    pagina = cliente.get(f"/permissoes?aba=usuarios&pessoa={admin_id}").text
    assert f'<option value="{admin_id}" selected>' in pagina and nome in pagina
