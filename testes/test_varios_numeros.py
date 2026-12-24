"""O Admin Master adiciona quantos números de WhatsApp quiser (pedido da Maria em 23/12/2026: "coloque a opção para mim
também, para adicionar os números que eu quiser"). Dono do número principal, ele não tinha nem o botão de conectar um.

- só ele tem mais de um; as outras pessoas continuam com o delas;
- cada número é de uma marca (a da tela ou, fora das marcas, a escolhida), e o envio de uma marca só sai por um dela;
- os envios dele saem pelo primeiro número dele que estiver conectado, antes dos compartilhados com ele;
- o id do número removido não volta em outro: a conversa dele continua guardada, só para ler."""

import json
import re
import time
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, event, func, select, update

from app import campanhas, capacidade, conexoes, config, isolamento, renovacao, sdr, vagas
from app.banco import agora, sessao
from app.integracoes import whatsapp_leads
from app.modelos import (Campanha, ComandoWhatsApp, ConexaoWhatsApp, Configuracao, Lead, LogAuditoria, Mensagem,
                         MensagemWhatsApp, Notificacao, PonteWhatsApp, Tarefa, Tenant, Usuario)
from app.seguranca import resumir_senha
from conftest import SENHA, csrf_de
from test_marcas_admin_master import (_avisos, _configuracoes, _dentro, _lead, _ligados, marcas,  # noqa: F401
                                      na_fila)  # (as duas últimas são fixtures)
from test_marcas_separadas import PONTE, _como_no_servidor, _logar

QUADRO = 'id="adicionar-numero"'
TELEFONE = "81955513344"  # só deste arquivo: o banco dos testes guarda as conversas dos outros


@pytest.fixture(autouse=True)
def _sem_numeros_dele(marcas, monkeypatch):  # noqa: F811
    """Cada teste começa e termina sem números adicionados (o banco é um só para a rodada inteira)."""
    _como_no_servidor(monkeypatch)

    def limpar():
        with sessao() as db:
            db.execute(delete(ConexaoWhatsApp).where(ConexaoWhatsApp.dono_id == marcas.master_id,
                                                     ConexaoWhatsApp.id != conexoes.PRINCIPAL))
            db.execute(delete(Configuracao).where(Configuracao.chave.like(f"aviso_conectar_{marcas.master_id}%")
                                                  | Configuracao.chave.like("aviso_numero_escolhido:%")))
            db.execute(update(ComandoWhatsApp).where(ComandoWhatsApp.status == "aguardando").values(status="feito"))
        whatsapp_leads._cache["status"] = None

    limpar()
    yield
    limpar()


def _comando(quem, **campos) -> str:
    """`quem` clica num botão da tela WhatsApp; devolve a página que volta."""
    return quem.post("/whatsapp/comando", data={"csrf": csrf_de(quem.get("/whatsapp").text)} | campos).text


def _adicionar(quem, nome: str, marca) -> str:
    return _comando(quem, acao="conectar", numero="novo", tipo="qr", nome=nome, marca=marca)


def _dele(marcas) -> dict[str, tuple[str, int]]:  # noqa: F811
    """{nome: (id, marca)} dos números que ele adicionou."""
    with sessao() as db:
        return {c.nome: (c.id, c.tenant_id) for c in db.execute(select(ConexaoWhatsApp).where(
            ConexaoWhatsApp.dono_id == marcas.master_id, ConexaoWhatsApp.id != conexoes.PRINCIPAL)).scalars()}


@pytest.fixture()
def tres(marcas) -> list[str]:  # noqa: F811
    """Dois números da MS e um do Grupo Certy, que ele adicionou nessa ordem."""
    with sessao() as db:
        master, ids = db.get(Usuario, marcas.master_id), []
        for minutos, (nome, ar) in enumerate([("Zap 1", marcas.ms), ("Zap 2", marcas.ms), ("Zap Certy", marcas.certy)]):
            c = conexoes.adicionar(db, master, nome, ar)
            c.criado_em = agora() - timedelta(minutes=9 - minutos)
            ids.append(c.id)
    return ids


