"""O que o teste A/B do 1º contato mostra (aprendizado_contas._do_par e resultado_das_versoes; pedido de 24/12/2026,
feito em 25/12/2026): os mínimos, uma campanha ou várias somadas, a aprovação e a medida depois dela, o que chega às telas e ao
agente, e a separação entre as marcas. A montagem das duas versões: test_versoes_montagem.py."""
import html
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

from app import aprendizado, aprendizado_contas as contas, versoes
from app.banco import agora, gravar_config_da_ar, sessao
from app.modelos import Aprendizado, Lead, Mensagem, Tarefa, Tenant, Usuario
from app.seguranca import resumir_senha
from conftest import SENHA
from test_agente import _logar, _Sessao
from test_aprendizado import (_abordar, _aprovar, _campanha, _contar, _decidir, _limpo, _para_a_ia, _resumo, _um)  # noqa: F401

NOME = "Versões"
DO_TIPO = {"empresas_novas": ("venda_boas_vindas", "das Empresas novas"), "parceiros": ("humano_abordagem", "dos textos prontos")}


def _texto(pergunta, tipo="empresas_novas") -> dict:
    corpo = f"Oi, {{empresa}}! Tudo bem? {pergunta}"
    return {"whatsapp": corpo, "assunto": "Certificado", "email": corpo} if tipo == "empresas_novas" else {
        "texto": corpo, "assunto": "Parceria"}


UMA, OUTRA, TERCEIRA = "Posso te ajudar?", "Quer emitir hoje?", "Já tem quem cuide disso?"


@pytest.fixture(scope="module")
def marcas(cliente):
    """As marcas deste arquivo. O `_limpo` do test_aprendizado limpa estas."""
    with sessao() as db:
        gente = []
        for n in ("um", "dois"):
            ar = Tenant(slug=f"versoes-{n}", nome=f"Marca Versões {n}")
            db.add(ar)
            db.flush()
            u = Usuario(nome=f"{NOME} admin {n}", email=f"admin.{n}@versoes.exemplo.com.br", perfil="admin",
                        senha_hash=resumir_senha(SENHA), tenant_id=ar.id)
            db.add(u)
            db.flush()
            gente.append(SimpleNamespace(id=u.id, email=u.email, nome=u.nome, ar=ar.id))
    quem, da_outra = gente
    yield SimpleNamespace(um=quem.ar, dois=da_outra.ar, quem=quem, da_outra=da_outra)
    with sessao() as db:
        db.execute(update(Usuario).where(Usuario.id.in_([quem.id, da_outra.id])).values(ativo=False))


def _receberam(quem, cid, letra, n, boas=0, tipo="empresas_novas", dias=20, **mais) -> list[int]:
    """`n` empresas da campanha que receberam a versão `letra` há `dias`: as primeiras `boas` responderam."""
    leads = _abordar(quem, cid, n, boas, angulo=DO_TIPO[tipo][0], dias=dias, **mais)
    _toques(quem, cid, leads, letra, tipo, "feita", dias)
    return leads


def _toques(quem, cid, leads, letra, tipo="empresas_novas", status="pendente", dias=0) -> None:
    with sessao() as db:
        db.add_all([Tarefa(lead_id=i, campanha_id=cid, tenant_id=quem.ar, usuario_id=quem.id, canal="whatsapp", acao="x",
                           angulo=DO_TIPO[tipo][0], versao=letra, data=(agora() - timedelta(days=dias)).date(), status=status)
                    for i in leads])


def _teste(quem, boas_a, boas_b, n=40, dias=20, tipo="empresas_novas", a=UMA, b=OUTRA, **campos) -> int:
    """Uma campanha com o teste, `n` empresas de cada lado. `b=None`: sem o teste, só com a versão A."""
    cid = _campanha(quem, **{"tipo": tipo, "versoes": versoes.guardar(
        DO_TIPO[tipo][0], _texto(a, tipo), _texto(b, tipo) if b else None), **campos})
    _receberam(quem, cid, "a", n, boas_a, tipo, dias)
    if b:
        _receberam(quem, cid, "b", n, boas_b, tipo, dias)
    return cid


def _pagina(quem, caminho) -> str:
    return " ".join(html.unescape(_logar(quem).get(caminho).text).split())


