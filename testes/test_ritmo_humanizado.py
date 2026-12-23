"""Ritmo humanizado do Grupo Certy. Pedido da Maria em 15/12/2026: "crie um ritmo dos contatos com 3 toques em 15 dias
com as seguintes frases mantendo a mesma sequencia, pois queremos deixar o sistema mais humanizado".

Decidido com ela no mesmo dia: só na marca Grupo Certy; "Meu nome é ..." com o nome de quem envia (nome e sobrenome do
cadastro); a saudação ("Olá, boa tarde!") segue a hora do envio; com o e-mail marcado na campanha, vai também por
e-mail (com a assinatura e um assunto). Dias 1, 8 e 15, sem IA, tom nem pergunta final."""

import html as html_lib
import time
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import re

from app import (banco, cadencias, campanhas, conexoes, contas_email, ia, marca, metricas, pesquisa, sdr, textos_prontos,
                 util, web)
from app.banco import sessao
from app.base_receita import EmpresaReceita
from app.integracoes import email_smtp, whatsapp_leads
from app.main import app
from app.modelos import Busca, Cadencia, Campanha, Historico, Lead, Mensagem, PassoCadencia, Tarefa, Tenant, Usuario
from app.rotas.sdr import _cadencias_da_ia
from app.seguranca import resumir_senha
from conftest import SENHA, csrf_de, no_horario_de_envio

# Os 3 textos como vieram no pedido, com o nome de quem envia no lugar do nome da vendedora
PEDIDOS = [
    ("Olá, boa tarde! Tudo bem?\n\n"
     "Meu nome é {nome}, sou do Grupo Certy, uma Autoridade Certificadora credenciada junto ao SERPRO.\n\n"
     "Gostaria de apresentar nosso trabalho com a emissão de certificados digitais no padrão ICP-Brasil, oferecendo "
     "um modelo de parceria simples e sem burocracia para seu negócio.\n\n"
     "Funciona assim:\n"
     "- O escritório indica os clientes que precisam emitir ou renovar o certificado digital;\n"
     "- Nossa equipe entra em contato com o cliente e conduz todo o processo;\n"
     "- Ao finalizar você recebe uma comissão de 30% por cada certificado emitido.\n\n"
     "Dessa forma, sua empresa pode gerar uma receita adicional, sem precisar se preocupar com o atendimento ou com "
     "os procedimentos de emissão.\n\n"
     "Podemos conversar sobre essa parceria?"),
    "Olá, boa tarde! Tudo bem?\n\nPosso te explicar rapidinho como funciona a parceria conosco?",
    ("Olá, boa tarde! Tudo bem?\n\n"
     "Você já ouviu falar no modelo de validação de certificado sem videoconferência?\n"
     "Posso te explicar rapidinho como funciona?"),
]
ANGULOS = ["humano_abordagem", "humano_parceria", "humano_validacao"]


def _pedido(i: int, nome: str = "Ana Clara") -> str:
    return PEDIDOS[i].replace("{nome}", nome)


@pytest.fixture(autouse=True)
def sem_internet(monkeypatch):
    """A pesquisa das empresas nunca sai para a internet nos testes."""
    monkeypatch.setattr(pesquisa, "descobrir_site", lambda *a, **k: "")
    monkeypatch.setattr(pesquisa, "ler_site", lambda *a, **k: {})
    monkeypatch.setattr(pesquisa, "dados_do_cnpj", lambda *a, **k: {})
    monkeypatch.setattr(pesquisa, "dados_do_site", lambda *a, **k: {})


def _proibido(*_a, **_k):
    raise AssertionError("o ritmo de textos prontos não passa pela IA, pelos tons nem pelas regras")


def _ar(db, slug: str) -> int:
    return db.execute(select(Tenant.id).where(Tenant.slug == slug)).scalar_one()


def _pessoa(db, nome: str, email: str, slug: str = "grupo-certy", perfil: str = "admin") -> Usuario:
    u = db.execute(select(Usuario).where(Usuario.email == email)).scalars().first()
    if u is None:
        u = Usuario(nome=nome, email=email, perfil=perfil, senha_hash=resumir_senha(SENHA), tenant_id=_ar(db, slug))
        db.add(u)
        db.flush()
    return u


def _ritmo(db) -> Cadencia:
    return db.execute(select(Cadencia).where(Cadencia.nome == textos_prontos.CADENCIA_NOME)).scalar_one()


def _lead(db, nome: str, dono: Usuario, numero: str) -> Lead:
    lead = Lead(empresa=nome, whatsapp=numero, email=f"contato@{util.chave_texto(nome).replace(' ', '')}.exemplo.com.br",
                responsavel="Carla", status="Novo", vendedor_id=dono.id, cidade="Recife", estado="PE")
    db.add(lead)
    db.flush()
    return lead


def _campanha(db, dono: Usuario, nome: str, status: str = "aguardando_aprovacao", **extra) -> Campanha:
    camp = Campanha(nome=nome, usuario_id=dono.id, cadencia_id=_ritmo(db).id, canais="whatsapp,email", status=status,
                    **extra)
    db.add(camp)
    db.flush()
    return camp


def _toques(db, campanha_id: int) -> list[Tarefa]:
    return db.execute(select(Tarefa).where(Tarefa.campanha_id == campanha_id)
                      .order_by(Tarefa.data, Tarefa.hora, Tarefa.id)).scalars().all()


def _certy(db) -> str:
    """A empresa na assinatura dos e-mails do ritmo: o Grupo Certy (nos testes, sem o site)."""
    empresa = textos_prontos.empresa_da_assinatura(db)
    assert empresa.startswith("Grupo Certy") and "MS" not in empresa
    return empresa


def _master(db) -> Usuario:
    return db.execute(select(Usuario).where(Usuario.email == "admin@teste.com.br")).scalars().one()


def _entrar(email: str) -> TestClient:
    c = TestClient(app)
    c.post("/login", data={"csrf": csrf_de(c.get("/login").text), "email": email, "senha": SENHA})
    return c


def test_o_ritmo_e_so_da_marca_grupo_certy(cliente, monkeypatch):
    with sessao() as db:
        cad = _ritmo(db)
        assert cad.ativa and cad.tenant_id == _ar(db, "grupo-certy")
        assert [(p.dia, p.canal, p.angulo, p.acao) for p in cad.passos] == [
            (1, "auto", "humano_abordagem", "Abordagem inicial"), (8, "auto", "humano_parceria", "Como funciona a parceria"),
            (15, "auto", "humano_validacao", "Validação sem videoconferência")]
        assert all(p.tenant_id == cad.tenant_id for p in cad.passos)
        assert all(len(a) <= 20 for a in textos_prontos.ANGULOS)  # tarefas.angulo e mensagens.angulo: String(20)
        textos_prontos.garantir_cadencia(db)  # de novo (a cada publicação): não cria outra
        db.flush()
        assert db.execute(select(func.count(Cadencia.id)).where(Cadencia.nome == textos_prontos.CADENCIA_NOME)).scalar() == 1
        certy = _pessoa(db, "Ana Clara Souza", "ana.clara@certy.exemplo.com.br")
        ms = _pessoa(db, "Bruno Lima", "bruno.lima@ms.exemplo.com.br", slug="ms")
        assert cad.id in [c.id for c in _cadencias_da_ia(db, certy)]
        assert cad.id not in [c.id for c in _cadencias_da_ia(db, ms)]
        assert cad.id not in [c.id for c in _cadencias_da_ia(db)]  # o Admin Master na plataforma: campanha da MS
        # corrigindo uma campanha do Grupo Certy (feita pelo Admin Master dentro da marca): os ritmos são os dela
        assert cad.id in [c.id for c in _cadencias_da_ia(db, ms, Campanha(tenant_id=cad.tenant_id))]
        assert {c.id for c in _cadencias_da_ia(db, certy)} - {cad.id} == {c.id for c in _cadencias_da_ia(db, ms)}
        db.rollback()
    # o servidor cria o ritmo na publicação: o nome dele entra na versão do esquema
    antes = banco._versao_do_esquema()
    monkeypatch.setattr(textos_prontos, "CADENCIA_NOME", "Outro ritmo")
    assert banco._versao_do_esquema() != antes