# ---------------------------------------------------------------- a tela
def test_o_admin_master_adiciona_quantos_quiser(cliente, marcas):  # noqa: F811
    _ligados(cliente, conexoes.PRINCIPAL)
    pagina = cliente.get("/whatsapp").text
    assert QUADRO in pagina and "Você ainda não conectou o seu número" not in pagina
    quadro = pagina.split(QUADRO)[1].split("</form>")[0]
    assert -1 < quadro.find(f'<option value="{marcas.ms}">') < quadro.find(f'<option value="{marcas.certy}">')
    volta = _adicionar(cliente, "  WhatsApp   Comercial ", marcas.ms)
    assert "Número adicionado" in volta and QUADRO in volta  # o quadro continua lá para o próximo
    _adicionar(cliente, "Suporte", marcas.certy)
    _adicionar(cliente, "", marcas.ms)  # sem nome (a tela pede um)
    dele = _dele(marcas)
    assert {nome: ar for nome, (_, ar) in dele.items()} == {
        "WhatsApp Comercial": marcas.ms, "Suporte": marcas.certy, "WhatsApp de Maria Admin": marcas.ms}
    ids = {nome: id_ for nome, (id_, _) in dele.items()}
    assert len(set(ids.values())) == 3 and all(conexoes.dono_do_id(i) == marcas.master_id for i in ids.values())
    # cada um vira um pedido de QR code para o WhatsApp Leads
    pedidos = cliente.post("/api/ponte/troca", headers={"x-token": PONTE}, json={"status": {}}).json()["comandos"]
    pedidos = [(p["acao"], p["dados"]) for p in pedidos]
    assert all(("conectar", {"conexao": i, "tipo": "qr"}) in pedidos for i in ids.values())
    # e um cartão em Meu WhatsApp, que diz de qual marca ele é
    cartoes = {n["id"]: n for n in cliente.get("/whatsapp/estado").json()["numeros"]}
    assert all(cartoes[i]["minha"] and cartoes[i]["gerenciar"] and cartoes[i]["compartilhar"] for i in ids.values())
    assert {i: cartoes[i]["marca"] for i in (ids["WhatsApp Comercial"], ids["Suporte"], conexoes.PRINCIPAL)} == {
        ids["WhatsApp Comercial"]: "MS", ids["Suporte"]: "Grupo Certy", conexoes.PRINCIPAL: "MS"}
    pagina = cliente.get("/whatsapp").text
    assert pagina.index("Meu WhatsApp") < pagina.index(f'data-numero="{ids["Suporte"]}"') < pagina.index(QUADRO)
    with sessao() as db:
        assert db.execute(select(LogAuditoria).where(LogAuditoria.acao == "whatsapp_adicionar",
                                                     LogAuditoria.detalhes.contains("Suporte"))).first()


def test_as_outras_pessoas_continuam_com_um_numero(cliente, marcas):  # noqa: F811
    for pessoa in (marcas.ms_admin, marcas.ms_vendedora, marcas.certy_admin):
        c = _logar(pessoa)
        assert QUADRO not in c.get("/whatsapp").text
        with sessao() as db:
            antes = set(db.execute(select(ConexaoWhatsApp.id)).scalars())
        assert "Só o dono do número" in _adicionar(c, "Mais um", marcas.ms)
        with sessao() as db:
            assert set(db.execute(select(ConexaoWhatsApp.id)).scalars()) == antes


def test_dentro_de_uma_marca_o_numero_e_dela(cliente, marcas):  # noqa: F811
    _ligados(cliente, conexoes.PRINCIPAL)
    with _dentro(cliente, marcas.certy):
        quadro = cliente.get("/whatsapp").text.split(QUADRO)[1].split("</form>")[0]
        assert "<select" not in quadro  # não pergunta a marca
        assert f'<input type="hidden" name="marca" value="{marcas.certy}">' in quadro
        assert "Número adicionado" in _adicionar(cliente, "Dentro do Certy", marcas.certy)
        assert "não foi adicionado" in _adicionar(cliente, "Tela aberta em outra marca", marcas.ms)
        cartao, = [n for n in cliente.get("/whatsapp/estado").json()["numeros"] if n["minha"]]
        assert cartao["nome"] == "Dentro do Certy" and not cartao["marca"]  # não repete a marca em que ele está
    assert {nome: ar for nome, (_, ar) in _dele(marcas).items()} == {"Dentro do Certy": marcas.certy}
    # quem administra a marca vê e cuida do número; as outras pessoas dela, só se for compartilhado; a outra marca, não
    da_marca, = [n for n in _logar(marcas.certy_admin).get("/whatsapp/estado").json()["numeros"]
                 if n["nome"] == "Dentro do Certy"]
    assert [da_marca[c] for c in ("dono", "minha", "gerenciar", "marca")] == ["Maria Admin", False, True, ""]
    for pessoa in (marcas.certy_vendedor, marcas.ms_admin):
        assert "Dentro do Certy" not in _logar(pessoa).get("/whatsapp").text


def test_marca_que_nao_existe_ou_suspensa_nao_ganha_numero(cliente, marcas):  # noqa: F811
    with sessao() as db:
        suspensa = Tenant(nome="Marca Suspensa", slug="marca-suspensa-numeros", situacao="suspensa")
        db.add(suspensa)
        db.flush()
        suspensa_id = suspensa.id
    try:
        assert f'<option value="{suspensa_id}">' not in cliente.get("/whatsapp").text
        for marca in (suspensa_id, 99999, "", "abc"):
            assert "não foi adicionado" in _adicionar(cliente, "Sem marca", marca)
        assert "não foi adicionado" in _comando(cliente, acao="conectar", numero="meu", tipo="qr")  # a tela de antes
        assert _dele(marcas) == {}
    finally:
        with sessao() as db:
            db.execute(delete(Tenant).where(Tenant.id == suspensa_id))


