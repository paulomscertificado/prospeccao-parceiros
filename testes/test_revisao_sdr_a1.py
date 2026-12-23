"""Revisão de 04/12/2026 (passo sdr-a1): número de WhatsApp de "Toda a equipe" só vale para a mesma marca, caixa de
envio recusando a fila automática vira aviso por e-mail, um e-mail ruim não para a leitura das respostas e uma parte com
erro não para a rotina de hora em hora. Nada acessa a internet."""

import email.utils
from datetime import datetime, timedelta
from email.message import EmailMessage

import pytest
from sqlalchemy import select

from app import alertas, arquivo_env, campanhas, config, conexoes, contas_email, mensagens, rotinas
from app.banco import agora, gravar_config, ler_config, ler_config_json, sessao
from app.integracoes import email_imap, email_smtp, whatsapp_leads
from app.leads_servico import criar_lead
from app.modelos import Campanha, ConexaoWhatsApp, ContaEmail, Lead, Mensagem, Oportunidade, Tarefa, Tenant, Usuario
from app.seguranca import criptografar, resumir_senha

PAUSA_PRINCIPAL = "fila_email_pausada_ate:email:principal"
CHAVES = ("enviar_email_automatico", "horas_entre_contatos", "limite_hora_email", PAUSA_PRINCIPAL,
          "sdr_resposta_automatica", "imap_ler_desde", alertas.CAIXAS, alertas.ESTADO, alertas.FALHAS)


@pytest.fixture(autouse=True)
def config_restaurada(cliente, monkeypatch):
    """Devolve as configurações mexidas aqui (mesmo se o teste falhar) e nunca lê o .env do banco."""
    monkeypatch.setattr(arquivo_env, "carregar_do_banco", lambda forcar=False: None)
    with sessao() as db:
        antes = {c: ler_config(db, c) for c in CHAVES}
    yield
    with sessao() as db:
        for chave, valor in antes.items():
            gravar_config(db, chave, valor)


def _admin(db) -> Usuario:
    return db.execute(select(Usuario).where(Usuario.perfil == "admin").order_by(Usuario.id)).scalars().first()


def _ar(db, slug: str) -> int:
    return db.execute(select(Tenant.id).where(Tenant.slug == slug)).scalar()


def _pessoa(db, nome: str, endereco: str, ar: int, perfil: str = "vendedor") -> Usuario:
    u = db.execute(select(Usuario).where(Usuario.email == endereco)).scalars().first()
    if u is None:
        u = Usuario(nome=nome, email=endereco, perfil=perfil, senha_hash=resumir_senha("senhaRevisao123"), tenant_id=ar)
        db.add(u)
        db.flush()
    return u


def _novo_lead(db, nome: str, endereco: str, quem: Usuario | None = None) -> Lead:
    lead, _ = criar_lead(db, {"empresa": nome, "email": endereco, "cidade": "Recife", "estado": "PE"},
                         quem or _admin(db), checar_duplicado=False)
    db.flush()
    return lead


# ---------------------------------------------------------------- WhatsApp: "Toda a equipe" é a equipe da marca

NUMEROS = {"disponivel": True,
           "conexoes": {"principal": {"conectado": True, "tipo": "qr", "estado_codigo": "conectado"}}}


