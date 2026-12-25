"""Empresas novas: uma configuração por marca (escolha de 23/12/2026), como na Renovação. Cada marca tem a sua busca
diária (ligada ou não, horário, estados, dono, canais e arte) e o que a tela guarda da última busca. A que valia para
todas fica com a MS; a marca que ainda não configurou começa desligada. A conta da CNPJá é uma só: a chave, os créditos
e a lista de exclusão (quem já veio e já foi pago) são de todas.

O Admin Master é o `cliente` (Maria Admin); fora das marcas, ele mexe na da MS. De mentira, só a CNPJá."""

from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select, update

from app import banco, config, empresas_novas, rotinas, trabalhos
from app.banco import gravar_config, gravar_config_da_ar, sessao
from app.modelos import (BuscaCnpja, Campanha, Configuracao, ConfiguracaoAR, EmpresaCnpja, Notificacao, Tarefa, Tenant,
                         Trabalho, Usuario, VisualCampanha)
from app.seguranca import resumir_senha
from conftest import SENHA
from test_como_enviar import _arte
from test_empresas_novas import _na_faixa, _Resposta, _SemLinhaParalela
from test_marcas_admin_master import _campanhas_novas, _dentro, _pessoas, _so_da_marca, _ultima_campanha
from test_marcas_separadas import _cnpj, _logar, _registro, _tela_dentro_da_marca
from test_renovacao_ar import _montar_pelo_trabalho

SALVAR, BUSCAR, TESTAR = "/empresas-novas/configurar", "/empresas-novas/buscar", "/empresas-novas/testar"


# ---------------------------------------------------------------- montagem
@pytest.fixture(scope="module")
def marcas(request, cliente):
    """MS e Grupo Certy, cada uma com uma administradora e alguém de vendas. No fim, nada daqui fica nas filas nem nas
    telas dos outros testes (o banco é um só para a rodada inteira). Outro arquivo também usa: cada um cria a sua gente."""
    pessoas = {"ms_admin": ("Ana Novas MS", "admin", "MS Certificação Digital"),
               "ms_vendedora": ("Vera Novas MS", "vendedor", "MS Certificação Digital"),
               "certy_admin": ("Tais Novas Certy", "admin", "Grupo Certy"),
               "certy_vendedor": ("Caio Novas Certy", "vendedor", "Grupo Certy")}
    tabelas = (Campanha, BuscaCnpja, Trabalho, Notificacao, VisualCampanha)
    with sessao() as db:
        ar = dict(db.execute(select(Tenant.slug, Tenant.id)).all())
        gente = {}
        for chave, (nome, perfil, empresa) in pessoas.items():
            u = Usuario(nome=nome, email=f"{chave}.{request.module.__name__}@exemplo.com.br", perfil=perfil,
                        empresa_nome=empresa, senha_hash=resumir_senha(SENHA))
            db.add(u)
            db.flush()
            assert u.tenant_id == ar["grupo-certy" if chave.startswith("certy") else "ms"]
            gente[chave] = SimpleNamespace(id=u.id, email=u.email, nome=u.nome)
        master = db.execute(select(Usuario.id).where(Usuario.email == "admin@teste.com.br")).scalar_one()
        antes = {t: db.execute(select(func.max(t.id))).scalar() or 0 for t in tabelas}
    yield SimpleNamespace(ms=ar["ms"], certy=ar["grupo-certy"], master_id=master, **gente)
    with sessao() as db:
        campanhas = select(Campanha.id).where(Campanha.id > antes[Campanha])
        buscas = select(BuscaCnpja.id).where(BuscaCnpja.id > antes[BuscaCnpja])
        db.execute(update(Tarefa).where(Tarefa.campanha_id.in_(campanhas)).values(status="cancelada"))
        db.execute(update(Campanha).where(Campanha.id > antes[Campanha]).values(status="cancelada"))
        db.execute(update(Trabalho).where(Trabalho.id > antes[Trabalho]).values(status="feito"))
        db.execute(update(VisualCampanha).where(VisualCampanha.id > antes[VisualCampanha]).values(ativo=False))
        db.execute(delete(EmpresaCnpja).where(EmpresaCnpja.busca_id.in_(buscas)))
        for tabela in (BuscaCnpja, Notificacao):
            db.execute(delete(tabela).where(tabela.id > antes[tabela]))
        db.execute(update(Usuario).where(Usuario.id.in_([p.id for p in gente.values()])).values(ativo=False))


