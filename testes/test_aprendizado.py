"""O que cada marca aprende com os próprios resultados (app/aprendizado.py e app/aprendizado_contas.py) e o teste A/B da
pergunta final (pedidos da Maria em 23 e 24/12/2026): as contas e os enganos que elas descontam, a aprovação, a medida
depois dela, os quatro níveis (lead, campanha, marca, sistema), quem vê o quê e a separação entre as marcas."""
import html
import itertools
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select, update

from app import (agente, agente_instrucoes, aprendizado, aprendizado_contas as contas, campanhas, config, marca, memoria,
                 rotinas, sdr)
from app.banco import agora, gravar_config, gravar_config_da_ar, sessao
from app.modelos import (Aprendizado, Cadencia, Campanha, Categoria, Historico, Lead, MemoriaLead, Mensagem, MensagemWhatsApp,
                         Oportunidade, PassoCadencia, Tarefa, Tenant, Usuario)
from app.seguranca import resumir_senha
from conftest import SENHA, csrf_de
from test_agente import _logar, _master_dentro, _Sessao

NOME = "Aprendiz"
A, B = config.CTAS[0], config.CTAS[4]
DA_ABORDAGEM = "abordagem|parceiros|whatsapp|apresentacao"
_id_wl = itertools.count(88_000_000)


@pytest.fixture(scope="module")
def marcas(cliente):
    gente = {}
    with sessao() as db:
        for chave in ("um", "dois"):
            ar = Tenant(slug=f"aprende-{chave}", nome=f"Marca Aprende {chave}")
            db.add(ar)
            db.flush()
            marca.esquecer(ar.id)
            for perfil in ("admin", "vendedor"):
                u = Usuario(nome=f"{NOME} {perfil} {chave}", email=f"{perfil}.{chave}@aprende.exemplo.com.br", perfil=perfil,
                            senha_hash=resumir_senha(SENHA), tenant_id=ar.id)
                db.add(u)
                db.flush()
                gente[f"{perfil}_{chave}"] = SimpleNamespace(id=u.id, email=u.email, nome=u.nome, ar=ar.id)
    yield SimpleNamespace(**gente, um=gente["admin_um"].ar, dois=gente["admin_dois"].ar)
    with sessao() as db:
        db.execute(update(Usuario).where(Usuario.nome.startswith(NOME)).values(ativo=False))


@pytest.fixture(autouse=True)
def _limpo(marcas):
    def limpar():
        with sessao() as db:
            ars = [marcas.um, marcas.dois]
            for tabela in (Aprendizado, MemoriaLead, Mensagem, MensagemWhatsApp, Tarefa, Historico, Oportunidade, Lead,
                           Campanha, Cadencia):
                db.execute(delete(tabela).where(tabela.tenant_id.in_(ars)).execution_options(synchronize_session=False))
            for ar in ars:
                gravar_config_da_ar(db, ar, aprendizado.COMPARTILHAR, "0")
            gravar_config(db, aprendizado.OFERTAS, [])
    limpar()
    yield
    limpar()


def _campanha(quem, **campos) -> int:
    with sessao() as db:
        camp = Campanha(**{"nome": f"{NOME} campanha", "usuario_id": quem.id, "tenant_id": quem.ar, "status": "ativa",
                           "tipo": "parceiros", **campos})
        db.add(camp)
        db.flush()
        return camp.id


def _abordar(quem, camp, n, boas=0, recusas=0, robos=0, angulo="apresentacao", dias=20, corpo="Oi", hora=None,
             do_lead=None, canal="whatsapp", horas=5) -> list[int]:
    """`n` empresas novas com o 1º contato há `dias`: as primeiras responderam, as seguintes recusaram e depois os robôs."""
    quando = agora() - timedelta(days=dias)
    if hora is not None:
        quando = quando.replace(hour=hora, minute=10)
    leads = []
    with sessao() as db:
        for i in range(n):
            lead = Lead(**{"empresa": f"{NOME} {i}", "tenant_id": quem.ar, "vendedor_id": quem.id,
                           **(do_lead(i) if do_lead else {})})
            db.add(lead)
            db.flush()
            leads.append(lead.id)
            db.add(Mensagem(lead_id=lead.id, tenant_id=quem.ar, canal=canal, campanha_id=camp, angulo=angulo, usuario_id=quem.id,
                            corpo=corpo, criado_em=quando))
            if i < boas + recusas + robos:
                _responder(db, quem, lead.id, camp, quando + timedelta(hours=horas), canal=canal,
                           classe="SEM INTERESSE" if boas <= i < boas + recusas else "", robo=i >= boas + recusas)
    return leads


def _responder(db, quem, lead_id, camp, quando, classe="", robo=False, canal="whatsapp") -> None:
    """A resposta do lead a uma campanha, como o sistema registra."""
    db.add(Mensagem(lead_id=lead_id, tenant_id=quem.ar, canal=canal, campanha_id=camp, direcao="entrada", status="recebida",
                    corpo="resposta", criado_em=quando, modo="robo" if robo else "api"))
    if classe:
        db.add(Historico(lead_id=lead_id, tenant_id=quem.ar, tipo="resposta", descricao=f"Resposta ({classe}): resposta",
                         criado_em=quando))


def _contar(ar) -> list[Aprendizado]:
    with sessao() as db:
        assert aprendizado.recalcular(db, ar) == []
    with sessao() as db:
        linhas = db.execute(select(Aprendizado).where(Aprendizado.tenant_id == ar, Aprendizado.tipo != "resumo")
                            .order_by(Aprendizado.id)).scalars().all()
        for a in linhas:
            db.expunge(a)
        return linhas


def _duas_abordagens(quem, boas=(8, 2), n=20, **mais) -> None:
    for _ in range(2):  # precisa aparecer em duas campanhas
        camp = _campanha(quem)
        _abordar(quem, camp, n, boas[0], angulo="apresentacao", **mais)
        _abordar(quem, camp, n, boas[1], angulo="receita", **mais)


def _decidir(c, aid, situacao, ar):
    return c.post(f"/inteligencia/aprendizados/{aid}/{situacao}", data={
        "csrf": csrf_de(c.get("/minha-conta").text), "marca": str(ar)})


def _aprovar(quem, aid, situacao="aprovado", ha_dias=0) -> str:
    """Decide direto, sem a tela. Devolve o título do que saiu para este entrar."""
    with sessao() as db:
        a, trocado = aprendizado.decidir(db, db.get(Usuario, quem.id), quem.ar, aid, situacao)
        a.decidido_em -= timedelta(days=ha_dias)
        return trocado


def _um(ar, tipo) -> Aprendizado:
    [a] = [x for x in _contar(ar) if x.tipo == tipo]
    return a


def _resumo(ar) -> dict:
    with sessao() as db:
        return json.loads(db.execute(select(Aprendizado.numeros).where(
            Aprendizado.tenant_id == ar, Aprendizado.chave == "resumo")).scalar())


def _para_a_ia(ar) -> tuple[list, list]:
    with sessao() as db:
        return aprendizado.para_a_ia(db, ar)


