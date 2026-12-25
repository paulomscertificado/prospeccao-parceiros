"""As duas versões do 1º contato (app/versoes.py), nas Empresas novas e nos textos prontos do ritmo humanizado (pedido de
24/12/2026, "testar mensagens novas"; feito em 25/12/2026): uma pessoa escreve as duas, cada empresa recebe uma só, a mesma em
todos os toques, e quem tem o texto mudado à mão sai da conta. O que o teste mostra: test_versoes_resultado.py."""
import html
import itertools
import json
from collections import Counter, defaultdict
from datetime import date

import pytest
from sqlalchemy import delete, select

from app import campanhas, conexoes, empresas_novas, ia, mensagens, textos_prontos, util, versoes
from app.banco import agora, gravar_config, sessao
from app.base_receita import EmpresaReceita
from app.integracoes import whatsapp_leads
from app.modelos import Aprendizado, BuscaCnpja, Cadencia, Campanha, EmpresaCnpja, Lead, Mensagem, Tarefa, Usuario
from conftest import csrf_de
from test_empresas_novas_por_marca import (BUSCAR, SALVAR, _da_marca, _enviar, _Formulario, _gravar,  # noqa: F401
                                           _nada_configurado, _tela, cnpja, marcas)
from test_marcas_admin_master import _campanhas_novas, _dentro, _ultima_campanha
from test_marcas_separadas import _logar, _registro
from test_renovacao_ar import _montar_pelo_trabalho

MENSAGENS, PRIMEIRO = "/empresas-novas/mensagens", empresas_novas.PRIMEIRO
A = empresas_novas.MENSAGENS_PADRAO[PRIMEIRO]
PERGUNTA_A, PERGUNTA_B = "Posso te ajudar a emitir o seu?", "Quer emitir o seu ainda hoje?"
B = {campo: texto.replace(PERGUNTA_A, PERGUNTA_B) for campo, texto in A.items()}
NO_TESTE = {"teste_ab": "1", **{f"b_{campo}": texto for campo, texto in B.items()}}
_numeros = itertools.count(5001)


@pytest.fixture(autouse=True)
def _com_o_sistema(marcas):  # noqa: F811
    """A limpeza das configurações precisa do banco criado, também quando roda só uma parte deste arquivo. E a busca aproveita as
    empresas que outra achou e não usou: as que os outros testes deixaram não entram nas campanhas daqui."""
    with sessao() as db:
        db.execute(delete(EmpresaCnpja).where(EmpresaCnpja.busca_id.in_(
            select(BuscaCnpja.id).where(BuscaCnpja.campanha_id.is_(None)))).execution_options(synchronize_session=False))


class _Tudo(_Formulario):
    """O formulário inteiro, também com o que está escrito nas caixas de texto."""
    caixa = ""

    def handle_starttag(self, tag, atributos):
        if tag == "select" and "name" not in dict(atributos):  # lista que só ajuda a tela (a cidade): não vai no envio
            return
        super().handle_starttag(tag, atributos)
        if self.dentro and tag == "textarea":
            self.caixa = dict(atributos)["name"]
            self.campos[self.caixa] = [""]

    def handle_data(self, texto):
        if self.caixa:
            self.campos[self.caixa][0] += texto

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if tag == "textarea":
            self.caixa = ""


def _mandar(c, acao, campos, **mudou) -> str:
    """Envia o formulário com o que a tela mostra, trocando só `mudou` (None = desmarcado). Devolve a página que volta."""
    r = c.post(acao, data={k: v for k, v in (campos | mudou).items() if v is not None})
    return html.unescape(r.text)


def _escrever(c, **mudou) -> str:
    return _mandar(c, MENSAGENS, _Tudo(_tela(c), MENSAGENS).campos, **mudou)


def _empresa(com_contato=True) -> dict:
    n = next(_numeros)
    veio = _registro(n, f"NOVA VERSOES {n} LTDA")
    veio["phones"][0]["number"] = f"917{n:05d}"
    return veio if com_contato else veio | {"phones": [], "emails": []}


