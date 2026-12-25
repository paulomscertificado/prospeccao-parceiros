"""O que acontece com cada decisão da tela Inteligência e do Painel master (app/aprendizado.py): uma escolha por vez, o "usar
mesmo assim", o motivo de sair de uso, o que o agente recebe e duas pessoas ao mesmo tempo (revisão de 24/12/2026)."""
import html
import json
import re
import threading
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app import aprendizado, aprendizado_contas as contas, config
from app.banco import agora, gravar_config, gravar_config_da_ar, motor, sessao
from app.modelos import Aprendizado, Tenant, Usuario
from test_agente import _logar, _master_dentro, _Sessao
from test_aprendizado import (A, B, DA_ABORDAGEM, _abordar, _aprovar, _campanha, _compartilhar, _contar,  # noqa: F401
                              _decidir, _duas_abordagens, _limpo, _para_a_ia, _recomendacoes, _recomendada, _recomendar,
                              _responder_a_recomendacao, _resumo, _um, marcas)
from test_aprendizado_escolhas import cliente  # noqa: F401

CONTRARIO = "Hoje os números mostram o contrário."


def _virou(quem, dias, contra=True) -> None:
    """Três campanhas em que a abordagem aprovada foi muito pior (ou, com `contra` falso, muito melhor) que a outra."""
    for _ in range(3):
        camp = _campanha(quem)
        _abordar(quem, camp, 60, 3 if contra else 40, dias=dias)
        _abordar(quem, camp, 60, 30 if contra else 6, angulo="receita", dias=dias)


def _nos_horarios(quem, dias, *horarios) -> None:
    """(hora, empresas, respostas) do 1º contato, na mesma campanha."""
    camp = _campanha(quem)
    for hora, n, boas in horarios:
        _abordar(quem, camp, n, boas, hora=hora, dias=dias, horas=1)


def _aprovado(ar) -> dict:
    with sessao() as db:
        [cartao] = aprendizado.para_a_tela(db, ar)["aprovados"]
    return cartao


def _numeros(aid) -> dict:
    with sessao() as db:
        return json.loads(db.get(Aprendizado, aid).numeros)


def _pagina(quem, caminho="/inteligencia") -> str:
    return " ".join(html.unescape(_logar(quem).get(caminho).text).split())


def _consulta(ar) -> dict:
    with sessao() as db:
        return aprendizado.para_a_consulta(db, ar)


# ---------------------------------------------------------------- usar mesmo assim

def test_aprovar_de_novo_o_que_foi_recusado_nao_o_prende_em_uso(marcas):
    """O "mesmo assim" é só de quem viu o aviso: aprovado quando os números são bons, sai de uso se eles virarem."""
    quem = marcas.admin_um
    _duas_abordagens(quem, dias=170)
    a = _um(quem.ar, "abordagem")
    _aprovar(quem, a.id, ha_dias=160)
    _virou(quem, 120)
    _contar(quem.ar)
    assert not _aprovado(quem.ar)["vale"]
    _aprovar(quem, a.id, "recusado", ha_dias=110)
    for _ in range(2):
        _virou(quem, 60, contra=False)
    assert next(x for x in _contar(quem.ar) if x.id == a.id).firme
    _aprovar(quem, a.id, ha_dias=50)
    assert "mesmo_assim" not in _numeros(a.id)
    for _ in range(4):
        _virou(quem, 20)
    _contar(quem.ar)
    assert not _aprovado(quem.ar)["vale"] and _para_a_ia(quem.ar) == ([], [])


def test_usar_mesmo_assim_fica_e_todos_sabem_que_os_numeros_dizem_o_contrario(marcas):
    quem = marcas.admin_um
    _duas_abordagens(quem, dias=150)
    a = _um(quem.ar, "abordagem")
    _aprovar(quem, a.id, ha_dias=140)
    _virou(quem, 20)
    _contar(quem.ar)
    assert "Os números de hoje mostram o contrário: saiu de uso." in _pagina(quem)
    _decidir(_logar(quem), a.id, "aprovar", quem.ar)
    _contar(quem.ar)
    assert f"{CONTRARIO} Continua valendo até alguém parar de usar." in _pagina(quem)
    [pedido], _ = _para_a_ia(quem.ar)
    assert CONTRARIO in pedido and CONTRARIO in _pagina(quem, "/campanhas/nova")
    assert [x["atencao"] for x in _consulta(quem.ar)["aprovados_em_uso"]] == [CONTRARIO]