# ---------------------------------------------------------------- por onde sai
def test_os_envios_dele_saem_pelo_primeiro_dele_conectado(cliente, marcas, tres):  # noqa: F811
    um, dois, do_certy = tres
    da_vera = f"u{marcas.ms_vendedora.id}"
    with sessao() as db:  # e um número da equipe da MS, mais antigo, compartilhado com ele
        db.add(ConexaoWhatsApp(id=da_vera, nome="Zap da Vera", dono_id=marcas.ms_vendedora.id,
                               compartilhada_com=json.dumps([marcas.master_id]), criado_em=agora() - timedelta(days=9)))
        principal = db.get(ConexaoWhatsApp, conexoes.PRINCIPAL)
        criado_em, principal.criado_em = principal.criado_em, agora() - timedelta(days=99)  # o 1º de todos, como é

    def sai_por(ar, *ligados):
        _ligados(cliente, *ligados)
        with sessao() as db:
            return conexoes.para_enviar(db, db.get(Usuario, marcas.master_id), ar)

    def telas_usam(*ligados, ar=None):
        _ligados(cliente, *ligados)
        with sessao() as db:
            return conexoes.em_uso(db, db.get(Usuario, marcas.master_id), ar=ar).id

    try:
        assert sai_por(marcas.ms, um, dois, do_certy, da_vera) == um
        assert sai_por(marcas.ms, dois, do_certy, da_vera) == dois  # o dele antes do compartilhado
        assert sai_por(marcas.ms, do_certy, da_vera) == da_vera
        assert sai_por(marcas.ms, conexoes.PRINCIPAL, da_vera) == conexoes.PRINCIPAL  # o principal antes do dela
        assert telas_usam(da_vera) == um and telas_usam(conexoes.PRINCIPAL, dois) == dois  # elas, só os dele
        assert telas_usam(dois, ar=0) == dois  # numa marca em que ele não tem nenhum, o que está enviando
        assert sai_por(marcas.certy, um, dois, do_certy, da_vera) == do_certy
        with pytest.raises(conexoes.SemNumero, match="não conectou o WhatsApp do Grupo Certy. Conecte"):  # tem um de lá
            sai_por(marcas.certy, um, dois, da_vera)
        with sessao() as db:
            master = db.get(Usuario, marcas.master_id)
            assert conexoes.minha(db, master).id == um
            _ligados(cliente)  # sem nenhum conectado, as vagas são as do primeiro dele da marca
            assert vagas.Numeros(db).da_pessoa(master.id, marcas.ms) == um
            assert vagas.Numeros(db).da_pessoa(master.id, marcas.certy) == do_certy
    finally:
        with sessao() as db:
            db.execute(delete(ConexaoWhatsApp).where(ConexaoWhatsApp.id == da_vera))
            db.get(ConexaoWhatsApp, conexoes.PRINCIPAL).criado_em = criado_em


def test_na_campanha_dele_da_para_escolher_outro_numero_dele(cliente, marcas, tres):  # noqa: F811
    um, dois, do_certy = tres
    pagina = cliente.get("/campanhas/nova").text
    assert f'value="{um}"' in pagina and f'value="{dois}"' in pagina and f'value="{do_certy}"' not in pagina
    _ligados(cliente, *tres)
    with sessao() as db:
        camp = Campanha(nome="Campanha com o segundo número", usuario_id=marcas.master_id, tenant_id=marcas.ms)
        db.add(camp)
        db.flush()
        t = Tarefa(tipo="prospeccao", campanha_id=camp.id, usuario_id=marcas.master_id, canal="whatsapp",
                   data=date.today())
        db.add(t)
        db.flush()
        assert conexoes.do_envio(db, None, None, t) == um
        camp.conexao_id = dois
        assert conexoes.do_envio(db, None, None, t) == dois
        camp.conexao_id = do_certy  # o de outra marca não serve
        assert conexoes.do_envio(db, None, None, t) == um
        db.rollback()


def test_a_campanha_dele_na_marca_espera_o_numero_dele_de_la(cliente, marcas, na_fila):  # noqa: F811
    """O toque espera e o aviso diz o que resolve: adicionar um número da marca ou, se ele já tem um, conectar."""
    na_fila.rodar()
    assert na_fila.zap.status == "pendente"
    assert "você ainda não tem um número do Grupo Certy. Adicione um" in _avisos(na_fila.db, marcas.master_id)
    na_fila.db.execute(delete(Notificacao).where(Notificacao.usuario_id == marcas.master_id))
    na_fila.db.execute(delete(Configuracao).where(Configuracao.chave.like(f"aviso_conectar_{marcas.master_id}%")))
    na_fila.db.expire_all()
    novo = conexoes.adicionar(na_fila.db, na_fila.db.get(Usuario, marcas.master_id), "Zap do Certy", marcas.certy).id
    campanhas._avisar_para_conectar(na_fila.db, na_fila.lead, na_fila.zap)
    avisos = _avisos(na_fila.db, marcas.master_id)
    assert "conecte o seu número do Grupo Certy em WhatsApp" in avisos and "ainda não tem" not in avisos
    base = whatsapp_leads.status()  # leu o QR code: conectado
    ligados = base["conexoes"] | {novo: base["conexoes"][marcas.numero]}
    whatsapp_leads._cache.update(em=time.monotonic(), status=base | {"conexoes": ligados})
    assert conexoes.do_envio(na_fila.db, na_fila.lead, None, na_fila.zap) == novo
    na_fila.rodar()
    assert na_fila.zap.status == "feita"


