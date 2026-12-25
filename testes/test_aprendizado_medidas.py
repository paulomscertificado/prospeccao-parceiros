"""O que o aprendizado mede (app/aprendizado_contas.py) sem se enganar: o aprovado depois da aprovação, o robô, o canal, o
teste A/B, as escolhas contrárias, a recusa, a equipe, as objeções e o intervalo entre os contatos (revisão de 24/12/2026)."""
import html
import itertools
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

from app import agente, aprendizado, aprendizado_contas as contas, config, memoria
from app.banco import agora, gravar_config, sessao
from app.modelos import (Aprendizado, Cadencia, Lead, MemoriaLead, Mensagem, MensagemWhatsApp, Oportunidade, PassoCadencia, Tarefa,
                         Tenant, Usuario)
from app.seguranca import resumir_senha
from conftest import SENHA
from test_agente import _logar, _Sessao
from test_aprendizado import (A, B, _abordar, _aprovar, _campanha, _contar, _duas_abordagens, _id_wl, _limpo,  # noqa: F401
                              _para_a_ia, _responder, _resumo, _um)

NOME = "Medidas"
ROBO = "Resposta automática (robô)"
_fones = itertools.count(81966000000)


@pytest.fixture(scope="module")
def marcas(cliente):
    """As marcas deste arquivo (as do test_aprendizado são dele). O `_limpo` de lá limpa estas."""
    with sessao() as db:
        um, dois = [Tenant(slug=f"mede-{n}", nome=f"Marca Mede {n}") for n in ("um", "dois")]
        db.add_all([um, dois])
        db.flush()
        u = Usuario(nome=f"{NOME} admin", email="admin@mede.exemplo.com.br", perfil="admin", senha_hash=resumir_senha(SENHA),
                    tenant_id=um.id)
        db.add(u)
        db.flush()
        quem = SimpleNamespace(id=u.id, email=u.email, nome=u.nome, ar=um.id)
        dela = SimpleNamespace(um=um.id, dois=dois.id, quem=quem)
    yield dela
    with sessao() as db:
        db.get(Usuario, quem.id).ativo = False


def _cartao(ar) -> dict:
    """O único aprovado, depois das contas do dia seguinte."""
    _contar(ar)
    with sessao() as db:
        [cartao] = aprendizado.para_a_tela(db, ar)["aprovados"]
    return cartao


def _teste_ab(quem, boas_a, boas_b, n=40, dias=20, b=B, **campos) -> int:
    cid = _campanha(quem, cta=A, cta_b=b, **campos)
    _abordar(quem, cid, n, boas_a, corpo=f"Oi!\n\n{A}", dias=dias)
    _abordar(quem, cid, n, boas_b, corpo=f"Oi!\n\n{b}", dias=dias)
    return cid


def _pagina(quem, caminho) -> str:
    return html.unescape(_logar(quem).get(caminho).text)


# ---------------------------------------------------------------- desde a aprovação
@pytest.mark.parametrize("com, sem, diz", [
    ((60, 6), (20, 1), "deixe uma parte das campanhas com outra opção."),                # um período fraco para as duas
    ((60, 24), (20, 8), "deixe uma parte das campanhas com outra opção."),               # e um bom para as duas
    ((30, 4), (30, 7), "no total dos 180 dias ela continua na frente.")])                # 30 empresas de azar
def test_um_periodo_diferente_nao_confirma_nem_tira_de_uso(marcas, com, sem, diz):
    quem = marcas.quem
    _duas_abordagens(quem, boas=(16, 4), n=40, dias=90)
    _aprovar(quem, _um(quem.ar, "abordagem").id, ha_dias=60)
    camp = _campanha(quem)
    _abordar(quem, camp, *com)
    _abordar(quem, camp, *sem, angulo="receita")
    cartao = _cartao(quem.ar)
    assert cartao["vale"] and cartao["medida"].endswith(diz) and "Os números" not in cartao["medida"]


@pytest.mark.parametrize("dele, outro, diz, vale", [
    ((4, 14), (16, 2), "Ele continua sendo o que mais faz recusar.", True),
    ((18, 0), (2, 18), "Agora ele faz recusar menos que os outros.", False)])
def test_a_recusa_do_toque_nao_e_mostrada_como_acerto(marcas, dele, outro, diz, vale):
    quem = marcas.quem
    camp = _campanha(quem)
    _abordar(quem, camp, 20, 3, 13, angulo="receita", dias=60)
    _abordar(quem, camp, 20, 15, 1, dias=60)
    _aprovar(quem, _um(quem.ar, "recusa").id, ha_dias=30)
    camp = _campanha(quem)
    _abordar(quem, camp, 20, *dele, angulo="receita")
    _abordar(quem, camp, 20, *outro)
    cartao = _cartao(quem.ar)
    assert cartao["medida"] == (f"{dele[1]} de 18 respostas a este toque foram recusa ou pedido para sair; nos outros, "
                                f"{outro[1]} de {sum(outro)}. {diz}")
    assert cartao["vale"] is vale


def test_a_pergunta_que_ganhou_um_teste_sai_de_uso_quando_perde_nos_seguintes(marcas):
    quem = marcas.quem
    _teste_ab(quem, 14, 3, dias=120)
    _aprovar(quem, _um(quem.ar, "ab").id, ha_dias=100)
    for dias in (60, 40, 20):
        _teste_ab(quem, 2, 14, dias=dias)
    cartao = _cartao(quem.ar)
    assert not cartao["vale"] and _para_a_ia(quem.ar) == ([], [])
    assert cartao["medida"].startswith("6 de 120") and cartao["medida"].endswith("Os números não confirmam.")


def test_reler_a_conversa_nao_faz_a_objecao_antiga_contar_como_nova(marcas):
    quem = marcas.quem

    def leu(jeito, situacao, dias):
        lead = Lead(empresa=NOME, tenant_id=quem.ar)
        db.add(lead)
        db.flush()
        db.add(MemoriaLead(lead_id=lead.id, tenant_id=quem.ar, atualizado_em=agora() - timedelta(days=dias), objecoes=json.dumps([{
            "tipo": "fornecedor_atual", "abordagem": jeito, "situacao": situacao,
            "quando": memoria._hora(agora() - timedelta(days=dias))}])))
    with sessao() as db:
        for i in range(16):
            leu("segunda_opcao", "superada" if i < 14 else "mantida", 60)
            leu("explicacao", "superada" if i < 1 else "mantida", 60)
    _aprovar(quem, _um(quem.ar, "objecao").id, ha_dias=15)
    with sessao() as db:
        leu("segunda_opcao", "superada", 10)  # a única depois da aprovação
        db.execute(update(MemoriaLead).where(MemoriaLead.tenant_id == quem.ar).values(atualizado_em=agora()))  # um "bom dia"
    assert _cartao(quem.ar)["medida"].startswith("1 de 1 (100,0%) com esta escolha. Ainda é cedo")