def _de_texto(ar) -> list[Aprendizado]:
    return [a for a in _contar(ar) if a.tipo == "texto"]


# ---------------------------------------------------------------- uma campanha
@pytest.mark.parametrize("tipo, tela, efeito", [
    ("empresas_novas", "/empresas-novas", "O texto não muda sozinho: em Mensagens de venda, deixe só essa versão."),
    ("parceiros", "/campanhas/nova", "A Nova campanha passa a vir com essa versão no 1º contato dos textos prontos.")])
def test_o_resultado_aparece_na_campanha_e_na_inteligencia(marcas, tipo, tela, efeito):
    quem = marcas.quem
    cid = _teste(quem, 3, 14, tipo=tipo)
    a = _um(quem.ar, "texto")
    assert a.firme and a.campanha_id == cid and a.titulo == f'O 1º contato com "{OUTRA}" trouxe mais resposta'
    assert a.texto == (f'No teste A/B do 1º contato {DO_TIPO[tipo][1]}, 14 de 40 empresas responderam sem recusar com a versão com '
                       f'"{OUTRA}" (35,0%); a versão com "{UMA}", 3 de 40 (7,5%).').replace("; a versão", "; com a versão")
    pagina = _pagina(quem, f"/campanhas/{cid}")
    for frase in ("1º contato: <b>teste A/B</b>", "<b>B ⭐</b>", f'Versão com "{OUTRA}"', "14 de 40 responderam sem recusar em até 7 dias",
                  "3 de 40 responderam", f"<b>{a.titulo}. Confiança: {a.confianca}%.</b>", _texto(OUTRA, tipo)["assunto"]):
        assert frase in pagina, frase
    assert "A ⭐" not in pagina and "Somando" not in pagina
    cartao = _pagina(quem, "/inteligencia")
    assert a.titulo in cartao and f"/campanhas/{cid}#teste-ab" in cartao and _texto(OUTRA, tipo)["assunto"] in cartao
    aprovado = " ".join(html.unescape(_decidir(_logar(quem), a.id, "aprovar", quem.ar).text).split())
    assert efeito in aprovado and "💡" in _pagina(quem, tela) and a.sugestao in _pagina(quem, tela)
    [ordem], _ = _para_a_ia(quem.ar)
    assert ordem.startswith(f'Usar no 1º contato {DO_TIPO[tipo][1]} a versão com "{OUTRA}".')
    with sessao() as db:
        assert aprendizado.para_a_campanha(db, quem.ar, tipo)["texto"] == {
            "angulo": DO_TIPO[tipo][0], "versao": _texto(OUTRA, tipo)}


def test_com_menos_de_30_de_cada_lado_nao_diz_quem_ganhou(marcas):
    quem, minimo = marcas.quem, "com 30 empresas ou mais de cada lado"
    cid = _teste(quem, 0, 20, n=29)
    assert not _de_texto(quem.ar) and minimo in _pagina(quem, f"/campanhas/{cid}") and "⭐" not in _pagina(quem, f"/campanhas/{cid}")
    [falta] = [x for x in _resumo(quem.ar)["andamento"] if x["assunto"].startswith("Teste A/B do 1º contato")]
    assert falta["falta"] == "30 empresas ou mais de cada lado" and falta["falta"] in _pagina(quem, "/inteligencia")
    for letra in "ab":
        _receberam(quem, cid, letra, 1)
    assert _um(quem.ar, "texto").firme and "B ⭐" in _pagina(quem, f"/campanhas/{cid}")