def _toque(db, marcas, ar: int, n: int, quem: int = 0, **campanha) -> Tarefa:  # noqa: F811
    """O WhatsApp de hoje para a empresa `n`, numa campanha do Admin Master (ou de `quem`) feita na marca `ar`."""
    quem = quem or marcas.master_id
    lead = _lead(db, quem, ar, n, f"Contabil do Toque {n}", f"819677200{n}")
    camp = Campanha(nome=f"Campanha do toque {n}", usuario_id=quem, tenant_id=ar, canais="whatsapp",
                    **{"status": "ativa", "aprovado_em": agora(), "whatsapp_sozinho": True} | campanha)
    db.add(camp)
    db.flush()
    t = Tarefa(tipo="prospeccao", lead_id=lead.id, campanha_id=camp.id, usuario_id=quem, canal="whatsapp",
               data=date.today(), hora="00:00", status="pendente", angulo="apresentacao", mensagem="Vamos conversar?")
    db.add(t)
    db.flush()
    return t


@pytest.mark.parametrize("nome", ["WhatsApp Leads 2", "Chip desligado", "Este número tem limite"])
def test_o_numero_escolhido_e_desconectado_segura_so_a_campanha_dele(marcas, na_fila, nome):  # noqa: F811
    """O nome do número vem no motivo da espera: não pode parecer o WhatsApp Leads fora do ar, que para toda a fila."""
    db, base = na_fila.db, whatsapp_leads.status()
    master = db.get(Usuario, marcas.master_id)
    caido, ligado = (conexoes.adicionar(db, master, n, marcas.ms).id for n in (nome, "Ligado"))
    whatsapp_leads._cache.update(em=time.monotonic(), status=base | {
        "conexoes": base["conexoes"] | {ligado: base["conexoes"][marcas.numero]}})
    na_fila.zap.status = "pulada"
    espera = _toque(db, marcas, marcas.ms, 81, conexao_id=caido)
    segue = _toque(db, marcas, marcas.ms, 82)
    db.get(ConexaoWhatsApp, caido).compartilhada_com = json.dumps([marcas.ms_vendedora.id])
    dela = _toque(db, marcas, marcas.ms, 93, marcas.ms_vendedora.id, conexao_id=caido)
    na_fila.rodar()
    na_fila.rodar()
    assert (espera.status, dela.status, segue.status) == ("pendente", "pendente", "feita")
    for quem, t in ((marcas.master_id, espera), (marcas.ms_vendedora.id, dela)):  # cada pessoa que dispara por ele
        aviso, = [n for n in db.execute(select(Notificacao).where(Notificacao.usuario_id == quem)).scalars()
                  if n.link == f"/campanhas/{t.campanha_id}"]  # um por dia, e não um a cada rodada
        assert f"({nome}) está desconectado" in aviso.texto


def test_o_teste_de_uma_campanha_sai_por_um_numero_da_marca_dela(cliente, marcas, tres):  # noqa: F811
    """Fora das marcas também: senão o texto da campanha de uma aparecia nas Conversas da outra."""
    um, _, do_certy = tres

    def testar(ar, n):
        with sessao() as db:
            camp = db.get(Campanha, _toque(db, marcas, ar, n).campanha_id)
            feito = campanhas.enviar_teste(db, camp, db.get(Usuario, marcas.master_id), "whatsapp", "5581999887766")
            saiu = db.execute(select(PonteWhatsApp.conexao).order_by(PonteWhatsApp.id.desc()).limit(1)).scalar()
            db.rollback()
        return saiu if feito["enviadas"] else feito["erros"][0]

    _ligados(cliente, *tres)
    assert (testar(marcas.ms, 83), testar(marcas.certy, 84)) == (um, do_certy)
    _ligados(cliente, do_certy)
    assert "ainda não conectou o WhatsApp" in testar(marcas.ms, 85)
    with sessao() as db:  # e o da Renovação: a tela, fora das marcas, é a da MS
        r = renovacao.enviar_teste(db, db.get(Usuario, marcas.master_id), 0, "whatsapp", "5581999887766", ar=marcas.ms)
        db.rollback()
    assert r["enviadas"] == 0 and "ainda não conectou o WhatsApp" in r["erros"][0]


def test_se_o_numero_compartilhado_com_ele_caiu_o_aviso_manda_conectar(marcas, na_fila):  # noqa: F811
    """Ele já tem um número da marca para usar: não falta adicionar nem compartilhar."""
    db = na_fila.db
    db.get(ConexaoWhatsApp, marcas.numero).compartilhada_com = json.dumps([marcas.master_id])
    db.flush()
    whatsapp_leads._cache.update(em=time.monotonic(), status=whatsapp_leads.status() | {"conexoes": {}})
    na_fila.rodar()
    assert na_fila.zap.status == "pendente"
    assert "o número compartilhado com você não está enviando agora. Veja a situação" in _avisos(db, marcas.master_id)
    with pytest.raises(conexoes.SemNumero, match=r"\(Número do Certy\) não está conectado agora"):
        conexoes.do_envio(db, na_fila.lead, None, na_fila.zap)


