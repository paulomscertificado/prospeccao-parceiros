"""Revisão sdr-d2 (05/12/2026): rede.

- O servidor só abre endereços da internet (app/rede.py): o site de um lead (pesquisa e enriquecimento), cada
  redirecionamento e o link de contato dele, e o servidor de e-mail digitado na tela E-mail ("Outro provedor"), ao
  salvar e de novo a cada conexão. Nada deste servidor nem da rede interna; Gmail e servidores de verdade passam.
- Falha passageira do DNS (SERVFAIL, REFUSED) não marca o e-mail do lead como inexistente nem fica guardada.
- As rotas que falam com a CNPJá, a Assertiva, a Meta ou enviam testes não travam as outras telas (rodam fora do laço
  de eventos), e o "Buscar agora" das Empresas novas desliga o botão depois do clique.

Nenhum teste consulta o DNS de verdade: os nomes vêm de um DNS de mentira, e a faixa 203.0.113.0/24 (reservada para
exemplos) faz o papel da internet.
"""

import asyncio
import http.server
import ipaddress
import socket
import threading
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import (arquivo_env, assertiva, contas_email, email_validacao, empresas_novas, pesquisa, prospeccao, rede,
                 renovacao, whatsapp_oficial)
from app.banco import sessao
from app.integracoes import dns_email, email_imap, email_smtp, whatsapp_cloud
from app.main import app
from app.modelos import ContaEmail, Usuario
from app.seguranca import limite_pedidos, resumir_senha
from conftest import SENHA, csrf_de

INTERNET_DE_MENTIRA = ipaddress.ip_network("203.0.113.0/24")
DNS = {
    "www.escritorio-modelo.com.br": ["203.0.113.10"],
    "escritorio-modelo.com.br": ["203.0.113.10"],
    "smtp.exemplo.com.br": ["203.0.113.20"],
    "imap.exemplo.com.br": ["203.0.113.21"],
    "interno.exemplo.com.br": ["127.0.0.1"],          # o nome leva a este servidor
    "intranet.exemplo.com.br": ["10.0.0.7"],          # rede interna
    "misto.exemplo.com.br": ["203.0.113.30", "192.168.0.10"],  # um da internet e um de dentro: não passa
    "v6interno.exemplo.com.br": ["::1"],
    "metadados.exemplo.com.br": ["169.254.169.254"],  # endereço interno das nuvens
    "www.interno-modelo.com.br": ["127.0.0.1"],
    "interno-modelo.com.br": ["127.0.0.1"],
}
NAO_SAO_DA_INTERNET = ("127.1", "0x7f.0.0.1", "interno.exemplo.com.br", "intranet.exemplo.com.br",
                       "misto.exemplo.com.br", "v6interno.exemplo.com.br", "metadados.exemplo.com.br",
                       "nao-existe.exemplo.com.br")
HTML = {"content-type": "text/html; charset=utf-8"}


@pytest.fixture()
def dns(monkeypatch):
    """DNS de mentira: os nomes da tabela e os números escritos direto (também 127.1 e 0x7f.0.0.1, que o Linux
    entende como 127.0.0.1)."""
    tabela = {nome: list(ips) for nome, ips in DNS.items()}

    def enderecos(host):
        if host in tabela:
            return set(tabela[host])
        try:
            return {socket.inet_ntoa(socket.inet_aton(host))}
        except OSError:
            pass
        try:
            return {str(ipaddress.ip_address(host))}
        except ValueError:
            raise socket.gaierror(socket.EAI_NONAME, "nome não encontrado (DNS de mentira)") from None

    da_internet = rede._da_internet
    monkeypatch.setattr(rede, "_enderecos", enderecos)
    monkeypatch.setattr(rede, "_da_internet",
                        lambda ip: ipaddress.ip_address(ip) in INTERNET_DE_MENTIRA or da_internet(ip))
    return tabela


