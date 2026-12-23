"""Cada marca só mexe no que é dela (pedido de 22/12/2026), também em segundo plano, onde a sessão vê todas as marcas:
os leads da campanha e da busca, o aviso de aprovação, a base de conhecimento da resposta automática e os textos de
venda das Empresas novas.

O caminho é o de verdade: a campanha nasce na tela de quem está logado e é montada pelo relógio do servidor (/api/cron);
a resposta do lead entra pela ponte do WhatsApp Leads, e o que sai é lido onde ele vem buscar. De mentira, só a pesquisa
na internet, a IA e a CNPJá."""

import json
import re
from datetime import date, timedelta
from email import message_from_string
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select, update

from app import (campanhas, config, email_validacao, empresas_novas, ia, mensagens, pesquisa, prospeccao, reservas,
                 rotinas, score, sdr, util)
from app.banco import (CHAVES_DA_AR, agora, config_da_ar, config_propria_da_ar, gravar_config, gravar_config_da_ar,
                       ler_config, sessao)
from app.bases_importadas import BaseDados, EmpresaBase
from app.integracoes import whatsapp_leads
from app.leads_servico import criar_lead
from app.modelos import (Busca, BuscaCnpja, Campanha, ConexaoWhatsApp, Configuracao, ConfiguracaoAR, Conhecimento,
                         EmpresaCnpja, Historico, Lead, Mensagem, Notificacao, Oportunidade, PonteWhatsApp, Tarefa,
                         Tenant, Trabalho, Usuario)
from app.seguranca import resumir_senha
from conftest import SENHA, csrf_de
from test_isolamento import _entrar, _zerar_limite

CRON, PONTE = "senha-do-relogio-teste", "token-da-ponte-teste"


# ---------------------------------------------------------------- montagem
def _logar(quem):
    _zerar_limite()
    c = _entrar(quem.email)
    assert c.get("/minha-conta").status_code == 200
    return c


@pytest.fixture(scope="module")
def marcas(cliente):
    """MS: administradora, gestor e vendedora. Grupo Certy: administradora. No fim, nada fica nas filas nem nas telas
    dos outros testes (o banco é um só para a rodada inteira)."""
    pessoas = {"ms_admin": ("Ana Marcas MS", "admin", "MS Certificação Digital"),
               "ms_gestor": ("Gil Marcas MS", "gestor", "MS Certificação Digital"),
               "ms_vendedora": ("Vera Marcas MS", "vendedor", "MS Certificação Digital"),
               "certy_admin": ("Tais Marcas Certy", "admin", "Grupo Certy")}
    with sessao() as db:
        ar = dict(db.execute(select(Tenant.slug, Tenant.id)).all())
        gente = {}
        for chave, (nome, perfil, empresa) in pessoas.items():
            u = Usuario(nome=nome, email=f"{chave}.marcas@exemplo.com.br", perfil=perfil, empresa_nome=empresa,
                        senha_hash=resumir_senha(SENHA))
            db.add(u)
            db.flush()
            assert u.tenant_id == ar["grupo-certy" if chave.startswith("certy") else "ms"]
            gente[chave] = SimpleNamespace(id=u.id, email=u.email, nome=u.nome)
        master = db.execute(select(Usuario).where(Usuario.master.is_(True))).scalars().first()
        ultimo_id = ler_config(db, "wl_ultimo_id")
        antes = {t: db.execute(select(func.max(t.id))).scalar() or 0
                 for t in (Campanha, Notificacao, PonteWhatsApp, BaseDados, Conhecimento, Mensagem, Oportunidade)}
    yield SimpleNamespace(ms=ar["ms"], certy=ar["grupo-certy"], master_id=master.id, **gente)
    with sessao() as db:
        novas = select(Campanha.id).where(Campanha.id > antes[Campanha])
        db.execute(update(Tarefa).where(Tarefa.campanha_id.in_(novas)).values(status="cancelada"))
        db.execute(update(Campanha).where(Campanha.id > antes[Campanha]).values(status="cancelada"))
        # as respostas saem da aba Novas e as mensagens não contam nos limites do dia dos números
        db.execute(update(Oportunidade).where(Oportunidade.id > antes[Oportunidade]).values(status="descartada"))
        db.execute(update(Mensagem).where(Mensagem.id > antes[Mensagem]).values(criado_em=agora() - timedelta(days=30)))
        # a fila da ponte fica, como já entregue: apagada, o SQLite dava o mesmo número a outra mensagem, e a
        # confirmação dela achava a daqui (Mensagem.id_externo = "p<número>")
        db.execute(update(PonteWhatsApp).where(PonteWhatsApp.id > antes[PonteWhatsApp]).values(status="na_fila"))
        db.execute(delete(EmpresaBase).where(EmpresaBase.base_id > antes[BaseDados]))
        for tabela in (Notificacao, BaseDados, Conhecimento):
            db.execute(delete(tabela).where(tabela.id > antes[tabela]))
        ids = [p.id for p in gente.values()]
        db.execute(delete(ConexaoWhatsApp).where(ConexaoWhatsApp.dono_id.in_(ids)))
        db.execute(update(Usuario).where(Usuario.id.in_(ids)).values(ativo=False))
        gravar_config(db, "wl_ultimo_id", ultimo_id)
    whatsapp_leads._cache["status"] = None


@pytest.fixture()
def textos_de_venda():
    """Os textos de venda voltam a ser só os da plataforma, que valem para a marca sem textos próprios."""
    def limpar():
        with sessao() as db:
            db.execute(delete(ConfiguracaoAR).where(ConfiguracaoAR.chave == "novas_mensagens"))
            db.execute(delete(Configuracao).where(Configuracao.chave == "novas_mensagens"))

    limpar()
    yield
    limpar()


def _como_no_servidor(mp) -> None:
    """MODO_NUVEM=1, como no servidor: o trabalho longo só entra na fila e quem anda é o /api/cron."""
    mp.setattr(config, "NA_NUVEM", True)
    mp.setattr(config, "CRON_SECRET", CRON)
    mp.setattr(config, "WHATSAPP_PONTE", True)
    mp.setattr(config, "WHATSAPP_PONTE_TOKEN", PONTE)
    mp.setattr("app.rotas.api.rodada", lambda numero: None)  # as filas de envio não entram nesta história

    def pesquisar(db, lead, usar_ia=True):  # sem internet
        lead.pesquisado_em = agora()
        score.atualizar(db, lead)

    mp.setattr(pesquisa, "pesquisar_lead", pesquisar)