# ---------------------------------------------------------------- o que conta como resposta, e por onde
def test_o_robo_que_a_equipe_descartou_nao_conta_mas_a_pessoa_que_veio_depois_conta(marcas):
    quem = marcas.quem
    camp = _campanha(quem)
    leads = _abordar(quem, camp, 3, 3)  # só o robô, o robô e depois a pessoa, uma pessoa descartada por outro motivo
    with sessao() as db:
        chegou = db.execute(select(Mensagem.criado_em).where(Mensagem.lead_id == leads[0], Mensagem.direcao == "entrada")).scalar()
        for lead, motivo in zip(leads, (ROBO, ROBO, "Outro")):
            db.add(Oportunidade(lead_id=lead, tenant_id=quem.ar, temperatura="quente", status="descartada", motivo=motivo,
                                criado_em=chegou, assumida_em=chegou + timedelta(hours=20)))
        _responder(db, quem, leads[1], camp, chegou + timedelta(days=1), "INTERESSADO")
    with sessao() as db:
        casos = {c.lead: c for c in contas._casos(db, quem.ar)}
    assert [(contas._boa(casos[i]), casos[i].interessou) for i in leads] == [(False, False), (True, True), (True, True)]


def test_o_canal_do_primeiro_contato_e_o_que_estava_marcado_e_a_empresa_tem(marcas):
    """Quem respondeu ao e-mail antes de o WhatsApp sair ia receber os dois. Quem não tem WhatsApp, ou está numa campanha em
    que ele não saiu para ninguém, só recebe por e-mail."""
    quem = marcas.quem
    camp, sem_whatsapp = _campanha(quem), _campanha(quem)

    def abordar(cid, n, whatsapp):
        leads = _abordar(quem, cid, n, 1, canal="email", do_lead=lambda i: {
            "email": f"m{i}@exemplo.com.br", "whatsapp": str(next(_fones)) if whatsapp else ""})
        with sessao() as db:
            db.add_all([Tarefa(lead_id=i, campanha_id=cid, tenant_id=quem.ar, usuario_id=quem.id, canal=canal, acao="x",
                               angulo="apresentacao", data=agora().date(), status="feita" if canal == "email" else "cancelada")
                        for i in leads for canal in ("email", "whatsapp")])
        return leads
    respondeu, recebeu = abordar(camp, 2, True)
    [fixo], [nunca_saiu] = abordar(camp, 1, False), abordar(sem_whatsapp, 1, True)
    with sessao() as db:
        db.add(Mensagem(lead_id=recebeu, tenant_id=quem.ar, canal="whatsapp", campanha_id=camp, angulo="apresentacao", corpo="Oi",
                        criado_em=agora() - timedelta(days=19)))
    with sessao() as db:
        canais = {c.lead: contas._canal_do_primeiro(c) for c in contas._casos(db, quem.ar)}
    assert canais == {respondeu: "dois", recebeu: "dois", fixo: "email", nunca_saiu: "email"}


@pytest.mark.parametrize("sairam, conta_como", [(20, ""), (55, ""), (90, "dois")])
def test_quem_so_recebeu_o_email_nao_conta_como_os_dois_juntos(marcas, sairam, conta_como):
    """O WhatsApp espera o clique de alguém e só saiu para 20 (ou 55) das 100. As outras receberam o e-mail e mais nada."""
    quem, quando = marcas.quem, agora() - timedelta(days=20)
    for _ in range(3):
        _abordar(quem, _campanha(quem), 100, 18, do_lead=lambda i: {"whatsapp": str(next(_fones))})
        camp = _campanha(quem)
        leads = _abordar(quem, camp, 100, 0, canal="email", do_lead=lambda i: {
            "whatsapp": str(next(_fones)), "email": f"p{i}@exemplo.com.br"})
        with sessao() as db:
            for i, lead in enumerate(leads):
                respondeu = i < 6 or i in (50, 51)
                db.add_all([Tarefa(lead_id=lead, campanha_id=camp, tenant_id=quem.ar, usuario_id=quem.id, canal=canal, acao="x",
                                   angulo="apresentacao", data=quando.date(), status=status) for canal, status in (
                    ("email", "feita"), ("whatsapp", "feita" if i < sairam else "cancelada" if respondeu else "pendente"))])
                if i < sairam:
                    db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal="whatsapp", campanha_id=camp, angulo="apresentacao",
                                    corpo="Oi", criado_em=quando + timedelta(minutes=5)))
                if respondeu:
                    _responder(db, quem, lead, camp, quando + timedelta(hours=5), canal="whatsapp" if i < 6 else "email")
    with sessao() as db:
        grupos = {}
        for c in contas._casos(db, quem.ar):
            de, total = grupos.get(contas._canal_do_primeiro(c), (0, 0))
            grupos[contas._canal_do_primeiro(c)] = de + contas._boa(c), total + 1
    assert grupos == {"whatsapp": (54, 300), conta_como: (24, 300)}  # "" = nem a dos dois nem a de um só: fica fora


@pytest.mark.parametrize("dia_do_email, primeiro", [(5, "whatsapp"), (0, "dois")])
def test_na_cadencia_da_equipe_o_primeiro_contato_e_o_do_primeiro_dia(marcas, dia_do_email, primeiro):
    """Só as cadências da IA têm ângulo nos toques. As da tela Leads não têm: o WhatsApp do dia 1 e o e-mail do dia 6 não são
    um contato só; os dois no dia 1, são."""
    quem, quando = marcas.quem, agora() - timedelta(days=20)
    camp = _campanha(quem)
    leads = _abordar(quem, camp, 10, 3, angulo="", do_lead=lambda i: {
        "whatsapp": str(next(_fones)), "email": f"t{i}@exemplo.com.br"})
    with sessao() as db:
        for i, lead in enumerate(leads):
            for n, (canal, dia) in enumerate((("whatsapp", 0), ("whatsapp", 3), ("email", dia_do_email))):
                saiu = n == 0 or i >= 3  # quem respondeu ao 1º não recebe os outros
                db.add(Tarefa(lead_id=lead, campanha_id=camp, tenant_id=quem.ar, usuario_id=quem.id, canal=canal, acao="x", angulo="",
                              data=(quando + timedelta(days=dia)).date(), status="feita" if saiu else "cancelada"))
                if saiu and n:
                    db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal=canal, campanha_id=camp, angulo="", corpo="Oi",
                                    criado_em=quando + timedelta(days=dia)))
    with sessao() as db:
        assert {contas._canal_do_primeiro(c) for c in contas._casos(db, quem.ar)} == {primeiro}