@pytest.fixture(autouse=True)
def _nada_configurado():
    """Cada teste começa sem nada gravado das Empresas novas, na plataforma e nas marcas, e não deixa nada."""
    def limpar():
        with sessao() as db:
            for tabela in (Configuracao, ConfiguracaoAR):
                db.execute(delete(tabela).where(tabela.chave.like("novas_%")))

    limpar()
    yield
    limpar()


@pytest.fixture()
def cnpja(monkeypatch):
    """A CNPJá de mentira: devolve `registros` em toda pesquisa e guarda o que pediram (`pesquisas`) e os CNPJs da lista
    de exclusão que mandaram (`lista`). A campanha fica na fila dos trabalhos, sem montar em paralelo."""
    falsa = SimpleNamespace(registros=[], pesquisas=[], lista=[])

    def get(url, params=None, headers=None, timeout=None):
        falsa.pesquisas.append(dict(params or {}))
        return _Resposta({"records": [r for r in falsa.registros if _na_faixa(r, params or {})], "next": None})

    def request(metodo, url, params=None, json=None, headers=None, timeout=None):
        falsa.lista = json["items"]
        return _Resposta({"id": "11111111-2222-3333-4444-555555555555"})

    monkeypatch.setattr(empresas_novas.httpx, "get", get)
    monkeypatch.setattr(empresas_novas.httpx, "request", request)
    monkeypatch.setattr(config, "CNPJA_API_KEY", "chave-de-teste")
    monkeypatch.setattr(trabalhos.threading, "Thread", _SemLinhaParalela)
    return falsa


class _Formulario(HTMLParser):
    """Os campos de um formulário como o navegador manda: o que está escrito, marcado e escolhido."""

    def __init__(self, tela: str, acao: str):
        super().__init__()
        self.acao, self.dentro, self.lista, self.campos = acao, False, "", {}
        self.feed(tela)

    def handle_starttag(self, tag, atributos):
        a = dict(atributos)
        if tag == "form":
            self.dentro = a.get("action") == self.acao
        elif not self.dentro:
            return
        elif tag == "input" and a.get("name") and (a.get("type") not in ("checkbox", "radio") or "checked" in a):
            self.campos.setdefault(a["name"], []).append(a.get("value", "on"))
        elif tag == "select":
            self.lista = a["name"]
        elif tag == "option" and self.lista and ("selected" in a or self.lista not in self.campos):
            self.campos[self.lista] = [a.get("value", "")]

    def handle_endtag(self, tag):
        if tag == "form":
            self.dentro = False
        elif tag == "select":
            self.lista = ""


def _tela(c) -> str:
    return c.get("/empresas-novas").text


def _enviar(c, acao: str, tela: str = "", **mudou):
    """Envia um formulário das Empresas novas com o que a tela mostra, trocando só `mudou` (None = desmarcado). `tela` =
    a que já estava aberta; sem ela, abre agora."""
    campos = _Formulario(tela or _tela(c), acao).campos | mudou
    return c.post(acao, data={nome: valor for nome, valor in campos.items() if valor is not None})


def _quadro(c) -> dict[str, list[str]]:
    """O que a tela mostra no quadro de configuração: ligada, horário, estados, dono, canais, arte..."""
    campos = _Formulario(_tela(c), SALVAR).campos
    return {nome: valor for nome, valor in campos.items() if nome not in ("csrf", "marca")}


def _gravar(ar: int, **valores) -> None:
    with sessao() as db:
        for chave, valor in valores.items():
            gravar_config_da_ar(db, ar, chave, valor)


