"""Auditoria de 11/11/2026, P0.2: avisos por e-mail quando algo para (ponte do WhatsApp, número desconectado, rotina
com erro, e-mails falhando, agendador parado, API de licenças do Assinador MS), sem repetir, com lembrete a cada 12 h
e e-mail de "resolvido"."""

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import delete, select

from app import alertas
from app.banco import agora, gravar_config, ler_config, ler_config_json, sessao
from app.modelos import Lead, Mensagem, Notificacao, Tenant, Usuario
from app.seguranca import resumir_senha
from conftest import SENHA, csrf_de


@pytest.fixture()
def caixa(monkeypatch):
    """Liga os avisos (no teste não é nuvem) e guarda os e-mails em vez de enviar."""
    from app.integracoes import email_smtp

    enviados = []
    monkeypatch.setattr(alertas.config, "ALERTAS_LIGADOS", True)
    monkeypatch.setattr(email_smtp, "configurado", lambda: True)
    monkeypatch.setattr(email_smtp, "enviar", lambda para, assunto, corpo, **_: enviados.append((para, assunto, corpo)))
    with sessao() as db:
        gravar_config(db, alertas.ESTADO, {})
        gravar_config(db, alertas.FALHAS, {})
        gravar_config(db, alertas.LICENCAS, {})
    yield enviados
    with sessao() as db:  # não deixa problema aberto para os outros testes
        gravar_config(db, alertas.ESTADO, {})
        gravar_config(db, alertas.FALHAS, {})
        gravar_config(db, alertas.LICENCAS, {})
        gravar_config(db, "wl_status", "")


class _ApiDeLicencasFalsa:
    """Finge a API de licenças do Assinador MS (os testes nunca falam com o servidor de verdade)."""
    URL = "http://127.0.0.1:8040/api/v1/ready"

    def __init__(self):
        self.situacao = "no_ar"
        self.pedidos: list[str] = []

    def get(self, url, **_):
        self.pedidos.append(url)
        if self.situacao == "parada":  # serviço desligado: ninguém atende na porta
            raise httpx.ConnectError("[Errno 111] Connection refused")
        if self.situacao == "lenta":
            raise httpx.ReadTimeout("timed out")
        if self.situacao == "sem_banco":  # o processo responde, mas o banco das licenças não
            return httpx.Response(503, json={"error": {"code": "SERVICE_UNAVAILABLE"}})
        if self.situacao == "pagina":  # 200, mas não é o /ready (outra coisa na porta)
            return httpx.Response(200, text="<html>Bem-vindo</html>")
        return httpx.Response(200, json={"status": "ready"})


@pytest.fixture()
def api_licencas(monkeypatch):
    falsa = _ApiDeLicencasFalsa()
    monkeypatch.setattr(alertas.config, "LICENCAS_READY_URL", falsa.URL)
    monkeypatch.setattr(alertas.httpx, "get", falsa.get)
    return falsa


def _da_api(caixa) -> list:
    return [e for e in caixa if "Assinador MS" in e[1]]


def _relogio(monkeypatch, momento):
    monkeypatch.setattr(alertas, "agora", lambda: momento)


def test_ponte_parada_avisa_uma_vez_lembra_e_avisa_quando_volta(cliente, caixa, monkeypatch):
    monkeypatch.setattr(alertas.config, "WHATSAPP_PONTE", True)
    inicio = agora()
    with sessao() as db:
        gravar_config(db, "wl_status", {"conectado": True, "visto_em": (inicio - timedelta(minutes=20)).isoformat()})
    _relogio(monkeypatch, inicio)
    assert alertas.verificar()["novos"] == 1
    assert caixa[0][0] == "admin@teste.com.br" and "WhatsApp parado: o WhatsApp Leads não responde" in caixa[0][1]
    # desde 18/11/2026 o WhatsApp Leads é o serviço whatsapp-leads do servidor (até 05/12/2026 o aviso mandava ligar o
    # computador e abrir o ligar_nuvem.bat; agora diz para NÃO abrir num computador: test_revisao_sdr_a_conferencia)
    assert "systemctl status whatsapp-leads" in caixa[0][2] and "/whatsapp" in caixa[0][2]
    assert "ligar_nuvem.bat" not in caixa[0][2] and "ligar o computador" not in caixa[0][2]
    assert alertas.verificar()["novos"] == 0 and len(caixa) == 1  # não repete a cada 5 minutos
    _relogio(monkeypatch, inicio + timedelta(hours=12, minutes=1))
    assert alertas.verificar()["lembretes"] == 1 and caixa[-1][1].startswith("[Prospecção] ⚠️ Continua:")
    with sessao() as db:  # o computador voltou
        gravar_config(db, "wl_status", {"conectado": True, "conexoes": {},
                                        "visto_em": (inicio + timedelta(hours=12, minutes=1)).isoformat()})
        assert db.execute(select(Notificacao).where(Notificacao.texto.like("%não responde%"))).first()
    assert alertas.verificar()["resolvidos"] == 1 and "Resolvido" in caixa[-1][1] and "durou" in caixa[-1][2]
    with sessao() as db:
        assert alertas.ativos(db) == []