def test_quem_responde_logo_ao_email_nao_faz_so_o_email_parecer_melhor(marcas):
    """De cada 100, 10 respondem ao e-mail na mesma hora. Das 90 que sobram, a equipe clica no WhatsApp de 40, e 4 respondem:
    o e-mail sozinho traz 10 em 100 e os dois juntos, 19. Contando quem respondeu logo como "só e-mail", parecia o contrário."""
    quem, quando = marcas.quem, agora() - timedelta(days=20)
    for _ in range(6):
        camp = _campanha(quem)
        leads = _abordar(quem, camp, 100, 10, canal="email", horas=1, do_lead=lambda i: {
            "whatsapp": str(next(_fones)), "email": f"p{i}@exemplo.com.br"})
        with sessao() as db:
            for i, lead in enumerate(leads):
                clicou = 10 <= i < 50
                db.add_all([Tarefa(lead_id=lead, campanha_id=camp, tenant_id=quem.ar, usuario_id=quem.id, canal=canal, acao="x",
                                   angulo="apresentacao", data=quando.date(), status=status) for canal, status in (
                    ("email", "feita"), ("whatsapp", "feita" if clicou else "cancelada" if i < 10 else "pendente"))])
                if clicou:
                    db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal="whatsapp", campanha_id=camp, angulo="apresentacao",
                                    corpo="Oi", criado_em=quando + timedelta(hours=3)))
                if 10 <= i < 14:
                    _responder(db, quem, lead, camp, quando + timedelta(hours=5), canal="whatsapp")
    assert [a.chave for a in _contar(quem.ar) if a.tipo == "canal"] == []


def _do_tom(ar) -> list:
    return [a for a in _contar(ar) if a.tipo == "tom"]


@pytest.mark.parametrize("com_o_outro, achou", [(3, False), (1, True)])
def test_o_tom_das_campanhas_que_sairam_so_por_email_nao_perde_por_causa_do_canal(marcas, com_o_outro, achou):
    """O caso da MS em 24/12/2026: o tom das campanhas só por e-mail (que quase não traz resposta) parecia oito vezes pior."""
    quem = marcas.quem
    for _ in range(4):
        _abordar(quem, _campanha(quem, tom="parceiro"), 15, 3)
        _abordar(quem, _campanha(quem, tom="direto"), 15, com_o_outro)
        _abordar(quem, _campanha(quem, tom="direto"), 40, canal="email")
    if not achou:
        assert not _do_tom(quem.ar)
        return
    [a] = _do_tom(quem.ar)
    assert a.chave == "tom|parceiros|parceiro" and a.texto.startswith("Nas campanhas de parceria por WhatsApp, 12 de 60 ")
    assert "4 de 60" in a.texto and "alerta" not in json.loads(a.numeros)


def _cadencia(quem, nome, *canais, dias=(1, 1)) -> int:
    with sessao() as db:
        cad = Cadencia(nome=nome, tenant_id=quem.ar, ativa=True)
        db.add(cad)
        db.flush()
        db.add_all([PassoCadencia(cadencia_id=cad.id, dia=dia, canal=canal, acao="x") for dia, canal in zip(dias, canais)])
        return cad.id


def _pelos_dois(quem, camp, n, no_whats, no_email, dias=40):
    """O 1º contato saiu pelos dois canais: `no_whats` responderam no WhatsApp e `no_email`, por e-mail."""
    leads, quando = _abordar(quem, camp, n, no_whats, dias=dias), agora() - timedelta(days=dias)
    with sessao() as db:
        for i, lead in enumerate(leads):
            db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal="email", campanha_id=camp, angulo="apresentacao",
                            usuario_id=quem.id, corpo="Oi", criado_em=quando + timedelta(hours=2)))
            if no_whats <= i < no_whats + no_email:
                _responder(db, quem, lead, camp, quando + timedelta(hours=20), canal="email")


@pytest.mark.parametrize("no_whats, no_email", [(7, 8), (8, 10), (15, 10)])
def test_o_email_a_mais_nao_decide_o_tom_nem_a_cadencia(marcas, no_whats, no_email):
    """Pelos dois canais responderam tantos quanto só pelo WhatsApp, ou mais. Contando só o WhatsApp, pareciam a metade; contando
    tudo, o tom levaria a fama do e-mail."""
    quem = marcas.quem
    um, dois = _cadencia(quem, "Um canal", "whatsapp"), _cadencia(quem, "Dois canais", "whatsapp", "email")
    for _ in range(4):
        _abordar(quem, _campanha(quem, tom="parceiro", cadencia_id=um), 60, 15, dias=40)
        _pelos_dois(quem, _campanha(quem, tom="direto", cadencia_id=dois), 60, no_whats, no_email)
    assert [a.chave for a in _contar(quem.ar) if a.tipo in ("tom", "cadencia")] == []
    assert _falta(quem.ar, ("tom das mensagens", "cadência")) == [CANAIS_DIFERENTES] * 2


def test_a_resposta_que_veio_por_email_tambem_e_do_tom(marcas):
    quem = marcas.quem
    for _ in range(4):
        _pelos_dois(quem, _campanha(quem, tom="parceiro"), 60, 6, 12)
        _pelos_dois(quem, _campanha(quem, tom="direto"), 60, 6, 0)
    [a] = _do_tom(quem.ar)
    assert a.firme and a.chave == "tom|parceiros|parceiro" and "72 de 240" in a.texto and "24 de 240" in a.texto


CANAIS_DIFERENTES = "as opções saíram por canais diferentes: para comparar, use todas pelos mesmos"


def _falta(ar, assunto) -> list:
    return [x["falta"] for x in _resumo(ar)["andamento"] if x["assunto"].endswith(assunto)]


def test_poucas_empresas_de_um_canal_nao_decidem_por_todas(marcas):
    """5 de 12 que só receberam o WhatsApp faziam o tom ganhar, e o cartão mostrava os números das 252."""
    quem = marcas.quem
    for responderam in (2, 1, 1, 1):
        parceiro = _campanha(quem, tom="parceiro")
        _pelos_dois(quem, parceiro, 60, 9, 6)
        _abordar(quem, parceiro, 3, responderam, dias=40)
        _abordar(quem, _campanha(quem, tom="direto"), 60, 9, dias=40)
    assert _do_tom(quem.ar) == [] and _falta(quem.ar, "tom das mensagens") == [CANAIS_DIFERENTES]


@pytest.mark.parametrize("ha_dias", [100, 30])
def test_poucas_empresas_de_um_canal_nao_tiram_de_uso_o_aprovado(marcas, ha_dias):
    """0 de 12 que só receberam o WhatsApp diziam que o tom aprovado é o pior, com 30% pelos dois canais contra 13%."""
    quem = marcas.quem
    with sessao() as db:
        db.add(Aprendizado(tenant_id=quem.ar, chave="tom|parceiros|parceiro", tipo="tom", titulo="O tom", sugestao="Usar.",
                           texto="Ganhou.", status="aprovado", vale=True, firme=True, confianca=95, numeros="{}",
                           criado_em=agora(), atualizado_em=agora(), decidido_por_id=quem.id,
                           decidido_em=agora() - timedelta(days=ha_dias)))
    for _ in range(4):
        parceiro = _campanha(quem, tom="parceiro")
        _pelos_dois(quem, parceiro, 60, 9, 9, dias=20)
        _abordar(quem, parceiro, 3)
        _abordar(quem, _campanha(quem, tom="direto"), 60, 8)
    cartao = _cartao(quem.ar)
    assert cartao["vale"] and not cartao["aviso"] and cartao["firme"]
    assert cartao["medida"] == ("72 de 252 (28,6%) com esta escolha; 32 de 240 (13,3%) com as outras. "
                                "Ainda não dá para dizer que ajudou.")