def test_numero_de_toda_a_equipe_vale_so_para_a_mesma_marca(monkeypatch):
    """Antes, com o principal da MS em "Toda a equipe", a campanha de uma pessoa de outra marca sem número conectado
    saía pelo número da MS (as filas rodam sem o filtro da marca) e as respostas chegavam na MS."""
    monkeypatch.setattr(whatsapp_leads, "status", lambda *a, **k: NUMEROS)
    with sessao() as db:
        ms, outra = _ar(db, "ms"), _ar(db, "grupo-certy")
        da_ms = _pessoa(db, "Vendedor da MS (revisão)", "vendedor.a1@exemplo.com.br", ms)
        da_outra = _pessoa(db, "Vendedora da outra marca (revisão)", "vendedora.a1@exemplo.com.br", outra)
        principal = conexoes.garantir_principal(db)
        antes = (principal.compartilhada_todos, principal.compartilhada_com)
        principal.compartilhada_todos, principal.compartilhada_com = True, "[]"
        numero_da_outra = ConexaoWhatsApp(id="revisao-a1-outra-marca", nome="Número da outra marca (teste)",
                                          compartilhada_todos=True, tenant_id=outra)
        outro_da_ms = ConexaoWhatsApp(id="revisao-a1-ms", nome="Outro número da MS (teste)", compartilhada_todos=True,
                                      tenant_id=ms)
        db.add_all([numero_da_outra, outro_da_ms])
        db.flush()
        try:
            assert principal.tenant_id == ms
            assert conexoes.para_enviar(db, da_ms) == "principal"  # a equipe da MS continua usando
            with pytest.raises(conexoes.SemNumero, match="ainda não conectou"):  # a outra marca espera e é avisada
                conexoes.para_enviar(db, da_outra)
            assert conexoes.pode_disparar(da_outra, numero_da_outra)
            assert not conexoes.pode_disparar(da_ms, numero_da_outra)
            # o Admin Master (sem marca) dispara pela MS, como os leads e as campanhas dele: nunca pelo da outra marca
            master = _admin(db)
            assert master.master and master.tenant_id is None
            assert conexoes.pode_disparar(master, outro_da_ms) and not conexoes.pode_disparar(master, numero_da_outra)
        finally:
            principal.compartilhada_todos, principal.compartilhada_com = antes
            db.delete(numero_da_outra)
            db.delete(outro_da_ms)


# ---------------------------------------------------------------- Caixa de envio recusando a fila automática

def test_caixa_recusando_a_fila_vira_aviso_por_email_depois_de_1_hora(monkeypatch):
    """A fila automática não grava "Não saiu" quando a caixa recusa (o toque só espera) e nenhum aviso por e-mail
    disparava: a senha de app revogada deixava as campanhas paradas sem e-mail aos administradores."""
    monkeypatch.setattr(alertas.config, "ALERTAS_LIGADOS", True)
    monkeypatch.setattr(alertas.config, "LICENCAS_READY_URL", "")  # o aviso do Assinador MS não entra aqui
    monkeypatch.setattr(email_smtp, "configurado", lambda: True)
    monkeypatch.setattr(mensagens, "dentro_do_horario", lambda db, momento=None: True)
    monkeypatch.setattr(campanhas, "conta_do_toque", lambda db, t, usuario=None: None)  # tudo pela principal
    quebrada, saidas = {"sim": True}, []

    def enviar(para, assunto, corpo, **k):
        if quebrada["sim"] and not assunto.startswith("[Prospecção]"):  # o aviso aos administradores sai por fora
            raise email_smtp.ErroEmail("O Google recusou a senha de app.")
        saidas.append((para, assunto))
        return f"<a1-{len(saidas)}@teste>"

    monkeypatch.setattr(email_smtp, "enviar", enviar)
    with sessao() as db:
        for chave, valor in (("enviar_email_automatico", "1"), ("horas_entre_contatos", "0"),
                             ("limite_hora_email", "1000"), (PAUSA_PRINCIPAL, ""), (alertas.CAIXAS, {}),
                             (alertas.ESTADO, {}), (alertas.FALHAS, {})):
            gravar_config(db, chave, valor)
        camp = Campanha(nome="Fila com a caixa recusando (revisão)", status="ativa", aprovado_em=agora(),
                        usuario_id=_admin(db).id)
        db.add(camp)
        db.flush()
        lead = _novo_lead(db, "Contabil Caixa Recusando", "dono@caixa-a1.exemplo.com.br")
        db.add(Tarefa(tipo="prospeccao", lead_id=lead.id, canal="email", data=datetime.now().date(), hora="00:00",
                      campanha_id=camp.id, angulo="apresentacao", mensagem="Olá!", assunto="Parceria"))
        camp_id, lead_id = camp.id, lead.id
    inicio = agora()
    chave = "caixa:email:principal"
    try:
        with sessao() as db:
            r = campanhas.processar_fila(db, maximo=1)
            assert r["erros"] == 1 and r["enviados"] == 0
            assert not db.execute(select(Mensagem).where(Mensagem.lead_id == lead_id)).first()  # nada de "Não saiu"
        monkeypatch.setattr(alertas, "agora", lambda: inicio + timedelta(minutes=40))
        alertas.verificar()
        with sessao() as db:
            estado = ler_config_json(db, alertas.ESTADO, {})
            assert chave in estado and not estado[chave]["avisado_em"]  # 40 minutos: ainda esperando confirmar
        # a pausa de 15 minutos acabou, a fila tenta de novo e a caixa continua recusando
        monkeypatch.setattr(alertas, "agora", lambda: inicio + timedelta(minutes=61))
        with sessao() as db:
            gravar_config(db, PAUSA_PRINCIPAL, "")
        with sessao() as db:
            assert campanhas.processar_fila(db, maximo=1)["erros"] == 1
        alertas.verificar()
        with sessao() as db:
            registro = ler_config_json(db, alertas.ESTADO, {})[chave]
            assert registro["avisado_em"] and "recusou a senha de app" in registro["texto"]
            assert abs(datetime.fromisoformat(registro["desde"]) - inicio) < timedelta(minutes=1)  # desde o 1º erro
        assert any("E-mails da fila não estão saindo: o e-mail principal" in assunto for _, assunto in saidas)
        # a caixa voltou: o e-mail sai e o aviso some, com o e-mail de "resolvido"
        quebrada["sim"] = False
        with sessao() as db:
            gravar_config(db, PAUSA_PRINCIPAL, "")
        with sessao() as db:
            assert campanhas.processar_fila(db, maximo=1)["enviados"] == 1
        with sessao() as db:
            assert chave not in alertas.problemas_agora(db)
        antes = len(saidas)
        alertas.verificar()
        assert any("Resolvido: E-mails da fila não estão saindo" in assunto for _, assunto in saidas[antes:])
    finally:
        with sessao() as db:
            db.get(Campanha, camp_id).status = "cancelada"


