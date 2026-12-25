"""SDR Core, o agente do balão (app/agente.py; pedido da Maria em 23/12/2026): quem vê, uma marca por vez, só leitura,
conversas de cada pessoa, limites, prazo de guarda e o módulo ligado por marca. A conversa com a IA é em
test_agente_ia.py."""
import json
import re
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select, update

from app import (agente, agente_atalhos, agente_ferramentas, agente_instrucoes, arquivo_env, autorizacao, config,
                 isolamento, leads_servico, marca, util)
from app.banco import (FabricaSessao, agora, config_propria_da_ar, gravar_config, gravar_config_da_ar, sessao,
                       usar_config_da_ar)
from app.modelos import (Campanha, Certificado, ConexaoWhatsApp, Configuracao, ConfiguracaoAR, Conhecimento,
                         ConversaAgente, Historico, Lead, LogAuditoria, Mensagem, MensagemAgente, MensagemWhatsApp,
                         NotaAgente, Oportunidade, Parceiro, Produto, Tarefa, UsoAgente, Usuario)
from app.renovacao import ORIGEM
from app.seguranca import resumir_senha
from app.web import PERMISSAO_DO_MENU
from conftest import SENHA, csrf_de
from test_isolamento import _entrar, _zerar_limite

DA_MS, DA_CERTY = "SOMENTEDAMS8W", "SOMENTEDACERTY4T"  # cada palavra só existe nos dados de uma marca
FONE, EMAIL, CPF = "(81) 98877-1234", "dona.do.lead@exemplo.com.br", "123.456.789-09"


# ---------------------------------------------------------------- montagem
def _dados_da_marca(db, dono: Usuario, palavra: str) -> SimpleNamespace:
    """Um pouco de tudo o que o agente consulta, com a palavra da marca em cada texto."""
    ar, hoje = dono.tenant_id, date.today()
    lead = Lead(empresa=f"{palavra} Contabilidade", responsavel=f"Rita {palavra}", vendedor_id=dono.id, tenant_id=ar,
                estado="PE", whatsapp="81988771234", email=EMAIL, status="Em conversa", score=71,
                cidade=f"Recife {FONE}", cargo=f"Sócia {FONE}", porte=f"ME {CPF}", origem=f"Indicação de {EMAIL}",
                motivo_perda=f"Ligar {FONE}",
                observacoes=f"Ligar no {FONE} ou {EMAIL}. CPF {CPF}. {palavra}",
                ultimo_contato=agora() - timedelta(days=60))
    camp = Campanha(nome=f"Campanha {palavra}", usuario_id=dono.id, status="ativa", tipo="parceiros", tenant_id=ar,
                    cidade="Recife", estado="PE", canais="whatsapp,email", aprovado_em=agora())
    db.add_all([lead, camp])
    db.flush()
    toque = Tarefa(data=hoje, hora="09:00", lead_id=lead.id, campanha_id=camp.id, usuario_id=dono.id, canal="whatsapp",
                   status="pendente", acao="1º contato", mensagem=f"Texto do toque {palavra}", tenant_id=ar)
    db.add_all([
        toque,
        Tarefa(data=hoje - timedelta(days=1), hora="08:00", lead_id=lead.id, campanha_id=camp.id, usuario_id=dono.id,
               canal="email", status="feita", acao="E-mail", mensagem=f"Já enviado {palavra}", tenant_id=ar),
        Mensagem(canal="email", lead_id=lead.id, campanha_id=camp.id, assunto=f"Assunto {palavra}", status="enviada",
                 corpo=f"Corpo {palavra}", direcao="saida", respondida=True, tenant_id=ar),
        Historico(lead_id=lead.id, tipo="nota", descricao=f"Nota {palavra} {FONE}", tenant_id=ar),
        Oportunidade(lead_id=lead.id, canal="whatsapp", resposta=f"Quero saber mais {palavra} {FONE}", status="nova",
                     resumo=f"Resumo {palavra}", objecoes="Preço", proximo_passo="Ligar", tenant_id=ar),
        Certificado(cliente_nome=f"Cliente {palavra}", tipo="e-CNPJ A1", origem=ORIGEM, lead_id=lead.id, tenant_id=ar,
                    data_vencimento=hoje + timedelta(days=12)),
        Certificado(cliente_nome=f"Vencido {palavra}", tipo="e-CNPJ A1", status="Ativo", tenant_id=ar,
                    data_vencimento=hoje - timedelta(days=3)),
        Produto(nome=f"e-CPF {palavra}", preco=123.45, tenant_id=ar),
        Conhecimento(pergunta=f"Pergunta {palavra}?", resposta=f"Resposta {palavra}", tenant_id=ar)])
    db.flush()
    return SimpleNamespace(lead=lead.id, campanha=camp.id)


CONFIGURACOES = ("modulo_agente", "modulo_campanhas", "agente_nome", "agente_saudacao", "agente_atalhos", "agente_instrucoes",
                 "agente_limite_mes", "agente_limite_dia", "agente_limite_memoria", "texto_comissao")


@pytest.fixture(scope="module")
def marcas(cliente, request):  # também é de test_agente_ia.py, no mesmo banco: o e-mail leva o nome do arquivo
    pessoas = {"ms_admin": ("Ana Agente MS", "admin", "MS Certificação Digital"),
               "ms_vendedora": ("Vera Agente MS", "vendedor", "MS Certificação Digital"),
               "certy_admin": ("Tais Agente Certy", "admin", "Grupo Certy")}
    with sessao() as db:
        gente = {}
        for chave, (nome, perfil, empresa) in pessoas.items():
            u = Usuario(nome=nome, email=f"{chave}.{request.module.__name__}@exemplo.com.br", perfil=perfil,
                        empresa_nome=empresa, senha_hash=resumir_senha(SENHA))
            db.add(u)
            db.flush()
            gente[chave] = u
        dados = {"ms": _dados_da_marca(db, gente["ms_admin"], DA_MS),
                 "certy": _dados_da_marca(db, gente["certy_admin"], DA_CERTY)}
        prontos = {c: SimpleNamespace(id=u.id, email=u.email, nome=u.nome, ar=u.tenant_id) for c, u in gente.items()}
        master = db.execute(select(Usuario).where(Usuario.master.is_(True))).scalars().first().id
    assert prontos["ms_admin"].ar != prontos["certy_admin"].ar
    yield SimpleNamespace(**prontos, dados=dados, master=master)
    with sessao() as db:  # o banco é um só para a rodada inteira: um envio que sobra conta nos limites dos outros testes
        leads = [d.lead for d in dados.values()]
        for tabela in (Mensagem, Tarefa, Historico, Oportunidade, Certificado):
            db.execute(delete(tabela).where(tabela.lead_id.in_(leads)))
        for tabela, coluna in ((Certificado, Certificado.cliente_nome), (Produto, Produto.nome),
                               (Conhecimento, Conhecimento.pergunta)):
            db.execute(delete(tabela).where(coluna.contains(DA_MS) | coluna.contains(DA_CERTY)))
        db.execute(delete(Campanha).where(Campanha.id.in_([d.campanha for d in dados.values()])))
        db.execute(delete(Lead).where(Lead.id.in_(leads)))
        db.execute(update(Usuario).where(Usuario.email.contains(f".{request.module.__name__}@")).values(ativo=False))


@pytest.fixture(autouse=True)
def _limpo(cliente):
    """Cada teste começa sem conversa, sem uso e com a configuração do agente como veio."""
    def limpar():
        with sessao() as db:
            for tabela in (NotaAgente, MensagemAgente, ConversaAgente, UsoAgente):
                db.execute(delete(tabela))
            db.execute(delete(ConfiguracaoAR).where(ConfiguracaoAR.chave.in_(CONFIGURACOES)))
            db.execute(delete(Configuracao).where(Configuracao.chave.in_(CONFIGURACOES)))

    limpar()
    yield
    limpar()


@pytest.fixture()
def com_ia(monkeypatch):
    """A IA ligada, sem ninguém falar com ela: a pergunta fica "pensando"."""
    monkeypatch.setattr(config, "AGENTE_API_KEY", "chave-de-teste")
    chamadas = []
    monkeypatch.setattr(agente, "em_segundo_plano", lambda funcao, *args: chamadas.append((funcao, args)))
    return chamadas