def test_numero_desconectado_espera_15_minutos(cliente, caixa, monkeypatch):
    monkeypatch.setattr(alertas.config, "WHATSAPP_PONTE", True)
    inicio = agora()
    with sessao() as db:
        lead = Lead(empresa="Aviso Numero Ltda", whatsapp="81973000001")
        db.add(lead)
        db.flush()
        db.add(Mensagem(lead_id=lead.id, canal="whatsapp", corpo="Oi", status="enviada", direcao="saida",
                        conexao="u-aviso", criado_em=inicio - timedelta(days=1)))
        gravar_config(db, "wl_status", {"conectado": True, "visto_em": inicio.isoformat(),
                                        "conexoes": {"principal": {"conectado": True},
                                                     "u-aviso": {"conectado": False, "estado": "Desconectado"},
                                                     "u-sem-uso": {"conectado": False}}})
    _relogio(monkeypatch, inicio)
    assert alertas.verificar()["novos"] == 0  # pode ser só uma queda rápida
    _relogio(monkeypatch, inicio + timedelta(minutes=16))
    with sessao() as db:
        gravar_config(db, "wl_status", {"conectado": True, "visto_em": (inicio + timedelta(minutes=16)).isoformat(),
                                        "conexoes": {"principal": {"conectado": True},
                                                     "u-aviso": {"conectado": False, "estado": "Desconectado"},
                                                     "u-sem-uso": {"conectado": False}}})
    assert alertas.verificar()["novos"] == 1
    assert "WhatsApp desconectado: u-aviso" in caixa[0][1]  # o número sem uso não gera aviso
    assert len(caixa) == 1
    # número que o computador não conhece sai pelo principal: é o principal que precisa estar conectado
    with sessao() as db:
        db.add(Mensagem(lead_id=lead.id, canal="whatsapp", corpo="Oi", status="enviada", direcao="saida",
                        conexao="u-desconhecido", criado_em=inicio - timedelta(days=1)))
        gravar_config(db, "wl_status", {"conectado": True, "visto_em": (inicio + timedelta(minutes=16)).isoformat(),
                                        "conexoes": {"principal": {"conectado": False, "estado": "Desconectado"},
                                                     "u-aviso": {"conectado": True}}})
        problemas = alertas.problemas_agora(db)
        assert "numero:principal" in problemas and "numero:u-desconhecido" not in problemas
        assert "numero:u-aviso" not in problemas


RECUSADA = {"conectado": False, "estado": "Com problema", "estado_codigo": "erro", "motivo": "versao",
            "erro": "o WhatsApp deixou de aceitar a versão deste programa (o WhatsApp Leads)"}
MANDA_CONECTAR = "clicar em Conectar com QR code"