def _da_marca(ar: int) -> dict[str, str]:
    """O que a marca tem gravado das Empresas novas (só o que é dela)."""
    with sessao() as db:
        return dict(db.execute(select(ConfiguracaoAR.chave, ConfiguracaoAR.valor).where(
            ConfiguracaoAR.tenant_id == ar, ConfiguracaoAR.chave.like("novas_%"))).all())


def _da_plataforma() -> dict[str, str]:
    with sessao() as db:
        return dict(db.execute(select(Configuracao.chave, Configuracao.valor).where(
            Configuracao.chave.like("novas_%"))).all())


def _ligada(dono, **outros) -> dict[str, str]:
    """A busca diária ligada, em nome de `dono`, para rodar em qualquer horário."""
    return {"novas_ativo": "1", "novas_hora": "00:00", "novas_dono_id": str(dono.id)} | outros


# ---------------------------------------------------------------- 1. a configuração
def test_salvar_em_uma_marca_nao_mexe_na_outra(cliente, marcas):
    ms, certy = _logar(marcas.ms_admin), _logar(marcas.certy_admin)
    with sessao() as db:
        arte = str(_arte(db, "Arte Novas da MS").id)
    _enviar(ms, SALVAR, ativo="on", hora="08:10", ufs=["PE", "PB"], maximo_dia="25", canal_whatsapp=None,
            dono_id=marcas.ms_vendedora.id, envio_html="email", visual_id=arte, visual_toques="todos")
    da_ms = _quadro(ms)
    assert "ativo" in da_ms and "canal_whatsapp" not in da_ms and set(da_ms["ufs"]) == {"PE", "PB"}
    assert (da_ms["dono_id"], da_ms["visual_id"]) == ([str(marcas.ms_vendedora.id)], [arte])

    _enviar(certy, SALVAR)  # alguém do Grupo Certy só clica em "Salvar configuração"
    assert _quadro(ms) == da_ms
    _enviar(certy, SALVAR, ativo="on", ufs=["SP"], dono_id=marcas.certy_vendedor.id)
    da_certy = _quadro(certy)
    assert (da_certy["ufs"], da_certy["dono_id"]) == (["SP"], [str(marcas.certy_vendedor.id)])
    assert _quadro(ms) == da_ms
    _enviar(ms, SALVAR, ativo=None, ufs=["BA"])
    assert _quadro(ms)["ufs"] == ["BA"] and _quadro(certy) == da_certy
    assert "Esta configuração é só da MS" in _tela(ms) and "Esta configuração é só do Grupo Certy" in _tela(certy)

    # o Admin Master fora das marcas mexe na da MS (as campanhas que ele monta são dela); dentro de uma, na dela
    assert _quadro(cliente) == _quadro(ms)
    _enviar(cliente, SALVAR, ufs=["AL"])
    with _dentro(cliente, marcas.certy):
        assert _quadro(cliente) == da_certy
        _enviar(cliente, SALVAR, ufs=["RJ"])
    assert _quadro(ms)["ufs"] == ["AL"] and _quadro(certy)["ufs"] == ["RJ"]
    assert _da_plataforma() == {}


def test_a_marca_que_ainda_nao_configurou_comeca_desligada(marcas, cnpja):
    """A de antes, que valia para todas, não vale para ela."""
    with sessao() as db:
        for chave, valor in _ligada(marcas.ms_vendedora, novas_ufs="PE,PB", novas_canais="email").items():
            gravar_config(db, chave, valor)
    quadro = _quadro(_logar(marcas.certy_admin))
    assert "ativo" not in quadro and "canal_whatsapp" in quadro and quadro["ufs"] == ["PE"]
    assert quadro["dono_id"] == [""]
    rotinas._empresas_novas()
    assert cnpja.pesquisas == [] and _da_marca(marcas.certy) == {}