def _logar(quem):
    _zerar_limite()
    return _entrar(quem.email)


def _master_dentro(ar: int):
    """O Admin Master depois de entrar numa marca pelo Painel master."""
    c = _logar(SimpleNamespace(email="admin@teste.com.br"))
    c.post(f"/master/entrar/{ar}", data={"csrf": csrf_de(c.get("/master").text), "motivo": "conferir o agente"})
    c.headers["X-Marca"] = str(ar)
    return c


def _perguntar(c, **dados):
    """Como o balão faz: com a marca da tela aberta (só para o servidor comparar) e o CSRF."""
    pagina = c.get("/minha-conta").text
    return c.post("/api/agente/perguntar", json=dados,
                  headers={"X-CSRF-Token": csrf_de(pagina), "X-Marca": str((_balao(pagina) or {}).get("ar"))})


def _balao(html: str) -> dict | None:
    achado = re.search(r'<script type="application/json" id="agente-dados">(.*?)</script>', html, re.S)
    return json.loads(achado.group(1).replace("<\\/", "</")) if achado else None


class _Sessao:
    """A sessão da tela de uma pessoa, presa à marca dela."""

    def __init__(self, usuario_id: int, entrada: int | None = None):
        self.usuario_id, self.entrada = usuario_id, entrada

    def __enter__(self):
        self.db = FabricaSessao()
        usuario = self.db.get(Usuario, self.usuario_id)
        isolamento.ligar(self.db, usuario, self.entrada)
        ar = isolamento.ar_da_sessao(self.db)
        usar_config_da_ar(self.db, ar)
        return agente_ferramentas.Consultas(self.db, usuario, ar)

    def __exit__(self, *_):
        self.db.close()


# ---------------------------------------------------------------- quem vê o balão
def test_o_balao_aparece_para_a_equipe_com_a_cara_da_marca(marcas):
    for quem, nome in ((marcas.ms_admin, "MS"), (marcas.certy_admin, "Grupo Certy")):
        c = _logar(quem)
        for tela in ("/", "/leads", "/campanhas", "/configuracoes"):
            pagina = c.get(tela).text
            dados = _balao(pagina)
            assert 'class="ag-botao"' in pagina and 'id="agente-pagina"' not in pagina, (nome, tela)
            assert dados and dados["nome"] == "SDR Core" and dados["ar"] == quem.ar and not dados["fora"], (nome, tela)
            assert util.primeiro_nome(quem.nome) in dados["saudacao"] and dados["atalhos"]
            assert "/configuracoes" in dados["telas"] and "/master" not in dados["telas"]  # só estas viram link na resposta
    # na tela do próprio agente a conversa é a da página, sem o balão por cima
    pagina = c.get("/agente").text
    assert 'id="agente-pagina"' in pagina and 'class="ag-botao"' not in pagina


def test_a_tela_que_se_atualiza_sozinha_espera_quem_esta_no_balao():
    pasta = config.PASTA_DO_SISTEMA / "app" / "templates"
    for tela in ("campanha", "busca", "oficial"):
        texto = (pasta / f"{tela}.html").read_text(encoding="utf-8")
        assert "atualizarTela" in texto and "location.reload" not in texto, tela


def test_o_balao_so_leva_as_telas_que_a_pessoa_abre(marcas, cliente):
    telas = _balao(_logar(marcas.ms_vendedora).get("/leads").text)["telas"]
    assert "/leads" in telas and "/fila" in telas and "/configuracoes" not in telas and "/master" not in telas
    assert "/master" in _balao(cliente.get("/leads").text)["telas"]


def test_o_balao_nao_aparece_para_quem_nao_entra_nele(marcas, cliente):
    from fastapi.testclient import TestClient

    from app.main import app

    assert _balao(TestClient(app).get("/login").text) is None
    with sessao() as db:
        parceiro = Parceiro(escritorio="Parceiro do agente", tenant_id=marcas.ms_admin.ar)
        db.add(parceiro)
        db.flush()
        db.add(Usuario(nome="Paty Parceira", email="parceira.agente@exemplo.com.br", perfil="parceiro",
                       parceiro_id=parceiro.id, senha_hash=resumir_senha(SENHA), empresa_nome="MS Certificação Digital"))
    c = _logar(SimpleNamespace(email="parceira.agente@exemplo.com.br"))
    assert c.get("/portal").status_code == 200 and _balao(c.get("/portal").text) is None
    assert _perguntar(c, texto="oi").status_code == 403
    assert c.get("/agente").status_code == 403 and c.get("/api/agente/conversas").status_code == 403
    with sessao() as db:
        db.execute(update(Usuario).where(Usuario.perfil == "parceiro", Usuario.email == "parceira.agente@exemplo.com.br")
                   .values(ativo=False))


def test_o_modulo_desligado_numa_marca_some_so_nela(marcas, cliente):
    ms, certy = _logar(marcas.ms_admin), _logar(marcas.certy_admin)
    assert 'href="/agente"' in certy.get("/leads").text
    with sessao() as db:
        usar_config_da_ar(db, marcas.certy_admin.ar)
        ligados = [m for m, ligado in autorizacao.modulos_ligados(db).items() if ligado]
    assert "agente" in ligados
    cliente.post(f"/master/ar/{marcas.certy_admin.ar}/modulos", data={
        "csrf": csrf_de(cliente.get("/master").text), **{f"m__{m}": "on" for m in ligados if m != "agente"}})
    with sessao() as db:
        assert config_propria_da_ar(db, marcas.certy_admin.ar, "modulo_agente") == "0"
        assert config_propria_da_ar(db, marcas.ms_admin.ar, "modulo_agente") is None
        registro = db.execute(select(LogAuditoria).where(LogAuditoria.mudancas.contains("SDR Core"))
                              .order_by(LogAuditoria.id.desc())).scalars().first()
        assert json.loads(registro.mudancas) == {autorizacao.MODULOS["agente"][0]: ["ligado", "desligado"]}
    pagina = certy.get("/leads").text
    assert _balao(pagina) is None and 'href="/agente"' not in pagina
    recusa = certy.get("/agente")
    assert recusa.status_code == 403 and "SDR Core" in recusa.text
    assert _perguntar(certy, atalho="o_que_faz").status_code == 403
    assert _balao(ms.get("/leads").text)


def test_admin_master_fora_de_uma_marca_e_avisado_e_nada_e_gravado(marcas, cliente, com_ia):
    dados = _balao(cliente.get("/leads").text)
    assert dados["fora"] and dados["atalhos"] == [] and "Painel master" in dados["saudacao"]
    for pedido in ({"texto": "Quem respondeu?"}, {"atalho": "quem_respondeu"}):
        r = _perguntar(cliente, **pedido)
        assert r.status_code == 409 and "Painel master" in r.json()["erro"]
    assert cliente.get("/api/agente/conversas", headers={"X-Marca": "0"}).json() == {"conversas": []}
    assert cliente.get("/agente").status_code == 200
    r = cliente.post("/agente/configurar", data={"csrf": csrf_de(cliente.get("/minha-conta").text), "nome": "Outro"},
                     follow_redirects=False)
    assert r.status_code == 303
    with sessao() as db:
        assert db.execute(select(func.count(ConversaAgente.id))).scalar() == 0
        assert not db.execute(select(Configuracao).where(Configuracao.chave == "agente_nome")).scalars().first()


# ---------------------------------------------------------------- uma marca por vez, só o que a pessoa vê
def _entradas(dados) -> dict:
    return {"get_lead": {"lead_id": dados.lead}, "get_campaign": {"campaign_id": dados.campanha},
            "get_renewals": {"dias": 90}, "get_queue": {"equipe": True}, "get_metrics": {"periodo": "tudo"}}