def test_os_textos_sao_os_pedidos_com_o_nome_de_quem_envia(cliente):
    with sessao() as db:
        ana = _pessoa(db, "ana clara souza lima", "ana.clara.minuscula@certy.exemplo.com.br")
        for i, angulo in enumerate(ANGULOS):
            m = textos_prontos.mensagem(db, None, ana, angulo)
            assert m["whatsapp"] == _pedido(i), angulo
            assert m["email"] == _pedido(i) + f"\n\nAna Clara\n{_certy(db)}"
            assert m["assunto"] == textos_prontos.TEXTOS[angulo]["assunto"] and "%" not in m["assunto"]
            # a marca de quem envia não mexe nos textos (só na assinatura do e-mail), nem o ajuste da frase de saída
            assert marca.aplicar(m["whatsapp"], ana) == _pedido(i)
            assert banco.sem_frase_de_saida(m["whatsapp"]) == _pedido(i)
        assert "30%" in PEDIDOS[0] and not any("%" in p for p in PEDIDOS[1:])
        # sem nome de quem envia (parceiro, sem vendedor no lead): "Sou do Grupo Certy, ..."
        sem_nome = textos_prontos.mensagem(db, None, None, "humano_abordagem")
        assert "Meu nome é" not in sem_nome["whatsapp"]
        assert "Tudo bem?\n\nSou do Grupo Certy, uma Autoridade Certificadora" in sem_nome["whatsapp"]
        assert sem_nome["email"].endswith(f"emitido.\n\nDessa forma, sua empresa pode gerar uma receita adicional, sem "
                                          f"precisar se preocupar com o atendimento ou com os procedimentos de emissão."
                                          f"\n\nPodemos conversar sobre essa parceria?\n\n{_certy(db)}")
        # parceiro não aparece pelo nome: vale o vendedor do lead
        parceiro = _pessoa(db, "Parceiro Externo", "parceiro.humanizado@certy.exemplo.com.br", perfil="parceiro")
        lead = _lead(db, "Lead Do Vendedor Ltda", ana, "81973130001")
        assert textos_prontos.quem_se_apresenta(db, lead, parceiro) == "Ana Clara"
        db.rollback()


@pytest.mark.parametrize("cadastro,apresentacao", [
    ("Ana Clara Souza", "Ana Clara"), ("carla mendes", "Carla Mendes"), ("bruno", "Bruno"),
    ("Ana de Souza Lima", "Ana de Souza"), ("Ana de", "Ana"), ("JOSÉ DA SILVA", "José da Silva"),
    ("ana-clara souza", "Ana-Clara Souza"), ("  Bruno   Lima  ", "Bruno Lima"), ("", ""), ("Ana dos Santos", "Ana dos Santos"),
    ("Bruno A Lima", "Bruno Lima"), ("bruno a. lima", "Bruno Lima"), ("Ana B", "Ana"), ("Ana e Souza", "Ana e Souza"),
    # o sobrenome com maiúscula no meio fica como foi escrito; o todo em minúscula ou maiúscula é arrumado
    ("Rita Dall'Agnol", "Rita Dall'Agnol"), ("Caio McAllister", "Caio McAllister"), ("ana d'ávila", "Ana D'Ávila"),
    ("RITA DALL'AGNOL", "Rita Dall'Agnol"),
])
def test_nome_de_apresentacao(cadastro, apresentacao):
    assert textos_prontos.nome_de_apresentacao(cadastro) == apresentacao


def test_a_montagem_usa_os_textos_prontos_sem_ia_tom_nem_pergunta(cliente, monkeypatch):
    monkeypatch.setattr(sdr, "mensagens_por_regras", _proibido)
    monkeypatch.setattr(sdr, "gerar_mensagens", _proibido)
    with sessao() as db:
        ana = _pessoa(db, "Ana Clara Souza", "ana.clara@certy.exemplo.com.br")
        lead = _lead(db, "Contabil Humanizada Ltda", ana, "81973130002")
        camp = _campanha(db, ana, "Humanizada montagem", cta="Vocês atendem empresas novas?", tom="formal")
        r = cadencias.aplicar(db, _ritmo(db), [lead], ana, date.today(), camp.id, {}, ["whatsapp", "email"], "rascunho",
                              camp.cta, camp.tom, permitir_em_andamento=True)
        db.flush()
        assert r["leads"] == 1 and r["tarefas"] == 6  # 3 toques, cada um por WhatsApp e por e-mail
        toques = _toques(db, camp.id)
        zap = [t for t in toques if t.canal == "whatsapp"]
        mail = [t for t in toques if t.canal == "email"]
        assert [t.angulo for t in zap] == ANGULOS == [t.angulo for t in mail]
        assinatura = "\n\nAna Clara\n" + _certy(db)
        for i, (w, e) in enumerate(zip(zap, mail)):
            assert w.mensagem == w.mensagem_whatsapp == _pedido(i)
            assert e.mensagem == e.mensagem_email == _pedido(i) + assinatura
            assert e.assunto == e.assunto_email == textos_prontos.TEXTOS[e.angulo]["assunto"]
            assert w.status == e.status == "rascunho" and camp.cta not in w.mensagem + e.mensagem
            assert w.acao == textos_prontos.ANGULOS[w.angulo]
        assert zap[0].data < zap[1].data < zap[2].data
        db.rollback()