# ---------------------------------------------------------------- Leitura das respostas por e-mail

class CaixaFalsa:
    """IMAP de mentira (só leitura), com os e-mails brutos na ordem da caixa."""

    def __init__(self, mensagens_brutas):
        self.mensagens = mensagens_brutas

    def __call__(self, *a, **k):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, *a):
        return "OK", []

    def select(self, caixa, readonly=False):
        return "OK", []

    def search(self, charset, *criterios):
        return "OK", [" ".join(str(i + 1) for i in range(len(self.mensagens))).encode()]

    def fetch(self, num, partes):
        bruto = self.mensagens[int(num) - 1]
        if "HEADER.FIELDS" in partes:
            bruto = bruto.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
        return "OK", [(b"1", bruto)]


def _email_bruto(de, assunto, texto, message_id, charset="utf-8") -> bytes:
    """E-mail como chega na caixa: os cabeçalhos vão como estão (acento sem codificar e linha dobrada também)."""
    cab = [f"From: {de}", f"Subject: {assunto}", f"Message-ID: {message_id}",
           f"Date: {email.utils.format_datetime(datetime.now().astimezone())}",
           f"Content-Type: text/plain; charset={charset}"]
    return ("\r\n".join(cab) + "\r\n\r\n" + texto).encode("utf-8")