def test_a_opcao_que_saiu_por_outros_canais_nao_esconde_as_outras(marcas):
    """Um tom saiu pelos dois canais e trouxe mais. Dos outros dois, só pelo WhatsApp, um trouxe 20% e o outro, 5%."""
    quem = marcas.quem
    for _ in range(4):
        _pelos_dois(quem, _campanha(quem, tom="parceiro"), 60, 6, 8)
        _abordar(quem, _campanha(quem, tom="direto"), 60, 12, dias=40)
        _abordar(quem, _campanha(quem, tom="consultivo"), 60, 3, dias=40)
    [a] = _do_tom(quem.ar)
    assert a.firme and a.chave == "tom|parceiros|direto"
    assert ", entre as abordadas pelos mesmos canais, 48 de 240 " in a.texto and "12 de 240" in a.texto


def test_o_email_que_so_entra_no_segundo_toque_e_da_cadencia_e_nao_do_tom(marcas):
    """O 1º contato dos dois tons saiu só pelo WhatsApp, e trouxe o mesmo. No 3º dia, um manda e-mail e o outro, WhatsApp."""
    quem = marcas.quem
    com_email = _cadencia(quem, "Com e-mail depois", "whatsapp", "email", dias=(1, 3))
    so_whats = _cadencia(quem, "Só WhatsApp", "whatsapp", "whatsapp", dias=(1, 3))
    for _ in range(4):
        for tom, cadencia, canal, pelo_email in (("parceiro", com_email, "email", 12), ("direto", so_whats, "whatsapp", 0)):
            camp = _campanha(quem, tom=tom, cadencia_id=cadencia)
            leads, segundo = _abordar(quem, camp, 60, 9, dias=40), agora() - timedelta(days=38)
            with sessao() as db:
                for n, lead in enumerate(leads[9:]):
                    db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal=canal, campanha_id=camp, angulo="praticidade",
                                    corpo="Oi", criado_em=segundo))
                    if n < pelo_email:
                        _responder(db, quem, lead, camp, segundo + timedelta(hours=20), canal="email")
    aprendeu = {a.tipo: a for a in _contar(quem.ar) if a.tipo in ("tom", "cadencia")}
    assert list(aprendeu) == ["cadencia"] and "84 de 240" in aprendeu["cadencia"].texto and "36 de 240" in aprendeu["cadencia"].texto


def test_a_marca_que_so_manda_email_compara_o_tom_pelo_email(marcas):
    quem = marcas.quem
    for _ in range(3):
        _abordar(quem, _campanha(quem, tom="parceiro"), 30, 9, canal="email")
        _abordar(quem, _campanha(quem, tom="direto"), 30, 1, canal="email")
    [a] = _do_tom(quem.ar)
    assert a.firme and a.texto.startswith("Nas campanhas de parceria por e-mail, 27 de 90 ")


@pytest.mark.parametrize("dias, firme", [((20, 90), False), ((90, 20), False), ((20, 20), True), ((20, 25), True)])
def test_o_que_foi_usado_em_outra_epoca_nao_e_firme_e_o_cartao_diz(marcas, dias, firme):
    """De um mês para o outro muda mais do que a escolha: a lista, o texto, o número, a época do ano."""
    quem = marcas.quem
    for _ in range(3):
        _abordar(quem, _campanha(quem, tom="parceiro"), 30, 12, dias=dias[0])
        _abordar(quem, _campanha(quem, tom="direto"), 30, 2, dias=dias[1])
    [a] = _do_tom(quem.ar)
    alerta = json.loads(a.numeros).get("alerta", "")
    assert a.firme is firme and ("São épocas diferentes" in alerta) is not firme
    if firme:
        return
    assert a.confianca == contas.FIRME - 1
    dele, outro = [(agora() - timedelta(days=d)).strftime("%d/%m") for d in dias]
    assert (f"a partir de {dele}" in alerta and f"até {outro}" in alerta) is (dias[0] < dias[1])
    assert (f"até {dele}" in alerta and f"a partir de {outro}" in alerta) is (dias[0] > dias[1])
    assert "use as opções no mesmo período" in _pagina(quem, "/inteligencia")


def test_o_tom_aprovado_que_virou_o_de_todas_as_campanhas_continua_firme(marcas):
    quem = marcas.quem
    for _ in range(3):
        _abordar(quem, _campanha(quem, tom="parceiro"), 30, 12, dias=90)
        _abordar(quem, _campanha(quem, tom="direto"), 30, 2, dias=90)
    [a] = _do_tom(quem.ar)
    _aprovar(quem, a.id, ha_dias=60)
    for _ in range(8):
        _abordar(quem, _campanha(quem, tom="parceiro"), 30, 12, dias=20)
    [a] = _do_tom(quem.ar)
    assert a.firme and a.vale and "São épocas diferentes" not in a.numeros


def test_a_pessoa_que_assume_logo_depois_da_saudacao_automatica_conta(marcas):
    """As mensagens de robô antigas não têm a marca. O resto dele vem em segundos; a pessoa demora um pouco mais."""
    quem, quando = marcas.quem, agora() - timedelta(days=20) + timedelta(hours=1)
    camp = _campanha(quem)
    pessoa, robo = _abordar(quem, camp, 2)
    with sessao() as db:
        for lead, falas in ((pessoa, ((0, "Olá! Seja bem-vindo ao Escritório Silva. Como podemos ajudar?"),
                                      (70, "Oi, aqui é o Carlos. Tenho interesse sim, me explica?"))),
                            (robo, ((0, "Olá! Seja bem-vindo ao Escritório Silva. Como podemos ajudar?"), (4, "Um momento")))):
            for segundos, texto in falas:
                db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal="whatsapp", campanha_id=camp, direcao="entrada",
                                status="recebida", corpo=texto, criado_em=quando + timedelta(seconds=segundos)))
    with sessao() as db:
        assert {c.lead: contas._boa(c) for c in contas._casos(db, quem.ar)} == {pessoa: True, robo: False}


# ---------------------------------------------------------------- o teste A/B
def test_a_diferenca_pequena_no_teste_nao_tem_vencedora(marcas):
    quem = marcas.quem
    cid = _teste_ab(quem, 8, 5, n=50)
    assert not _um(quem.ar, "ab").firme
    pagina = _pagina(quem, f"/campanhas/{cid}")
    assert "A pergunta A está na frente, mas ainda pode ser sorte (confiança " in pagina and "⭐" not in pagina
    with _Sessao(quem.id) as consultas:
        assert "ainda pode ser sorte" in consultas.campanha(cid)["teste_ab"]["resultado"]