# ---------------------------------------------------------------- as outras telas e contas
def test_com_o_primeiro_caido_as_telas_usam_o_que_esta_enviando(cliente, marcas, tres):  # noqa: F811
    um, dois, _ = tres
    with sessao() as db:
        lead_id = _lead(db, marcas.master_id, marcas.ms, 86, "Contabil das Telas", "81967720086").id
        db.add(Mensagem(canal="whatsapp", corpo="Olá", status="enviada", direcao="saida", modo="whatsapp-leads",
                        conexao=dois, usuario_id=marcas.master_id, tenant_id=marcas.ms))

    def telas(**numeros):
        """O que cada tela mostra com estes números conectados ({id: "qr" ou "teste"}) e o principal em modo teste."""
        ligado = {"conectado": True, "tipo": "teste", "estado": "Conectado", "estado_codigo": "conectado", "numero": ""}
        cliente.post("/api/ponte/troca", headers={"x-token": PONTE}, json={"status": ligado | {
            "conexoes": {n: ligado | {"tipo": tipo} for n, tipo in numeros.items()}}})
        whatsapp_leads._cache["status"] = None
        return (re.search(r'<span class="ponto (\w+)" title="WhatsApp', cliente.get("/whatsapp").text)[1],
                json.loads(re.search(r'let numeroAtual = ("[^"]*")', cliente.get("/conversas").text)[1]),
                "Enviar pelo WhatsApp conectado" in cliente.get(f"/leads/{lead_id}").text,
                re.search(r"💬 (\d+)/", cliente.get("/fila").text)[1])

    assert telas(**{um: "qr", dois: "qr"}) == ("verde", um, True, "0")
    assert telas(**{dois: "qr"}) == ("verde", dois, True, "1")  # é por ele que os envios saem agora
    for numeros in ({}, {dois: "teste"}):  # o modo teste não manda de verdade: fica o primeiro dele, desconectado
        assert telas(**numeros) == ("amarelo", um, False, "0")
    vera = f"u{marcas.ms_vendedora.id}"
    with sessao() as db:  # adicionou os dele e ainda não leu os QR codes: o clique sai pelo compartilhado com ele
        db.add(ConexaoWhatsApp(id=vera, nome="Zap da Vera", dono_id=marcas.ms_vendedora.id, tenant_id=marcas.ms,
                               compartilhada_com=json.dumps([marcas.master_id])))
    try:
        assert telas(**{vera: "qr"}) == ("verde", um, True, "0")
    finally:
        with sessao() as db:
            db.delete(db.get(ConexaoWhatsApp, vera))


def test_o_aviso_do_alto_das_conversas_e_do_numero_certo(cliente, marcas, tres):  # noqa: F811
    """Com o número padrão em modo teste, "a mensagem não chega ao contato" aparecia em cima da conversa aberta e da
    mensagem nova por um número que envia de verdade."""
    um, dois, _ = tres
    ligado = {"conectado": True, "tipo": "qr", "estado": "Conectado", "estado_codigo": "conectado", "numero": ""}
    cliente.post("/api/ponte/troca", headers={"x-token": PONTE}, json={"status": ligado | {
        "conexoes": {um: ligado | {"tipo": "teste"}, dois: ligado}}})
    whatsapp_leads._cache["status"] = None

    def avisa(**pedido):
        return cliente.get("/conversas/api/lista", params=pedido).json()["situacao"]["teste"]

    assert [avisa(), avisa(sai_por=um), avisa(sai_por=dois)] == [False, True, False]  # sai_por = a mensagem nova
    assert avisa(numero=um) and not avisa(numero=dois, sai_por=um)  # o escolhido em cima da lista
    dela = _logar(marcas.ms_vendedora).get("/conversas/api/lista", params={"sai_por": um}).json()["situacao"]
    assert not dela["teste"]  # quem não vê o número também não vê a situação dele
    pagina = cliente.get("/conversas").text
    assert "if (modoNovo ? saiPor === numeroDaNova() : !atual) mostrarSituacao(d.situacao);" in pagina