def _troca(cliente) -> list[dict]:
    """O WhatsApp Leads dá sinal pela ponte e leva o que está esperando para sair."""
    whatsapp_leads._cache["status"] = None
    status = {"conectado": True, "tipo": "qr", "estado": "Conectado", "numero": "5581900000000"}
    r = cliente.post("/api/ponte/troca", json={"status": status}, headers={"x-token": PONTE})
    assert r.status_code == 200, r.text
    whatsapp_leads._cache["status"] = None
    return r.json()["envios"]


def _cnpj(n: int) -> str:
    """Um CNPJ só desta história, com os dígitos certos (a tela do lead confere)."""
    return next(c for c in (f"83{n:06d}0001{d:02d}" for d in range(100)) if util.cnpj_valido(c))


def _empresa(n: int, nome: str) -> dict:
    return {"empresa": nome, "cnpj": _cnpj(n), "email": f"contato@marcas{n}.exemplo.com.br",
            "telefone": f"(81) 9677-20{n:02d}"}


def _lead(db, quem, n: int, nome: str, **dados) -> Lead:
    """A empresa `n`, já cadastrada como lead de `quem`, na marca dela."""
    dono = db.get(Usuario, quem.id)
    lead, motivo = criar_lead(db, _empresa(n, nome) | dados | {"vendedor_id": dono.id}, dono)
    assert not motivo and lead.tenant_id == dono.tenant_id
    return lead


def _numero(db, quem) -> str:
    """O número de WhatsApp (QR) de `quem`, que é da marca dela."""
    if db.get(ConexaoWhatsApp, f"u{quem.id}") is None:
        db.add(ConexaoWhatsApp(id=f"u{quem.id}", nome=f"Número de {quem.nome}", dono_id=quem.id))
        db.flush()
    return f"u{quem.id}"


def _foto(lead_id: int) -> dict:
    """O que a marca dona do lead vê na ficha dele."""
    with sessao() as db:
        l = db.get(Lead, lead_id)
        campos = ("tenant_id", "vendedor_id", "reservado_por_id", "reservado_ate", "status", "whatsapp", "telefone",
                  "email", "origem", "categoria_id", "busca_id")
        linhas = db.execute(select(func.count(Historico.id)).where(Historico.lead_id == lead_id)).scalar()
        return {c: getattr(l, c) for c in campos} | {"linhas_do_historico": linhas}


def _do_cnpj(db, n: int, ar: int) -> list[Lead]:
    return db.execute(select(Lead).where(Lead.chave_cnpj == _cnpj(n), Lead.tenant_id == ar)).scalars().all()


# ---------------------------------------------------------------- a campanha e os leads
def _lista(db, nome_da_lista: str, nomes: dict[int, str]) -> int:
    """Uma lista importada (é da plataforma: todas as marcas usam a mesma) com as empresas `nomes`."""
    base = BaseDados(nome=nome_da_lista, total=len(nomes), estados=f"PE {len(nomes)}")
    db.add(base)
    db.flush()
    for n, nome in nomes.items():
        e = _empresa(n, nome)
        db.add(EmpresaBase(base_id=base.id, cnpj=e["cnpj"], cnpj_basico=e["cnpj"][:8], nome_fantasia=nome,
                           razao_social=nome.upper() + " LTDA", cnae="6920601", categoria="contabil", uf="PE",
                           municipio="Recife", municipio_chave="recife", telefone=f"81967720{n:02d}",
                           email=e["email"]))
    return base.id


@pytest.fixture(scope="module")
def campanha_certy(marcas):
    """A campanha que a administradora do Grupo Certy monta com uma lista importada."""
    nomes = {1: "Contabil Marcas Lead da MS", 2: "Contabil Marcas Reservada na MS", 3: "Contabil Marcas de Ninguem",
             4: "Contabil Marcas Lead do Certy", 5: "Contabil Marcas Atendida no Certy"}
    with sessao() as db:
        base_id = _lista(db, "Lista das duas marcas", nomes)
        leads = {}
        for n, dono in ((1, marcas.ms_vendedora), (2, marcas.ms_vendedora), (4, marcas.certy_admin),
                        (5, marcas.certy_admin)):
            lead = _lead(db, dono, n, nomes[n])
            leads[n] = lead.id
            if n == 2:
                reservas.reservar(db, lead, lead.vendedor, "campanha da MS")
            if n == 5:
                lead.status = "Contatado"
    antes = {n: _foto(leads[n]) for n in (1, 2)}
    with pytest.MonkeyPatch.context() as mp:
        _como_no_servidor(mp)
        c = _logar(marcas.certy_admin)
        r = c.post("/campanhas/nova", data={
            "csrf": csrf_de(c.get("/campanhas/nova").text), "pedido": "", "base": f"lista:{base_id}", "estado": "PE",
            "cidade": "Recife", "categorias": ["contabil"], "quantidade": "20", "tom": "consultivo", "cta": "",
            "cta_livre": "", "envio_html": "texto", "nome": "Campanha Marcas do Grupo Certy",
            "canais": ["whatsapp", "email"], "inicio": date.today().isoformat(), "objetivo": "Encontrar parceiros"})
        cid = int(re.fullmatch(r"/campanhas/(\d+)", r.url.path).group(1))
        for _ in range(10):
            assert c.get("/api/cron", headers={"Authorization": f"Bearer {CRON}"}).status_code == 200
            with sessao() as db:
                if db.execute(select(Trabalho.status).where(Trabalho.tipo == "campanha", Trabalho.ref_id == cid)
                              ).scalar() != "na_fila":
                    break
    with sessao() as db:
        camp = db.get(Campanha, cid)
        assert (camp.status, camp.tenant_id) == ("aguardando_aprovacao", marcas.certy), (camp.etapa, camp.erro)
        na_campanha = {l.id: (l.empresa, l.tenant_id) for l in db.execute(
            select(Lead).where(Lead.id.in_(select(Tarefa.lead_id).where(Tarefa.campanha_id == cid)))).scalars()}
    return SimpleNamespace(id=cid, nomes=nomes, leads=leads, antes=antes, na_campanha=na_campanha)