@pytest.mark.parametrize("quem,minha,outra", [("ms_admin", "ms", "certy"), ("certy_admin", "certy", "ms")])
def test_cada_consulta_so_traz_a_propria_marca(marcas, quem, minha, outra):
    palavra, alheia = (DA_MS, DA_CERTY) if minha == "ms" else (DA_CERTY, DA_MS)
    with _Sessao(getattr(marcas, quem).id) as consultas:
        for ferramenta in agente_ferramentas.FERRAMENTAS:
            texto, erro = agente_ferramentas.executar(consultas, ferramenta.nome,
                                                      _entradas(marcas.dados[minha]).get(ferramenta.nome, {}))
            assert not erro, (ferramenta.nome, texto)
            assert alheia not in texto, ferramenta.nome
            if ferramenta.nome not in ("get_metrics", "get_slots"):  # os números não têm nome de ninguém
                assert palavra in texto, (ferramenta.nome, texto[:300])
        # com o id da outra marca, como se a IA tivesse sido enganada
        for nome, entrada in _entradas(marcas.dados[outra]).items():
            texto, erro = agente_ferramentas.executar(consultas, nome, entrada)
            assert alheia not in texto, nome
            assert erro == (nome in ("get_lead", "get_campaign")), (nome, texto)
        for busca in ("search_leads", "search_campaigns", "get_renewals"):
            texto, erro = agente_ferramentas.executar(consultas, busca, {"busca": alheia})
            assert not erro and '"total": 0' in texto, (busca, texto)


def test_o_admin_master_dentro_de_uma_marca_so_ve_ela(marcas):
    with _Sessao(marcas.master, marcas.certy_admin.ar) as consultas:
        for ferramenta in agente_ferramentas.FERRAMENTAS:
            texto, erro = agente_ferramentas.executar(consultas, ferramenta.nome,
                                                      _entradas(marcas.dados["certy"]).get(ferramenta.nome, {}))
            assert not erro and DA_MS not in texto, (ferramenta.nome, texto[:300])
        assert agente_ferramentas.executar(consultas, "get_lead", {"lead_id": marcas.dados["ms"].lead})[1]
    with pytest.raises(ValueError):  # fora de uma marca não há consulta nenhuma
        with _Sessao(marcas.master):
            pass


def test_a_ia_nao_consegue_escolher_a_marca(marcas):
    with _Sessao(marcas.ms_admin.id) as consultas:
        for campo in ("tenant_id", "tenant", "ar", "marca"):
            texto, erro = agente_ferramentas.executar(consultas, "search_leads", {campo: marcas.certy_admin.ar})
            assert erro and "não existe" in texto
        for campo in (c for f in agente_ferramentas.FERRAMENTAS for c in f.campos):
            assert campo not in ("tenant_id", "tenant", "ar", "marca", "usuario_id", "user_id")
        casos = [("get_lead", {}), ("get_lead", {"lead_id": "abc"}), ("get_lead", {"lead_id": 2**40}),
                 ("get_lead", {"lead_id": -1}), ("get_lead", {"lead_id": True}), ("get_metrics", {"periodo": "1 ano"}),
                 ("search_leads", ["x"]), ("send_message", {}), ("get_queue", {"equipe": "sim"})]
        for nome, entrada in casos:
            assert agente_ferramentas.executar(consultas, nome, entrada)[1], (nome, entrada)


def test_cada_pessoa_so_consulta_o_que_ja_ve_nas_telas(marcas):
    """Tudo o que há na marca é da Ana: a Vera só acha quando a permissão dela alcança os registros dos outros."""
    dados, tudo, proprios = marcas.dados["ms"], autorizacao.TUDO, autorizacao.PROPRIOS
    with _Sessao(marcas.ms_vendedora.id) as consultas:
        def consulta(permissoes: dict, nome: str, **entrada) -> str:
            consultas.usuario.__dict__["_permissoes"] = permissoes
            return agente_ferramentas.executar(consultas, nome, entrada)[0]

        for permissao, nome, entrada in (
                ("leads.ver", "search_leads", {}), ("leads.ver", "get_lead", {"lead_id": dados.lead}),
                ("campanhas.ver", "search_campaigns", {}), ("campanhas.ver", "get_campaign", {"campaign_id": dados.campanha}),
                ("fila.ver", "get_queue", {"equipe": True})):
            assert DA_MS in consulta({permissao: tudo}, nome, **entrada), nome
            assert DA_MS not in consulta({permissao: proprios}, nome, **entrada), nome
        assert DA_MS not in consulta({"fila.ver": tudo}, "get_queue")  # a da equipe, só quando a pergunta pede

        # os dados que são de outra tela só vêm com a permissão dela
        for nome, entrada, da_tela, da_outra, achado in (
                ("get_lead", {"lead_id": dados.lead}, "leads.ver", "renovacao.ver", '"certificados"'),
                ("get_metrics", {}, "painel.ver", "vendas.ver", '"vendas"'),
                ("get_renewals", {"busca": DA_MS}, "vencimentos.ver", "renovacao.ver", f"Cliente {DA_MS}"),
                ("get_renewals", {"busca": DA_MS}, "renovacao.ver", "vencimentos.ver", f"Vencido {DA_MS}")):
            assert achado in consulta({da_tela: tudo, da_outra: tudo}, nome, **entrada), (nome, da_outra)
            assert achado not in consulta({da_tela: tudo}, nome, **entrada), (nome, da_outra)
        assert "clientes_da_renovacao" not in consulta({"vencimentos.ver": tudo}, "get_renewals")
        assert "clientes_das_vendas" not in consulta({"renovacao.ver": tudo}, "get_renewals")

        # e as opções prontas do balão são as do que ela pode ver
        consultas.usuario.__dict__["_permissoes"] = {"leads.ver": proprios}
        assert [a["codigo"] for a in agente_atalhos.para_mostrar(consultas.usuario, "/", [])] == [
            "contatar_hoje", "o_que_faz", "leads_parados"]


def test_sem_permissao_nenhuma_consulta_responde(marcas):
    with _Sessao(marcas.ms_vendedora.id) as consultas:
        consultas.usuario.__dict__["_permissoes"] = {}
        assert agente_ferramentas.sem_acesso(consultas.usuario) == [f.nome for f in agente_ferramentas.FERRAMENTAS]
        for f in agente_ferramentas.FERRAMENTAS:
            texto, erro = agente_ferramentas.executar(consultas, f.nome, _entradas(marcas.dados["ms"]).get(f.nome, {}))
            assert erro and "não tem acesso" in texto and DA_MS not in texto, f.nome


def test_a_consulta_so_le(marcas, monkeypatch):
    """Abrir a tela Vencimentos marca o certificado vencido e cria tarefa; perguntar ao agente não pode mexer em nada."""
    def foto():
        with sessao() as db:
            return [db.execute(select(func.count(t.id))).scalar() for t in (Lead, Campanha, Tarefa, Mensagem, Historico,
                                                                            Oportunidade, Certificado)], db.execute(
                select(Certificado.id, Certificado.status, Certificado.ultimo_alerta).order_by(Certificado.id)).all()

    antes = foto()
    with _Sessao(marcas.ms_admin.id) as consultas:
        for f in agente_ferramentas.FERRAMENTAS:
            agente_ferramentas.executar(consultas, f.nome, _entradas(marcas.dados["ms"]).get(f.nome, {}))
    # e o que uma função do sistema deixe para gravar (até já mandado ao banco) é jogado fora
    original = agente_ferramentas.Consultas.oportunidades

    def que_grava(self, *args, **dados):
        self.db.get(Lead, marcas.dados["ms"].lead).observacoes = "mudou"
        self.db.flush()
        return original(self, *args, **dados)

    monkeypatch.setattr(agente_ferramentas.Consultas, "oportunidades", que_grava)
    with _Sessao(marcas.ms_admin.id) as consultas:
        assert not agente_ferramentas.executar(consultas, "get_opportunities", {})[1]
        consultas.db.commit()
    assert _perguntar(_logar(marcas.ms_admin), atalho="quem_respondeu").status_code == 200  # a opção pronta também
    assert foto() == antes
    with sessao() as db:
        assert db.get(Lead, marcas.dados["ms"].lead).observacoes != "mudou"


def test_telefone_email_e_cpf_nao_saem_das_consultas(marcas):
    with _Sessao(marcas.ms_admin.id) as consultas:
        for f in agente_ferramentas.FERRAMENTAS:
            texto, _ = agente_ferramentas.executar(consultas, f.nome, _entradas(marcas.dados["ms"]).get(f.nome, {}))
            for dado in (FONE, "98877-1234", "988771234", EMAIL, CPF, "12345678909"):
                assert dado not in texto, (f.nome, dado)
        ficha, _ = agente_ferramentas.executar(consultas, "get_lead", {"lead_id": marcas.dados["ms"].lead})
        assert "[telefone]" in ficha and "[e-mail]" in ficha and "[CPF]" in ficha