@pytest.mark.parametrize("dados, tem, nao_tem", [
    (RECUSADA,
     ["ler o QR code não resolve", "atualizar o WhatsApp Leads", "não clicar em Pausar, Desligar nem Remover",
      "volta sozinho"], [MANDA_CONECTAR]),
    ({"estado": "Conectando...", "estado_codigo": "conectando"},
     ["a conexão caiu e ainda não voltou", "tenta de novo sozinho", "Não precisa ler o QR code"], [MANDA_CONECTAR]),
    ({"estado": "Com problema", "estado_codigo": "erro", "erro": "o WhatsApp bloqueou este número. Pare os envios."},
     ["Motivo: o WhatsApp bloqueou este número. Pare os envios. As mensagens", "seguir o que diz o motivo"],
     [MANDA_CONECTAR]),
    ({"estado": "Desconectado", "estado_codigo": "desconectado", "erro": "o WhatsApp foi desligado pelo celular"},
     ["Motivo: o WhatsApp foi desligado pelo celular. As mensagens", "no cartão deste número, " + MANDA_CONECTAR], []),
    ({"estado": "Desconectado", "estado_codigo": "desconectado", "erro": ""},
     ["está desconectado. As mensagens", MANDA_CONECTAR], ["Motivo"]),
    ({"estado": "Aguardando leitura do QR code", "estado_codigo": "aguardando_qr"}, [MANDA_CONECTAR], ["Motivo"]),
    ({}, ["está desconectado. As mensagens", MANDA_CONECTAR], ["Motivo", "None"]),  # versão antiga do WhatsApp Leads
], ids=["versao", "conectando", "bloqueado", "desligado_no_celular", "pausado", "qr_code", "sem_dados"])
def test_numero_desconectado_diz_o_motivo_certo(dados, tem, nao_tem):
    """E só manda ler o QR code quando é isso mesmo."""
    titulo, texto = alertas._numero_desconectado("WhatsApp de Teste", {"conectado": False, **dados})
    assert titulo.startswith("WhatsApp desconectado: WhatsApp de Teste")
    assert ("programa desatualizado" in titulo) == (dados.get("motivo") == "versao")
    assert texto.startswith('O número "WhatsApp de Teste" está desconectado') and texto.count("O que fazer: ") == 1
    assert [t for t in tem if t not in texto] == [] and [t for t in nao_tem if t in texto] == [] and ".." not in texto


def test_versao_recusada_pelo_whatsapp_no_email_e_no_sininho(cliente, caixa, monkeypatch):
    """21/12/2026: o WhatsApp deixou de aceitar a versão do programa, e o aviso mandou ler o QR code sem precisar."""
    monkeypatch.setattr(alertas.config, "WHATSAPP_PONTE", True)
    inicio = agora()

    def situacao(minutos, dados):
        momento = inicio + timedelta(minutes=minutos)
        with sessao() as db:
            gravar_config(db, "wl_status", {"conectado": True, "visto_em": momento.isoformat(),
                                            "conexoes": {"principal": {"conectado": True},
                                                         "u-aviso": {"conectado": True}, "u-versao": dados}})
        _relogio(monkeypatch, momento)
        return alertas.verificar()

    with sessao() as db:
        lead = Lead(empresa="Aviso Versao Ltda", whatsapp="81973000002")
        db.add(lead)
        db.flush()
        db.add(Mensagem(lead_id=lead.id, canal="whatsapp", corpo="Oi", status="enviada", direcao="saida",
                        conexao="u-versao", criado_em=inicio - timedelta(days=1)))
    assert situacao(0, RECUSADA)["novos"] == 0 and situacao(16, RECUSADA)["novos"] == 1
    _, assunto, corpo = caixa[-1]
    assert assunto.endswith("⚠️ WhatsApp desconectado: u-versao (programa desatualizado)")
    assert "ler o QR code não resolve" in corpo and MANDA_CONECTAR not in corpo and "/whatsapp" in corpo
    with sessao() as db:
        assert db.execute(select(Notificacao).where(Notificacao.texto.like("%u-versao (programa desat%"))).first()
    assert situacao(17, {"conectado": True})["resolvidos"] == 1
    assert "✅ Resolvido: WhatsApp desconectado: u-versao" in caixa[-1][1]


@pytest.fixture()
def admins(cliente):
    """Um administrador da AR MS e um de outra marca, para os avisos que são só da MS. {marca: (id, e-mail)}."""
    with sessao() as db:
        ids = {slug: id_ for id_, slug in db.execute(select(Tenant.id, Tenant.slug))}
        pessoas = {marca: Usuario(nome=f"Admin prazo {marca}", email=f"prazo.{marca}@teste.com.br", perfil="admin",
                                  senha_hash=resumir_senha(SENHA), tenant_id=ids[marca])
                   for marca in ("ms", "grupo-certy")}
        db.add_all(pessoas.values())
        db.flush()
        criados = {marca: (p.id, p.email) for marca, p in pessoas.items()}
    yield criados
    with sessao() as db:
        so_eles = [id_ for id_, _ in criados.values()]
        db.execute(delete(Notificacao).where(Notificacao.usuario_id.in_(so_eles)))
        db.execute(delete(Usuario).where(Usuario.id.in_(so_eles)))