def _buscar(c, cnpja, empresas=2, sem_contato=0) -> int:  # noqa: F811
    """"Buscar agora" e a montagem, como no sistema. Devolve a campanha."""
    cnpja.registros = [_empresa(i < empresas) for i in range(empresas + sem_contato)]
    antes = _ultima_campanha()
    _enviar(c, BUSCAR, quantidade="20")
    camp, = _campanhas_novas(antes)
    _montar_pelo_trabalho(camp.id)
    return camp.id


def _toques(db, cid) -> list[Tarefa]:
    return db.execute(select(Tarefa).where(Tarefa.campanha_id == cid).order_by(Tarefa.lead_id, Tarefa.data, Tarefa.id)
                      ).scalars().all()


def _letras(cid) -> dict[int, str]:
    """A versão de cada empresa: uma só em todos os toques dela."""
    with sessao() as db:
        delas = defaultdict(set)
        for t in _toques(db, cid):
            delas[t.lead_id].add(t.versao)
    assert all(len(letras) == 1 for letras in delas.values())
    return {i: letras.pop() for i, letras in delas.items()}


def _em_teste(cid) -> dict | None:
    with sessao() as db:
        return versoes.em_teste(db.get(Campanha, cid))


@pytest.fixture()
def da_ms(marcas, cnpja):  # noqa: F811
    """Uma campanha da MS com o teste ligado e uma empresa em cada versão."""
    c = _logar(marcas.ms_admin)
    _escrever(c, **NO_TESTE)
    return c, _buscar(c, cnpja)


# ---------------------------------------------------------------- Empresas novas
def test_cada_empresa_recebe_uma_versao_so_e_a_mesma_em_todos_os_toques(marcas, cnpja):  # noqa: F811
    c = _logar(marcas.ms_admin)
    assert "metade das empresas recebe a versão B do 1º contato" in _escrever(c, **NO_TESTE)
    assert f'versão A (com "{PERGUNTA_A}")' in html.unescape(_tela(c)) and f'versão B (com "{PERGUNTA_B}")' in html.unescape(_tela(c))
    cid = _buscar(c, cnpja, empresas=10, sem_contato=4)
    letras = _letras(cid)
    _escrever(c, **{f"{PRIMEIRO}_whatsapp": "Outro texto, {empresa}.", "b_whatsapp": "Mais um texto, {empresa}."})
    assert _em_teste(cid) == {"angulo": PRIMEIRO, "a": A, "b": B}  # a campanha fica com os textos da hora em que foi montada
    with sessao() as db:
        com_contato = {i for i in letras if db.get(Lead, i).whatsapp}
        # metade para cada lado, também entre as que ainda não têm para onde mandar
        assert Counter(letras[i] for i in com_contato) == {"a": 5, "b": 5} == Counter(letras[i] for i in letras) - Counter(
            letras[i] for i in letras if i not in com_contato)
        assert Counter(letras[i] for i in letras if i not in com_contato) == {"a": 2, "b": 2}
        toques = _toques(db, cid)
        assert Counter((t.angulo, t.canal) for t in toques if t.lead_id in com_contato) == {
            (angulo, canal): 10 for angulo in empresas_novas.ANGULOS for canal in ("whatsapp", "email")}
        for t in toques:
            escrita = {"a": A, "b": B}[t.versao] if t.angulo == PRIMEIRO else empresas_novas.MENSAGENS_PADRAO[t.angulo]
            campo = "whatsapp" if t.canal == "whatsapp" else "email"
            miolo = escrita[campo].split("{minha_empresa}")[-1].split("{empresa}")[-1]  # o fim, sem os nomes trocados
            assert miolo in t.mensagem and "{" not in t.mensagem
            assert (PERGUNTA_B in t.mensagem) == (t.angulo == PRIMEIRO and t.versao == "b")