def _fora_do_laco() -> bool:
    """Roda numa thread de trabalho, fora do laço de eventos que atende as telas."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return True
    return False


def _entrar(email: str) -> TestClient:
    for chave in list(limite_pedidos._eventos):
        limite_pedidos.zerar(chave)
    c = TestClient(app)
    c.post("/login", data={"csrf": csrf_de(c.get("/login").text), "email": email, "senha": SENHA})
    return c


PESSOAS_DO_TESTE: set[str] = set()


def _pessoa(email: str, perfil: str, empresa: str = "") -> int:
    PESSOAS_DO_TESTE.add(email)
    with sessao() as db:
        u = db.execute(select(Usuario).where(Usuario.email == email)).scalars().first()
        if u is None:
            u = Usuario(nome=f"Rede {perfil}", email=email, perfil=perfil, senha_hash=resumir_senha(SENHA),
                        empresa_nome=empresa)
            db.add(u)
            db.flush()
        return u.id


@pytest.fixture(autouse=True)
def _pessoas_inativas_no_fim():
    """Quem o teste criou fica inativo no fim: um admin ativo vira destinatário dos avisos por e-mail dos outros
    testes (test_alertas conta os e-mails do WhatsApp Leads parado)."""
    yield
    if PESSOAS_DO_TESTE:
        with sessao() as db:
            for u in db.execute(select(Usuario).where(Usuario.email.in_(PESSOAS_DO_TESTE))).scalars():
                u.ativo = False
        PESSOAS_DO_TESTE.clear()


# ---------------------------------------------------------------- a conferência (app/rede.py)

def test_so_enderecos_da_internet_passam(dns):
    for host in ("www.escritorio-modelo.com.br", "SMTP.Exemplo.com.br.", "203.0.113.5"):
        assert rede.host_publico(host), host
    for host in NAO_SAO_DA_INTERNET + ("", "localhost", "LocalHost", "servidor.local", "api.internal", "x.localhost",
                                       "2130706433", "10.0.0.5", "172.16.0.1", "192.168.1.1", "0.0.0.0", "::1"):
        assert not rede.host_publico(host), host


def test_numero_escrito_direto_e_recusado_sem_consultar_o_dns():
    """Sem o DNS de mentira: o sistema devolve o próprio número, sem perguntar a ninguém."""
    for host in ("127.0.0.1", "10.0.0.5", "192.168.0.1", "169.254.169.254", "0.0.0.0", "::1", "::ffff:127.0.0.1",
                 "fc00::5", "fe80::1"):
        assert not rede.host_publico(host), host
    assert not rede._da_internet("::ffff:10.0.0.5")  # o IPv4 de dentro escrito como IPv6


# ---------------------------------------------------------------- o site do lead

class _ServicoDeDentro(http.server.BaseHTTPRequestHandler):
    """Um serviço que só deveria ser aberto de dentro do servidor."""

    pedidos: list = []

    def do_GET(self):
        _ServicoDeDentro.pedidos.append(self.path)
        corpo = ('<html><body><a href="https://www.instagram.com/painel_interno">x</a> Painel interno: empresa, '
                 "empresa, empresa</body></html>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, *a):
        pass


@pytest.fixture()
def servico_de_dentro():
    _ServicoDeDentro.pedidos = []
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ServicoDeDentro)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{servidor.server_address[1]}/"
    finally:
        servidor.shutdown()
        servidor.server_close()


def test_site_do_lead_no_proprio_servidor_nao_e_aberto(servico_de_dentro):
    assert prospeccao.dados_do_site(servico_de_dentro) == {}
    assert pesquisa.ler_site(servico_de_dentro) == {}
    assert _ServicoDeDentro.pedidos == []  # o pedido nem saiu


@pytest.fixture()
def sites(monkeypatch, dns):
    """A internet de mentira (httpx.MockTransport): cada pedido que chegou a ela fica em .pedidos."""
    pedidos, paginas = [], {}

    def responder(pedido: httpx.Request) -> httpx.Response:
        url = str(pedido.url.copy_with(path=pedido.url.path))  # "http://site" vira "http://site/", como o pedido sai
        pedidos.append(url)
        status, cabecalhos, texto = paginas.get(url, (404, HTML, "não achei"))
        return httpx.Response(status, headers=cabecalhos, text=texto)

    class Cliente(httpx.Client):
        def __init__(self, *a, **k):
            super().__init__(*a, transport=httpx.MockTransport(responder), **k)

    monkeypatch.setattr(httpx, "Client", Cliente)
    return SimpleNamespace(pedidos=pedidos, paginas=paginas, dns=dns)


SITE = "http://www.escritorio-modelo.com.br/"


def test_site_de_verdade_continua_lido(sites):
    sites.paginas["http://escritorio-modelo.com.br/"] = (301, {"location": SITE}, "")
    sites.paginas[SITE] = (200, HTML, '<a href="https://www.instagram.com/escritorio_modelo">ig</a> '
                                      '<a href="/contato">Contato</a>')
    sites.paginas[SITE + "contato"] = (200, HTML, '<a href="https://www.linkedin.com/company/escritorio-modelo">x</a>')
    achados = prospeccao.dados_do_site("http://escritorio-modelo.com.br")  # redireciona para o www
    assert achados["instagram"] == "@escritorio_modelo"
    assert achados["linkedin"] == "https://www.linkedin.com/company/escritorio-modelo"
    assert pesquisa.ler_site(SITE)["paginas"] == [SITE.rstrip("/"), SITE + "contato"]
    sites.paginas["https://www.escritorio-modelo.com.br/"] = (200, HTML, "<title>Escritório Modelo</title>")
    assert (prospeccao.descobrir_site("Escritório Modelo", "contato@escritorio-modelo.com.br")
            == "https://www.escritorio-modelo.com.br")


def test_redirecionamento_para_dentro_nao_e_seguido(sites):
    for destino in ("http://127.0.0.1:8080/painel", "http://interno.exemplo.com.br/", "http://10.0.0.7/admin",
                    "http://[::1]:5432/", "file:///etc/passwd"):
        sites.pedidos.clear()
        sites.paginas[SITE] = (302, {"location": destino}, "")
        assert prospeccao.dados_do_site(SITE) == {}, destino
        assert pesquisa.ler_site(SITE) == {}, destino
        assert sites.pedidos == [SITE, SITE], destino  # só o site do lead; o destino de dentro, nunca


def test_link_de_contato_e_paginas_que_levam_para_dentro_nao_sao_abertos(sites):
    sites.paginas[SITE] = (200, HTML, '<a href="https://www.instagram.com/escritorio_modelo">ig</a> '
                                      '<a href="http://interno.exemplo.com.br/contato">Contato</a> '
                                      '<a href="/sobre">Sobre</a>')
    sites.paginas["http://interno.exemplo.com.br/contato"] = (
        200, HTML, '<a href="https://www.linkedin.com/company/segredo-interno">x</a>')
    sites.paginas[SITE + "sobre"] = (302, {"location": "http://10.0.0.7/admin"}, "")
    achados = prospeccao.dados_do_site(SITE)
    assert achados == {"instagram": "@escritorio_modelo"}  # a página inicial, sem o "contato" de dentro
    lido = pesquisa.ler_site(SITE)
    assert lido["paginas"] == [SITE.rstrip("/")]
    assert not any(p.startswith(("http://interno.", "http://10.")) for p in sites.pedidos), sites.pedidos


def test_descobrir_site_nao_abre_dominio_que_leva_para_dentro(sites):
    for url in ("https://www.interno-modelo.com.br/", "https://interno-modelo.com.br/",
                "http://www.interno-modelo.com.br/"):
        sites.paginas[url] = (200, HTML, "<title>Interno Modelo</title>")
    assert prospeccao.descobrir_site("Interno Modelo", "contato@interno-modelo.com.br") == ""
    assert sites.pedidos == []


# ---------------------------------------------------------------- o servidor de e-mail ("Outro provedor")

@pytest.fixture()
def caixas(monkeypatch, dns):
    """O envio e a leitura de e-mail de mentira: guardam cada conexão que o sistema tentou."""
    conexoes = {"smtp": [], "imap": []}

    class Smtp:
        def __init__(self, host, porta, **k):
            conexoes["smtp"].append((host, porta))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, **k):
            pass

        def login(self, *a):
            pass

        def send_message(self, msg):
            pass

    def imap(servidor, porta, **k):
        conexoes["imap"].append((servidor, porta))
        raise ConnectionRefusedError(111, "Connection refused (detalhe do sistema)")

    monkeypatch.setattr(arquivo_env, "carregar_do_banco", lambda forcar=False: None)
    monkeypatch.setattr(email_smtp.smtplib, "SMTP", Smtp)
    monkeypatch.setattr(email_smtp.smtplib, "SMTP_SSL", Smtp)
    monkeypatch.setattr(email_imap.imaplib, "IMAP4_SSL", imap)
    monkeypatch.setattr(dns_email, "_mx", lambda dominio: [])
    monkeypatch.setattr(dns_email, "_txt", lambda nome: [])
    return conexoes


def _salvar(c: TestClient, **dados):
    return c.post("/email/minha", data={"csrf": csrf_de(c.get("/email").text), "nome_remetente": "Teste",
                                        "provedor": "outro", "senha": "Senha Forte 1", "smtp_porta": "587",
                                        "imap_porta": "993", **dados})


def _conta_de(uid: int) -> ContaEmail | None:
    with sessao() as db:
        c = db.execute(select(ContaEmail).where(ContaEmail.dono_id == uid)).scalars().first()
        if c is not None:
            db.expunge(c)
        return c


def test_servidor_de_email_da_rede_interna_e_recusado_ao_salvar(cliente, caixas):
    uid = _pessoa("gestor.rede1@teste.com.br", "gestor")
    c = _entrar("gestor.rede1@teste.com.br")
    endereco = "vendas@contabil-rede1.com.br"
    for host in NAO_SAO_DA_INTERNET:
        r = _salvar(c, endereco=endereco, smtp_host=host)
        assert _conta_de(uid) is None and "Digite o servidor de envio (SMTP)" in r.text, host
        r = _salvar(c, endereco=endereco, smtp_host="smtp.exemplo.com.br", imap_host=host, ler_respostas="on")
        assert _conta_de(uid) is None and "digite o servidor de leitura (IMAP)" in r.text, host
    for porta in ("22", "143", "6379"):  # a leitura é sempre IMAP com SSL: outra porta só serviria para sondar
        r = _salvar(c, endereco=endereco, smtp_host="smtp.exemplo.com.br", imap_host="imap.exemplo.com.br",
                    imap_porta=porta, ler_respostas="on")
        assert _conta_de(uid) is None and "na porta 993" in r.text, porta
    assert caixas == {"smtp": [], "imap": []}  # salvar não conecta em nada
    # sem a leitura das respostas, a porta digitada não fica guardada
    _salvar(c, endereco=endereco, smtp_host="smtp.exemplo.com.br", imap_porta="6379")
    assert _conta_de(uid).imap_porta == 993
    # o servidor de verdade (o nome leva só a endereços da internet) é aceito
    _salvar(c, endereco=endereco, smtp_host="smtp.exemplo.com.br", imap_host="imap.exemplo.com.br",
            ler_respostas="on")
    conta = _conta_de(uid)
    assert conta.smtp_host == "smtp.exemplo.com.br" and conta.imap_host == "imap.exemplo.com.br"
    assert conta.imap_porta == 993 and conta.ler_respostas


def test_na_hora_de_conectar_o_servidor_e_conferido_de_novo(cliente, caixas, dns):
    uid = _pessoa("gestor.rede2@teste.com.br", "gestor")
    c = _entrar("gestor.rede2@teste.com.br")
    _salvar(c, endereco="vendas@contabil-rede2.com.br", smtp_host="smtp.exemplo.com.br",
            imap_host="imap.exemplo.com.br", ler_respostas="on")
    conta_id = _conta_de(uid).id
    with sessao() as db:
        conta = db.get(ContaEmail, conta_id)
        # servidor da internet que recusa a conexão: a tela recebe um texto simples, sem o detalhe do sistema
        with pytest.raises(email_imap.ErroImap) as erro:
            email_imap.testar(conta)
        assert "imap.exemplo.com.br" in str(erro.value) and "993" in str(erro.value)
        assert "Connection refused" not in str(erro.value) and "111" not in str(erro.value)
        assert caixas["imap"] == [("imap.exemplo.com.br", 993)]
        # depois de salvo, o DNS do nome passa a levar para dentro (o DNS é de quem cadastrou)
        dns["smtp.exemplo.com.br"] = ["127.0.0.1"]
        dns["imap.exemplo.com.br"] = ["10.0.0.7"]
        caixas["imap"].clear()
        with pytest.raises(email_smtp.ErroEmail, match="não foi encontrado na internet"):
            email_smtp.enviar("lead@cliente-exemplo.com.br", "Oi", "Olá", conta=conta)
        assert email_imap.ler_respostas({"lead@cliente-exemplo.com.br"}, conta=conta) == []
        assert email_imap.ler_devolucoes(datetime.now() - timedelta(days=1), conta=conta) == []
        with pytest.raises(email_imap.ErroImap, match="não foi encontrado na internet"):
            email_imap.testar(conta)
    assert caixas == {"smtp": [], "imap": []}  # nada conectou
    # o "Enviar e-mail de teste" da tela também para antes de conectar
    r = c.post(f"/email/{conta_id}/testar", data={"csrf": csrf_de(c.get("/email").text)})
    assert "O servidor de envio smtp.exemplo.com.br não foi encontrado na internet" in r.text
    assert caixas == {"smtp": [], "imap": []}


def test_servidores_do_google_nem_consultam_o_dns(monkeypatch):
    def sem_dns(host):
        raise AssertionError(f"consultou o DNS de {host}")

    monkeypatch.setattr(rede, "_enderecos", sem_dns)
    assert contas_email.servidor_da_internet(contas_email.GOOGLE["smtp_host"])
    assert contas_email.servidor_da_internet(contas_email.GOOGLE["imap_host"])


# ---------------------------------------------------------------- DNS instável não marca e-mail como inexistente

def test_falha_passageira_do_dns_nao_marca_nem_fica_guardada(monkeypatch):
    respostas = {
        ("servfail.exemplo.com.br", "MX"): {"Status": 2},
        ("recusado.exemplo.com.br", "MX"): {"Status": 5},
        ("a-falhou.exemplo.com.br", "MX"): {"Status": 0},
        ("a-falhou.exemplo.com.br", "A"): {"Status": 2},
        ("sumiu.exemplo.com.br", "MX"): {"Status": 3},
        ("sem-email.exemplo.com.br", "MX"): {"Status": 0},
        ("sem-email.exemplo.com.br", "A"): {"Status": 0},
    }
    guardados = {}
    monkeypatch.setenv("CONFERIR_DOMINIO_EMAIL", "1")
    monkeypatch.setattr(email_validacao, "_cache_dominios", guardados)
    # o que não está na lista: o DNS do domínio falhando (SERVFAIL)
    monkeypatch.setattr(email_validacao, "_consulta_dns", lambda nome, tipo: respostas.get((nome, tipo), {"Status": 2}))
    for dominio in ("servfail.exemplo.com.br", "recusado.exemplo.com.br", "a-falhou.exemplo.com.br"):
        assert email_validacao.dominio_recebe_email(dominio) == (None, ""), dominio  # não barra o envio
    assert guardados == {}  # na próxima vez, pergunta de novo
    # as respostas certas do DNS continuam valendo (e ficam guardadas)
    assert email_validacao.dominio_recebe_email("sumiu.exemplo.com.br") == (
        False, "o domínio sumiu.exemplo.com.br não existe")
    assert email_validacao.dominio_recebe_email("sem-email.exemplo.com.br") == (
        False, "o domínio sem-email.exemplo.com.br não recebe e-mails")
    assert set(guardados) == {"sumiu.exemplo.com.br", "sem-email.exemplo.com.br"}
    # o DNS do domínio voltou: agora responde
    respostas[("servfail.exemplo.com.br", "MX")] = {"Status": 0,
                                                    "Answer": [{"type": 15, "data": "10 mx.exemplo.com.br."}]}
    assert email_validacao.conferir("contato@servfail.exemplo.com.br") == (True, "")


# ---------------------------------------------------------------- rotas que falam com a rede não travam as telas

def test_buscar_agora_nao_trava_as_outras_telas(cliente, monkeypatch):
    comecou, pode_terminar, ordem = threading.Event(), threading.Event(), []

    def busca_demorada(db, dono, desde, ate, quantidade=10):
        comecou.set()
        pode_terminar.wait(5)  # a CNPJá demorando (antes, o processo inteiro esperava aqui)
        ordem.append("busca terminou")
        raise empresas_novas.ErroCnpja("busca de mentira do teste")

    monkeypatch.setattr(empresas_novas, "buscar_e_criar", busca_demorada)
    token = csrf_de(cliente.get("/empresas-novas").text)
    dia = (date.today() - timedelta(days=60)).isoformat()

    async def ao_mesmo_tempo():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                     cookies={"ms_sessao": cliente.cookies.get("ms_sessao")}) as c:
            async def buscar():
                r = await c.post("/empresas-novas/buscar", data={"csrf": token, "desde": dia, "ate": dia,
                                                                 "quantidade": "10"})
                ordem.append(f"busca respondeu {r.status_code}")

            async with anyio.create_task_group() as grupo:
                grupo.start_soon(buscar)
                await anyio.to_thread.run_sync(comecou.wait, 5)
                r = await c.get("/api/saude")  # outra tela, enquanto a busca roda
                ordem.append(f"saúde respondeu {r.status_code}")
                pode_terminar.set()

    anyio.run(ao_mesmo_tempo)
    assert ordem == ["saúde respondeu 200", "busca terminou", "busca respondeu 303"]


def test_buscar_agora_desliga_o_botao_depois_do_clique(cliente):
    pagina = cliente.get("/empresas-novas").text
    assert 'action="/empresas-novas/buscar" data-enviando="Buscando na CNPJá..."' in pagina
    assert "/static/app.js?v=4" in pagina  # o navegador pega o app.js novo
    js = cliente.get("/static/app.js").text
    assert "form.dataset.enviando" in js and "b.disabled = true" in js and "form.dataset.enviado" in js


def _anotar(onde: dict, nome: str, devolve=None, erro: Exception | None = None):
    def falso(*a, **k):
        onde[nome] = _fora_do_laco()
        if erro is not None:
            raise erro
        return devolve
    return falso


def test_rotas_da_renovacao_rodam_fora_do_laco(cliente, csrf, monkeypatch):
    onde = {}
    monkeypatch.setattr(renovacao, "enviar_teste", _anotar(onde, "enviar_teste", {"enviadas": 0, "arte": False,
                                                                                   "erros": []}))
    cliente.post("/renovacao/testar", data={"csrf": csrf, "canal": "email", "email_teste": "teste@exemplo.com.br"})
    monkeypatch.setattr(renovacao, "ler_planilha", _anotar(onde, "ler_planilha", ([{"linha": 1}], [])))
    monkeypatch.setattr(renovacao, "importar", _anotar(onde, "importar", {
        "novos": 0, "atualizados": 0, "linhas": 1, "iguais": 1, "na_janela": 0, "janela": 30, "sem_contato": 0,
        "vencidos": 0}))
    cliente.post("/renovacao/importar", data={"csrf": csrf},
                 files={"arquivo": ("planilha.csv", b"nome;vencimento\nx;01/01/2027\n", "text/csv")})
    monkeypatch.setattr(renovacao, "conferir_endereco_da_arte", _anotar(onde, "conferir_endereco_da_arte",
                                                                         ("", "o site de mentira não respondeu")))
    r = cliente.post("/renovacao/configurar", data={"csrf": csrf, "canal_whatsapp": "on",
                                                    "arte_url": "https://arte.exemplo.com.br/aviso"})
    assert "o site de mentira não respondeu" in r.text
    assert onde == {"enviar_teste": True, "ler_planilha": True, "importar": True, "conferir_endereco_da_arte": True}


def test_consulta_da_assertiva_roda_fora_do_laco(cliente, monkeypatch):
    onde = {}
    monkeypatch.setattr(assertiva, "consultar", _anotar(onde, "consultar",
                                                        erro=assertiva.ErroAssertiva("Assertiva de mentira parada.")))
    _pessoa("adm.rede.assertiva@teste.com.br", "admin", "MS Certificação Digital")
    c = _entrar("adm.rede.assertiva@teste.com.br")
    r = c.post("/assertiva/consultar", data={"csrf": csrf_de(c.get("/minha-conta").text), "tipo": "cnpj",
                                             "valor": "11.222.333/0001-81"})
    assert "Assertiva de mentira parada." in r.text and onde == {"consultar": True}


def test_teste_da_api_oficial_roda_fora_do_laco(cliente, monkeypatch):
    onde = {}
    conta = SimpleNamespace(id=0, phone_number_id="0")
    monkeypatch.setattr(whatsapp_oficial, "salvar", lambda db, antes, dados: (conta, []))
    monkeypatch.setattr(whatsapp_oficial, "da_ar", lambda db: conta)
    monkeypatch.setattr(whatsapp_oficial, "testar", _anotar(onde, "testar",
                                                            erro=whatsapp_cloud.ErroWhatsApp("Meta de mentira parada")))
    _pessoa("adm.rede.oficial@teste.com.br", "admin", "Grupo Certy")
    c = _entrar("adm.rede.oficial@teste.com.br")
    token = csrf_de(c.get("/minha-conta").text)
    c.post("/whatsapp/oficial", data={"csrf": token, "nome": "x", "waba_id": "", "phone_number_id": "1", "token": "",
                                      "segredo": ""}, follow_redirects=False)
    assert onde.pop("testar") is True
    c.post("/whatsapp/oficial/testar", data={"csrf": token}, follow_redirects=False)
    assert onde.pop("testar") is True
    pagina = c.get("/minha-conta").text  # os avisos das duas (a tela do WhatsApp leria a conta de mentira)
    assert "Salvo, mas o teste de conexão falhou: Meta de mentira parada" in pagina
    assert "O teste de conexão falhou: Meta de mentira parada" in pagina
