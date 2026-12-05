"""E-mails que não existem: conferência do domínio antes de enviar e leitura das devoluções."""

import email
from datetime import date

import httpx
from sqlalchemy import select

from app import email_validacao, rotinas
from app.banco import sessao
from app.integracoes import email_imap
from app.modelos import Lead, Tarefa

DEVOLUCAO_GMAIL = b"""From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>
To: vendas.teste@mscertificados.com.br
Subject: Delivery Status Notification (Failure)
Message-ID: <devolucao-1@correio.exemplo.com.br>
MIME-Version: 1.0
Content-Type: multipart/report; boundary="XYZ"; report-type=delivery-status

--XYZ
Content-Type: text/plain; charset="UTF-8"
Content-Transfer-Encoding: 8bit

Endere\xc3\xa7o n\xc3\xa3o encontrado
Sua mensagem n\xc3\xa3o foi entregue a contato.antigo@provedor.exemplo.com.br porque o endere\xc3\xa7o n\xc3\xa3o foi encontrado.

--XYZ
Content-Type: message/delivery-status

Reporting-MTA: dns; googlemail.com

Final-Recipient: rfc822; contato.antigo@provedor.exemplo.com.br
Action: failed
Status: 5.1.1
Diagnostic-Code: smtp; 550 5.1.1 <contato.antigo@provedor.exemplo.com.br>: Recipient address rejected: User unknown

--XYZ
Content-Type: text/rfc822-headers

From: Vendas <vendas.teste@mscertificados.com.br>
To: contato.antigo@provedor.exemplo.com.br
Subject: Parceria MS Certificacao Digital + Sol Contabilidade
Message-ID: <enviado-123@mscertificados.com.br>

--XYZ--
"""

DEVOLUCAO_SO_TEXTO = (
    "From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\n"
    "Subject: Endereço não encontrado\nContent-Type: text/plain; charset=utf-8\n\n"
    "A mensagem não foi entregue para contato@contabil-fechada-teste.com.br porque o domínio contabil-fechada-teste.com.br "
    "não foi encontrado.\n").encode("utf-8")

CAIXA_CHEIA = b"""From: postmaster@outlook.com
Subject: Undeliverable: Parceria
Content-Type: multipart/report; boundary="B"; report-type=delivery-status

--B
Content-Type: text/plain

The recipient's mailbox is full.

--B
Content-Type: message/delivery-status

Final-Recipient: rfc822; cheio@caixa.exemplo.com.br
Action: delayed
Status: 4.2.2

--B--
"""


def test_le_devolucao_do_gmail():
    msg = email.message_from_bytes(DEVOLUCAO_GMAIL)
    assert email_validacao.parece_devolucao(msg["From"], msg["Subject"], msg["Content-Type"])
    d = email_validacao.analisar_devolucao(msg)
    assert d["destinatarios"] == ["contato.antigo@provedor.exemplo.com.br"]
    assert d["permanente"] is True
    assert "<enviado-123@mscertificados.com.br>" in d["ids_originais"]


def test_le_devolucao_so_texto_em_portugues():
    msg = email.message_from_bytes(DEVOLUCAO_SO_TEXTO)
    assert email_validacao.parece_devolucao(msg["From"], "Endereço não encontrado")
    d = email_validacao.analisar_devolucao(msg)
    assert "contato@contabil-fechada-teste.com.br" in d["destinatarios"]
    assert d["permanente"] is True and "domínio" in d["motivo"]


def test_caixa_cheia_nao_tira_o_email():
    d = email_validacao.analisar_devolucao(email.message_from_bytes(CAIXA_CHEIA))
    assert d["destinatarios"] == ["cheio@caixa.exemplo.com.br"] and d["permanente"] is False


def test_resposta_normal_nao_e_devolucao():
    assert not email_validacao.parece_devolucao("Fulano <fulano@contabil.com.br>", "Re: Parceria MS")


class _Resposta:
    def __init__(self, dados):
        self.dados = dados

    def raise_for_status(self):
        pass

    def json(self):
        return self.dados