def test_a_versao_b_de_uma_marca_nunca_vale_para_outra(cliente, marcas, cnpja):  # noqa: F811
    with sessao() as db:  # nem a que alguém deixar na plataforma
        gravar_config(db, "novas_teste_ab", "1")
        gravar_config(db, "novas_mensagem_b", json.dumps(B))
    ms, certy = _logar(marcas.ms_admin), _logar(marcas.certy_admin)
    for c in (ms, certy):
        assert 'id="teste-ligado"' not in _tela(c) and PERGUNTA_B not in _tela(c)
    _escrever(ms, **NO_TESTE)
    assert PERGUNTA_B in _tela(ms) and PERGUNTA_B not in _tela(certy)
    with _dentro(cliente, marcas.certy):  # o Admin Master dentro de uma marca mexe só nela
        _escrever(cliente, **NO_TESTE | {"b_whatsapp": "Só do Certy, {empresa}?"})
    assert "Só do Certy" in _tela(certy) and "Só do Certy" not in _tela(ms)
    _escrever(certy, teste_ab=None)
    for c, tem in ((certy, False), (ms, True)):
        cid = _buscar(c, cnpja)
        assert (_em_teste(cid) is not None) is tem and set(_letras(cid).values()) == ({"a", "b"} if tem else {"a"})


SO_WHATSAPP = {"novas_canais": "whatsapp"}


@pytest.mark.parametrize("mudou, config, diz", [
    ({"b_whatsapp": "  "}, {}, "preencha as duas versões"),
    ({f"b_{campo}": texto.replace(" ", "  ").replace("\n\n", "\r\n \r\n") for campo, texto in A.items()}, {},
     "as duas versões estão iguais no que a campanha envia"),
    ({f"b_{campo}": texto for campo, texto in (B | {"whatsapp": A["whatsapp"]}).items()}, SO_WHATSAPP,
     "as duas versões estão iguais no que a campanha envia"),  # só o e-mail muda, e a campanha só sai por WhatsApp
    ({"b_email": "Promoção imperdível, {empresa}!"}, {}, "tire as frases de spam")],
    ids=["vazia", "igual", "diferente só no e-mail", "spam"])
def test_o_teste_so_liga_com_duas_versoes_que_valem(marcas, mudou, config, diz):  # noqa: F811
    _gravar(marcas.ms, **config)
    c, antes = _logar(marcas.ms_admin), _da_marca(marcas.ms)
    pagina = _escrever(c, **NO_TESTE | mudou | {f"{PRIMEIRO}_whatsapp": A["whatsapp"]})
    assert f"Teste A/B do 1º contato: " in pagina and diz in pagina and _da_marca(marcas.ms) == antes
    assert "Mensagens salvas" in _escrever(c, **NO_TESTE | mudou | {"teste_ab": None})  # sem o teste, é só um rascunho


def test_o_que_a_campanha_nao_envia_nao_conta_como_diferenca(marcas, cnpja):  # noqa: F811
    """Os dois mudam, mas a campanha só sai por WhatsApp: o e-mail da versão B não faz parte do teste."""
    _gravar(marcas.ms, **SO_WHATSAPP)
    c = _logar(marcas.ms_admin)
    _escrever(c, **NO_TESTE)
    assert _em_teste(_buscar(c, cnpja))["b"] == A | {"whatsapp": B["whatsapp"]}
    _enviar(c, SALVAR, canal_whatsapp=None, canal_email="on")  # e agora só por e-mail: o teste continua, com o que muda nele
    assert _em_teste(_buscar(c, cnpja))["b"] == B | {"whatsapp": A["whatsapp"]}


def test_desligar_o_teste_guarda_a_versao_b(marcas, cnpja):  # noqa: F811
    c = _logar(marcas.ms_admin)
    _escrever(c, **NO_TESTE)
    pagina = _escrever(c, teste_ab=None)
    assert "Mensagens salvas" in pagina and 'id="teste-ligado"' not in pagina and PERGUNTA_B in pagina
    cid = _buscar(c, cnpja)
    assert _em_teste(cid) is None and set(_letras(cid).values()) == {"a"}
    with sessao() as db:  # o texto fica guardado também sem o teste: é o que deixa medir um texto aprovado depois
        assert versoes.ler(db.get(Campanha, cid).versoes) == {"angulo": PRIMEIRO, "a": A, "b": None}
    assert 'id="teste-ligado"' in _escrever(c, teste_ab="1")
    restaurar = "/empresas-novas/restaurar-mensagens"
    assert "O teste A/B é desligado, e a versão B, apagada." in html.unescape(_tela(c))
    pagina = _mandar(c, restaurar, _Tudo(_tela(c), restaurar).campos)
    assert "voltaram ao texto inicial" in pagina and 'id="teste-ligado"' not in pagina and PERGUNTA_B not in pagina