def test_o_teste_espera_o_primeiro_contato_sair_para_todas(marcas):
    quem = marcas.quem
    cid = _teste_ab(quem, 3, 16, dias=9, status="pausada")
    with sessao() as db:
        esperam = [Lead(empresa=NOME, tenant_id=quem.ar, whatsapp=str(next(_fones))) for _ in range(5)]
        db.add_all(esperam)
        db.flush()
        esperam = [lead.id for lead in esperam]
        db.add_all([Tarefa(lead_id=i, campanha_id=cid, tenant_id=quem.ar, usuario_id=quem.id, canal="whatsapp", acao="x",
                           angulo="apresentacao", data=agora().date() + timedelta(days=3), status="pendente") for i in esperam])
    pagina = _pagina(quem, f"/campanhas/{cid}")
    assert "Resultado parcial: faltam 5 empresas receberem o 1º contato" in pagina and "⭐" not in pagina
    assert not [a for a in _contar(quem.ar) if a.tipo == "ab"]
    with sessao() as db:  # quem só tem telefone fixo nunca vai receber: não segura o resultado
        db.execute(update(Lead).where(Lead.id.in_(esperam)).values(whatsapp=""))
    assert "B ⭐" in _pagina(quem, f"/campanhas/{cid}")


def test_a_campanha_que_varia_a_pergunta_mostra_o_que_cada_uma_trouxe(marcas):
    """É para isso que serve o "Variar": a página da campanha mostra as respostas de cada pergunta final."""
    quem, (uma, outra, terceira) = marcas.quem, config.CTAS_VARIAR[:3]
    camp = _campanha(quem, cta=config.CTA_VARIAR)
    _abordar(quem, camp, 20, 12, corpo=f"Oi!\n\n{uma}")
    _abordar(quem, camp, 20, 1, corpo=f"Oi!\n\n{outra}")
    _abordar(quem, camp, 5, 5, corpo=f"Oi!\n\n{terceira}")  # poucas empresas: ainda não diz nada
    pagina = " ".join(_pagina(quem, f"/campanhas/{camp}").split())
    assert "Ver por horário, segmento e pergunta final" in pagina
    for pergunta, boas, taxa in ((uma, 12, "60,0%"), (outra, 1, "5,0%")):
        assert (f'<tr><td>{pergunta}</td><td class="num">20</td><td class="num">{boas}</td><td class="num">{taxa}</td></tr>'
                in pagina)
    assert f"<td>{terceira}</td>" not in pagina and f'<b>A pergunta final "{uma}" trouxe mais resposta</b>' in pagina
    teste = _teste_ab(quem, 20, 4)  # o teste A/B já tem o quadro dele
    assert "pergunta final</summary>" not in _pagina(quem, f"/campanhas/{teste}")


def test_quem_so_usa_uma_opcao_recebe_a_sugestao_de_experimentar_outra(marcas):
    quem, sugestao = marcas.quem, "só um tom foi usado: experimente outro em parte das próximas campanhas"

    def do_tom() -> list[str]:
        _contar(quem.ar)
        return [x["falta"] for x in _resumo(quem.ar)["andamento"] if "tom das mensagens" in x["assunto"]]
    _abordar(quem, _campanha(quem, tom="direto"), 29, 6)
    assert do_tom() == []  # ainda são poucas até para dizer isso
    _abordar(quem, _campanha(quem, tom="direto"), 10, 2)
    _abordar(quem, _campanha(quem, tom="direto", tipo="empresas_novas"), 40, 8)  # lá o texto e a cadência são do sistema
    assert do_tom() == [sugestao] and sugestao in _pagina(quem, "/inteligencia")
    assert not [x for x in _resumo(quem.ar)["andamento"]
                if x["assunto"].startswith("Empresas novas") and "experimente" in x["falta"]]
    outro = _campanha(quem, tom="consultivo")
    _abordar(quem, outro, 10, 2, dias=3)
    assert do_tom() == []  # já está experimentando: ainda não deu tempo de responderem
    _abordar(quem, outro, 10, 2)
    assert do_tom() == ['faltam 20 em "Consultivo e cordial"']


def test_a_sugestao_de_experimentar_vem_antes_do_que_nao_tem_diferenca(marcas):
    """A tela mostra 8 do que ainda não dá para saber e o balão, 5: no fim da lista, a sugestão nunca aparecia."""
    quem = marcas.quem
    cadencia = _cadencia(quem, "Única", "whatsapp")
    for hora in (9, 14):
        for angulo in ("apresentacao", "pergunta"):
            _abordar(quem, _campanha(quem, tom="direto", cadencia_id=cadencia), 60, 12, corpo=f"Oi!\n\n{A}", hora=hora, angulo=angulo,
                     dias=40)
    _contar(quem.ar)
    falta = [x["falta"] for x in _resumo(quem.ar)["andamento"]]
    assert ["foi usad" in x for x in falta] == [True] * 3 + [False] * (len(falta) - 3) and len(falta) > 3


def test_a_tela_e_o_agente_dizem_quantas_empresas_o_teste_precisa(marcas):
    quem = marcas.quem
    assert "são precisas 60 empresas ou mais (30 de cada lado)" in _pagina(quem, "/campanhas/nova")
    cid = _teste_ab(quem, 0, 8, n=10, dias=60)  # as 20 que já vêm marcadas: nunca chega a comparar
    assert "30 empresas ou mais de cada lado" in _pagina(quem, f"/campanhas/{cid}")
    with _Sessao(quem.id) as consultas:
        assert "30 empresas ou mais de cada lado" in consultas.campanha(cid)["teste_ab"]["resultado"]


def test_a_pergunta_comprida_chega_inteira_ao_agente(marcas):
    quem = marcas.quem
    comprida = "Vocês costumam centralizar as renovações dos certificados dos clientes ou cada cliente resolve individualmente?"
    _teste_ab(quem, 4, 24, b=comprida)
    _aprovar(quem, _um(quem.ar, "ab").id)
    [ordem], _ = _para_a_ia(quem.ar)
    assert ordem.startswith(f'Usar a pergunta final "{comprida}" nas próximas campanhas.')


# ---------------------------------------------------------------- uma escolha por vez
def test_so_uma_pergunta_final_vale_por_vez(marcas):
    """Aprovar a outra troca, e nem a que saiu nem a do sistema pedem outra decisão no dia seguinte."""
    quem = marcas.quem
    _teste_ab(quem, 4, 14)
    _teste_ab(quem, 14, 4)
    do_b, do_a = sorted((x for x in _contar(quem.ar) if x.tipo == "ab"), key=lambda x: A in x.titulo)
    with sessao() as db:  # e o sistema recomenda a A
        gravar_config(db, aprendizado.OFERTAS, [{"chave": f"pergunta|parceiros|{contas._codigo_da_pergunta(A)}", "ar": marcas.dois,
                                                 "por": quem.id, "em": agora().isoformat()}])
    for escolhida, trocada, pergunta in ((do_b, "", B), (do_a, do_b.titulo, A), (do_b, do_a.titulo, B)):
        assert _aprovar(quem, escolhida.id) == trocada
        _contar(quem.ar)
        [ordem], _ = _para_a_ia(quem.ar)
        with sessao() as db:
            assert pergunta in ordem and aprendizado.para_a_campanha(db, quem.ar)["pergunta"] == pergunta
            assert aprendizado.recomendacoes(db, quem.ar) == [] and aprendizado.esperando(db, quem.ar) == (not trocada)