def test_a_configuracao_que_valia_para_todas_fica_com_a_ms(marcas):
    """Na publicação: a MS continua como estava, também no que a tela guarda da última busca, e as outras marcas começam
    sem nada. Rodar de novo não desfaz o que a MS mudou depois."""
    de_antes = _ligada(marcas.ms_vendedora, novas_ufs="PE,PB", novas_ultima_data="2026-12-20",
                       novas_ultima_busca="2026-12-22", novas_tentativas="2026-12-22:1",
                       novas_ultimo_resultado="22/12 07:31 – 40 empresas")
    de_todas = {"novas_lista_exclusao": "lista-da-cnpja", "novas_mensagens": "{}"}
    with sessao() as db:
        for chave, valor in (de_antes | de_todas).items():
            gravar_config(db, chave, valor)
    banco.criar_tabelas()
    assert _da_marca(marcas.ms) == de_antes and _da_marca(marcas.certy) == {}
    _gravar(marcas.ms, novas_ativo="0", novas_ufs="BA")
    banco.criar_tabelas()
    assert _da_marca(marcas.ms) == de_antes | {"novas_ativo": "0", "novas_ufs": "BA"}
    assert _da_marca(marcas.certy) == {} and _da_plataforma() == de_antes | de_todas
    assert "dados:empresas-novas-por-marca" in banco.AJUSTES_DE_DADOS  # sem isto, a publicação não roda o ajuste


def test_o_dono_e_a_arte_sao_da_marca(cliente, marcas, cnpja):
    with sessao() as db:
        artes = {}
        for ar in (marcas.ms, marcas.certy):
            arte = _arte(db, f"Arte Novas da Marca {ar}")
            arte.tenant_id = ar
            db.flush()
            artes[ar] = str(arte.id)
    # o Admin Master fora das marcas enxerga as duas, mas aqui a configuração é a da MS
    tela = _tela(cliente)
    pessoas = _pessoas(tela, SALVAR)
    assert {marcas.master_id, marcas.ms_admin.id, marcas.ms_vendedora.id} <= pessoas
    assert not pessoas & {marcas.certy_admin.id, marcas.certy_vendedor.id}
    previas = [f'data-previa="/visuais/{artes[ar]}"' in tela for ar in (marcas.ms, marcas.certy)]
    assert previas == [True, False]
    for quem, ar, de_fora in ((cliente, marcas.ms, marcas.certy_vendedor.id),
                              (_logar(marcas.certy_admin), marcas.certy, marcas.ms_vendedora.id)):
        _enviar(quem, SALVAR, dono_id=de_fora)
        assert _da_marca(ar)["novas_dono_id"] == ""

    # o que já estava gravado de outra marca não vale: a tela mostra sem dono e só texto, e a campanha sai assim
    _gravar(marcas.ms, novas_dono_id=str(marcas.certy_vendedor.id), novas_visual_id=artes[marcas.certy],
            novas_visual_canais="email")
    quadro = _quadro(cliente)
    assert (quadro["dono_id"], quadro["envio_html"]) == ([""], ["texto"])
    cnpja.registros, antes = [_registro(70, "NOVA POR MARCA 70 LTDA")], _ultima_campanha()
    _enviar(cliente, BUSCAR)
    camp, = _campanhas_novas(antes)
    assert (camp.dono, camp.ar) == (marcas.master_id, marcas.ms)
    with sessao() as db:
        assert db.get(Campanha, camp.id).visual_id is None


def test_a_tela_aberta_em_outra_marca_nao_faz_nada_nesta(cliente, marcas, cnpja):
    """A entrada do Admin Master na marca venceu, ou foi trocada em outra aba."""
    _gravar(marcas.ms, **_ligada(marcas.ms_vendedora, novas_ufs="PE,PB"))
    guardado, antes = _da_marca(marcas.ms), _ultima_campanha()
    aberta = _tela_dentro_da_marca(cliente, marcas.certy)
    for acao in (SALVAR, BUSCAR, TESTAR):
        assert "Nada foi mudado" in _enviar(cliente, acao, aberta).text, acao
    assert _da_marca(marcas.ms) == guardado and not _campanhas_novas(antes) and cnpja.pesquisas == []