def _pontos(*grupos) -> list[contas.Ponto]:
    """(lado, campanha, empresas, boas[, canais do 1º contato]), ..."""
    return [contas.Ponto(lado, i < boas, agora(), camp, canais="".join(canais)) for lado, camp, n, boas, *canais in grupos
            for i in range(n)]


def _achar(pontos, **regras):
    """O achado que apareceria na tela, já com os descontos do dia. None = nada que se possa dizer."""
    c = contas.Contas()
    contas._comparar(c, "abordagem", "x", "x", pontos, str, lambda a, b: {
        "titulo": f"{a.nome} trouxe mais", "onde": "Aqui", "sugestao": "Usar."}, **regras)
    contas._firmes(c)
    return next((a for a in c.achados.values() if a["confianca"] >= contas.INDICIO), None)


# ---------------------------------------------------------------- as contas e os enganos que elas descontam
def test_a_chance_de_ser_melhor():
    assert contas.chance_de_ser_melhor(5, 40, 5, 40) == pytest.approx(0.5)
    assert contas.chance_de_ser_melhor(16, 40, 4, 40) > 0.99
    assert contas.chance_de_ser_melhor(4, 40, 16, 40) < 0.01
    assert contas.chance_de_ser_menor_que(0, 200, 0.02) > 0.95 > contas.chance_de_ser_menor_que(5, 200, 0.02)


def test_a_campanha_boa_nao_faz_a_abordagem_parecer_boa():
    # "a" saiu quase toda na campanha que foi bem e "b" na que foi mal: dentro de cada uma, as duas deram igual
    enganosa = _pontos(("a", 1, 80, 32), ("b", 1, 20, 8), ("a", 2, 20, 1), ("b", 2, 80, 4))
    assert contas.chance_de_ser_melhor(33, 100, 12, 100) > 0.99 and _achar(enganosa) is None
    de_verdade = _pontos(("a", 1, 50, 25), ("b", 1, 50, 10), ("a", 2, 50, 10), ("b", 2, 50, 2))
    assert _achar(de_verdade)["firme"]


def test_campanhas_que_variam_muito_entre_si_nao_provam_nada():
    # cada campanha tem uma abordagem só. Aqui as de "a" foram de 0 a 60%: a diferença é da campanha
    variam = _pontos(("a", 1, 40, 24), ("a", 2, 40, 0), ("a", 3, 40, 6), ("b", 4, 40, 4), ("b", 5, 40, 3), ("b", 6, 40, 5))
    assert contas.chance_de_ser_melhor(30, 120, 12, 120) > 0.99 and _achar(variam) is None
    parecidas = _pontos(("a", 1, 40, 12), ("a", 2, 40, 11), ("a", 3, 40, 13), ("b", 4, 40, 4), ("b", 5, 40, 3), ("b", 6, 40, 5))
    assert _achar(parecidas)["firme"]


def test_so_se_comparam_empresas_que_receberam_pelos_mesmos_canais():
    """Quem recebe também o e-mail tem mais um jeito de responder: isso não é mérito do tom."""
    iguais = [(lado, 3 * n + i, 40, 4) for n, lado in enumerate("ab") for i in range(3)]
    pelos_dois = [("a", 10 + i, 80, 40, "dois") for i in range(3)]
    assert contas.chance_de_ser_melhor(132, 360, 12, 120) > 0.99 and _achar(_pontos(*iguais, *pelos_dois)) is None
    assert _achar(_pontos(*pelos_dois, *[("b", i, 80, 8, "whatsapp") for i in range(3)])) is None
    assert _achar(_pontos(*pelos_dois, *[("b", i, 80, 8, "dois") for i in range(3)]))["firme"]
    # os dois lados usaram os dois jeitos, mas "a" quase só o que traz mais: em cada jeito, os dois deram igual
    mais_de_um = [("a", 1, 200, 60, "dois"), ("a", 2, 40, 4, ""), ("b", 3, 40, 12, "dois"), ("b", 4, 200, 20, "")]
    assert contas.chance_de_ser_melhor(64, 240, 32, 240) > 0.99 and _achar(_pontos(*mais_de_um)) is None


def test_com_menos_de_tres_campanhas_de_cada_lado_e_so_indicio():
    # duas campanhas de cada lado, uma abordagem em cada: por maior que seja a diferença, pode ser delas
    a = _achar(_pontos(("a", 1, 80, 40), ("a", 2, 80, 40), ("b", 3, 80, 4), ("b", 4, 80, 4)))
    assert a["confianca"] == contas.FIRME - 1 and not a["firme"]


def test_a_confianca_desconta_as_comparacoes_do_dia_e_a_conta_refeita_todo_dia():
    def depois(ao_menos=0, **duvidas):
        c = contas.Contas(achados={k: {"teto": 99} for k in ("forte", "fraco")},
                          duvidas={**duvidas, **{f"nada{i}": 0.6 for i in range(8)}})
        contas._firmes(c, ao_menos=ao_menos)
        return c.achados
    a = depois(forte=0.001, fraco=0.02)
    assert (a["forte"]["confianca"], a["forte"]["firme"]) == (95, True)  # 0,1% de dúvida x 10 comparações x 5 revisões
    assert (a["fraco"]["confianca"], a["fraco"]["firme"]) == (50, False)
    assert depois(ao_menos=20, forte=0.001, fraco=0.02)["forte"]["confianca"] == 90  # metade das contas falhou hoje


def test_responder_mais_com_menos_interesse_leva_um_aviso():
    pontos = [contas.Ponto(lado, i < boas, agora(), camp, madura=True, interessou=i < quentes)
              for lado, boas, quentes in (("a", 20, 1), ("b", 8, 8)) for camp in (1, 2) for i in range(40)]
    assert "Responderam mais, mas com menos interesse: 2 de 80, contra 16 de 80." in _achar(pontos)["numeros"]["alerta"]


def test_o_aprovado_que_hoje_responde_menos_nao_diz_que_responderam_mais():
    pontos = [contas.Ponto(lado, i < boas, agora(), camp, madura=True, interessou=i < quentes)
              for lado, boas, quentes in (("a", 4, 1), ("b", 12, 10)) for camp in (1, 2) for i in range(40)]
    c = contas.Contas(decididos={"abordagem|x|a": (agora(), {})})
    contas._comparar(c, "abordagem", "x", "x", pontos, str, lambda a, b: {
        "titulo": f"{a.nome} trouxe mais", "onde": "Aqui", "sugestao": "Usar."})
    aprovado = c.conferidos["abordagem|x|a"]
    assert "8 de 80" in aprovado["texto"] and "24 de 80" in aprovado["texto"]
    assert "Responderam mais" not in (aprovado["numeros"].get("alerta") or "")


@pytest.mark.parametrize("chave, frase", [
    (DA_ABORDAGEM, 'Nas campanhas de parceria por WhatsApp: começar pela abordagem "'),
    ("hora|empresas_novas|whatsapp|09", "Nas campanhas de empresas novas (venda) por WhatsApp: dar preferência ao 1º contato "
                                        "das 9h às 11h."),
    ("canal|parceiros|dois", "Nas campanhas de parceria: usar o WhatsApp e o e-mail juntos no 1º contato."),
    ("intervalo|parceiros|3", "Nas campanhas de parceria: usar cadências com 3 dias entre o 1º e o 2º contato."),
    ("objecao|fornecedor_atual|segunda_opcao", 'Depois de "já tem fornecedor": oferecer-se como segunda opção.'),
    ("equipe|pergunta|com", "Nas conversas: terminar a primeira resposta com uma pergunta curta."),
    (f"pergunta|parceiros|{contas._codigo_da_pergunta(A)}", f'Nas campanhas de parceria: usar a pergunta final "{A}"')])