def test_versao_do_whatsapp_leads_perto_de_vencer(cliente, caixa, admins, monkeypatch):
    """O WhatsApp recusa as versões antigas do WhatsApp Leads sem avisar (21/12/2026). Com a data que ele estima: aviso
    3 semanas antes, só para a MS, lembrete por semana (não de 12 em 12 h) e "resolvido" quando chega a versão nova."""
    monkeypatch.setattr(alertas.config, "WHATSAPP_PONTE", True)
    monkeypatch.setattr(alertas.config, "WHATSAPP_PONTE_TOKEN", "token-prazo")
    vence = (agora() + timedelta(days=60)).replace(hour=0, minute=0, second=0, microsecond=0)
    comeca = vence - timedelta(days=21)

    def informa(data, **conexoes):  # pela rota de verdade: o SDR só guarda os campos de api.CAMPOS_STATUS
        status = {"conectado": True, "conexoes": conexoes, "versao_vence_em": f"{data:%Y-%m-%d}"}
        assert cliente.post("/api/ponte/troca", headers={"x-token": "token-prazo"},
                            json={"status": status}).status_code == 200

    def saiu_em(momento) -> list:  # os e-mails deste aviso que saíram na conferência daquele momento
        antes = len(caixa)
        _relogio(monkeypatch, momento)
        alertas.verificar()
        return [e for e in caixa[antes:] if "O WhatsApp Leads " in e[1]]  # "WhatsApp parado: o WhatsApp Leads..." não

    informa(vence)
    assert saiu_em(comeca - timedelta(minutes=5)) == []
    avisos = saiu_em(comeca)
    with sessao() as db:
        master = db.execute(select(Usuario.email).where(Usuario.master.is_(True))).scalars().first()
        no_sino = set(db.execute(select(Notificacao.usuario_id).where(
            Notificacao.texto == f"⚠️ O WhatsApp Leads precisa ser atualizado até {vence:%d/%m}")).scalars())
        na_tela = {marca: {p["chave"] for p in alertas.ativos(db, db.get(Usuario, id_).tenant_id)}
                   for marca, (id_, _) in admins.items()}
    para = {destino for destino, _, _ in avisos}
    assert master in para and admins["ms"][1] in para and admins["grupo-certy"][1] not in para
    assert admins["ms"][0] in no_sino and admins["grupo-certy"][0] not in no_sino
    assert "versao" in na_tela["ms"] and "versao" not in na_tela["grupo-certy"]
    _, assunto, corpo = avisos[0]
    assert assunto == f"[Prospecção] ⚠️ O WhatsApp Leads precisa ser atualizado até {vence:%d/%m}"
    assert "aviso antecipado" in corpo and f"{vence:%d/%m/%Y} (estimativa" in corpo and "antes dessa data" in corpo
    # o último sinal da ponte já ficou para trás neste relógio: com ela parada, o aviso não pode virar "resolvido"
    assert any("WhatsApp parado" in a for _, a, _ in caixa)
    assert saiu_em(comeca + timedelta(hours=12, minutes=5)) == []
    lembrete = saiu_em(comeca + timedelta(days=7))
    assert lembrete and lembrete[0][1].startswith("[Prospecção] ⚠️ Continua: ")
    assert lembrete[0][2].startswith("O primeiro aviso saiu há 7 dias.")
    assert saiu_em(comeca + timedelta(days=13, hours=23)) == []  # o próximo, só com mais uma semana inteira
    # o WhatsApp recusou antes da data estimada: o lembrete não pode dizer que ainda há prazo
    informa(vence, u9={"motivo": "versao", "estado_codigo": "erro"})
    _, assunto, corpo = saiu_em(comeca + timedelta(days=14))[0]
    assert assunto.endswith("O WhatsApp Leads precisa ser atualizado agora")
    assert "já foi recusada" in corpo and "aviso antecipado" not in corpo and f"{vence:%d/%m}" not in corpo
    informa(vence, u9={"motivo": "", "estado_codigo": "conectado"})
    _, assunto, corpo = saiu_em(vence)[0]  # chegou a data e ninguém atualizou
    assert assunto.endswith("O WhatsApp Leads precisa ser atualizado agora")
    assert "aviso antecipado" not in corpo and f"era {vence:%d/%m/%Y}" in corpo and "Se isso acontecer" in corpo
    informa(vence + timedelta(days=60))  # atualizaram: a versão nova vale até outra data
    _, assunto, corpo = saiu_em(vence + timedelta(days=1))[0]
    assert assunto == "[Prospecção] ✅ Resolvido: O WhatsApp Leads foi atualizado"  # no sino só sai o título
    assert "Conectar com QR code" in corpo and "durou" not in corpo  # nada tinha parado
    assert saiu_em(vence + timedelta(days=2)) == []