# ---------------------------------------------------------------- o texto mudado à mão
def _editar_na_fila(c, t, texto) -> str:
    return _mandar(c, f"/fila/mensagem/{t.id}", {"csrf": csrf_de(c.get("/minha-conta").text)}, canal=t.canal, texto=texto,
                   assunto=t.assunto, voltar_para="/minha-conta")


def _editar_na_campanha(c, t, texto) -> str:
    return _mandar(c, f"/campanhas/{t.campanha_id}/editar-mensagem", {"csrf": csrf_de(c.get("/minha-conta").text)},
                   tarefa_id=str(t.id), mensagem=texto, assunto=t.assunto)


@pytest.mark.parametrize("editar", [_editar_na_fila, _editar_na_campanha], ids=["minha fila", "campanha"])
def test_quem_tem_o_1o_contato_mudado_a_mao_sai_da_conta(da_ms, editar):
    c, cid = da_ms
    letras = _letras(cid)
    uma, outra = letras
    with sessao() as db:
        toques = {(t.lead_id, t.angulo, t.canal): t for t in _toques(db, cid)}
        db.expunge_all()
    zap, lembrete = toques[uma, PRIMEIRO, "whatsapp"], toques[uma, "venda_lembrete", "whatsapp"]
    for t, texto in ((zap, zap.mensagem.replace("\n\n", " \r\n\r\n") + " "),  # a caixa de texto da tela muda os espaços
                     (lembrete, "Oi! Ainda precisa do certificado?")):
        assert "saiu da conta do teste A/B" not in editar(c, t, texto)
    assert _letras(cid) == letras
    assert "Esta empresa saiu da conta do teste A/B" in editar(c, zap, "Oi! Vamos emitir o certificado da empresa?")
    assert _letras(cid) == {uma: None, outra: letras[outra]}
    pagina = " ".join(html.unescape(c.get(f"/campanhas/{cid}").text).split())
    assert "1 empresa teve o texto do 1º contato mudado à mão e não entra nesta conta." in pagina
    assert pagina.count(">fora do teste A/B<") == 1 and pagina.count(f">Versão {letras[outra].upper()}<") == 1


def _saiu_no_whatsapp(cid, situacao) -> tuple[Tarefa, Tarefa]:
    """O 1º contato de uma empresa foi pelo WhatsApp, e a mensagem ficou na `situacao`. Devolve os toques dele: o do WhatsApp e
    o do e-mail, que ainda não saiu."""
    with sessao() as db:
        db.get(Campanha, cid).status = "ativa"
        zap = next(t for t in _toques(db, cid) if t.angulo == PRIMEIRO and t.canal == "whatsapp")
        zap.status = "feita"
        mensagens.registrar(db, zap.lead_id, "whatsapp", zap.mensagem, None, status=situacao, tarefa_id=zap.id,
                            campanha_id=cid, angulo=PRIMEIRO)
        db.flush()
        mail = next(t for t in _toques(db, cid) if t.lead_id == zap.lead_id and t.angulo == PRIMEIRO and t.canal == "email")
        db.expunge_all()
    return zap, mail


def _reenviar(c, t, texto) -> str:
    """O "Reenviar" do Histórico da Minha fila, com o texto mudado."""
    return _mandar(c, f"/fila/enviar/{t.id}", {"csrf": csrf_de(c.get("/minha-conta").text)}, canal=t.canal, texto=texto,
                   assunto=t.assunto, voltar_para="/minha-conta")