def test_a_recomendacao_geral_e_montada_so_com_textos_do_sistema(chave, frase):
    assert aprendizado._geral(chave)["frase"].startswith(frase)


@pytest.mark.parametrize("chave", [
    "segmento|parceiros|whatsapp|1", "abordagem|parceiros|whatsapp|1|apresentacao", "cadencia|parceiros|2", "ab|7|abc",
    f"pergunta|parceiros|{contas._codigo_da_pergunta('A pergunta que a marca escreveu?')}", "toque|parceiros|email|*",
    "recusa|parceiros|whatsapp|receita", "objecao|preco|condicoes", "notas||longa", "abordagem|parceiros|whatsapp|inventado"])
def test_o_que_e_so_da_marca_nao_vira_recomendacao(chave):
    assert aprendizado._geral(chave) is None


# ---------------------------------------------------------------- o que vem do banco
def test_a_melhor_abordagem_espera_aprovacao_com_os_numeros(marcas):
    _duas_abordagens(marcas.admin_um)
    a = _um(marcas.um, "abordagem")
    assert (a.chave, a.status, a.firme) == (DA_ABORDAGEM, "novo", True) and a.confianca >= contas.FIRME
    assert "trouxe mais" in a.titulo and "sempre" not in (a.titulo + a.sugestao).lower()  # o que aconteceu, e não uma lei
    assert "16 de 40" in a.texto and "4 de 40" in a.texto and "40,0%" in a.texto
    assert _para_a_ia(marcas.um) == ([], [])
    with sessao() as db:
        assert aprendizado.esperando(db, marcas.um) == 1
    assert _contar(marcas.dois) == []  # a outra marca não fica sabendo


@pytest.mark.parametrize("caso", ["poucas", "uma_campanha", "recentes", "recusas", "robos"])
def test_sem_dados_de_verdade_nao_ha_aprendizado(marcas, caso):
    quem = marcas.admin_um
    if caso == "poucas":
        _duas_abordagens(quem, n=10, boas=(6, 0))
    elif caso == "recentes":
        _duas_abordagens(quem, dias=3)
    elif caso == "uma_campanha":
        camp = _campanha(quem)
        _abordar(quem, camp, 40, 16)
        _abordar(quem, camp, 40, 4, angulo="receita")
    else:
        for _ in range(2):
            camp = _campanha(quem)
            _abordar(quem, camp, 20, 1, **{caso: 8})
            _abordar(quem, camp, 20, 1, angulo="receita")
            _abordar(quem, camp, 20, 5, angulo="encerramento", dias=2)  # há bastante resposta, mas ainda é cedo
    assert [a for a in _contar(marcas.um) if a.tipo == "abordagem"] == []


def test_horario_dia_tom_e_intervalo(marcas):
    quem, segunda = marcas.admin_um, agora().weekday() + 35
    with sessao() as db:
        cadencias = []
        for nome, dias in (("rápida 1", (1, 2, 9)), ("rápida 2", (1, 2, 5)), ("calma 1", (1, 6)), ("calma 2", (1, 6, 9))):
            c = Cadencia(nome=f"{NOME} {nome}", tenant_id=quem.ar)
            db.add(c)
            db.flush()
            db.add_all([PassoCadencia(cadencia_id=c.id, dia=d, canal="whatsapp", acao="x") for d in dias])
            cadencias.append(c.id)
    for n, cadencia in enumerate(cadencias):
        cedo = n in (0, 1)
        camp = _campanha(quem, cadencia_id=cadencia, tom="direto" if cedo else "consultivo")
        dias, hora, boas = (segunda, 10, 11) if cedo else (segunda - 1, 16, 2)
        leads = _abordar(quem, camp, 25, boas, hora=hora, dias=dias, horas=29)  # depois do 1º dia: antes, nenhum fez diferença
        with sessao() as db:
            for lead_id in leads[boas:]:  # o 2º contato saiu 1 ou 5 dias depois
                db.add(Mensagem(lead_id=lead_id, tenant_id=quem.ar, canal="whatsapp", campanha_id=camp, angulo="receita", corpo="Oi",
                                criado_em=(agora() - timedelta(days=dias - (1 if cedo else 5))).replace(hour=hora, minute=10)))
    achados = {x.tipo: x for x in _contar(marcas.um)}
    assert "das 9h às 11h" in achados["hora"].titulo and "periodo" not in achados  # a faixa já diz: não repete com "manhã"
    assert "segunda-feira" in achados["dia"].titulo and config.TONS["direto"] in achados["tom"].titulo
    assert "Esperar 1 dia até o 2º contato" in achados["intervalo"].titulo
    assert "entre quem não respondeu no 1º dia útil, 22 de 50" in achados["intervalo"].texto
    assert "22 de 50" in achados["hora"].texto and "4 de 50" in achados["hora"].texto
    assert not any(a.firme for a in achados.values())  # duas campanhas de cada lado: ainda pode ser delas


@pytest.mark.parametrize("primeiro, outro", [("whatsapp", "email"), ("email", "whatsapp")])
def test_quem_responde_logo_nao_faz_um_canal_sozinho_parecer_melhor(marcas, primeiro, outro):
    """O plano era WhatsApp e e-mail. Quem respondeu logo nem recebeu pelo outro canal: continua do lado "os dois"."""
    quem = marcas.admin_um
    for _ in range(3):
        camp = _campanha(quem)
        leads = _abordar(quem, camp, 40, 12, canal=primeiro, do_lead=lambda i: {
            "email": f"x{i}@exemplo.com.br", "whatsapp": f"8198877{i:04d}"})
        with sessao() as db:
            for i, lead_id in enumerate(leads):
                db.add(Tarefa(lead_id=lead_id, campanha_id=camp, tenant_id=quem.ar, usuario_id=quem.id, canal=outro,
                              angulo="apresentacao", acao="x", data=agora().date(), status="cancelada" if i < 12 else "feita"))
                if i >= 12:
                    db.add(Mensagem(lead_id=lead_id, tenant_id=quem.ar, canal=outro, campanha_id=camp, angulo="apresentacao",
                                    corpo="Oi", criado_em=agora() - timedelta(days=19)))
    with sessao() as db:
        assert {contas._canal_do_primeiro(c) for c in contas._casos(db, marcas.um)} == {"dois"}