def test_a_campanha_so_leva_leads_da_marca_dela(campanha_certy, marcas):
    assert {ar for _nome, ar in campanha_certy.na_campanha.values()} == {marcas.certy}
    # a mesma empresa pode ser lead de duas marcas, e a reserva de uma não vale na outra: entram as três que o Grupo
    # Certy não tinha. A que já era lead dele entra uma vez só, e a que ele já está atendendo fica de fora
    assert sorted(n for n, _ar in campanha_certy.na_campanha.values()) == sorted(
        campanha_certy.nomes[n] for n in (1, 2, 3, 4))
    assert campanha_certy.leads[4] in campanha_certy.na_campanha
    with sessao() as db:
        assert [len(_do_cnpj(db, n, marcas.certy)) for n in (1, 2, 3, 4, 5)] == [1] * 5
        assert [len(_do_cnpj(db, n, marcas.ms)) for n in (1, 2, 3, 4, 5)] == [1, 1, 0, 0, 0]


def test_a_campanha_nao_muda_o_lead_da_outra_marca(campanha_certy, marcas):
    for n in (1, 2):
        assert _foto(campanha_certy.leads[n]) == campanha_certy.antes[n], campanha_certy.nomes[n]
    assert _logar(marcas.ms_vendedora).get(f"/leads/{campanha_certy.leads[1]}").status_code == 200


def test_a_campanha_do_admin_master_dentro_de_uma_marca_e_so_dela(marcas):
    """Ele não tem marca: vale a da campanha, e não a MS, onde ficam os leads que ele cadastra fora das marcas."""
    nome = "Contabil Marcas Campanha do Master"
    with sessao() as db:
        base_id = _lista(db, "Lista do Admin Master", {14: nome})
        da_ms = _lead(db, marcas.ms_vendedora, 14, nome).id
        camp = Campanha(nome="Campanha Marcas Lista do Admin Master", usuario_id=marcas.master_id, status="gerando",
                        tenant_id=marcas.certy, base=f"lista:{base_id}", categorias="contabil", estado="PE",
                        cidade="Recife", canais="whatsapp,email", quantidade=10)
        db.add(camp)
        db.flush()
        cid = camp.id
    antes = _foto(da_ms)
    novo, = campanhas._buscar_candidatos(cid)
    campanhas._montar(cid, [novo], {})
    with sessao() as db:
        assert (db.get(Lead, novo).empresa, db.get(Lead, novo).tenant_id) == (nome, marcas.certy)
        assert set(db.execute(select(Tarefa.lead_id).where(Tarefa.campanha_id == cid)).scalars()) == {novo}
    assert _foto(da_ms) == antes


def test_o_aviso_de_aprovacao_vai_para_a_marca_da_campanha(campanha_certy, marcas):
    def avisados(cid):
        with sessao() as db:
            return {u.id: u.tenant_id for u in db.execute(select(Usuario).where(Usuario.id.in_(
                select(Notificacao.usuario_id).where(Notificacao.link == f"/campanhas/{cid}",
                                                     Notificacao.texto.like("%APROVAÇÃO NECESSÁRIA%"))))).scalars()}

    do_certy = avisados(campanha_certy.id)
    assert marcas.certy_admin.id in do_certy and set(do_certy.values()) == {marcas.certy}
    assert "Campanha Marcas do Grupo Certy" not in _logar(marcas.ms_admin).get("/notificacoes").text

    with sessao() as db:
        da_ms = Campanha(nome="Campanha Marcas da MS", usuario_id=marcas.ms_vendedora.id)
        do_master = Campanha(nome="Campanha Marcas do Admin Master no Certy", usuario_id=marcas.master_id,
                             tenant_id=marcas.certy)
        db.add_all([da_ms, do_master])
        db.flush()
        assert da_ms.tenant_id == marcas.ms
        for camp in (da_ms, do_master):
            campanhas.sdr_notificar_aprovacao(db, camp)
        ids = da_ms.id, do_master.id
    ms, master = avisados(ids[0]), avisados(ids[1])
    # o Admin Master (sem marca) conta na MS; quem só vende não aprova, então não é avisado
    assert {marcas.ms_admin.id, marcas.ms_gestor.id, marcas.master_id} <= set(ms)
    assert set(ms.values()) <= {marcas.ms, None} and marcas.ms_vendedora.id not in ms
    # e recebe também o da campanha que ele mesmo montou dentro de outra marca
    assert {marcas.certy_admin.id, marcas.master_id} <= set(master) and marcas.ms not in master.values()


def test_marca_sem_administrador_nem_gestor_avisa_o_admin_master(marcas):
    with sessao() as db:
        nova = Tenant(nome="Marca Nova", slug="marca-nova-marcas")
        db.add(nova)
        db.flush()
        vende = Usuario(nome="Nilo Marca Nova", email="nilo.marcas@exemplo.com.br", perfil="vendedor", senha_hash="-",
                        tenant_id=nova.id)
        db.add(vende)
        db.flush()
        camp = Campanha(nome="Campanha da Marca Nova", usuario_id=vende.id)
        db.add(camp)
        db.flush()
        assert camp.tenant_id == nova.id
        campanhas.sdr_notificar_aprovacao(db, camp)
        db.flush()
        avisados = set(db.execute(select(Notificacao.usuario_id).where(Notificacao.link == f"/campanhas/{camp.id}")
                                  ).scalars())
        masters = set(db.execute(select(Usuario.id).where(Usuario.master.is_(True), Usuario.ativo.is_(True))).scalars())
        db.rollback()
    assert marcas.master_id in avisados and avisados == masters