def test_confere_dominio(monkeypatch):
    respostas = {
        ("semdominio.com.br", "MX"): {"Status": 3},
        ("contabil.com.br", "MX"): {"Status": 0, "Answer": [{"type": 15, "data": "10 mx.contabil.com.br."}]},
        ("nulo.com.br", "MX"): {"Status": 0, "Answer": [{"type": 15, "data": "0 ."}]},
        ("soa.com.br", "MX"): {"Status": 0},
        ("soa.com.br", "A"): {"Status": 0, "Answer": [{"type": 1, "data": "1.2.3.4"}]},
    }

    def falso(url, params, timeout):
        if params["name"] == "forasite.com.br":
            raise httpx.ConnectError("sem internet")
        return _Resposta(respostas.get((params["name"], params["type"]), {"Status": 0}))

    monkeypatch.setenv("CONFERIR_DOMINIO_EMAIL", "1")
    monkeypatch.setattr(email_validacao.httpx, "get", falso)
    monkeypatch.setattr(email_validacao, "_cache_dominios", {})
    assert email_validacao.conferir("jaci@semdominio.com.br")[0] is False
    assert email_validacao.conferir("ana@contabil.com.br") == (True, "")
    assert email_validacao.conferir("x@nulo.com.br")[0] is False
    assert email_validacao.conferir("x@soA.com.br")[0] is True
    assert email_validacao.conferir("x@forasite.com.br")[0] is None  # sem internet: não barra
    assert email_validacao.conferir("fulano@@gmail")[0] is False


def _lead_com_toque(email_lead: str) -> tuple[int, int]:
    with sessao() as db:
        lead = Lead(empresa=f"Teste {email_lead}", email=email_lead, chave_email=email_lead)
        db.add(lead)
        db.flush()
        t = Tarefa(lead_id=lead.id, canal="email", data=date.today(), status="pendente", mensagem="Olá")
        db.add(t)
        db.commit()
        return lead.id, t.id


def test_dominio_inexistente_cancela_toques_e_volta_ao_corrigir(cliente, monkeypatch):
    monkeypatch.setattr(email_validacao, "conferir",
                        lambda e: (False, "o domínio x não existe") if "morto" in e else (True, ""))
    lead_id, tarefa_id = _lead_com_toque("ana@morto.com.br")
    with sessao() as db:
        lead = db.get(Lead, lead_id)
        assert email_validacao.utilizavel(db, lead) is False
        db.commit()
    with sessao() as db:
        lead = db.get(Lead, lead_id)
        assert lead.email_invalido and db.get(Tarefa, tarefa_id).status == "cancelada"
        lead.email = "ana@vivo.exemplo.com.br"  # corrigiu na ficha
        assert email_validacao.utilizavel(db, lead) is True and not lead.email_invalido


def test_devolucao_na_caixa_marca_o_lead(cliente, monkeypatch):
    lead_id, tarefa_id = _lead_com_toque("contato.antigo@provedor.exemplo.com.br")
    analise = email_validacao.analisar_devolucao(email.message_from_bytes(DEVOLUCAO_GMAIL))
    analise["message_id"] = "<devolucao-1@correio.exemplo.com.br>"
    monkeypatch.setattr(email_imap, "ler_devolucoes", lambda desde, conta=None: [analise])
    assert rotinas._ler_devolucoes(None, {}) == 1
    with sessao() as db:
        lead = db.get(Lead, lead_id)
        assert lead.email_invalido and "não existe" in lead.email_motivo
        assert db.get(Tarefa, tarefa_id).status == "cancelada"
    assert rotinas._ler_devolucoes(None, {}) == 0  # a mesma devolução de novo não conta duas vezes


def test_devolucao_temporaria_nao_marca(cliente, monkeypatch):
    lead_id, _ = _lead_com_toque("cheio@caixa.exemplo.com.br")
    analise = email_validacao.analisar_devolucao(email.message_from_bytes(CAIXA_CHEIA))
    monkeypatch.setattr(email_imap, "ler_devolucoes", lambda desde, conta=None: [analise])
    rotinas._ler_devolucoes(None, {})
    with sessao() as db:
        assert not db.execute(select(Lead.email_invalido).where(Lead.id == lead_id)).scalar()