@pytest.mark.parametrize("situacao, sai", [("na_fila", False), ("entregue", False), ("falhou", True)])
def test_depois_que_o_1o_contato_saiu_mudar_o_texto_nao_tira_da_conta(da_ms, monkeypatch, situacao, sai):
    """Ela já recebeu a versão dela pelo WhatsApp: mudar o e-mail que falta, ou reenviar com outro texto, não apaga o que ela
    viu. A mensagem que falhou não chegou: ela só vai ver o texto novo."""
    c, cid = da_ms
    letras = _letras(cid)
    monkeypatch.setattr(campanhas, "enviar_toque_agora", lambda *a, **k: "")
    for editar, qual in ((_reenviar, 0), (_editar_na_fila, 1)):
        with sessao() as db:
            db.execute(delete(Mensagem).where(Mensagem.campanha_id == cid))
            for t in _toques(db, cid):
                t.versao = letras[t.lead_id]
        toque = _saiu_no_whatsapp(cid, situacao)[qual]
        assert ("Esta empresa saiu da conta do teste A/B" in editar(c, toque, "Oi! Vamos emitir o certificado?")) is sai
        assert _letras(cid) == letras | ({toque.lead_id: None} if sai else {})


# ---------------------------------------------------------------- o que muda de mãos ou de canal continua na versão dela
def test_a_versao_segue_a_empresa(marcas, da_ms, monkeypatch):  # noqa: F811
    c, cid = da_ms
    letras = _letras(cid)
    com_b = next(i for i, letra in letras.items() if letra == "b")
    with sessao() as db:
        camp, outra = db.get(Campanha, cid), db.get(Usuario, marcas.ms_vendedora.id)
        assert campanhas.passar_para(db, camp, outra, None)["mensagens"]
    with sessao() as db:
        dela = {(t.angulo, t.canal): t for t in _toques(db, cid) if t.lead_id == com_b}
        for canal in ("whatsapp", "email"):
            texto = dela[PRIMEIRO, canal].mensagem
            assert PERGUNTA_B in texto and "Sou Vera, da MS" in texto and "Ana" not in texto
        # o e-mail que voltou e foi corrigido sai de novo com a mesma versão
        camp, lead = db.get(Campanha, cid), db.get(Lead, com_b)
        camp.status, dela[PRIMEIRO, "email"].status = "ativa", "feita"
        lead.email_invalido, lead.email_motivo = True, "devolvido"
        db.flush()
        assert campanhas.corrigir_email(db, camp, lead, "novo@versoes.exemplo.com.br", None)["reenvio"]
    with sessao() as db:
        reenvio = next(t for t in _toques(db, cid) if t.acao.startswith("Reenvio"))
        assert (reenvio.lead_id, reenvio.versao, reenvio.status) == (com_b, "b", "pendente") and PERGUNTA_B in reenvio.mensagem
    assert _letras(cid) == letras


def test_o_email_incluido_depois_leva_a_versao_do_whatsapp(da_ms):
    """Campanha com os e-mails guardados no toque de WhatsApp (o botão "Incluir e-mails")."""
    _, cid = da_ms
    letras = _letras(cid)
    with sessao() as db:
        emails = {(t.lead_id, t.angulo): t for t in _toques(db, cid) if t.canal == "email"}
        for t in _toques(db, cid):
            if t.canal == "whatsapp":
                outro = emails[t.lead_id, t.angulo]
                t.mensagem_email, t.assunto_email = outro.mensagem, outro.assunto
                db.delete(outro)
        db.flush()
        assert empresas_novas.incluir_emails(db, db.get(Campanha, cid)) == 6
    with sessao() as db:
        assert Counter(t.canal for t in _toques(db, cid)) == {"whatsapp": 6, "email": 6}
    assert _letras(cid) == letras


def test_a_ia_nao_troca_o_texto_de_uma_versao(marcas, da_ms, monkeypatch):  # noqa: F811
    _, cid = da_ms
    monkeypatch.setattr(ia, "gerar_abordagem", lambda *a, **k: pytest.fail("os textos das versões são da equipe"))
    assert campanhas.etapa_personalizar(cid, marcas.ms_admin.id, {}, float("inf"))