def test_campanha_do_grupo_certy_pela_tela(cliente, monkeypatch):
    monkeypatch.setattr(campanhas, "gerar_em_segundo_plano", campanhas.gerar)  # monta na hora no teste
    monkeypatch.setattr(campanhas, "_mensagens", _proibido)  # nem a fase das mensagens únicas (IA) roda
    with sessao() as db:
        _pessoa(db, "Ana Clara Souza", "ana.tela@certy.exemplo.com.br")
        for i in range(2):
            db.add(EmpresaReceita(cnpj=f"7431300{i}000100", cnpj_basico=f"7431300{i}", razao_social=f"CONTABIL RITMO {i} LTDA",
                                  cnae="6920601", categoria="contabil", uf="PE", municipio="IGARASSU",
                                  municipio_chave=util.chave_texto("Igarassu"), telefone=f"8197313100{i}",
                                  email=f"contato@ritmo{i}.exemplo.com.br"))
        cad_id = _ritmo(db).id
    c = _entrar("ana.tela@certy.exemplo.com.br")
    pagina = html_lib.unescape(c.get("/campanhas/nova").text)
    assert 'selo-cad pronto">Textos prontos' in pagina and "Humanizada – 3 toques em 15 dias</b>" in pagina
    assert f'value="{cad_id}" data-so-email="" data-textos-prontos="1"' in pagina
    assert "Ver os 3 textos" in pagina and _pedido(0) in pagina  # a prévia com o nome de quem cria
    formulario = {
        "csrf": csrf_de(pagina), "nome": "Ritmo humanizado pela tela", "base": "receita", "cidade": "Igarassu",
        "estado": "PE", "quantidade": "5", "categorias": ["contabil"], "canais": ["whatsapp", "email"], "tom": "formal",
        "cadencia_id": str(cad_id), "cta": "__minha__", "cta_livre": "Tem desconto de R$ 50?",  # ignorada (e barrada)
        "envio_html": "texto", "inicio": date.today().isoformat(), "objetivo": "Encontrar parceiros"}
    r = c.post("/campanhas/nova", data=formulario, follow_redirects=False)
    cid = int(r.headers["location"].rsplit("/", 1)[1])
    try:
        with sessao() as db:
            camp = db.get(Campanha, cid)
            assert camp.status == "aguardando_aprovacao", camp.erro
            assert camp.cta == "" and not camp.personalizar_ia and camp.cadencia_id == cad_id
            assert camp.tenant_id == _ar(db, "grupo-certy")
            toques = _toques(db, cid)
            assert toques and {t.angulo for t in toques} == set(ANGULOS)
            primeiros = [t for t in toques if t.angulo == "humano_abordagem" and t.canal == "whatsapp"]
            assert primeiros and all(t.mensagem == _pedido(0) for t in primeiros)
        assert "muda sozinha na hora do envio" in c.get(f"/campanhas/{cid}").text
        # a MS não vê o ritmo do Grupo Certy, nem mandando o número dele no formulário (com uma pergunta que vale)
        tela_ms = cliente.get("/campanhas/nova").text
        assert "Humanizada – 3 toques" not in tela_ms
        assert 'data-textos-prontos="1" required' not in tela_ms and "Ver os 3 textos" not in tela_ms
        with sessao() as db:
            antes = db.execute(select(func.count(Campanha.id))).scalar()
        r = cliente.post("/campanhas/nova", data={**formulario, "csrf": csrf_de(tela_ms), "nome": "MS com o ritmo da Certy",
                                                  "cta": "", "cta_livre": ""})
        assert "Escolha de novo o ritmo dos contatos" in html_lib.unescape(r.text)
        with sessao() as db:
            assert db.execute(select(func.count(Campanha.id))).scalar() == antes
    finally:
        with sessao() as db:
            db.get(Campanha, cid).status = "cancelada"  # sai do caminho dos outros testes


@pytest.mark.parametrize("hora,minuto,saudacao", [(7, 30, "bom dia"), (11, 59, "bom dia"), (12, 0, "boa tarde"),
                                                  (17, 59, "boa tarde"), (18, 0, "boa noite"), (21, 15, "boa noite")])
def test_saudacao_pela_hora(hora, minuto, saudacao):
    quando = datetime(2026, 12, 16, hora, minuto)
    for pedido in PEDIDOS:
        assert textos_prontos.com_a_saudacao_da_hora(pedido, quando) == pedido.replace("boa tarde", saudacao, 1)
    # a maiúscula continua maiúscula; só a 1ª linha muda
    assert (textos_prontos.com_a_saudacao_da_hora("Boa tarde, tudo bem?\nAté a boa tarde de amanhã", quando)
            == f"{saudacao.capitalize()}, tudo bem?\nAté a boa tarde de amanhã")
    assert textos_prontos.com_a_saudacao_da_hora("Olá! Tudo bem?\n\nboa tarde", quando) == "Olá! Tudo bem?\n\nboa tarde"
    assert textos_prontos.com_a_saudacao_da_hora("", quando) == ""


def test_a_saudacao_muda_na_hora_do_envio(cliente, monkeypatch):
    no_horario_de_envio(monkeypatch)
    monkeypatch.setattr(textos_prontos, "agora", lambda: datetime(2026, 12, 16, 9, 30))
    zaps, emails = [], []
    monkeypatch.setattr(whatsapp_leads, "enviar", lambda telefone, nome, texto, **k: zaps.append(texto) or len(zaps))
    monkeypatch.setattr(email_smtp, "enviar", lambda para, assunto, corpo, **k: emails.append((assunto, corpo)) or "<id@x>")
    monkeypatch.setattr(campanhas, "conta_do_toque", lambda *a, **k: None)
    monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"disponivel": True})  # sem o horário de lá
    with sessao() as db:
        ana = _pessoa(db, "Ana Clara Souza", "ana.clara@certy.exemplo.com.br")
        lead = _lead(db, "Contabil Saudacao Ltda", ana, "81973130003")
        camp = _campanha(db, ana, "Humanizada saudação", status="ativa")
        cadencias.aplicar(db, _ritmo(db), [lead], ana, date.today(), camp.id, {}, ["whatsapp", "email"], "pendente",
                          permitir_em_andamento=True)
        db.flush()
        toques = _toques(db, camp.id)
        zap = next(t for t in toques if t.canal == "whatsapp" and t.angulo == "humano_abordagem")
        mail = next(t for t in toques if t.canal == "email" and t.angulo == "humano_abordagem")
        assert zap.mensagem.startswith("Olá, boa tarde!")  # guardado como veio no pedido

        sdr.enviar_whatsapp_conectado(db, zap.mensagem, ana, lead=lead, tarefa=zap, conexao="humanizado-teste")
        assert zaps[-1] == _pedido(0).replace("boa tarde", "bom dia", 1)
        saiu = db.execute(select(Mensagem).where(Mensagem.tarefa_id == zap.id)).scalars().one()
        assert saiu.corpo == zaps[-1]  # o histórico guarda o que a empresa recebeu

        assert campanhas._enviar_email_da_tarefa(db, mail, ana, "Enviada") == ""
        assunto, corpo = emails[-1]
        assert assunto == "Parceria em certificados digitais" and corpo.startswith("Olá, bom dia! Tudo bem?\n\nMeu nome é")

        # o toque de outro ritmo sai como está
        outro_lead = _lead(db, "Contabil Outro Ritmo Ltda", ana, "81973130004")
        outro = Tarefa(tipo="prospeccao", lead_id=outro_lead.id, canal="whatsapp", angulo="apresentacao",
                       mensagem="Olá, boa tarde! Tudo bem?", status="pendente", data=date.today())
        db.add(outro)
        db.flush()
        sdr.enviar_whatsapp_conectado(db, outro.mensagem, ana, lead=outro_lead, tarefa=outro, conexao="humanizado-teste")
        assert zaps[-1] == "Olá, boa tarde! Tudo bem?"

        # envio de teste (para a própria pessoa): com a saudação da hora, depois do rótulo [TESTE ...]
        monkeypatch.setattr(conexoes, "da_campanha", lambda *a, **k: "humanizado-teste")
        segundo = next(t for t in toques if t.canal == "whatsapp" and t.angulo == "humano_parceria")
        feito = campanhas.enviar_teste(db, camp, ana, "whatsapp", "81973139999", todos_os_toques=True)
        assert not feito["erros"] and feito["enviadas"] >= 1
        assert any(z.endswith("\n\n" + _pedido(1).replace("boa tarde", "bom dia", 1)) for z in zaps), zaps
        assert segundo.mensagem == _pedido(1)  # o toque guardado não muda

        # às 21:30, o WhatsApp Leads (08:00–20:00) segura a mensagem até a manhã: ela vai com "bom dia"
        monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"disponivel": True,
                                                                               "horario": "08:00–20:00"})
        monkeypatch.setattr(textos_prontos, "agora", lambda: datetime(2026, 12, 16, 21, 30))
        noite_lead = _lead(db, "Contabil Noite Ltda", ana, "81973130010")
        noite = Tarefa(tipo="prospeccao", lead_id=noite_lead.id, canal="whatsapp", angulo="humano_validacao",
                       mensagem=_pedido(2), status="pendente", data=date.today())
        db.add(noite)
        db.flush()
        sdr.enviar_whatsapp_conectado(db, noite.mensagem, ana, lead=noite_lead, tarefa=noite, conexao="humanizado-teste")
        assert zaps[-1] == _pedido(2).replace("boa tarde", "bom dia", 1)
        db.rollback()