def _campanha_com_email_devolvido(status_campanha="ativa"):
    from datetime import timedelta

    from app.banco import agora
    from app.modelos import Campanha, Usuario

    with sessao() as db:
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
        camp = Campanha(nome=f"Teste devolução {status_campanha}", categorias="contabil", cidade="Recife", estado="PE",
                        quantidade=1, canais="email", status=status_campanha, usuario_id=admin.id,
                        aprovado_em=agora())
        lead = Lead(empresa=f"Sol Contabilidade {status_campanha}", email=f"contato.antigo.{status_campanha}@provedor.exemplo.com.br",
                    cidade="Recife")
        db.add_all([camp, lead])
        db.flush()
        lead.chave_email = lead.email
        hoje = date.today()
        enviado = Tarefa(lead_id=lead.id, campanha_id=camp.id, canal="email", data=hoje - timedelta(days=10),
                         status="feita", concluida_em=agora(), assunto="Parceria MS", mensagem="Olá, Sol",
                         angulo="apresentacao")
        seguinte = Tarefa(lead_id=lead.id, campanha_id=camp.id, canal="email", data=hoje - timedelta(days=3),
                          status="pendente", assunto="Retomando", mensagem="Oi de novo",
                          atrasado_desde=agora() - timedelta(days=5))  # já tinha sido remarcado pelo sistema
        ultimo = Tarefa(lead_id=lead.id, campanha_id=camp.id, canal="email", data=hoje + timedelta(days=4),
                        status="pendente", assunto="Encerrando", mensagem="Último contato")
        db.add_all([enviado, seguinte, ultimo])
        db.flush()
        email_validacao.marcar_invalido(db, lead, "o endereço não existe (devolvido pelo servidor)")
        db.commit()
        return camp.id, lead.id, seguinte.id, ultimo.id


def test_lista_corrige_e_volta_ao_cronograma(cliente, monkeypatch):
    from datetime import timedelta

    from conftest import csrf_de

    monkeypatch.setattr(email_validacao, "conferir", lambda e: (True, ""))
    cid, lead_id, seguinte_id, ultimo_id = _campanha_com_email_devolvido()
    pagina = cliente.get(f"/campanhas/{cid}")
    assert "E-mails que não existem: 1 empresa" in pagina.text and "Salvar e reenviar" in pagina.text

    r = cliente.post(f"/campanhas/{cid}/corrigir-email", data={"csrf": csrf_de(pagina.text), "lead_id": lead_id,
                                                               "email": "contato@solcontabil-teste.com.br"})
    assert r.status_code in (200, 303)
    with sessao() as db:
        lead = db.get(Lead, lead_id)
        assert lead.email == "contato@solcontabil-teste.com.br" and not lead.email_invalido
        seguinte, ultimo = db.get(Tarefa, seguinte_id), db.get(Tarefa, ultimo_id)
        assert seguinte.status == ultimo.status == "pendente"
        assert seguinte.data == date.today()                       # o atrasado vai para hoje
        assert seguinte.atrasado_desde is None  # o dia novo é da correção do time, não "remarcado pelo sistema"
        assert ultimo.data == date.today() + timedelta(days=7)     # o intervalo de 7 dias continua
        reenvio = db.execute(select(Tarefa).where(Tarefa.lead_id == lead_id, Tarefa.acao.like("Reenvio%"))).scalars().all()
        assert len(reenvio) == 1 and reenvio[0].mensagem == "Olá, Sol" and reenvio[0].data == date.today()
    assert "E-mails que não existem" not in cliente.get(f"/campanhas/{cid}").text


def test_corrigir_recusa_email_ruim(cliente, monkeypatch):
    from app import campanhas
    from app.modelos import Campanha, Usuario

    monkeypatch.setattr(email_validacao, "conferir",
                        lambda e: (False, "o domínio x.com.br não existe") if e.endswith("x.com.br") else (True, ""))
    cid, lead_id, _, _ = _campanha_com_email_devolvido("pausada")
    with sessao() as db:
        camp, lead = db.get(Campanha, cid), db.get(Lead, lead_id)
        usuario = db.get(Usuario, camp.usuario_id)
        for ruim in ("sem-arroba", lead.email, "a@x.com.br"):
            try:
                campanhas.corrigir_email(db, camp, lead, ruim, usuario)
                assert False, ruim
            except ValueError:
                pass
        assert lead.email_invalido