def test_a_pergunta_que_ganha_em_dois_testes_e_um_cartao_so(marcas):
    _teste_ab(marcas.quem, 3, 16)
    _teste_ab(marcas.quem, 3, 16)
    [cartao] = [x for x in _contar(marcas.um) if B in x.titulo]
    _aprovar(marcas.quem, cartao.id)
    assert [x.id for x in _contar(marcas.um) if B in x.titulo] == [cartao.id] and len(_para_a_ia(marcas.um)[0]) == 1


def test_o_agente_nao_recebe_a_ordem_de_escrever_mais_e_menos(marcas, monkeypatch):
    quem, motivos = marcas.quem, {"longa": 9}
    monkeypatch.setattr(agente, "notas_da_marca", lambda db, ar, **_: {
        "boas": 8, "ruins": 12, "motivos": motivos if ar == quem.ar else {}})
    _aprovar(quem, _um(quem.ar, "notas").id)
    motivos.clear()
    motivos.update(curta=9, contexto=8)
    for a in [x for x in _contar(quem.ar) if x.status == "novo"]:
        _aprovar(quem, a.id)
    assert sorted(_para_a_ia(quem.ar)[0]) == sorted(contas.DAS_NOTAS[k][2] for k in ("curta", "contexto"))


# ---------------------------------------------------------------- o atendimento da equipe
def _conversar(db, quem, lead, *falas) -> None:
    """(de quem, texto, horas depois da resposta à campanha), na cópia das conversas."""
    numero = db.get(Lead, lead).whatsapp
    respondeu = db.execute(select(Mensagem.criado_em).where(Mensagem.lead_id == lead, Mensagem.direcao == "entrada")).scalar()
    for quem_fala, texto, horas in (("lead", "resposta", 0), *falas):
        dele = quem_fala == "lead"
        db.add(MensagemWhatsApp(id_wl=next(_id_wl), telefone=numero, tenant_id=quem.ar, texto=texto,
                                direcao="entrada" if dele else "saida", status="recebida" if dele else "enviada",
                                origem="" if dele else "celular", criado_em=respondeu + timedelta(hours=horas)))


def test_recusar_ou_pedir_para_sair_a_equipe_nao_e_a_conversa_continuar(marcas):
    quem = marcas.quem
    leads = _abordar(quem, _campanha(quem), 9, 9, do_lead=lambda i: {"whatsapp": str(next(_fones))})
    with sessao() as db:
        for lead, texto in zip(leads, ("Não temos interesse, obrigado.", "Pare de mandar mensagem",
                                       "Já temos parceiro, não temos interesse", "Não, obrigado", "Não quero, obrigada",
                                       "Não estou interessado", "Não preciso, obrigado", "Dispenso", "Uns 10")):
            _conversar(db, quem, lead, ("equipe", "Quantos certificados vocês emitem?", 1), ("lead", texto, 2),
                       ("equipe", "Oi, ainda faz sentido?", 200), ("lead", texto, 201))
    _contar(quem.ar)
    equipe = _resumo(quem.ar)["equipe"]
    assert (equipe["respostas"], equipe["seguiram"], equipe["retomadas"], equipe["voltaram"]) == (9, 1, 9, 1)


@pytest.mark.parametrize("pergunta, texto, segue", [
    ("Certo! Precisa de mais alguma coisa?", "Não, obrigado", 1), ("Ficou alguma dúvida?", "Não, muito obrigada", 1),
    ("Posso te mandar a proposta?", "Não, obrigado", 0), ("Posso ajudar em algo mais?", "Não temos interesse em nada", 0),
    ("Prefere o A1 ou o A3?", "Não quero o A3 não, quero o A1. Quanto fica?", 1),
    ("Vai precisar do cartão?", "Não preciso do cartão, só do arquivo. Pode fazer 10?", 1),
    ("Vai precisar do cartão?", "Não preciso, obrigado", 0), ("Vai precisar do e-CPF também?", "Não preciso, só o e-CNPJ", 1),
    ("Já têm certificado?", "Ainda não, obrigada", 1), ("Já têm certificado?", "Não, obrigada por perguntar. Quanto fica?", 1),
    # quem responde pelo escritório fala "nós"
    ("Precisam de mais alguma coisa?", "Não precisamos de mais nada, obrigado", 1),
    ("Vai precisar do e-CPF também?", "Não precisamos, só o e-CNPJ", 1), ("Vai precisar do cartão?", "Não precisamos, obrigado", 0),
    ("Posso te mandar a proposta?", "Não precisamos desse serviço", 0), ("Posso te mandar a proposta?", "Não quero parceria", 0),
    ("Posso te mandar a proposta?", "Não precisamos de certificado no momento", 0),
    ("Posso te mandar a proposta?", "Não precisamos disso não", 0),
    ("Vai precisar do cartão?", "Não precisamos do cartão", 1), ("Vai precisar do cartão?", "Não preciso de cartão, só do arquivo", 1),
    # vale a última pergunta, e a despedida não conta
    ("Oi, tudo bem? Precisa de mais alguma coisa?", "Não, obrigado", 1), ("Posso ajudar com alguma coisa?", "Não, obrigado", 1),
    ("Precisa de mais alguma coisa, Dr. Carlos?", "Não, obrigado", 1), ("Como posso te ajudar hoje?", "Não, obrigado", 1),
    ("Precisa de mais alguma coisa? Qualquer coisa me chama, tá?", "Não, obrigado", 1),
    ("Ficou alguma dúvida? Tudo certo então?", "Não, obrigado", 1), ("Precisa de ajuda para instalar?", "Não, obrigado", 1),
    ("Posso te mandar a proposta? Qualquer dúvida me chama, tá?", "Não, obrigado", 0),
    # é uma oferta, mesmo com "ajudar" ou "dúvida" na mensagem
    ("Posso te ajudar com a renovação do certificado?", "Não, obrigado", 0),
    ("Posso te mandar a tabela? Qualquer dúvida estou à disposição!", "Não, obrigado", 0),
    ("Vamos marcar 10 minutos? Posso te ajudar com as renovações.", "Não, obrigada", 0)])