def test_a_campanha_sozinha_espera_todas_receberem_e_os_7_dias(marcas):
    quem = marcas.quem
    cid = _teste(quem, 3, 16)
    with sessao() as db:
        esperam = [Lead(empresa=NOME, tenant_id=quem.ar, whatsapp=f"8191800{i:04d}") for i in range(5)]
        db.add_all(esperam)
        db.flush()
        esperam = [lead.id for lead in esperam]
    _toques(quem, cid, esperam, "a")
    pagina = _pagina(quem, f"/campanhas/{cid}")
    assert "Resultado parcial: faltam 5 empresas receberem o 1º contato" in pagina and "⭐" not in pagina and not _de_texto(quem.ar)
    with sessao() as db:  # quem só tem telefone fixo nunca vai receber: não segura o resultado
        db.execute(update(Lead).where(Lead.id.in_(esperam[1:])).values(whatsapp=""))
    assert "falta 1 empresa receber o 1º contato" in _pagina(quem, f"/campanhas/{cid}")
    with sessao() as db:  # nem quem teve o texto mudado à mão: já não faz parte do teste
        db.execute(update(Tarefa).where(Tarefa.lead_id == esperam[0]).values(versao=None))
    assert "B ⭐" in _pagina(quem, f"/campanhas/{cid}") and _um(quem.ar, "texto").firme
    [nova] = _receberam(quem, cid, "a", 1, dias=2)
    pagina = _pagina(quem, f"/campanhas/{cid}")
    assert "Resultado parcial" in pagina and "mais 1 dentro dos 7 dias" in pagina and "⭐" not in pagina
    with sessao() as db:
        db.execute(update(Mensagem).where(Mensagem.lead_id == nova).values(criado_em=agora() - timedelta(days=8)))
    assert "B ⭐" in _pagina(quem, f"/campanhas/{cid}")


@pytest.mark.parametrize("boas, diz", [((8, 8), "Sem diferença clara entre as duas."),
                                       ((5, 8), "A versão B está na frente, mas ainda pode ser sorte (confiança "),
                                       ((16, 13), "Sem diferença clara entre as duas.")])
def test_a_diferenca_pequena_nao_tem_vencedora(marcas, boas, diz):
    quem = marcas.quem
    cid = _teste(quem, *boas, n=50)
    pagina = _pagina(quem, f"/campanhas/{cid}")
    assert diz in pagina and "⭐" not in pagina and not [a for a in _de_texto(quem.ar) if a.firme]


def test_quem_teve_o_texto_mudado_a_mao_fica_fora_da_conta(marcas):
    quem = marcas.quem
    cid = _teste(quem, 3, 16)
    mudados = _receberam(quem, cid, None, 6, 6)
    pagina = _pagina(quem, f"/campanhas/{cid}")
    assert "3 de 40 responderam" in pagina and "16 de 40 responderam" in pagina
    assert "6 empresas tiveram o texto do 1º contato mudado à mão e não entram nesta conta." in pagina
    with sessao() as db:
        assert {c.versao for c in contas._casos(db, quem.ar, cid) if c.lead in mudados} == {""}


# ---------------------------------------------------------------- várias campanhas com as mesmas duas versões
def test_as_campanhas_com_as_mesmas_duas_versoes_somam(marcas):
    quem = marcas.quem
    uma = _teste(quem, 1, 10, n=20, dias=30)
    trocada = _teste(quem, 11, 1, n=20, dias=20, a=OUTRA, b=UMA)  # a mesma dupla, com a A no lugar da B
    diferente = _teste(quem, 0, 4, n=20, dias=20, b=f"{OUTRA} Eu ajudo!")
    a = _um(quem.ar, "texto")
    assert a.firme and OUTRA in a.titulo and "Eu ajudo" not in a.titulo
    assert "em 2 campanhas, 21 de 40 empresas" in a.texto and "2 de 40" in a.texto
    pagina = _pagina(quem, f"/campanhas/{uma}")
    assert "<b>B ⭐</b>" in pagina and "10 de 20 responderam" in pagina
    assert ("Somando as 2 campanhas que mandaram estas mesmas duas versões, responderam bem: <b>A</b> 2 de 40 (5,0%) e <b>B</b> "
            "21 de 40 (52,5%).") in pagina
    pagina = _pagina(quem, f"/campanhas/{trocada}")
    assert "<b>A ⭐</b>" in pagina and "<b>A</b> 21 de 40 (52,5%) e <b>B</b> 2 de 40 (5,0%)" in pagina
    pagina = _pagina(quem, f"/campanhas/{diferente}")
    assert "Somando" not in pagina and "⭐" not in pagina and "Resultado parcial" in pagina


