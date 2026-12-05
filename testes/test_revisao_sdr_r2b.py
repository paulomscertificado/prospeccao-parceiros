"""Revisão de 05/12/2026, 2ª rodada, passo sdr-r2b (rotas, telas e ponte com o WhatsApp Leads). Dados inventados.

- "Enviar agora" da Minha fila, as ações da campanha (conferir e-mails, testar, disparar, corrigir e-mail) e o webhook
  da Meta (a resposta entra na IA SDR) rodam fora do laço de eventos: não param as outras telas enquanto esperam a
  internet.
- Ponte: a mensagem "retirada" pelo computador do WhatsApp Leads sem confirmação depois de 3 horas volta a "aguardando"
  e vai de novo na troca seguinte (o WhatsApp Leads não põe o mesmo envio duas vezes na fila); com mais de 6 dias vira
  erro; a retirada antes desta versão (sem a hora da retirada) fica como está. O pedido da tela WhatsApp não volta
  (seria feito de novo lá): vira erro com aviso.
- Webhook da Meta: a conta sem chave secreta própria aceita a chave geral para os números dela; a conta com chave, só
  a dela; a chave de uma conta nunca libera o número de outra; o número sem conta, só a geral.
- Ficha do lead: "Copiar resposta" só para quem pode mexer no lead.
- Importar vencimentos: o certificado que já estava na Renovação é contado à parte, com aviso de onde ele está.
"""

import asyncio
import hashlib
import hmac
import json
from base64 import b64decode, b64encode
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner
from sqlalchemy import delete, select

from app import campanhas, config, renovacao, whatsapp_oficial
from app.banco import agora, sessao
from app.leads_servico import limpar_campos
from app.main import app
from app.modelos import (Campanha, Certificado, Cliente, ComandoWhatsApp, ContaWhatsAppOficial, Lead, Mensagem,
                         MensagemOficial, PonteWhatsApp, Tarefa, Usuario)
from app.rotas import api as rotas_api
from app.seguranca import criptografar, limite_api, limite_pedidos, limite_pessoa, resumir_senha
from conftest import csrf_de

TOKEN_PONTE = "token-da-ponte-r2b"
CAB_PONTE = {"x-token": TOKEN_PONTE}
SENHA = "senhaRevisaoR2b"


def _zerar_limites():
    for limite in (limite_api, limite_pedidos, limite_pessoa):
        for chave in list(limite._eventos):
            limite.zerar(chave)