def test_testar_antes_de_aprovar_manda_uma_empresa_de_cada_versao(marcas, da_ms, monkeypatch):  # noqa: F811
    c, cid = da_ms
    mandou = []
    monkeypatch.setattr(whatsapp_leads, "enviar", lambda telefone, nome, texto, **k: mandou.append(texto) or len(mandou))
    monkeypatch.setattr(conexoes, "da_campanha", lambda *a, **k: "numero-de-teste")
    for empresas in (1, 2):
        mandou.clear()
        with sessao() as db:
            campanhas.enviar_teste(db, db.get(Campanha, cid), db.get(Usuario, marcas.ms_admin.id), "whatsapp", "81999990000",
                                   empresas=empresas)
        assert len(mandou) == empresas
    assert [("versão A]" in t, PERGUNTA_A in t) for t in mandou] == [(True, True), (False, False)]
    assert "versão B]" in mandou[1] and PERGUNTA_B in mandou[1]
    pagina = c.get(f"/campanhas/{cid}").text
    assert "<option selected>2</option>" in pagina and "Teste A/B: com 2, vai uma de cada versão." in pagina


# ---------------------------------------------------------------- os textos prontos do ritmo humanizado
DA_EQUIPE = textos_prontos.TEXTOS["humano_abordagem"]
OUTRA = {"texto": "Olá, boa tarde! Tudo bem?\n\nMeu nome é {nome}, sou do Grupo Certy.\n\nA {empresa} já indica certificados aos "
                  "clientes?", "assunto": "Certificados para os clientes da {empresa}"}


@pytest.fixture()
def nova(marcas, monkeypatch):  # noqa: F811
    """A Nova campanha do Grupo Certy, no ritmo humanizado: `criar(**mudou)` envia o que a tela mostra e devolve (a campanha ou
    None, a página que voltou). A lista de escritórios é só destes testes."""
    monkeypatch.setattr(campanhas, "gerar_em_segundo_plano", campanhas.gerar)  # monta na hora
    ligar = next(_numeros)
    cidade = f"Cidade das Versoes {ligar}"
    with sessao() as db:
        ritmo = db.execute(select(Cadencia.id).where(Cadencia.nome == textos_prontos.CADENCIA_NOME)).scalar_one()
        for i in range(8):
            n = next(_numeros)
            db.add(EmpresaReceita(
                cnpj=f"77{n:06d}000100", cnpj_basico=f"77{n:06d}", razao_social=f"CONTABIL VERSOES {n} LTDA", cnae="6920601",
                categoria="contabil", uf="PE", municipio=cidade.upper(), municipio_chave=util.chave_texto(cidade),
                telefone=f"81917{n:05d}"[:11], email=f"contato@versoes{n}.exemplo.com.br"))
    c = _logar(marcas.certy_admin)

    def criar(caminho="/campanhas/nova", **mudou):
        campos = _Tudo(c.get(caminho).text, "/campanhas/nova").campos
        antes, com = _ultima_campanha(), {
            "nome": "Versões do ritmo", "base": "receita", "estado": "PE", "cidade": cidade, "quantidade": "8",
            "categorias": ["contabil"], "canais": ["whatsapp", "email"], "cadencia_id": str(ritmo), "envio_html": "texto",
            "inicio": date.today().isoformat()}
        pagina = _mandar(c, "/campanhas/nova", campos, **com | mudou)
        return next((x.id for x in _campanhas_novas(antes)), None), pagina

    def campo(nome):
        return f"{nome}_{ritmo}"

    criar.campo, criar.c, criar.cidade = campo, c, cidade
    return criar


def _com_teste(nova, a=DA_EQUIPE, b=OUTRA) -> dict:
    return {nova.campo("teste_versoes"): "1", **{nova.campo(f"{letra}_{x}"): v[x] for letra, v in (("a", a), ("b", b))
                                                for x in ("texto", "assunto")}}