@pytest.fixture()
def caixa_principal(monkeypatch):
    """A caixa principal configurada para leitura, com a resposta automática ligada; os envios ficam guardados e se
    comportam como o envio de verdade (quebra de linha no assunto dá ValueError)."""
    monkeypatch.setattr(config, "IMAP_HOST", "imap.exemplo.com.br")
    monkeypatch.setattr(config, "IMAP_USUARIO", "caixa@exemplo.com.br")
    monkeypatch.setattr(config, "IMAP_SENHA", "senha-de-teste")
    monkeypatch.setattr(email_imap, "ler_devolucoes", lambda *a, **k: [])
    monkeypatch.setattr(email_smtp, "configurado", lambda: True)
    enviados = []

    def enviar(para, assunto, corpo, **k):
        EmailMessage()["Subject"] = assunto
        enviados.append((para, assunto, k))
        return f"<a1-resposta-{len(enviados)}@teste>"

    monkeypatch.setattr(email_smtp, "enviar", enviar)
    with sessao() as db:
        gravar_config(db, "sdr_resposta_automatica", "1")
        gravar_config(db, "imap_ler_desde", (agora() - timedelta(hours=6)).isoformat())
    return enviados


def test_resposta_com_assunto_dobrado_e_lida_uma_vez_so(caixa_principal, monkeypatch):
    """Assunto comprido sem acento chega dobrado em duas linhas: a resposta automática dava ValueError, a leitura
    parava, e a IA e o aviso ao vendedor se repetiam a cada 5 minutos."""
    with sessao() as db:
        lead_id = _novo_lead(db, "Contabil Assunto Comprido", "dono.a1dobrado@exemplo.com.br").id
    dobrado = "RES: [EXTERNO] Re: Receita recorrente para o seu escritorio de contabilidade\r\n com certificado digital"
    monkeypatch.setattr(email_imap.imaplib, "IMAP4_SSL", CaixaFalsa([
        _email_bruto("Dono <dono.a1dobrado@exemplo.com.br>", dobrado, "Tenho interesse, como funciona?",
                     "<a1-dobrado@cliente>")]))
    assert rotinas.ler_respostas_por_email() == 1
    assert rotinas.ler_respostas_por_email() == 0  # a 2ª leitura não repete
    with sessao() as db:
        entradas = db.execute(select(Mensagem.id_externo).where(Mensagem.lead_id == lead_id,
                                                                Mensagem.direcao == "entrada")).scalars().all()
        assert entradas == ["<a1-dobrado@cliente>"]
        assert len(db.execute(select(Oportunidade).where(Oportunidade.lead_id == lead_id)).scalars().all()) == 1
    para_o_lead = [r for r in caixa_principal if r[0] == "dono.a1dobrado@exemplo.com.br"]
    assert len(para_o_lead) == 1
    assert para_o_lead[0][1].endswith("escritorio de contabilidade com certificado digital")
    assert para_o_lead[0][2]["em_resposta_a"] == "<a1-dobrado@cliente>"


def test_envio_com_quebra_de_linha_no_assunto_junta_a_linha(monkeypatch):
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
            enviados.append(msg)

    monkeypatch.setattr(arquivo_env, "carregar_do_banco", lambda forcar=False: None)
    for nome, valor in (("SMTP_HOST", "smtp.exemplo.com.br"), ("SMTP_PORTA", 587),
                        ("SMTP_USUARIO", "vendas@exemplo.com.br"), ("SMTP_SENHA", "senha-de-teste"),
                        ("SMTP_REMETENTE", "vendas@exemplo.com.br"), ("EMAIL_DOMINIO", "exemplo.com.br")):
        monkeypatch.setattr(config, nome, valor)
    monkeypatch.setattr(email_smtp.smtplib, "SMTP", SMTPFalso)
    email_smtp.enviar("lead@exemplo.com.br", "Re: Receita recorrente\r\n com certificado", "Obrigado!",
                      com_rodape=False)
    assert enviados[0]["Subject"] == "Re: Receita recorrente com certificado"


