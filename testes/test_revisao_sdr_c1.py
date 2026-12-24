"""Revisão de 04/12/2026, passo sdr-c1 (permissões de Leads, IA Comercial e Vendas). Dados inventados.

- Leads: a ficha abre no alcance de leads.ver, mas mexer no lead confere leads.editar NAQUELE lead: o funcionário vê os
  leads dos vendedores e só mexe nos dele (antes mudava o status, convertia, registrava opt-out e mandava mensagem).
- Lista de Leads: o id desempata todas as ordens (no PostgreSQL, sem ele, leads empatados se repetiam ou sumiam entre
  as páginas).
- IA Comercial ("Quais clientes precisam renovar?"): os certificados da Renovação só para quem vê a Renovação; os do
  módulo Vendas com o alcance da tela Vencimentos.
- Módulo Vendas (Vencimentos, exportação, quadro do Dashboard, renovação pela venda): sem os certificados da Renovação.
- "1.500" é mil e quinhentos; no produto, texto que não é número avisa em vez de gravar 0.
- Os totais de Vendas e de Comissões somam todas as vendas, não só as linhas da tabela.
- Excluir a venda de renovação volta o certificado renovado a Ativo e reabre os lembretes.
- Importar vencimentos: homônimos com CPF diferente viram clientes diferentes.
"""

import html
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select

from app import metricas, renovacao, util
from app.banco import motor_das_telas, sessao
from app.main import app
from app.modelos import (Certificado, Cliente, ExcecaoPermissao, Historico, Lead, Parceiro, Produto, Tarefa, Usuario,
                         Venda)
from app.seguranca import limite_pedidos, limite_pessoa, resumir_senha
from conftest import csrf_de, ligar_modulos

SENHA = "senhaRevisaoC1"
PESSOAS = {"ges": ("gestor", "gestor.revc1@exemplo.com.br"), "fun": ("funcionario", "funcionaria.revc1@exemplo.com.br"),
           "ven": ("vendedor", "vendedor.revc1@exemplo.com.br")}
RENOV = "Cliente Renovacao Revisao C1"  # certificado da planilha da Renovação
VENDA = "Cliente Vendas Revisao C1"     # certificado do módulo Vendas, sem parceiro
SO_VER = "Você pode ver este lead, mas não mexer nele"


def _entrar(chave: str) -> TestClient:
    for limite in (limite_pedidos, limite_pessoa):
        for k in list(limite._eventos):
            limite.zerar(k)
    c = TestClient(app)
    c.post("/login", data={"csrf": csrf_de(c.get("/login").text), "email": PESSOAS[chave][1], "senha": SENHA})
    assert c.get("/minha-conta").url.path == "/minha-conta", f"não entrou como {chave}"
    return c


def _csrf(c: TestClient) -> str:
    return csrf_de(c.get("/minha-conta").text)


def _texto(resposta) -> str:
    return html.unescape(resposta.text)


@pytest.fixture(scope="module")
def cenario(cliente):
    """Gestor, funcionária e vendedor da MS; um lead de cada um dos dois últimos; um certificado da Renovação e um do
    módulo Vendas que vencem amanhã, o da Renovação com um aviso pendente."""
    ligar_modulos("campanhas")  # a Renovação (renovacao.ver) é do módulo IA SDR
    amanha = date.today() + timedelta(days=1)
    with sessao() as db:
        ids = {}
        for chave, (perfil, email) in PESSOAS.items():
            u = Usuario(nome=f"Pessoa {chave} Revisao C1", email=email, perfil=perfil, senha_hash=resumir_senha(SENHA))
            db.add(u)
            db.flush()
            ids[chave] = u.id
        for chave in ("fun", "ven"):
            lead = Lead(empresa=f"Escritorio {chave} Revisao C1", vendedor_id=ids[chave], origem="Teste")
            db.add(lead)
            db.flush()
            ids[f"lead_{chave}"] = lead.id
        renov = Certificado(cliente_nome=RENOV, tipo="e-CPF A1", data_vencimento=amanha, status="Ativo",
                            origem=renovacao.ORIGEM, protocolo="99001122")
        venda = Certificado(cliente_nome=VENDA, tipo="e-CNPJ A1", data_vencimento=amanha, status="Ativo")
        db.add_all([renov, venda])
        db.flush()
        aviso = Tarefa(tipo="prospeccao", certificado_id=renov.id, canal="whatsapp", data=amanha, hora="10:00",
                       acao="Aviso de renovação (teste)", status="pendente")
        db.add(aviso)
        db.flush()
        ids.update(renov=renov.id, venda=venda.id, aviso=aviso.id)
    yield ids
    with sessao() as db:
        db.execute(delete(Tarefa).where(Tarefa.id == ids["aviso"]))
        db.execute(delete(Certificado).where(Certificado.id.in_([ids["renov"], ids["venda"]])))
        db.execute(delete(ExcecaoPermissao).where(ExcecaoPermissao.usuario_id.in_([ids[k] for k in PESSOAS])))
        for u in db.execute(select(Usuario).where(Usuario.id.in_([ids[k] for k in PESSOAS]))).scalars():
            u.ativo = False