def test_o_pedido_para_sair_e_da_campanha_que_ele_respondeu(marcas):
    """Respondeu bem a primeira campanha e pediu para sair na segunda: a primeira continua com a resposta boa."""
    quem = marcas.admin_um
    primeira, segunda = _campanha(quem), _campanha(quem, tipo="empresas_novas")
    [lead] = _abordar(quem, primeira, 1, 1, dias=60)
    with sessao() as db:
        depois = agora() - timedelta(days=30)
        db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal="whatsapp", campanha_id=segunda, angulo="venda_boas_vindas",
                        corpo="Oi", criado_em=depois))
        _responder(db, quem, lead, segunda, depois + timedelta(hours=1), "OPT-OUT")
        db.get(Lead, lead).opt_out, db.get(Lead, lead).opt_out_em = True, depois + timedelta(hours=1)
    with sessao() as db:
        assert {c.campanha: (contas._boa(c), c.recusou) for c in contas._casos(db, marcas.um)} == {
            primeira: (True, False), segunda: (False, True)}


def test_o_descadastro_pelo_link_do_email_e_da_ultima_campanha_que_falou_com_ele(marcas):
    quem = marcas.admin_um
    primeira, segunda = _campanha(quem), _campanha(quem, tipo="empresas_novas")
    [lead] = _abordar(quem, primeira, 1, dias=60, canal="email")
    with sessao() as db:
        db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal="email", campanha_id=segunda, angulo="venda_boas_vindas",
                        corpo="Oi", criado_em=agora() - timedelta(days=30)))
        db.get(Lead, lead).opt_out, db.get(Lead, lead).opt_out_em = True, agora() - timedelta(days=29)
    with sessao() as db:
        assert {c.campanha: c.saiu for c in contas._casos(db, marcas.um)} == {primeira: False, segunda: True}


def test_no_que_deu_ate_fechar_e_as_empresas_parecidas(marcas):
    quem = marcas.admin_um
    with sessao() as db:
        segmento = db.execute(select(Categoria).order_by(Categoria.id)).scalars().first()
        categoria, nome = segmento.id, segmento.nome
    camp = _campanha(quem)
    leads = _abordar(quem, camp, 30, 10, 2, dias=40, do_lead=lambda i: {"categoria_id": categoria})
    with sessao() as db:
        for i, campos in ((0, {"status": "assumida", "motivo": config.RESULTADOS_FECHADOS[0]}), (1, {"temperatura": "quente"})):
            db.add(Oportunidade(**{"lead_id": leads[i], "tenant_id": quem.ar, "criado_em": agora() - timedelta(days=35), **campos}))
        db.get(Lead, leads[2]).status = "Reunião"
        outro = Lead(empresa=f"{NOME} novo", tenant_id=quem.ar, vendedor_id=quem.id, categoria_id=categoria)
        db.add(outro)
        db.flush()
        outro = outro.id
    _contar(marcas.um)
    [f] = _resumo(marcas.um)["funil"]
    assert (f["empresas"], f["responderam"][0], f["interessadas"][0], f["qualificadas"][0], f["fecharam"][0]) == (30, 12, 3, 2, 1)
    assert (f["recusaram"], f["sairam"], f["sem_anotar"]) == (2, 0, 7)  # a que ainda está em Novas não falta anotar
    c = _logar(quem)
    assert f"12 de 30 do segmento {nome} responderam (40,0%) e 1 fechou" in html.unescape(c.get(f"/leads/{outro}").text)
    assert (f"das 12 do segmento {nome} que responderam, 3 mostraram interesse e 1 fechou"
            in html.unescape(c.get(f"/leads/{leads[5]}").text))  # este já respondeu
    assert "7 empresas responderam e ninguém anotou" in html.unescape(c.get("/inteligencia").text)
    with _Sessao(quem.id) as consultas:
        assert consultas.lead(outro)["empresas_parecidas"] == {
            "segmento": nome, "periodo": "campanhas de parceria dos últimos 180 dias", "abordadas": 30, "responderam": 12,
            "com_interesse": 3, "fecharam": 1}


def test_em_que_contato_respondem_e_o_toque_que_mais_faz_recusar(marcas):
    quem = marcas.admin_um
    camp = _campanha(quem)
    leads = _abordar(quem, camp, 60, 16, dias=45)
    with sessao() as db:  # o 2º toque, para quem não respondeu: 4 boas e 12 recusas
        for i, lead_id in enumerate(leads[16:]):
            quando = agora() - timedelta(days=35)
            db.add(Mensagem(lead_id=lead_id, tenant_id=quem.ar, canal="whatsapp", campanha_id=camp, angulo="encerramento",
                            usuario_id=quem.id, corpo="Oi", criado_em=quando))
            if i < 16:
                _responder(db, quem, lead_id, camp, quando + timedelta(hours=1), "OPT-OUT" if i >= 4 else "")
    a = _um(marcas.um, "recusa")
    assert config.ANGULOS["encerramento"] in a.titulo and "12 de 16 respostas" in a.texto and "0 de 16" in a.texto
    [t] = _resumo(marcas.um)["tentativas"]
    assert [(c["n"], c["empresas"], c["boas"], c["recusas"], c["ate_aqui"]) for c in t["contatos"]] == [
        (1, 60, 16, 0, "80%"), (2, 44, 4, 12, "100%")]


def test_o_canal_que_quase_nao_traz_resposta_aparece_uma_vez_so(marcas):
    quem = marcas.admin_um
    camp = _campanha(quem)
    _abordar(quem, camp, 180, canal="email")
    _abordar(quem, camp, 180, canal="email", angulo="receita")
    [a] = [x for x in _contar(marcas.um) if x.tipo == "toque"]  # e não um cartão por toque: o texto não tem culpa
    assert a.chave == "toque|parceiros|email|*" and a.firme and "0 de 360" in a.texto and "spam" in a.sugestao


def test_a_primeira_resposta_da_equipe_e_a_retomada(marcas):
    quem = marcas.admin_um
    fone = itertools.count(81977000000)
    leads = _abordar(quem, _campanha(quem), 70, 70, do_lead=lambda i: {"whatsapp": str(next(fone))})
    respondeu = agora() - timedelta(days=20) + timedelta(hours=5)
    with sessao() as db:
        numeros = {i: db.get(Lead, i).whatsapp for i in leads}

        def fala(lead, dele, texto, depois, **campos):
            db.add(MensagemWhatsApp(**{"id_wl": next(_id_wl), "telefone": numeros[lead], "tenant_id": quem.ar, "texto": texto,
                                       "direcao": "entrada" if dele else "saida", "status": "recebida" if dele else "enviada",
                                       "origem": "" if dele else "celular", "criado_em": respondeu + timedelta(**depois), **campos}))
        for i, lead in enumerate(leads):
            com_pergunta = i < 35
            fala(lead, True, "Resposta", {"seconds": 5})  # a mesma que o sistema registrou, achada pelo texto
            fala(lead, False, "Olá!", {"minutes": 1}, origem="sdr")  # a do sistema não é da equipe
            fala(lead, False, "Quantos certificados vocês emitem por mês?" if com_pergunta else "Segue a nossa tabela.", {"hours": 1})
            if i < 25 or 35 <= i < 42:
                fala(lead, True, "Uns 10", {"days": 1})
        fala(leads[-1], False, "Oi, ainda faz sentido?", {"days": 9})  # parada há mais de 3 dias: a equipe retomou e ela voltou
        fala(leads[-1], True, "Faz sim", {"days": 10})
        db.add(Oportunidade(lead_id=leads[0], tenant_id=quem.ar, status="assumida", motivo="Virou parceiro", assumida_em=agora(),
                            criado_em=respondeu))
    a = _um(marcas.um, "equipe")
    assert "Terminar com uma pergunta" in a.titulo and "25 de 35" in a.texto and "7 de 35" in a.texto and a.firme
    assert "Leads qualificados: 1, contra 0; fecharam: 1, contra 0." in a.texto
    assert "certificados vocês" not in a.texto + a.sugestao + a.numeros  # nada do que foi escrito fica guardado
    equipe = _resumo(marcas.um)["equipe"]
    assert (equipe["respostas"], equipe["seguiram"], equipe["retomadas"], equipe["voltaram"]) == (70, 32, 1, 1)
    assert (equipe["metade_em"], equipe["mais_de_um_dia"], equipe["atendidas"]) == ("1 hora", 0, 70)

    _aprovar(quem, a.id)  # o aprovado sobre conversa ajuda quem responde: em Oportunidades e na leitura da IA
    c = _logar(quem)
    assert "O que funciona nas conversas desta marca: 1" in html.unescape(c.get("/oportunidades").text)
    with sessao() as db:
        pedido = json.loads(memoria._pedido(db, db.get(Lead, leads[0]), None, []))
        assert pedido["o_que_funciona"] == [a.sugestao] == aprendizado.para_as_conversas(db, marcas.um)
        assert aprendizado.para_as_conversas(db, marcas.dois) == []


