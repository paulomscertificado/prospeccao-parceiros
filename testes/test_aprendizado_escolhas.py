"""O que conta como resposta, recusa e interesse no aprendizado (app/aprendizado_contas.py), a recomendação e o aprovado que
mudam de situação, a mensagem da IA contra a da pessoa e o que chega ao agente (revisão de 24/12/2026)."""
import html
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, event, select, update

from app import (agente_ia, agente_instrucoes, aprendizado, aprendizado_contas as contas, config, email_validacao, leads_servico,
                 memoria, score, sdr)
from app.banco import FabricaSessao, agora, gravar_config, gravar_config_da_ar, sessao, usar_config_da_ar
from app.integracoes import email_smtp
from app.leads_servico import registrar_opt_out
from app.modelos import (Aprendizado, ConfiguracaoAR, Historico, Lead, MemoriaLead, Mensagem, MensagemWhatsApp, Oportunidade,
                         Tarefa, Tenant, Usuario)
from conftest import csrf_de
from test_agente import _logar
from test_aprendizado import (A, DA_ABORDAGEM, _abordar, _aprovar, _campanha, _contar, _decidir, _duas_abordagens,  # noqa: F401
                              _id_wl, _limpo, _para_a_ia, _recomendacoes, _recomendada, _responder, _responder_a_recomendacao,
                              _resumo, _um, marcas)
from test_memoria import VAZIO

DE_ROBO = "Clínica Sol agradece sua mensagem. Não estamos disponíveis no momento, mas responderemos assim que possível."
DEVOLVIDO = "** Endereço não encontrado ** Sua mensagem não foi entregue a contato@exemplo.com.br porque o endereço não existe."


@pytest.fixture(scope="module")
def cliente(cliente):
    """As marcas são as de test_aprendizado.py, criadas de novo no mesmo banco: o slug e o e-mail são únicos."""
    def soltar():
        with sessao() as db:
            for t in db.execute(select(Tenant).where(Tenant.slug.startswith("aprende-"))).scalars():
                t.slug = f"antiga-{t.id}"
            for u in db.execute(select(Usuario).where(Usuario.email.endswith("@aprende.exemplo.com.br"))).scalars():
                u.email = f"antigo.{u.id}@exemplo.com.br"
    soltar()
    yield cliente
    soltar()


def _escreveu(quem, lead_id, texto, ha_dias) -> dict:
    """O lead respondeu há `ha_dias`, pelo caminho de verdade (classe, situação do lead, oportunidade)."""
    with sessao() as db:
        usar_config_da_ar(db, quem.ar)
        feito = sdr.processar_resposta(db, db.get(Lead, lead_id), texto, "whatsapp")
        db.flush()
        for tabela in (Mensagem, Historico, Oportunidade):
            db.execute(update(tabela).where(tabela.lead_id == lead_id, tabela.criado_em >= agora() - timedelta(minutes=5)).values(
                criado_em=agora() - timedelta(days=ha_dias)).execution_options(synchronize_session=False))
        return feito


def _caso(quem, lead_id, camp=None) -> contas.Caso:
    with sessao() as db:
        [c] = [c for c in contas._casos(db, quem.ar) if c.lead == lead_id and camp in (None, c.campanha)]
        return c


def _no_que_deu(c) -> tuple:
    return contas._boa(c), c.recusou, c.interessou


# ---------------------------------------------------------------- resposta, recusa e interesse

@pytest.mark.parametrize("motivo, texto", [
    ("Fora do perfil", "Pode explicar como funciona?"),
    ("Não é a pessoa certa / contato errado", "Pode explicar como funciona?"),
    ("Não é a pessoa certa / contato errado", "Aqui não é escritório, você errou o número.")])
def test_quem_a_equipe_nao_queria_nao_e_recusa_nem_boa_resposta(marcas, motivo, texto):
    quem = marcas.admin_um
    dele, _ = _abordar(quem, _campanha(quem), 2)
    op = _escreveu(quem, dele, texto, 19)["oportunidade_id"]
    c = _logar(quem)
    c.post("/oportunidades/descartar-varias", data={"csrf": csrf_de(c.get("/minha-conta").text), "motivo": motivo, "ids": str(op)})
    assert _no_que_deu(_caso(quem, dele)) == (False, False, False)
    _contar(quem.ar)
    r = _resumo(quem.ar)
    assert [r["funil"][0][k] for k in ("recusaram", "sairam", "sem_anotar")] == [0, 0, 0]
    assert r["funil"][0]["responderam"][0] == 1 and [(t["boas"], t["recusas"]) for t in r["toques"]] == [(0, 0)]