def test_dentro_de_uma_marca_a_bolinha_e_o_botao_olham_os_numeros_dela(cliente, marcas, tres):  # noqa: F811
    um, _, do_certy = tres
    with sessao() as db:
        lead_id = _lead(db, marcas.certy_admin.id, marcas.certy, 90, "Contabil do Menu", "81967720090").id
        db.get(Lead, lead_id).vendedor_id = None  # sem vendedor, a ficha envia no nome de quem clica
        outro = conexoes.adicionar(db, db.get(Usuario, marcas.master_id), "Outro do Certy", marcas.certy).id
    for ligado, bolinha in ((um, "amarelo"), (do_certy, "verde"), (outro, "verde")):
        _ligados(cliente, ligado)
        with _dentro(cliente, marcas.certy):
            pagina = cliente.get("/whatsapp").text
            assert re.search(r'<span class="ponto (\w+)" title="WhatsApp', pagina)[1] == bolinha
            tem_botao = "Enviar pelo WhatsApp conectado" in cliente.get(f"/leads/{lead_id}").text
            assert tem_botao == (bolinha == "verde")  # com o da MS ligado, o clique era recusado
    with sessao() as db:  # sem nenhum lá, o botão continua: o envio sai pelo número do vendedor do lead
        for numero in (do_certy, outro):
            db.delete(db.get(ConexaoWhatsApp, numero))
        db.get(Lead, lead_id).vendedor_id = marcas.certy_admin.id
    _ligados(cliente, um, marcas.numero)
    with _dentro(cliente, marcas.certy):
        ficha = cliente.get(f"/leads/{lead_id}").text
        assert "Enviar pelo WhatsApp conectado" in ficha
        cliente.post(f"/leads/{lead_id}/enviar-whatsapp", data={"csrf": csrf_de(ficha), "texto": "Bom dia"})
    with sessao() as db:
        assert db.execute(select(PonteWhatsApp.conexao).order_by(PonteWhatsApp.id.desc()).limit(1)
                          ).scalar() == marcas.numero


def test_a_conversa_nova_abre_pelo_numero_da_marca_do_lead(cliente, marcas, tres):  # noqa: F811
    """Fora das marcas ele tem os de todas: a mensagem para um lead do Certy não pode sair (e aparecer) na MS."""
    um, dois, do_certy = tres
    telefones = {marcas.ms: "81967720091", marcas.certy: "81967720092"}
    with sessao() as db:
        for ar, telefone in telefones.items():
            _lead(db, marcas.master_id, ar, int(telefone[-2:]), f"Contabil da Conversa {ar}", telefone)

    def abre(ar, *ligados):
        """O número da conversa nova com o lead da marca `ar`; None = "+ Nova mensagem", sem contato."""
        _ligados(cliente, *ligados)
        pagina = cliente.get("/conversas" + (f"?telefone={telefones[ar]}" if ar else "")).text
        aberto = json.loads(re.search(r'let numeroAtual = ("[^"]*")', pagina)[1])
        if ar:
            assert cliente.get(f"/conversas/api/conversa/{telefones[ar]}").json()["numero"] == aberto
        return aberto

    assert (abre(marcas.ms, *tres), abre(marcas.certy, *tres)) == (um, do_certy)
    assert abre(marcas.ms, dois, do_certy) == dois
    assert abre(marcas.ms, do_certy) == um and abre(marcas.certy, um) == do_certy  # caído: espera, e a tela avisa
    with sessao() as db:  # sem contato, um da MS (fora das marcas é por ela que ele fala) ou da marca em que entrou
        db.get(ConexaoWhatsApp, do_certy).criado_em = agora() - timedelta(minutes=30)  # mesmo com o do Certy antes
    assert (abre(None, *tres), abre(None, do_certy)) == (um, um)
    with sessao() as db:
        outro = conexoes.adicionar(db, db.get(Usuario, marcas.master_id), "Outro do Certy", marcas.certy).id
    with _dentro(cliente, marcas.certy):
        assert (abre(None, *tres), abre(None, um, outro)) == (do_certy, outro)
    _ligados(cliente, um)
    pagina = cliente.get("/conversas").text
    enviada = cliente.post("/conversas/api/enviar", headers={"X-CSRF-Token": csrf_de(pagina)},
                           json={"telefone": telefones[marcas.certy], "texto": "Bom dia"}).json()
    assert enviada["numero"] == do_certy and "desconectado" in enviada["aviso"]
    with sessao() as db:
        db.execute(delete(PonteWhatsApp).where(PonteWhatsApp.conexao == do_certy))
        db.execute(delete(ConexaoWhatsApp).where(ConexaoWhatsApp.id.in_((um, dois))))
    assert abre(marcas.ms, do_certy) == conexoes.PRINCIPAL  # sem outro da MS, o principal, como era
    cliente.post("/api/ponte/troca", headers={"x-token": PONTE}, json={"status": {
        "conectado": True, "tipo": "teste", "estado": "Conectado", "estado_codigo": "conectado"}})
    whatsapp_leads._cache["status"] = None
    situacao = cliente.get("/conversas/api/lista").json()["situacao"]
    assert situacao["conectado"] and situacao["teste"]  # e a tela diz que por ele a mensagem não chega