def test_a_campanha_que_ainda_nao_saiu_mostra_o_que_a_outra_ja_mostrou(marcas):
    quem = marcas.quem
    _teste(quem, 3, 16)
    nova = _teste(quem, 0, 0, n=0, status="aguardando_aprovacao")
    assert "Somando" not in _pagina(quem, f"/campanhas/{nova}")  # as contas ainda não rodaram
    _contar(quem.ar)
    pagina = _pagina(quem, f"/campanhas/{nova}")
    assert pagina.count("ainda não saiu") == 2 and "Somando a outra campanha que mandou estas mesmas duas versões" in pagina
    assert "<b>A</b> 3 de 40 (7,5%) e <b>B</b> 16 de 40 (40,0%)" in pagina and "<b>B ⭐</b>" in pagina


def test_a_conta_refeita_todo_dia_pede_uma_diferenca_maior(marcas):
    """Numa campanha só, a conta é feita uma vez, no fim. Somando campanhas ela é refeita todo dia, e olhar muitas vezes sempre
    acaba mostrando alguma diferença: os mesmos números já não bastam."""
    quem = marcas.quem
    sozinha = _teste(quem, 6, 16, n=60)
    assert _um(quem.ar, "texto").firme and "B ⭐" in _pagina(quem, f"/campanhas/{sozinha}")
    for dias in (20, 23):
        _teste(quem, 3, 8, n=30, dias=dias, a=TERCEIRA, b="Vamos emitir?")
    [somadas] = [a for a in _de_texto(quem.ar) if "em 2 campanhas" in a.texto]
    assert "16 de 60" in somadas.texto and "6 de 60" in somadas.texto and not somadas.firme


def test_a_campanha_que_comeca_depois_do_fim_nao_desfaz_o_resultado(marcas):
    quem = marcas.quem
    _teste(quem, 6, 16, n=60, dias=20)
    antes = _um(quem.ar, "texto")
    _teste(quem, 0, 0, n=5, dias=2)
    depois = _um(quem.ar, "texto")
    assert (depois.id, depois.confianca, depois.firme) == (antes.id, antes.confianca, True)


# ---------------------------------------------------------------- a aprovação e o que vem depois dela
def test_so_um_texto_vale_por_vez(marcas):
    quem = marcas.quem
    _teste(quem, 3, 16)
    _teste(quem, 3, 16, b=TERCEIRA)
    da_outra, da_terceira = sorted(_de_texto(quem.ar), key=lambda a: TERCEIRA in a.titulo)
    for escolhido, trocado, pergunta in ((da_outra, "", OUTRA), (da_terceira, da_outra.titulo, TERCEIRA)):
        assert _aprovar(quem, escolhido.id) == trocado
        _contar(quem.ar)  # nem o que saiu pede outra decisão no dia seguinte
        with sessao() as db:
            assert aprendizado.para_a_campanha(db, quem.ar, "empresas_novas")["texto"]["versao"] == _texto(pergunta)
            assert aprendizado.esperando(db, quem.ar) == (not trocado)


def test_o_texto_que_ganha_em_dois_testes_e_um_cartao_so(marcas):
    quem = marcas.quem
    _teste(quem, 3, 16)
    _teste(quem, 3, 16, a=TERCEIRA)
    [cartao] = _de_texto(quem.ar)
    _aprovar(quem, cartao.id, "recusado")
    assert [a.id for a in _de_texto(quem.ar)] == [cartao.id]  # o recusado não volta pelos mesmos números
    # e a pergunta final de uma campanha da IA é outra escolha: não disputa com o texto
    assert aprendizado._comparacao(cartao.chave) == "texto|empresas_novas" != aprendizado.PERGUNTA


def test_o_aprovado_e_medido_nas_campanhas_seguintes(marcas):
    quem = marcas.quem
    _teste(quem, 4, 16, dias=60)
    a = _um(quem.ar, "texto")
    _aprovar(quem, a.id, ha_dias=40)
    _teste(quem, 12, 0, dias=20, a=OUTRA, b=None)  # todas com o texto aprovado, sem o teste

    def cartao() -> dict:
        _contar(quem.ar)
        with sessao() as db:
            [c] = aprendizado.para_a_tela(db, quem.ar)["aprovados"]
        return c
    assert cartao()["medida"] == (
        "12 de 40 (30,0%) com esta escolha. Tudo foi com ela, e falta com o que comparar. No teste, as duas versões juntas tiveram "
        "20 de 80 (25,0%). Para ter certeza, deixe uma parte das campanhas com outra opção.")
    for dias in (13, 15, 17):  # uma campanha só de cada lado não diz nada: a diferença pode ser dela
        _teste(quem, 1, 0, dias=dias, a=OUTRA, b=None)
        _teste(quem, 14, 0, dias=dias, a=TERCEIRA, b=None)
    fora = cartao()
    assert fora["medida"].endswith("Os números não confirmam.") and not fora["vale"]
    with sessao() as db:
        assert aprendizado.para_a_campanha(db, quem.ar, "empresas_novas")["texto"] == {}