@pytest.mark.parametrize("texto", ["Não tenho interesse", "SAIR"])
def test_a_recusa_a_uma_campanha_nao_muda_a_resposta_a_outra(marcas, texto):
    quem = marcas.admin_um
    primeira, segunda = _campanha(quem), _campanha(quem, tipo="empresas_novas")
    [lead] = _abordar(quem, primeira, 1, dias=60)
    _escreveu(quem, lead, "Pode explicar como funciona?", 59)
    with sessao() as db:
        db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal="whatsapp", campanha_id=segunda, angulo="novas", corpo="Oi",
                        criado_em=agora() - timedelta(days=20)))
    _escreveu(quem, lead, texto, 19)
    assert _no_que_deu(_caso(quem, lead, primeira)) == (True, False, True)
    assert _no_que_deu(_caso(quem, lead, segunda)) == (False, True, False)


def test_quem_disse_nao_e_depois_quis_conta_como_interesse(marcas):
    quem = marcas.admin_um
    mudou, saiu = _abordar(quem, _campanha(quem), 2)
    _escreveu(quem, mudou, "Não temos interesse, obrigado.", 19)
    assert _no_que_deu(_caso(quem, mudou)) == (False, True, False)
    _escreveu(quem, mudou, "Conversei com meu sócio e mudamos de ideia. Quanto custa?", 18)
    assert _no_que_deu(_caso(quem, mudou)) == (True, False, True)
    _escreveu(quem, saiu, "SAIR", 19)  # o pedido para sair continua valendo
    _escreveu(quem, saiu, "Quanto custa?", 18)
    assert _caso(quem, saiu).recusou


def test_a_venda_fica_mesmo_que_ele_recuse_outra_oferta_depois(marcas):
    """Comprou há 50 dias e, há 5, não quis outra coisa: a venda foi da campanha. Corrigir o mesmo cartão muda a conta."""
    quem = marcas.admin_um
    [lead] = _abordar(quem, _campanha(quem), 1, 1, dias=60)
    with sessao() as db:
        db.add(MemoriaLead(lead_id=lead, tenant_id=quem.ar))
        for motivo, dias in (("Vendeu", 50), (config.RESULTADO_NAO_QUIS, 5), (config.MOTIVO_JA_RENOVOU, 2)):
            db.add(Oportunidade(lead_id=lead, tenant_id=quem.ar, status="assumida", motivo=motivo, temperatura="morna",
                                criado_em=agora() - timedelta(days=dias), assumida_em=agora() - timedelta(days=dias)))
    c = _caso(quem, lead)
    with sessao() as db:
        assert c.fechou and not c.recusou and contas._no_que_deram(db, quem.ar) == ({lead}, {lead})
        db.execute(update(Oportunidade).where(Oportunidade.lead_id == lead, Oportunidade.motivo == "Vendeu").values(
            motivo=config.RESULTADO_NAO_QUIS))
    c = _caso(quem, lead)
    with sessao() as db:
        assert not c.fechou and contas._no_que_deram(db, quem.ar) == (set(), set())


def test_quem_pediu_para_sair_depois_do_descarte_conta_como_saida(marcas):
    """"Fora do perfil" não é recusa dele, mas o SAIR que veio depois é."""
    quem = marcas.admin_um
    [lead] = _abordar(quem, _campanha(quem), 1)
    op = _escreveu(quem, lead, "Pode explicar como funciona?", 19)["oportunidade_id"]
    c = _logar(quem)
    c.post(f"/oportunidades/{op}/descartar", data={"csrf": csrf_de(c.get("/minha-conta").text), "motivo": "Fora do perfil"})
    _escreveu(quem, lead, "SAIR", 18)
    _contar(quem.ar)
    [f] = _resumo(quem.ar)["funil"]
    assert (f["recusaram"], f["sairam"]) == (0, 1)  # quem pediu para sair é contado à parte


@pytest.mark.parametrize("status, deu", [("Reunião", (True, False)), ("Perdido", (False, True))])
def test_a_conversa_continua_sendo_da_campanha_depois_que_a_equipe_escreve_por_fora(marcas, status, deu):
    """A pessoa copiou a mensagem na ficha, sem campanha: a resposta seguinte dele também fica sem campanha."""
    quem = marcas.admin_um
    [lead] = _abordar(quem, _campanha(quem), 1, do_lead=lambda _: {"whatsapp": "81955550002"})
    _escreveu(quem, lead, "Pode explicar como funciona?", 19)
    c = _logar(quem)
    r = c.post("/api/mensagens/registrar", json={"lead_id": lead, "canal": "whatsapp", "texto": "Claro! Funciona assim."},
               headers={"X-CSRF-Token": csrf_de(c.get("/minha-conta").text)})
    assert r.status_code == 200
    with sessao() as db:
        db.execute(update(Mensagem).where(Mensagem.lead_id == lead, Mensagem.status == "copiada").values(
            criado_em=agora() - timedelta(days=18)))
    _escreveu(quem, lead, "Entendi, obrigado", 17)
    with sessao() as db:
        leads_servico.mudar_status(db, db.get(Lead, lead), status, db.get(Usuario, quem.id),
                                   "Sem interesse" if status == "Perdido" else "")
    c = _caso(quem, lead)
    assert (c.qualificou, c.recusou) == deu