# ---------------------------------------------------------------- Leads: ver x mexer

def test_funcionario_ve_o_lead_do_vendedor_mas_nao_mexe(cenario):
    lead_ven, lead_fun = cenario["lead_ven"], cenario["lead_fun"]
    fun = _entrar("fun")
    ficha = fun.get(f"/leads/{lead_ven}")
    assert ficha.status_code == 200  # ver continua valendo
    assert SO_VER in _texto(ficha) and "Pessoa ven Revisao C1" in _texto(ficha)
    assert f'action="/leads/{lead_ven}/opt-out"' not in ficha.text and "Salvar alterações" not in ficha.text
    assert f'action="/leads/{lead_ven}/converter"' not in ficha.text

    csrf = _csrf(fun)
    json_csrf = {"X-CSRF-Token": csrf}
    assert fun.post(f"/leads/{lead_ven}/opt-out", data={"csrf": csrf}).status_code == 404
    assert fun.post(f"/leads/{lead_ven}", data={"csrf": csrf, "status": "Contatado"}).status_code == 404
    assert fun.post(f"/leads/{lead_ven}/converter", data={"csrf": csrf}).status_code == 404
    assert fun.post(f"/leads/{lead_ven}/nota", data={"csrf": csrf, "texto": "Nota da revisao C1"}).status_code == 404
    assert fun.post(f"/leads/{lead_ven}/enviar", data={"csrf": csrf, "canal": "email", "template_id": "1"}).status_code == 404
    r = fun.post(f"/api/leads/{lead_ven}/status", json={"status": "Contatado"}, headers=json_csrf)
    assert r.status_code == 404 and SO_VER in r.json()["erro"]  # o Pipeline mostra o porquê
    r = fun.post("/api/mensagens/registrar", json={"lead_id": lead_ven, "canal": "whatsapp", "corpo": "Oi"},
                 headers=json_csrf)
    assert r.status_code == 404
    r = fun.post("/leads/acoes", data={"csrf": csrf, "ids": [str(lead_ven)], "acao": "status", "status": "Contatado"})
    assert "Nada foi alterado: você pode ver os leads marcados, mas não mexer neles" in _texto(r)
    with sessao() as db:
        lead = db.get(Lead, lead_ven)
        assert lead.status == "Novo" and not lead.opt_out and lead.parceiro_id is None
        assert db.execute(select(Historico.id).where(Historico.lead_id == lead_ven,
                                                     Historico.descricao == "Nota da revisao C1")).first() is None

    # no lead dela, tudo como antes; nas ações em lote, só o dela muda
    ficha = fun.get(f"/leads/{lead_fun}")
    assert SO_VER not in _texto(ficha) and "Salvar alterações" in ficha.text
    assert fun.post(f"/api/leads/{lead_fun}/status", json={"status": "Contatado"}, headers=json_csrf).status_code == 200
    r = fun.post("/leads/acoes", data={"csrf": csrf, "ids": [str(lead_fun), str(lead_ven)], "acao": "status",
                                       "status": "Aguardando resposta"})
    assert "1 dos leads marcados ficou de fora: você pode vê-lo, mas não mexer nele" in _texto(r)
    with sessao() as db:
        assert db.get(Lead, lead_fun).status == "Aguardando resposta"
        assert db.get(Lead, lead_ven).status == "Novo"

    # o gestor continua mexendo nos leads de quem está abaixo dele
    ges = _entrar("ges")
    assert SO_VER not in _texto(ges.get(f"/leads/{lead_ven}"))
    r = ges.post(f"/api/leads/{lead_ven}/status", json={"status": "Contatado"}, headers={"X-CSRF-Token": _csrf(ges)})
    assert r.status_code == 200
    with sessao() as db:
        assert db.get(Lead, lead_ven).status == "Contatado"