@pytest.mark.parametrize("texto,certo", [
    ("Ligue (81) 98877-1234 hoje", "Ligue [telefone] hoje"), ("fone 81988771234", "fone [telefone]"),
    ("+55 81 98877-1234", "[telefone]"), ("fixo 81 3422-1234.", "fixo [telefone]."), ("Tel.81999998888", "Tel.[telefone]"),
    ("81 9 9999.8888/81988887777", "[telefone]/[telefone]"), ("3333-4444 ou 0800 123 4567", "[telefone] ou [telefone]"),
    ("https://wa.me/5581999998888", "https://wa.me/[telefone]"), ("cpf 123 456 789 00", "cpf [telefone]"),
    ("ana.b@exemplo.com.br e pronto", "[e-mail] e pronto"), ("josé@exemplo.com.br", "[e-mail]"),
    ("para=ana@exemplo.com.br%2Cbia@exemplo.com.br", "para=[e-mail][e-mail]"),
    ("CPF 123.456.789-09", "CPF [CPF]"), ("Zap 81 98877\u20131234 ou 81\u201098877\u22121234", "Zap [telefone] ou [telefone]"),
    ("CNPJ 12.345.678/0001-90 ou 12345678000190",) * 2, ("R$ 1.234,56 em 12/11/2026 às 09:30",) * 2,
    ("contrato de R$ 12.345.678,00 assinado em 23.12.2026",) * 2, ("3x de 63,30 no dia 15",) * 2,
    ("vence em 2026-12-23, protocolo 100234",) * 2, ("30 empresas, 12 meses, nota 85",) * 2])
def test_tirar_contatos(texto, certo):
    assert util.tirar_contatos(texto) == certo