DEVOLUCAO_COM_RESPOSTA_A = DEVOLUCAO_GMAIL.replace(
    b"Message-ID: <devolucao-1@correio.exemplo.com.br>",
    b"Message-ID: <devolucao-2@correio.exemplo.com.br>\nIn-Reply-To: <enviado-123@mscertificados.com.br>\n"
    b"References: <enviado-123@mscertificados.com.br>")
RESPOSTA_DE_VERDADE = (
    "From: Contato <contato.antigo@provedor.exemplo.com.br>\nSubject: Re: Parceria\nMessage-ID: <resposta-1@provedor.exemplo.com.br>\n"
    "In-Reply-To: <enviado-123@mscertificados.com.br>\nContent-Type: text/plain; charset=utf-8\n\n"
    "Tenho interesse, me liga amanhã.\n").encode("utf-8")


class _CaixaFalsa:
    """Caixa IMAP de mentira com as mensagens dadas (para testar a leitura sem servidor)."""

    def __init__(self, mensagens):
        self.mensagens = mensagens

    def __call__(self, *a, **k):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, *a):
        return "OK", []

    def select(self, *a, **k):
        return "OK", []

    def search(self, *a):
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.mensagens)))]

    def fetch(self, num, _partes):
        return "OK", [(b"x", self.mensagens[int(num) - 1])]


def test_devolucao_nao_vira_resposta_do_lead(monkeypatch):
    """Caso real: o Gmail devolve "Endereço não encontrado" respondendo ao nosso e-mail (In-Reply-To). A leitura de
    respostas tratava isso como resposta do lead, respondia "Obrigado pelo retorno!" e vinha outra devolução."""
    monkeypatch.setattr(email_imap, "_acesso", lambda conta=None: ("imap.teste", 993, "u", "s"))
    monkeypatch.setattr(email_imap.imaplib, "IMAP4_SSL", _CaixaFalsa([DEVOLUCAO_COM_RESPOSTA_A, RESPOSTA_DE_VERDADE]))
    achados = email_imap.ler_respostas({"contato.antigo@provedor.exemplo.com.br"}, {"<enviado-123@mscertificados.com.br>"}, set(),
                                       desde=None)
    assert [a["message_id"] for a in achados] == ["<resposta-1@provedor.exemplo.com.br>"]  # só a resposta de verdade
    assert email_validacao.texto_de_devolucao("** Endereço não encontrado **\n\nSua mensagem não foi entregue a x@y.com")
    assert not email_validacao.texto_de_devolucao("Tenho interesse, me liga amanhã.")


def test_devolucao_que_escapar_nao_e_processada_nem_respondida(cliente, monkeypatch):
    from app import sdr

    lead_id, _ = _lead_com_toque("contato.antigo@provedor.exemplo.com.br")
    chamadas = []
    monkeypatch.setattr(sdr, "processar_resposta", lambda *a, **k: chamadas.append(a) or {})
    monkeypatch.setattr(email_imap, "ler_respostas", lambda *a, **k: [{
        "de": "mailer-daemon@googlemail.com", "assunto": "Delivery Status Notification (Failure)",
        "texto": "** Endereço não encontrado **\n\nSua mensagem não foi entregue a contato.antigo@provedor.exemplo.com.br porque o endereço "
                 "não foi encontrado.", "message_id": "<devolucao-3@correio.exemplo.com.br>", "responde_a": ["<enviado-9@ms>"]}])
    rotinas._ler_caixa(None, set(), {"<enviado-9@ms>": lead_id}, set(), None)
    assert chamadas == []  # não virou "resposta" do lead
    with sessao() as db:
        lead = db.get(Lead, lead_id)
        lead.email_invalido = True
        assert rotinas.responder_automaticamente(db, lead, "email", {"resposta_sugerida": "Obrigado pelo retorno!"}) \
            is False  # e-mail que não existe nunca recebe resposta automática