def test_a_recomendacao_que_ja_caiu_vale_para_quem_a_aprova_mesmo_assim(marcas):
    a = _recomendada(marcas)
    c = _logar(marcas.admin_dois)
    _responder_a_recomendacao(c, a.chave, "0", marcas.dois)
    _compartilhar(_logar(marcas.admin_um), "0", marcas.um)  # o sistema para de recomendar
    with sessao() as db:
        [dela] = aprendizado.para_a_tela(db, marcas.dois)["recusados"]
    assert "Aprovado." in html.unescape(_decidir(c, dela["id"], "aprovar", marcas.dois).text)
    with sessao() as db:
        aprendizado.conferir_recomendacoes(db)  # a rotina da hora seguinte
    assert _para_a_ia(marcas.dois) == ([], [dela["titulo"]])


@pytest.mark.parametrize("caso, porque", [
    ("contra", "Os números de hoje mostram o contrário: saiu de uso."),
    ("parou, com números", "O sistema parou de recomendar, e os números desta marca ainda não mostram diferença: saiu de uso."),
    ("parou, sem números", "O sistema parou de recomendar, e esta marca ainda não tem números próprios: saiu de uso.")])
def test_o_cartao_diz_por_que_a_recomendacao_saiu_de_uso(marcas, caso, porque):
    a, quem = _recomendada(marcas), marcas.admin_dois
    _responder_a_recomendacao(_logar(quem), a.chave, "1", quem.ar)
    if caso != "parou, sem números":
        _duas_abordagens(quem, boas=(2, 8) if caso == "contra" else (5, 3))
        _contar(quem.ar)
    if caso != "contra":
        _compartilhar(_logar(marcas.admin_um), "0", marcas.um)
    cartao = _aprovado(quem.ar)
    assert (cartao["vale"], cartao["aviso"]) == (False, porque) and porque in _pagina(quem)


# ---------------------------------------------------------------- uma escolha por vez

def test_o_horario_e_um_so(marcas):
    """A metade do dia e a faixa de horas respondem a mesma pergunta: o agente não recebe "à tarde" e "das 9h às 11h"."""
    quem = marcas.admin_um
    for dias in (170, 169, 168):
        _nos_horarios(quem, dias, (13, 14, 5), (15, 14, 5), (17, 14, 5), (11, 42, 4))
    tarde = next(a for a in _contar(quem.ar) if a.chave == "periodo|parceiros|whatsapp|tarde")
    _aprovar(quem, tarde.id, ha_dias=150)
    for dias in (30, 29, 28, 27):
        _nos_horarios(quem, dias, (9, 40, 18), (7, 40, 1), (11, 40, 2), (15, 40, 11), (13, 40, 11))
    [nova] = [a for a in _contar(quem.ar) if a.tipo == "hora" and a.status == "novo"]
    aviso = html.unescape(_decidir(_logar(quem), nova.id, "aprovar", quem.ar).text)
    assert "das 9h às 11h" in nova.titulo and f'Ele entra no lugar de "{tarde.titulo}"' in aviso
    _contar(quem.ar)
    [ordem], _ = _para_a_ia(quem.ar)
    assert "das 9h às 11h" in ordem


def test_recusar_a_pergunta_vale_para_todos_os_testes_dela(marcas):
    """Um teste antigo tinha aprovado a mesma pergunta e saiu de uso: ele não a traz de volta."""
    quem, codigo = marcas.admin_um, contas._codigo_da_pergunta(B)
    with sessao() as db:
        antiga, nova = [Aprendizado(tenant_id=quem.ar, chave=f"ab|{n}|{codigo}", tipo="ab", titulo=f"Teste {n}", status=status,
                                    vale=status == "novo", firme=True, confianca=95, decidido_em=agora(), numeros="{}")
                        for n, status in ((1, "aprovado"), (2, "novo"))]
        db.add_all([antiga, nova])
        db.flush()
        ids = antiga.id, nova.id
    _aprovar(quem, ids[1], "recusado")
    with sessao() as db:
        assert [db.get(Aprendizado, i).status for i in ids] == ["recusado", "recusado"]