def test_aviso_semanal_com_o_envio_fora_do_ar_tenta_de_novo_em_12_h(cliente, caixa, monkeypatch):
    """Esperar o lembrete da semana seguinte tiraria 7 dos 21 dias do prazo."""
    from app.integracoes import email_smtp

    monkeypatch.setattr(alertas.config, "WHATSAPP_PONTE", True)
    vence = (agora() + timedelta(days=60)).replace(hour=0, minute=0, second=0, microsecond=0)
    with sessao() as db:
        gravar_config(db, "wl_status", {"versao_vence_em": f"{vence:%Y-%m-%d}"})

    def fora_do_ar(*_, **__):
        raise email_smtp.ErroEmail("fora do ar")

    def avisos_apos(horas) -> int:
        antes = len(caixa)
        _relogio(monkeypatch, vence - timedelta(days=21) + timedelta(hours=horas))
        alertas.verificar()
        return len([e for e in caixa[antes:] if "O WhatsApp Leads " in e[1]])

    with monkeypatch.context() as m:
        m.setattr(email_smtp, "enviar", fora_do_ar)
        assert avisos_apos(0) == 0
    with sessao() as db:
        assert "versao" in {p["chave"] for p in alertas.ativos(db)}  # o aviso abriu, só o e-mail não saiu
    assert avisos_apos(11) == 0 and avisos_apos(12) > 0
    assert avisos_apos(24) == 0 and avisos_apos(12 + 7 * 24) > 0  # saiu: volta ao ritmo de uma semana


@pytest.mark.parametrize("data", [None, "", "sem data", "2099-01-01", "2099-01-01T00:00:00+00:00"])
def test_versao_sem_data_ou_longe_de_vencer_nao_avisa(cliente, data):
    """WhatsApp Leads antigo não informa a data."""
    with sessao() as db:
        assert alertas._versao_vencendo(db, {"versao_vence_em": data}, agora()) == {}
        assert alertas._versao_vencendo(db, {}, agora()) == {}


def test_rotina_com_erro_seguido_e_emails_falhando(cliente, caixa):
    for _ in range(2):
        alertas.falhou("fila_email", RuntimeError("SMTP recusou a senha"))
    assert alertas.verificar()["novos"] == 0  # 2 falhas ainda não avisam
    alertas.falhou("fila_email", RuntimeError("SMTP recusou a senha"))
    assert alertas.verificar()["novos"] == 1
    assert "Erro repetido na fila de e-mails" in caixa[-1][1] and "SMTP recusou a senha" in caixa[-1][2]
    alertas.funcionou("fila_email")
    assert alertas.verificar()["resolvidos"] == 1

    with sessao() as db:
        lead = Lead(empresa="Aviso Email Falha Ltda", email="x@aviso-falha.com.br")
        db.add(lead)
        db.flush()
        for _ in range(5):
            db.add(Mensagem(lead_id=lead.id, canal="email", corpo="Oi", status="falhou", direcao="saida"))
    assert alertas.verificar()["novos"] == 1 and "E-mails da fila não estão saindo" in caixa[-1][1]
    with sessao() as db:
        for m in db.execute(select(Mensagem).where(Mensagem.lead_id == lead.id)).scalars():
            m.status = "enviada"