def test_editar_o_toque_pronto_com_a_comissao(cliente, csrf):
    with sessao() as db:
        ana = _pessoa(db, "Ana Clara Souza", "ana.edicao@certy.exemplo.com.br")
        lead = _lead(db, "Contabil Edicao Ltda", ana, "81973130005")
        camp = _campanha(db, ana, "Humanizada edição")
        cadencias.aplicar(db, _ritmo(db), [lead], ana, date.today(), camp.id, {}, ["whatsapp"], "rascunho",
                          permitir_em_andamento=True)
        db.flush()
        primeiro = next(t for t in _toques(db, camp.id) if t.angulo == "humano_abordagem")
        comum = Tarefa(tipo="prospeccao", lead_id=lead.id, campanha_id=camp.id, canal="whatsapp", angulo="apresentacao",
                       mensagem="Olá!", status="rascunho", data=date.today())
        db.add(comum)
        db.flush()
        cid, tid, comum_id = camp.id, primeiro.id, comum.id
    try:
        novo = _pedido(0).replace("Podemos conversar sobre essa parceria?", "Podemos conversar esta semana?")
        cliente.post(f"/campanhas/{cid}/editar-mensagem", data={"csrf": csrf, "tarefa_id": tid, "mensagem": novo})
        # fora do ritmo humanizado, a porcentagem continua barrada
        cliente.post(f"/campanhas/{cid}/editar-mensagem", data={"csrf": csrf, "tarefa_id": comum_id,
                                                                "mensagem": "Olá! Comissão de 30% por certificado."})
        with sessao() as db:
            assert db.get(Tarefa, tid).mensagem == novo  # com a comissão de 30%: a regra é só a de spam
            assert db.get(Tarefa, comum_id).mensagem == "Olá!"
    finally:
        with sessao() as db:
            db.get(Campanha, cid).status = "cancelada"
            for t in _toques(db, cid):
                t.status = "cancelada"


def test_assumir_empresas_troca_o_nome_do_texto_pronto(cliente):
    with sessao() as db:
        ana = _pessoa(db, "Ana Clara Souza", "ana.clara@certy.exemplo.com.br")
        bruno = _pessoa(db, "bruno de lima costa", "bruno.assumir@certy.exemplo.com.br", perfil="vendedor")
        lead = _lead(db, "Contabil Assumida Ltda", bruno, "81973130006")  # a empresa ainda era do Bruno
        camp = _campanha(db, ana, "Humanizada assumir")
        cadencias.aplicar(db, _ritmo(db), [lead], ana, date.today(), camp.id, {}, ["whatsapp", "email"], "rascunho",
                          permitir_em_andamento=True)
        db.flush()
        primeiro = next(t for t in _toques(db, camp.id) if t.angulo == "humano_abordagem" and t.canal == "whatsapp")
        assert "Meu nome é Bruno de Lima, sou do Grupo Certy" in primeiro.mensagem
        feito = campanhas.assumir_empresas(db, camp, ana)
        assert feito["empresas"] == 1 and feito["mensagens"] >= 4
        toques = _toques(db, camp.id)
        for t in toques:
            textos = (t.mensagem or "") + (t.mensagem_email or "") + (t.mensagem_whatsapp or "")
            assert "Bruno" not in textos, t.angulo
        assert primeiro.mensagem == _pedido(0)
        for e in (t for t in toques if t.canal == "email"):
            assert e.mensagem.endswith("\n\nAna Clara\n" + _certy(db))
        db.rollback()


def test_personalizar_com_ia_nao_troca_o_texto_pronto(cliente, monkeypatch):
    monkeypatch.setattr(ia, "gerar_abordagem", lambda *a, **k: {"mensagem_whatsapp": "Texto da IA",
                                                                "mensagem_email": "Texto da IA", "assunto_email": "IA"})
    with sessao() as db:
        ana = _pessoa(db, "Ana Clara Souza", "ana.personalizar@certy.exemplo.com.br")
        lead = _lead(db, "Contabil Personalizada Ltda", ana, "81973130007")
        camp = _campanha(db, ana, "Humanizada personalizar", status="pausada")
        cadencias.aplicar(db, _ritmo(db), [lead], ana, date.today(), camp.id, {}, ["whatsapp"], "pendente",
                          permitir_em_andamento=True)
        cid, ana_id = camp.id, ana.id
    try:
        assert campanhas.etapa_personalizar(cid, ana_id, {}, time.monotonic() + 60)
        with sessao() as db:
            toques = _toques(db, cid)
            assert toques and all("Texto da IA" not in t.mensagem for t in toques)
            assert next(t for t in toques if t.angulo == "humano_abordagem").mensagem == _pedido(0)
    finally:
        with sessao() as db:
            db.get(Campanha, cid).status = "cancelada"
            for t in _toques(db, cid):
                t.status = "cancelada"