def test_o_produto_de_quem_virou_parceiro_fechou(marcas):
    quem = marcas.admin_um
    leads = _abordar(quem, _campanha(quem), 2, 2)
    with sessao() as db:
        for i in leads:
            db.add(MemoriaLead(lead_id=i, tenant_id=quem.ar, produtos=json.dumps(["e-CNPJ"])))
            leads_servico.converter_em_parceiro(db, db.get(Lead, i), db.get(Usuario, quem.id))
    _contar(quem.ar)
    r = _resumo(quem.ar)
    assert (r["funil"][0]["fecharam"][0], r["produtos"][0]["fecharam"]) == (2, 2)


def test_o_contato_errado_nao_e_conversa_que_a_equipe_perdeu(marcas):
    quem, chegou = marcas.admin_um, agora() - timedelta(days=20) + timedelta(hours=5)
    [lead] = _abordar(quem, _campanha(quem), 1, 1, do_lead=lambda _: {"whatsapp": "81955550003"})
    with sessao() as db:
        for dele, texto, horas in ((True, "resposta", 0), (False, "Desculpe, vamos corrigir.", 1)):
            db.add(MensagemWhatsApp(id_wl=next(_id_wl), telefone="81955550003", tenant_id=quem.ar, texto=texto,
                                    direcao="entrada" if dele else "saida", status="recebida" if dele else "enviada",
                                    origem="" if dele else "celular", criado_em=chegou + timedelta(hours=horas, seconds=5)))
        db.add(Oportunidade(lead_id=lead, tenant_id=quem.ar, status="descartada", temperatura="morna", criado_em=chegou,
                            motivo="Não é a pessoa certa / contato errado", assumida_em=chegou + timedelta(hours=2)))
    _contar(quem.ar)
    assert _resumo(quem.ar)["equipe"]["respostas"] == 0


@pytest.mark.parametrize("canal, texto", [("whatsapp", DE_ROBO), ("email", DEVOLVIDO)])
def test_o_robo_e_a_devolucao_de_antes_da_marca_nao_sao_resposta(marcas, canal, texto):
    """Até novembro de 2026 eles ficavam gravados como mensagem de gente."""
    quem, quando = marcas.admin_um, agora() - timedelta(days=45)
    camp = _campanha(quem)
    leads = _abordar(quem, camp, 6, 2, dias=45, canal=canal)
    with sessao() as db:
        for lead, corpo, classe in ((leads[2], texto, "RESPOSTA INDEFINIDA"), (leads[3], texto, "QUER SABER MAIS"),
                                    (leads[4], "Agradecemos o contato, mas não temos interesse.", "SEM INTERESSE")):
            _responder(db, quem, lead, camp, quando + timedelta(minutes=2), classe, canal=canal)
            db.flush()
            db.execute(update(Mensagem).where(Mensagem.lead_id == lead, Mensagem.direcao == "entrada").values(corpo=corpo))
    _contar(quem.ar)
    [f] = _resumo(quem.ar)["funil"]  # a recusa educada tem cara de robô e é de gente
    assert (f["responderam"][0], f["interessadas"][0], f["recusaram"]) == (3, 0, 1)


def test_o_email_que_voltou_nao_e_empresa_abordada(marcas):
    quem = marcas.admin_um
    camp = _campanha(quem)
    leads = _abordar(quem, camp, 40, 6, canal="email", do_lead=lambda i: {"email": f"volta{i}@exemplo.com.br"})
    pelo_dois = leads[-1]
    with sessao() as db:
        db.add(Mensagem(lead_id=pelo_dois, tenant_id=quem.ar, canal="whatsapp", campanha_id=camp, angulo="apresentacao",
                        corpo="Oi", criado_em=agora() - timedelta(days=20)))
        _responder(db, quem, leads[28], camp, agora() - timedelta(days=20), "RESPOSTA INDEFINIDA", robo=True, canal="email")
        for lead in (leads[0], *leads[28:]):  # a 1ª respondeu por ele: chegou, mesmo que o endereço tenha morrido depois
            email_validacao.marcar_invalido(db, db.get(Lead, lead), "o endereço não existe")  # a da 28 é o aviso de devolução
    _contar(quem.ar)
    r = _resumo(quem.ar)
    assert {t["canal"]: (t["boas"], t["empresas"]) for t in r["toques"]} == {"E-mail": (6, 28), "WhatsApp": (0, 1)}
    assert r["funil"][0]["empresas"] == 29 and _caso(quem, pelo_dois).toques[0][1] == "whatsapp"