def test_email_mal_codificado_na_caixa_nao_para_a_leitura(caixa_principal, monkeypatch):
    """Um spam com o assunto mal codificado (charset que não existe, bytes inválidos) parava a leitura da caixa inteira
    por até 3 dias: nem o SAIR dos leads era registrado. Corpo com charset desconhecido e nome com acento sem
    codificar no remetente também derrubavam a leitura."""
    with sessao() as db:
        sair_id = _novo_lead(db, "Contabil Pede Sair", "dono.a1sair@exemplo.com.br").id
        charset_id = _novo_lead(db, "Contabil Charset Estranho", "dono.a1charset@exemplo.com.br").id
        acento_id = _novo_lead(db, "Contabil Nome Com Acento", "dono.a1acento@exemplo.com.br").id
    monkeypatch.setattr(email_imap.imaplib, "IMAP4_SSL", CaixaFalsa([
        _email_bruto("Dono <dono.a1sair@exemplo.com.br>", "Re: Parceria", "SAIR", "<a1-sair@cliente>"),
        _email_bruto("Promo <promo@spam.exemplo.com.br>", "=?x-desconhecido?Q?Promocao?=", "Oferta", "<a1-spam1@spam>"),
        _email_bruto("Promo <promo@spam.exemplo.com.br>", "=?utf-8?B?////?=", "Oferta", "<a1-spam2@spam>"),
        _email_bruto("Promo <promo@spam.exemplo.com.br>", "=?utf-8?B?w?=", "Oferta", "<a1-spam3@spam>"),
        _email_bruto("Dono <dono.a1charset@exemplo.com.br>", "Re: Parceria", "Tenho interesse, como funciona?",
                     "<a1-charset@cliente>", charset="x-desconhecido"),
        _email_bruto("Contabilidade Ação <dono.a1acento@exemplo.com.br>", "Re: Parceria", "Tenho interesse",
                     "<a1-acento@cliente>"),
    ]))
    assert rotinas.ler_respostas_por_email() == 3
    with sessao() as db:
        assert db.get(Lead, sair_id).opt_out
        textos = dict(db.execute(select(Mensagem.lead_id, Mensagem.corpo).where(
            Mensagem.lead_id.in_([charset_id, acento_id]), Mensagem.direcao == "entrada")).all())
        assert textos[charset_id] == "Tenho interesse, como funciona?" and textos[acento_id] == "Tenho interesse"


@pytest.mark.parametrize("bruto, esperado", [
    ("Re: Receita recorrente\r\n com certificado", "Re: Receita recorrente com certificado"),
    ("=?x-desconhecido?Q?Promocao?=", "=?x-desconhecido?Q?Promocao?="),
    ("=?utf-8?B?////?=", "=?utf-8?B?////?="),
    ("=?utf-8?B?w?=", "=?utf-8?B?w?="),
    ("=?utf-8?Q?Certifica=C3=A7=C3=A3o?=", "Certificação"),
])
def test_assunto_sempre_vira_uma_linha_de_texto(bruto, esperado):
    assert email_imap._assunto(bruto) == esperado


def test_caixa_com_problema_nao_para_a_leitura_das_outras(monkeypatch):
    """A linha da leitura de cada caixa não tinha proteção: a caixa principal com problema deixava de ler as caixas das
    pessoas (e as da outra marca). O erro ainda chega ao aviso "Erro repetido" (lançado no fim)."""
    monkeypatch.setattr(email_imap, "configurado", lambda: True)
    monkeypatch.setattr(email_imap, "ler_devolucoes", lambda *a, **k: [])
    monkeypatch.setattr(email_smtp, "configurado", lambda: False)  # sem resposta automática aqui
    with sessao() as db:
        gravar_config(db, "imap_ler_desde", (agora() - timedelta(hours=6)).isoformat())
        dona = _pessoa(db, "Dona da caixa (revisão)", "dona.caixa.a1@exemplo.com.br", _ar(db, "ms"), "funcionario")
        conta = ContaEmail(dono_id=dona.id, endereco="dona.caixa.a1@exemplo.com.br",
                           login="dona.caixa.a1@exemplo.com.br", senha_cripto=criptografar("abcdefghijklmnop"),
                           nome="E-mail da dona (revisão)", ler_respostas=True, **contas_email.GOOGLE)
        db.add(conta)
        db.flush()
        conta_id = conta.id
        lead_id = _novo_lead(db, "Contabil Segunda Caixa", "dono.a1segunda@exemplo.com.br", dona).id

    def ler(emails, enviados=None, ja=None, desde=None, maximo=30, conta=None):
        if conta is None or conta.principal:
            raise RuntimeError("resposta estranha do servidor da caixa principal")
        if conta.id != conta_id:
            return []
        return [{"de": "dono.a1segunda@exemplo.com.br", "assunto": "Re: Parceria", "texto": "Tenho interesse",
                 "message_id": "<a1-segunda-caixa@cliente>", "responde_a": []}]

    monkeypatch.setattr(email_imap, "ler_respostas", ler)
    try:
        with pytest.raises(RuntimeError, match="caixa email:principal"):
            rotinas.ler_respostas_por_email()
        with sessao() as db:
            entradas = db.execute(select(Mensagem.id_externo).where(
                Mensagem.lead_id == lead_id, Mensagem.direcao == "entrada")).scalars().all()
            assert entradas == ["<a1-segunda-caixa@cliente>"]  # a caixa da pessoa foi lida mesmo assim
    finally:
        with sessao() as db:
            c = db.get(ContaEmail, conta_id)
            c.ler_respostas, c.ativa = False, False  # o relógio do sistema não tenta ler esta caixa depois