# ---------------------------------------------------------------- 2. a busca de todo dia
def _anotar_buscas(monkeypatch, erros: dict | None = None) -> list[tuple]:
    """No lugar da busca na CNPJá, uma que só anota o que cada uma pediu. `erros`: {dono: o erro que a dele dá}."""
    feitas = []

    def buscar(db, quem, desde, ate, automatica=False):
        assert automatica
        feitas.append((quem.id, empresas_novas._ufs(db), desde, ate))
        if erros and quem.id in erros:
            raise erros[quem.id]
        return {"encontradas": 0, "campanha_id": None, "busca_id": 0, "fora": 0}

    monkeypatch.setattr(config, "CNPJA_API_KEY", "chave-de-teste")
    monkeypatch.setattr(empresas_novas, "buscar_e_criar", buscar)
    return feitas


def test_a_busca_diaria_e_de_cada_marca(marcas, monkeypatch):
    """Cada uma no seu horário, com os seus estados e o seu dono, de onde ela parou; uma vez por dia."""
    hoje, feitas = date.today(), _anotar_buscas(monkeypatch)
    relogio = SimpleNamespace(hora=9)
    monkeypatch.setattr(empresas_novas, "agora", lambda: datetime(hoje.year, hoje.month, hoje.day, relogio.hora))

    def dia(atras: int) -> date:
        return hoje - timedelta(days=atras)

    _gravar(marcas.ms, **_ligada(marcas.ms_vendedora, novas_hora="08:00", novas_ultima_data=dia(5).isoformat()))
    _gravar(marcas.certy, **_ligada(marcas.certy_vendedor, novas_hora="10:00", novas_ufs="SP,RJ",
                                    novas_ultima_data=dia(3).isoformat()))
    da_ms = (marcas.ms_vendedora.id, ["PE"], dia(4), dia(2))
    da_certy = (marcas.certy_vendedor.id, ["SP", "RJ"], dia(2), dia(2))
    rotinas._empresas_novas()
    assert feitas == [da_ms] and "novas_ultima_busca" not in _da_marca(marcas.certy)
    relogio.hora = 11
    for _ in range(2):
        rotinas._empresas_novas()
    assert feitas == [da_ms, da_certy]
    for ar in (marcas.ms, marcas.certy):
        guardado = _da_marca(ar)
        assert (guardado["novas_ultima_busca"], guardado["novas_ultima_data"]) == (hoje.isoformat(), dia(2).isoformat())
        assert "0 empresas" in guardado["novas_ultimo_resultado"]
    assert _da_plataforma() == {}


def test_sem_dono_da_marca_desligada_ou_suspensa_a_busca_nao_sai(marcas, monkeypatch):
    feitas = _anotar_buscas(monkeypatch)
    _gravar(marcas.certy, **_ligada(marcas.ms_vendedora))  # escolhido quando a configuração era uma só
    rotinas._empresas_novas()
    assert feitas == [] and "Escolha quem é o dono" in _da_marca(marcas.certy)["novas_ultimo_resultado"]
    _gravar(marcas.certy, novas_dono_id=str(marcas.certy_vendedor.id))
    try:
        with sessao() as db:  # o Painel master desligou as campanhas da marca: ninguém de lá abre a tela
            gravar_config_da_ar(db, marcas.certy, "modulo_campanhas", "0")
        rotinas._empresas_novas()
        with sessao() as db:
            gravar_config_da_ar(db, marcas.certy, "modulo_campanhas", "1")
            db.get(Tenant, marcas.certy).situacao = "suspensa"
        rotinas._empresas_novas()
        assert feitas == []
    finally:
        with sessao() as db:
            db.get(Tenant, marcas.certy).situacao = "ativa"
            db.execute(delete(ConfiguracaoAR).where(ConfiguracaoAR.tenant_id == marcas.certy,
                                                    ConfiguracaoAR.chave == "modulo_campanhas"))
    rotinas._empresas_novas()
    assert [f[0] for f in feitas] == [marcas.certy_vendedor.id]