@pytest.mark.parametrize("pedaco", ["a", "a@", "a.", "1 ", "R$ ", "(+"])
def test_mensagem_enorme_nao_trava_o_servidor(pedaco):
    """65 mil letras cabem numa mensagem do WhatsApp. Sem espaço nenhum, a procura por e-mail levava meio minuto."""
    texto, comeco = pedaco * (65_000 // len(pedaco)), time.perf_counter()
    assert agente_ferramentas.limpo(texto, 400)
    assert time.perf_counter() - comeco < 3


def test_a_ficha_nao_traz_mensagem_de_campanha_de_outra_marca(marcas):
    """Antes de 22/12/2026, uma campanha do Grupo Certy podia usar a ficha da MS: o envio ficou com a marca da ficha."""
    lead = marcas.dados["ms"].lead
    with sessao() as db:
        dela = {"lead_id": lead, "campanha_id": marcas.dados["certy"].campanha, "tenant_id": marcas.ms_admin.ar}
        antigas = [Mensagem(canal="whatsapp", corpo=f"Aqui é {DA_CERTY}", status="enviada", direcao="saida", **dela),
                   Tarefa(data=date.today(), canal="whatsapp", status="pendente", acao=f"Toque {DA_CERTY}", **dela),
                   Mensagem(canal="email", corpo="Avulsa, sem campanha", status="enviada", direcao="saida", lead_id=lead,
                            tenant_id=marcas.ms_admin.ar)]
        db.add_all(antigas)
        db.flush()
        ids = [(type(a), a.id) for a in antigas]
    try:
        with _Sessao(marcas.ms_admin.id) as consultas:
            texto, erro = agente_ferramentas.executar(consultas, "get_lead", {"lead_id": lead})
            assert not erro and DA_CERTY not in texto and "Avulsa" in texto and f"Corpo {DA_MS}" in texto
            # quem não vê os envios também não lê o texto deles aqui
            del consultas.usuario.__dict__["_permissoes"]["envios.ver"]
            texto, erro = agente_ferramentas.executar(consultas, "get_lead", {"lead_id": lead})
            assert not erro and "Avulsa" not in texto and f"Corpo {DA_MS}" not in texto and f"Resumo {DA_MS}" in texto
    finally:
        with sessao() as db:
            for tabela, i in ids:
                db.delete(db.get(tabela, i))


@pytest.fixture()
def conversas(marcas):
    """O mesmo celular conversa com as duas marcas, cada uma pelo número da sua administração. A equipe responde pelo
    celular: esse texto só existe na cópia das conversas."""
    chave, agora_ = "81988771234", agora()
    with sessao() as db:
        for i, (quem, palavra) in enumerate(((marcas.ms_admin, DA_MS), (marcas.certy_admin, DA_CERTY))):
            db.add(ConexaoWhatsApp(id=f"u{quem.id}", nome=f"Número de {quem.nome}", dono_id=quem.id, tenant_id=quem.ar))
            comum = {"telefone": chave, "conexao": f"u{quem.id}", "tenant_id": quem.ar}
            db.add_all(MensagemWhatsApp(id_wl=990_001_000 + 10 * i + n, criado_em=agora_ - timedelta(minutes=60 - n),
                                        **{**comum, **m}) for n, m in enumerate((
                {"direcao": "saida", "texto": f"Corpo no zap {palavra}", "status": "enviada", "origem": "sdr",
                 "visualizada_em": agora_},
                {"direcao": "entrada", "texto": f"Pode me ligar no {FONE}? {palavra}", "status": "recebida"},
                {"direcao": "saida", "texto": f"Ligo às 15h {palavra}", "status": "enviada", "origem": "celular"},
                {"direcao": "saida", "texto": f"Apagada {palavra}", "status": "enviada", "apagada_em": agora_},
                {"direcao": "entrada", "texto": "", "status": "recebida", "anexo": "audio"})))
    yield chave
    with sessao() as db:
        db.execute(delete(MensagemWhatsApp).where(MensagemWhatsApp.id_wl >= 990_001_000))
        db.execute(delete(ConexaoWhatsApp).where(ConexaoWhatsApp.id.in_([f"u{marcas.ms_admin.id}",
                                                                         f"u{marcas.certy_admin.id}"])))


def test_a_ficha_traz_a_conversa_do_whatsapp_da_marca_e_dos_numeros_da_pessoa(marcas, conversas):
    def conversa(quem, dados, sem=""):
        with _Sessao(quem.id) as consultas:
            if sem:
                autorizacao.efetivas(consultas.usuario, consultas.db)
                consultas.usuario.__dict__["_permissoes"].pop(sem, None)
            texto, erro = agente_ferramentas.executar(consultas, "get_lead", {"lead_id": dados.lead})
            assert not erro, texto
            return json.loads(texto).get("conversa_no_whatsapp_da_mais_nova_para_a_mais_velha", []), texto

    for quem, minha, palavra, alheia in ((marcas.ms_admin, "ms", DA_MS, DA_CERTY),
                                         (marcas.certy_admin, "certy", DA_CERTY, DA_MS)):
        linhas, texto = conversa(quem, marcas.dados[minha])
        assert [(m["de"], m["texto"], m.get("situacao", "")) for m in linhas] == [
            ("o lead", "(áudio)", ""), ("a nossa equipe", f"Ligo às 15h {palavra}", ""),
            ("o lead", f"Pode me ligar no [telefone]? {palavra}", ""),
            ("a nossa equipe", f"Corpo no zap {palavra}", "lida")]
        assert alheia not in texto and "Apagada" not in texto and "98877" not in texto
        assert conversa(quem, marcas.dados[minha], sem="conversas.ver")[0] == []
    # o número é da Ana e não está compartilhado: outra pessoa da mesma marca, que abre a ficha, não lê a conversa dele
    lead = marcas.dados["ms"].lead
    with sessao() as db:
        db.get(Lead, lead).vendedor_id = marcas.ms_vendedora.id
    try:
        assert conversa(marcas.ms_vendedora, marcas.dados["ms"])[0] == []
        with sessao() as db:
            db.get(ConexaoWhatsApp, f"u{marcas.ms_admin.id}").compartilhada_com = json.dumps([marcas.ms_vendedora.id])
        assert len(conversa(marcas.ms_vendedora, marcas.dados["ms"])[0]) == 4
    finally:
        with sessao() as db:
            db.get(Lead, lead).vendedor_id = marcas.ms_admin.id


def test_o_envio_que_esta_na_conversa_nao_vai_duas_vezes_e_o_resumo_conta_com_ela(marcas, conversas):
    ms = marcas.ms_admin
    with sessao() as db:
        lead = Lead(empresa=f"Sem campanha {DA_MS}", vendedor_id=ms.id, whatsapp="81988771234", tenant_id=ms.ar)
        db.add(lead)
        db.flush()
        for corpo in (f"Corpo no zap {DA_MS}", f"Só na lista {DA_MS}"):
            db.add(Mensagem(canal="whatsapp", lead_id=lead.id, corpo=corpo, status="enviada", direcao="saida",
                            tenant_id=ms.ar))
        novo = lead.id
    try:
        with _Sessao(ms.id) as consultas:
            texto, erro = agente_ferramentas.executar(consultas, "get_lead", {"lead_id": novo})
            assert not erro and texto.count("Corpo no zap") == 1 and texto.count("Só na lista") == 1
        c = _logar(ms)
        resumo = _perguntar(c, atalho="resumir_lead", pagina=f"/leads/{novo}").json()["mensagens"][1]["texto"]
        assert "Última mensagem dele" in resumo and '"(áudio)"' in resumo and "não respondeu" not in resumo
        with sessao() as db:
            db.execute(delete(MensagemWhatsApp).where(MensagemWhatsApp.direcao == "entrada",
                                                      MensagemWhatsApp.id_wl >= 990_001_000))
        resumo = _perguntar(c, atalho="resumir_lead", pagina=f"/leads/{novo}").json()["mensagens"][1]["texto"]
        assert "Ainda não respondeu: já recebeu 3 mensagens." in resumo
    finally:
        with sessao() as db:
            db.execute(delete(Mensagem).where(Mensagem.lead_id == novo))
            db.delete(db.get(Lead, novo))


def test_o_link_de_whatsapp_no_site_e_o_lead_anonimizado_nao_vao_para_a_ia(marcas):
    dados = marcas.dados["ms"]
    with sessao() as db:
        db.get(Lead, dados.lead).site = "https://wa.me/5581988771234"
    with _Sessao(marcas.ms_admin.id) as consultas:
        assert "wa.me" not in agente_ferramentas.executar(consultas, "get_lead", {"lead_id": dados.lead})[0]
    with sessao() as db:
        db.get(Lead, dados.lead).site = "www.exemplo.com.br"
        db.get(Lead, dados.lead).anonimizado = True
    try:
        with _Sessao(marcas.ms_admin.id) as consultas:
            texto, erro = agente_ferramentas.executar(consultas, "get_campaign", {"campaign_id": dados.campanha})
            assert not erro and f"Campanha {DA_MS}" in texto and "Texto do toque" not in texto
            assert agente_ferramentas.executar(consultas, "get_lead", {"lead_id": dados.lead})[1]
    finally:
        with sessao() as db:
            db.get(Lead, dados.lead).anonimizado = False
    with _Sessao(marcas.ms_admin.id) as consultas:
        assert '"site": "exemplo.com.br"' in agente_ferramentas.executar(consultas, "get_lead", {"lead_id": dados.lead})[0]


# ---------------------------------------------------------------- o que ele sabe
def test_a_parte_global_nao_tem_marca_nem_data():
    texto = agente_instrucoes.INSTRUCOES
    for palavra in ("MS Certificação", "Grupo Certy", "Certy", "mscertificados", "Maria", "Paulo", "2026", "R$ "):
        assert palavra not in texto, palavra
    assert "MS" not in re.findall(r"\b[A-Z]{2,}\b", texto)
    links = {link.split("?")[0].split("#")[0] for link in re.findall(r"\]\((/[^)]*)\)", texto)} - {"/caminho"}
    assert len(links) > 20 and links - {"/campanhas/nova"} <= set(PERMISSAO_DO_MENU)


def test_a_parte_da_marca_e_so_dela(marcas):
    with sessao() as db:
        gravar_config(db, "texto_comissao", f"10% da {DA_MS}")  # valor da plataforma: não é de nenhuma marca
        gravar_config_da_ar(db, marcas.certy_admin.ar, "texto_comissao", f"7% {DA_CERTY}")
        gravar_config_da_ar(db, marcas.certy_admin.ar, "agente_instrucoes", f"Instrução {DA_CERTY}")
        gravar_config(db, "agente_instrucoes", f"Instrução {DA_MS}")
        gravar_config(db, "agente_nome", "Nome da plataforma")
    for quem, minha, alheia in ((marcas.ms_admin, DA_MS, DA_CERTY), (marcas.certy_admin, DA_CERTY, DA_MS)):
        with _Sessao(quem.id) as consultas:
            ajustes = agente.ajustes_da_marca(consultas.db, quem.ar)
            assert ajustes["nome"] == "SDR Core"
            texto = agente_instrucoes.da_marca(consultas.db, quem.ar, marca.da_ar(consultas.db, quem.ar), ajustes)
        assert f"Pergunta {minha}?" in texto and alheia not in texto
        assert "Não cite valor nem porcentagem" in texto if minha == DA_MS else f"7% {DA_CERTY}" in texto
        assert (f"Instrução {minha}" in texto) == (minha == DA_CERTY)


def test_a_ia_le_as_respostas_mais_novas_da_base(marcas):
    """A nota "Resposta incorreta" manda escrever o certo na Base de conhecimento: a que acabou de entrar não pode ficar de fora."""
    quem, cabem = marcas.certy_admin, agente_instrucoes.PERGUNTAS_DA_BASE
    with sessao() as db:
        db.add_all([Conhecimento(pergunta=f"Da base {i}?", resposta=f"Certa {i}.", tenant_id=quem.ar) for i in range(cabem)])
    try:
        with _Sessao(quem.id) as consultas:
            texto = agente_instrucoes.da_marca(consultas.db, quem.ar, marca.da_ar(consultas.db, quem.ar),
                                               agente.ajustes_da_marca(consultas.db, quem.ar))
    finally:
        with sessao() as db:
            db.execute(delete(Conhecimento).where(Conhecimento.pergunta.like("Da base %")))
    assert f"Da base {cabem - 1}? → Certa {cabem - 1}." in texto and f"Pergunta {DA_CERTY}?" not in texto
    assert texto.index("Da base 0?") < texto.index("Da base 9?")


def test_o_contexto_leva_a_marca_a_pessoa_e_o_que_esta_aberto(marcas):
    with _Sessao(marcas.ms_admin.id) as consultas:
        lead = consultas.achar_lead(marcas.dados["ms"].lead)
        camp = consultas.achar_campanha(marcas.dados["ms"].campanha)
        assert consultas.achar_lead(marcas.dados["certy"].lead) is None
        assert consultas.achar_campanha(marcas.dados["certy"].campanha) is None
        dados = json.loads(agente_instrucoes.contexto(consultas.usuario, marca.da_ar(consultas.db, consultas.ar),
                                                      datetime(2026, 12, 23, 9, 5), "Leads", lead, camp))
    assert dados["tenant"]["id"] == marcas.ms_admin.ar and dados["user"] == {"id": marcas.ms_admin.id, "name": "Ana",
                                                                          "role": "admin"}
    assert dados["lead"]["id"] == lead.id and DA_MS in dados["lead"]["company"]
    assert dados["campaign"] == {"id": camp.id, "name": f"Campanha {DA_MS}"}
    assert dados["screen"] == "Leads" and "/leads" in dados["screens"] and "/portal" not in dados["screens"]
    assert dados["now"] == "quarta-feira, 23/12/2026 09:05"


# ---------------------------------------------------------------- opções prontas (sem IA)
def test_as_opcoes_prontas_respondem_sem_ia_e_sem_contar(marcas):
    c = _logar(marcas.ms_admin)
    lead, campanha = f"/leads/{marcas.dados['ms'].lead}", f"/campanhas/{marcas.dados['ms'].campanha}"
    for codigo, pagina, deve_ter in (
            ("contatar_hoje", "/", DA_MS), ("quem_respondeu", "/", DA_MS), ("minhas_campanhas", "/", DA_MS),
            ("vencimentos", "/", DA_MS), ("leads_parados", "/", ""), ("vagas", "/", "O quadro completo fica"),
            ("o_que_faz", "/", "Use uma das opções"),
            ("resumir_lead", lead, DA_MS), ("esta_campanha", campanha, DA_MS)):
        r = _perguntar(c, atalho=codigo, pagina=pagina)
        assert r.status_code == 200, (codigo, r.text)
        pergunta, resposta = r.json()["mensagens"]
        assert pergunta["papel"] == "pessoa" and pergunta["texto"] == agente_atalhos.POR_CODIGO[codigo].texto
        assert resposta["situacao"] == "pronta" and deve_ter in resposta["texto"], (codigo, resposta["texto"])
        assert DA_CERTY not in resposta["texto"] and "98877" not in resposta["texto"] and EMAIL not in resposta["texto"]
        for link in re.findall(r"\]\(([^)]*)\)", resposta["texto"]):
            assert link.startswith("/") and c.get(link).status_code == 200, (codigo, link)
    with sessao() as db:
        assert db.execute(select(func.count(UsoAgente.id))).scalar() == 0
    # a opção de uma tela não vale em outra, e a do lead de outra marca não abre
    assert _perguntar(c, atalho="resumir_lead", pagina="/").status_code == 409
    assert _perguntar(c, atalho="nao_existe", pagina="/").status_code == 409
    r = _perguntar(c, atalho="resumir_lead", pagina=f"/leads/{marcas.dados['certy'].lead}")
    assert r.status_code == 409 and DA_CERTY not in r.text


def test_nome_de_lead_nao_vira_link_nem_negrito():
    assert agente_atalhos._simples("Loja [clique](http://mal.exemplo) **já**\n`x`") == "Loja clique(http://mal.exemplo) já x"
    assert agente_atalhos._empresa({"empresa": "A](/sair) [B", "link": "/leads/1"}) == "[A(/sair) B](/leads/1)"


def test_as_opcoes_mudam_com_a_tela_e_com_a_ia(marcas, monkeypatch):
    c = _logar(marcas.ms_admin)
    with sessao() as db:
        gravar_config_da_ar(db, marcas.ms_admin.ar, "agente_atalhos", json.dumps(["Como vender e-CNPJ?"]))
    lead = f"/leads/{marcas.dados['ms'].lead}"
    textos = [a["texto"] for a in _balao(c.get(lead).text)["atalhos"]]
    assert textos[0] == "Resuma este lead" and "Escreva uma mensagem para este lead" not in textos
    assert "Como vender e-CNPJ?" not in textos  # sem IA, só o que o sistema responde sozinho
    monkeypatch.setattr(config, "AGENTE_API_KEY", "chave-de-teste")
    textos = [a["texto"] for a in _balao(c.get(lead).text)["atalhos"]]
    assert textos[:2] == ["Resuma este lead", "Escreva uma mensagem para este lead"] and len(textos) == 6
    assert _balao(c.get("/leads").text)["atalhos"][0]["texto"] == "Como vender e-CNPJ?"


def test_para_quem_pediu_para_sair_nao_ha_mensagem(marcas, com_ia):
    c, lead = _logar(marcas.ms_admin), marcas.dados["ms"].lead
    with sessao() as db:
        db.get(Lead, lead).opt_out = True
    try:
        r = _perguntar(c, atalho="mensagem_lead", pagina=f"/leads/{lead}").json()["mensagens"][1]
        assert r["situacao"] == "pronta" and "pediu para não receber" in r["texto"] and com_ia == []
        with _Sessao(marcas.ms_admin.id) as consultas:
            dados = json.loads(agente_instrucoes.contexto(consultas.usuario, marca.da_ar(consultas.db, consultas.ar),
                                                          agora(), "Leads", consultas.achar_lead(lead)))
            assert dados["lead"]["pediu_para_sair"] is True
    finally:
        with sessao() as db:
            db.get(Lead, lead).opt_out = False
    assert '"pediu_para_sair": não escreva' in agente_instrucoes.INSTRUCOES


def test_tela_aberta_em_outra_marca_nao_le_nem_grava(marcas, com_ia):
    """O Admin Master troca de marca em outra aba: a aba antiga não pode ler, escrever nem apagar na marca nova."""
    c = _logar(marcas.certy_admin)
    csrf = csrf_de(c.get("/minha-conta").text)
    r = _perguntar(c, atalho="o_que_faz").json()
    conversa, resposta = r["conversa"]["id"], r["mensagens"][1]["id"]
    for da_tela in (str(marcas.ms_admin.ar), "0", ""):
        cabecalho = {"X-CSRF-Token": csrf, "X-Marca": da_tela}
        pedidos = [c.get(f"/api/agente/{fim}", headers=cabecalho)
                   for fim in ("conversas", f"conversas/{conversa}", f"mensagens/{resposta}")]
        pedidos += [c.post(f"/api/agente/{fim}", json=dados, headers=cabecalho)
                    for fim, dados in ((f"conversas/{conversa}/apagar", {}), ("perguntar", {"texto": "Quem respondeu?"}),
                                       ("perguntar", {"atalho": "quem_respondeu"}))]
        assert [(r.status_code, "outra aba" in r.json()["erro"]) for r in pedidos] == [(403, True)] * 6
    for da_tela in ({"marca": marcas.ms_admin.ar}, {}):
        r = c.post("/agente/configurar", data={"csrf": csrf, "nome": "Da outra", **da_tela})
        assert "Nada foi salvo" in r.text
    with sessao() as db:
        assert agente.ajustes_da_marca(db, marcas.certy_admin.ar)["nome"] == "SDR Core"
        assert db.execute(select(func.count(MensagemAgente.id))).scalar() == 2
    assert com_ia == []


def test_a_chave_que_acabou_de_ser_salva_ja_vale(marcas, monkeypatch):
    """O servidor roda duas cópias do sistema, e a outra só relê as configurações a cada 30 segundos."""
    monkeypatch.setattr(agente, "em_segundo_plano", lambda funcao, *args: agente.soltar_trava(
        f"agente:{marcas.ms_admin.id}", args[4]))
    monkeypatch.setattr(arquivo_env, "carregar_do_banco",
                        lambda forcar=False: forcar and monkeypatch.setattr(config, "AGENTE_API_KEY", "recem-salva"))
    c, pagina = _logar(marcas.ms_admin), f"/leads/{marcas.dados['ms'].lead}"
    for pedido in ({"texto": "Crie uma campanha para contadores"}, {"atalho": "mensagem_lead", "pagina": pagina}):
        monkeypatch.setattr(config, "AGENTE_API_KEY", "")
        assert _perguntar(c, **pedido).json()["mensagens"][1]["situacao"] == "pensando"


def test_sem_ia_a_pergunta_escrita_e_respondida_com_o_aviso(marcas):
    c = _logar(marcas.ms_admin)
    r = _perguntar(c, texto="Crie uma campanha para contadores")
    assert r.status_code == 200 and "a IA não está ligada" in r.json()["mensagens"][1]["texto"]
    with sessao() as db:
        assert db.execute(select(func.count(UsoAgente.id))).scalar() == 0


# ---------------------------------------------------------------- conversas
def test_a_conversa_e_so_da_pessoa_e_da_marca(marcas, cliente):
    ana, vera, tais = _logar(marcas.ms_admin), _logar(marcas.ms_vendedora), _logar(marcas.certy_admin)
    dela = _perguntar(ana, atalho="o_que_faz").json()
    conversa, resposta = dela["conversa"]["id"], dela["mensagens"][1]["id"]
    segunda = _perguntar(ana, atalho="quem_respondeu", conversa=conversa).json()
    assert segunda["conversa"]["id"] == conversa
    assert len(ana.get(f"/api/agente/conversas/{conversa}").json()["mensagens"]) == 4
    assert [c["id"] for c in ana.get("/api/agente/conversas").json()["conversas"]] == [conversa]
    for outra, da_tela in ((vera, marcas.ms_vendedora.ar), (tais, marcas.certy_admin.ar), (cliente, 0)):
        cabecalho = {"X-Marca": str(da_tela), "X-CSRF-Token": csrf_de(outra.get("/minha-conta").text)}
        assert outra.get(f"/api/agente/conversas/{conversa}", headers=cabecalho).status_code == 404
        assert outra.get(f"/api/agente/mensagens/{resposta}", headers=cabecalho).status_code == 404
        assert outra.get("/api/agente/conversas", headers=cabecalho).json()["conversas"] == []
        assert outra.post(f"/api/agente/conversas/{conversa}/apagar", headers=cabecalho).json() == {"ok": True}
    with sessao() as db:  # sem o filtro automático das telas, a própria consulta separa as marcas
        dona = db.get(Usuario, marcas.ms_admin.id)
        for ar in (marcas.ms_admin.ar, marcas.certy_admin.ar):
            achou = [agente.achar_conversa(db, dona, ar, conversa), agente.mensagem(db, dona, ar, resposta)]
            assert all(achou) if ar == dona.tenant_id else achou == [None, None]
    # quem manda o número da conversa de outra pessoa começa uma conversa nova, dela
    nova = _perguntar(vera, atalho="o_que_faz", conversa=conversa).json()["conversa"]["id"]
    assert nova != conversa and len(ana.get(f"/api/agente/conversas/{conversa}").json()["mensagens"]) == 4
    for estranho in ("0", "-1", "abc", str(2**40)):
        assert ana.get(f"/api/agente/conversas/{estranho}").status_code == 404
        assert ana.get(f"/api/agente/mensagens/{estranho}").status_code == 404
    csrf = csrf_de(ana.get("/minha-conta").text)
    assert ana.post(f"/api/agente/conversas/{conversa}/apagar", headers={"X-CSRF-Token": csrf}).json() == {"ok": True}
    assert ana.get(f"/api/agente/conversas/{conversa}").status_code == 404
    with sessao() as db:
        assert db.execute(select(func.count(MensagemAgente.id)).where(MensagemAgente.conversa_id == conversa)).scalar() == 0


def test_perguntar_exige_o_csrf_e_quem_entrou(marcas):
    from fastapi.testclient import TestClient

    from app.main import app

    c = _logar(marcas.ms_admin)
    assert c.post("/api/agente/perguntar", json={"atalho": "o_que_faz"}).status_code == 403
    assert c.post("/api/agente/conversas/1/apagar").status_code == 403
    assert c.post("/agente/configurar", data={"nome": "X"}).status_code == 403
    assert TestClient(app).get("/api/agente/conversas").status_code == 401
    assert _perguntar(c, texto="   ").status_code == 400
    assert _perguntar(c, texto="a" * 2001).status_code == 400


# ---------------------------------------------------------------- a pergunta para a IA e os limites
def test_uma_pergunta_por_vez_e_a_resposta_que_nao_chega(marcas, com_ia):
    c = _logar(marcas.ms_admin)
    r = _perguntar(c, texto="Escreva um follow-up", pagina="/leads").json()
    assert r["mensagens"][1]["situacao"] == "pensando" and len(com_ia) == 1
    funcao, args = com_ia[0]
    assert funcao is agente._responder and args[1:4] == (marcas.ms_admin.id, marcas.ms_admin.ar, "/leads")
    recusa = _perguntar(c, texto="Outra")
    assert recusa.status_code == 409 and "anterior" in recusa.json()["erro"]
    assert _perguntar(c, atalho="o_que_faz").status_code == 200  # as opções prontas não esperam
    ident = r["mensagens"][1]["id"]
    assert c.get(f"/api/agente/mensagens/{ident}").json()["situacao"] == "pensando"
    with sessao() as db:  # o servidor reiniciou no meio
        db.get(MensagemAgente, ident).criado_em = agora() - timedelta(seconds=agente.SEGUNDOS_PENSANDO + 5)
    assert c.get(f"/api/agente/mensagens/{ident}").json()["situacao"] == "erro"
    from app.trabalhos import soltar_trava

    soltar_trava(f"agente:{marcas.ms_admin.id}", args[4])
    # "Tentar de novo": a pergunta que falhou sai e entra outra vez no fim
    r2 = _perguntar(c, texto="Escreva um follow-up", conversa=r["conversa"]["id"], no_lugar_de=ident)
    assert r2.status_code == 200, r2.text
    textos = [(m["papel"], m["situacao"]) for m in
              c.get(f"/api/agente/conversas/{r['conversa']['id']}").json()["mensagens"]]
    assert textos == [("pessoa", "pronta"), ("agente", "pensando")]
    soltar_trava(f"agente:{marcas.ms_admin.id}", com_ia[1][1][4])


def test_o_uso_e_contado_por_marca_no_mes_e_por_pessoa_no_dia(marcas):
    ms, certy, hoje = marcas.ms_admin.ar, marcas.certy_admin.ar, agora().date()
    mes_passado = hoje.replace(day=1) - timedelta(days=1)
    with sessao() as db:
        db.add_all(UsoAgente(tenant_id=ar, usuario_id=quem.id, dia=dia, perguntas=n, custo=n * 1_000_000) for ar, quem, dia, n in (
            (ms, marcas.ms_admin, hoje, 2), (ms, marcas.ms_vendedora, hoje, 3), (ms, marcas.ms_admin, mes_passado, 100),
            (certy, marcas.certy_admin, hoje, 40)))
    with sessao() as db:
        assert agente.usadas_hoje(db, db.get(Usuario, marcas.ms_admin.id), ms) == 2
        assert [(agente.usadas_no_mes(db, ar), agente.custo_do_mes(db, ar)) for ar in (ms, certy)] == [(5, 5), (40, 40)]


def test_limites_por_pessoa_e_por_marca(marcas, com_ia):
    c, certy = _logar(marcas.ms_admin), _logar(marcas.certy_admin)
    with sessao() as db:
        assert agente.limites(db, marcas.ms_admin.ar) == (300, 30)
        gravar_config_da_ar(db, marcas.ms_admin.ar, "agente_limite_dia", "2")
        gravar_config_da_ar(db, marcas.ms_admin.ar, "agente_limite_mes", "5")
        db.add(UsoAgente(tenant_id=marcas.ms_admin.ar, usuario_id=marcas.ms_admin.id, dia=agora().date(), perguntas=2))
    r = _perguntar(c, texto="Mais uma")
    assert r.status_code == 429 and "2 perguntas de hoje" in r.json()["erro"]
    assert _perguntar(c, atalho="o_que_faz").status_code == 200
    with sessao() as db:  # o mês é da marca toda
        db.add(UsoAgente(tenant_id=marcas.ms_admin.ar, usuario_id=marcas.master, perguntas=3,
                         dia=agora().date().replace(day=1)))
    vera = _logar(marcas.ms_vendedora)
    r = _perguntar(vera, texto="Uma pergunta")
    assert r.status_code == 429 and "5 perguntas deste mês" in r.json()["erro"]
    assert com_ia == []
    assert _perguntar(certy, texto="Na outra marca nada mudou").status_code == 200
    from app.trabalhos import soltar_trava

    soltar_trava(f"agente:{marcas.certy_admin.id}", com_ia[0][1][4])


# ---------------------------------------------------------------- configurar
def test_configurar_e_por_marca_e_os_limites_sao_do_admin_master(marcas, cliente):
    ana, vera, tais = _logar(marcas.ms_admin), _logar(marcas.ms_vendedora), _logar(marcas.certy_admin)
    dados = {"nome": "  Certinha  ", "saudacao": "Oi! Vamos vender?", "instrucoes": "Trate por você.\r\nSem gíria.",
             "atalho": ["Como responder objeção de preço?", "", "  "], "limite_mes": "99999", "limite_dia": "999"}
    assert vera.post("/agente/configurar", data={**dados, "csrf": csrf_de(vera.get("/minha-conta").text)}).status_code \
        == 403
    assert 'action="/agente/configurar"' not in vera.get("/agente").text
    pagina = tais.get("/agente").text
    assert 'action="/agente/configurar"' in pagina and 'name="limite_mes"' not in pagina
    assert f'name="marca" value="{marcas.certy_admin.ar}"' in pagina
    r = tais.post("/agente/configurar", data={**dados, "csrf": csrf_de(pagina), "marca": marcas.certy_admin.ar})
    assert r.status_code == 200
    with sessao() as db:
        ajustes = agente.ajustes_da_marca(db, marcas.certy_admin.ar)
        assert ajustes == {"nome": "Certinha", "saudacao": "Oi! Vamos vender?", "instrucoes": "Trate por você.\nSem gíria.",
                           "atalhos": ["Como responder objeção de preço?"]}
        assert agente.limites(db, marcas.certy_admin.ar) == (300, 30)  # os limites são do Admin Master
        assert agente.ajustes_da_marca(db, marcas.ms_admin.ar)["nome"] == "SDR Core"
        registro = db.execute(select(LogAuditoria).where(LogAuditoria.entidade == "agente")
                              .order_by(LogAuditoria.id.desc())).scalars().first()
        assert registro.usuario_id == marcas.certy_admin.id and registro.modulo == "SDR Core"
    dela = tais.get("/leads").text
    assert _balao(dela)["nome"] == "Certinha" and _balao(dela)["saudacao"] == "Oi! Vamos vender?"
    assert re.search(r'<a [^>]*href="/agente"[^>]*>(?:(?!</a>).)*Certinha', dela, re.S)  # no menu também
    assert _balao(ana.get("/leads").text)["nome"] == "SDR Core"


def test_o_admin_master_dentro_da_marca_muda_os_limites(marcas):
    c = _master_dentro(marcas.certy_admin.ar)
    pagina = c.get("/agente").text
    assert 'name="limite_mes"' in pagina
    c.post("/agente/configurar", data={"csrf": csrf_de(pagina), "marca": marcas.certy_admin.ar, "nome": "",
                                       "limite_mes": "50", "limite_dia": "5"})
    with sessao() as db:
        assert agente.limites(db, marcas.certy_admin.ar) == (50, 5) and agente.limites(db, marcas.ms_admin.ar) == (300, 30)


# ---------------------------------------------------------------- LGPD
def test_as_conversas_antigas_saem_sozinhas(marcas):
    c = _logar(marcas.ms_admin)
    velha = _perguntar(c, atalho="o_que_faz").json()["conversa"]["id"]
    nova = _perguntar(c, atalho="o_que_faz").json()["conversa"]["id"]
    with sessao() as db:
        db.get(ConversaAgente, velha).atualizado_em = agora() - timedelta(days=agente.DIAS_GUARDA + 1)
    with sessao() as db:
        assert agente.apagar_antigas(db) == 1
    with sessao() as db:
        assert [i for i in db.execute(select(ConversaAgente.id)).scalars()] == [nova]
        assert set(db.execute(select(MensagemAgente.conversa_id)).scalars()) == {nova}


def test_anonimizar_o_lead_apaga_as_conversas_que_o_consultaram(marcas):
    c = _logar(marcas.ms_admin)
    pagina = f"/leads/{marcas.dados['ms'].lead}"
    cita = _perguntar(c, atalho="resumir_lead", pagina=pagina).json()["conversa"]["id"]
    _perguntar(c, atalho="o_que_faz", conversa=cita)
    outra = _perguntar(c, atalho="o_que_faz").json()["conversa"]["id"]
    with sessao() as db:
        assert f"|{marcas.dados['ms'].lead}|" in db.execute(select(MensagemAgente.leads).where(
            MensagemAgente.conversa_id == cita, MensagemAgente.papel == "agente").order_by(MensagemAgente.id)).scalars().first()
    db = FabricaSessao()
    try:
        leads_servico.anonimizar(db.get(Lead, marcas.dados["ms"].lead), manter_bloqueio=True)
        db.flush()
        assert list(db.execute(select(ConversaAgente.id)).scalars()) == [outra]
    finally:
        db.rollback()  # os outros testes ainda usam o lead
        db.close()


def test_a_conversa_nao_vai_na_exportacao_da_marca_mas_sai_com_ela(marcas, tmp_path):
    """Só quem começou a conversa vê: a exportação leva os leads e as campanhas, não o que cada pessoa perguntou nem a nota
    que ela deu."""
    from sqlalchemy import create_engine

    from app import ars
    from app.banco import motor

    c = _logar(marcas.certy_admin)
    resposta = _perguntar(c, atalho="quem_respondeu").json()["mensagens"][1]["id"]
    assert _notar(c, resposta, boa=False, motivos=["longa"]).status_code == 200
    with sessao() as db:
        db.add(UsoAgente(tenant_id=marcas.certy_admin.ar, usuario_id=marcas.certy_admin.id, dia=agora().date(), perguntas=1))
    destino = create_engine(f"sqlite:///{(tmp_path / 'exportacao.db').as_posix()}")
    contagem = ars.exportar(motor, marcas.certy_admin.ar, destino)
    destino.dispose()
    da_pessoa = {"agente_conversas", "agente_mensagens", "agente_notas"}
    assert not da_pessoa & contagem.keys() and contagem["agente_uso"] == 1
    assert {*da_pessoa, "agente_uso"} <= {t.name for t in ars._tabelas_da_ar()}  # o apagar


# ---------------------------------------------------------------- a nota da equipe (os polegares)
def _notar(c, mensagem_id, **nota):
    return c.post(f"/api/agente/mensagens/{mensagem_id}/nota", json=nota, headers=_cabecalhos(c))


def _cabecalhos(c) -> dict:
    pagina = c.get("/agente").text
    return {"X-CSRF-Token": csrf_de(pagina), "X-Marca": str(json.loads(re.search(
        r'id="agente-dados">(.*?)</script>', pagina, re.S).group(1))["ar"])}


def test_a_nota_da_resposta_grava_muda_e_sai(marcas):
    c = _logar(marcas.ms_vendedora)
    r = _perguntar(c, atalho="o_que_faz").json()
    pergunta, resposta = (m["id"] for m in r["mensagens"])
    assert r["mensagens"][1]["nota"] is None
    assert _notar(c, resposta, boa=True).json() == {"nota": {"boa": True, "motivos": []}}
    # o motivo é do lado escolhido: o que não existe, ou é do outro polegar, não entra
    assert _notar(c, resposta, boa=False, motivos=["longa", "correta", "x|y", 3]).json() == {
        "nota": {"boa": False, "motivos": ["longa"]}}
    guardada = c.get(f"/api/agente/conversas/{r['conversa']['id']}", headers=_cabecalhos(c)).json()["mensagens"]
    assert [m["nota"] for m in guardada] == [None, {"boa": False, "motivos": ["longa"]}]
    with sessao() as db:
        nota = db.execute(select(NotaAgente)).scalars().one()
        assert (nota.tenant_id, nota.usuario_id, nota.pedido) == (marcas.ms_vendedora.ar, marcas.ms_vendedora.id, "o_que_faz")
    assert _notar(c, pergunta, boa=True).status_code == 404  # só a resposta do agente tem nota
    assert _notar(c, resposta, boa="sim").status_code == 400
    assert _notar(c, resposta, boa=None).json() == {"nota": None}
    with sessao() as db:
        assert not db.execute(select(NotaAgente)).first()


def test_a_nota_e_so_da_propria_conversa_e_o_total_fica(marcas):
    c = _logar(marcas.ms_vendedora)
    r = _perguntar(c, atalho="o_que_faz").json()
    resposta = r["mensagens"][1]["id"]
    for alheio in (marcas.ms_admin, marcas.certy_admin):
        assert _notar(_logar(alheio), resposta, boa=True).status_code == 404
    c = _logar(marcas.ms_vendedora)
    sem_csrf = c.post(f"/api/agente/mensagens/{resposta}/nota", json={"boa": True},
                      headers={"X-Marca": str(marcas.ms_vendedora.ar)})
    assert sem_csrf.status_code == 403
    _notar(c, resposta, boa=False, motivos=["contexto", "curta"])
    c.post(f"/api/agente/conversas/{r['conversa']['id']}/apagar", headers=_cabecalhos(c))
    with sessao() as db:  # a conversa saiu; a nota, só com códigos, continua nas contas da marca
        nota = db.execute(select(NotaAgente)).scalars().one()
        assert nota.mensagem_id is None and nota.motivos == "curta|contexto"
        assert agente.notas_da_marca(db, marcas.ms_admin.ar) == {"boas": 0, "ruins": 1, "motivos": {"curta": 1, "contexto": 1}}
        assert agente.notas_da_marca(db, marcas.certy_admin.ar)["ruins"] == 0
    assert "👍 0 · 👎 1 (muito curta: 1, perdeu o contexto: 1)" in (pagina := _logar(marcas.ms_admin).get("/agente").text)
    assert "Base de conhecimento</a>: ele lê" not in pagina
    assert "Notas da equipe" not in _logar(marcas.certy_admin).get("/agente").text
    c = _logar(marcas.ms_vendedora)  # a incorreta não vira regra sozinha: a tela diz onde escrever o certo
    _notar(c, _perguntar(c, atalho="o_que_faz").json()["mensagens"][1]["id"], boa=False, motivos=["incorreta"])
    assert '<a href="/conhecimento">Base de conhecimento</a>: ele lê' in _logar(marcas.ms_admin).get("/agente").text
