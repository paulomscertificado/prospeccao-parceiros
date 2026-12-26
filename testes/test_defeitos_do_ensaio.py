"""Seis defeitos antigos achados nos ensaios de 23 e 24/12/2026 com uma cópia do banco e corrigidos em 25/12/2026. Cada teste
daqui falha na versão de antes. No fim, os mesmos defeitos em outros lugares do sistema. A Meta, o WhatsApp Leads e a caixa de
e-mail são imitados: nada sai de verdade."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from weakref import WeakKeyDictionary

import anyio
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, inspect, select
from sqlalchemy.engine import Engine

from app import banco, campanhas, conexoes, config, rotinas, sdr
from app.banco import agora, gravar_config, ler_config, ler_config_int, sessao
from app.integracoes import email_imap, email_smtp
from app.leads_servico import limpar_campos
from app.main import app
from app.modelos import (ArquivoEnvio, Campanha, Categoria, Cliente, Historico, Lead, LogAuditoria, Mensagem, MensagemOficial,
                         MensagemWhatsApp, Notificacao, Oportunidade, PonteWhatsApp, Tarefa, Usuario)
from app.seguranca import resumir_senha
from conftest import csrf_de
from test_muitas_telas import pedidas  # noqa: F401  (as conexões pedidas enquanto o teste roda)
from test_revisao_sdr_a1 import CaixaFalsa, _email_bruto, _novo_lead as _lead_do_email, caixa_principal  # noqa: F401
from test_whatsapp_oficial_renovacao import _assinado, _aviso, _botao, _conta, _texto

SENHA = "senhaEnsaio123"
TOKEN_PONTE = "token-da-ponte-teste"
CAB_PONTE = {"x-token": TOKEN_PONTE}


def _ponte_ligada(monkeypatch):
    """A ponte com o WhatsApp Leads ligada, sem resposta automática saindo."""
    monkeypatch.setattr(config, "WHATSAPP_PONTE", True)
    monkeypatch.setattr(config, "WHATSAPP_PONTE_TOKEN", TOKEN_PONTE)
    monkeypatch.setattr(rotinas, "responder_automaticamente", lambda *a, **k: None)


def _pessoa(email: str, nome: str) -> tuple[int, str]:
    """Uma pessoa da equipe com o próprio número de WhatsApp conectado. Devolve (id dela, número)."""
    with sessao() as db:
        u = db.execute(select(Usuario).where(Usuario.email == email)).scalars().first()
        if u is None:
            u = Usuario(nome=nome, email=email, perfil="funcionario", senha_hash=resumir_senha(SENHA))
            db.add(u)
            db.flush()
        conexoes.minha(db, u, criar=True)
        return u.id, f"u{u.id}"


def _entrar(email: str) -> tuple[TestClient, dict]:
    c = TestClient(app)
    c.post("/login", data={"csrf": csrf_de(c.get("/login").text), "email": email, "senha": SENHA})
    return c, {"x-csrf-token": csrf_de(c.get("/conversas").text)}


def _numero_conectado(cliente, numero: str) -> None:
    cliente.post("/api/ponte/troca", headers=CAB_PONTE, json={"status": {
        "conectado": True, "conexoes": {numero: {"conectado": True, "estado_codigo": "conectado"}}}})


def _lead(db, empresa: str, whatsapp: str) -> Lead:
    admin = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
    lead = Lead(empresa=empresa, whatsapp=whatsapp, vendedor_id=admin.id)
    limpar_campos(lead)
    db.add(lead)
    db.flush()
    return lead


# ---------------------------------------------------------------- 1. o caractere nulo na mensagem de WhatsApp

def test_mensagem_com_o_caractere_nulo_nao_para_a_copia_das_conversas(cliente, monkeypatch):
    """O caractere nulo no texto, no nome e no erro das mensagens de um lote com as de outros números: a cópia guarda todas,
    sem ele, e segue adiante. Antes o banco recusava o texto, o lote inteiro voltava a cada troca e a tela Conversas ficava
    parada para todos os números, sem aviso."""
    _ponte_ligada(monkeypatch)
    base = 976_000_100
    lote = [{"id": base + 1, "telefone": "5581994760001", "conexao": "principal", "direcao": "entrada", "texto": "Bom dia",
             "nome": "Primeira", "status": "recebida", "criado_em": "2026-12-23 10:00:00"},
            {"id": base + 2, "telefone": "5581994760002", "conexao": "u976", "direcao": "entrada",
             "texto": "Quero\x00 saber mais", "nome": "Conta\x00dor", "status": "recebida", "criado_em": "2026-12-23 10:01:00"},
            {"id": base + 3, "telefone": "5581994760003", "conexao": "u977", "direcao": "saida", "texto": "Tudo certo",
             "nome": "Terceira", "status": "na_fila", "origem": "celular", "criado_em": "2026-12-23 10:02:00"}]
    do_lote = select(MensagemWhatsApp).where(MensagemWhatsApp.id_wl.in_([m["id"] for m in lote])).order_by(MensagemWhatsApp.id_wl)
    with sessao() as db:
        antes = ler_config_int(db, "wl_conv_ultimo_id", 0)
    try:
        r = cliente.post("/api/ponte/retorno", headers=CAB_PONTE, json={"conversas": {
            "mensagens": lote, "status": [{"id": base + 1, "status": "recebida", "erro": "sem\x00 rede"}],
            "ultimo_id": base + 3}})
        assert r.status_code == 200
        with sessao() as db:
            assert ler_config_int(db, "wl_conv_ultimo_id", 0) == base + 3  # a próxima troca segue daqui
            assert [(m.texto, m.nome, m.erro) for m in db.execute(do_lote).scalars()] == [
                ("Bom dia", "Primeira", "sem rede"), ("Quero saber mais", "Contador", ""), ("Tudo certo", "Terceira", "")]
    finally:
        with sessao() as db:
            gravar_config(db, "wl_conv_ultimo_id", str(antes))
            for m in db.execute(do_lote).scalars():
                db.delete(m)


def test_resposta_com_o_caractere_nulo_e_tratada(cliente, monkeypatch):
    """A resposta do lead com o caractere nulo é lida como as outras: o SAIR tira o lead da lista. Antes ela dava erro e não
    entrava na IA SDR, e quem pediu para sair continuava recebendo."""
    _ponte_ligada(monkeypatch)
    with sessao() as db:
        sai, fica = (_lead(db, "CONTABIL SAIR COM NULO LTDA", "(81) 99476-0011").id,
                     _lead(db, "CONTABIL RESPOSTA COM NULO LTDA", "(81) 99476-0012").id)
        base = ler_config_int(db, "wl_ultimo_id", 0)
    r = cliente.post("/api/ponte/retorno", headers=CAB_PONTE, json={"novidades": {
        "recebidas": [{"id": base + 1, "telefone": "5581994760011", "conexao": "principal", "texto": "SAIR\x00"},
                      {"id": base + 2, "telefone": "5581994760012", "conexao": "principal", "texto": "Agora\x00 não posso"}],
        "envios": [], "bloqueados": [], "ultimo_id": base + 2}})
    assert r.status_code == 200 and r.json()["respostas"] == 2
    with sessao() as db:
        assert db.get(Lead, sai).opt_out and not db.get(Lead, fica).opt_out
        assert db.execute(select(Mensagem.corpo).where(Mensagem.lead_id == fica, Mensagem.direcao == "entrada")
                          ).scalars().all() == ["Agora não posso"]
        assert not [d for d in db.execute(select(LogAuditoria.detalhes).where(
            LogAuditoria.acao == "resposta_whatsapp_com_erro")).scalars() if str(base + 1) in d or str(base + 2) in d]


# ---------------------------------------------------------------- 2. a mensagem da tela Conversas que não sai

def _avisos(db, usuario_id: int) -> list[Notificacao]:
    return db.execute(select(Notificacao).where(Notificacao.usuario_id == usuario_id).order_by(Notificacao.id)
                      ).scalars().all()


def test_mensagem_recusada_fica_na_conversa_e_avisa_quem_escreveu(cliente, monkeypatch):
    """O WhatsApp Leads recusou a mensagem e o arquivo que a pessoa mandou pela tela Conversas: os dois continuam na conversa
    e na lista, como "não saiu" e com o motivo, e quem escreveu recebe um aviso de cada. Antes eles sumiam da conversa sem
    aviso nenhum. O computador repete a mesma resposta até dar certo: nada aparece em dobro."""
    _ponte_ligada(monkeypatch)
    pid, numero = _pessoa("rita.recusada@teste.com.br", "Rita Recusada")
    _numero_conectado(cliente, numero)
    rita, cab = _entrar("rita.recusada@teste.com.br")
    texto = "Olá! Segue o que combinamos. " + "Texto comprido que não cabe no aviso. " * 12
    assert rita.post("/conversas/api/enviar", headers=cab, json={
        "telefone": "81994760021", "numero": numero, "texto": texto}).status_code == 200
    assert rita.post("/conversas/api/enviar-arquivo", headers=cab,
                     files={"arquivo": ("Proposta.pdf", b"%PDF-1.4", "application/pdf")},
                     data={"telefone": "81994760021", "numero": numero, "texto": "Segue a proposta"}).status_code == 200
    troca = cliente.post("/api/ponte/troca", headers=CAB_PONTE, json={"status": {}}).json()
    envios = {e["texto"]: e["id"] for e in troca["envios"]}
    recusa = "esse número ainda não foi conectado neste computador (conecte pelo QR code)"
    retorno = {"confirmados": [{"id": envios[texto.strip()], "erro": recusa},
                               {"id": envios["Segue a proposta"], "erro": "o arquivo chegou diferente (tente de novo)"}]}
    for _ in range(2):
        assert cliente.post("/api/ponte/retorno", headers=CAB_PONTE, json=retorno).status_code == 200

    conversa = rita.get(f"/conversas/api/conversa/81994760021?numero={numero}").json()
    assert conversa["enviando"] == []
    assert [(m["texto"], m["direcao"], m["status"], m["erro"], m["pode_apagar"]) for m in conversa["mensagens"]] == [
        (texto.strip(), "saida", "erro", recusa, False),
        ("[documento] Proposta.pdf\nSegue a proposta", "saida", "erro", "o arquivo chegou diferente (tente de novo)", False)]
    lista = rita.get(f"/conversas/api/lista?numero={numero}").json()["conversas"]
    assert [c["ultima"] for c in lista if c["telefone"] == "81994760021"] == ["[documento] Proposta.pdf\nSegue a proposta"]
    with sessao() as db:
        avisos = _avisos(db, pid)
        assert len(avisos) == 2 and all("(81) 99476-0021" in a.texto and "não saiu" in a.texto for a in avisos)
        assert recusa in avisos[0].texto and "o arquivo chegou diferente" in avisos[1].texto
        link = avisos[0].link
    assert rita.get("/novidades").json()["contadores"]["avisos"] == 2  # o "Avisos (2)" do alto da tela
    assert link.replace("&", "&amp;") in rita.get("/notificacoes").text and rita.get(link).status_code == 200


def test_mensagem_sem_confirmacao_fica_na_conversa_e_avisa(cliente, monkeypatch):
    """A mensagem escrita por uma pessoa que passou dos 6 dias sem confirmação do WhatsApp Leads: fica na conversa com o
    motivo e a pessoa é avisada, com o arquivo pelo nome. Se a confirmação ainda chegar, ela sai da conversa, que recebe a
    cópia da que saiu. A de uma campanha continua como era: o registro dela é que diz "falhou", sem aviso nem cópia."""
    _ponte_ligada(monkeypatch)
    pid, numero = _pessoa("saulo.semconfirmacao@teste.com.br", "Saulo Sem Confirmação")
    _numero_conectado(cliente, numero)
    with sessao() as db:
        lead = _lead(db, "CONTABIL CAMPANHA SEM CONFIRMACAO LTDA", "(81) 99476-0032")
        arquivo = ArquivoEnvio(nome="Foto da loja.jpg", tipo="image/jpeg", dados=b"foto", tamanho=4, usuario_id=pid)
        db.add(arquivo)
        db.flush()
        velha = {"conexao": numero, "status": "retirada", "retirada_em": agora() - timedelta(days=7),
                 "criado_em": agora() - timedelta(days=7)}
        da_pessoa = PonteWhatsApp(telefone="5581994760031", texto="", manual=True, usuario_id=pid, arquivo_id=arquivo.id, **velha)
        da_campanha = PonteWhatsApp(telefone="5581994760032", texto="Olá!", usuario_id=pid, **velha)
        db.add_all([da_pessoa, da_campanha])
        db.flush()
        registro = Mensagem(lead_id=lead.id, canal="whatsapp", corpo="Olá!", status="na_fila", modo="whatsapp-leads",
                            id_externo=f"p{da_campanha.id}")
        db.add(registro)
        db.flush()
        registro_id, da_pessoa_id = registro.id, da_pessoa.id
    for _ in range(2):
        assert cliente.post("/api/ponte/troca", headers=CAB_PONTE, json={"status": {}}).status_code == 200
    saulo, _cab = _entrar("saulo.semconfirmacao@teste.com.br")
    mensagens = saulo.get(f"/conversas/api/conversa/81994760031?numero={numero}").json()["mensagens"]
    assert [(m["texto"], m["status"]) for m in mensagens] == [("[imagem] Foto da loja.jpg", "erro")]
    assert "pode ter saído ou não" in mensagens[0]["erro"]
    with sessao() as db:
        avisos = _avisos(db, pid)
        assert len(avisos) == 1 and "pode ter saído ou não" in avisos[0].texto and "não saiu" not in avisos[0].texto
        assert db.get(Mensagem, registro_id).status == "falhou"
        assert not db.execute(select(MensagemWhatsApp.id).where(MensagemWhatsApp.telefone == "81994760032")).all()
    assert cliente.post("/api/ponte/retorno", headers=CAB_PONTE, json={
        "confirmados": [{"id": da_pessoa_id, "id_wl": 99476003}]}).status_code == 200
    assert saulo.get(f"/conversas/api/conversa/81994760031?numero={numero}").json()["mensagens"] == []


# ---------------------------------------------------------------- 3. várias respostas juntas no número oficial da Meta

@pytest.fixture()
def avisos_por_email(monkeypatch):
    """O aviso por e-mail ligado, como no servidor (a conta de envio é relida do banco a cada e-mail). Devolve os que
    saíram, sem mandar nada de verdade."""
    enviados = []

    class SMTPFalso:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            pass

        def login(self, usuario, senha):
            pass

        def send_message(self, msg):
            enviados.append(msg["Subject"])

    monkeypatch.setattr(email_smtp.smtplib, "SMTP", SMTPFalso)
    monkeypatch.setattr(config, "NA_NUVEM", True)
    monkeypatch.setattr(banco, "_banco_pronto", True)
    for campo, valor in {"SMTP_HOST": "smtp.exemplo.com.br", "SMTP_PORTA": 587, "SMTP_SENHA": "senha-de-teste",
                         "SMTP_USUARIO": "", "SMTP_REMETENTE": f"avisos@{config.EMAIL_DOMINIO}"}.items():
        monkeypatch.setattr(config, campo, valor)
    with sessao() as db:
        antes = ler_config(db, "notificar_por_email")
        gravar_config(db, "notificar_por_email", "1")
    yield enviados
    with sessao() as db:
        gravar_config(db, "notificar_por_email", antes)


def test_varias_respostas_juntas_no_numero_oficial(cliente, monkeypatch, avisos_por_email):
    """12 clientes respondem no mesmo instante e o sistema avisa a equipe por e-mail. Cada resposta segurava uma das 8
    conexões do sistema e pedia outra para mandar o aviso: com 8 juntas, todas esperavam por uma que ninguém soltava, e em 30
    segundos (aqui, 2) uma dava erro."""
    monkeypatch.setattr(banco.motor.pool, "_timeout", 2)
    telefones = [f"8199447{n:04d}" for n in range(12)]
    with sessao() as db:
        ms = _conta(db).tenant_id
        for n, telefone in enumerate(telefones):
            _lead(db, f"RESPONDERAM JUNTOS {n:02d} LTDA", telefone).tenant_id = ms

    def responder(telefone: str):
        return _assinado(cliente, _texto("55" + telefone, "Tenho interesse, pode me ligar?")).status_code

    with ThreadPoolExecutor(len(telefones)) as juntas:
        assert list(juntas.map(responder, telefones)) == [200] * 12
    with sessao() as db:
        assert len(db.execute(select(Oportunidade.id).join(Lead).where(
            Lead.empresa.like("RESPONDERAM JUNTOS %"), Oportunidade.temperatura == "quente")).all()) == 12
    assert len([a for a in avisos_por_email if "RESPONDERAM JUNTOS" in a]) == 12


def test_resposta_no_numero_oficial_nao_pede_uma_conexao_segurando_outra(cliente, avisos_por_email, pedidas):  # noqa: F811
    """A regra que mantém isso resolvido (docs/arquitetura.md, "Conexões com o banco"), em cada resposta que avisa a equipe."""
    with sessao() as db:
        ms = _conta(db).tenant_id
        for n, telefone in enumerate(("81994480001", "81994480002")):
            _lead(db, f"UMA CONEXAO {n} LTDA", telefone).tenant_id = ms
        aviso = _aviso(db, "UMA CONEXAO BOTAO LTDA", "(81) 99448-0003")
        aviso.status, tarefa = "feita", aviso.id
    for evento in (_texto("5581994480001", "Quero saber mais"), _texto("5581994480002", "[áudio]"),
                   _botao("5581994480003", f"renov:renovar:{tarefa}", "Quero renovar")):
        pedidas.clear()
        avisos_por_email.clear()
        assert _assinado(cliente, evento).status_code == 200
        assert avisos_por_email and pedidas
        assert not [grupo for grupo, segurava, _ in pedidas if "do sistema" in segurava]
        assert all(em_uso == 1 for grupo, _, em_uso in pedidas if grupo == "da tela")  # uma por pedido: a fila conta


def test_respostas_que_demoram_nao_param_as_telas(cliente, monkeypatch):
    """12 respostas no número oficial, com a IA demorando em cada uma (até 90 s): as telas continuam abrindo. Antes as 8 que
    entravam ficavam com todas as conexões do sistema, e o topo de cada tela precisa de uma."""
    telefones = [f"8199449{n:04d}" for n in range(12)]
    with sessao() as db:
        ms = _conta(db).tenant_id
        for n, telefone in enumerate(telefones):
            _lead(db, f"IA DEMORADA {n:02d} LTDA", telefone).tenant_id = ms
    chegou, pode_seguir, ler = threading.Semaphore(0), threading.Event(), sdr.processar_resposta

    def ler_devagar(*a, **k):
        chegou.release()
        pode_seguir.wait(30)
        return ler(*a, **k)

    monkeypatch.setattr(sdr, "processar_resposta", ler_devagar)
    with ThreadPoolExecutor(len(telefones) + 1) as juntas:
        respostas = [juntas.submit(_assinado, cliente, _texto("55" + t, "Quero saber mais")) for t in telefones]
        try:
            assert chegou.acquire(timeout=10)
            while chegou.acquire(timeout=1):  # até entrarem todas as que cabem
                pass
            assert juntas.submit(cliente.get, "/minha-conta").result(timeout=5).status_code == 200
        finally:
            pode_seguir.set()
        assert [r.result(timeout=30).status_code for r in respostas] == [200] * 12


# ---------------------------------------------------------------- 4. o arquivo que para no meio

def test_arquivo_que_para_no_meio_nao_segura_a_fila_das_telas(cliente, monkeypatch):
    """O 📎 da tela Conversas com a internet caindo no meio do arquivo, e lugar para um pedido só: as outras telas continuam
    abrindo, e o arquivo segue quando chega inteiro. Antes ele ficava com o lugar (são 10 em cada processo) e com a conexão do
    banco até chegar, por mais que demorasse."""
    _ponte_ligada(monkeypatch)
    _numero_conectado(cliente, "principal")
    pdf = b"%PDF-1.4 arquivo que parou no meio" * 200
    pedido = cliente.build_request(
        "POST", "/conversas/api/enviar-arquivo", headers={"x-csrf-token": csrf_de(cliente.get("/conversas").text)},
        files={"arquivo": ("Parou no meio.pdf", pdf, "application/pdf")},
        data={"telefone": "81994760041", "numero": "principal", "texto": "Segue"})
    corpo = pedido.read()
    monkeypatch.setattr(banco, "CONEXOES_DAS_TELAS", (1, 0))
    monkeypatch.setattr(banco, "motor_das_telas", banco._criar_motor(1, 0))
    monkeypatch.setattr(banco, "_filas", WeakKeyDictionary())
    parado, voltou, respondeu = threading.Event(), cliente.portal.call(anyio.Event), cliente.portal.call(anyio.Event)
    partes, resposta = [corpo[:3000], corpo[3000:]], []

    async def receber():
        if len(partes) == 2:
            return {"type": "http.request", "body": partes.pop(0), "more_body": True}
        parado.set()
        await voltou.wait()
        if partes:
            return {"type": "http.request", "body": partes.pop(0), "more_body": False}
        await respondeu.wait()
        return {"type": "http.disconnect"}

    async def mandar(mensagem):
        resposta.append(mensagem)
        if mensagem["type"] == "http.response.body" and not mensagem.get("more_body"):
            respondeu.set()

    envio = cliente.portal.start_task_soon(app, {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": pedido.url.path, "raw_path": pedido.url.raw_path, "query_string": b"", "root_path": "",
        "headers": [(nome.lower(), valor) for nome, valor in pedido.headers.raw], "client": ("testclient", 50000),
        "server": ("testserver", 80), "state": {}}, receber, mandar)
    with ThreadPoolExecutor(1) as grupo:
        try:
            assert parado.wait(10)
            assert grupo.submit(cliente.get, "/minha-conta").result(timeout=5).status_code == 200
        finally:
            cliente.portal.call(voltou.set)
            envio.result(timeout=20)
            banco.motor_das_telas.dispose()
    assert resposta[0]["status"] == 200, resposta
    with sessao() as db:
        assert db.execute(select(ArquivoEnvio.tamanho).where(ArquivoEnvio.nome == "Parou no meio.pdf")).scalar() == len(pdf)


# ---------------------------------------------------------------- 5. o endereço de volta da Agenda

def test_acao_da_agenda_so_volta_para_o_proprio_sistema(cliente):
    """"//outro-site" começa com "/", e o navegador vai para o outro site."""
    with sessao() as db:
        t = Tarefa(tipo="prospeccao", canal="whatsapp", data=date.today(), status="feita",
                   lead_id=_lead(db, "VOLTA DA AGENDA LTDA", "81994490001").id)
        db.add(t)
        db.flush()
        tid = t.id
    csrf = csrf_de(cliente.get("/minha-conta").text)
    for pedido, destino in (("//outro.exemplo.com.br/entrar", "/agenda"), ("https://outro.exemplo.com.br", "/agenda"),
                            ("/agenda?ver=semana", "/agenda?ver=semana"), ("/fila", "/fila")):
        r = cliente.post(f"/agenda/{tid}/feita", data={"csrf": csrf, "voltar_para": pedido}, follow_redirects=False)
        assert (r.status_code, r.headers["location"]) == (303, destino)


# ---------------------------------------------------------------- 6. a página de uma campanha grande

def _campanha_com(empresas: int, status: str) -> int:
    """A cada 6 empresas: 1 com o e-mail que não existe, 1 tirada da campanha, 1 com outro responsável, 1 que já recebeu e
    respondeu, 1 sem segmento e sem o texto do WhatsApp, e 1 comum. Um WhatsApp e um e-mail para cada."""
    outra = _pessoa("outra.pagina@teste.com.br", "Outra Página")[0]
    with sessao() as db:
        dono = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
        segmentos = db.execute(select(Categoria.id).limit(3)).scalars().all()
        camp = Campanha(nome=f"Com {empresas} empresas {status}", status=status, usuario_id=dono.id, cidade="Recife", estado="PE")
        db.add(camp)
        db.flush()
        for n in range(empresas):
            lead, tipo = _lead(db, f"PÁGINA GRANDE {empresas} {n:02d}", ""), n % 6
            lead.email = f"contato{n}@exemplo.com.br"
            lead.categoria_id = None if tipo == 4 else segmentos[n % 3]
            if tipo == 0:
                lead.email_invalido, lead.email_conferido = True, lead.email
            if tipo == 2:
                lead.vendedor_id = outra
            for canal in ("whatsapp", "email"):
                t = Tarefa(tipo="prospeccao", lead_id=lead.id, campanha_id=camp.id, canal=canal, data=date.today(),
                           angulo="abertura", status="rascunho" if status == "aguardando_aprovacao" else "pendente",
                           mensagem=f"Texto {n}", mensagem_whatsapp=" \n" if tipo == 4 else f"Texto {n}")
                if tipo == 0 and canal == "email":
                    t.status, t.resultado = "cancelada", "E-mail não existe"
                if tipo == 1:
                    t.status, t.resultado = "cancelada", "Removido da campanha: Já é cliente"
                db.add(t)
                db.flush()
                if tipo == 3 and canal == "whatsapp":
                    t.status = "feita"
                    db.add(Mensagem(lead_id=lead.id, tarefa_id=t.id, campanha_id=camp.id, canal=canal, corpo="Oi",
                                    respondida=True))
        return camp.id


@pytest.mark.parametrize("status", ["aguardando_aprovacao", "ativa"])
def test_pagina_de_uma_campanha_grande(cliente, status):
    """As consultas ao banco são as mesmas com 6 ou com 30 empresas, e a página só lê os toques da campanha dela. Antes eram
    duas consultas a mais por empresa, e vinham todos os textos de até 50 campanhas só para contar as mensagens do teste."""
    pequena, grande = _campanha_com(6, status), _campanha_com(30, status)
    consultas, lidos = [], []

    def do_relogio() -> bool:
        return threading.current_thread().name.startswith("asyncio_")  # roda em segundo plano nos testes também

    def consultou(conexao, cursor, comando, *_):
        if not do_relogio():
            consultas.append(comando)

    def leu(toque, _contexto):
        if not do_relogio():
            lidos.append(toque.id)

    cliente.get(f"/campanhas/{pequena}")  # o que fica guardado na memória do sistema não entra na conta
    event.listen(Engine, "before_cursor_execute", consultou)
    event.listen(Tarefa, "load", leu)
    try:
        total, de_quem = {}, {}
        for cid in (pequena, grande):
            consultas.clear()
            lidos.clear()
            pagina = cliente.get(f"/campanhas/{cid}")
            assert pagina.status_code == 200
            total[cid], de_quem[cid] = len(consultas), set(lidos)
    finally:
        event.remove(Engine, "before_cursor_execute", consultou)
        event.remove(Tarefa, "load", leu)
    with sessao() as db:
        for cid, toques in de_quem.items():
            assert set(db.execute(select(Tarefa.campanha_id).where(Tarefa.id.in_(toques))).scalars()) == {cid}
    assert total[grande] < total[pequena] + 10, "consultas que crescem com o número de empresas"  # antes: 48 a mais
    # o que a página conta continua certo: em cada 6 empresas, 1 tirada, 1 sem o texto do WhatsApp num toque de e-mail, 1 que
    # já recebeu o WhatsApp e 1 com o e-mail parado
    assert f"Com 30 empresas {status} (35 WhatsApp · 20 e-mail)" in pagina.text
    assert pagina.text.count("1 envio(s) parado(s)") == 5 and pagina.text.count("tirada da campanha · não recebe nada") == 5
    assert pagina.text.count("Respondeu ✓") == 5 and "5 empresas desta campanha" in pagina.text
    # criado também em banco que já existe: sem ele, cada conta da página percorre a tabela inteira
    assert "ix_tarefas_da_campanha" in {i["name"] for i in inspect(banco.motor).get_indexes("tarefas")}


# ---------------------------------------------------------------- Os mesmos defeitos em outros lugares (corrigidos depois)

def test_as_outras_telas_so_voltam_para_o_proprio_sistema(cliente, monkeypatch):
    """O defeito 5 nos botões da Minha fila (os mesmos de Envios), nas ações dos Leads marcados e no cadastro do cliente."""
    monkeypatch.setattr(campanhas, "enviar_toque_agora", lambda *a, **k: "o teste não envia")
    with sessao() as db:
        dono = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
        cadastro = Cliente(nome="VOLTA DO CLIENTE LTDA")
        toques = []
        for status in ("ativa", "cancelada"):
            camp = Campanha(nome=f"Volta da fila {status}", status=status, usuario_id=dono.id)
            db.add_all([camp, cadastro])
            db.flush()
            toques.append(Tarefa(tipo="prospeccao", canal="whatsapp", data=date.today(), status="feita", campanha_id=camp.id,
                                 lead_id=_lead(db, f"VOLTA DA FILA {status} LTDA", "").id))
        db.add_all(toques)
        db.flush()
        ativo, parado, cadastro_id = toques[0].id, toques[1].id, cadastro.id
    csrf = csrf_de(cliente.get("/minha-conta").text)
    for tela, padrao, dados in ((f"/fila/enviar/{ativo}", "/fila", {}), (f"/fila/enviar/{parado}", "/fila", {}),
                                (f"/fila/cancelar/{ativo}", "/fila", {}), ("/fila/cancelar-varios", "/fila", {}),
                                (f"/fila/mensagem/{ativo}", "/fila", {"canal": "whatsapp", "texto": "Oi"}),
                                ("/leads/acoes", "/leads", {}),
                                (f"/clientes/{cadastro_id}", "/clientes", {"nome": "VOLTA DO CLIENTE LTDA"})):
        for pedido, destino in (("//outro.exemplo.com.br/entrar", padrao), ("https://outro.exemplo.com.br", padrao), ("", padrao),
                                ("/envios?ver=proximos#fila", "/envios?ver=proximos#fila")):
            r = cliente.post(tela, data={"csrf": csrf, "voltar_para": pedido, "voltar": pedido, **dados}, follow_redirects=False)
            assert (r.status_code, r.headers["location"]) == (303, destino), tela


def test_resposta_com_o_caractere_nulo_no_numero_oficial(cliente):
    """O defeito 1 no número oficial da Meta: a resposta dava erro e se perdia, e quem pediu SAIR continuava recebendo. Um pedido
    malfeito, com níveis demais para a limpeza, continua recusado."""
    with sessao() as db:
        ms = _conta(db).tenant_id
        leads = [_lead(db, "NULO NO OFICIAL LTDA", "(81) 99449-5001"), _lead(db, "SAIR NULO NO OFICIAL LTDA", "(81) 99449-5002")]
        for lead in leads:
            lead.tenant_id = ms
        fica, sai = (lead.id for lead in leads)
    for telefone, texto in (("5581994495001", "Agora\x00 não posso"), ("5581994495002", "SAIR\x00")):
        assert _assinado(cliente, _texto(telefone, texto)).status_code == 200
    assert cliente.post("/api/webhooks/whatsapp", content=b"[" * 1500 + b"]" * 1500).status_code == 403
    with sessao() as db:
        assert db.execute(select(Mensagem.corpo).where(Mensagem.lead_id == fica, Mensagem.direcao == "entrada")
                          ).scalars().all() == ["Agora não posso"]
        assert db.get(Lead, sai).opt_out and not db.get(Lead, fica).opt_out
        assert db.execute(select(MensagemOficial.texto).where(MensagemOficial.telefone.in_(["81994495001", "81994495002"]))
                          .order_by(MensagemOficial.id)).scalars().all() == ["Agora não posso", "SAIR"]


def test_resposta_com_o_caractere_nulo_por_email(caixa_principal, monkeypatch):  # noqa: F811
    """O defeito 1 no e-mail, com o caractere no texto, no assunto, no remetente e no número do e-mail (Message-ID), e um texto em
    UTF-16 que diz ser UTF-8. A resposta dava erro e não entrava, e era tentada de novo a cada 5 minutos, com a IA, por 3 dias."""
    with sessao() as db:
        fica = _lead_do_email(db, "Contabil Nulo No Email", "dono.nulo@exemplo.com.br").id
        sai = _lead_do_email(db, "Contabil Sair Em UTF-16", "dono.utf16@exemplo.com.br").id
    monkeypatch.setattr(email_imap.imaplib, "IMAP4_SSL", CaixaFalsa([
        _email_bruto("Dono\x00 <dono.nulo\x00@exemplo.com.br>", "=?utf-8?Q?Re:_Par=00ceria?=",
                     "Tenho\x00 interesse, como funciona?", "<nulo\x00-1@cliente>"),
        _email_bruto("Dono <dono.utf16@exemplo.com.br>", "Re: Parceria", "S\x00A\x00I\x00R\x00", "<nulo-2@cliente>")]))
    assert rotinas.ler_respostas_por_email() == 2
    assert rotinas.ler_respostas_por_email() == 0  # a 2ª leitura não repete
    with sessao() as db:
        assert db.execute(select(Mensagem.corpo, Mensagem.id_externo).where(
            Mensagem.lead_id == fica, Mensagem.direcao == "entrada")).all() == [
            ("Tenho interesse, como funciona?", "<nulo-1@cliente>")]
        assert db.get(Lead, sai).opt_out and not db.get(Lead, fica).opt_out
    assert [(para, assunto) for para, assunto, _ in caixa_principal if para == "dono.nulo@exemplo.com.br"] == [
        ("dono.nulo@exemplo.com.br", "Re: Parceria")]


def _linha_do_tempo(lead_id: int) -> dict[str, tuple]:
    """{texto da linha: (hora dela, quem fez)}"""
    with sessao() as db:
        linhas = db.execute(select(Historico.descricao, Historico.criado_em, Historico.usuario_id)
                            .where(Historico.lead_id == lead_id)).all()
    assert len({texto for texto, *_ in linhas}) == len(linhas), "linha repetida"
    return {texto: (hora, quem) for texto, hora, quem in linhas}


def test_o_que_nao_saiu_da_tela_conversas_aparece_na_ficha_do_lead(cliente, monkeypatch):
    """O defeito 2 na linha do tempo do lead: ela dizia só "Mensagem enviada pela tela Conversas". Vale para o que o WhatsApp
    Leads recusa na hora (a comprida e a proposta) e para o que falha depois, na fila de lá: a Segunda já chega com o erro na
    cópia da conversa, a Terceira e o contrato estavam "na fila", e a Quarta foi cancelada porque o contato pediu para sair. A
    Quinta saiu."""
    _ponte_ligada(monkeypatch)
    pid, numero = _pessoa("tania.linha@teste.com.br", "Tânia Linha")
    _numero_conectado(cliente, numero)
    tania, cab = _entrar("tania.linha@teste.com.br")
    base, ha_um_mes = 976_000_500, agora() - timedelta(days=30)
    with sessao() as db:
        lead_id = _lead(db, "LINHA DO TEMPO LTDA", "(81) 99476-0051").id
        # uma antiga com o mesmo número da Terceira no WhatsApp Leads (o banco dele voltou de uma cópia): saiu, e fica como está
        db.add_all([PonteWhatsApp(telefone="5581994760051", texto="Antiga", conexao=numero, manual=True, usuario_id=pid,
                                  status="na_fila", id_wl=str(base + 1), criado_em=ha_um_mes),
                    Historico(lead_id=lead_id, tipo="whatsapp", canal="whatsapp", usuario_id=pid, criado_em=ha_um_mes,
                              descricao="Mensagem enviada pela tela Conversas: Antiga")])
    comprida = ("Primeira mensagem, comprida. " * 9).strip()
    for texto in (comprida, "Segunda", "Terceira", "Quarta", "Quinta"):
        assert tania.post("/conversas/api/enviar", headers=cab, json={
            "telefone": "81994760051", "numero": numero, "texto": texto}).status_code == 200
    for nome in ("Proposta", "Contrato"):
        assert tania.post("/conversas/api/enviar-arquivo", headers=cab,
                          files={"arquivo": (f"{nome}.pdf", b"%PDF-1.4", "application/pdf")},
                          data={"telefone": "81994760051", "numero": numero, "texto": nome}).status_code == 200
    antes = _linha_do_tempo(lead_id)
    assert len(antes) == 8 and all(quem == pid for _, quem in antes.values())

    ids = {e["texto"]: e["id"] for e in cliente.post("/api/ponte/troca", headers=CAB_PONTE, json={"status": {}}).json()["envios"]}
    na_fila_de_la = {texto: base + n for n, texto in enumerate(("Segunda", "Terceira", "Quarta", "Quinta", "Contrato"))}
    motivos = {comprida: "esse número ainda não foi conectado", "Proposta": "o arquivo chegou diferente (tente de novo)",
               "Segunda": "o número não tem WhatsApp", "Terceira": "o número não tem WhatsApp",
               "Quarta": "o contato pediu para sair", "Contrato": "o número não tem WhatsApp"}

    def retorno(confirmados=(), mensagens=(), status=()):
        for _ in range(2):  # o computador repete até dar certo: nada em dobro
            assert cliente.post("/api/ponte/retorno", headers=CAB_PONTE, json={
                "confirmados": list(confirmados), "conversas": {"mensagens": list(mensagens), "status": list(status)}}
                ).status_code == 200

    retorno(confirmados=[*({"id": ids[texto], "erro": motivos[texto]} for texto in (comprida, "Proposta")),
                         *({"id": ids[texto], "id_wl": id_wl} for texto, id_wl in na_fila_de_la.items())],
            mensagens=[{"id": id_wl, "telefone": "5581994760051", "conexao": numero, "direcao": "saida", "texto": texto,
                        "origem": "manual", "criado_em": f"{agora():%Y-%m-%d %H:%M:%S}",
                        **({"status": "erro", "erro": motivos[texto]} if texto == "Segunda" else {"status": "na_fila"})}
                       for texto, id_wl in na_fila_de_la.items()])
    retorno(status=[{"id": na_fila_de_la[texto], "status": como, "erro": motivos.get(texto, "")} for texto, como in (
        ("Terceira", "erro"), ("Quarta", "cancelada"), ("Quinta", "enviada"), ("Contrato", "erro"))])

    esperadas = {}
    for texto, motivo in motivos.items():
        o_que, do_envio = f'A mensagem "{texto}"', f"Mensagem enviada pela tela Conversas: {texto}"
        if texto in ("Proposta", "Contrato"):
            o_que, do_envio = f'O arquivo "{texto}.pdf ({texto})"', f"Arquivo enviado pela tela Conversas: {texto}.pdf ({texto})"
        if texto == comprida:
            o_que = f'A mensagem "{comprida[:79].rstrip()}…"'
        # com a hora da linha do envio, e quem anotou foi o sistema
        esperadas[f"{o_que}, da tela Conversas, não saiu: {motivo}"] = (antes[do_envio][0], None)
    assert _linha_do_tempo(lead_id) == {**antes, **esperadas}  # as linhas do envio ficam
    assert "não saiu: o número não tem WhatsApp" in cliente.get(f"/leads/{lead_id}").text


def test_a_ficha_que_avisa_e_a_do_lead_que_recebeu_a_mensagem(cliente, monkeypatch):
    """O mesmo telefone em dois leads: o aviso fica no que tem a linha do envio, mesmo que a última mensagem tenha ido para o
    outro. A mensagem para quem não é lead e o teste de um botão só ficam na conversa. A que passou dos 6 dias sem confirmação
    guarda a hora do envio: senão o lead parado pareceria movimentado ("Leads esfriando")."""
    _ponte_ligada(monkeypatch)
    pid, numero = _pessoa("ugo.ficha@teste.com.br", "Ugo Ficha")
    _numero_conectado(cliente, numero)
    quando = agora() - timedelta(days=7)
    with sessao() as db:
        certo, outro = (_lead(db, f"MESMO TELEFONE {n} LTDA", "(81) 99476-0061").id for n in (1, 2))
        db.add(Mensagem(lead_id=outro, canal="whatsapp", corpo="Oi", status="enviada"))
        velha = {"conexao": numero, "status": "retirada", "retirada_em": quando, "criado_em": quando, "manual": True,
                 "usuario_id": pid}
        db.add_all([PonteWhatsApp(telefone="5581994760061", texto="Bom dia", **velha),
                    PonteWhatsApp(telefone="5581994760062", texto="Bom dia", **velha),
                    Historico(lead_id=certo, tipo="whatsapp", canal="whatsapp", usuario_id=pid,
                              criado_em=quando + timedelta(seconds=1),
                              descricao="Mensagem enviada pela tela Conversas: Bom dia")])
    for _ in range(2):
        assert cliente.post("/api/ponte/troca", headers=CAB_PONTE, json={"status": {}}).status_code == 200
    novas = {t: linha for t, linha in _linha_do_tempo(certo).items() if "ficou sem confirmação" in t}
    assert list(novas.values()) == [(quando + timedelta(seconds=1), None)]
    assert next(iter(novas)).startswith('A mensagem "Bom dia", da tela Conversas, ficou sem confirmação: pode ter saído ou não.')
    assert not _linha_do_tempo(outro)
    with sessao() as db:
        assert len(db.execute(select(MensagemWhatsApp.id).where(
            MensagemWhatsApp.telefone.in_(["81994760061", "81994760062"]), MensagemWhatsApp.status == "erro")).all()) == 2