def test_na_montagem_o_lead_de_outra_marca_fica_de_fora(marcas):
    """A última defesa, se um lead de outra marca chegar até aqui (ex.: campanha na fila durante a publicação)."""
    with sessao() as db:
        da_ms = _lead(db, marcas.ms_vendedora, 6, "Contabil Marcas Montagem MS", whatsapp="81967720066").id
        do_certy = _lead(db, marcas.certy_admin, 7, "Contabil Marcas Montagem Certy", whatsapp="81967720077").id
        camp = Campanha(nome="Campanha Marcas Montagem", usuario_id=marcas.certy_admin.id, canais="whatsapp",
                        status="gerando")
        db.add(camp)
        db.flush()
        assert camp.tenant_id == marcas.certy
        cid = camp.id
        vazia = Campanha(nome="Campanha Marcas Montagem Vazia", usuario_id=marcas.certy_admin.id, canais="whatsapp",
                         status="gerando")
        db.add(vazia)
        db.flush()
        vazia = vazia.id
    antes = _foto(da_ms)
    campanhas._montar(cid, [da_ms, do_certy], {}, so_fixo=[da_ms, do_certy])
    with sessao() as db:
        assert set(db.execute(select(Tarefa.lead_id).where(Tarefa.campanha_id == cid)).scalars()) == {do_certy}
        assert db.get(Campanha, cid).so_fixo == str(do_certy) and "1 empresas ainda sem" in db.get(Campanha, cid).etapa
    # não sobrou nenhuma: a campanha diz o motivo, em vez de pedir a aprovação de uma lista vazia
    with pytest.raises(RuntimeError, match="são leads de outra marca"):
        campanhas._montar(vazia, [da_ms], {})
    assert _foto(da_ms) == antes


def test_a_marca_nao_aborda_de_novo_quem_ja_abordou_pelo_lead_da_outra(marcas, monkeypatch):
    """Campanha de antes de 22/12/2026 que usou a ficha de outra marca: o envio, a resposta e o pedido para sair ficaram
    nela. A mesma marca não manda o 1º contato outra vez, nem por uma busca nova."""
    monkeypatch.setattr(prospeccao, "_etapa_sem_site", lambda *a: True)
    passada = dict(reservado_por_id=None, reservado_ate=None)
    casos = {  # o lead é da MS: (campanha de quem, situação da campanha, situação do toque, o que ficou no lead)
        20: ("certy", "ativa", "feita", dict(status="Contatado")),
        21: ("certy", "concluida", "feita", dict(status="Perdido", opt_out=True, **passada)),
        22: ("certy", "ativa", "pendente", {}),
        23: ("certy", "aguardando_aprovacao", "rascunho", {}),
        # daqui em diante o Grupo Certy pode abordar, com um lead dele:
        24: ("certy", "concluida", "feita", passada),  # passaram os 60 dias sem resposta: voltou para a base
        25: ("certy", "ativa", "rascunho", {}),  # aprovada na tela do Grupo Certy: o toque do lead da MS nunca saiu
        26: ("ms", "ativa", "feita", dict(status="Contatado")),  # quem abordou foi a MS
    }
    nomes = {n: f"Contabil Marcas Abordada {n}" for n in casos}
    with sessao() as db:
        base_id = _lista(db, "Lista das ja abordadas", nomes)
        for n, (de_quem, situacao, toque, ficou) in casos.items():
            lead = _lead(db, marcas.ms_vendedora, n, nomes[n])
            quem = db.get(Usuario, marcas.certy_admin.id if de_quem == "certy" else marcas.ms_vendedora.id)
            antiga = Campanha(nome=f"Campanha Marcas de Antes {n}", usuario_id=quem.id, status=situacao)
            db.add(antiga)
            db.flush()
            db.add(Tarefa(lead_id=lead.id, campanha_id=antiga.id, canal="email", data=date.today(), status=toque))
            reservas.reservar(db, lead, quem, "campanha de antes")
            for campo, valor in ficou.items():
                setattr(lead, campo, valor)
        busca = Busca(cidade="Recife", estado="PE", quantidade=20, fontes=f"lista:{base_id}", enriquecer=False,
                      usuario_id=marcas.certy_admin.id)
        camp = Campanha(nome="Campanha Marcas das Abordadas", usuario_id=marcas.certy_admin.id, status="gerando",
                        base=f"lista:{base_id}", categorias="contabil", estado="PE", cidade="Recife",
                        canais="whatsapp,email", quantidade=10)
        db.add_all([busca, camp])
        db.flush()
        bid, cid = busca.id, camp.id
    prospeccao.executar_busca(bid)
    with sessao() as db:
        busca = db.get(Busca, bid)
        assert (busca.status, busca.novos, busca.duplicados) == ("concluida", 3, 4), busca.erro
    novos = campanhas._buscar_candidatos(cid)
    with sessao() as db:
        assert {(db.get(Lead, i).empresa, db.get(Lead, i).tenant_id) for i in novos} == {
            (nomes[n], marcas.certy) for n in (24, 25, 26)}
        assert not any(_do_cnpj(db, n, marcas.certy) for n in (20, 21, 22, 23))


# ---------------------------------------------------------------- as buscas e o cadastro
def test_a_busca_de_empresas_procura_a_repetida_so_na_marca_dela(marcas, monkeypatch):
    with sessao() as db:
        da_ms = _lead(db, marcas.ms_vendedora, 8, "Contabil Marcas Busca").id
        busca = Busca(cidade="Recife", estado="PE", quantidade=10, fontes="receita", enriquecer=False,
                      usuario_id=marcas.certy_admin.id)
        db.add(busca)
        db.flush()
        assert busca.tenant_id == marcas.certy
        bid = busca.id
    monkeypatch.setattr("app.bases_importadas.buscar", lambda *a, **k: [
        _empresa(8, "Contabil Marcas Busca") | {"origem": "Lista de teste"}])
    antes = _foto(da_ms)
    prospeccao.executar_busca(bid)
    prospeccao.executar_busca(bid)  # dentro da marca, a repetida continua sendo achada
    with sessao() as db:
        busca = db.get(Busca, bid)
        assert (busca.status, busca.duplicados) == ("concluida", 1), busca.erro
        lead, = _do_cnpj(db, 8, marcas.certy)
        assert lead.busca_id == bid
    assert _foto(da_ms) == antes


def test_o_admin_master_fora_das_marcas_cadastra_na_ms(cliente, marcas):
    """Ele vê todas as marcas, e o lead que cadastra nasce na MS: a empresa que é lead do Grupo Certy não é repetida."""
    with sessao() as db:
        do_certy = _lead(db, marcas.certy_admin, 9, "Contabil Marcas Cadastro").id
    dados = _empresa(9, "Contabil Marcas Cadastro") | {"csrf": csrf_de(cliente.get("/leads/novo").text)}
    ficha = cliente.post("/leads/novo", data=dados)
    with sessao() as db:
        lead, = _do_cnpj(db, 9, marcas.ms)
        assert ficha.url.path == f"/leads/{lead.id}" and lead.id != do_certy
        lid = lead.id
    # de novo: agora já existe na MS, e é esse que abre
    assert cliente.post("/leads/novo", data=dados).url.path == f"/leads/{lid}"
    # corrigir a ficha também não esbarra na outra marca
    r = cliente.post(f"/leads/{lid}", data=dados | {"cidade": "Olinda"})
    assert "Não salvei" not in r.text
    with sessao() as db:
        assert db.get(Lead, lid).cidade == "Olinda" and len(_do_cnpj(db, 9, marcas.ms)) == 1