# ---------------------------------------------------------------- a hora e a metade do dia

@pytest.mark.parametrize("faixas", [
    [(9, 50, 9), (11, 50, 8), (13, 50, 3), (15, 50, 3)],                  # a das 9h às 11h é só um indício
    [(7, 40, 8), (9, 40, 7), (11, 40, 7), (13, 60, 5), (15, 60, 5)]])     # nenhuma faixa chega a aparecer
def test_a_faixa_de_horas_fraca_nao_esconde_a_manha_firme(marcas, faixas):
    quem = marcas.admin_um
    for _ in range(2):
        camp = _campanha(quem)
        for hora, n, boas in faixas:
            _abordar(quem, camp, n, boas, hora=hora)
    [a] = [a for a in _contar(quem.ar) if a.tipo == "periodo"]
    assert a.firme and "de manhã" in a.titulo
    with sessao() as db:
        assert a.titulo in [x["titulo"] for x in aprendizado.para_a_tela(db, quem.ar)["novos"]]


# ---------------------------------------------------------------- a recomendação do sistema

def _oferecer(chave) -> None:
    with sessao() as db:
        gravar_config(db, aprendizado.OFERTAS, [{"chave": chave, "ar": 1, "por": 1, "em": "x"}])


@pytest.mark.parametrize("sim, aviso", [("1", "Aprovado."), ("0", "Está em Recusados")])
def test_clicar_duas_vezes_na_recomendacao_responde_a_mesma_coisa(marcas, sim, aviso):
    chave, c = f"pergunta|parceiros|{contas._codigo_da_pergunta(A)}", _logar(marcas.admin_um)
    _oferecer(chave)
    for _ in range(2):
        pagina = html.unescape(_responder_a_recomendacao(c, chave, sim, marcas.um).text)
        assert aviso in pagina and "não vale mais" not in pagina
    assert len(_para_a_ia(marcas.um)[1]) == int(sim)


def test_duas_pessoas_aceitam_a_recomendacao_no_mesmo_segundo(marcas):
    chave, c, gravou = f"pergunta|parceiros|{contas._codigo_da_pergunta(A)}", _logar(marcas.admin_um), []
    _oferecer(chave)

    def a_outra_grava(_alvo, _args, campos):
        if campos.get("chave") == chave and not gravou:
            gravou.append(1)
            with FabricaSessao() as outra:
                outra.add(Aprendizado(tenant_id=marcas.um, chave=chave, tipo="pergunta", titulo="Pergunta", sugestao="Usar.",
                                      do_sistema=True, status="aprovado", vale=True, decidido_em=agora()))
                outra.commit()
    event.listen(Aprendizado, "init", a_outra_grava)
    try:
        r = _responder_a_recomendacao(c, chave, "1", marcas.um)
    finally:
        event.remove(Aprendizado, "init", a_outra_grava)
    assert gravou and r.status_code == 200 and "Aprovado." in html.unescape(r.text)
    assert _para_a_ia(marcas.um) == ([], ["Pergunta"])


def test_a_recomendacao_que_volta_volta_para_quem_a_usava(marcas):
    a, c = _recomendada(marcas), _logar(marcas.admin_dois)
    frase = aprendizado._geral(a.chave)["frase"]
    _responder_a_recomendacao(c, a.chave, "1", marcas.dois)

    def cair_e_voltar() -> tuple:
        with sessao() as db:
            gravar_config_da_ar(db, marcas.um, aprendizado.COMPARTILHAR, "0")
            db.flush()
            aprendizado.conferir_recomendacoes(db)
        assert _para_a_ia(marcas.dois) == ([], [])
        with sessao() as db:
            gravar_config_da_ar(db, marcas.um, aprendizado.COMPARTILHAR, "1")
            db.flush()
            master = db.execute(select(Usuario).where(Usuario.master.is_(True))).scalars().first()
            assert aprendizado.recomendar(db, master, a.chave, True)
        assert _recomendacoes(marcas.dois) == []  # já decidiu: não é perguntada de novo
        return _para_a_ia(marcas.dois)
    assert cair_e_voltar() == ([], [frase])
    _duas_abordagens(marcas.admin_dois, boas=(2, 8))
    _contar(marcas.dois)
    assert cair_e_voltar() == ([], [])  # os números dela dizem o contrário
    with sessao() as db:
        [dela] = aprendizado.para_a_tela(db, marcas.dois)["aprovados"]
    _decidir(c, dela["id"], "recusar", marcas.dois)
    assert cair_e_voltar() == ([], [])


# ---------------------------------------------------------------- o aprovado