def test_excluir_dados_lgpd_confere_o_alcance_de_mexer_no_lead(cenario):
    """leads.excluir não tem alcance: com uma exceção PERMITIR nela, a funcionária continua sem excluir o lead do
    vendedor (o lead é conferido no alcance de leads.editar). O gestor exclui o de quem está abaixo dele."""
    with sessao() as db:
        lead = Lead(empresa="Escritorio LGPD Revisao C1", vendedor_id=cenario["ven"], origem="Teste",
                    email="contato@escritorio-lgpd.exemplo.com.br")
        db.add(lead)
        db.add(ExcecaoPermissao(usuario_id=cenario["fun"], permissao="leads.excluir", efeito="permitir",
                                motivo="teste da revisão"))
        db.flush()
        lead_id = lead.id
    fun = _entrar("fun")
    assert fun.post(f"/leads/{lead_id}/excluir", data={"csrf": _csrf(fun)}).status_code == 404
    with sessao() as db:
        assert not db.get(Lead, lead_id).anonimizado
    ges = _entrar("ges")
    assert ges.post(f"/leads/{lead_id}/excluir", data={"csrf": _csrf(ges)}).status_code == 200
    with sessao() as db:
        assert db.get(Lead, lead_id).anonimizado


def test_lista_de_leads_desempata_pelo_id_em_todas_as_ordens(cliente):
    """Paginação com OFFSET/LIMIT: a ordem precisa terminar no id, senão o PostgreSQL devolve os empatados (sem próximo
    contato, criados no mesmo segundo, mesmo nome) em ordem diferente a cada página."""
    comandos = []

    def guardar(_con, _cursor, comando, _parametros, _contexto, _varios):
        if "FROM leads" in comando and "OFFSET" in comando:
            comandos.append(comando)

    event.listen(motor_das_telas, "before_cursor_execute", guardar)
    try:
        for ordem in ("score", "recentes", "nome", "proximo"):
            comandos.clear()
            assert cliente.get("/leads", params={"ordem": ordem, "pagina": 2}).status_code == 200
            assert comandos, ordem
            criterios = re.search(r"ORDER BY (.*?) LIMIT", comandos[-1], re.S).group(1)
            assert re.search(r"leads\.id( DESC)?$", criterios.strip()), (ordem, criterios)
    finally:
        event.remove(motor_das_telas, "before_cursor_execute", guardar)


# ---------------------------------------------------------------- Certificados da Renovação

def test_ia_comercial_mostra_os_da_renovacao_so_para_quem_ve_a_renovacao(cenario):
    ven, ges = _entrar("ven"), _entrar("ges")
    assert ven.get("/renovacao").status_code == 403
    r = ven.get("/ia", params={"pergunta": "clientes_renovar"})
    assert r.status_code == 200
    assert VENDA in _texto(r) and RENOV not in _texto(r)
    r = ges.get("/ia", params={"pergunta": "clientes_renovar"})
    assert VENDA in _texto(r) and RENOV in _texto(r)
    assert "/renovacao?q=99001122#certificados" in _texto(r)  # o da Renovação abre lá

    # a pergunta livre manda à IA a mesma lista
    with sessao() as db:
        assert RENOV not in metricas.resumo_para_ia(db, db.get(Usuario, cenario["ven"]))
        assert RENOV in metricas.resumo_para_ia(db, db.get(Usuario, cenario["ges"]))

    # sem Vencimentos e sem Renovação: a resposta diz que não tem acesso
    with sessao() as db:
        db.add(ExcecaoPermissao(usuario_id=cenario["ven"], permissao="vencimentos.ver", efeito="negar",
                                motivo="teste da revisão"))
    try:
        r = _entrar("ven").get("/ia", params={"pergunta": "clientes_renovar"})
        assert "Você não tem acesso aos vencimentos dos certificados" in _texto(r)
        assert VENDA not in _texto(r) and RENOV not in _texto(r)
    finally:
        with sessao() as db:
            db.execute(delete(ExcecaoPermissao).where(ExcecaoPermissao.usuario_id == cenario["ven"],
                                                      ExcecaoPermissao.permissao == "vencimentos.ver"))