def test_salvar_a_cadencia_na_tela_guarda_os_angulos(cliente, csrf):
    with sessao() as db:
        cad = Cadencia(nome="Cópia do ritmo humanizado para a tela", descricao="teste", ativa=False)
        for dia, angulo, acao in textos_prontos.PASSOS:
            cad.passos.append(PassoCadencia(dia=dia, canal="auto", acao=acao, angulo=angulo))
        db.add(cad)
        db.flush()
        cid = cad.id
    try:
        pagina = cliente.get(f"/cadencias/{cid}").text
        assert pagina.count('name="angulo" value="humano_') == 3 and pagina.count('<option value="auto" selected>') == 3
        dados = {"csrf": csrf, "nome": "Cópia do ritmo humanizado para a tela", "descricao": "teste",
                 "dia": ["1", "9", "15"], "canal": ["auto"] * 3, "acao": [a for _, _, a in textos_prontos.PASSOS],
                 "template_id": [""] * 3, "hora": ["09:00"] * 3, "angulo": ANGULOS}
        cliente.post(f"/cadencias/{cid}", data=dados)
        with sessao() as db:
            cad = db.get(Cadencia, cid)
            assert [(p.dia, p.canal, p.angulo) for p in cad.passos] == [
                (1, "auto", "humano_abordagem"), (9, "auto", "humano_parceria"), (15, "auto", "humano_validacao")]
            assert textos_prontos.e_de_textos_prontos(cad)
        # tela aberta antes desta mudança (sem os ângulos): os passos continuam valendo, no canal do formulário
        sem = {k: v for k, v in dados.items() if k != "angulo"}
        cliente.post(f"/cadencias/{cid}", data={**sem, "canal": ["whatsapp"] * 3})
        with sessao() as db:
            assert [(p.dia, p.canal, p.angulo) for p in db.get(Cadencia, cid).passos] == [
                (1, "whatsapp", ""), (9, "whatsapp", ""), (15, "whatsapp", "")]
    finally:
        with sessao() as db:
            db.delete(db.get(Cadencia, cid))


def test_o_nome_do_toque_nas_telas(cliente):
    assert web.nome_do_angulo("humano_parceria") == "Como funciona a parceria"
    assert web.nome_do_angulo("apresentacao") == "Apresentação da parceria"
    assert web.nome_do_angulo("desconhecido") == "desconhecido"
    with sessao() as db:
        ana = _pessoa(db, "Ana Clara Souza", "ana.clara@certy.exemplo.com.br")
        lead = _lead(db, "Contabil Nome Toque Ltda", ana, "81973130008")
        db.add(Mensagem(lead_id=lead.id, canal="whatsapp", corpo="Olá", status="enviada", direcao="saida",
                        angulo="humano_validacao"))
        db.flush()
        master = db.execute(select(Usuario).where(Usuario.email == "admin@teste.com.br")).scalars().one()
        por_angulo = metricas.inteligencia(db, master, metricas.periodo("7d"))["por_angulo"]
        assert any(l["chave"] == "humano_validacao" and l["nome"] == "Validação sem videoconferência" for l in por_angulo)
        db.rollback()


# ---------------------------------------------------------------- Revisão de 15/12/2026 (os achados da revisão)

def test_assinatura_do_email_e_sempre_do_grupo_certy(cliente):
    """O texto diz "sou do Grupo Certy": a assinatura também, mesmo para o Admin Master (que fala pela MS) e para quem
    representa outra empresa (Minha conta), também depois da troca pela marca de quem envia (montagem e envio)."""
    with sessao() as db:
        empresa = _certy(db)
        outra = _pessoa(db, "Carla Mendes", "carla.representa@certy.exemplo.com.br")
        outra.empresa_nome, outra.empresa_site = "Contabil Parceira Certificados", "parceira.exemplo.com.br"
        db.flush()
        for quem, nome in ((_master(db), "Maria Admin"), (outra, "Carla Mendes")):
            m = textos_prontos.mensagem(db, None, quem, "humano_parceria")
            assert m["email"] == _pedido(1) + f"\n\n{nome}\n{empresa}"
            assert marca.aplicar(m["email"], quem) == m["email"]
        db.rollback()


def test_correcao_da_campanha_do_master_no_grupo_certy(cliente, monkeypatch):
    """O Admin Master criou a campanha dentro do Grupo Certy e ela não foi montada: corrigindo pela plataforma, para uma
    pessoa de lá, o ritmo continua na tela e marcado (os ritmos são os da marca da campanha) e a correção é aceita."""
    monkeypatch.setattr(campanhas, "gerar_em_segundo_plano", lambda cid: None)
    with sessao() as db:
        cad_id, certy = _ritmo(db).id, _ar(db, "grupo-certy")
        ana_id = _pessoa(db, "Ana Clara Souza", "ana.correcao@certy.exemplo.com.br").id
        camp = Campanha(nome="Humanizada do master", usuario_id=_master(db).id, cadencia_id=cad_id, status="erro",
                        canais="whatsapp,email", erro="Nenhuma empresa na cidade", tenant_id=certy, cidade="Igarassu",
                        estado="PE", categorias="contabil", base="receita", quantidade=5)
        db.add(camp)
        db.flush()
        cid = camp.id
    try:
        pagina = html_lib.unescape(cliente.get(f"/campanhas/{cid}/corrigir?dono={ana_id}").text)
        assert re.search(rf'value="{cad_id}"[^>]*data-textos-prontos="1"[^>]*checked', pagina)
        formulario = {"csrf": csrf_de(pagina), "corrigir": str(cid), "nome": "Humanizada do master", "base": "receita",
                      "dono_id": str(ana_id),
                      "cidade": "Igarassu", "estado": "PE", "quantidade": "5", "categorias": ["contabil"],
                      "canais": ["whatsapp", "email"], "tom": "consultivo", "cadencia_id": str(cad_id), "cta": "",
                      "envio_html": "texto", "inicio": date.today().isoformat(), "objetivo": "Encontrar parceiros"}
        r = cliente.post("/campanhas/nova", data=formulario, follow_redirects=False)
        assert r.headers["location"] == f"/campanhas/{cid}"
        with sessao() as db:
            camp = db.get(Campanha, cid)
            assert camp.status == "gerando" and camp.cadencia_id == cad_id and camp.tenant_id == certy
            assert camp.usuario_id == ana_id
            assert camp.cta == "" and not camp.personalizar_ia
    finally:
        with sessao() as db:
            db.get(Campanha, cid).status = "cancelada"


def test_tela_leads_nao_leva_o_ritmo_para_outra_marca(cliente, csrf):
    """O Admin Master na plataforma: as telas de Leads não oferecem o ritmo do Grupo Certy (só na empresa dele) e,
    mandando o número do ritmo, a empresa de outra marca fica de fora."""
    with sessao() as db:
        cad_id, certy, ms = _ritmo(db).id, _ar(db, "grupo-certy"), _ar(db, "ms")
        bruno = _pessoa(db, "Bruno Lima", "bruno.leads@ms.exemplo.com.br", slug="ms", perfil="vendedor")
        ana = _pessoa(db, "Ana Clara Souza", "ana.leads@certy.exemplo.com.br")
        lead_ms, lead_certy = _lead(db, "Contabil Da Ms Ltda", bruno, "81973130011"), _lead(
            db, "Contabil Da Certy Ltda", ana, "81973130012")
        lead_ms.tenant_id, lead_certy.tenant_id = ms, certy
        db.flush()
        id_ms, id_certy, id_ana = lead_ms.id, lead_certy.id, ana.id
    criadas = []
    try:
        assert "Humanizada – 3 toques" not in cliente.get("/leads").text
        assert "Humanizada – 3 toques" not in cliente.get(f"/leads/{id_ms}").text
        assert "Humanizada – 3 toques" in cliente.get(f"/leads/{id_certy}").text  # a empresa do Grupo Certy
        r = cliente.post("/leads/acoes", data={"csrf": csrf, "ids": [str(id_ms)], "acao": "cadencia",
                                               "cadencia_id": str(cad_id)})
        assert "é só de uma marca" in html_lib.unescape(r.text)
        cliente.post("/leads/acoes", data={"csrf": csrf, "ids": [str(id_ms), str(id_certy)], "acao": "cadencia",
                                           "cadencia_id": str(cad_id), "dono_id": str(id_ana)})
        with sessao() as db:
            assert not db.execute(select(Tarefa).where(Tarefa.lead_id == id_ms)).scalars().all()
            toques = db.execute(select(Tarefa).where(Tarefa.lead_id == id_certy)).scalars().all()
            criadas = [t.id for t in toques]
            assert toques and {t.tenant_id for t in toques} == {certy}
            assert {t.angulo for t in toques} <= set(ANGULOS)
            assert db.get(Campanha, toques[0].campanha_id).tenant_id == certy
    finally:
        with sessao() as db:
            for tid in criadas:
                t = db.get(Tarefa, tid)
                t.status = "cancelada"
                if t.campanha_id:
                    db.get(Campanha, t.campanha_id).status = "cancelada"