def test_uma_marca_com_erro_nao_para_a_busca_da_outra(marcas, monkeypatch):
    vera, caio = marcas.ms_vendedora.id, marcas.certy_vendedor.id
    erros = {vera: empresas_novas.ErroCnpja("a CNPJá não respondeu")}
    feitas = _anotar_buscas(monkeypatch, erros)
    for ar, dono in ((marcas.ms, marcas.ms_vendedora), (marcas.certy, marcas.certy_vendedor)):
        _gravar(ar, **_ligada(dono))
    rotinas._empresas_novas()
    assert [f[0] for f in feitas] == [vera, caio]
    assert "não deu certo" in _da_marca(marcas.ms)["novas_ultimo_resultado"]
    assert "0 empresas" in _da_marca(marcas.certy)["novas_ultimo_resultado"]
    rotinas._empresas_novas()  # só a que deu erro tenta de novo, e as tentativas do dia são as dela
    assert [f[0] for f in feitas] == [vera, caio, vera]
    assert _da_marca(marcas.ms)["novas_tentativas"].endswith(":2")
    assert _da_marca(marcas.certy)["novas_tentativas"].endswith(":1")

    # um erro que não é da CNPJá também não para as outras, e continua contando para o aviso de erro repetido
    erros[vera] = ValueError("inesperado")
    _gravar(marcas.certy, novas_ultima_busca="", novas_ultima_data="")
    with pytest.raises(RuntimeError, match="Empresas novas.*inesperado"):
        rotinas._empresas_novas()
    assert [f[0] for f in feitas] == [vera, caio, vera, vera, caio]


def test_a_campanha_da_busca_diaria_e_da_marca_que_buscou(marcas, cnpja):
    cnpja.registros, antes = [_registro(71, "NOVA POR MARCA 71 LTDA")], _ultima_campanha()
    _gravar(marcas.certy, **_ligada(marcas.certy_vendedor, novas_canais="email"))
    _gravar(marcas.ms, novas_canais="whatsapp", novas_dono_id=str(marcas.ms_vendedora.id))
    rotinas._empresas_novas()
    camp, = _campanhas_novas(antes)
    assert (camp.dono, camp.ar) == (marcas.certy_vendedor.id, marcas.certy)
    _montar_pelo_trabalho(camp.id)
    with sessao() as db:
        busca = db.execute(select(BuscaCnpja).where(BuscaCnpja.campanha_id == camp.id)).scalar_one()
        assert (busca.tenant_id, busca.automatica) == (marcas.certy, True)
        assert {ar for (ar,) in db.execute(select(EmpresaCnpja.tenant_id).where(
            EmpresaCnpja.busca_id == busca.id))} == {marcas.certy}
        toques = db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id)).scalars().all()
        assert db.get(Campanha, camp.id).status == "aguardando_aprovacao" and toques
        assert {(t.canal, t.tenant_id, t.usuario_id, t.lead.tenant_id) for t in toques} == {
            ("email", marcas.certy, marcas.certy_vendedor.id, marcas.certy)}


# ---------------------------------------------------------------- 3. buscar agora e a lista das empresas
def test_buscar_agora_dentro_da_marca_pede_uma_pessoa_dela(cliente, marcas, cnpja):
    """O Admin Master não é da marca: a tela pergunta de quem é a campanha antes de gastar os créditos. Com o dono
    escolhido na configuração da marca, é dele, e a tela não pergunta. O Testar só mostra a lista: não precisa."""
    cnpja.registros, antes = [_registro(72, "NOVA POR MARCA 72 LTDA")], _ultima_campanha()
    tais, caio = marcas.certy_admin.id, marcas.certy_vendedor.id
    with _dentro(cliente, marcas.certy):
        assert _so_da_marca(_pessoas(_tela(cliente), BUSCAR), marcas)
        for de_fora in ("", marcas.master_id, marcas.ms_admin.id):
            r = _enviar(cliente, BUSCAR, dono_id=de_fora)
            assert "de quem é a campanha" in r.text and cnpja.pesquisas == []
        _enviar(cliente, BUSCAR, dono_id=caio)
        _enviar(cliente, SALVAR, dono_id=tais)
        assert not _pessoas(_tela(cliente), BUSCAR)
        cnpja.registros = [_registro(73, "NOVA POR MARCA 73 LTDA")]
        _enviar(cliente, BUSCAR)
    assert [(c.dono, c.ar) for c in _campanhas_novas(antes)] == [(caio, marcas.certy), (tais, marcas.certy)]
    # quem é da marca, sem dono escolhido: a campanha é de quem buscou, e a tela mostra as vagas do número dele
    cnpja.registros, antes = [_registro(74, "NOVA POR MARCA 74 LTDA")], _ultima_campanha()
    _gravar(marcas.certy, novas_dono_id="")
    certy = _logar(marcas.certy_admin)
    assert not _pessoas(_tela(certy), BUSCAR) and "Vagas de WhatsApp no número de quem envia" in _tela(certy)
    _enviar(certy, BUSCAR)
    assert [(c.dono, c.ar) for c in _campanhas_novas(antes)] == [(tais, marcas.certy)]