def test_nao_obrigado_so_e_recusa_se_a_equipe_ofereceu_alguma_coisa(marcas, pergunta, texto, segue):
    """Nas conversas de verdade, 7 em cada 10 "não, obrigado" vêm depois de "precisa de mais alguma coisa?"."""
    quem = marcas.quem
    [lead] = _abordar(quem, _campanha(quem), 1, 1, do_lead=lambda i: {"whatsapp": str(next(_fones))})
    with sessao() as db:
        _conversar(db, quem, lead, ("equipe", pergunta, 1), ("equipe", "Estou por aqui", 1.1), ("lead", texto, 2))
    _contar(quem.ar)
    equipe = _resumo(quem.ar)["equipe"]
    assert (equipe["respostas"], equipe["seguiram"]) == (1, segue)


def test_o_menu_do_robo_nao_e_a_conversa_continuar(marcas):
    """A equipe perguntou, e quem escreveu de volta foi só o robô do escritório, com "Já tenho empresa" entre as opções."""
    quem = marcas.quem
    menu = ("Olá! Seja bem-vindo à Exemplo Contabilidade.\nDigite o número da opção desejada:\n1 - Quero abrir minha empresa\n"
            "2 - Já tenho empresa e quero trocar de contador\n3 - Já sou cliente\n4 - Outros assuntos")
    leads = _abordar(quem, _campanha(quem), 2, 2, do_lead=lambda i: {"whatsapp": str(next(_fones))})
    with sessao() as db:
        for lead, texto in zip(leads, (menu, "Já tenho empresa, sim")):
            _conversar(db, quem, lead, ("equipe", "Quantos certificados vocês emitem?", 1), ("lead", texto, 1.01))
    _contar(quem.ar)
    equipe = _resumo(quem.ar)["equipe"]
    assert (equipe["respostas"], equipe["seguiram"]) == (2, 1)


def test_a_saudacao_antes_da_recusa_nao_e_a_conversa_continuar(marcas):
    """"Boa tarde" e, vinte segundos depois, "não temos interesse": a resposta dele é o conjunto."""
    quem = marcas.quem
    leads = _abordar(quem, _campanha(quem), 3, 3, do_lead=lambda i: {"whatsapp": str(next(_fones))})
    with sessao() as db:
        for lead, falas in zip(leads, (["Boa tarde", "Não temos interesse, obrigado."], ["Oi", "Pare de mandar mensagem"],
                                       ["Boa tarde", "Uns 10 por mês"])):
            _conversar(db, quem, lead, ("equipe", "Quantos certificados vocês emitem?", 1),
                       *[("lead", fala, 2 + n / 180) for n, fala in enumerate(falas)])
    _contar(quem.ar)
    equipe = _resumo(quem.ar)["equipe"]
    assert (equipe["respostas"], equipe["seguiram"]) == (3, 1)


def test_responder_que_ja_tem_parceiro_e_a_conversa_continuar(marcas):
    """É a resposta à pergunta da equipe. Como recusa, o sistema dizia que perguntar atrapalha."""
    quem = marcas.quem
    leads = _abordar(quem, _campanha(quem), 70, 70, do_lead=lambda i: {"whatsapp": str(next(_fones))})
    with sessao() as db:
        for i, lead in enumerate(leads):
            if i % 2:  # 30 de 35 respondem à pergunta
                _conversar(db, quem, lead, ("equipe", "Hoje vocês já trabalham com alguma certificadora?", 1), *([
                    ("lead", "Já trabalhamos com uma, sim. Como funciona a de vocês?", 2)] if i < 60 else []))
            else:      # e 10 de 35, a quem só recebeu a tabela
                _conversar(db, quem, lead, ("equipe", "Segue a nossa tabela.", 1), *([
                    ("lead", "Obrigado, vou ver", 5)] if i < 20 else []))
    [cartao] = [a for a in _contar(quem.ar) if a.chave.startswith("equipe|pergunta|")]
    assert cartao.titulo.startswith("Terminar com uma pergunta") and "30 de 35" in cartao.texto and "10 de 35" in cartao.texto


def test_quem_ninguem_atendeu_entra_na_conta_da_espera(marcas):
    quem = marcas.quem
    camp = _campanha(quem)
    leads = _abordar(quem, camp, 5, 5, do_lead=lambda i: {"whatsapp": str(next(_fones))})
    leads += _abordar(quem, camp, 1, 1, dias=1, horas=20, do_lead=lambda i: {"whatsapp": str(next(_fones))})  # há 4 horas
    with sessao() as db:
        for i, lead in enumerate(leads):
            _conversar(db, quem, lead, *[("equipe", "Oi! Tudo bem?", 1)] * (i == 0))
            db.add(Oportunidade(lead_id=lead, tenant_id=quem.ar, criado_em=agora() - timedelta(days=1 if i == 5 else 19),
                                status=("assumida", "nova", "nova", "nova", "descartada", "nova")[i]))
    _contar(quem.ar)
    pagina = _pagina(quem, "/inteligencia")
    assert "metade recebeu a primeira resposta em até 1 hora" in pagina and "3 de 4 esperaram mais de 1 dia" in pagina
    assert "3 ainda estão sem resposta de ninguém há mais de 1 dia" in pagina


# ---------------------------------------------------------------- os dias entre o 1º e o 2º contato
def _com_intervalos(quem, horas, hoje=None, curto=1, longo=5) -> dict[str, str]:
    """Quatro cadências, duas com o 2º contato `curto` dias depois (respondem mais) e duas com `longo`. `horas` = quando
    responderam; `hoje` = os dias que as duas primeiras têm agora, depois de editadas. Devolve chave → texto do que apareceu."""
    for esperou, boas in ((curto, 12), (curto, 12), (longo, 3), (longo, 3)):
        with sessao() as db:
            cadencia = Cadencia(nome=f"{NOME} {esperou}", tenant_id=quem.ar)
            db.add(cadencia)
            db.flush()
            db.add_all([PassoCadencia(cadencia_id=cadencia.id, dia=dia, canal="whatsapp", acao="x")
                        for dia in (1, 1 + (hoje if hoje and esperou == curto else esperou))])
            cadencia = cadencia.id
        camp = _campanha(quem, cadencia_id=cadencia)
        leads = _abordar(quem, camp, 40, boas, dias=42 + agora().weekday(), horas=horas)  # numa segunda-feira
        with sessao() as db:
            primeiro = db.execute(select(Mensagem.criado_em).where(Mensagem.lead_id == leads[-1])).scalar()
            db.add_all([Mensagem(lead_id=i, tenant_id=quem.ar, canal="whatsapp", campanha_id=camp, angulo="receita", corpo="Oi",
                                 criado_em=primeiro + timedelta(days=esperou)) for i in leads[boas:]])
    return {a.chave: a.texto for a in _contar(quem.ar) if a.tipo == "intervalo"}


def test_a_resposta_que_veio_antes_do_segundo_contato_nao_e_do_intervalo(marcas):
    assert _com_intervalos(marcas.quem, horas=5) == {}


def test_mudar_a_cadencia_nao_muda_o_que_ja_foi_medido(marcas):
    [(chave, texto)] = _com_intervalos(marcas.quem, horas=30, hoje=7).items()
    assert chave == "intervalo|parceiros|1" and "24 de 80" in texto