def test_o_ritmo_humanizado_com_duas_versoes_escritas_na_tela(marcas, nova):  # noqa: F811
    cid, _ = nova(**_com_teste(nova))
    letras = _letras(cid)
    assert Counter(letras.values()) == {"a": 4, "b": 4}
    assert _em_teste(cid) == {"angulo": "humano_abordagem", "a": DA_EQUIPE, "b": OUTRA}
    with sessao() as db:
        toques = _toques(db, cid)
        assert Counter((t.angulo, t.canal) for t in toques) == {
            (angulo, canal): 8 for angulo in textos_prontos.ANGULOS for canal in ("whatsapp", "email")}
        for t in toques:
            da_b = t.versao == "b" and t.angulo == "humano_abordagem"
            empresa = util.nome_para_mensagem(t.lead.empresa)
            assert (f"A {empresa} já indica certificados aos clientes?" in t.mensagem) is da_b and "{" not in t.mensagem
            assert t.mensagem.startswith("Olá, boa tarde!")  # a saudação troca na hora do envio, como nos textos da equipe
            if t.angulo == "humano_abordagem":
                assert "Meu nome é Tais Novas, sou do Grupo Certy" in t.mensagem
                if t.canal == "email":
                    assert t.assunto == (f"Certificados para os clientes da {empresa}" if da_b else DA_EQUIPE["assunto"])
                    assert "\n\nTais Novas\nGrupo Certy" in t.mensagem  # a assinatura entra sozinha
    pagina = html.unescape(nova.c.get(f"/campanhas/{cid}").text)
    assert "1º contato: <b>teste A/B</b>" in pagina and pagina.count("ainda não saiu") == 2 and OUTRA["texto"] in pagina


@pytest.mark.parametrize("b, canais, diz", [
    (OUTRA | {"assunto": ""}, ["whatsapp", "email"], "preencha as duas versões"),
    (DA_EQUIPE | {"texto": DA_EQUIPE["texto"].replace("\n", "\r\n") + "\r\n"}, ["whatsapp", "email"], "as duas versões estão iguais"),
    (DA_EQUIPE | {"assunto": "Outro assunto"}, ["whatsapp"], "as duas versões estão iguais no que a campanha envia"),
    (OUTRA | {"texto": "Olá! Excelente oportunidade para a {empresa}."}, ["whatsapp"], "tire as frases de spam")],
    ids=["vazia", "igual", "só o assunto, sem e-mail", "spam"])
def test_a_nova_campanha_confere_as_duas_versoes(nova, b, canais, diz):
    cid, pagina = nova(**_com_teste(nova, b=b), canais=canais)
    assert cid is None and f"Teste A/B do 1º contato: " in pagina and diz in pagina


def test_sem_o_teste_o_1o_contato_e_o_da_equipe(nova):
    """O que ficou escrito nas caixas, com a chave desligada, não vai para ninguém."""
    cid, _ = nova(**_com_teste(nova, a=OUTRA) | {nova.campo("teste_versoes"): None})
    assert _em_teste(cid) is None and set(_letras(cid).values()) == {"a"}
    with sessao() as db:
        assert versoes.ler(db.get(Campanha, cid).versoes)["a"] == DA_EQUIPE
        assert all("uma Autoridade Certificadora credenciada junto ao SERPRO" in t.mensagem for t in _toques(db, cid)
                   if t.angulo == "humano_abordagem")


def test_o_texto_aprovado_na_inteligencia_ja_vem_no_1o_contato(marcas, nova):  # noqa: F811
    """Na prévia e na versão A, para a pessoa conferir. A campanha sem o teste sai com ele."""
    with sessao() as db:
        db.add(Aprendizado(tenant_id=marcas.certy, chave=f"texto|parceiros|par|{versoes.codigo(OUTRA)}", tipo="texto",
                           titulo="A outra", sugestao="Usar a outra.", status="aprovado", decidido_em=agora(),
                           numeros=json.dumps({"angulo": "humano_abordagem", "versao": OUTRA})))
    try:
        pagina = html.unescape(nova.c.get("/campanhas/nova").text)
        assert pagina.count("💡 aprovado na Inteligência") == 1 and "A (nome da empresa) já indica certificados" in pagina
        campos = _Tudo(nova.c.get("/campanhas/nova").text, "/campanhas/nova").campos
        assert campos[nova.campo("a_texto")] == [OUTRA["texto"]] and nova.campo("teste_versoes") not in campos
        assert json.dumps(DA_EQUIPE["assunto"], ensure_ascii=True).strip('"') in pagina  # no botão "Voltar ao texto da equipe"
        cid, _ = nova()
        assert _em_teste(cid) is None
        with sessao() as db:
            assert versoes.ler(db.get(Campanha, cid).versoes)["a"] == OUTRA
            assert all("já indica certificados aos clientes?" in t.mensagem for t in _toques(db, cid)
                       if t.angulo == "humano_abordagem")
    finally:
        with sessao() as db:
            db.execute(delete(Aprendizado).where(Aprendizado.tenant_id == marcas.certy))