def test_a_vencedora_do_teste_que_perde_no_conjunto_avisa_antes_do_clique(marcas):
    quem, outra, aviso = marcas.admin_um, config.CTAS[2], aprendizado.SO_NO_TESTE
    for dias in (100, 99, 98, 97):
        for pergunta, boas in ((A, 21), (B, 4)):
            _abordar(quem, _campanha(quem, cta=pergunta), 60, boas, corpo=f"Oi!\n\n{pergunta}", dias=dias)
    teste = _campanha(quem, cta=outra, cta_b=B)
    _abordar(quem, teste, 35, 1, corpo=f"Oi!\n\n{outra}")
    _abordar(quem, teste, 35, 9, corpo=f"Oi!\n\n{B}")
    ab = next(a for a in _contar(quem.ar) if a.tipo == "ab")
    pagina, consulta = _pagina(quem), _consulta(quem.ar)
    assert ab.firme and f"⚠️ {aviso}" in pagina and "Continua valendo" not in pagina
    assert re.search(rf'aprendizados/{ab.id}/aprovar"(?:(?!</form>).)*Usar mesmo assim', pagina)
    assert {x["titulo"]: x.get("atencao") for x in consulta["esperando_aprovacao"]}[ab.titulo] == aviso
    _aprovar(quem, ab.id)
    _contar(quem.ar)
    assert f"{aviso} Continua valendo até alguém parar de usar." in _pagina(quem)  # a pessoa sabia: não sai sozinha
    [ordem], _ = _para_a_ia(quem.ar)
    assert B in ordem and aviso in ordem


def test_rever_o_toque_cabe_junto_com_comecar_por_ele(marcas):
    """O toque que mais traz resposta também pode ser o que mais traz recusa: as duas sugestões não se contradizem."""
    quem = marcas.admin_um
    for dias in (60, 50, 40):
        camp = _campanha(quem)
        _abordar(quem, camp, 60, 22, 12, dias=dias)
        _abordar(quem, camp, 60, 8, angulo="receita", dias=dias)
    firmes = {a.tipo: a for a in _contar(quem.ar) if a.firme}
    assert {"abordagem", "recusa"} <= firmes.keys() and firmes["abordagem"].chave == DA_ABORDAGEM
    for a in firmes.values():
        _aprovar(quem, a.id)
    ordens = " ".join(_para_a_ia(quem.ar)[0])
    assert "Começar pela abordagem" in ordens and "ele traz mais recusa que os outros" in ordens
    assert "tirar da cadência" not in ordens


# ---------------------------------------------------------------- o que o agente recebe

@pytest.mark.parametrize("status", ["aprovado", "novo"])
def test_usar_ou_nao_a_mensagem_da_ia_e_so_para_a_equipe(marcas, status):
    """O agente do balão escreve mensagens: não recebe a ordem de ninguém usar a dele."""
    quem, frase = marcas.admin_um, contas.DA_SUGESTAO["sugestao"][3]["outra"]
    with sessao() as db:
        for chave, titulo, sugestao in (("equipe|sugestao|outra", "Outra mensagem", frase), ("canal|parceiros|email", "E-mail", "Usar.")):
            db.add(Aprendizado(tenant_id=quem.ar, chave=chave, tipo=chave.split("|")[0], titulo=titulo, sugestao=sugestao,
                               texto="Os números.", status=status, confianca=95, firme=True, decidido_em=agora(), numeros="{}"))
    assert frase in _pagina(quem)  # na tela aparece
    dela, _ = _para_a_ia(quem.ar)
    assert [x.split(".")[0] for x in dela] == (["Usar"] if status == "aprovado" else [])
    consulta = _consulta(quem.ar)
    assert [x["titulo"] for x in consulta.get("aprovados_em_uso", []) + consulta.get("esperando_aprovacao", [])] == ["E-mail"]