def test_o_jeito_de_responder_a_uma_objecao(marcas):
    """Das conversas que a IA leu ficam só códigos, contagens e o nome do produto que mais de um lead citou."""
    quem, tipo = marcas.admin_um, "fornecedor_atual"

    def leu(ar, jeito, situacao, produtos, dias=10):
        lead = Lead(empresa=f"{NOME} objeção", tenant_id=ar)
        db.add(lead)
        db.flush()
        db.add(MemoriaLead(lead_id=lead.id, tenant_id=ar, intencao="preco", produtos=json.dumps(produtos), objecoes=json.dumps([
            {"tipo": tipo, "abordagem": jeito, "situacao": situacao, "frase": "Já uso a do meu primo",
             "quando": f"{agora() - timedelta(days=dias):%Y-%m-%d %H:%M}"}])))
    with sessao() as db:
        for i in range(12):
            leu(quem.ar, "segunda_opcao", "superada" if i < 10 else "mantida", ["e-CNPJ A1", "e-cnpj a1"])
            leu(quem.ar, "condicoes", "superada" if i < 1 else "aberta", ["E-CNPJ A1"] if i < 3 else [])
            leu(quem.ar, "complementar", "aberta", [], dias=1)  # a de ontem ainda não teve tempo: não é fracasso
        leu(quem.ar, "", "aberta", ["o do escritório da Joana"])  # só um lead falou disso
        leu(marcas.dois, "condicoes", "superada", ["NF-e"])
    a = _um(marcas.um, "objecao")
    assert a.chave == f"objecao|{tipo}|segunda_opcao" and a.firme and "10 de 12 conversas" in a.texto and "1 de 12" in a.texto
    assert a.sugestao == 'Depois de "já tem fornecedor", oferecer-se como segunda opção.'
    resumo = _resumo(marcas.um)
    assert resumo["produtos"] == [{"nome": "e-CNPJ A1", "vezes": 15, "qualificadas": 0, "fecharam": 0}]
    assert resumo["objecoes"] == [{"nome": "Já tem fornecedor", "vezes": 37, "superadas": 11}]
    assert not any(x in json.dumps(resumo, ensure_ascii=False) + a.numeros for x in ("primo", "Joana"))
    assert "qualificados" not in a.texto  # ninguém ainda: nada a dizer
    with sessao() as db:
        for m in db.execute(select(MemoriaLead).where(MemoriaLead.tenant_id == quem.ar, MemoriaLead.objecoes.contains(
                "segunda_opcao")).limit(2)).scalars():
            db.add(Oportunidade(lead_id=m.lead_id, tenant_id=quem.ar, status="assumida", motivo="Vendeu"))
    assert _um(marcas.um, "objecao").texto.endswith("Leads qualificados: 2, contra 0; fecharam: 2, contra 0.")


def test_as_notas_do_agente_viram_um_ajuste_para_aprovar(marcas, monkeypatch):
    monkeypatch.setattr(agente, "notas_da_marca", lambda db, ar, **_: {"boas": 8, "ruins": 12, "motivos": {"longa": 9, "curta": 1}}
                        if ar == marcas.um else {"boas": 0, "ruins": 0, "motivos": {}})
    a = _um(marcas.um, "notas")
    assert a.firme and a.confianca == 0 and "9 de 20 notas" in a.texto
    _aprovar(marcas.admin_um, a.id)
    assert _para_a_ia(marcas.um) == ([contas.DAS_NOTAS["longa"][2]], []) and _contar(marcas.dois) == []


# ---------------------------------------------------------------- aprovar, medir e voltar atrás
def _depois_de_aprovar(marcas, com, sem, dias=10) -> dict:
    """Aprova a abordagem, manda mais empresas com ela (`com`) e com a outra (`sem`) e devolve o cartão do dia seguinte."""
    quem = marcas.admin_um
    _duas_abordagens(quem)
    _aprovar(quem, _um(marcas.um, "abordagem").id, ha_dias=15)
    camp = _campanha(quem)
    _abordar(quem, camp, *com, dias=dias)
    _abordar(quem, camp, *sem, dias=dias, angulo="receita")
    _contar(marcas.um)
    with sessao() as db:
        [cartao] = aprendizado.para_a_tela(db, marcas.um)["aprovados"]
    return cartao


def test_o_que_foi_aprovado_e_medido_com_o_que_saiu_depois(marcas):
    cartao = _depois_de_aprovar(marcas, (12, 6), (10, 1))
    assert cartao["medida"] == ("6 de 12 (50,0%) com esta escolha; 1 de 10 (10,0%) com as outras. Ainda é cedo para dizer: "
                                "faltam 18 empresas.")
    assert "Desde a aprovação:" in _logar(marcas.admin_um).get("/inteligencia").text


def test_os_numeros_confirmam_o_aprovado(marcas):
    cartao = _depois_de_aprovar(marcas, (40, 16), (40, 4))
    assert cartao["vale"] and cartao["medida"].endswith("com as outras. Os números confirmam.")


def test_o_aprovado_que_nao_se_confirma_sai_de_uso_ate_alguem_insistir(marcas):
    quem = marcas.admin_um
    cartao = _depois_de_aprovar(marcas, (40, 2), (40, 14))
    assert not cartao["vale"] and cartao["medida"].endswith("Os números não confirmam.") and _para_a_ia(marcas.um) == ([], [])
    c = _logar(quem)
    pagina = html.unescape(c.get("/inteligencia").text)
    assert "fora de uso" in pagina and "Usar mesmo assim" in pagina
    _decidir(c, cartao["id"], "aprovar", marcas.um)
    _contar(marcas.um)  # a conta do dia seguinte não tira de novo
    [frase], _ = _para_a_ia(marcas.um)
    assert cartao["sugestao"] in frase