# ---------------------------------------------------------------- a mesma empresa nas duas marcas
def _nas_duas(db, marcas, n: int, nome: str) -> tuple[Lead, Lead]:
    return _lead(db, marcas.ms_vendedora, n, nome), _lead(db, marcas.certy_admin, n, nome)


def _devolucao(para: str, codigo: str, motivo: str, enviado: str = "") -> dict:
    """O e-mail de devolução do Gmail, lido como o sistema lê."""
    return email_validacao.analisar_devolucao(message_from_string(
        "From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\n"
        "Subject: Delivery Status Notification (Failure)\n"
        'Content-Type: multipart/report; boundary="M"; report-type=delivery-status\n\n'
        f"--M\nContent-Type: text/plain\n\nSua mensagem para {para} foi bloqueada.\n\n"
        f"--M\nContent-Type: message/delivery-status\n\nReporting-MTA: dns; googlemail.com\n\n"
        f"Final-Recipient: rfc822; {para}\nAction: failed\nStatus: {codigo}\n"
        f"Diagnostic-Code: smtp; 550-{codigo} {motivo}\n\n"
        f"--M\nContent-Type: text/rfc822-headers\n\nMessage-ID: {enviado or '<outro@exemplo.com.br>'}\n\n--M--\n"))


def test_a_recusa_a_quem_enviou_so_marca_o_lead_da_marca_da_caixa(marcas, monkeypatch):
    """Recusa a quem enviou (spam, autenticação): o endereço existe, e a outra marca não perde os e-mails por isso."""
    with sessao() as db:
        da_ms, do_certy = _nas_duas(db, marcas, 17, "Contabil Marcas Devolvida")
        so_do_certy = _lead(db, marcas.certy_admin, 27, "Contabil Marcas Devolvida so do Certy")
        toques = {}
        for lead in (da_ms, do_certy, so_do_certy):
            t = Tarefa(lead_id=lead.id, canal="email", data=date.today(), status="pendente", mensagem="Olá")
            db.add(t)
            db.flush()
            toques[lead.id] = t.id
        ms, certy, endereco = da_ms.id, do_certy.id, da_ms.email
        so_certy, outro_endereco = so_do_certy.id, so_do_certy.email
    recusa = "5.7.1", "Our system has detected that this message is likely unsolicited mail."
    chegou = [_devolucao(endereco, *recusa)]
    monkeypatch.setattr(rotinas.email_imap, "ler_devolucoes", lambda desde, conta=None: chegou)

    def situacao():
        with sessao() as db:
            return {i: (bool(db.get(Lead, i).email_invalido), db.get(Tarefa, toques[i]).status) for i in (ms, certy)}

    assert rotinas._ler_devolucoes(SimpleNamespace(id=9001, principal=False, tenant_id=marcas.ms), {}) == 1
    assert situacao() == {ms: (True, "cancelada"), certy: (False, "pendente")}
    # o e-mail do Grupo Certy que voltou para uma caixa de outra marca é achado pelo e-mail enviado, não pelo endereço
    chegou[:] = [_devolucao(endereco, *recusa, enviado="<do-certy@exemplo.com.br>")]
    assert rotinas._ler_devolucoes(SimpleNamespace(id=9001, principal=False, tenant_id=marcas.ms),
                                   {"<do-certy@exemplo.com.br>": certy}) == 1
    assert situacao()[certy] == (True, "cancelada")
    # a empresa que só é lead do Grupo Certy: se a recusa voltou para esta caixa, foi por ela que o e-mail saiu
    chegou[:] = [_devolucao(outro_endereco, *recusa)]
    assert rotinas._ler_devolucoes(SimpleNamespace(id=9001, principal=False, tenant_id=marcas.ms), {}) == 1
    with sessao() as db:
        assert db.get(Lead, so_certy).email_invalido


def test_o_endereco_que_nao_existe_vale_para_as_duas_marcas(marcas, monkeypatch):
    """Não existe para ninguém: a outra marca não precisa mandar para descobrir."""
    with sessao() as db:
        leads = _nas_duas(db, marcas, 31, "Contabil Marcas Endereco Inexistente")
        ids, endereco = [lead.id for lead in leads], leads[0].email
    monkeypatch.setattr(rotinas.email_imap, "ler_devolucoes", lambda desde, conta=None: [
        _devolucao(endereco, "5.1.1", "The email account that you tried to reach does not exist.")])
    assert rotinas._ler_devolucoes(SimpleNamespace(id=9002, principal=False, tenant_id=marcas.ms), {}) == 2
    with sessao() as db:
        assert all(db.get(Lead, i).email_invalido for i in ids)