# ---------------------------------------------------------------- o agente, as outras marcas e as outras contas
def test_o_agente_conta_o_teste_e_as_duas_versoes(marcas):
    quem = marcas.quem
    cid, outra = _teste(quem, 3, 16, dias=25), _teste(quem, 2, 15, dias=20)
    _receberam(quem, cid, None, 1)
    _contar(quem.ar)
    with _Sessao(quem.id) as consultas:
        teste = consultas.campanha(cid)["teste_ab_do_1o_contato"]
        assert consultas.campanha(outra)["teste_ab_do_1o_contato"]["versoes"][1]["responderam_sem_recusar"] == 15
        assert consultas.campanha(_campanha(quem, tipo="empresas_novas")).get("teste_ab_do_1o_contato") is None
    assert [(v["versao"], v["o_que_muda"], v["ja_tiveram_7_dias"], v["responderam_sem_recusar"]) for v in teste["versoes"]] == [
        ("A", f'com "{UMA}"', 40, 3), ("B", f'com "{OUTRA}"', 40, 16)]
    assert teste["versoes"][1]["whatsapp"] == _texto(OUTRA)["whatsapp"]
    assert teste["somando_as_campanhas_com_as_mesmas_duas_versoes"] == {
        "campanhas": 2, "responderam_sem_recusar": ["A: 5 de 80", "B: 31 de 80"]}
    assert teste["resultado"].startswith(f'O 1º contato com "{OUTRA}" trouxe mais resposta. Confiança: ')
    assert teste["empresas_fora_da_conta_por_texto_mudado_a_mao"] == 1


def test_os_testes_de_uma_marca_nao_somam_com_os_de_outra(marcas):
    um, dois = marcas.quem, marcas.da_outra
    _teste(um, 1, 8, n=20)
    cid = _teste(dois, 1, 8, n=20, dias=22)
    for quem in (um, dois):
        assert not _de_texto(quem.ar)
    pagina = _pagina(dois, f"/campanhas/{cid}")
    assert "Somando" not in pagina and "30 empresas ou mais de cada lado" in pagina


def test_o_texto_da_marca_nunca_vira_recomendacao_para_todas(marcas):
    quem = marcas.quem
    _teste(quem, 3, 16)
    a = _um(quem.ar, "texto")
    _aprovar(quem, a.id)
    with sessao() as db:
        gravar_config_da_ar(db, quem.ar, aprendizado.COMPARTILHAR, "1")
        db.flush()
        assert contas.geral(a.chave) is None and a.chave in aprendizado._que_sustentam(db)
        assert a.chave not in [x["chave"] for x in aprendizado.para_o_painel_master(db)]
        assert aprendizado.recomendar(db, db.get(Usuario, quem.id), a.chave, True) is None


def test_o_teste_nao_pesa_nas_outras_comparacoes_e_so_os_3_ultimos_ficam_na_lista(marcas):
    quem = marcas.quem
    _contar(quem.ar)
    antes = _resumo(quem.ar)["comparacoes"]
    for n in range(4):
        _teste(quem, 1, 2, n=10, b=f"Pergunta {n}?", dias=20 + n)
    _contar(quem.ar)
    resumo = _resumo(quem.ar)
    lista = [x for x in resumo["andamento"] if x["assunto"].startswith("Teste A/B do 1º contato")]
    assert resumo["comparacoes"] == antes and len(resumo["versoes"]) == 4
    assert [any("Pergunta 0?" in g["nome"] for g in x["grupos"]) for x in lista] == [False] * 3