def _comecou(quem, dia_da_semana, espera, respostas, semanas=0, cadencia="", feriados=None) -> None:
    """Uma campanha de 40 com o 1º contato no dia pedido (0 = segunda) e o 2º `espera` dias depois (no fim de semana, na
    segunda; se ela entra em `feriados`, na terça). `respostas`: horas depois do 1º contato → quantas."""
    with sessao() as db:
        nome = f"{NOME} {espera} dias {cadencia}"
        cadencia = db.execute(select(Cadencia).where(Cadencia.nome == nome, Cadencia.tenant_id == quem.ar)).scalar()
        if cadencia is None:
            cadencia = Cadencia(nome=nome, tenant_id=quem.ar)
            db.add(cadencia)
            db.flush()
            db.add_all([PassoCadencia(cadencia_id=cadencia.id, dia=dia, canal="whatsapp", acao="x") for dia in (1, 1 + espera)])
        cadencia = cadencia.id
    camp = _campanha(quem, cadencia_id=cadencia)
    dias = next(n for n in range(30, 37) if (agora() - timedelta(days=n)).weekday() == dia_da_semana) + 7 * semanas
    leads = _abordar(quem, camp, 40, dias=dias, hora=10)
    with sessao() as db:
        primeiro = db.execute(select(Mensagem.criado_em).where(Mensagem.lead_id == leads[0])).scalar()
        segundo = primeiro + timedelta(days=espera)
        while segundo.weekday() >= 5 or feriados is not None and segundo.weekday() == 0:
            if segundo.weekday() == 0:
                feriados.append(segundo.date())
            segundo += timedelta(days=1)
        horas = [h for h, quantas in respostas.items() for _ in range(quantas)]
        for i, lead in enumerate(leads):
            respondeu = primeiro + timedelta(hours=horas[i]) if i < len(horas) else None
            if respondeu is None or respondeu > segundo:
                db.add(Mensagem(lead_id=lead, tenant_id=quem.ar, canal="whatsapp", campanha_id=camp, angulo="receita", corpo="Oi",
                                criado_em=segundo))
            if respondeu:
                _responder(db, quem, lead, camp, respondeu)


@pytest.mark.parametrize("dia,respostas", [(1, {24: 9, 50: 3}), (3, {24: 9, 98: 3})])
def test_o_fim_de_semana_nao_faz_de_uma_cadencia_duas(marcas, dia, respostas):
    """A cadência padrão (2 dias). A que começa na sexta sai na segunda (3 dias); a de terça, na quinta (2); a de quinta, na
    segunda (4). Respondem igual, 12 de 40, e na sexta quem lê no trabalho só responde na segunda cedo."""
    for semanas in range(3):
        _comecou(marcas.quem, dia, 2, respostas, semanas)
        _comecou(marcas.quem, 4, 2, {71: 9, 74: 3}, semanas)
    assert [a.titulo for a in _contar(marcas.quem.ar) if a.tipo == "intervalo"] == []
    assert not [x for x in _resumo(marcas.quem.ar)["andamento"] if "dias entre" in x["assunto"]]


def test_o_feriado_nao_faz_de_uma_cadencia_duas(marcas, monkeypatch):
    """Sexta antes de um feriado na segunda: o 2º contato, que cairia no domingo, sai na terça (4 dias)."""
    feriados = []
    for semanas in range(3):
        _comecou(marcas.quem, 1, 2, {24: 9, 50: 3}, semanas)
        _comecou(marcas.quem, 4, 2, {95: 9, 98: 3}, semanas, feriados=feriados)
    monkeypatch.setattr(contas.util, "feriados_nacionais", lambda ano: {d: "Feriado" for d in feriados if d.year == ano})
    assert len(set(feriados)) == 3 and [a.titulo for a in _contar(marcas.quem.ar) if a.tipo == "intervalo"] == []


def test_o_dia_em_que_a_campanha_comeca_nao_faz_o_intervalo_parecer_melhor(marcas):
    """As de 2 dias começaram na sexta (2º contato na segunda) e as de 3, na segunda e na terça (na quinta e na sexta): todas
    esperaram 3 dias e responderam igual, 9 na manhã de trabalho seguinte e 3 depois do 2º contato."""
    for semanas in range(3):
        _comecou(marcas.quem, 4, 2, {71: 9, 74: 3}, semanas)
        for dia, cadencia in ((0, "Pergunta primeiro"), (1, "Relacionamento")):
            _comecou(marcas.quem, dia, 3, {23: 9, 74: 3}, semanas, cadencia)
    assert [a.titulo for a in _contar(marcas.quem.ar) if a.tipo == "intervalo"] == []


def test_encurtar_a_cadencia_nao_faz_a_campanha_da_sexta_valer_o_numero_novo(marcas):
    """Todas esperaram 3 dias, a de terça até a sexta e a de sexta até a segunda. Depois a cadência passa para 2 dias."""
    for semanas in range(3):
        _comecou(marcas.quem, 1, 3, {24: 9, 74: 3}, semanas)
        _comecou(marcas.quem, 4, 3, {71: 9, 74: 3}, semanas)
    with sessao() as db:
        cadencia = db.execute(select(Cadencia.id).where(Cadencia.nome == f"{NOME} 3 dias ", Cadencia.tenant_id == marcas.quem.ar))
        db.execute(update(PassoCadencia).where(PassoCadencia.cadencia_id == cadencia.scalar_one(), PassoCadencia.dia == 4).values(
            dia=3))
    assert [a.titulo for a in _contar(marcas.quem.ar) if a.tipo == "intervalo"] == []
    assert not [x for x in _resumo(marcas.quem.ar)["andamento"] if "dias entre" in x["assunto"]]


def test_dois_intervalos_de_verdade_sao_comparados_pelos_dias_da_cadencia(marcas):
    """2 dias contra 5, com campanhas na terça e na sexta: a de 2 dias que começou na sexta saiu na segunda, e conta como 2."""
    for espera, boas in ((2, 12), (5, 3)):
        for dia in (1, 4):
            fim_de_semana = {5: 2, 6: 1}.get((dia + espera) % 7, 0)
            for semanas in range(2):
                _comecou(marcas.quem, dia, espera, {(espera + fim_de_semana) * 24 + 2: boas}, semanas, cadencia=str(dia))
    [achado] = [a for a in _contar(marcas.quem.ar) if a.tipo == "intervalo"]
    assert achado.chave == "intervalo|parceiros|2" and "48 de 160" in achado.texto and "12 de 160" in achado.texto


def test_encurtar_um_pouco_a_cadencia_nao_muda_o_que_ja_foi_medido(marcas):
    """Esperavam 3 dias e hoje a cadência diz 1: parece o fim de semana, mas nenhuma empresa esperou só 1."""
    [(chave, texto)] = _com_intervalos(marcas.quem, horas=80, hoje=1, curto=3, longo=10).items()
    assert chave == "intervalo|parceiros|3" and "24 de 80" in texto