# ---------------------------------------------------------------- O servidor de envio desistiu (24/11/2026)
# Pedido da Maria: "identifique quando os e-mails estão retornando para minha caixa ... para cancelar o envio". As
# devoluções da imagem dela eram do Gmail "(Failure)" com 4.2.2 (caixa cheia há dias) e 4.4.1 (servidor da empresa fora
# do ar): o Gmail desistiu de entregar, mas o sistema lia o "4" como recusa passageira e seguia mandando.

GMAIL_ADIADO = b"""From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>
Subject: Delivery Status Notification (Delay)
Content-Type: multipart/report; boundary="D"; report-type=delivery-status

--D
Content-Type: text/plain; charset="UTF-8"

Ocorreu um problema na entrega da mensagem para cheia@caixa.exemplo.com.br.

--D
Content-Type: message/delivery-status

Reporting-MTA: dns; googlemail.com

Final-Recipient: rfc822; cheia@caixa.exemplo.com.br
Action: delayed
Status: 4.2.2
Diagnostic-Code: smtp; 452-4.2.2 The recipient's inbox is out of storage space.

--D--
"""
GMAIL_CHEIA_DESISTIU = GMAIL_ADIADO.replace(b"(Delay)", b"(Failure)").replace(b"Action: delayed", b"Action: failed")
GMAIL_LIMITE = GMAIL_CHEIA_DESISTIU.replace(b"4.2.2", b"4.7.0").replace(
    b"The recipient's inbox is out of storage space.", b"Try again later, sender rate limited.")
GMAIL_SERVIDOR_FORA = b"""From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>
Subject: Delivery Status Notification (Failure)
Content-Type: multipart/report; boundary="F"; report-type=delivery-status

--F
Content-Type: text/plain; charset="UTF-8"

Ocorreu um problema na entrega da mensagem para info@servidorfora.com.br.

--F
Content-Type: message/delivery-status

Final-Recipient: rfc822; info@servidorfora.com.br
Action: failed
Status: 4.4.1
Diagnostic-Code: smtp; The recipient server did not accept our requests to connect. [servidorfora.com.br 1.2.3.4: timed out]

--F
Content-Type: text/rfc822-headers

Message-ID: <enviado-fora@mscertificados.com.br>

--F--
"""


def test_aviso_de_atraso_nao_tira_o_email():
    d = email_validacao.analisar_devolucao(email.message_from_bytes(GMAIL_ADIADO))
    assert d["destinatarios"] == ["cheia@caixa.exemplo.com.br"] and d["permanente"] is False  # o Gmail ainda está tentando


def test_servidor_que_desistiu_tira_o_email():
    cheia = email_validacao.analisar_devolucao(email.message_from_bytes(GMAIL_CHEIA_DESISTIU))
    assert cheia["permanente"] is True and "caixa de entrada está cheia há dias" in cheia["motivo"]
    fora = email_validacao.analisar_devolucao(email.message_from_bytes(GMAIL_SERVIDOR_FORA))
    assert fora["destinatarios"] == ["info@servidorfora.com.br"] and fora["permanente"] is True
    assert "servidor do e-mail não recebe mensagens" in fora["motivo"]
    assert "<enviado-fora@mscertificados.com.br>" in fora["ids_originais"]
    # recusa por limite de envio ou reputação de quem envia (4.7.x): o endereço existe, não tira
    assert email_validacao.analisar_devolucao(email.message_from_bytes(GMAIL_LIMITE))["permanente"] is False


def test_devolucao_em_que_o_servidor_desistiu_cancela_os_emails(cliente, monkeypatch):
    lead_id, tarefa_id = _lead_com_toque("info@servidorfora.com.br")
    analises = [email_validacao.analisar_devolucao(email.message_from_bytes(b))
                for b in (GMAIL_ADIADO, GMAIL_SERVIDOR_FORA)]
    monkeypatch.setattr(email_imap, "ler_devolucoes", lambda desde, conta=None: analises)
    assert rotinas._ler_devolucoes(None, {}) == 1
    with sessao() as db:
        lead = db.get(Lead, lead_id)
        assert lead.email_invalido and "servidor do e-mail não recebe mensagens" in lead.email_motivo
        assert db.get(Tarefa, tarefa_id).status == "cancelada"