def test_a_campanha_da_lista_e_da_marca_que_buscou(cliente, marcas, cnpja):
    """Também quando quem monta é o Admin Master, fora das marcas, com a lista de uma delas aberta."""
    cnpja.registros, antes = [_registro(75, "NOVA POR MARCA 75 LTDA")], _ultima_campanha()
    _gravar(marcas.ms, novas_canais="whatsapp", novas_dono_id=str(marcas.ms_vendedora.id))
    _gravar(marcas.certy, novas_canais="email")
    lista = _enviar(_logar(marcas.certy_admin), TESTAR).url.path
    montar = f"{lista}/campanha"
    tela = cliente.get(lista).text
    assert "NOVA POR MARCA 75 LTDA" in tela and _so_da_marca(_pessoas(tela, montar), marcas)
    csrf = _Formulario(tela, montar).campos["csrf"]
    r = cliente.post(montar, data={"csrf": csrf, "dono_id": marcas.ms_admin.id})
    assert "de quem é a campanha" in r.text and not _campanhas_novas(antes)
    cliente.post(montar, data={"csrf": csrf, "dono_id": marcas.certy_vendedor.id})
    camp, = _campanhas_novas(antes)
    assert (camp.dono, camp.ar) == (marcas.certy_vendedor.id, marcas.certy)
    with sessao() as db:
        assert db.get(Campanha, camp.id).canais == "email"


def test_a_conta_da_cnpja_e_uma_so_e_a_lista_de_cada_marca_e_dela(cliente, marcas, cnpja, monkeypatch):
    """A lista de exclusão leva quem já veio para qualquer marca (ninguém paga a mesma empresa de novo). Mas a empresa que
    só veio no teste de uma marca não entra na campanha da outra."""
    monkeypatch.setattr(config, "LISTA_EXCLUSAO_CNPJA", True)
    dia = (date.today() - timedelta(days=33)).isoformat()  # longe dos dias dos outros testes

    def abertas(n: int) -> list[dict]:
        return [_registro(n, f"NOVA POR MARCA {n} LTDA") | {"founded": dia}]

    for n, quem in ((76, marcas.ms_admin), (77, marcas.certy_admin)):
        cnpja.registros = abertas(n)
        _enviar(_logar(quem), TESTAR)
    assert {_cnpj(76), _cnpj(77)} <= set(cnpja.lista)
    cnpja.registros, antes = abertas(78), _ultima_campanha()
    _enviar(cliente, BUSCAR, desde=dia, ate=dia)  # o Admin Master fora das marcas: a da MS
    camp, = _campanhas_novas(antes)
    with sessao() as db:
        assert set(db.execute(select(EmpresaCnpja.cnpj).join(BuscaCnpja, BuscaCnpja.id == EmpresaCnpja.busca_id).where(
            BuscaCnpja.campanha_id == camp.id, EmpresaCnpja.motivo_fora == "")).scalars()) == {_cnpj(76), _cnpj(78)}
    assert camp.ar == marcas.ms and _da_plataforma().keys() == {"novas_lista_exclusao"}