def test_conversas_usa_a_ficha_da_marca_do_numero(cliente, marcas, monkeypatch):
    """O Admin Master fora das marcas vê os números das duas: a conversa é com o lead da marca do número. Sem um lead
    nela, com o que houver."""
    _como_no_servidor(monkeypatch)
    telefone = "81967720088"
    with sessao() as db:
        da_ms, do_certy = (_lead(db, quem, 18, "Contabil Marcas Conversa", whatsapp=telefone)
                           for quem in (marcas.ms_admin, marcas.certy_admin))
        numero, do_outro = _numero(db, marcas.ms_admin), _numero(db, marcas.certy_admin)
        db.add(Mensagem(lead_id=do_certy.id, canal="whatsapp", status="enviada", conexao=do_outro))
        do_certy.opt_out = True  # pediu SAIR ao Grupo Certy: a MS continua podendo responder
        ms, certy = da_ms.id, do_certy.id
    antes = _foto(certy)
    _troca(cliente)
    csrf = csrf_de(cliente.get("/conversas").text)
    aberta = cliente.get(f"/conversas/api/conversa/{telefone}?numero={numero}").json()
    assert aberta["lead"]["id"] == ms
    r = cliente.post("/conversas/api/enviar", headers={"x-csrf-token": csrf},
                     json={"telefone": telefone, "texto": "Resposta da MS", "numero": numero})
    assert r.status_code == 200, r.text
    with sessao() as db:
        do_lead = db.execute(select(Historico.lead_id).where(Historico.descricao.like("%Resposta da MS%"))).scalars()
        assert set(do_lead) == {ms}
    assert _foto(certy) == antes
    assert [e["conexao"] for e in _troca(cliente) if e["texto"] == "Resposta da MS"] == [numero]
    # pelo número do Grupo Certy, vale o SAIR que o lead dele pediu
    r = cliente.post("/conversas/api/enviar", headers={"x-csrf-token": csrf},
                     json={"telefone": telefone, "texto": "Do Certy", "numero": do_outro})
    assert r.status_code == 409 and "opt-out" in r.text
    with sessao() as db:
        so_certy = _lead(db, marcas.certy_admin, 28, "Contabil Marcas Conversa so do Certy", whatsapp="81967720028")
        so_certy.opt_out = True
        so_certy = so_certy.id
    aberta = cliente.get(f"/conversas/api/conversa/81967720028?numero={numero}").json()
    assert aberta["lead"]["id"] == so_certy
    r = cliente.post("/conversas/api/enviar", headers={"x-csrf-token": csrf},
                     json={"telefone": "81967720028", "texto": "Da MS", "numero": numero})
    assert r.status_code == 409 and "opt-out" in r.text


# ---------------------------------------------------------------- a base de conhecimento
PERGUNTA = "Como funciona o atendimento de vocês?"
RESPOSTA_MS = "O atendimento é na Rua dos Testes, 100, das 8h às 17h."
RESPOSTA_CERTY = "O atendimento é todo online, com hora marcada."


class IADeMentira:
    """No lugar da Anthropic: faz o que o pedido manda ("se a pessoa fez uma pergunta simples, copie a pergunta")."""

    def __init__(self):
        self.messages = self

    def create(self, **pedido):
        texto = pedido["messages"][0]["content"].split('RESPOSTA DA PESSOA: """')[1].split('"""')[0]
        dados = {"classe": "QUER SABER MAIS", "interesse": "médio", "objecoes": [], "resumo": "Quer saber mais.",
                 "proximo_passo": "Ligar", "pergunta_basica": texto, "contato_indicado": ""}
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(dados))])


def _cadastrar_resposta(quem, resposta: str) -> None:
    c = _logar(quem)
    c.post("/conhecimento/0", data={"csrf": csrf_de(c.get("/conhecimento").text),
                                    "pergunta": "Como funciona o atendimento?", "resposta": resposta})


def test_a_resposta_automatica_so_usa_a_base_da_marca_do_lead(cliente, marcas, monkeypatch):
    _como_no_servidor(monkeypatch)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "chave-de-mentira")
    monkeypatch.setattr(ia, "criar_cliente", IADeMentira)
    with sessao() as db:
        for quem in (marcas.ms_admin, marcas.certy_admin):  # o número de WhatsApp de cada marca
            _numero(db, quem)

    def responde(n: int, quem) -> str:
        """Um lead novo de `quem` escreve para o número dela: o texto que o WhatsApp Leads leva para mandar a ele."""
        telefone = f"8193456120{n}"
        with sessao() as db:
            criar_lead(db, {"empresa": f"Contabil Marcas Pergunta {n}", "whatsapp": telefone,
                            "email": f"dono@pergunta{n}.exemplo.com.br", "vendedor_id": quem.id}, None)
            proximo = int(ler_config(db, "wl_ultimo_id") or 0) + 1
        _troca(cliente)
        r = cliente.post("/api/ponte/retorno", headers={"x-token": PONTE}, json={"confirmados": [], "novidades": {
            "recebidas": [{"id": proximo, "texto": PERGUNTA, "telefone": "55" + telefone, "conexao": f"u{quem.id}",
                           "nome": "Dono"}], "ultimo_id": proximo}})
        assert r.status_code == 200 and r.json()["respostas"] == 1, r.text
        texto, = [e["texto"] for e in _troca(cliente) if re.sub(r"\D", "", e["telefone"]).endswith(telefone)]
        return texto

    _cadastrar_resposta(marcas.ms_admin, RESPOSTA_MS)
    assert RESPOSTA_MS in responde(1, marcas.ms_admin)
    # o Grupo Certy ainda não tem resposta para essa pergunta: vai só o aviso de que alguém continua o atendimento
    assert responde(2, marcas.certy_admin) == sdr.TEXTO_HANDOFF
    _cadastrar_resposta(marcas.certy_admin, RESPOSTA_CERTY)
    do_certy = responde(3, marcas.certy_admin)
    assert RESPOSTA_CERTY in do_certy and RESPOSTA_MS not in do_certy
    assert RESPOSTA_MS in responde(4, marcas.ms_admin)


def test_por_email_vale_a_base_da_marca_que_escreveu(marcas, monkeypatch):
    """Campanha de antes de 22/12/2026 que usou a ficha de outra marca: quem responde ao e-mail dela recebe a resposta
    da marca da campanha, e não a da marca da ficha. No WhatsApp a ficha já é a da marca do número que recebeu."""
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "chave-de-mentira")
    monkeypatch.setattr(ia, "criar_cliente", IADeMentira)
    _cadastrar_resposta(marcas.ms_admin, RESPOSTA_MS)
    _cadastrar_resposta(marcas.certy_admin, RESPOSTA_CERTY)
    respostas = []
    with sessao() as db:
        for n, quem, canal in ((29, marcas.ms_vendedora, "email"), (30, marcas.certy_admin, "email"),
                               (32, marcas.certy_admin, "whatsapp")):
            lead = _lead(db, marcas.ms_vendedora, n, f"Contabil Marcas E-mail Respondido {n}")
            camp = Campanha(nome=f"Campanha Marcas E-mail {n}", usuario_id=quem.id, status="ativa")
            db.add(camp)
            db.flush()
            mensagens.registrar(db, lead.id, "email", "Olá", None, status="enviada", campanha_id=camp.id)
            db.flush()
            respostas.append(sdr.processar_resposta(db, lead, PERGUNTA, canal)["resposta_sugerida"])
        db.rollback()
    assert respostas == [f"{texto}\n\n{sdr.TEXTO_HANDOFF}" for texto in (RESPOSTA_MS, RESPOSTA_CERTY, RESPOSTA_MS)]