def test_ritmo_renomeado_nao_volta_em_dobro(cliente):
    """A equipe renomeia, desliga ou muda os dias do ritmo em Cadências: a publicação seguinte não cria outro, e a
    prévia da Nova campanha segue os dias e os toques gravados."""
    from app.modelos import PassoCadencia

    with sessao() as db:
        cad = _ritmo(db)
        cad.nome, cad.ativa = "Humanizada Certy", False
        for p in cad.passos:
            p.dia += 1
        db.flush()
        textos_prontos.garantir_cadencia(db)
        db.flush()
        com_os_textos = select(func.count(Cadencia.id)).where(Cadencia.id.in_(
            select(PassoCadencia.cadencia_id).where(PassoCadencia.angulo.in_(list(textos_prontos.ANGULOS)))))
        assert db.execute(com_os_textos).scalar() == 1
        assert db.execute(select(Cadencia.id).where(Cadencia.nome == textos_prontos.CADENCIA_NOME)).first() is None
        ana = _pessoa(db, "Ana Clara Souza", "ana.clara@certy.exemplo.com.br")
        assert [(t["dia"], t["texto"]) for t in textos_prontos.previa(db, ana, cad)] == [
            (2, _pedido(0)), (9, _pedido(1)), (16, _pedido(2))]
        db.delete(next(p for p in cad.passos if p.angulo == "humano_validacao"))
        db.flush()
        db.refresh(cad)
        assert [t["dia"] for t in textos_prontos.previa(db, ana, cad)] == [2, 9]
        db.rollback()


def test_a_saudacao_segue_o_horario_do_whatsapp(monkeypatch):
    """O WhatsApp Leads só manda as mensagens de campanha no horário dele: fora dele, a mensagem espera a manhã."""
    def as_(hora, minuto):
        monkeypatch.setattr(textos_prontos, "agora", lambda: datetime(2026, 12, 16, hora, minuto))
        return textos_prontos.saudacao_da_hora(textos_prontos.hora_do_whatsapp())

    monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"disponivel": True, "horario": "08:00–20:00"})
    assert [as_(21, 30), as_(7, 10), as_(8, 0), as_(13, 0), as_(19, 59), as_(20, 0), as_(20, 1)] == [
        "bom dia", "bom dia", "bom dia", "boa tarde", "boa noite", "boa noite", "bom dia"]
    monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"horario": "13:00-23:00"})
    assert [as_(9, 0), as_(15, 0), as_(23, 30)] == ["boa tarde", "boa tarde", "boa tarde"]  # abre às 13h
    monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"horario": "18:00–02:00"})  # passa da meia-noite
    assert [as_(1, 0), as_(10, 0)] == ["bom dia", "boa noite"]
    for sem_horario in ({"disponivel": False}, {"horario": ""}, {"horario": "o dia todo"}):
        monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True, s=sem_horario: s)
        assert as_(21, 30) == "boa noite"  # sem o horário de lá: a hora de agora

    def sem_sinal(usar_cache=True):
        raise RuntimeError("sem sinal")

    monkeypatch.setattr(whatsapp_leads, "status", sem_sinal)
    assert as_(21, 30) == "boa noite"  # a saudação nunca impede o envio


def test_so_a_saudacao_do_comeco_muda():
    quando = datetime(2026, 12, 16, 19, 0)
    for texto in ("Olá! Posso te explicar rapidinho como funciona a parceria? Tenha um bom dia!",
                  "Olá! Espero que esteja tendo um bom dia.", "Olá! Tenha uma boa tarde!", "Olá, tudo bem? Boa tarde!",
                  "Posso te explicar como funciona? Boa tarde!", "Olá! Tudo bem?\n\nboa tarde",
                  "Olá!\n\nTenha uma boa tarde!", "Olá, Carla!\n\nGostaria de desejar uma boa tarde."):
        assert textos_prontos.com_a_saudacao_da_hora(texto, quando) == texto
    for texto, esperado in (("Olá Ana, boa tarde!", "Olá Ana, boa noite!"),
                            ("Oi, Carla Mendes, bom dia! Tudo bem?", "Oi, Carla Mendes, boa noite! Tudo bem?"),
                            ("Bom dia, Carla!", "Boa noite, Carla!"), ("Olá!\n\nBoa tarde, tudo bem?", "Olá!\n\nBoa noite, tudo bem?"),
                            ("OLÁ, BOA TARDE!", "OLÁ, Boa noite!"),
                            # a saudação com o nome, editada pela vendedora (2ª revisão)
                            ("Olá, Carla! Boa tarde!", "Olá, Carla! Boa noite!"), ("Oi Carla! Boa tarde!", "Oi Carla! Boa noite!"),
                            ("Olá, Carla. Boa tarde!", "Olá, Carla. Boa noite!"),
                            ("Olá, Sr. João, boa tarde!", "Olá, Sr. João, boa noite!"),
                            ("Olá, Rita D'Ávila, boa tarde!", "Olá, Rita D'Ávila, boa noite!"),
                            ("Olá, Ana-Maria, boa tarde!", "Olá, Ana-Maria, boa noite!"),
                            ("👋 Olá, boa tarde!", "👋 Olá, boa noite!"), ("*Olá, boa tarde!*", "*Olá, boa noite!*"),
                            # e as variantes da 3ª revisão: quebra de linha, pontuação repetida, emoji e itálico
                            ("Olá, Carla!\nBoa tarde!", "Olá, Carla!\nBoa noite!"),
                            ("Olá, Carla!! Boa tarde!", "Olá, Carla!! Boa noite!"),
                            ("Olá, Carla... Boa tarde!", "Olá, Carla... Boa noite!"),
                            ("Olá! 👋 Boa tarde!", "Olá! 👋 Boa noite!"),
                            ("Olá, Carla! 😊 Boa tarde!", "Olá, Carla! 😊 Boa noite!"),
                            ("_Olá, boa tarde!_", "_Olá, boa noite!_"),
                            ("*Olá, Carla!* Boa tarde!", "*Olá, Carla!* Boa noite!"),
                            ("Prezada Carla,\nBoa tarde!", "Prezada Carla,\nBoa noite!")):
        assert textos_prontos.com_a_saudacao_da_hora(texto, quando) == esperado
    comeco = time.perf_counter()  # sem retrocesso exponencial em texto longo ou estranho
    for texto in ("Olá" + "!" * 20000, "!" * 20000, "Olá, " + "Carla " * 5000, "a" * 20000 + "!", "_-" * 10000):
        assert textos_prontos.com_a_saudacao_da_hora(texto, quando) == texto
    assert time.perf_counter() - comeco < 2