def test_o_agente_sabe_se_a_marca_ja_tem_numeros_da_recomendacao(marcas):
    a, quem = _recomendada(marcas), marcas.admin_dois

    def origem() -> str:
        with _Sessao(quem.id) as consultas:
            [dela] = consultas.numeros()["o_que_os_resultados_mostram"]["aprovados_em_uso"]
        return dela["origem"]
    _responder_a_recomendacao(_logar(quem), a.chave, "1", quem.ar)
    _contar(quem.ar)
    assert origem() == "recomendação geral do sistema, sem números desta marca"
    _duas_abordagens(quem, boas=(6, 5))
    _contar(quem.ar)
    assert origem() == "recomendação geral do sistema, ainda não confirmada pelos números desta marca"


def test_o_que_perdeu_a_diferenca_e_dito_igual_em_todo_lugar(marcas):
    quem, frase = marcas.admin_um, aprendizado.NAO_MOSTRAM
    _duas_abordagens(quem)
    _aprovar(quem, _um(quem.ar, "abordagem").id)
    _duas_abordagens(quem, boas=(2, 9))
    assert next(x for x in _contar(quem.ar) if x.chave == DA_ABORDAGEM).vale
    nova = _pagina(quem, "/campanhas/nova")
    assert frase in nova and "Ainda é um indício" not in nova and frase in _pagina(quem) and frase in _para_a_ia(quem.ar)[0][0]
    assert [x["atencao"] for x in _consulta(quem.ar)["aprovados_em_uso"]] == [frase]


def test_a_medida_da_pergunta_do_teste_fala_do_teste(marcas):
    """Do teste só se conhece o que as duas perguntas trouxeram nele: a marca inteira tinha outra taxa."""
    quem = marcas.admin_um
    _abordar(quem, _campanha(quem, cta=A), 200, 20, corpo=f"Oi!\n\n{A}", dias=100)
    teste = _campanha(quem, cta=A, cta_b=B)
    _abordar(quem, teste, 40, 2, corpo=f"Oi!\n\n{A}", dias=60)
    _abordar(quem, teste, 40, 18, corpo=f"Oi!\n\n{B}", dias=60)
    _aprovar(quem, next(a.id for a in _contar(quem.ar) if a.tipo == "ab"), ha_dias=30)
    _abordar(quem, _campanha(quem, cta=B), 40, 10, corpo=f"Oi!\n\n{B}", dias=20)
    _contar(quem.ar)
    medida = _aprovado(quem.ar)["medida"]
    assert "No teste, as duas perguntas juntas tiveram 20 de 80 (25,0%)." in medida and "a marca tinha" not in medida


def test_o_singular(marcas):
    quem = marcas.admin_um
    for dias, n in ((60, 15), (50, 14)):
        camp = _campanha(quem)
        _abordar(quem, camp, 20, 3, dias=dias)
        _abordar(quem, camp, n, 2, angulo="receita", dias=dias)
    _contar(quem.ar)
    assert any(i["falta"].startswith('falta 1 em "') for i in _resumo(quem.ar)["andamento"])
    com = {"boas": 1, "empresas": 29, "taxa": "3,4%"}
    assert aprendizado._medida({"com": com, "faltam": 1}).endswith("Ainda é cedo para dizer: falta 1 empresa.")
    assert aprendizado._medida({"com": com, "faltam": 1}, "objecao").endswith("falta 1 conversa.")
    assert aprendizado._medida({"com": com, "faltam": 2}, "recusa").endswith("faltam 2 respostas.")
    assert aprendizado._medida({"marcadas": 1, "notas": 1}) == "o motivo foi marcado em 1 de 1 nota."


# ---------------------------------------------------------------- o que o Admin Master recomenda

def _deixa_recomendar(quem, boas) -> str:
    _duas_abordagens(quem, boas=boas)
    a = _um(quem.ar, "abordagem")
    _aprovar(quem, a.id)
    with sessao() as db:
        gravar_config_da_ar(db, quem.ar, aprendizado.COMPARTILHAR, "1")
    return a.chave