def test_a_ia_do_sdr_core_avisa_uma_vez_e_leva_a_chave(cliente, caixa, monkeypatch):
    """O agente do balão só tenta a IA quando alguém pergunta: sem o lembrete de 12 em 12 h, que ficaria vindo para
    sempre depois da última pergunta (23/12/2026)."""
    for _ in range(3):
        alertas.falhou("agente_ia", RuntimeError("acabaram os créditos ou o limite de gasto da conta da IA"))
    assert alertas.verificar()["novos"] == 1
    assert "SDR Core" in caixa[-1][1] and "créditos" in caixa[-1][2] and "platform.claude.com" in caixa[-1][2]
    assert "aba=integracoes#chave-agente" in caixa[-1][2] and "journalctl" not in caixa[-1][2]
    enviados, daqui_a_dois_dias = len(caixa), agora() + timedelta(days=2)
    monkeypatch.setattr(alertas, "agora", lambda: daqui_a_dois_dias)
    alertas.verificar()
    assert not any("SDR Core" in assunto for _, assunto, _ in caixa[enviados:])
    alertas.funcionou("agente_ia")
    assert alertas.verificar()["resolvidos"] == 1


def test_agendador_parado_avisa_quando_volta(cliente, caixa, monkeypatch):
    inicio = agora()
    with sessao() as db:
        gravar_config(db, alertas.ULTIMA_RODADA, (inicio - timedelta(hours=19)).isoformat(timespec="seconds"))
    _relogio(monkeypatch, inicio)
    alertas.marcar_rodada()
    assert "agendador ficou parado" in caixa[-1][1] and "19 h" in caixa[-1][2]
    alertas.marcar_rodada()  # rodada seguinte (1 minuto depois): nada de novo
    assert len(caixa) == 1
    with sessao() as db:
        assert ler_config(db, alertas.ULTIMA_RODADA).startswith(inicio.isoformat()[:16])


def test_tela_mostra_os_avisos_e_manda_teste(cliente, caixa):
    pagina = cliente.get("/configuracoes?aba=integracoes").text
    assert "Avisos de problema por e-mail" in pagina and "admin@teste.com.br" in pagina
    r = cliente.post("/configuracoes/alertas/teste", data={"csrf": csrf_de(pagina)})
    assert "E-mail de teste enviado para admin@teste.com.br" in r.text
    assert caixa[-1][1] == "[Prospecção] Teste dos avisos de problema"
    with sessao() as db:  # lista própria em Configurações
        gravar_config(db, "alertas_emails", "maria@exemplo.com.br; paulo@exemplo.com.br")
        assert alertas.destinatarios(db) == ["maria@exemplo.com.br", "paulo@exemplo.com.br"]
        gravar_config(db, "alertas_emails", "")


# ---------------------------------------------------------------- API de licenças do Assinador MS (26/11/2026)