def test_agenda_mostra_a_saudacao_da_hora_so_no_que_vai_sair(cliente, monkeypatch):
    """Agenda: o texto do toque que vai sair (que "Copiar" e "Abrir no WhatsApp" levam) vem com a saudação da hora; o
    que já saiu (Concluídas) fica como foi guardado."""
    monkeypatch.setattr(textos_prontos, "agora", lambda: datetime(2026, 12, 16, 9, 30))
    filtro = web.modelos_html.env.filters["como_sai_agora"]
    assert filtro("Olá, boa tarde!", "humano_parceria") == "Olá, bom dia!"
    assert filtro("Olá, boa tarde!", "apresentacao") == "Olá, boa tarde!"
    with sessao() as db:
        ana = _pessoa(db, "Ana Clara Souza", "ana.agenda@certy.exemplo.com.br")
        lead = _lead(db, "Contabil Agenda Ltda", ana, "81973130013")
        pendente = Tarefa(tipo="prospeccao", lead_id=lead.id, usuario_id=ana.id, canal="whatsapp",
                          angulo="humano_parceria", acao="Como funciona a parceria", mensagem=_pedido(1),
                          status="pendente", data=date.today(), hora="10:00")
        feita = Tarefa(tipo="prospeccao", lead_id=lead.id, usuario_id=ana.id, canal="email", angulo="humano_validacao",
                       acao="Validação sem videoconferência", mensagem=_pedido(2), status="feita", data=date.today(),
                       hora="09:00", concluida_em=datetime.now())
        db.add_all([pendente, feita])
        db.flush()
        pid, fid, ana_id = pendente.id, feita.id, ana.id
    try:
        def bloco(pagina, tid):
            return html_lib.unescape(pagina).split(f'id="t-{tid}"', 1)[1].split("</div>", 1)[0]

        hoje = bloco(cliente.get(f"/agenda?responsavel={ana_id}").text, pid)
        assert "Olá, bom dia! Tudo bem?" in hoje and "boa tarde" not in hoje
        assert "Olá, boa tarde! Tudo bem?" in bloco(cliente.get(f"/agenda?ver=feitas&responsavel={ana_id}").text, fid)
    finally:
        with sessao() as db:
            for tid in (pid, fid):
                db.delete(db.get(Tarefa, tid))


def test_envios_mostra_o_nome_do_toque(cliente):
    with sessao() as db:
        ana = _pessoa(db, "Ana Clara Souza", "ana.clara@certy.exemplo.com.br")
        lead = _lead(db, "Contabil Envios Ltda", ana, "81973130014")
        msg = Mensagem(lead_id=lead.id, canal="whatsapp", corpo=_pedido(2), status="enviada", direcao="saida",
                       angulo="humano_validacao")
        db.add(msg)
        db.flush()
        lid, mid = lead.id, msg.id
    try:
        pagina = html_lib.unescape(cliente.get(f"/envios?lead={lid}").text)
        assert "Validação sem videoconferência" in pagina and ">humano_validacao<" not in pagina
    finally:
        with sessao() as db:
            db.delete(db.get(Mensagem, mid))


# ---------------------------------------------------------------- Segunda revisão de 15/12/2026

def test_o_ritmo_nao_vai_para_a_fila_perto_do_fim_do_whatsapp(cliente, csrf, monkeypatch):
    """Nos últimos 10 min do horário do WhatsApp Leads (a ponte leva a fila de 1 em 1 min, ou de 5 em 5 à noite), o
    toque do ritmo não vai: ele chegaria lá depois do fim e sairia de manhã com "Olá, boa noite!"."""
    def as_(hora, minuto):
        return textos_prontos.perto_do_fim_do_whatsapp(datetime(2026, 12, 16, hora, minuto))

    monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"disponivel": True, "horario": "08:00–20:00"})
    assert [bool(as_(h, m)) for h, m in ((7, 59), (8, 0), (19, 49), (19, 50), (19, 59), (20, 0), (20, 1), (21, 30))] == [
        False, False, False, True, True, True, False, False]
    assert "20:00" in as_(19, 55) and "08:00" in as_(19, 55)
    assert campanhas.motivo_curto(as_(19, 55)) == ("fim do horário do WhatsApp (o ritmo humanizado não vai nos últimos "
                                                   "10 minutos)")  # no resumo do Disparar, sem prometer o envio
    assert "fica pendente" in as_(19, 55) and "Copiar" not in as_(19, 55)  # o Copiar da Agenda não conclui o toque
    for palavra in ("whatsapp leads", "limite", "desligado", "conectou", "desconectado"):
        assert palavra not in as_(19, 55).lower()  # senão a fila e o Disparar parariam para todos
    monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"horario": "08:00–18:00"})
    assert "às 18:00" in as_(17, 55) and "noite" not in as_(17, 55) and "manhã" not in as_(17, 55)
    monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"horario": "18:00–02:00"})  # passa da meia-noite
    assert [bool(as_(1, 55)), bool(as_(23, 0)), bool(as_(2, 1))] == [True, False, False]
    monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"disponivel": False})
    assert as_(19, 55) == ""  # sem o horário de lá: vai

    # "Enviar pelo WhatsApp conectado" da Agenda: às 19:55 o toque do ritmo fica; às 19:49 vai, com "boa noite"
    no_horario_de_envio(monkeypatch)
    zaps = []
    monkeypatch.setattr(whatsapp_leads, "enviar", lambda telefone, nome, texto, **k: zaps.append(texto) or len(zaps))
    monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"disponivel": True, "horario": "08:00–20:00"})
    monkeypatch.setattr(conexoes, "da_campanha", lambda *a, **k: "humanizado-fim-do-dia")
    with sessao() as db:
        ana = _pessoa(db, "Ana Clara Souza", "ana.fim@certy.exemplo.com.br")
        lead = _lead(db, "Contabil Fim Do Dia Ltda", ana, "81973130015")
        t = Tarefa(tipo="prospeccao", lead_id=lead.id, usuario_id=ana.id, canal="whatsapp", angulo="humano_parceria",
                   acao="Como funciona a parceria", mensagem=_pedido(1), status="pendente", data=date.today(),
                   hora="19:00")
        db.add(t)
        db.flush()
        tid = t.id
    try:
        monkeypatch.setattr(textos_prontos, "agora", lambda: datetime(2026, 12, 16, 19, 55))
        r = cliente.post(f"/agenda/{tid}/enviar-whatsapp", data={"csrf": csrf})
        assert "às 20:00" in html_lib.unescape(r.text) and not zaps
        with sessao() as db:
            assert db.get(Tarefa, tid).status == "pendente"
        monkeypatch.setattr(textos_prontos, "agora", lambda: datetime(2026, 12, 16, 19, 49))
        cliente.post(f"/agenda/{tid}/enviar-whatsapp", data={"csrf": csrf})
        assert zaps == [_pedido(1).replace("boa tarde", "boa noite", 1)]
        with sessao() as db:
            assert db.get(Tarefa, tid).status == "feita"
    finally:
        with sessao() as db:
            t = db.get(Tarefa, tid)
            if t.status == "pendente":
                t.status = "cancelada"