def test_a_tela_da_base_de_conhecimento_diz_de_que_marca_e_cada_resposta(cliente, marcas):
    _cadastrar_resposta(marcas.certy_admin, RESPOSTA_CERTY)
    certy = _logar(marcas.certy_admin).get("/conhecimento").text
    assert "Estas respostas são só do Grupo Certy" in certy and RESPOSTA_CERTY in certy
    # o Admin Master fora das marcas vê as de todas, e o que ele cadastra ali é da MS
    fora = cliente.get("/conhecimento").text
    assert "O item novo daqui vale só para a MS" in fora
    assert "Grupo Certy" in fora.split(RESPOSTA_CERTY)[0].rsplit("<form", 1)[1]
    cliente.post("/conhecimento/0", data={"csrf": csrf_de(fora), "pergunta": "Vocês atendem aos sábados?",
                                          "resposta": "Aos sábados, das 8h ao meio-dia."})
    with sessao() as db:
        item = db.execute(select(Conhecimento).where(Conhecimento.pergunta == "Vocês atendem aos sábados?")).scalar_one()
        assert item.tenant_id == marcas.ms


# ---------------------------------------------------------------- os textos de venda das Empresas novas
def _textos(marca_: str) -> dict:
    return {a: {"assunto": f"Assunto {marca_}", "email": f"Olá, {{empresa}}! E-mail {marca_}",
                "whatsapp": f"Olá, {{empresa}}! Aqui é {{minha_empresa}}. Texto {marca_}"}
            for a in empresas_novas.ANGULOS}


def _escondidos(tela: str, formulario: str) -> dict:
    """Os campos escondidos do formulário, como o navegador manda."""
    dentro = tela.split(f'action="{formulario}"')[1].split("</form>")[0]
    return dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', dentro))


def _salvar_textos(c, marca_: str, tela: str = ""):
    """Salva as "Mensagens de venda" (`tela`: a que já estava aberta; sem ela, abre agora)."""
    form = _escondidos(tela or c.get("/empresas-novas").text, "/empresas-novas/mensagens")
    for angulo, t in _textos(marca_).items():
        form |= {f"{angulo}_{campo}": valor for campo, valor in t.items()}
    return c.post("/empresas-novas/mensagens", data=form)


def _restaurar_textos(c, tela: str = ""):
    return c.post("/empresas-novas/restaurar-mensagens", data=_escondidos(
        tela or c.get("/empresas-novas").text, "/empresas-novas/restaurar-mensagens"))


def _tela_dentro_da_marca(cliente, ar: int) -> str:
    """O Admin Master entra na marca, abre as Empresas novas e sai: a tela que ficou aberta em outra aba, ou quando a
    entrada na marca vence (2 h)."""
    csrf = csrf_de(cliente.get("/minha-conta").text)
    cliente.post(f"/master/entrar/{ar}", data={"csrf": csrf, "motivo": "ajustar os textos do Grupo Certy"})
    try:
        return cliente.get("/empresas-novas").text
    finally:
        cliente.post("/master/sair", data={"csrf": csrf_de(cliente.get("/minha-conta").text)})


def test_os_textos_de_venda_sao_de_cada_marca(cliente, marcas, textos_de_venda):
    assert "novas_mensagens" in CHAVES_DA_AR
    with sessao() as db:  # o texto de antes da separação, que valia para todas
        db.add(Configuracao(chave="novas_mensagens", valor=json.dumps(_textos("DE-ANTES"))))
    ms, certy = _logar(marcas.ms_admin), _logar(marcas.certy_admin)
    tela = {"ms": ms.get("/empresas-novas").text, "certy": certy.get("/empresas-novas").text}
    assert all("Texto DE-ANTES" in t for t in tela.values())  # quem não salvou os dela continua com eles
    assert "Estes textos são só da MS" in tela["ms"] and "Estes textos são só do Grupo Certy" in tela["certy"]

    r = _salvar_textos(certy, "DO-CERTY")
    assert "Valem para as próximas campanhas de Empresas novas do Grupo Certy." in r.text
    assert "Texto DO-CERTY" in certy.get("/empresas-novas").text
    assert "Texto DE-ANTES" in ms.get("/empresas-novas").text and "DO-CERTY" not in ms.get("/empresas-novas").text

    # o Admin Master fora das marcas mexe nos da MS (as campanhas que ele monta são dela), não nos da plataforma
    _salvar_textos(cliente, "DA-MS")
    assert "Texto DA-MS" in cliente.get("/empresas-novas").text  # e a tela dele mostra o que ele salvou
    assert "Texto DA-MS" in ms.get("/empresas-novas").text and "Texto DO-CERTY" in certy.get("/empresas-novas").text
    with sessao() as db:
        assert "DE-ANTES" in db.get(Configuracao, "novas_mensagens").valor
    # dentro do Grupo Certy, nos do Grupo Certy
    csrf = csrf_de(cliente.get("/minha-conta").text)
    cliente.post(f"/master/entrar/{marcas.certy}", data={"csrf": csrf, "motivo": "ajustar os textos do Grupo Certy"})
    try:
        assert "Texto DO-CERTY" in cliente.get("/empresas-novas").text
        _salvar_textos(cliente, "DO-CERTY-2")
    finally:
        cliente.post("/master/sair", data={"csrf": csrf_de(cliente.get("/minha-conta").text)})
    assert "Texto DO-CERTY-2" in certy.get("/empresas-novas").text and "Texto DA-MS" in ms.get("/empresas-novas").text

    # "voltar ao texto inicial" também é só da marca
    assert "Mensagens do Grupo Certy voltaram ao texto inicial." in _restaurar_textos(certy).text
    with sessao() as db:
        assert config_propria_da_ar(db, marcas.certy, "novas_mensagens") == ""
        with config_da_ar(db, marcas.certy):
            assert empresas_novas.mensagens(db) == empresas_novas.MENSAGENS_PADRAO
        with config_da_ar(db, marcas.ms):
            assert empresas_novas.mensagens(db) == _textos("DA-MS")