def test_api_de_licencas_caiu_avisa_so_a_ms_e_avisa_quando_volta(cliente, caixa, api_licencas, monkeypatch):
    """A API de licenças (mesmo servidor) parou: aviso só na 2ª conferência seguida sem resposta, só para a MS (Admin
    Master e administradores da AR MS; o de outra AR não recebe nem vê), sem repetir a cada 5 minutos, lembrete em 12 h
    e e-mail quando volta."""
    with sessao() as db:
        ids = {slug: id_ for id_, slug in db.execute(select(Tenant.id, Tenant.slug))}
        certy = Usuario(nome="Admin licencas Certy", email="licencas.admin@grupocerty.com.br", perfil="admin",
                        senha_hash=resumir_senha(SENHA), tenant_id=ids["grupo-certy"])
        ms = Usuario(nome="Admin licencas MS", email="licencas.admin@ms.com.br", perfil="admin",
                     senha_hash=resumir_senha(SENHA), tenant_id=ids["ms"])
        db.add_all([certy, ms])
        db.flush()
        id_certy, id_ms = certy.id, ms.id
        master = db.execute(select(Usuario.email).where(Usuario.master.is_(True))).scalars().first()
    try:
        inicio = agora()
        _relogio(monkeypatch, inicio)
        alertas.verificar()  # no ar: nada
        api_licencas.situacao = "parada"
        alertas.verificar()  # 1ª conferência sem resposta: pode ser só uma reinicialização
        assert not _da_api(caixa)
        with sessao() as db:
            contagem = ler_config_json(db, alertas.LICENCAS, {})
            assert contagem["seguidas"] == 1 and contagem["erro"] == "o serviço não atende: parece parado"
            assert "licencas" not in {a["chave"] for a in alertas.ativos(db)}

        _relogio(monkeypatch, inicio + timedelta(minutes=5))
        api_licencas.situacao = "sem_banco"
        assert alertas.verificar()["novos"] >= 1  # 2ª seguida: avisa
        avisos = _da_api(caixa)
        assert avisos and all("Assinador MS: o servidor de licenças não responde" in a for _, a, _ in avisos)
        corpo = avisos[0][2]
        assert f"Desde {inicio:%d/%m às %H:%M}" in corpo and "erro 503" in corpo and "72 horas" in corpo
        assert "assinador-licencas" in corpo and "/configuracoes?aba=integracoes#avisos" in corpo
        para = {destino for destino, _, _ in avisos}
        assert master in para and "licencas.admin@ms.com.br" in para
        assert "licencas.admin@grupocerty.com.br" not in para  # outra AR não recebe
        with sessao() as db:
            no_sino = set(db.execute(select(Notificacao.usuario_id).where(
                Notificacao.texto.like("%servidor de licenças%"))).scalars())
            assert id_ms in no_sino and id_certy not in no_sino
            aberto = next(a for a in alertas.ativos(db) if a["chave"] == "licencas")
            assert aberto["ar"] == ids["ms"] and aberto["avisado_em"]
            assert "licencas" in {a["chave"] for a in alertas.ativos(db, ids["ms"])}
            assert "licencas" not in {a["chave"] for a in alertas.ativos(db, ids["grupo-certy"])}  # nem na tela

        _relogio(monkeypatch, inicio + timedelta(minutes=10))
        alertas.verificar()  # continua fora: nada de repetir a cada 5 minutos
        assert len(_da_api(caixa)) == len(avisos)
        _relogio(monkeypatch, inicio + timedelta(hours=12, minutes=6))
        alertas.verificar()
        lembretes = _da_api(caixa)[len(avisos):]
        assert lembretes and all("⚠️ Continua: Assinador MS" in a for _, a, _ in lembretes)

        api_licencas.situacao = "no_ar"  # voltou
        _relogio(monkeypatch, inicio + timedelta(hours=12, minutes=11))
        antes = len(_da_api(caixa))
        assert alertas.verificar()["resolvidos"] >= 1
        resolvidos = _da_api(caixa)[antes:]
        assert resolvidos and all("✅ Resolvido: Assinador MS" in a for _, a, _ in resolvidos)
        assert "durou 12 h 11 min" in resolvidos[0][2]
        assert "licencas.admin@grupocerty.com.br" not in {destino for destino, _, _ in resolvidos}
        with sessao() as db:
            assert not ler_config_json(db, alertas.LICENCAS, {})
            assert "licencas" not in {a["chave"] for a in alertas.ativos(db)}
        total = len(_da_api(caixa))
        alertas.verificar()  # no ar de novo: nada
        assert len(_da_api(caixa)) == total
        assert set(api_licencas.pedidos) == {api_licencas.URL}  # só o endereço configurado
    finally:
        with sessao() as db:  # tira as pessoas do teste (e os avisos do sino delas)
            db.execute(delete(Notificacao).where(Notificacao.usuario_id.in_([id_certy, id_ms])))
            db.execute(delete(Usuario).where(Usuario.id.in_([id_certy, id_ms])))


def test_api_de_licencas_uma_falha_so_nao_avisa(cliente, caixa, api_licencas):
    """Uma conferência sem resposta e a seguinte no ar (ex.: a API reiniciando na publicação): nenhum e-mail."""
    for situacao, erro in (("pagina", "respondeu algo inesperado"), ("lenta", "não respondeu em 10 segundos")):
        api_licencas.situacao = situacao
        alertas.verificar()
        with sessao() as db:
            contagem = ler_config_json(db, alertas.LICENCAS, {})
            assert contagem["seguidas"] == 1 and contagem["erro"] == erro
        api_licencas.situacao = "no_ar"
        alertas.verificar()
        with sessao() as db:
            assert not ler_config_json(db, alertas.LICENCAS, {})  # a contagem recomeça
    assert not _da_api(caixa)  # nem aviso nem "resolvido"


def test_api_de_licencas_fora_do_servidor_nao_confere(cliente, caixa, api_licencas, monkeypatch):
    """Sem o endereço (computador local, testes): não pergunta nada a ninguém."""
    monkeypatch.setattr(alertas.config, "LICENCAS_READY_URL", "")
    api_licencas.situacao = "parada"
    with sessao() as db:
        assert alertas.conferir_licencas(db) is None
    alertas.verificar()
    alertas.verificar()
    assert api_licencas.pedidos == [] and not _da_api(caixa)