def test_aprovado_vale_e_o_recusado_nao_volta(marcas):
    quem = marcas.admin_um
    _duas_abordagens(quem)
    a = _um(marcas.um, "abordagem")
    _aprovar(quem, a.id, "recusado")
    assert [x.status for x in _contar(marcas.um) if x.tipo == "abordagem"] == ["recusado"]
    with sessao() as db:
        assert aprendizado.esperando(db, marcas.um) == 0
    _aprovar(quem, a.id)
    [frase], _ = _para_a_ia(marcas.um)
    assert frase.startswith(a.sugestao) and a.texto in frase and "Números de" in frase and _para_a_ia(marcas.dois) == ([], [])
    with sessao() as db:
        assert aprendizado.para_a_campanha(db, marcas.um)["avisos"][0]["sugestao"] == a.sugestao
        assert aprendizado.para_a_campanha(db, marcas.dois)["avisos"] == []


def test_aprovar_outra_opcao_da_mesma_comparacao_troca_a_que_valia(marcas):
    quem = marcas.admin_um
    _duas_abordagens(quem, dias=150)
    antes = _um(marcas.um, "abordagem")
    _aprovar(quem, antes.id, ha_dias=100)
    for _ in range(3):  # os números viraram
        camp = _campanha(quem)
        _abordar(quem, camp, 60, 30, angulo="receita")
        _abordar(quem, camp, 60, 3)
    achados = {x.chave: x for x in _contar(marcas.um) if x.tipo == "abordagem"}
    nova = achados["abordagem|parceiros|whatsapp|receita"]
    assert nova.status == "novo" and not achados[antes.chave].vale
    r = _decidir(_logar(quem), nova.id, "aprovar", marcas.um)
    assert f'Ele entra no lugar de "{antes.titulo}"' in html.unescape(r.text)
    with sessao() as db:
        assert [a["id"] for a in aprendizado.para_a_tela(db, marcas.um)["aprovados"]] == [nova.id]


def test_o_indicio_nao_chama_ninguem_mas_da_para_usar(marcas):
    quem = marcas.admin_um
    _duas_abordagens(quem, boas=(6, 2))
    a = _um(marcas.um, "abordagem")
    assert contas.INDICIO <= a.confianca < contas.FIRME and not a.firme
    c = _logar(quem)
    with sessao() as db:
        assert aprendizado.esperando(db, marcas.um) == 0
    pagina = c.get("/inteligencia").text
    assert "Usar mesmo assim" in pagina and "Aprovar esta melhoria?" not in pagina and "Ver e decidir" not in c.get("/").text
    _decidir(c, a.id, "aprovar", marcas.um)
    [frase], _ = _para_a_ia(marcas.um)
    assert "indício" in frase


def test_a_parte_que_falha_fica_como_estava_e_as_outras_saem(marcas, monkeypatch):
    quem = marcas.admin_um
    _duas_abordagens(quem)
    a = _um(marcas.um, "abordagem")
    funil = _resumo(marcas.um)["funil"]

    def quebrar(*_):
        raise ValueError("de propósito")
    certos = contas.BLOCOS
    monkeypatch.setattr(contas, "BLOCOS", (("campanhas", quebrar, *certos[0][2:]), *certos[1:]))
    with sessao() as db:
        assert aprendizado.recalcular(db, marcas.um) == ["campanhas"]
    with sessao() as db:
        assert db.get(Aprendizado, a.id).firme  # não foi apagado
    resumo = _resumo(marcas.um)
    assert resumo["funil"] == funil and resumo["falhas"] == ["campanhas"] and resumo["toques"]
    assert "Hoje não deu para conferir: campanhas" in html.unescape(_logar(quem).get("/inteligencia").text)
    with pytest.raises(RuntimeError, match=f"marca {marcas.um}: campanhas"):
        aprendizado.cuidar()  # tenta de novo na próxima hora, e a rotina conta a falha
    monkeypatch.setattr(contas, "BLOCOS", certos)
    assert aprendizado.cuidar() >= 1 and _resumo(marcas.um)["falhas"] == []


def test_uma_vez_por_dia_no_relogio(marcas):
    rotinas._aprendizados()
    assert aprendizado.cuidar() == 0


# ---------------------------------------------------------------- os quatro níveis
def test_a_memoria_da_campanha_e_so_dela(marcas):
    quem = marcas.admin_um
    cid = _campanha(quem)
    _abordar(quem, cid, 20, 12, hora=10)
    _abordar(quem, cid, 20, 1, hora=16)
    pagina = html.unescape(_logar(quem).get(f"/campanhas/{cid}").text)
    assert "O que esta campanha já mostrou" in pagina and "das 9h às 11h trouxe mais resposta" in pagina
    with _Sessao(quem.id) as c:
        dela = c.campanha(cid)
    assert "12 de 20" in dela["o_que_so_esta_campanha_mostrou"][0]["numeros"]
    assert dela["resultado_ate_hoje"]["empresas_abordadas"] == 40 and dela["resultado_ate_hoje"]["responderam"] == "13 (32,5%)"
    assert [a for a in _contar(marcas.um) if a.tipo == "hora"] == []  # uma campanha só não vira regra da marca


def test_a_campanha_abre_mesmo_se_as_contas_derem_erro(marcas, monkeypatch):
    cid = _campanha(marcas.admin_um)
    _abordar(marcas.admin_um, cid, 5, 2)
    monkeypatch.setattr(contas, "da_campanha", lambda *_: 1 / 0)
    r = _logar(marcas.admin_um).get(f"/campanhas/{cid}")
    assert r.status_code == 200 and "O que esta campanha já mostrou" not in html.unescape(r.text)


def _compartilhar(c, sim, ar):
    return c.post("/inteligencia/compartilhar", data={
        "csrf": csrf_de(c.get("/minha-conta").text), "marca": str(ar), "sim": sim})


def _recomendar(c, chave, sim="1"):
    return c.post("/master/recomendacoes", data={"csrf": csrf_de(c.get("/minha-conta").text), "chave": chave, "sim": sim})


def _responder_a_recomendacao(c, chave, sim, ar):
    return c.post("/inteligencia/recomendacoes", data={
        "csrf": csrf_de(c.get("/minha-conta").text), "marca": str(ar), "chave": chave, "sim": sim})


def _recomendada(marcas) -> Aprendizado:
    """A marca um aprendeu, aprovou e deixa aproveitar; o Admin Master recomendou a todas."""
    _duas_abordagens(marcas.admin_um)
    a = _um(marcas.um, "abordagem")
    _aprovar(marcas.admin_um, a.id)
    with sessao() as db:
        gravar_config_da_ar(db, marcas.um, aprendizado.COMPARTILHAR, "1")
        db.flush()
        master = db.execute(select(Usuario).where(Usuario.master.is_(True))).scalars().first()
        assert aprendizado.recomendar(db, master, a.chave, True)
    return a


def _recomendacoes(ar) -> list[str]:
    with sessao() as db:
        return [r["chave"] for r in aprendizado.recomendacoes(db, ar)]