def test_o_aprovado_que_perdeu_a_diferenca_avisa_na_tela_e_ao_agente(marcas):
    quem, frase = marcas.admin_um, "Hoje os números não mostram mais essa diferença."
    _duas_abordagens(quem)
    a = _um(quem.ar, "abordagem")
    _aprovar(quem, a.id)
    c = _logar(quem)
    [pedido], _ = _para_a_ia(quem.ar)
    assert f"Confiança de {a.confianca}%." in pedido and "indício" not in pedido
    assert frase not in pedido + html.unescape(c.get("/inteligencia").text)
    _duas_abordagens(quem, boas=(2, 9))  # os de agora pendem um pouco para a outra: não provam o contrário
    a = next(x for x in _contar(quem.ar) if x.chave == DA_ABORDAGEM)
    assert a.vale and a.confianca < contas.INDICIO
    [pedido], _ = _para_a_ia(quem.ar)
    assert frase in pedido and "É um indício" not in pedido and frase in html.unescape(c.get("/inteligencia").text)


def test_o_aviso_de_aprovado_diz_a_tela_em_que_ele_aparece(marcas):
    chaves = [f"hora|{tipo}|whatsapp|09" for tipo in ("parceiros", "renovacao", "empresas_novas")] + ["cadencia|renovacao|1"]
    with sessao() as db:
        for chave in chaves:
            db.add(Aprendizado(tenant_id=marcas.um, chave=chave, tipo=chave.split("|")[0], status="novo", firme=True, vale=True,
                               confianca=93, titulo=chave, texto="40 de 100.", sugestao=f"Usar {chave}.", numeros="{}"))
        db.flush()
        ids = dict(db.execute(select(Aprendizado.chave, Aprendizado.id).where(Aprendizado.tenant_id == marcas.um)).tuples().all())
    c = _logar(marcas.admin_um)
    avisos = {chave: html.unescape(_decidir(c, ids[chave], "aprovar", marcas.um).text) for chave in chaves}
    for tela, onde in (("/campanhas/nova", "aparece na Nova campanha."), ("/empresas-novas", "aparece em Empresas novas."),
                       ("/renovacao", "aparece em Renovação.")):
        pagina = html.unescape(c.get(tela).text)
        assert {chave for chave in chaves if onde in avisos[chave]} == {chave for chave in chaves if f"Usar {chave}." in pagina}
        assert "O que a marca já aprendeu" in pagina and "40 de 100." in pagina
    outra = _logar(marcas.admin_dois)
    assert not any("O que a marca já aprendeu" in outra.get(tela).text for tela in ("/empresas-novas", "/renovacao"))


def test_a_inteligencia_diz_o_minimo_de_cada_comparacao(marcas):
    _contar(marcas.um)
    pagina = " ".join(html.unescape(_logar(marcas.admin_um).get("/inteligencia").text).split())
    assert (f"{contas.MINIMO} empresas ou mais de cada lado, de 2 campanhas ou mais (nas objeções, {contas.MINIMO_OBJECOES} "
            "conversas ou mais)") in pagina


# ---------------------------------------------------------------- a mensagem da IA ou outra

def _com_sugestao(quem, usou, voltaram, n, recusas=0, ha_dias=20) -> list[int]:
    """`n` leads em que a IA tinha uma mensagem pronta e a pessoa mandou aquela (`usou`) ou outra."""
    quando = agora() - timedelta(days=ha_dias)
    leads = _abordar(quem, _campanha(quem), n, dias=ha_dias + 2)
    with sessao() as db:
        for i, lead in enumerate(leads):
            db.add(MemoriaLead(lead_id=lead, tenant_id=quem.ar, sugestoes=json.dumps([
                {"quando": memoria._hora(quando), "usou": usou}])))
            if i < voltaram + recusas:
                _responder(db, quem, lead, None, quando + timedelta(hours=3))
                db.flush()
                db.execute(update(Mensagem).where(Mensagem.lead_id == lead, Mensagem.direcao == "entrada").values(
                    corpo="Pode ser sim" if i < voltaram else "Não temos interesse"))
    return leads