def test_telas_de_vendas_ficam_sem_os_certificados_da_renovacao(cenario):
    for chave in ("ven", "ges"):  # nem quem vê a Renovação: lá é o lugar deles
        c = _entrar(chave)
        pagina = _texto(c.get("/vencimentos", params={"janela": "30", "parceiro": ""}))
        assert VENDA in pagina and RENOV not in pagina, chave
        planilha = c.get("/exportar/vencimentos.csv")
        assert planilha.status_code == 200
        texto = planilha.content.decode("utf-8-sig")
        assert VENDA in texto and RENOV not in texto, chave
    ges = _entrar("ges")
    assert RENOV not in _texto(ges.get("/"))  # quadro "Certificados vencendo" do Dashboard

    # marcar como Renovado pela tela Vencimentos fechava os avisos da Renovação
    ven = _entrar("ven")
    r = ven.post(f"/vencimentos/{cenario['renov']}/status", data={"csrf": _csrf(ven), "status": "Renovado"})
    assert r.status_code == 404
    with sessao() as db:
        assert db.get(Certificado, cenario["renov"]).status == "Ativo"
        assert db.get(Tarefa, cenario["aviso"]).status == "pendente"

    # a venda de renovação também não usa o certificado da Renovação
    csrf = _csrf(ges)
    assert "Registrar renovação" not in ges.get("/vendas", params={"renovar": cenario["renov"]}).text
    r = ges.post("/vendas/nova", data={"csrf": csrf, "cliente_nome": "Cliente Novo Revisao C1", "valor": "100",
                                       "certificado_id": str(cenario["renov"])})
    assert r.status_code == 404
    with sessao() as db:
        assert db.get(Certificado, cenario["renov"]).status == "Ativo"
        assert db.execute(select(Cliente.id).where(Cliente.nome == "Cliente Novo Revisao C1")).first() is None


# ---------------------------------------------------------------- Vendas, comissões e produtos

def test_valor_com_ponto_de_milhar_e_produto_com_texto(cliente, csrf):
    assert util.para_float("1.500") == 1500
    assert util.para_float("1.500.000") == 1_500_000
    assert util.para_float("R$ 1.500") == 1500
    assert util.para_float("150.00") == 150.0      # a própria tela preenche assim
    assert util.para_float("1.500,00") == 1500.0
    assert util.para_float("10.5") == 10.5
    assert util.para_float("0.500") == 0.5
    assert util.para_float("abc") == 0.0 and util.para_float("abc", invalido=None) is None

    nome = "Produto Revisao C1"
    campos = {"csrf": csrf, "nome": nome, "custo": "10", "comissao_tipo": "percentual", "comissao_valor": "10",
              "validade_meses": "12", "ativo": "on"}
    try:
        r = cliente.post("/produtos/0", data={**campos, "preco": "cento e vinte"})
        assert "Não salvei: o preço, o custo e a comissão precisam ser números" in _texto(r)
        with sessao() as db:
            assert db.execute(select(Produto.id).where(Produto.nome == nome)).first() is None
        cliente.post("/produtos/0", data={**campos, "preco": "1.200"})
        with sessao() as db:
            assert db.execute(select(Produto.preco).where(Produto.nome == nome)).scalar_one() == 1200.0
    finally:
        with sessao() as db:
            db.execute(delete(Produto).where(Produto.nome == nome))


def test_totais_de_vendas_e_comissoes_somam_todas_as_vendas(cliente):
    with sessao() as db:
        parceiro = Parceiro(escritorio="Parceiro Totais Revisao C1", status="ATIVO")
        comprador = Cliente(nome="Cliente Totais Revisao C1", origem="Direto")
        db.add_all([parceiro, comprador])
        db.flush()
        hoje = date.today()
        db.add_all([Venda(cliente_id=comprador.id, parceiro_id=parceiro.id, data=hoje - timedelta(days=i % 90),
                          tipo="nova", valor=10.0, custo=0.0, comissao=1.0) for i in range(1005)])
        pid, cid = parceiro.id, comprador.id
    try:
        pagina = _texto(cliente.get("/vendas", params={"periodo": "tudo", "parceiro": pid}))
        assert re.search(r'Certificados</div><div class="valor">1005<', pagina)
        assert "R$ 10.050,00" in pagina  # a receita das 1005, não só das 500 da tabela
        assert "A tabela mostra as 500 vendas mais recentes de 1005" in pagina
        pagina = _texto(cliente.get("/comissoes", params={"situacao": "a_pagar", "parceiro": str(pid)}))
        assert "R$ 1.005,00" in pagina  # o total a pagar soma as 1005, não só as 1000 da tabela
        assert "A tabela mostra as 1000 comissões mais recentes de 1005" in pagina
    finally:
        with sessao() as db:
            db.execute(delete(Venda).where(Venda.cliente_id == cid))
            db.execute(delete(Cliente).where(Cliente.id == cid))
            db.execute(delete(Parceiro).where(Parceiro.id == pid))