def test_o_nome_do_toque_na_copia_do_outro_canal(cliente, csrf, monkeypatch):
    """A cópia de e-mail de cada toque (ação "Contato por email") aparece com o nome do toque na página da campanha, no
    Testar, na Agenda, na ficha do lead, no "contatar hoje" da IA Comercial e no histórico, como o toque de WhatsApp."""
    assert textos_prontos.acao_na_tela("Contato por email", "humano_abordagem") == "Abordagem inicial"
    assert textos_prontos.acao_na_tela("Contato por whatsapp", "humano_validacao") == "Validação sem videoconferência"
    assert textos_prontos.acao_na_tela("Contato por email", "apresentacao") == "Contato por email"  # IA SDR: como antes
    assert textos_prontos.acao_na_tela("Ligar de novo", "humano_parceria") == "Ligar de novo"
    assert textos_prontos.acao_na_tela(None, None) == ""
    assert textos_prontos.nome_do_toque("humano_abordagem", "Contato por email") == "Abordagem inicial"
    assert textos_prontos.nome_do_toque("apresentacao", "Contato por email") == "Apresentação da parceria"
    assert textos_prontos.nome_do_toque("venda_lembrete", "Lembrete") == "Lembrete"  # os outros: a ação, como antes
    assert textos_prontos.nome_do_toque("", "Ligar") == "Ligar"
    assert web.nome_do_angulo("venda_lembrete") == "Lembrete" and web.nome_do_angulo("xyz", "Outro") == "Outro"
    no_horario_de_envio(monkeypatch)
    emails = []
    monkeypatch.setattr(email_smtp, "enviar", lambda para, assunto, corpo, **k: emails.append((assunto, corpo)) or "<id@x>")
    monkeypatch.setattr(contas_email, "para_enviar", lambda *a, **k: None)
    with sessao() as db:
        ana = _pessoa(db, "Ana Clara Souza", "ana.copia@certy.exemplo.com.br", perfil="vendedor")
        lead = _lead(db, "Contabil Copia Ltda", ana, "81973130016")
        camp = _campanha(db, ana, "Humanizada cópia", status="ativa")
        cadencias.aplicar(db, _ritmo(db), [lead], ana, date.today(), camp.id, {}, ["whatsapp", "email"], "pendente",
                          permitir_em_andamento=True)
        db.flush()
        toques = _toques(db, camp.id)
        for t in toques:
            t.data = date.today()  # na Agenda de hoje, em qualquer dia da semana
        copias = [t for t in toques if t.acao.startswith("Contato por")]  # a cópia do outro canal
        assert len(copias) == 3
        cid, ana_id, lid = camp.id, ana.id, lead.id
        copia_id = next(t.id for t in copias if t.angulo == "humano_abordagem")
    try:
        pagina = html_lib.unescape(cliente.get(f"/campanhas/{cid}").text)
        assert "Contato por" not in pagina
        for nome in textos_prontos.ANGULOS.values():
            assert f"E-mail · {nome}" in pagina and f"WhatsApp · {nome}" in pagina
        with sessao() as db:
            feito = campanhas.enviar_teste(db, db.get(Campanha, cid), _master(db), "email", "teste@exemplo.com.br",
                                           todos_os_toques=True)
            db.rollback()
        assert not feito["erros"] and feito["enviadas"] == 3
        rotulos = [corpo.split("]", 1)[0] for _, corpo in emails]
        assert sorted(r.rsplit(" · ", 1)[1] for r in rotulos) == sorted(textos_prontos.ANGULOS.values())

        agenda = html_lib.unescape(cliente.get(f"/agenda?responsavel={ana_id}").text)
        assert "<b>Ação:</b> Abordagem inicial" in agenda and "Contato por" not in agenda
        ficha = html_lib.unescape(cliente.get(f"/leads/{lid}").text)
        assert "E-mail · Abordagem inicial" in ficha and "Contato por" not in ficha
        with sessao() as db:
            linhas = metricas.responder_pronta(db, db.get(Usuario, ana_id), "contatar_hoje")["linhas"]
            nomes = [linha[3] for linha in linhas if linha[1] == "Contabil Copia Ltda"]
            assert len(nomes) == 6 and set(nomes) == set(textos_prontos.ANGULOS.values())
        cliente.post(f"/agenda/{copia_id}/feita", data={"csrf": csrf})
        with sessao() as db:
            assert db.get(Tarefa, copia_id).status == "feita"
            historico = db.execute(select(Historico.descricao).where(Historico.lead_id == lid)).scalars().all()
            assert "Abordagem inicial" in historico and not any("Contato por" in h for h in historico)
    finally:
        with sessao() as db:
            for t in _toques(db, cid):
                t.status = "cancelada"
            db.get(Campanha, cid).status = "cancelada"


def test_busca_do_grupo_certy_oferece_o_ritmo(cliente):
    """Resultado da busca (Prospecção): as cadências são as da marca da busca, como na ficha da empresa. O Master na
    plataforma, numa busca do Grupo Certy, vê o ritmo e não vê a cadência só da MS (que não serviria às empresas)."""
    with sessao() as db:
        certy, ms = _ar(db, "grupo-certy"), _ar(db, "ms")
        ana = _pessoa(db, "Ana Clara Souza", "ana.busca@certy.exemplo.com.br")
        busca = Busca(cidade="Recife", estado="PE", quantidade=10, fontes="receita", enriquecer=False,
                      status="concluida", usuario_id=ana.id, tenant_id=certy)
        db.add(busca)
        db.flush()
        lead = _lead(db, "Contabil Da Busca Ltda", ana, "81973130017")
        lead.busca_id, lead.tenant_id = busca.id, certy
        so_da_ms = Cadencia(nome="Cadência só da MS (teste da busca)", tenant_id=ms)
        db.add(so_da_ms)
        db.flush()
        bid, lid, cid_ms, ritmo = busca.id, lead.id, so_da_ms.id, _ritmo(db).nome
    try:
        pagina = html_lib.unescape(cliente.get(f"/prospeccao/busca/{bid}").text)
        assert "Contabil Da Busca Ltda" in pagina
        assert ritmo in pagina and "Cadência só da MS (teste da busca)" not in pagina
    finally:
        with sessao() as db:
            db.delete(db.get(Cadencia, cid_ms))
            db.delete(db.get(Lead, lid))
            db.delete(db.get(Busca, bid))