def test_as_conversas_dizem_ate_onde_cada_lado_foi(marcas):
    """Responder é só o começo: ao lado, quantos leads foram qualificados e fecharam com cada jeito de responder."""
    quem = marcas.admin_um
    dela, outra = _com_sugestao(quem, True, 25, 35), _com_sugestao(quem, False, 7, 35)
    contou = json.dumps([{"campo": campo, "valor": "sim"} for campo in memoria.QUALIFICAM[:memoria.QUALIFICADO]])
    with sessao() as db:
        db.execute(update(MemoriaLead).where(MemoriaLead.lead_id.in_([*dela[:4], outra[0]])).values(
            interesse="alto", fatos=contou))
        for lead in dela[3:6]:  # o quarto foi qualificado na conversa e fechou: é um só
            leads_servico.converter_em_parceiro(db, db.get(Lead, lead), db.get(Usuario, quem.id))
        db.get(Lead, dela[7]).status = "Reunião"  # e os que a equipe levou adiante, como no funil
        for lead, motivo in ((dela[8], "Combinou retorno"), (dela[0], config.RESULTADO_NAO_QUIS)):
            db.add(Oportunidade(lead_id=lead, tenant_id=quem.ar, status="assumida", motivo=motivo, temperatura="morna",
                                criado_em=agora() - timedelta(days=10), assumida_em=agora() - timedelta(days=10)))
        m = memoria.da(db, db.get(Lead, dela[0]))
        m.sugestoes = json.dumps(json.loads(m.sugestoes) * 2)  # recebeu duas: são duas respostas, de um lead só
    a = _um(quem.ar, "equipe")
    assert "26 de 36" in a.texto and a.texto.endswith("Leads qualificados: 7, contra 1; fecharam: 3, contra 0.")
    assert ("com a dela, 26 de 36 leads responderam sem recusar (qualificados: 7; fecharam: 3); com outra no lugar, 7 de 35 "
            "(qualificados: 1; fecharam: 0).") in html.unescape(_logar(quem).get("/inteligencia").text)
    with sessao() as db:
        atendimento = aprendizado.para_a_consulta(db, quem.ar)["atendimento_da_equipe"]
    assert atendimento["responderam_a_mensagem_que_a_ia_sugeriu"] == "26 de 36 (qualificados: 7; fecharam: 3)"


def test_a_mensagem_da_ia_e_comparada_com_a_que_a_pessoa_escreveu(marcas):
    quem = marcas.admin_um
    _com_sugestao(quem, True, 25, 35)
    _com_sugestao(quem, False, 7, 35, recusas=20)
    _com_sugestao(quem, False, 0, 10, ha_dias=2)  # ainda dá tempo de responder: não é fracasso
    a = _um(quem.ar, "equipe")
    assert a.chave == "equipe|sugestao|ia" and a.firme and "25 de 35" in a.texto and "7 de 35" in a.texto
    c = _logar(quem)
    assert "Aparece em Oportunidades, para a equipe." in html.unescape(_decidir(c, a.id, "aprovar", quem.ar).text)
    assert a.sugestao in html.unescape(c.get("/oportunidades").text)
    with sessao() as db:  # é sobre usar ou não a mensagem dela: a IA que escreve não recebe
        assert aprendizado.para_as_conversas(db, quem.ar) == [a.sugestao]
        assert aprendizado.para_as_conversas(db, quem.ar, da_ia=True) == []
        db.execute(update(Aprendizado).where(Aprendizado.id == a.id).values(confianca=0, firme=False))
    with sessao() as db:  # os números de hoje não mostram mais a diferença: a dica diz
        assert aprendizado.para_as_conversas(db, quem.ar) == [f"{a.sugestao} {aprendizado.NAO_MOSTRAM}"]
    assert "com a dela, 25 de 35 leads responderam sem recusar; com outra no lugar, 7 de 35" in html.unescape(
        c.get("/inteligencia").text)


@pytest.mark.parametrize("de, texto, guarda", [
    ("equipe", "Claro! Quantos certificados vocês renovam por mês?", [True]),
    ("equipe", "Oi, claro! Quantos certificados vocês renovam por mês, mais ou menos?", [True]),
    ("equipe", "Segue a nossa tabela, qualquer dúvida me chama.", [False]),
    ("sistema", "Claro! Quantos certificados vocês renovam por mês?", []),
    ("lead", "Esquece, já resolvi.", [])])
def test_a_memoria_guarda_so_se_a_equipe_usou_a_mensagem_da_ia(de, texto, guarda):
    leu = agora() - timedelta(days=1)
    m = MemoriaLead(mensagem="Claro! Quantos certificados vocês renovam por mês?", atualizado_em=leu, sugestoes="")
    falas = [memoria.Fala(leu - timedelta(hours=1), "lead", "whatsapp", "Como funciona?"),
             memoria.Fala(leu + timedelta(hours=1), de, "whatsapp", texto),
             memoria.Fala(leu + timedelta(hours=2), "equipe", "whatsapp", "Outra mensagem, depois dessa.")]
    assert memoria._o_que_mandaram(m, falas) == [
        {"quando": memoria._hora(leu + timedelta(hours=1)), "usou": usou} for usou in guarda]


def _guardou_e_deu(quem, lead) -> tuple[int, list[bool]]:
    """Quantas vezes a memória dele guardou se a mensagem da IA foi usada, e no que deu cada uma."""
    with sessao() as db:
        guardadas = len(json.loads(memoria.da(db, db.get(Lead, lead)).sugestoes or "[]"))
        return guardadas, [p.boa for p in contas._no_lugar_da_ia(db, quem.ar)]