def test_recomendar_a_oposta_tira_a_que_estava(marcas):
    uma, outra = _deixa_recomendar(marcas.admin_um, (8, 2)), _deixa_recomendar(marcas.admin_dois, (2, 8))
    master = _master_dentro(marcas.um)
    with sessao() as db:
        terceira = db.execute(select(Tenant.id).where(Tenant.id.not_in([marcas.um, marcas.dois]))).scalars().first()
    try:
        assert "dizia o contrário" not in html.unescape(_recomendar(master, uma).text)
        with sessao() as db:  # a terceira marca aceitou
            aprendizado.decidir_recomendacao(db, db.get(Usuario, marcas.admin_um.id), terceira, uma, True)
        aviso = html.unescape(_recomendar(master, outra).text)
        assert f"porque dizia o contrário: {aprendizado._geral(uma)['frase']}" in aviso
        with sessao() as db:
            assert [o["chave"] for o in aprendizado.ler_config_json(db, aprendizado.OFERTAS, [])] == [outra]
        assert _para_a_ia(terceira) == ([], []) and _recomendacoes(terceira) == [outra]  # e decide sobre a nova
    finally:
        with sessao() as db:
            for a in db.execute(select(Aprendizado).where(Aprendizado.tenant_id == terceira, Aprendizado.do_sistema.is_(True))).scalars():
                db.delete(a)


@pytest.mark.parametrize("sim, primeiro, segundo", [
    ("1", "Recomendado.", "Já estava recomendado."), ("0", "Não é mais recomendado.", "Já não era recomendado.")])
def test_o_segundo_clique_no_painel_master_nao_e_erro(marcas, sim, primeiro, segundo):
    chave, master = _deixa_recomendar(marcas.admin_um, (8, 2)), _master_dentro(marcas.um)
    if sim == "0":
        _recomendar(master, chave)
    for aviso in (primeiro, segundo):
        pagina = html.unescape(_recomendar(master, chave, sim).text)
        assert aviso in pagina and "não pode mais ser recomendado" not in pagina


# ---------------------------------------------------------------- ao mesmo tempo

def test_quem_aprova_durante_as_contas_do_dia_nao_perde_a_aprovacao(marcas, monkeypatch):
    """As contas levam segundos, e o cartão aprovado nesse meio tempo já não aparecia nos números novos: era apagado."""
    quem, certo = marcas.admin_um, contas.fazer
    _duas_abordagens(quem)
    a = _um(quem.ar, "abordagem")
    for _ in range(2):  # empatou: o cartão ia sair da lista
        _abordar(quem, _campanha(quem), 40, 12, angulo="receita")
        _abordar(quem, _campanha(quem), 40, 4)

    def alguem_aprova(*args):
        feito = certo(*args)
        _aprovar(quem, a.id)
        return feito
    monkeypatch.setattr(contas, "fazer", alguem_aprova)
    with sessao() as db:
        assert aprendizado.recalcular(db, quem.ar) == []
    cartao = _aprovado(quem.ar)
    assert cartao["id"] == a.id and cartao["vale"]


@pytest.mark.skipif(motor.dialect.name != "postgresql", reason="o SQLite não espera: roda no ensaio, no PostgreSQL")
def test_duas_pessoas_aprovam_perguntas_opostas_no_mesmo_instante(marcas):
    quem = marcas.admin_um
    with sessao() as db:
        duas = [Aprendizado(tenant_id=quem.ar, chave=f"ab|{n}|{contas._codigo_da_pergunta(p)}", tipo="ab", titulo=p[:100],
                            sugestao=p, status="novo", firme=True, confianca=95, numeros="{}") for n, p in ((1, A), (2, B))]
        db.add_all(duas)
        db.flush()
        uma, outra = [a.id for a in duas]
    depois = threading.Thread(target=_aprovar, args=(quem, outra))
    with sessao() as db:
        aprendizado.decidir(db, db.get(Usuario, quem.id), quem.ar, uma, "aprovado")
        depois.start()
        depois.join(1)
        assert depois.is_alive()  # espera a primeira gravar
    depois.join(10)
    assert _aprovado(quem.ar)["id"] == outra  # e troca: vale a última