def test_quem_nao_escolhe_o_numero_da_renovacao_le_o_nome_dele(cliente, marcas, tres):  # noqa: F811
    _ligados(cliente, *tres)
    with sessao() as db:
        gestora = Usuario(nome="Gil Dos Números", email=f"gil.{tres[0]}@exemplo.com.br", perfil="gestor",
                          empresa_nome="MS Certificação Digital", senha_hash=resumir_senha(SENHA))
        db.add(gestora)
        db.flush()
        gil = SimpleNamespace(id=gestora.id, email=gestora.email)
    try:
        assina = {"renov_dono_id": (str(marcas.master_id), "")}
        with _configuracoes(marcas.ms, renov_conexao=(tres[1], ""), **assina):
            assert "Número dos disparos: Zap 2" in _logar(gil).get("/renovacao").text  # e não o id ("u1-6c2715e9")
        with _configuracoes(marcas.ms, renov_conexao=("u999", ""), **assina):  # removido: sai pelo automático, o 1º dele
            assert "Número dos disparos: Zap 1" in _logar(gil).get("/renovacao").text
    finally:
        with sessao() as db:
            db.get(Usuario, gil.id).ativo = False


def test_quanto_cabe_por_dia_so_conta_o_numero_que_alguem_usa(cliente, marcas, tres):  # noqa: F811
    um, dois, do_certy = tres
    _ligados(cliente, *tres, marcas.numero)

    def contam(db, ar):
        return {n["id"] for n in capacidade.da_marca(db, ar)["numeros"] if n["conta"]}

    with sessao() as db:
        assert contam(db, marcas.certy) == {marcas.numero}  # o que ele adicionou lá, ninguém usa ainda
        numeros = {n["id"]: n for n in capacidade.da_marca(db, marcas.certy)["numeros"]}
        assert numeros[do_certy]["situacao"].startswith("ninguém dispara por ele ainda")
        camp = db.get(Campanha, _toque(db, marcas, marcas.certy, 87).campanha_id)
        assert contam(db, marcas.certy) == {marcas.numero, do_certy}  # a campanha dele na marca sai por ele
        consultas = []
        event.listen(db.get_bind(), "before_cursor_execute", contar := lambda *a: consultas.append(a[2]))
        try:
            contam(db, marcas.certy)
            com_uma = len(consultas)
            mais = [Campanha(nome=f"Outra {n}", usuario_id=marcas.master_id, tenant_id=marcas.certy, status="ativa",
                             canais="whatsapp") for n in range(20)]
            db.add_all(mais)
            db.flush()
            consultas.clear()
            contam(db, marcas.certy)
            assert len(consultas) <= com_uma + 1  # a tela Campanhas não fica mais lenta a cada campanha
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", contar)
        for outra in mais:
            db.delete(outra)
        for n, escolhido in ((94, None), (95, dois)):  # a mesma pessoa, por dois números
            _toque(db, marcas, marcas.ms, n, conexao_id=escolhido)
        assert capacidade._numeros_das_campanhas(db, marcas.ms) >= {um, dois}
        camp.usuario_id = marcas.certy_admin.id
        assert contam(db, marcas.certy) == {marcas.numero}
        camp.conexao_id = do_certy  # e a que o escolheu, se quem dispara pode usar
        assert contam(db, marcas.certy) == {marcas.numero}
        db.get(ConexaoWhatsApp, do_certy).compartilhada_com = json.dumps([marcas.certy_admin.id])
        assert contam(db, marcas.certy) == {marcas.numero, do_certy}
        camp.status = "concluida"  # a que acabou, não
        assert contam(db, marcas.certy) == {marcas.numero}
        camp.status, camp.tenant_id, camp.usuario_id = "ativa", marcas.ms, marcas.master_id  # nem a dele em outra marca
        assert contam(db, marcas.certy) == {marcas.numero}
        camp.tenant_id, camp.usuario_id, camp.canais = marcas.certy, marcas.certy_admin.id, "email"  # nem a de e-mail
        assert contam(db, marcas.certy) == {marcas.numero}
        camp.canais, camp.envio_oficial = "whatsapp,email", True
        assert contam(db, marcas.certy) == {marcas.numero}
        camp.usuario_id, camp.envio_oficial, camp.conexao_id = marcas.master_id, False, "u1-removido"
        assert contam(db, marcas.certy) == {marcas.numero, do_certy}  # o escolhido foi removido: sai pelo automático
        db.rollback()


def test_as_vagas_da_campanha_que_escolheu_um_numero_removido(cliente, marcas, tres):  # noqa: F811
    """Contam no número por onde ela passa a sair, e não no que saiu do sistema."""
    um, dois, do_certy = tres
    _ligados(cliente, *tres)
    with sessao() as db:
        t = _toque(db, marcas, marcas.ms, 89, conexao_id=dois)
        assert vagas.Numeros(db).do_toque(dois, marcas.master_id, None, marcas.ms) == dois
        assert vagas.Numeros(db).do_toque(do_certy, marcas.master_id, None, marcas.ms) == um  # o de outra marca, não
        db.delete(db.get(ConexaoWhatsApp, dois))
        db.flush()
        assert vagas.Numeros(db).do_toque(dois, marcas.master_id, None, marcas.ms) == um
        assert conexoes.do_envio(db, t.lead, None, t) == um
        db.rollback()