@pytest.mark.parametrize("texto", ["Não tenho interesse", "SAIR"])
def test_a_mensagem_da_ia_que_fez_a_pessoa_sair_entra_na_conta(marcas, monkeypatch, texto):
    """Quem pede para sair não é mais lido pela IA: sem a rotina da hora, só as recusas educadas contavam contra ela."""
    quem, dela = marcas.admin_um, "Claro! Quantos clientes vocês atendem hoje?"
    monkeypatch.setattr(agente_ia, "ler_em_json", lambda *_: {**VAZIO, "acao": "responder", "mensagem": dela})
    [lead] = _abordar(quem, _campanha(quem), 1)
    _escreveu(quem, lead, "Pode explicar como funciona?", 19)
    assert memoria.ler(lead)
    with sessao() as db:
        m = memoria.da(db, db.get(Lead, lead))
        m.atualizado_em, m.lida_ate, m.espera_ate = agora() - timedelta(days=18), agora() - timedelta(days=18), None
        db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal="whatsapp", corpo=dela, usuario_id=quem.id, status="enviada",
                        criado_em=agora() - timedelta(days=17)))
    _escreveu(quem, lead, texto, 16)
    memoria.ler(lead)
    with sessao() as db:
        memoria.cuidar(db)
    assert _guardou_e_deu(quem, lead) == (1, [False])


@pytest.mark.parametrize("falas, motivo, deu", [
    (["Pode ser sim"], "", True), (["Boa tarde", "Não temos interesse, obrigado."], "", False), (["Não, obrigado"], "", False),
    (["Bom dia", 4, "Não quero, obrigada"], "", False),
    # a equipe escreveu de novo (> pelo sistema, * no celular): o "não, obrigado" é para essa
    (["Pode mandar", "> Mandei! Precisa de mais alguma coisa?", 3, "Não, obrigado"], "", True),
    (["Pode mandar", "* Mandei! Precisa de mais alguma coisa?", 3, "Não, obrigado"], "", True),
    (["Pode fazer, como pago?", 48, "Não, obrigada!"], "", True),  # fechou, e dias depois não precisa de mais nada
    (["O doutor Carlos responde depois do almoço"], config.MOTIVO_ROBO, False)])
def test_so_a_resposta_de_gente_que_nao_recusa_conta_para_a_mensagem_da_ia(marcas, falas, motivo, deu):
    quem, quando = marcas.admin_um, agora() - timedelta(days=20)
    fone = str(81977000000 + next(_id_wl))
    [lead] = _abordar(quem, _campanha(quem), 1, dias=25, do_lead=lambda i: {"whatsapp": fone})
    with sessao() as db:
        db.add(MemoriaLead(lead_id=lead, tenant_id=quem.ar, sugestoes=json.dumps([{"quando": memoria._hora(quando), "usou": True}])))
        chegou = quando + timedelta(hours=1)
        for fala in falas:  # um número = quantas horas ele ficou sem escrever
            chegou += timedelta(hours=fala) if isinstance(fala, int) else timedelta(seconds=20)
            if isinstance(fala, int):
                continue
            if fala[0] == "*":
                db.add(MensagemWhatsApp(id_wl=next(_id_wl), telefone=fone, tenant_id=quem.ar, direcao="saida", texto=fala[2:],
                                        status="enviada", criado_em=chegou))
                continue
            db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal="whatsapp", direcao="saida" if fala[0] == ">" else "entrada",
                            status="enviada" if fala[0] == ">" else "recebida", corpo=fala, criado_em=chegou))
        if motivo:
            db.add(Oportunidade(lead_id=lead, tenant_id=quem.ar, status="descartada", motivo=motivo, temperatura="morna",
                                criado_em=quando + timedelta(hours=1), assumida_em=quando + timedelta(hours=3)))
    assert _guardou_e_deu(quem, lead) == (1, [deu])


# ---------------------------------------------------------------- o que chega ao agente