def test_a_tela_aberta_em_outra_marca_nao_muda_os_textos_desta(cliente, marcas, textos_de_venda):
    with sessao() as db:
        gravar_config_da_ar(db, marcas.ms, "novas_mensagens", json.dumps(_textos("DA-MS")))
        gravar_config_da_ar(db, marcas.certy, "novas_mensagens", json.dumps(_textos("DO-CERTY")))
    aberta = _tela_dentro_da_marca(cliente, marcas.certy)
    assert "Texto DO-CERTY" in aberta
    for r in (_salvar_textos(cliente, "TROCADO", aberta), _restaurar_textos(cliente, aberta)):
        assert "Nada foi mudado" in r.text and "Texto DA-MS" in r.text
    with sessao() as db:
        for ar, de_quem in ((marcas.ms, "DA-MS"), (marcas.certy, "DO-CERTY")):
            assert json.loads(config_propria_da_ar(db, ar, "novas_mensagens")) == _textos(de_quem)


def _registro(n: int, nome: str) -> dict:
    """Uma empresa como a CNPJá devolve."""
    return {"taxId": _cnpj(n), "founded": date.today().isoformat(), "alias": None,
            "company": {"name": nome, "nature": {"id": 2062, "text": "Sociedade Empresária Limitada"},
                        "size": {"text": "Microempresa"}},
            "address": {"city": "Recife", "state": "PE", "street": "Rua A", "number": "10", "district": "Boa Viagem",
                        "zip": "51000000"},
            "phones": [{"type": "MOBILE", "area": "81", "number": f"913341{n:02d}"}],
            "emails": [{"address": f"contato@novamarca{n}.exemplo.com.br"}],
            "mainActivity": {"id": 4120400, "text": "Construção de edifícios"}}


@pytest.mark.parametrize("n, do_master", [(11, False), (19, True)])
def test_empresas_novas_usam_os_leads_e_os_textos_da_marca_da_campanha(marcas, textos_de_venda, n, do_master):
    """Também na campanha que o Admin Master cria dentro da marca: ela sai em nome da marca, e não da MS."""
    with sessao() as db:
        gravar_config_da_ar(db, marcas.ms, "novas_mensagens", json.dumps(_textos("DA-MS")))
        gravar_config_da_ar(db, marcas.certy, "novas_mensagens", json.dumps(_textos("DO-CERTY")))
        da_ms = _lead(db, marcas.ms_vendedora, n, f"Nova Marcas {n} Ltda").id
        camp = Campanha(nome="Empresas novas Marcas do Grupo Certy", tipo="empresas_novas", quantidade=10,
                        usuario_id=marcas.master_id if do_master else marcas.certy_admin.id, status="gerando",
                        canais="whatsapp,email", tenant_id=marcas.certy if do_master else None)
        db.add(camp)
        db.flush()
        assert camp.tenant_id == marcas.certy
        cid = camp.id
    veio = EmpresaCnpja(**empresas_novas.dados_da_empresa(_registro(n, f"NOVA MARCAS {n} LTDA")))
    antes, estado = _foto(da_ms), {"registros": [empresas_novas.para_lead(veio)]}
    assert empresas_novas.etapa_importar(cid, estado, float("inf"))
    novo, = estado["escolhidos"]
    with sessao() as db:
        lead = db.get(Lead, novo)
        assert lead.tenant_id == marcas.certy and lead.chave_cnpj == db.get(Lead, da_ms).chave_cnpj
    assert _foto(da_ms) == antes and novo != da_ms
    for toque in estado["textos"][str(novo)].values():
        assert "é Grupo Certy. Texto DO-CERTY" in toque["whatsapp"] and "E-mail DO-CERTY" in toque["email"]
        assert "\nGrupo Certy" in toque["email"] and "MS Certificação" not in toque["whatsapp"] + toque["email"]


@pytest.mark.parametrize("de_quem", ["ms", "certy"])
def test_a_lista_de_empresas_novas_so_olha_o_que_e_da_marca_da_campanha(marcas, de_quem):
    """A empresa que o Grupo Certy atende, ou que já veio numa campanha dele, não fica de fora da campanha da MS; a que
    a MS atende, ou que já veio numa campanha dela, fica. A marca é a do dono das campanhas diárias, também na busca
    diária (sem tela) e quando quem clica em Testar é o Admin Master, fora das marcas."""
    with sessao() as db:
        gravar_config(db, "novas_dono_id", str(getattr(marcas, f"{de_quem}_admin").id))
        do_certy = _lead(db, marcas.certy_admin, 12, "Nova Marcas Doze Ltda")
        da_ms = _lead(db, marcas.ms_vendedora, 13, "Nova Marcas Treze Ltda")
        do_certy.status = da_ms.status = "Contatado"
        for n, quem in ((15, marcas.certy_admin), (16, marcas.ms_admin)):  # já vieram numa busca que virou campanha
            camp = Campanha(nome=f"Empresas novas Marcas {n}", tipo="empresas_novas", usuario_id=quem.id)
            db.add(camp)
            db.flush()
            anterior = BuscaCnpja(usuario_id=quem.id, campanha_id=camp.id, encontradas=1)
            db.add(anterior)
            db.flush()
            db.add(EmpresaCnpja(busca_id=anterior.id, **empresas_novas.dados_da_empresa(_registro(n, f"NOVA {n} LTDA"))))
        db.flush()
        busca = empresas_novas.registrar_busca(
            db, [_registro(n, f"NOVA MARCAS {n} LTDA") for n in (12, 13, 15, 16)], date.today(), date.today(), ["PE"],
            db.get(Usuario, marcas.master_id), teste=True)
        linhas = {e.cnpj: (e.motivo_fora, e.lead_id) for e in db.execute(
            select(EmpresaCnpja).where(EmpresaCnpja.busca_id == busca.id)).scalars()}
        atende, ja_veio, outras = (13, 16, (12, 15)) if de_quem == "ms" else (12, 15, (13, 16))
        assert [linhas[_cnpj(n)] for n in outras] == [("", None)] * 2
        assert linhas[_cnpj(atende)][0].startswith("já é lead em atendimento")
        assert linhas[_cnpj(atende)][1] == (da_ms if de_quem == "ms" else do_certy).id
        assert linhas[_cnpj(ja_veio)][0].startswith("já veio na busca de")
        db.rollback()