def test_o_numero_so_e_compartilhado_com_quem_e_da_marca_dele(cliente, marcas, tres):  # noqa: F811
    """Fora das marcas a lista trazia a equipe de todas: quem é de outra não veria as conversas nem enviaria por ele."""
    _, _, do_certy = tres
    cartao = cliente.get("/whatsapp").text.split(f'data-numero="{do_certy}"')[1].split("</details>")[0]
    pessoas = {int(i) for i in re.findall(r'name="usuarios" value="(\d+)"', cartao)}
    assert marcas.certy_vendedor.id in pessoas and marcas.ms_vendedora.id not in pessoas

    def compartilhar(*ids):
        volta = cliente.post("/whatsapp/compartilhar", data={"csrf": csrf_de(cliente.get("/whatsapp").text),
                                                             "numero": do_certy, "usuarios": ids}).text
        with sessao() as db:
            return conexoes.compartilhada_com(db.get(ConexaoWhatsApp, do_certy)), "Compartilhamento salvo" in volta

    assert compartilhar(marcas.ms_vendedora.id) == ([], False)
    assert compartilhar(marcas.ms_vendedora.id, marcas.certy_vendedor.id) == ([marcas.certy_vendedor.id], True)
    do_outro = cliente.get("/whatsapp").text.split(f'data-numero="{marcas.numero}"')[1].split("</details>")[0]
    assert f'name="usuarios" value="{marcas.master_id}"' in do_outro  # com ele, o de qualquer marca


# ---------------------------------------------------------------- remover
def test_numero_removido_nao_volta_em_outro(cliente, marcas, tres):  # noqa: F811
    um, dois, do_certy = tres
    _ligados(cliente, *tres)
    with sessao() as db:
        ultimo = db.execute(select(func.max(MensagemWhatsApp.id_wl))).scalar() or 0
        db.add(MensagemWhatsApp(id_wl=ultimo + 1, conexao=um, telefone=TELEFONE, direcao="entrada", texto="Quero saber",
                                nome="Contato do número removido", criado_em=agora()))
    try:
        assert "Remover o número: pedido enviado" in _comando(cliente, acao="remover", numero=um)
        assert "Número adicionado" in _adicionar(cliente, "Outro no lugar", marcas.ms)
        dele = _dele(marcas)
        assert set(dele) == {"Zap 2", "Zap Certy", "Outro no lugar"} and dele["Outro no lugar"][0] not in tres
        conversa = cliente.get(f"/conversas/api/conversa/{TELEFONE}").json()  # a dele continua lá, só para ler
        assert conversa["numero"] == um and conversa["removido"] is True
        assert conversa["nomes_removidos"] == {um: "WhatsApp de Maria Admin (removido)"}
        assert [m["texto"] for m in conversa["mensagens"]] == ["Quero saber"]
        assert conversa["responder_pelo"] == dois  # agora o primeiro dele
        pagina = cliente.get(f"/conversas?telefone={TELEFONE}&numero={um}").text  # a mensagem nova sai por ele também
        assert f'let numeroAtual = "{um}"' in pagina and f'NUMERO_EM_USO = "{dois}"' in pagina
        assert um not in re.search(r"const MEUS_NUMEROS = (\[.*?\])", pagina)[1]
        _comando(cliente, acao="remover", numero=do_certy)  # a do Certy se responde por outro do Certy, e não pela MS
        _adicionar(cliente, "Outro do Certy", marcas.certy)
        with sessao() as db:
            db.execute(update(MensagemWhatsApp).where(MensagemWhatsApp.telefone == TELEFONE)
                       .values(conexao=do_certy, tenant_id=marcas.certy))
        conversa = cliente.get(f"/conversas/api/conversa/{TELEFONE}").json()
        assert conversa["numero"] == do_certy and conversa["responder_pelo"] == _dele(marcas)["Outro do Certy"][0]
        with sessao() as db:  # o histórico é do dono e de quem administra a marca
            assert conexoes.pode_ver_removido(db.get(Usuario, marcas.master_id), um)
            assert not conexoes.pode_ver_removido(db.get(Usuario, marcas.ms_vendedora.id), um)
            saiu = Mensagem(canal="whatsapp", conexao=um, criado_em=agora())  # Oportunidades: sem o código dele
            assert sdr.origem_do_contato(db, Lead(empresa="Contabil"), saiu, None)["saiu_por"] == "um número removido"
        with sessao() as db:  # quem é de outra marca não vê o nome, mas ele não foi removido
            isolamento.ligar(db, db.get(Usuario, marcas.certy_admin.id))
            saiu = Mensagem(canal="whatsapp", conexao=dois, criado_em=agora())
            de_onde = sdr.origem_do_contato(db, Lead(empresa="Contabil"), saiu, None)["saiu_por"]
            db.rollback()
        assert de_onde == "um número de outra marca"
    finally:
        with sessao() as db:
            db.execute(delete(MensagemWhatsApp).where(MensagemWhatsApp.telefone == TELEFONE))


@pytest.mark.parametrize("numero, dono", [("u7", 7), ("u12-0a1b2c3d", 12), ("principal", None), ("", None),
                                          (None, None), ("u7-", None), ("u7-xyz", None), ("ux", None)])
def test_o_id_do_numero_diz_de_quem_ele_e(numero, dono):
    assert conexoes.dono_do_id(numero) == dono