def test_o_agente_recebe_as_contas_que_a_tela_mostra(marcas):
    """O horário das respostas, o porte, o atendimento da equipe e no que deram as conversas de cada produto."""
    quem = marcas.admin_um
    leads = _abordar(quem, _campanha(quem), 40, 24, hora=9, horas=1,
                     do_lead=lambda i: {"porte": "MICRO EMPRESA" if i % 2 else "EMPRESA DE PEQUENO PORTE"})
    fatos = [{"campo": campo, "valor": "x"} for campo in memoria.QUALIFICAM[:memoria.QUALIFICADO]]
    with sessao() as db:
        for lead, campos in ((leads[0], {}), (leads[1], {"interesse": "alto", "fatos": json.dumps(fatos)}),
                             (leads[2], {"sugestoes": json.dumps([{"quando": memoria._hora(agora() - timedelta(days=21)),
                                                                   "usou": True}])})):
            db.add(MemoriaLead(lead_id=lead, tenant_id=quem.ar, intencao="preco", produtos=json.dumps(["e-CNPJ A1"]), **campos))
        db.add(Oportunidade(lead_id=leads[2], tenant_id=quem.ar, status="assumida", motivo="Vendeu",
                            criado_em=agora() - timedelta(days=19)))
    _contar(quem.ar)
    with sessao() as db:
        recebe = aprendizado.para_a_consulta(db, quem.ar)
    [quando], [porte] = recebe["quando_respondem"], recebe["pelo_tamanho_da_empresa"]
    assert "24 respostas" in quando and "1 hora" in quando and contas.FAIXAS[9] in quando
    assert porte["responderam"] == ["Microempresa: 12 de 20 (60,0%)", "Empresa de pequeno porte: 12 de 20 (60,0%)"]
    assert recebe["produtos_mais_citados"] == ["e-CNPJ A1: 3 conversas, 2 qualificadas, 1 fecharam"]
    assert recebe["atendimento_da_equipe"]["responderam_a_mensagem_que_a_ia_sugeriu"] == "1 de 1 (qualificados: 1; fecharam: 1)"
    pagina = " ".join(html.unescape(_logar(quem).get("/inteligencia").text).split())
    assert "e-CNPJ A1 (3, 2 qualificadas, 1 fechou)" in pagina


def test_os_dois_agentes_sabem_dos_testes_ab_e_do_minimo_deles():
    ficha = (Path(__file__).parents[1] / ".claude" / "agents" / "sdr-core.md").read_text(encoding="utf-8")
    for texto in (agente_instrucoes.INSTRUCOES, ficha):
        texto = " ".join(texto.split())
        assert '"Testar duas perguntas"' in texto and f"{contas.MINIMO} empresas ou mais de cada lado" in texto
        assert '"Testar duas versões do 1º contato"' in texto and "com a cadência de textos prontos" in texto


# ---------------------------------------------------------------- a nota de quem saiu

@pytest.mark.parametrize("caminho", ["ficha", "agenda", "link do e-mail", "perdido", "SAIR no número oficial"])
def test_a_nota_cai_por_qualquer_caminho_de_saida(marcas, caminho):
    """Com os pesos da marca do lead, também no que chega fora da tela dela (o link e o SAIR)."""
    quem = marcas.admin_um
    c = _logar(quem)
    csrf = csrf_de(c.get("/minha-conta").text)
    with sessao() as db:
        gravar_config_da_ar(db, quem.ar, "score_pesos", json.dumps({"contato": 50, "conversa": 40}))
    try:
        [lead] = _abordar(quem, _campanha(quem), 1, do_lead=lambda _: {"whatsapp": "81955550001"})
        _escreveu(quem, lead, "Pode explicar como funciona?", 19)
        antes = _nota(quem, lead)
        assert antes[0] == antes[1]
        if caminho == "ficha":
            c.post(f"/leads/{lead}/opt-out", data={"csrf": csrf})
        elif caminho == "perdido":
            c.post(f"/leads/{lead}/perdido", data={"csrf": csrf, "motivo": "Opt-out"})
        elif caminho == "link do e-mail":
            c.post(f"/descadastrar/{lead}/{email_smtp.assinatura_descadastro(lead)}")
        elif caminho == "agenda":
            with sessao() as db:
                t = Tarefa(tipo="followup", lead_id=lead, usuario_id=quem.id, canal="whatsapp", data=date.today(), hora="10:00",
                           acao="Ligar", status="pendente", tenant_id=quem.ar)
                db.add(t)
                db.flush()
                tarefa = t.id
            c.post(f"/agenda/{tarefa}/opt-out", data={"csrf": csrf})
        else:
            with sessao() as db:
                registrar_opt_out(db, db.get(Lead, lead), None, "respondeu SAIR no WhatsApp oficial")
        gravada, certa = _nota(quem, lead)
        assert gravada == certa < antes[0]
        if caminho == "ficha":
            c.post(f"/leads/{lead}/opt-out", data={"csrf": csrf, "desfazer": "1"})
            assert _nota(quem, lead) == antes
    finally:
        with sessao() as db:
            db.execute(delete(ConfiguracaoAR).where(ConfiguracaoAR.tenant_id == quem.ar, ConfiguracaoAR.chave == "score_pesos"))


def _nota(quem, lead_id) -> tuple[int, int]:
    """A gravada e a que a conta dá agora, com os pesos da marca."""
    with sessao() as db:
        usar_config_da_ar(db, quem.ar)
        lead = db.get(Lead, lead_id)
        return lead.score, score.calcular(db, lead)[0]