def test_as_duas_versoes_continuam_ao_corrigir_a_campanha(nova, monkeypatch):
    """A campanha que não foi montada abre com as duas versões como estavam, e a correção vale para as duas."""
    with monkeypatch.context() as sem_montar:
        sem_montar.setattr(campanhas, "gerar_em_segundo_plano", lambda cid: None)
        cid, _ = nova(**_com_teste(nova))
    with sessao() as db:
        db.get(Campanha, cid).status = "erro"
    corrigir = f"/campanhas/{cid}/corrigir"
    campos = _Tudo(nova.c.get(corrigir).text, "/campanhas/nova").campos
    assert campos[nova.campo("teste_versoes")] == ["1"] and campos[nova.campo("b_texto")] == [OUTRA["texto"]]
    assert campos[nova.campo("a_texto")] == [DA_EQUIPE["texto"]] and campos[nova.campo("b_assunto")] == [OUTRA["assunto"]]
    outra, _ = nova(corrigir, **{nova.campo("b_assunto"): "Uma pergunta para a {empresa}"})
    assert outra is None and _em_teste(cid)["b"] == OUTRA | {"assunto": "Uma pergunta para a {empresa}"}
    assert Counter(_letras(cid).values()) == {"a": 4, "b": 4}


# ---------------------------------------------------------------- o par de textos
def test_o_mesmo_texto_tem_o_mesmo_codigo_com_outros_espacos():
    com_espacos = {"texto": " " + OUTRA["texto"].replace("\n\n", " \r\n\r\n ") + "\n", "assunto": OUTRA["assunto"]}
    assert versoes.codigo(com_espacos) == versoes.codigo(OUTRA) != versoes.codigo(OUTRA | {"assunto": "Outro"})
    assert versoes.par(DA_EQUIPE, OUTRA) == versoes.par(com_espacos, DA_EQUIPE) != versoes.par(DA_EQUIPE, DA_EQUIPE)
    da_tela = {campo: texto.replace("\n", "\r\n") + "\r\n" for campo, texto in OUTRA.items()}
    assert versoes.ler(versoes.guardar("x", da_tela))["a"] == OUTRA


@pytest.mark.parametrize("a, b, nomes", [
    ({"whatsapp": "Oi! Tudo bem?\nPosso ajudar?"}, {"whatsapp": "Oi! Tudo bem?\nQuer emitir hoje?"},
     ('com "Posso ajudar?"', 'com "Quer emitir hoje?"')),
    ({"texto": "Oi! Parabéns. Posso ajudar?"}, {"texto": "Oi! Posso ajudar?"}, ('com "Parabéns."', 'sem "Parabéns."')),
    ({"texto": "Oi! Tudo bem? Sou a Ana."}, {"texto": "Sou a Ana. Oi! Tudo bem?"},
     ('com "Oi! Tudo bem? Sou a Ana."', 'com "Sou a Ana. Oi! Tudo bem?"')),
    ({"whatsapp": "Oi", "assunto": "Um", "email": "E"}, {"whatsapp": "Oi", "assunto": "Dois", "email": "F"},
     ('com o assunto "Um"', 'com o assunto "Dois"')),
    ({"whatsapp": "Oi", "assunto": "Um", "email": "Olá. Tchau."}, {"whatsapp": "Oi", "assunto": "Um", "email": "Olá."},
     ('com "Tchau." no e-mail', 'sem "Tchau." no e-mail'))],
    ids=["a pergunta", "uma frase a menos", "outra ordem", "o assunto", "o e-mail"])
def test_as_telas_chamam_a_versao_pelo_que_so_ela_diz(a, b, nomes):
    assert versoes.nomes(a, b) == nomes and versoes.nomes(b, a) == nomes[::-1]