# ---------------------------------------------------------------- Rotina de hora em hora

def test_rotina_de_hora_em_hora_roda_as_outras_partes_quando_uma_da_erro(monkeypatch):
    """As partes rodavam em sequência, sem proteção: um erro em cima (ex.: o token da API oficial que não abre, que vira
    UnicodeEncodeError no cabeçalho do pedido à Meta) pulava toda hora os feriados, o replanejamento das vagas e as
    limpezas da LGPD."""
    from app import (agente, ars, assertiva, feriados, leads_servico, renovacao, reservas, vagas, vagas_email,
                     vendas_servico)
    from app import whatsapp_oficial

    rodaram = []

    def parte(nome):
        return lambda *a, **k: rodaram.append(nome) or 0

    def modelos_com_erro(db):
        raise UnicodeEncodeError("ascii", "Bearer (não foi possível ler)", 9, 10, "ordinal not in range(128)")

    for modulo, funcao in ((vendas_servico, "processar_vencimentos"), (renovacao, "encerrar_toques"),
                           (renovacao, "limpar_artes"), (campanhas, "finalizar_cadencias"),
                           (reservas, "preencher_reservas_antigas"), (reservas, "liberar_vencidas"),
                           (ars, "preencher_novos"), (leads_servico, "apagar_conversas_antigas"),
                           (feriados, "remarcar"), (vagas, "replanejar"), (vagas_email, "replanejar"),
                           (assertiva, "apagar_antigas"), (agente, "apagar_antigas")):
        monkeypatch.setattr(modulo, funcao, parte(f"{modulo.__name__}.{funcao}"))
    monkeypatch.setattr(whatsapp_oficial, "atualizar_modelos_pendentes", modelos_com_erro)
    with pytest.raises(RuntimeError, match="modelos da API oficial: UnicodeEncodeError"):
        rotinas._rotina_hora()
    assert {"app.feriados.remarcar", "app.vagas.replanejar", "app.vagas_email.replanejar",
            "app.assertiva.apagar_antigas", "app.agente.apagar_antigas", "app.leads_servico.apagar_conversas_antigas",
            "app.reservas.liberar_vencidas", "app.ars.preencher_novos"} <= set(rodaram)
    # o erro continua contando para o aviso "Erro repetido na rotina de hora em hora"
    monkeypatch.setattr(alertas.config, "ALERTAS_LIGADOS", True)
    with sessao() as db:
        gravar_config(db, alertas.FALHAS, {})
    rotinas._passo("rotina_hora", rotinas._rotina_hora)
    with sessao() as db:
        falha = ler_config_json(db, alertas.FALHAS, {})["rotina_hora"]
        assert falha["seguidas"] == 1 and "as outras rodaram" in falha["erro"]