def _fora_do_laco() -> bool:
    """Roda numa thread de trabalho, fora do laço de eventos que atende as telas."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return True
    return False


def _admin(db) -> Usuario:
    return db.execute(select(Usuario).where(Usuario.email == "admin@teste.com.br")).scalars().first()


# ---------------------------------------------------------------- sdr-renovacao-7: rotas que falam com a internet

def test_enviar_agora_da_fila_roda_fora_do_laco(cliente, monkeypatch):
    onde = {}

    def enviar(db, t, usuario, canal=""):
        onde["enviar_toque_agora"] = _fora_do_laco()
        return "motivo de mentira do teste"

    monkeypatch.setattr(campanhas, "enviar_toque_agora", enviar)
    with sessao() as db:
        admin = _admin(db)
        lead = Lead(empresa="Escritorio Fila R2b Ltda", email="fila.r2b@exemplo.com.br", vendedor_id=admin.id)
        db.add(lead)
        db.flush()
        camp = Campanha(nome="Campanha fila R2b", status="ativa", aprovado_em=agora(), usuario_id=admin.id)
        db.add(camp)
        db.flush()
        t = Tarefa(lead_id=lead.id, campanha_id=camp.id, canal="email", status="pendente", tipo="prospeccao",
                   data=date.today() + timedelta(days=2), hora="14:13", acao="email", mensagem="Oi", assunto="Oi")
        db.add(t)
        db.commit()
        tid, cid = t.id, camp.id
    try:
        r = cliente.post(f"/fila/enviar/{tid}", data={"csrf": csrf_de(cliente.get("/fila").text)})
        assert "Não saiu: motivo de mentira do teste" in r.text
        assert onde == {"enviar_toque_agora": True}
    finally:
        with sessao() as db:
            db.get(Campanha, cid).status = "cancelada"
            db.get(Tarefa, tid).status = "cancelada"


def test_acoes_da_campanha_rodam_fora_do_laco(cliente, csrf, monkeypatch):
    onde = {}

    def conferir(db, camp, maximo=400):
        onde["conferir_emails"] = _fora_do_laco()
        return {"conferidos": 3, "invalidos": 0, "toques_cancelados": 0}

    monkeypatch.setattr(campanhas, "conferir_emails", conferir)
    with sessao() as db:
        camp = Campanha(nome="Campanha conferir R2b", status="ativa", aprovado_em=agora(), usuario_id=_admin(db).id)
        db.add(camp)
        db.commit()
        cid = camp.id
    try:
        r = cliente.post(f"/campanhas/{cid}/conferir-emails", data={"csrf": csrf})
        assert "Conferi 3 e-mails: nenhum com domínio inexistente" in r.text
        assert onde == {"conferir_emails": True}
        # a campanha que não existe continua dando 404 (o erro vem de dentro da thread)
        assert cliente.post("/campanhas/999999/conferir-emails", data={"csrf": csrf}).status_code == 404
    finally:
        with sessao() as db:
            db.get(Campanha, cid).status = "cancelada"


def test_webhook_da_meta_roda_fora_do_laco(cliente, monkeypatch):
    _zerar_limites()
    onde = {}
    original = whatsapp_oficial.contas_do_webhook

    def contas(*a, **k):
        onde["contas_do_webhook"] = _fora_do_laco()
        return original(*a, **k)

    monkeypatch.setattr(whatsapp_oficial, "contas_do_webhook", contas)
    monkeypatch.setattr(config, "WHATSAPP_APP_SECRET", "")
    r = cliente.post("/api/webhooks/whatsapp", content=b'{"entry": []}',
                     headers={"x-hub-signature-256": "sha256=errada", "content-type": "application/json"})
    assert r.status_code == 403 and onde == {"contas_do_webhook": True}


# ---------------------------------------------------------------- whatsapp-leads-2: retirada sem confirmação

@pytest.fixture()
def ponte(monkeypatch):
    """A ponte ligada e só os itens deste teste esperando: os "aguardando" que outros testes deixaram no banco ficam de
    lado (a troca leva no máximo 50 mensagens e 10 pedidos) e voltam no fim."""
    monkeypatch.setattr(config, "WHATSAPP_PONTE", True)
    monkeypatch.setattr(config, "WHATSAPP_PONTE_TOKEN", TOKEN_PONTE)
    with sessao() as db:
        msgs = [i.id for i in db.execute(select(PonteWhatsApp).where(PonteWhatsApp.status == "aguardando")).scalars()]
        cmds = [c.id for c in db.execute(select(ComandoWhatsApp).where(ComandoWhatsApp.status == "aguardando")).scalars()]
        for i in msgs:
            db.get(PonteWhatsApp, i).status = "parado-r2b"
        for c in cmds:
            db.get(ComandoWhatsApp, c).status = "parado-r2b"
    yield
    with sessao() as db:
        for i in msgs:
            db.get(PonteWhatsApp, i).status = "aguardando"
        for c in cmds:
            db.get(ComandoWhatsApp, c).status = "aguardando"


def _troca(cliente) -> dict:
    r = cliente.post("/api/ponte/troca", headers=CAB_PONTE, json={"status": {}})
    assert r.status_code == 200
    return r.json()


def test_mensagem_retirada_sem_confirmacao_volta_na_troca_seguinte(cliente, ponte):
    with sessao() as db:
        lead = Lead(empresa="Escritorio Ponte R2b Ltda", whatsapp="(81) 99472-0001")
        limpar_campos(lead)
        db.add(lead)
        db.flush()
        itens = {
            "perdida": PonteWhatsApp(telefone="5581994720001", texto="Olá! A resposta da troca se perdeu.",
                                     status="retirada", retirada_em=agora() - timedelta(hours=3, minutes=5)),
            "recente": PonteWhatsApp(telefone="5581994720002", texto="Olá! Ainda no lote do computador.",
                                     status="retirada", retirada_em=agora() - timedelta(minutes=50)),
            "antiga": PonteWhatsApp(telefone="5581994720003", texto="Olá! Retirada pela versão de antes.",
                                    status="retirada", retirada_em=None),
            "semana": PonteWhatsApp(telefone="5581994720004", texto="Olá! Retirada há uma semana.",
                                    status="retirada", retirada_em=agora() - timedelta(days=7)),
            "nova": PonteWhatsApp(telefone="5581994720005", texto="Olá! Mensagem nova.", status="aguardando"),
        }
        db.add_all(itens.values())
        db.flush()
        registro = Mensagem(lead_id=lead.id, canal="whatsapp", corpo="Olá! Retirada há uma semana.",
                            status="na_fila", modo="whatsapp-leads", id_externo=f"p{itens['semana'].id}")
        db.add(registro)
        db.commit()
        ids = {nome: i.id for nome, i in itens.items()}
        registro_id, lead_id = registro.id, lead.id
    try:
        levados = {e["id"] for e in _troca(cliente)["envios"]}
        assert levados == {ids["perdida"], ids["nova"]}  # a perdida vai de novo, junto com a nova
        with sessao() as db:
            perdida = db.get(PonteWhatsApp, ids["perdida"])
            assert perdida.status == "retirada" and agora() - perdida.retirada_em < timedelta(minutes=1)
            assert db.get(PonteWhatsApp, ids["nova"]).retirada_em is not None  # a hora da retirada fica gravada
            assert db.get(PonteWhatsApp, ids["recente"]).status == "retirada"  # ainda no tempo normal
            antiga = db.get(PonteWhatsApp, ids["antiga"])
            assert antiga.status == "retirada" and antiga.retirada_em is None  # de antes desta versão: não mexe
            semana = db.get(PonteWhatsApp, ids["semana"])
            assert semana.status == "erro" and semana.erro == rotas_api.SEM_CONFIRMACAO
            assert db.get(Mensagem, registro_id).status == "falhou"
        # a confirmação chega: o item fica "na fila" e não volta mais
        r = cliente.post("/api/ponte/retorno", headers=CAB_PONTE,
                         json={"confirmados": [{"id": ids["perdida"], "id_wl": 9720001}]})
        assert r.status_code == 200
        assert _troca(cliente)["envios"] == []
        with sessao() as db:
            assert db.get(PonteWhatsApp, ids["perdida"]).status == "na_fila"
    finally:
        with sessao() as db:
            db.execute(delete(PonteWhatsApp).where(PonteWhatsApp.id.in_(list(ids.values()))))
            db.execute(delete(Mensagem).where(Mensagem.id == registro_id))
            db.execute(delete(Lead).where(Lead.id == lead_id))


def test_pedido_retirado_sem_resposta_vira_erro_e_nao_volta(cliente, ponte):
    with sessao() as db:
        pedidos = {
            "perdido": ComandoWhatsApp(acao="pausar", dados='{"conexao": "principal"}', status="retirado",
                                       retirada_em=agora() - timedelta(hours=3, minutes=5)),
            "recente": ComandoWhatsApp(acao="pausar", dados='{"conexao": "principal"}', status="retirado",
                                       retirada_em=agora() - timedelta(minutes=50)),
            "antigo": ComandoWhatsApp(acao="pausar", dados='{"conexao": "principal"}', status="retirado",
                                      retirada_em=None),
            "novo": ComandoWhatsApp(acao="pausar", dados='{"conexao": "principal"}', status="aguardando"),
        }
        db.add_all(pedidos.values())
        db.commit()
        ids = {nome: c.id for nome, c in pedidos.items()}
    try:
        levados = {c["id"] for c in _troca(cliente)["comandos"]}
        assert levados == {ids["novo"]}  # o perdido NÃO vai de novo (lá seria feito duas vezes)
        with sessao() as db:
            perdido = db.get(ComandoWhatsApp, ids["perdido"])
            assert perdido.status == "erro" and perdido.erro == rotas_api.PEDIDO_SEM_RESPOSTA
            assert db.get(ComandoWhatsApp, ids["recente"]).status == "retirado"
            assert db.get(ComandoWhatsApp, ids["antigo"]).status == "retirado"
            assert db.get(ComandoWhatsApp, ids["novo"]).retirada_em is not None
    finally:
        with sessao() as db:
            db.execute(delete(ComandoWhatsApp).where(ComandoWhatsApp.id.in_(list(ids.values()))))


# ---------------------------------------------------------------- sdr-seguranca-1: chaves do webhook por conta

NUM_COM_CHAVE = "5550009720001"
NUM_SEM_CHAVE = "5550009720002"
NUM_OUTRA = "5550009720003"
NUM_SEM_CONTA = "5550009729999"
CHAVE_DA_CONTA = "segredo-da-conta-com-chave-r2b"
CHAVE_DA_OUTRA = "segredo-da-outra-conta-r2b"
CHAVE_GERAL = "segredo-geral-da-plataforma-r2b"


def _assinado(cliente, dados: dict, segredo: str):
    corpo = json.dumps(dados).encode()
    assinatura = "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return cliente.post("/api/webhooks/whatsapp", content=corpo,
                        headers={"x-hub-signature-256": assinatura, "content-type": "application/json"})


def _evento(*numeros_e_wamids: tuple[str, str]) -> dict:
    return {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": numero}, "messages": [
        {"from": "5581994720099", "id": wamid, "type": "text", "text": {"body": "Bom dia"}}]}}]}
        for numero, wamid in numeros_e_wamids]}


def _chegaram() -> set[str]:
    with sessao() as db:
        return set(db.execute(select(MensagemOficial.wamid).where(MensagemOficial.wamid.like("wamid.R2B-%"))
                              .execution_options(sem_filtro_de_ar=True)).scalars())


def test_chave_geral_vale_para_conta_sem_chave_propria(cliente, monkeypatch):
    _zerar_limites()
    monkeypatch.setattr(config, "WHATSAPP_APP_SECRET", CHAVE_GERAL)
    with sessao() as db:
        contas = [
            ContaWhatsAppOficial(phone_number_id=NUM_COM_CHAVE, waba_id="5550009720100", token_cripto=criptografar("t"),
                                 segredo_cripto=criptografar(CHAVE_DA_CONTA), verificacao="verificacao-r2b-com"),
            ContaWhatsAppOficial(phone_number_id=NUM_SEM_CHAVE, waba_id="5550009720200", token_cripto=criptografar("t"),
                                 segredo_cripto="", verificacao="verificacao-r2b-sem"),
            ContaWhatsAppOficial(phone_number_id=NUM_OUTRA, waba_id="5550009720300", token_cripto=criptografar("t"),
                                 segredo_cripto=criptografar(CHAVE_DA_OUTRA), verificacao="verificacao-r2b-outra"),
        ]
        db.add_all(contas)
        db.commit()
        ids = [c.id for c in contas]
    try:
        # conta com chave: só a dela
        assert _assinado(cliente, _evento((NUM_COM_CHAVE, "wamid.R2B-COM-GERAL")), CHAVE_GERAL).status_code == 200
        assert _assinado(cliente, _evento((NUM_COM_CHAVE, "wamid.R2B-COM-OUTRA")), CHAVE_DA_OUTRA).status_code == 403
        assert _assinado(cliente, _evento((NUM_COM_CHAVE, "wamid.R2B-COM")), CHAVE_DA_CONTA).status_code == 200
        assert _chegaram() == {"wamid.R2B-COM"}
        # conta sem chave própria: a geral vale (antes desta correção o número dela parava de receber)
        assert _assinado(cliente, _evento((NUM_SEM_CHAVE, "wamid.R2B-SEM-OUTRA")), CHAVE_DA_CONTA).status_code == 403
        assert _assinado(cliente, _evento((NUM_SEM_CHAVE, "wamid.R2B-SEM")), CHAVE_GERAL).status_code == 200
        assert _chegaram() == {"wamid.R2B-COM", "wamid.R2B-SEM"}
        # no mesmo corpo, a chave de uma conta libera só o número dela
        misto = _evento((NUM_OUTRA, "wamid.R2B-MISTO-OUTRA"), (NUM_SEM_CHAVE, "wamid.R2B-MISTO-SEM"))
        assert _assinado(cliente, misto, CHAVE_DA_OUTRA).status_code == 200
        assert _chegaram() == {"wamid.R2B-COM", "wamid.R2B-SEM", "wamid.R2B-MISTO-OUTRA"}
        # número sem conta (forma antiga): só a geral
        sem_conta = _evento((NUM_SEM_CONTA, "wamid.R2B-SEM-CONTA"))
        assert _assinado(cliente, sem_conta, CHAVE_DA_CONTA).status_code == 403
        assert _assinado(cliente, sem_conta, CHAVE_GERAL).status_code == 200
    finally:
        with sessao() as db:
            db.execute(delete(MensagemOficial).where(MensagemOficial.wamid.like("wamid.R2B-%"))
                       .execution_options(sem_filtro_de_ar=True))
            db.execute(delete(ContaWhatsAppOficial).where(ContaWhatsAppOficial.id.in_(ids))
                       .execution_options(sem_filtro_de_ar=True))


# ---------------------------------------------------------------- sdr-telas-1: "Copiar resposta" na ficha do lead

def _com_analise_na_sessao(c: TestClient) -> None:
    """Põe na sessão a análise que a tela mostra depois de registrar uma resposta (rotas/leads.py e rotas/agenda.py)."""
    assinador = TimestampSigner(str(config.SECRET_KEY))
    sessao_atual = json.loads(b64decode(assinador.unsign(c.cookies.get("ms_sessao").encode())))
    sessao_atual["analise_resposta"] = {
        "fonte": "regras", "classe": "Pediu informações", "interesse": "médio", "resumo": "Quer saber mais.",
        "objecoes": [], "proximo_passo": "Responder", "resposta_sugerida": "Olá! Posso te explicar como funciona."}
    novo = assinador.sign(b64encode(json.dumps(sessao_atual).encode())).decode()
    c.cookies.clear()
    c.cookies.set("ms_sessao", novo)


def _entrar(email: str) -> TestClient:
    _zerar_limites()
    c = TestClient(app)
    c.post("/login", data={"csrf": csrf_de(c.get("/login").text), "email": email, "senha": SENHA})
    assert c.get("/minha-conta").url.path == "/minha-conta", f"não entrou como {email}"
    return c


def test_copiar_resposta_so_para_quem_pode_mexer_no_lead(cliente):
    with sessao() as db:
        pessoas = {}
        for perfil, email in (("funcionario", "funcionaria.r2b@exemplo.com.br"),
                              ("vendedor", "vendedor.r2b@exemplo.com.br")):
            u = Usuario(nome=f"Pessoa {perfil} R2b", email=email, perfil=perfil, senha_hash=resumir_senha(SENHA))
            db.add(u)
            db.flush()
            pessoas[perfil] = u.id
        lead = Lead(empresa="Escritorio Copiar R2b Ltda", vendedor_id=pessoas["vendedor"], origem="Teste")
        db.add(lead)
        db.commit()
        lead_id = lead.id
    try:
        so_ve = _entrar("funcionaria.r2b@exemplo.com.br")
        _com_analise_na_sessao(so_ve)
        ficha = so_ve.get(f"/leads/{lead_id}").text
        assert "Você pode ver este lead, mas não mexer nele" in ficha
        assert "Análise da resposta" in ficha and "Copiar resposta" not in ficha
        dono = _entrar("vendedor.r2b@exemplo.com.br")
        _com_analise_na_sessao(dono)
        ficha = dono.get(f"/leads/{lead_id}").text
        assert "Análise da resposta" in ficha and "Copiar resposta" in ficha
    finally:
        with sessao() as db:
            db.execute(delete(Lead).where(Lead.id == lead_id))
            for u in db.execute(select(Usuario).where(Usuario.id.in_(list(pessoas.values())))).scalars():
                u.ativo = False


# ---------------------------------------------------------------- sdr-telas-10: aviso da importação de vencimentos

def test_importar_vencimentos_avisa_os_que_ja_estavam_na_renovacao(cliente, csrf):
    vence = date.today() + timedelta(days=210)  # longe dos alertas: sem tarefa
    with sessao() as db:
        db.add_all([Certificado(cliente_nome="Cliente Renovacao R2b", cnpj="111.444.777-35", tipo="e-CPF A1",
                                data_vencimento=vence, status="Ativo", origem=renovacao.ORIGEM),
                    Certificado(cliente_nome="Cliente Vendas R2b", cnpj="222.555.888-46", tipo="e-CPF A1",
                                data_vencimento=vence, status="Ativo")])
    planilha = ("cliente;cpf/cnpj;vencimento\n"
                f"Cliente Renovacao R2b;111.444.777-35;{vence:%d/%m/%Y}\n"
                f"Cliente Vendas R2b;222.555.888-46;{vence:%d/%m/%Y}\n"
                f"Cliente Novo R2b;333.666.999-57;{vence:%d/%m/%Y}\n").encode("utf-8")
    try:
        r = cliente.post("/vencimentos/importar", data={"csrf": csrf},
                         files={"arquivo": ("vencimentos.csv", planilha, "text/csv")})
        assert ("1 certificados importados, 1 já existiam. 1 já estavam na Renovação e não entraram: eles aparecem "
                "na tela Renovação, não aqui.") in r.text
        with sessao() as db:  # a regra de repetidos é a mesma: o da Renovação não entrou de novo
            assert len(db.execute(select(Certificado.id).where(Certificado.cnpj == "111.444.777-35")).all()) == 1
    finally:
        with sessao() as db:
            nomes = ["Cliente Renovacao R2b", "Cliente Vendas R2b", "Cliente Novo R2b"]
            db.execute(delete(Certificado).where(Certificado.cliente_nome.in_(nomes)))
            db.execute(delete(Cliente).where(Cliente.nome.in_(nomes)))