def test_o_admin_master_so_recomenda_o_que_a_marca_deixa(marcas):
    quem, frase = marcas.admin_um, aprendizado._geral(DA_ABORDAGEM)["frase"]
    _duas_abordagens(quem)
    a = _um(marcas.um, "abordagem")
    master, admin = _master_dentro(marcas.um), _logar(quem)
    _decidir(admin, a.id, "aprovar", marcas.um)
    assert frase not in html.unescape(master.get("/master").text)  # aprovado, mas a marca não ligou
    assert "Isto não pode mais ser recomendado" in html.unescape(_recomendar(master, a.chave).text)
    assert _compartilhar(_logar(marcas.vendedor_um), "1", marcas.um).status_code == 403
    assert "sem dizer de quem veio" in html.unescape(_compartilhar(admin, "1", marcas.um).text)
    assert _recomendar(admin, a.chave).status_code == 404  # nem a administradora da marca
    pagina = html.unescape(master.get("/master").text)
    assert frase in pagina and "Recomendar a todas" in pagina
    assert "Recomendado." in html.unescape(_recomendar(master, a.chave).text)
    assert _recomendacoes(marcas.dois) == [a.chave] and _recomendacoes(marcas.um) == []  # quem já usa não recebe


def test_a_recomendacao_chega_sem_numeros_e_so_vale_se_a_marca_aceitar(marcas):
    a = _recomendada(marcas)
    c = _logar(marcas.admin_dois)
    pagina = html.unescape(c.get("/inteligencia").text)
    assert "recomendação do sistema" in pagina and "Usar nesta marca" in pagina and "Ver e decidir" in c.get("/").text
    with _Sessao(marcas.admin_dois.id) as consultas:
        numeros = consultas.numeros()["o_que_os_resultados_mostram"]
    for texto in (pagina, json.dumps(numeros, ensure_ascii=False)):
        assert "16 de 40" not in texto and "Aprende um" not in texto
    assert _para_a_ia(marcas.dois) == ([], [])  # ainda não vale
    _responder_a_recomendacao(c, a.chave, "1", marcas.um)  # a tela era de outra marca
    assert _para_a_ia(marcas.dois) == ([], [])

    assert "Aprovado." in html.unescape(_responder_a_recomendacao(c, a.chave, "1", marcas.dois).text)
    frase = aprendizado._geral(a.chave)["frase"]
    assert _para_a_ia(marcas.dois) == ([], [frase]) and _recomendacoes(marcas.dois) == []
    with _Sessao(marcas.admin_dois.id) as consultas:
        regras = agente_instrucoes.da_marca(consultas.db, marcas.dois, marca.da_ar(consultas.db, marcas.dois),
                                            agente.ajustes_da_marca(consultas.db, marcas.dois))
    assert "## Recomendações gerais do sistema" in regras and frase in regras and "O que a marca já aprendeu" not in regras
    assert "(recomendação do sistema)" in html.unescape(c.get("/campanhas/nova").text)
    _contar(marcas.dois)  # sem números próprios, a conta do dia não apaga nem inventa nada
    assert _para_a_ia(marcas.dois) == ([], [frase])

    _duas_abordagens(marcas.admin_dois)  # e quando os números dela chegam, passa a ser um aprendizado dela
    _contar(marcas.dois)
    [propria], gerais = _para_a_ia(marcas.dois)
    assert "16 de 40" in propria and gerais == []


def test_a_recomendacao_recusada_nao_volta(marcas):
    a = _recomendada(marcas)
    c = _logar(marcas.admin_dois)
    assert "Está em Recusados" in html.unescape(_responder_a_recomendacao(c, a.chave, "0", marcas.dois).text)
    _contar(marcas.dois)
    assert _recomendacoes(marcas.dois) == [] and _para_a_ia(marcas.dois) == ([], [])
    assert "Esta recomendação não vale mais" in html.unescape(_responder_a_recomendacao(c, a.chave, "1", marcas.dois).text)


@pytest.mark.parametrize("caso", ["parou_de_usar", "desligou", "suspensa", "sem_conferir"])
def test_a_recomendacao_cai_quando_ninguem_mais_a_sustenta(marcas, caso):
    a = _recomendada(marcas)
    _responder_a_recomendacao(_logar(marcas.admin_dois), a.chave, "1", marcas.dois)
    try:
        if caso == "desligou":
            _compartilhar(_logar(marcas.admin_um), "0", marcas.um)
        with sessao() as db:
            if caso == "parou_de_usar":
                aprendizado.decidir(db, db.get(Usuario, marcas.admin_um.id), marcas.um, a.id, "recusado")
            elif caso == "suspensa":
                db.get(Tenant, marcas.um).situacao = "suspensa"
            elif caso == "sem_conferir":
                db.get(Aprendizado, a.id).atualizado_em = agora() - timedelta(days=31)
        with sessao() as db:
            aprendizado.conferir_recomendacoes(db)
        assert _para_a_ia(marcas.dois) == ([], [])  # quem usava para de usar, até alguém dela decidir manter
        with sessao() as db:
            [cartao] = aprendizado.para_a_tela(db, marcas.dois)["aprovados"]
        assert cartao["do_sistema"] and not cartao["vale"]
        _aprovar(marcas.admin_dois, cartao["id"])
        with sessao() as db:
            aprendizado.conferir_recomendacoes(db)
        assert _para_a_ia(marcas.dois) == ([], [cartao["titulo"]])
    finally:
        with sessao() as db:
            db.get(Tenant, marcas.um).situacao = "ativa"


@pytest.mark.parametrize("caso", ["escolheu_outra", "desmentem", "descobriu_sozinha"])
def test_a_recomendacao_nao_compete_com_o_que_a_marca_ja_sabe(marcas, caso):
    a, outro = _recomendada(marcas), marcas.admin_dois
    assert _recomendacoes(marcas.dois) == [a.chave]
    _duas_abordagens(outro, boas=(8, 2) if caso == "descobriu_sozinha" else (2, 8))
    dela = _um(marcas.dois, "abordagem")
    if caso == "escolheu_outra":
        _aprovar(outro, dela.id)
    assert _recomendacoes(marcas.dois) == []


# ---------------------------------------------------------------- as telas
def test_so_quem_pode_decide_e_so_na_propria_marca(marcas):
    _duas_abordagens(marcas.admin_um)
    a = _um(marcas.um, "abordagem")
    vendedor, admin = _logar(marcas.vendedor_um), _logar(marcas.admin_um)
    pagina = html.unescape(vendedor.get("/inteligencia").text)
    assert a.titulo in pagina and "Aprovar esta melhoria?" not in pagina and "Dividir com as outras marcas" not in pagina
    assert _decidir(vendedor, a.id, "aprovar", marcas.um).status_code == 403
    outra = _logar(marcas.admin_dois)
    assert a.titulo not in html.unescape(outra.get("/inteligencia").text)
    _decidir(outra, a.id, "aprovar", marcas.dois)
    _decidir(admin, a.id, "aprovar", marcas.dois)  # a tela era de outra marca
    with sessao() as db:
        assert db.get(Aprendizado, a.id).status == "novo"
    assert "Aprovar esta melhoria?" in admin.get("/inteligencia").text and "Ver e decidir" in admin.get("/").text
    assert "Aprovado. O agente do balão passa a sugerir" in html.unescape(_decidir(admin, a.id, "aprovar", marcas.um).text)
    assert "Ver e decidir" not in admin.get("/").text
    assert a.sugestao in html.unescape(admin.get("/campanhas/nova").text)
    with _Sessao(marcas.admin_um.id) as c:
        [em_uso] = c.numeros()["o_que_os_resultados_mostram"]["aprovados_em_uso"]
    assert em_uso["titulo"] == a.titulo
    assert "80 empresas comparadas, esta opção deu certo em 40,0%, conferido em" in em_uso["confianca"]