def test_excluir_venda_de_renovacao_volta_o_certificado(cliente, csrf):
    with sessao() as db:
        comprador = Cliente(nome="Cliente Renovado Revisao C1", origem="Direto")
        db.add(comprador)
        db.flush()
        cert = Certificado(cliente_id=comprador.id, cliente_nome=comprador.nome, tipo="e-CPF A1", status="Ativo",
                           data_vencimento=date.today() + timedelta(days=20))
        db.add(cert)
        db.flush()
        lembrete = Tarefa(tipo="renovacao", certificado_id=cert.id, cliente_id=comprador.id, canal="ligacao",
                          data=date.today(), acao="Ligar para renovar (teste)", status="pendente")
        db.add(lembrete)
        db.flush()
        cid, cert_id, tarefa_id = comprador.id, cert.id, lembrete.id
    try:
        cliente.post("/vendas/nova", data={"csrf": csrf, "cliente_id": str(cid), "certificado_id": str(cert_id),
                                           "valor": "150,00", "tipo": "renovacao"})
        with sessao() as db:
            venda = db.execute(select(Venda).where(Venda.cliente_id == cid)).scalars().one()
            assert venda.certificado_anterior_id == cert_id and venda.tipo == "renovacao"
            assert db.get(Certificado, cert_id).status == "Renovado"
            assert db.get(Tarefa, tarefa_id).status == "feita"
            venda_id = venda.id
        r = cliente.post(f"/vendas/{venda_id}/excluir", data={"csrf": csrf})
        assert "voltou para Ativo" in _texto(r)
        with sessao() as db:
            assert db.get(Certificado, cert_id).status == "Ativo"
            assert db.get(Tarefa, tarefa_id).status == "pendente" and db.get(Tarefa, tarefa_id).resultado == ""
            assert db.execute(select(Certificado.id).where(Certificado.venda_id == venda_id)).first() is None

        # venda de renovação de antes desta revisão (sem o certificado guardado): avisa para conferir à mão
        with sessao() as db:
            antiga = Venda(cliente_id=cid, tipo="renovacao", valor=150.0, custo=0.0, comissao=0.0, data=date.today())
            db.add(antiga)
            db.flush()
            antiga_id = antiga.id
        r = cliente.post(f"/vendas/{antiga_id}/excluir", data={"csrf": csrf})
        assert "Se esta venda renovou um certificado que ficou como Renovado" in _texto(r)
    finally:
        with sessao() as db:
            db.execute(delete(Tarefa).where(Tarefa.cliente_id == cid))
            db.execute(delete(Certificado).where(Certificado.cliente_id == cid))
            db.execute(delete(Venda).where(Venda.cliente_id == cid))
            db.execute(delete(Cliente).where(Cliente.id == cid))


def test_importar_vencimentos_separa_homonimos_pelo_cpf(cliente, csrf):
    nome = "Pessoa Homonima Revisao C1"
    vencimento = (date.today() + timedelta(days=200)).strftime("%d/%m/%Y")  # longe dos alertas: sem tarefa
    planilha = ("cliente;cpf/cnpj;vencimento;telefone\n"
                f"{nome};111.444.777-35;{vencimento};(81) 99999-0001\n"
                f"{nome};222.555.888-46;{vencimento};(81) 99999-0002\n").encode("utf-8")
    try:
        r = cliente.post("/vencimentos/importar", data={"csrf": csrf},
                         files={"arquivo": ("vencimentos.csv", planilha, "text/csv")})
        assert "2 certificados importados, 0 já existiam" in _texto(r)
        with sessao() as db:
            clientes = db.execute(select(Cliente).where(Cliente.nome == nome)).scalars().all()
            assert sorted(c.cnpj for c in clientes) == ["111.444.777-35", "222.555.888-46"]
            certs = db.execute(select(Certificado).where(Certificado.cliente_nome == nome)).scalars().all()
            assert {(c.cnpj, c.cliente.cnpj, c.cliente.telefone) for c in certs} == {
                ("111.444.777-35", "111.444.777-35", util.formatar_telefone("(81) 99999-0001")),
                ("222.555.888-46", "222.555.888-46", util.formatar_telefone("(81) 99999-0002"))}
        r = cliente.post("/vencimentos/importar", data={"csrf": csrf},
                         files={"arquivo": ("vencimentos.csv", planilha, "text/csv")})
        assert "0 certificados importados, 2 já existiam" in _texto(r)  # de novo: os dois já existem (pelo CPF)
    finally:
        with sessao() as db:
            db.execute(delete(Certificado).where(Certificado.cliente_nome == nome))
            db.execute(delete(Cliente).where(Cliente.nome == nome))