def test_a_nova_campanha_marca_as_opcoes_aprovadas(marcas):
    quem = marcas.admin_um
    with sessao() as db:
        contabil = db.execute(select(Categoria).where(Categoria.codigo == "contabil")).scalars().one().id
        cadencia = campanhas.cadencia_sdr(db).id
        for chave in ("tom|parceiros|direto", "canal|parceiros|whatsapp", f"segmento|parceiros|whatsapp|{contabil}",
                      f"cadencia|parceiros|{cadencia}", f"pergunta|parceiros|{contas._codigo_da_pergunta(B)}",
                      "hora|renovacao|whatsapp|09"):
            db.add(Aprendizado(tenant_id=quem.ar, chave=chave, tipo=chave.split("|")[0], titulo=chave, sugestao=f"Use {chave}.",
                               status="aprovado", decidido_em=agora()))
        db.flush()
        aprendeu = aprendizado.para_a_campanha(db, marcas.um)
    assert aprendeu["selos"] == {"tom": {"direto"}, "canal": {"whatsapp"}, "segmento": {str(contabil)}, "cadencia": {str(cadencia)}}
    assert aprendeu["pergunta"] == B and len(aprendeu["avisos"]) == 5  # o da Renovação não é desta tela
    pagina = html.unescape(_logar(quem).get("/campanhas/nova").text)
    assert pagina.count("💡 aprovado na Inteligência") == 4 and pagina.count("💡 aprovada na Inteligência") == 1
    assert "💡 aprovad" not in html.unescape(_logar(marcas.admin_dois).get("/campanhas/nova").text)


# ---------------------------------------------------------------- o teste A/B
def test_a_metade_do_teste_e_certa_e_sempre_a_mesma():
    leads = list(range(100, 141))
    metade = sdr.metade_do_teste(7, leads)
    assert len(metade) == 20 and metade == sdr.metade_do_teste(7, leads[::-1]) and metade != sdr.metade_do_teste(8, leads)
    assert 0 < sum(i % 2 for i in metade) < 20  # não segue o número do lead


def test_a_nova_campanha_guarda_as_duas_perguntas(marcas, monkeypatch):
    monkeypatch.setattr(campanhas, "gerar_em_segundo_plano", lambda cid: None)
    c = _logar(marcas.admin_um)
    pagina = c.get("/campanhas/nova").text
    assert 'name="teste_ab"' in pagina
    dados = {"csrf": csrf_de(pagina), "base": "receita", "estado": "PE", "cidade": "Recife", "categorias": ["contabil"],
             "quantidade": "20", "tom": "consultivo", "cta": A, "envio_html": "texto", "nome": f"{NOME} teste",
             "canais": ["whatsapp"], "objetivo": "Encontrar parceiros", "teste_ab": "1"}
    for ruim in ({"cta_b": A}, {"cta_b": ""}, {"cta": "", "cta_b": B}, {"cta": config.CTA_VARIAR, "cta_b": B}):
        assert "escolha duas perguntas finais diferentes" in html.unescape(c.post("/campanhas/nova", data={**dados, **ruim}).text)
    r = c.post("/campanhas/nova", data={**dados, "cta_b": "__minha__", "cta_b_livre": "Vocês indicam alguém hoje?"})
    with sessao() as db:
        camp = db.get(Campanha, int(r.url.path.split("/")[-1]))
        assert (camp.cta, camp.cta_b, camp.tenant_id) == (A, "Vocês indicam alguém hoje?", marcas.um)


def test_cada_metade_recebe_a_sua_pergunta(marcas):
    quem = marcas.admin_um
    cid = _campanha(quem, status="gerando", cta=A, cta_b=B, canais="whatsapp")
    with sessao() as db:
        leads = [Lead(empresa=f"{NOME} Contábil {i}", whatsapp=f"8198811{i:04d}", tenant_id=quem.ar, vendedor_id=quem.id)
                 for i in range(6)]
        db.add_all(leads)
        db.flush()
        ids = [lead.id for lead in leads]
    assert campanhas.etapa_gerar(cid, None, {"fase": "mensagens", "escolhidos": ids, "textos": {}}, float("inf"))
    with sessao() as db:
        textos = {t.lead_id: t.mensagem for t in db.execute(select(Tarefa).where(
            Tarefa.campanha_id == cid, Tarefa.angulo == "apresentacao")).scalars()}
    com_b = sdr.metade_do_teste(cid, ids)
    assert len(textos) == 6 and all((B if i in com_b else A) in texto for i, texto in textos.items())


def test_o_resultado_do_teste_aparece_na_campanha_e_na_inteligencia(marcas):
    quem = marcas.admin_um
    cid = _campanha(quem, cta=A, cta_b=B)
    _abordar(quem, cid, 30, 3, corpo=f"Oi!\n\n{A}")
    _abordar(quem, cid, 30, 12, corpo=f"Oi!\n\n{B}")
    a = _um(marcas.um, "ab")
    assert B in a.titulo and a.campanha_id == cid and "12 de 30" in a.texto and "3 de 30" in a.texto
    c = _logar(quem)
    pagina = html.unescape(c.get(f"/campanhas/{cid}").text)
    assert "teste A/B" in pagina and "B ⭐" in pagina and a.titulo in pagina
    _decidir(c, a.id, "aprovar", marcas.um)
    with sessao() as db:
        assert aprendizado.para_a_campanha(db, marcas.um)["pergunta"] == B
    assert "💡 aprovada na Inteligência" in html.unescape(c.get("/campanhas/nova").text)


def test_o_teste_so_diz_quem_ganhou_quando_todas_tiveram_os_7_dias(marcas):
    quem = marcas.admin_um
    cid = _campanha(quem, cta=A, cta_b=B)
    _abordar(quem, cid, 40, 3, corpo=f"Oi!\n\n{A}")
    _abordar(quem, cid, 40, 20, corpo=f"Oi!\n\n{B}")
    [nova] = _abordar(quem, cid, 1, corpo=f"Oi!\n\n{A}", dias=2)
    assert [a for a in _contar(marcas.um) if a.tipo == "ab"] == []
    c = _logar(quem)
    assert "Resultado parcial" in html.unescape(c.get(f"/campanhas/{cid}").text)
    with sessao() as db:
        db.execute(update(Mensagem).where(Mensagem.lead_id == nova).values(criado_em=agora() - timedelta(days=8)))
    assert "B ⭐" in html.unescape(c.get(f"/campanhas/{cid}").text) and B in _um(marcas.um, "ab").titulo
