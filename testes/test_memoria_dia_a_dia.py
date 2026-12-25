"""O dia a dia da equipe com a memória do lead: o que a ficha, as Oportunidades, o Dashboard e a Inteligência dizem em cada
situação, e o que os botões mudam (revisão de 24/12/2026). O básico é testado em test_memoria.py e test_memoria_telas.py."""
import re
from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import and_, delete, func, select, update

from app import agente_ferramentas, agente_ia, aprendizado, conexoes, config, hoje, leads_servico, memoria, score, sdr
from app.banco import agora, gravar_config, gravar_config_da_ar, sessao
from app.modelos import (Aprendizado, ConexaoWhatsApp, ConfiguracaoAR, Historico, Lead, MemoriaLead, Mensagem, Oportunidade,
                         Tarefa, Usuario)
from app.seguranca import limite_pedidos
from conftest import csrf_de
from test_agente import _logar, _Sessao
from test_memoria import (NOME, _campanha, _fila, _lead, _limpo, _msg, _pede_retorno, _responde, _retornos,  # noqa: F401
                          _situacao, _visao, _wl, marcas, robo)
from test_memoria_telas import _cartao, _hoje, _lido, _oportunidade, _retorno_em, _texto
from test_whatsapp_oficial_renovacao import _assinado, _aviso, _botao, _conta

FONE = "81987008001"
DIA = 60 * 24  # em minutos


def _dela(marcas, fone=FONE, **campos) -> int:
    """Um lead que a vendedora da MS já atende: as mensagens dele não passam por Oportunidades."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=fone, **campos)
    _mudar(Lead, Lead.id == lead, status="Humano assumiu")
    return lead


def _mudar(tabela, onde, **valores):
    with sessao() as db:
        db.execute(update(tabela).where(onde).values(**valores))


def _clicar(quem, *enderecos, **dados) -> list[str]:
    """Os cliques de uma pessoa nos botões das telas; devolve o texto das páginas que voltam."""
    c = _logar(quem)
    dados["csrf"], paginas = csrf_de(c.get("/agenda").text), []
    for endereco in enderecos:
        r = c.post(endereco, data=dados)
        assert r.status_code == 200, endereco
        paginas.append(_texto(r.text))
    return paginas


def _tarefa(marcas, lead, dias, **campos):
    with sessao() as db:
        db.add(Tarefa(**{**dict(tipo="followup", status="pendente", lead_id=lead, tenant_id=marcas.ms, canal="whatsapp",
                                usuario_id=marcas.ms_vendedora.id, data=date.today() + timedelta(days=dias), hora="10:00",
                                acao="Mandar a tabela", criado_em=agora() - timedelta(days=20)), **campos}))


# ---------------------------------------------------------------- a próxima ação
@pytest.mark.parametrize("dias,acao,motivo", [(0, "aguardar", ""), (4, "fazer_followup", "Ele escreveu em ")])
def test_os_dias_de_silencio_contam_da_ultima_mensagem_da_conversa(marcas, robo, dias, acao, motivo):
    """Mandamos há dias e ele respondeu agora "te aviso": ninguém cobra. Se foi ele que parou, a frase não culpa o lead."""
    lead = _dela(marcas)
    _wl(marcas.ms, FONE, "Quantos certificados vocês emitem?", ha=DIA * (dias + 5))
    _msg(lead, "Vou levantar e te aviso", ha=DIA * dias + 60)
    _responde(robo, acao="aguardar", acao_texto="Esperar ele levantar.")
    memoria.ler(lead)
    v = _visao(lead, marcas.ms_vendedora.id)["acao"]
    assert v["codigo"] == acao and v["motivo"].startswith(motivo)


@pytest.mark.parametrize("antes", ["Vendeu", "Perdido", "o dia pedido chegou"])
def test_quem_volta_a_escrever_recebe_a_resposta_que_a_ia_sugeriu(marcas, robo, antes):
    """Comprou, foi encerrado ou pediu um dia que já chegou: a mensagem nova dele vale mais que o que era antes dela."""
    lead = _dela(marcas)
    _msg(lead, "Quero saber mais", ha=DIA * 3)
    if antes == "Perdido":
        with sessao() as db:
            leads_servico.mudar_status(db, db.get(Lead, lead), "Perdido", db.get(Usuario, marcas.ms_vendedora.id), "Preço")
    elif antes == "Vendeu":
        op = _oportunidade(lead)
        _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/atendida", resultado="Vendeu")
        _mudar(Oportunidade, Oportunidade.id == op, assumida_em=agora() - timedelta(days=2))
    _mudar(Historico, Historico.lead_id == lead, criado_em=agora() - timedelta(days=2))
    _msg(lead, "Falei com o sócio. Me manda o link", ha=30)
    _responde(robo, intencao="compra", interesse="alto", acao="responder", acao_texto="Mandar o link agora.",
              acao_motivo="Ele quer fechar.", mensagem="Que bom, João! Segue o link.")
    memoria.ler(lead)
    if antes == "o dia pedido chegou":
        _mudar(MemoriaLead, MemoriaLead.lead_id == lead, retorno_em=date.today())
    v = _visao(lead, marcas.ms_vendedora.id)
    assert (v["acao"]["texto"], v["mensagem"], v["espera"]) == ("Mandar o link agora.", "Que bom, João! Segue o link.", True)


def test_a_ficha_so_sugere_perdido_quando_nao_ha_mais_o_que_fazer(marcas, robo):
    lead = _dela(marcas)
    _msg(lead, "Não temos interesse", ha=DIA * 2)
    _responde(robo, intencao="sem_interesse", interesse="nenhum", acao="encerrar", acao_texto="Agradecer e encerrar.")
    memoria.ler(lead)
    assert _visao(lead, marcas.ms_vendedora.id)["status_sugerido"]["status"] == "Perdido"
    _mudar(MemoriaLead, MemoriaLead.lead_id == lead, lida_ate=agora() - timedelta(days=1))
    _msg(lead, "Mudei de ideia: quanto custa?", ha=20)
    v = _visao(lead, marcas.ms_vendedora.id)
    assert (v["acao"]["codigo"], v["status_sugerido"]) == ("responder", None)


def test_quem_so_escreveu_a_senha_continua_esperando_resposta(marcas, robo):
    """A IA não lê senha: a leitura vazia não pode tirar o lead da lista de quem espera."""
    lead = _dela(marcas)
    _wl(marcas.ms, FONE, "Seu certificado foi emitido.", ha=DIA)
    _msg(lead, "Esqueci a senha do meu certificado, me ajudam?", ha=60)
    memoria.ler(lead)
    assert not robo.pedidos
    assert _visao(lead, marcas.ms_vendedora.id)["acao"]["codigo"] == "responder"
    assert lead in _hoje(marcas.ms_vendedora.id)["escreveram"]


def test_a_sugestao_velha_nao_volta_quando_a_ia_desiste_de_ler(marcas, robo):
    lead = _dela(marcas)
    _msg(lead, "Quanto tempo demora?", ha=DIA * 2)
    _responde(robo, acao="responder", acao_texto="Explicar o prazo.", mensagem="Sai no mesmo dia. Quer agendar?")
    memoria.ler(lead)
    _mudar(MemoriaLead, MemoriaLead.lead_id == lead, lida_ate=agora() - timedelta(hours=47))
    _msg(lead, "Preciso cancelar o pedido de ontem", ha=30)
    robo.resposta = agente_ia.SemResposta("fora do formato")
    for _ in range(4):
        _mudar(MemoriaLead, MemoriaLead.lead_id == lead, espera_ate=None)
        memoria.rodada()
    assert len(robo.pedidos) == 5
    v = _visao(lead, marcas.ms_vendedora.id)
    assert (v["acao"]["texto"], v["mensagem"]) == ("Responder à última mensagem dele.", "") and v["espera"]


def test_o_aviso_de_vencimento_que_sai_sozinho_nao_responde_ninguem(marcas, robo):
    lead = _retorno_em(marcas, robo, 0, FONE)
    _mudar(Lead, Lead.id == lead, status="Humano assumiu")
    _mudar(Tarefa, Tarefa.lead_id == lead, criado_em=agora() - timedelta(days=20))
    outro = _dela(marcas, "81987008002")
    _msg(outro, "Meu certificado deu erro, conseguem ver hoje?", ha=60)
    for quem in (lead, outro):
        _msg(quem, "O certificado da Filial vence em 30 dias.", dele=False, ha=1, angulo="renov_aviso")
    with sessao() as db:
        memoria.cuidar(db)
    assert [t.status for t in _retornos(lead)] == ["pendente"]
    dela = _hoje(marcas.ms_vendedora.id)
    assert lead in dela["retomar"] and outro in dela["escreveram"]


def test_ja_renovei_no_aviso_oficial_nao_espera_resposta(marcas, cliente):
    """O sistema já marcou o certificado como Renovado: não há o que responder."""
    for chave in list(limite_pedidos._eventos):
        limite_pedidos.zerar(chave)
    with sessao() as db:
        _conta(db)
        aviso = _aviso(db, f"{NOME} LTDA", "81987003018")
        aviso.lead.observacoes = NOME
        db.commit()
        tarefa, lead = aviso.id, aviso.lead_id
    assert _assinado(cliente, _botao("5581987003018", f"renov:renovei:{tarefa}", "Já renovei")).status_code == 200
    with sessao() as db:
        assert db.get(Lead, lead).classificacao_resposta == "JÁ RENOVOU"
        ultimas = memoria._ultimas(db, [db.get(Lead, lead)])
    assert ultimas[lead][0] is None


def test_ja_renovei_que_alguem_precisa_conferir_espera_a_equipe(marcas):
    """Com vários certificados, o sistema não sabe qual ele renovou: abre um cartão e o toque continua esperando alguém."""
    lead = _dela(marcas)
    _msg(lead, "[botão] Já renovei", ha=60)
    op = _oportunidade(lead)
    assert _visao(lead, marcas.ms_vendedora.id)["espera"]
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo="Já renovou")
    assert not _visao(lead, marcas.ms_vendedora.id)["espera"]


def test_lead_com_os_dados_apagados_nao_vira_pediu_para_sair(marcas):
    etapa, _ = _situacao(anonimizado=True, status="Perdido")
    assert etapa != "optout"
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    with sessao() as db:
        leads_servico.anonimizar(db.get(Lead, lead))
    v = _visao(lead, marcas.ms_admin.id)
    assert v["acao"]["codigo"] == "encerrar" and v["acao"]["motivo"] == "Os dados deste lead foram apagados."


@pytest.mark.parametrize("dias", [1, 5, 30])
def test_a_despedida_da_equipe_nao_reabre_quem_recusou(marcas, robo, dias):
    """Ele recusou, a IA leu e a vendedora respondeu "Tudo bem, obrigada!": continua para encerrar, com o botão de Perdido."""
    lead = _dela(marcas)
    _msg(lead, "Obrigado, mas não tenho interesse", ha=DIA * dias + 60)
    _responde(robo, intencao="sem_interesse", interesse="nenhum", acao="encerrar", acao_texto="Agradecer e encerrar.")
    memoria.ler(lead)
    _mudar(MemoriaLead, MemoriaLead.lead_id == lead, lida_ate=agora() - timedelta(days=dias, minutes=54))
    _msg(lead, "Tudo bem, obrigada!", dele=False, ha=DIA * dias, usuario_id=marcas.ms_vendedora.id)
    v = _visao(lead, marcas.ms_vendedora.id)
    assert v["acao"]["codigo"] == "encerrar" and v["status_sugerido"] == {"status": "Perdido", "motivo": "Sem interesse"}


@pytest.mark.parametrize("resultado", config.RESULTADOS_FECHADOS)
def test_o_resultado_anotado_dias_depois_fecha_a_conversa(marcas, robo, resultado):
    """Atendeu há 20 dias, a venda fechou há 12 e alguém só anotou há 9: ninguém cobra o lead nem paga outra leitura."""
    lead = _dela(marcas)
    _msg(lead, "Quero emitir. Como faço?", ha=DIA * 20)
    _responde(robo, acao="responder", mensagem="Segue o link, João!")
    memoria.ler(lead)
    op = _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == op, status="assumida", responsavel_id=marcas.ms_vendedora.id,
           criado_em=agora() - timedelta(days=20), assumida_em=agora() - timedelta(days=20))
    _msg(lead, "Pode emitir, já paguei", ha=DIA * 12)
    _msg(lead, "Emitido! Obrigada", dele=False, ha=DIA * 12 - 30, usuario_id=marcas.ms_vendedora.id)
    _mudar(MemoriaLead, MemoriaLead.lead_id == lead, lida_ate=agora() - timedelta(days=12, minutes=-1))
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/resultado", resultado=resultado)
    v = _visao(lead, marcas.ms_vendedora.id)
    assert (v["etapa"]["codigo"], v["resultado"], v["acao"]) == ("conversao", resultado, None)
    _mudar(Historico, Historico.lead_id == lead, criado_em=agora() - timedelta(days=9))
    _mudar(Lead, Lead.id == lead, ultimo_contato=agora() - timedelta(days=12), criado_em=agora() - timedelta(days=90))
    with _Sessao(marcas.ms_vendedora.id) as consultas:
        assert hoje.itens(consultas.db, consultas.usuario)["esfriando"] == []
    with sessao() as db:
        memoria.cuidar(db)
        assert not db.execute(select(MemoriaLead.reler).where(MemoriaLead.lead_id == lead)).scalar()
    _msg(lead, "Oi! Preciso de outro certificado", ha=DIA * 5)  # é outra conversa
    assert _visao(lead, marcas.ms_vendedora.id)["acao"]["codigo"] == "responder"


def test_nao_quis_anotado_no_fim_da_conversa_encerra(marcas, robo):
    lead = _dela(marcas)
    op = _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == op, status="assumida", responsavel_id=marcas.ms_vendedora.id,
           criado_em=agora() - timedelta(days=10), assumida_em=agora() - timedelta(days=10))
    _msg(lead, "Achei caro, vou ficar com o meu", ha=DIA * 5)
    _msg(lead, "Tudo bem, obrigada!", dele=False, ha=DIA * 5 - 10, usuario_id=marcas.ms_vendedora.id)
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/resultado", resultado=config.RESULTADO_NAO_QUIS)
    v = _visao(lead, marcas.ms_vendedora.id)
    assert (v["etapa"]["codigo"], v["resultado"], v["acao"]["codigo"]) == ("sem_interesse", config.RESULTADO_NAO_QUIS, "encerrar")


def _atendida(marcas, lead, dias, motivo="") -> int:
    """Um cartão que a vendedora marcou como atendido há `dias`."""
    op = _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == op, status="assumida", motivo=motivo, responsavel_id=marcas.ms_vendedora.id,
           criado_em=agora() - timedelta(days=dias, hours=1), assumida_em=agora() - timedelta(days=dias))
    return op


def _anota(marcas, op, resultado, **dados) -> str:
    return _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/resultado", resultado=resultado, **dados)[0]


def _na_ficha(marcas, lead) -> str:
    acao = _visao(lead, marcas.ms_vendedora.id)["acao"]
    return acao["codigo"] if acao else ""


@pytest.mark.parametrize("ligado", ["1", "0"])
def test_o_vendeu_diz_onde_lancar_a_venda_so_com_a_tela_ligada(marcas, ligado):
    op, onde = _atendida(marcas, _dela(marcas), 1), "Para entrar na comissão, lance a venda em Vendas."
    with sessao() as db:
        gravar_config_da_ar(db, marcas.ms, "mostrar_vendas", ligado)
    try:
        assert (onde in _anota(marcas, op, "Vendeu")) is (ligado == "1")
    finally:
        with sessao() as db:
            db.execute(delete(ConfiguracaoAR).where(ConfiguracaoAR.tenant_id == marcas.ms,
                                                    ConfiguracaoAR.chave == "mostrar_vendas"))


@pytest.mark.parametrize("dias", [1, 7])
def test_anotar_nao_quis_nao_esconde_a_mensagem_que_ninguem_viu(marcas, robo, dias):
    """O "Não quis" é do que ele disse antes. A tela estava aberta quando ele voltou atrás: a mensagem espera alguém, antes e
    depois de a IA ler."""
    lead = _dela(marcas)
    op = _atendida(marcas, lead, dias)
    _msg(lead, "Está caro", ha=DIA * dias + 90)
    _msg(lead, "Tudo bem, obrigada!", dele=False, ha=DIA * dias - 10, usuario_id=marcas.ms_vendedora.id)
    chegou = _msg(lead, "Pensei melhor, quero fechar. Como faço?", ha=60)
    velha = (chegou - timedelta(days=dias)).isoformat()
    aviso = _anota(marcas, op, config.RESULTADO_NAO_QUIS, viu=velha)
    assert "A última mensagem dele ainda espera resposta." in aviso
    for _ in range(2):
        assert lead in _hoje(marcas.ms_vendedora.id)["escreveram"] and _na_ficha(marcas, lead) == "responder"
        _responde(robo, acao="responder", intencao="compra", interesse="alto", mensagem="Que bom, João! Segue o link.")
        memoria.ler(lead)


def test_nao_quis_de_quem_viu_a_mensagem_encerra_a_conversa(marcas, robo):
    """Ele recusou por áudio e ninguém respondeu. A tela pergunta antes, e quem confirma já sabe o que ele disse."""
    lead = _dela(marcas)
    op = _atendida(marcas, lead, 2)
    _msg(lead, "[áudio]", ha=60)
    c = _logar(marcas.ms_vendedora)
    formulario = re.search(rf'<form[^>]*action="/oportunidades/{op}/resultado".*?</form>', c.get("/oportunidades?ver=atendidas").text,
                           re.S).group(0)
    (viu,) = re.findall(r'name="viu" value="([^"]+)"', formulario)
    assert re.findall(r'value="([^"]+)" data-confirmar="O lead escreveu em ', formulario) == [config.RESULTADO_NAO_QUIS]
    aviso = _anota(marcas, op, config.RESULTADO_NAO_QUIS, viu=viu)
    assert "espera resposta" not in aviso and _na_ficha(marcas, lead) == "encerrar"
    assert lead not in _hoje(marcas.ms_vendedora.id)["escreveram"]
    assert 'name="viu"' not in c.get("/oportunidades?ver=novas").text


def test_o_pedido_que_a_ia_ainda_nao_leu_sobrevive_ao_nao_quis_do_cartao_velho(marcas, robo):
    lead = _dela(marcas)
    velha = _atendida(marcas, lead, 59)
    _msg(lead, "me chama mês que vem", ha=60)
    _anota(marcas, velha, config.RESULTADO_NAO_QUIS)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    assert [t.status for t in _retornos(lead)] == ["pendente"]


@pytest.mark.parametrize("resultado", [config.RESULTADO_NAO_QUIS, "Vendeu"])
def test_anotar_o_cartao_antigo_nao_mexe_na_conversa_do_mais_novo(marcas, robo, resultado):
    """Dois cartões do mesmo lead: cada resultado vale para a conversa dele, e o desfeito some sem trazer o outro de volta."""
    lead = _dela(marcas)
    antigo, novo = _atendida(marcas, lead, 60), _atendida(marcas, lead, 9)
    _msg(lead, "Voltei. Quanto fica o e-CNPJ?", ha=DIA * 9 + 60)
    _msg(lead, "Mandei a proposta, João. O que achou?", dele=False, ha=DIA * 9 - 10, usuario_id=marcas.ms_vendedora.id)
    assert _na_ficha(marcas, lead) == "fazer_followup"
    _anota(marcas, antigo, resultado)
    assert _na_ficha(marcas, lead) == "fazer_followup"
    _anota(marcas, novo, resultado)
    assert _na_ficha(marcas, lead) in ("encerrar", "")
    _anota(marcas, novo, "")
    assert _na_ficha(marcas, lead) == "fazer_followup"


def test_vendeu_nao_vale_para_o_pedido_novo_que_ainda_esperava(marcas):
    """Vendeu há 20 dias, ele pediu outro há 6 e ela só anotou depois: respondido o pedido novo, alguém cobra se ele sumir."""
    lead = _dela(marcas)
    op = _atendida(marcas, lead, 20)
    _msg(lead, "Quero emitir um e-CNPJ", ha=DIA * 20 + 60)
    _msg(lead, "Oi! Agora preciso de um e-CPF também", ha=DIA * 6 + 60)
    _anota(marcas, op, "Vendeu")
    assert _na_ficha(marcas, lead) == "responder"
    _msg(lead, "Claro! Me manda o CPF, por favor?", dele=False, ha=DIA * 6, usuario_id=marcas.ms_vendedora.id)
    assert _na_ficha(marcas, lead) == "fazer_followup"


def test_vendeu_anotado_dias_depois_vale_quando_o_cliente_agradece(marcas):
    """A venda fechou por telefone, e a última palavra escrita era dele. O "obrigado" do dia seguinte não abre outra conversa."""
    lead = _dela(marcas)
    op = _atendida(marcas, lead, 20)
    _msg(lead, "Ok, vou ver com meu sócio", ha=DIA * 20 - 60)
    _anota(marcas, op, "Vendeu")
    _msg(lead, "Recebi o certificado, obrigado!", ha=0)
    _msg(lead, "Por nada, João!", dele=False, ha=0, usuario_id=marcas.ms_vendedora.id)
    assert _visao(lead, marcas.ms_vendedora.id)["resultado"] == "Vendeu"


@pytest.mark.parametrize("dias", [0, 5])
def test_quem_recusou_e_voltou_a_falar_nao_fica_para_encerrar(marcas, robo, dias):
    """A IA viu a recusa, ele mandou um áudio em seguida e a equipe respondeu: a conversa abriu de novo."""
    lead = _dela(marcas)
    _msg(lead, "Obrigado, mas não tenho interesse", ha=DIA * dias + 360)
    _responde(robo, intencao="sem_interesse", interesse="nenhum", acao="encerrar", acao_texto="Agradecer e encerrar.")
    memoria.ler(lead)
    _mudar(MemoriaLead, MemoriaLead.lead_id == lead, lida_ate=agora() - timedelta(days=dias, minutes=359))
    _msg(lead, "[áudio]", ha=DIA * dias + 300)
    assert _na_ficha(marcas, lead) == "responder"
    _msg(lead, "Fica R$ 150. Quer que eu emita hoje?", dele=False, ha=DIA * dias + 240, usuario_id=marcas.ms_vendedora.id)
    v = _visao(lead, marcas.ms_vendedora.id)
    assert (v["acao"]["codigo"], v["status_sugerido"]) == ("fazer_followup" if dias else "aguardar", None)


def test_quem_parou_so_os_avisos_e_negocia_com_a_equipe_aparece(marcas):
    """O SAIR de um aviso de vencimento para só aquele certificado. Meses depois ele fala com a equipe."""
    lead = _dela(marcas)
    _mudar(Lead, Lead.id == lead, classificacao_resposta="OPT-OUT", status="Negociação")
    _msg(lead, "Pode emitir, sim", ha=60)
    assert lead in _hoje(marcas.ms_vendedora.id)["escreveram"]


# ---------------------------------------------------------------- o retorno combinado
@pytest.mark.parametrize("desfaz", ["", "Combinou retorno", "voltar para novas"])
def test_desfazer_devolve_o_dia_que_ele_pediu(marcas, robo, desfaz):
    """Clicou no botão do lado e corrigiu: o retorno que caiu com o primeiro clique volta."""
    lead = _dela(marcas)
    descarte = desfaz == "voltar para novas"
    op = _oportunidade(lead) if descarte else _atendida(marcas, lead, 1)
    _msg(lead, "Agora não consigo, me chama mês que vem", ha=60)
    _msg(lead, "Combinado, João!", dele=False, ha=50, usuario_id=marcas.ms_vendedora.id)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    if descarte:
        _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo="Sem interesse")
    else:
        _anota(marcas, op, config.RESULTADO_NAO_QUIS)
    assert [t.status for t in _retornos(lead)] == ["cancelada"]
    if descarte:
        _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/reabrir")
    else:
        aviso = _anota(marcas, op, desfaz)
        assert ("O dia que ele pediu já está marcado." in aviso) == bool(desfaz)
    assert [(t.status, t.resultado, t.concluida_em) for t in _retornos(lead)] == [("pendente", "", None)]


def test_o_retorno_atrasado_tambem_volta_quando_o_clique_foi_engano(marcas, robo):
    lead = _retorno_em(marcas, robo, -1, FONE)
    op = _atendida(marcas, lead, 0)
    for resultado, onde in ((config.RESULTADO_NAO_QUIS, []), ("", [lead])):
        _anota(marcas, op, resultado)
        assert _hoje(marcas.ms_vendedora.id)["retomar"] == onde


@pytest.mark.parametrize("ha_dias,volta", [(2, True), (45, False)])
def test_o_dia_que_ja_passou_nao_volta_semanas_depois(marcas, robo, ha_dias, volta):
    """Não quis em novembro, e o dia que ele tinha pedido passou. Em dezembro ele compra: o dia não volta como atrasado."""
    lead, quando = _retorno_em(marcas, robo, 1 - ha_dias, FONE), agora() - timedelta(days=ha_dias)
    op = _atendida(marcas, lead, 0)
    _anota(marcas, op, config.RESULTADO_NAO_QUIS)
    _mudar(Oportunidade, Oportunidade.id == op, assumida_em=quando, motivo_em=quando)
    _mudar(Tarefa, Tarefa.lead_id == lead, concluida_em=quando)
    assert ("O dia que ele pediu já está marcado." in _anota(marcas, op, "Combinou retorno")) == volta
    assert bool(_dias(lead)) == volta


@pytest.mark.parametrize("adiou", [False, True])
@pytest.mark.parametrize("pediu_outro", [True, False])
@pytest.mark.parametrize("desfaz", ["", "Vendeu", "voltar para novas"])
def test_o_dia_antigo_nao_volta_se_ele_ja_mudou_de_ideia(marcas, robo, desfaz, pediu_outro, adiou):
    """Pediu para março (e a vendedora ainda adiou), a equipe anotou "Não quis" e ele escreveu de novo: vale o que ele disse
    depois."""
    lead, antes = _dela(marcas), agora() - timedelta(hours=1)
    _msg(lead, "Agora não consigo, me chama em março", ha=90)
    op = _oportunidade(lead) if desfaz == "voltar para novas" else _atendida(marcas, lead, 0)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=60), frase="me chama em março"))
    memoria.ler(lead)
    if adiou:
        _clicar(marcas.ms_vendedora, f"/agenda/{_retornos(lead)[0].id}/remarcar",
                data=(date.today() + timedelta(days=70)).isoformat())
    if desfaz == "voltar para novas":
        _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo="Sem interesse")
    else:
        _anota(marcas, op, config.RESULTADO_NAO_QUIS)
    assert _dias(lead) == []
    _mudar(Oportunidade, Oportunidade.id == op, assumida_em=antes, motivo_em=antes)
    _mudar(Tarefa, Tarefa.lead_id == lead, concluida_em=antes)
    _msg(lead, "Mudei de ideia, me liga depois de amanhã" if pediu_outro else "Mudei de ideia, quero fechar agora", ha=30)
    _responde(robo, acao="aguardar" if pediu_outro else "responder", retorno=_pede_retorno(
        date.today() + timedelta(days=2), frase="me liga depois de amanhã", mensagem=2) if pediu_outro else None)
    memoria.ler(lead)
    _mudar(Tarefa, (Tarefa.lead_id == lead) & (Tarefa.status == "pendente"), status="feita", concluida_em=agora())  # e ela ligou
    if desfaz == "voltar para novas":
        _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/reabrir")
    else:
        _anota(marcas, op, desfaz)
    assert [t.status for t in _retornos(lead)] == ["cancelada", *["feita"] * pediu_outro]


def test_desfazer_nao_traz_de_volta_o_retorno_que_caiu_em_outra_conversa(marcas, robo):
    lead = _retorno_em(marcas, robo, 40, FONE)
    velha = _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == velha, status="assumida", motivo=config.RESULTADO_NAO_QUIS,
           assumida_em=agora() - timedelta(days=30), motivo_em=agora() - timedelta(days=30))
    _mudar(Tarefa, Tarefa.lead_id == lead, status="cancelada", resultado=memoria.NAO_QUIS,
           concluida_em=agora() - timedelta(days=30))
    nova = _atendida(marcas, lead, 0)
    _anota(marcas, nova, config.RESULTADO_NAO_QUIS)
    _anota(marcas, nova, "")
    assert [t.status for t in _retornos(lead)] == ["cancelada"]
    # e o cartão antigo, anotado com o novo já aberto, não cancelou nada: desfazer ali não devolve o que caiu no novo
    lead = _retorno_em(marcas, robo, 40, "81987008002")
    antigo, novo = _atendida(marcas, lead, 60), _atendida(marcas, lead, 0)
    for op in (antigo, novo):
        _anota(marcas, op, config.RESULTADO_NAO_QUIS)
    _anota(marcas, antigo, "")
    assert [t.status for t in _retornos(lead)] == ["cancelada"]


@pytest.mark.parametrize("leu_antes", [True, False])
def test_a_data_de_um_robo_descartado_nao_fica_no_lugar_da_que_ele_pediu(marcas, robo, leu_antes):
    """Ele pediu fevereiro; dias depois a ausência do escritório disse "a partir de 5 de janeiro" e a equipe descartou como
    robô, antes ou depois de a IA ler. Nem a próxima leitura traz a data do robô de volta."""
    lead, dele = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE), date.today() + timedelta(days=40)
    _msg(lead, "Agora não, me chama em fevereiro", ha=DIA * 3)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(dele, frase="me chama em fevereiro"))
    memoria.ler(lead)
    (pedido,) = _retornos(lead)
    ausencia, op = "Estamos em recesso. Nos chame a partir de 5 de janeiro.", _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == op, resposta=ausencia)
    _msg(lead, ausencia, ha=60)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=12), mensagem=2,
                                                           frase="Nos chame a partir de 5 de janeiro"))
    if leu_antes:
        memoria.ler(lead)
        assert [t.status for t in _retornos(lead)] == ["cancelada", "pendente"]
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo=config.MOTIVO_ROBO)
    for texto in ("Bom dia", "Tudo bem?"):
        assert [(t.id, t.data) for t in _retornos(lead) if t.status == "pendente"] == [(pedido.id, pedido.data)]
        _msg(lead, texto, ha=1)
        memoria.ler(lead)
        assert ausencia not in [m["texto"] for m in robo.pedidos[-1]["mensagens"]]


def test_combinado_antes_da_hora_nao_encerra_o_retorno(marcas, robo, monkeypatch):
    """Ele pediu "às 15h": o "combinado, te chamo às 15h" das 10h não é a conversa marcada; a das 15h é."""
    relogio = {"agora": datetime.combine(date.today() - timedelta(days=20), time(10))}
    monkeypatch.setattr(memoria, "agora", lambda: relogio["agora"])
    lead = _dela(marcas)
    _msg(lead, "me chama mês que vem às 15h", quando=relogio["agora"] - timedelta(hours=1))
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=10), hora="15:00"))
    memoria.ler(lead)
    _mudar(Tarefa, Tarefa.lead_id == lead, data=date.today(), criado_em=relogio["agora"])
    situacao = []
    for hora in (10, 15):
        fala = datetime.combine(date.today(), time(hora, 5))
        _msg(lead, "Combinado, te chamo às 15h", dele=False, quando=fala, usuario_id=marcas.ms_vendedora.id)
        relogio["agora"] = fala + timedelta(minutes=50)
        with sessao() as db:
            memoria.cuidar(db)
        situacao.append(_retornos(lead)[0].status)
    assert situacao == ["pendente", "feita"]


@pytest.mark.parametrize("dias,marcados", [(60, 1), (2, 0)])
def test_tarefa_da_equipe_longe_nao_ocupa_o_lugar_do_dia_que_ele_pediu(marcas, robo, dias, marcados):
    lead = _dela(marcas)
    _tarefa(marcas, lead, dias, tipo="reuniao")
    _msg(lead, "Agora não consigo, me chama amanhã", ha=60)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=1), frase="me chama amanhã"))
    memoria.ler(lead)
    assert len(_retornos(lead)) == marcados


def _do_robo(marcas, robo, lead, texto, dia=None, ha=60) -> int:
    """Chega uma mensagem (que é, ou parece ser, de robô), a IA lê e entende que pede para falar no `dia`."""
    op = _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == op, resposta=texto, criado_em=agora() - timedelta(minutes=ha))
    _msg(lead, texto, ha=ha)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(dia, frase=texto) if dia else None)
    memoria.ler(lead)
    return op


def _dias(lead) -> list[date]:
    return [t.data for t in _retornos(lead) if t.status == "pendente"]


def test_descartar_robos_so_tira_o_dia_que_eles_criaram(marcas, robo):
    """O dia que a vendedora remarcou fica, e o que o lead pediu volta uma vez só, mesmo com dois robôs descartados."""
    remarcado, pedido = _retorno_em(marcas, robo, 5, FONE), _retorno_em(marcas, robo, 30, "81987008002")
    dias = {lead: _dias(lead) for lead in (remarcado, pedido)}  # o primeiro, uma pessoa mudou do dia 30 para o 5
    _mudar(MemoriaLead, MemoriaLead.lead_id == pedido, retorno_em=dias[pedido][0])  # no outro, ninguém mexeu
    for lead in dias:
        _mudar(Tarefa, Tarefa.lead_id == lead, criado_em=agora() - timedelta(days=2))
        _mudar(MemoriaLead, MemoriaLead.lead_id == lead, retorno_pedido_em=agora() - timedelta(days=2))
        _mudar(Mensagem, Mensagem.lead_id == lead, criado_em=agora() - timedelta(days=2))
        do_robo = _do_robo(marcas, robo, lead, "Estamos em recesso. Nos chame a partir do dia 12.", date.today() + timedelta(days=12))
        outro = _do_robo(marcas, robo, lead, "Olá! Seu chamado foi registrado com sucesso.", ha=10)
        assert _dias(lead) != dias[lead]
        for op in (do_robo, outro):
            _mudar(Oportunidade, Oportunidade.id == op, status="nova")
            _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo=config.MOTIVO_ROBO)
            assert _dias(lead) == dias[lead]


@pytest.mark.parametrize("adiou", [False, True])
def test_desfazer_o_descarte_de_robo_devolve_o_ultimo_dia_e_a_leitura(marcas, robo, adiou):
    """A equipe achou que era robô e era gente: vale o último dia que ele pediu, e a IA lê a mensagem que não tinha lido. O dia
    que a vendedora tinha adiado fica junto, como estava."""
    lead, ultimo = _retorno_em(marcas, robo, 30, FONE), date.today() + timedelta(days=60)
    _mudar(MemoriaLead, MemoriaLead.lead_id == lead, retorno_pedido_em=agora() - timedelta(days=2),
           retorno_em=_dias(lead)[0] - timedelta(days=5 * adiou))
    _mudar(Tarefa, Tarefa.lead_id == lead, criado_em=agora() - timedelta(days=2))
    op = _do_robo(marcas, robo, lead, "Pensando melhor, me chama daqui a 60 dias", ultimo)
    assert len(_dias(lead)) == 1 + adiou and _dias(lead)[-1] == _retornos(lead)[-1].data >= ultimo
    valendo = _dias(lead)
    for _ in range(2):  # e de novo, se ela trocar de ideia
        _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo=config.MOTIVO_ROBO)
        assert _dias(lead) == [_retornos(lead)[0].data]
        _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/reabrir")
        assert _dias(lead) == valendo
    # descartada logo que chegou, a IA nem leu; desfeito o descarte, ela lê
    novo = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone="81987008002")
    _msg(novo, "Tenho interesse, me chama daqui a 60 dias", ha=30)
    op = _oportunidade(novo)
    _mudar(Oportunidade, Oportunidade.id == op, resposta="Tenho interesse, me chama daqui a 60 dias",
           criado_em=agora() - timedelta(minutes=30))
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo=config.MOTIVO_ROBO)
    robo.pedidos.clear()
    assert (memoria.ler(novo), robo.pedidos) == (False, [])
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/reabrir")
    with sessao() as db:
        assert novo in memoria.para_ler(db, marcas.ms)
        assert memoria.pedir(db, db.get(Lead, novo)) == ""


@pytest.mark.parametrize("motivo,leu_antes", [("Sem interesse", True), ("Sem interesse", False),
                                              ("Pediu para não receber", True), ("Já renovou", False)])
def test_resposta_descartada_nao_deixa_retorno_marcado(marcas, robo, motivo, leu_antes):
    lead = _dela(marcas)
    _msg(lead, "me chama mês que vem", ha=60)
    op = _oportunidade(lead)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    if leu_antes:
        memoria.ler(lead)
        assert [t.status for t in _retornos(lead)] == ["pendente"]
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo=motivo)
    memoria.ler(lead)
    assert "pendente" not in [t.status for t in _retornos(lead)]


@pytest.mark.parametrize("engano", ["Sem interesse", config.RESULTADO_NAO_QUIS])
def test_o_dia_que_a_ia_leu_com_a_conversa_encerrada_volta_quando_desfazem(marcas, robo, engano):
    """A equipe clicou errado antes de a IA ler. O dia que ele pediu só é marcado quando ela desfaz, e não com a próxima
    mensagem dele."""
    lead, nao_quis = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE), engano == config.RESULTADO_NAO_QUIS
    _msg(lead, "Tenho interesse, me chama daqui a 60 dias", ha=90)
    op = _atendida(marcas, lead, 0) if nao_quis else _oportunidade(lead)
    _anota(marcas, op, engano) if nao_quis else _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo=engano)
    ha_uma_hora = agora() - timedelta(hours=1)
    _mudar(Oportunidade, Oportunidade.id == op, assumida_em=ha_uma_hora, **({"motivo_em": ha_uma_hora} if nao_quis else {}))
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=60), frase="me chama daqui a 60 dias"))
    memoria.ler(lead)
    _msg(lead, "Obrigado", ha=30)
    memoria.ler(lead)
    assert _retornos(lead) == [] and _fila(marcas.ms) == []
    _anota(marcas, op, "") if nao_quis else _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/reabrir")
    assert _fila(marcas.ms) == [lead]
    memoria.ler(lead)
    assert len(_dias(lead)) == 1 and _fila(marcas.ms) == []


def test_o_robo_que_pareceu_o_lead_voltando_a_falar_nao_leva_o_dia_dele(marcas, robo):
    """A IA achou que era ele voltando ao assunto, e o dia caiu. A equipe diz que era um robô: o dia que ele pediu vale."""
    lead, texto = _retorno_em(marcas, robo, 30, FONE), "Olá! Sua mensagem foi recebida pelo nosso escritório."
    pedido = _dias(lead)
    _mudar(MemoriaLead, MemoriaLead.lead_id == lead, retorno_em=pedido[0])  # ninguém mexeu nele
    op = _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == op, resposta=texto, criado_em=agora() - timedelta(minutes=10))
    _msg(lead, texto, ha=10)
    _responde(robo, acao="responder")
    memoria.ler(lead)
    assert _dias(lead) == []
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo=config.MOTIVO_ROBO)
    assert _dias(lead) == pedido


def test_descartar_um_robo_nao_leva_o_retorno_que_o_lead_pediu(marcas, robo):
    lead = _retorno_em(marcas, robo, 5, FONE)
    with sessao() as db:
        do_dia = db.execute(select(Mensagem.corpo).where(Mensagem.lead_id == lead, Mensagem.direcao == "entrada")).scalar()
    for resposta, ficou in (("Olá! Seu chamado foi registrado com sucesso.", "pendente"),
                            (do_dia, "cancelada")):  # a mensagem com o dia é que era do robô
        op = _oportunidade(lead)
        _mudar(Oportunidade, Oportunidade.id == op, resposta=f"Oi\n---\n{resposta}")
        _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo=config.MOTIVO_ROBO)
        assert [t.status for t in _retornos(lead)] == [ficou], resposta


@pytest.mark.parametrize("ultima,marca", [("me chama mês que vem", False), ("Olá! Seu chamado foi registrado.", True)])
def test_o_dia_que_um_robo_disse_nao_vira_retorno(marcas, robo, ultima, marca):
    """A equipe descartou como robô antes da leitura: não vale o dia da mensagem descartada, e vale o de uma anterior."""
    lead = _dela(marcas)
    _msg(lead, "me chama mês que vem", ha=90)
    if marca:
        _msg(lead, ultima, ha=60)
    op = _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == op, resposta=ultima)
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo=config.MOTIVO_ROBO)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    assert bool(_retornos(lead)) == marca


@pytest.mark.parametrize("leu_antes", [True, False])
@pytest.mark.parametrize("quem_pediu,ficou", [("robô", False), ("lead", True)])
def test_o_robo_que_manda_duas_mensagens_seguidas_e_um_so(marcas, robo, leu_antes, quem_pediu, ficou):
    """As duas caem no mesmo cartão, e o dia está na primeira. O que o lead pediu meia hora antes do robô continua."""
    lead, frase = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE), "Nos chame a partir de 5 de janeiro."
    antes = {"robô": (frase, 3000), "lead": ("Agora não, me chama mês que vem", 4800)}[quem_pediu]
    for texto, segundos in (antes, ("Desejamos a todos um Feliz Natal e um ótimo Ano Novo!", 2992)):
        with sessao() as db:
            sdr.processar_resposta(db, db.get(Lead, lead), texto, "whatsapp")
        _mudar(Mensagem, and_(Mensagem.lead_id == lead, Mensagem.corpo == texto),
               criado_em=agora() - timedelta(seconds=segundos))
    with sessao() as db:
        op = db.execute(select(Oportunidade.id).where(Oportunidade.lead_id == lead)).scalars().one()
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=20), frase=antes[0]))
    if leu_antes:
        memoria.ler(lead)
        assert [t.status for t in _retornos(lead)] == ["pendente"]
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo=config.MOTIVO_ROBO)
    memoria.ler(lead)
    assert ("pendente" in [t.status for t in _retornos(lead)]) == ficou


@pytest.mark.parametrize("quem,marca", [("ms_vendedora", False), ("", True)])
def test_perdido_que_uma_pessoa_marcou_antes_da_leitura_nao_ganha_retorno(marcas, robo, quem, marca):
    lead = _dela(marcas)
    _msg(lead, "Agora não, me chama mês que vem", ha=60)
    with sessao() as db:
        leads_servico.mudar_status(db, db.get(Lead, lead), "Perdido", db.get(Usuario, getattr(marcas, quem).id) if quem else None,
                                   "Preço")
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    assert bool(_retornos(lead)) == marca


def test_a_despedida_da_equipe_nao_reabre_o_que_ela_encerrou(marcas, robo):
    """"Tudo bem, obrigada!" pelo celular, depois do "Não quis": o encerramento continua valendo."""
    for motivo, fone in ((config.RESULTADO_NAO_QUIS, "81987008011"), ("Sem interesse", "81987008012")):
        lead = _dela(marcas, fone)
        _msg(lead, "Está caro. Me chama mês que vem", ha=DIA * 9)
        op = _oportunidade(lead)
        campos = dict(status="assumida") if motivo == config.RESULTADO_NAO_QUIS else dict(status="descartada")
        _mudar(Oportunidade, Oportunidade.id == op, motivo=motivo, responsavel_id=marcas.ms_vendedora.id,
               assumida_em=agora() - timedelta(days=8, hours=2), **campos)
        _wl(marcas.ms, fone, "Tudo bem, obrigada!", ha=DIA * 8)
        _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
        memoria.ler(lead)
        assert _retornos(lead) == [], motivo
        assert _visao(lead, marcas.ms_vendedora.id)["acao"]["codigo"] == "encerrar", motivo


def test_ja_falei_e_adiar_nao_mexem_em_retorno_ja_fechado(marcas, robo):
    """A tela ficou aberta e outra pessoa já resolveu: o retorno não reabre e o contato não é anotado de novo."""
    lead, cancelado = _retorno_em(marcas, robo, 0, FONE), _retorno_em(marcas, robo, 0, "81987008002")
    (t,), (c,) = _retornos(lead), _retornos(cancelado)
    _clicar(marcas.ms_vendedora, f"/agenda/{t.id}/feita", voltar_para="/agenda")
    with sessao() as db:
        memoria.cancelar_retorno(db, cancelado, "Ele pediu para sair")
    _clicar(marcas.ms_admin, *(f"/agenda/{x.id}/{acao}" for x in (t, c) for acao in ("feita", "remarcar")),
            voltar_para="/agenda", data=(date.today() + timedelta(days=30)).isoformat())
    assert [_retornos(x)[0].status for x in (lead, cancelado)] == ["feita", "cancelada"]
    assert _retornos(lead)[0].data == date.today()
    with sessao() as db:
        assert db.execute(select(func.count(Historico.id)).where(
            Historico.lead_id.in_([lead, cancelado]), Historico.tipo == "contato")).scalar() == 1


@pytest.mark.parametrize("canal,saiu", [("email", "feita"), ("whatsapp", "feita"), ("email", "cancelada")])
def test_respondeu_vale_no_toque_que_a_fila_acabou_de_mandar(marcas, canal, saiu):
    """A Agenda ficou aberta, a fila mandou o toque (ou o cancelou: o e-mail voltou) e o lead ligou: o "Respondeu", mesmo sem
    texto, para a sequência."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    _mudar(Lead, Lead.id == lead, status="Contatado", respondeu_em=None)
    camp = _campanha(marcas.ms, marcas.ms_vendedora.id)
    with sessao() as db:
        toques = [Tarefa(tipo="prospeccao", status="pendente", lead_id=lead, tenant_id=marcas.ms, campanha_id=camp, canal=canal,
                         usuario_id=marcas.ms_vendedora.id, data=date.today() + timedelta(days=dias), hora="10:00",
                         angulo=angulo, acao="Toque", assunto="Oi", mensagem="Oi, João!")
                  for dias, angulo in ((0, "apresentacao"), (3, "receita"))]
        db.add_all(toques)
        db.flush()
        primeiro, segundo = (t.id for t in toques)
    c = _logar(marcas.ms_vendedora)
    pagina = c.get("/agenda").text
    assert f"/agenda/{primeiro}/respondeu" in pagina
    _mudar(Tarefa, Tarefa.id == primeiro, status=saiu, concluida_em=agora(), resultado="Enviada")
    c.post(f"/agenda/{primeiro}/respondeu", data={"csrf": csrf_de(pagina), "resultado": ""})
    with sessao() as db:
        assert (db.get(Tarefa, segundo).status, db.get(Lead, lead).status) == ("cancelada", "Respondeu")


@pytest.mark.parametrize("status,sobra,muda", [("Contatado", False, True), ("Interessado", True, True), ("Interessado", False, False),
                                               ("Perdido", False, False), ("Perdido", True, False)])
def test_respondeu_num_toque_fechado_so_vale_se_muda_alguma_coisa(marcas, status, sobra, muda):
    """O último toque saiu e o lead ligou, ou há toque para parar: vale. No segundo clique, ou na tela de antes de ele recusar
    (mesmo com o aviso de outro certificado esperando), ninguém é reaberto nem anotado de novo."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    _mudar(Lead, Lead.id == lead, status=status, motivo_perda="Sem interesse" if status == "Perdido" else "")
    _tarefa(marcas, lead, 0, tipo="prospeccao", status="feita", concluida_em=agora(), resultado="Enviada")
    if sobra:
        _tarefa(marcas, lead, 3, tipo="prospeccao")
    with sessao() as db:
        saiu = db.execute(select(Tarefa.id).where(Tarefa.lead_id == lead, Tarefa.status == "feita")).scalar_one()
    avisos = _clicar(marcas.ms_vendedora, *[f"/agenda/{saiu}/respondeu"] * 2, voltar_para="/agenda")
    assert ["Nada mudou" in a for a in avisos] == [not muda, True]
    with sessao() as db:
        assert db.get(Lead, lead).status == ("Respondeu" if status == "Contatado" else status)
        assert db.execute(select(func.count(Historico.id)).where(Historico.lead_id == lead, Historico.tipo == "resposta")).scalar() == muda
        pendente = db.execute(select(Tarefa.id).where(Tarefa.lead_id == lead, Tarefa.status == "pendente")).first()
        assert (pendente is not None) == (sobra and not muda)


def test_o_segundo_clique_nao_manda_de_novo(marcas, monkeypatch):
    """Os botões que mandam mensagem ou guardam a resposta colada travam no primeiro clique (data-enviando, static/app.js)."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    camp = _campanha(marcas.ms, marcas.ms_vendedora.id)
    _tarefa(marcas, lead, 0, tipo="prospeccao", campanha_id=camp, mensagem="Oi, João!")
    _tarefa(marcas, lead, -1, tipo="prospeccao", campanha_id=camp, canal="email", status="feita", concluida_em=agora(), assunto="Oi",
            mensagem="Oi, João!")
    with sessao() as db:
        saiu = db.execute(select(Tarefa.id).where(Tarefa.lead_id == lead, Tarefa.status == "feita")).scalar_one()
        db.get(Lead, lead).email = "joao@exemplo.com.br"
    _msg(lead, "Oi, João!", dele=False, ha=90, canal="email", tarefa_id=saiu, campanha_id=camp, usuario_id=marcas.ms_vendedora.id)
    monkeypatch.setattr(conexoes, "para_o_menu", lambda *a, **k: {"disponivel": True, "conectado": True, "erro": ""})
    monkeypatch.setattr(conexoes, "do_envio", lambda *a, **k: "principal")
    c, travados = _logar(marcas.ms_vendedora), {}
    for tela, botoes in (("/agenda", ("/enviar-whatsapp", "/respondeu")), (f"/campanhas/{camp}", ("/enviar-whatsapp",)),
                         ("/fila?aba=historico", ("/fila/enviar/",)), (f"/leads/{lead}", ("/enviar-whatsapp",))):
        forms = [f for f in re.findall(r"<form\b[^>]*>", c.get(tela).text) if any(b in f for b in botoes) and "data-confirmar" not in f]
        travados[tela] = bool(forms) and all("data-enviando=" in f for f in forms)
    assert travados == dict.fromkeys(travados, True)


def test_tarefa_ja_fechada_nao_manda_mensagem_nem_muda(marcas, robo, monkeypatch):
    """Alguém anotou que ele não quis; na Agenda aberta de outra pessoa, o botão de enviar ainda estava lá."""
    enviados = []
    monkeypatch.setattr(sdr, "enviar_whatsapp_conectado", lambda *a, **k: enviados.append(1))
    lead = _retorno_em(marcas, robo, 0, FONE)
    (t,) = _retornos(lead)
    with sessao() as db:
        memoria.cancelar_retorno(db, lead, "A equipe anotou que ele não quis")
    textos = _clicar(marcas.ms_vendedora, *(f"/agenda/{t.id}/{acao}" for acao in ("enviar-whatsapp", "pular", "respondeu")),
                     voltar_para="/agenda")
    assert all("já tinha sido fechada" in texto for texto in textos) and enviados == []
    _clicar(marcas.ms_vendedora, f"/agenda/{t.id}/respondeu", voltar_para="/agenda", resultado="Quero a proposta, sim")
    assert [t.status for t in _retornos(lead)] == ["cancelada"]
    with sessao() as db:  # a resposta que ela colou não se perde
        assert db.execute(select(Mensagem.corpo).where(Mensagem.lead_id == lead).order_by(
            Mensagem.id.desc()).limit(1)).scalar() == "Quero a proposta, sim"


@pytest.mark.parametrize("acao", ["invalido", "opt-out"])
def test_tarefa_ja_feita_continua_feita_quando_o_contato_se_perde(marcas, acao):
    """A rotina mandou a mensagem com a Agenda aberta: "Contato inválido" e "Opt-out" valem, e o que já saiu fica como saiu."""
    lead, saiu = _dela(marcas), agora().replace(microsecond=0) - timedelta(days=1)
    with sessao() as db:
        t = Tarefa(tipo="contato", status="feita", concluida_em=saiu, resultado="Enviada", lead_id=lead, tenant_id=marcas.ms,
                   usuario_id=marcas.ms_vendedora.id, canal="whatsapp", data=saiu.date(), hora="10:00", acao="Contato",
                   mensagem="Oi")
        db.add(t)
        db.flush()
        tid = t.id
    _clicar(marcas.ms_vendedora, f"/agenda/{tid}/{acao}", voltar_para="/agenda")
    with sessao() as db:
        t = db.get(Tarefa, tid)
        assert (t.status, t.concluida_em, t.resultado) == ("feita", saiu, "Enviada")
        assert t.lead.opt_out if acao == "opt-out" else t.lead.status == "Perdido"


def test_nao_quis_numa_resposta_velha_nao_cancela_o_dia_que_ele_pediu_depois(marcas, robo):
    """Quem já está com a equipe não abre cartão novo: o "Não quis" foi para o de dois meses atrás."""
    lead = _dela(marcas)
    velha = _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == velha, status="assumida", responsavel_id=marcas.ms_vendedora.id,
           criado_em=agora() - timedelta(days=60), assumida_em=agora() - timedelta(days=59))
    _msg(lead, "me chama mês que vem", ha=60)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    _clicar(marcas.ms_vendedora, f"/oportunidades/{velha}/resultado", resultado=config.RESULTADO_NAO_QUIS)
    assert [t.status for t in _retornos(lead)] == ["pendente"]


def test_nao_quis_na_mesma_conversa_cancela_o_dia_que_ele_pediu(marcas, robo):
    """Atendi, ele pediu para chamar em 30 dias 5 minutos depois, a conversa seguiu e ele não quis."""
    lead = _dela(marcas)
    op = _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == op, status="assumida", responsavel_id=marcas.ms_vendedora.id,
           criado_em=agora() - timedelta(days=5, hours=1), assumida_em=agora() - timedelta(days=5))
    _msg(lead, "me chama mês que vem", ha=5 * DIA - 5)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    assert [t.status for t in _retornos(lead)] == ["pendente"]
    _msg(lead, "Oi João, consegue falar agora?", dele=False, ha=DIA, usuario_id=marcas.ms_vendedora.id)
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/resultado", resultado=config.RESULTADO_NAO_QUIS)
    assert [t.status for t in _retornos(lead)] == ["cancelada"]


def test_anotar_uma_resposta_antiga_nao_cancela_o_retorno_de_agora(marcas, robo):
    lead = _retorno_em(marcas, robo, 5, FONE)
    velha, _nova = _oportunidade(lead), _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == velha, status="assumida", responsavel_id=marcas.ms_vendedora.id,
           assumida_em=agora() - timedelta(days=59))
    _clicar(marcas.ms_vendedora, f"/oportunidades/{velha}/resultado", resultado=config.RESULTADO_NAO_QUIS)
    assert [t.status for t in _retornos(lead)] == ["pendente"]


def test_o_retorno_de_hoje_mostra_a_mensagem_mesmo_com_tarefa_atrasada(marcas, robo):
    lead = _retorno_em(marcas, robo, 0, FONE)
    _tarefa(marcas, lead, -10)
    with _Sessao(marcas.ms_vendedora.id) as consultas:
        (linha,) = [i for i in hoje.itens(consultas.db, consultas.usuario)["retomar"] if i["lead"].id == lead]
        assert linha["texto"] and linha["texto"] == linha["t"].mensagem


def test_o_retorno_dos_proximos_dias_mostra_a_mensagem_pronta(marcas, robo):
    lead = _retorno_em(marcas, robo, 3, FONE)
    _tarefa(marcas, lead, -1)
    with _Sessao(marcas.ms_vendedora.id) as consultas:
        (linha,) = hoje.itens(consultas.db, consultas.usuario)["retomar_depois"]
        assert linha["texto"] and linha["texto"] == linha["t"].mensagem


def test_quem_nao_abre_o_numero_recebe_a_mensagem_neutra_do_retorno(marcas, robo):
    with sessao() as db:
        db.add(ConexaoWhatsApp(id="memoria-dia", nome="Número do administrador", tenant_id=marcas.ms,
                               dono_id=marcas.ms_admin.id))
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    _msg(lead, "me chama mês que vem", ha=60)
    _wl(marcas.ms, FONE, "Mandei a condição especial", ha=90, conexao="memoria-dia")
    _responde(robo, acao="aguardar", retorno=_pede_retorno(
        date.today() + timedelta(days=30), motivo="viu a condição", texto="Oi, João! Pensou na condição especial?"))
    memoria.ler(lead)
    mensagem = _visao(lead, marcas.ms_vendedora.id)["retorno"]["mensagem"]
    assert mensagem and "condição" not in mensagem


def test_ja_falei_pergunta_antes_quando_o_dia_nao_chegou(marcas, robo):
    c = _logar(marcas.ms_vendedora)
    for dias, pergunta in ((5, True), (0, False)):
        lead = _retorno_em(marcas, robo, dias, f"8198700800{dias}")
        (t,) = _retornos(lead)
        for endereco in ("/", f"/leads/{lead}"):
            (botao,) = re.findall(rf'<form[^>]*action="/agenda/{t.id}/feita"[^>]*>', c.get(endereco).text)
            assert ("data-confirmar=" in botao) == pergunta, endereco


# ---------------------------------------------------------------- Oportunidades
@pytest.mark.parametrize("campos,marcado", [
    (dict(intencao="fornecedor_atual", interesse="baixo", acao="responder", objecoes=[{
        "tipo": "fornecedor_atual", "frase": "Já temos certificadora", "mensagem": 1, "situacao": "aberta",
        "abordagem": "nenhuma"}]), ""),
    (dict(intencao="sem_interesse", interesse="nenhum", acao="encerrar"), ""),
    (dict(acao="aguardar"), "Combinou retorno")])
def test_o_resultado_so_vem_escolhido_quando_ele_pediu_um_dia(marcas, robo, campos, marcado):
    """O botão verde grava o que está escolhido: "Não quis" sem ninguém querer cancela o retorno e ensina errado."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    _msg(lead, "Já temos certificadora, me chama mês que vem", ha=60)
    _responde(robo, **campos, retorno=_pede_retorno(date.today() + timedelta(days=30)) if marcado else None)
    memoria.ler(lead)
    op = _oportunidade(lead)
    pagina = _logar(marcas.ms_vendedora).get("/oportunidades").text
    formulario = re.search(rf'<form[^>]*action="/oportunidades/{op}/atendida">.*?</form>', pagina, re.S).group(0)
    assert "".join(re.findall(r"<option selected>([^<]*)<", formulario)) == marcado


def test_o_aviso_de_atendida_diz_o_resultado_anotado(marcas):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    (aviso,) = _clicar(marcas.ms_vendedora, f"/oportunidades/{_oportunidade(lead)}/atendida", resultado="Vendeu")
    assert "Resultado anotado: Vendeu." in aviso


def test_descartar_na_tela_velha_nao_apaga_o_resultado_de_quem_atendeu(marcas):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    op = _oportunidade(lead)
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/atendida", resultado="Vendeu")
    (aviso,) = _clicar(marcas.ms_admin, f"/oportunidades/{op}/descartar", motivo="Fora do perfil")
    assert "já tinha atendido esta resposta" in aviso
    with sessao() as db:
        op = db.get(Oportunidade, op)
        assert (op.status, op.motivo, op.responsavel_id) == ("assumida", "Vendeu", marcas.ms_vendedora.id)


def test_o_proximo_passo_e_de_quem_consegue_fazer(marcas):
    """A vendedora atende a resposta de um lead que não é dela e não abre a tela Renovação."""
    for resultado, frase in (("Renovou", "Peça a quem cuida da Renovação"), ("Virou parceiro", "é ele quem cria o parceiro"),
                             ("Combinou retorno", "é ele quem marca o dia")):
        lead = _lead(marcas.ms, dono=marcas.ms_admin.id, fone=FONE)
        (aviso,) = _clicar(marcas.ms_vendedora, f"/oportunidades/{_oportunidade(lead)}/atendida", resultado=resultado)
        assert frase in aviso, resultado


# ---------------------------------------------------------------- a ficha
def test_o_botao_do_proximo_passo_aparece_enquanto_a_memoria_nao_sabe(marcas, robo):
    novo, lido = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE), _lido(marcas, robo, fone="81987008002")
    _mudar(Lead, Lead.id == novo, status="Novo")
    c = _logar(marcas.ms_vendedora)
    assert ["Qual é o próximo melhor passo?" in c.get(f"/leads/{x}").text for x in (novo, lido)] == [True, False]


@pytest.mark.parametrize("respondeu,o_que", [
    (False, ["assumiram"]), (False, ["robô"]), (False, ["robô", "escrevemos de novo"]),
    (True, ["gente"]), (True, ["gente", "robô"]), (True, ["por telefone"])], ids=lambda x: " e ".join(x) if type(x) is list else "")
def test_gerar_abordagem_so_sai_da_ficha_de_quem_respondeu(marcas, robo, respondeu, o_que):
    """Assumir o lead não é ele responder, e o robô dele também não: a equipe ainda precisa do primeiro contato."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    _mudar(Lead, Lead.id == lead, status="Contatado", respondeu_em=None)
    if "assumiram" in o_que:
        _clicar(marcas.ms_vendedora, f"/leads/{lead}/assumir")
    if "gente" in o_que:
        _msg(lead, "Quanto custa o e-CNPJ?", ha=DIA)
    if "robô" in o_que:
        op = _do_robo(marcas, robo, lead, "Olá! Sua mensagem foi recebida pelo nosso escritório.")
        _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/descartar", motivo=config.MOTIVO_ROBO)
        _mudar(Oportunidade, Oportunidade.id == op, assumida_em=agora() - timedelta(minutes=30))
    if "escrevemos de novo" in o_que:
        _msg(lead, "Oi, João! Conseguem falar hoje?", dele=False, ha=5, usuario_id=marcas.ms_vendedora.id)
    if "por telefone" in o_que:  # Agenda > Respondeu, sem colar texto nenhum
        _tarefa(marcas, lead, 0, tipo="prospeccao", angulo="receita", mensagem="Oi, João!")
        with sessao() as db:
            t = db.execute(select(Tarefa.id).where(Tarefa.lead_id == lead)).scalar()
        _clicar(marcas.ms_vendedora, f"/agenda/{t}/respondeu", resultado="")
    pagina = _logar(marcas.ms_vendedora).get(f"/leads/{lead}").text
    assert "Memória do lead" in pagina
    assert [botao in pagina for botao in ("Qualificar lead", "Gerar abordagem com IA")] == [not respondeu] * 2


def test_anotar_um_dado_de_quem_nunca_respondeu_nao_muda_a_nota(marcas):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    _mudar(Lead, Lead.id == lead, status="Contatado", respondeu_em=None)
    with sessao() as db:
        score.atualizar(db, db.get(Lead, lead))
        antes = db.get(Lead, lead).score
    _clicar(marcas.ms_vendedora, f"/leads/{lead}/memoria", campo="cargo", valor="Sócia")
    with sessao() as db:
        assert db.get(Lead, lead).score == antes


@pytest.mark.parametrize("tela,botao,dados", [
    ("/oportunidades", "atendida", {}), ("/oportunidades", "atendida", {"resultado": config.RESULTADO_NAO_QUIS}),
    ("/oportunidades", "descartar", {"motivo": "Sem interesse"}), ("/oportunidades?temperatura=quente", "descartar-varias",
                                                                   {"motivo": "Sem interesse"}),
    ("/", "atendida", {}), ("/", "contato", {})])
def test_a_tela_aberta_desde_cedo_nao_engole_a_mensagem_que_chegou_depois(marcas, robo, tela, botao, dados):
    """O botão tirava da lista também a mensagem que a pessoa não viu. Agora ele mostra a mensagem, e o segundo clique vale."""
    lead = _dela(marcas)
    _msg(lead, "Quanto custa?", ha=120)
    novas = [] if botao == "contato" else [_oportunidade(lead)]
    c = _logar(marcas.ms_vendedora)

    def clicar() -> str:
        pagina = c.get(tela).text if clicar.pagina is None else clicar.pagina
        acao = {"contato": f"/leads/{lead}/contato", "descartar-varias": "/oportunidades/descartar-varias"}.get(botao) \
            or f"/oportunidades/{novas[-1]}/{botao}"
        form = re.search(rf'<form[^>]*action="{acao}".*?</form>', pagina, re.S).group(0)
        campos = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', form))
        clicar.pagina = None
        return _texto(c.post(acao, data={**campos, **dados}).text)

    def espera() -> bool:
        with _Sessao(marcas.ms_vendedora.id) as consultas:
            itens = hoje.itens(consultas.db, consultas.usuario)
            return lead in [i["lead"].id for i in itens["escreveram"]] + [q["o"].lead_id for q in itens["quentes"]]

    clicar.pagina = c.get(tela).text  # aberta desde cedo
    _msg(lead, "Falei com meu sócio e queremos fechar 20 certificados", ha=5)
    aviso = clicar()
    assert ("continua em Novas" if botao == "descartar-varias" else "queremos fechar 20 certificados") in aviso
    assert espera()
    if novas:
        with sessao() as db:
            assert db.get(Oportunidade, novas[0]).status == "nova"
    clicar()  # agora ela viu
    assert not espera()
    # quem respondeu pelo celular não clica duas vezes
    lead = _dela(marcas, "81987008002")
    _msg(lead, "Quanto custa?", ha=120)
    if novas:
        novas.append(_oportunidade(lead))
    clicar.pagina = c.get(tela).text
    _msg(lead, "E o prazo?", ha=5)
    _msg(lead, "É no mesmo dia!", dele=False, ha=1, usuario_id=marcas.ms_vendedora.id)
    clicar()
    assert not espera()


def test_a_ficha_diz_quando_a_ia_vai_ler(marcas, robo):
    """Fora do ar: não promete 1 minuto. Nova tentativa só amanhã: diz o dia."""
    lead = _lido(marcas, robo)
    volta, amanha = agora() + timedelta(minutes=28), agora() + timedelta(hours=24)
    _mudar(MemoriaLead, MemoriaLead.lead_id == lead, erros=3, espera_ate=amanha)
    c = _logar(marcas.ms_vendedora)
    assert f"às {amanha:%H:%M} do dia {amanha:%d/%m}." in _texto(_cartao(c.get(f"/leads/{lead}").text))
    with sessao() as db:
        gravar_config(db, memoria.PAUSADA, memoria._hora(volta))
    _mudar(MemoriaLead, MemoriaLead.lead_id == lead, erros=0, espera_ate=None, pedida_em=agora())
    texto = _texto(_cartao(c.get(f"/leads/{lead}").text))
    assert f"A leitura começa sozinha às {volta:%H:%M}." in texto and "até 1 minuto" not in texto


def test_o_contato_que_a_pessoa_anota_conta_mesmo_parecendo_do_sistema(marcas):
    lead = _dela(marcas)
    _msg(lead, "Quanto custa?", ha=30)
    assert lead in _hoje(marcas.ms_vendedora.id)["escreveram"]
    _clicar(marcas.ms_vendedora, f"/leads/{lead}/contato", canal="whatsapp",
            descricao="Mensagem enviada pelo meu celular pessoal, ele vai pensar.")
    assert lead not in _hoje(marcas.ms_vendedora.id)["escreveram"]


# ---------------------------------------------------------------- o Dashboard e o balão
def test_quem_a_equipe_ja_encerrou_nao_aparece_esfriando(marcas):
    velho, leads = agora() - timedelta(days=8), {}
    with sessao() as db:
        for i, resultado in enumerate(("", *config.RESULTADOS_FECHADOS, config.RESULTADO_NAO_QUIS)):
            lead = Lead(empresa=f"{NOME} {i}", tenant_id=marcas.ms, vendedor_id=marcas.ms_vendedora.id, observacoes=NOME,
                        status="Humano assumiu", ultimo_contato=velho, criado_em=velho)
            db.add(lead)
            db.flush()
            leads[resultado] = lead.id
            db.add(Oportunidade(lead_id=lead.id, tenant_id=marcas.ms, status="assumida", motivo=resultado, resposta="Quanto é?",
                                responsavel_id=marcas.ms_vendedora.id, criado_em=velho, assumida_em=velho))
    _msg(leads[config.RESULTADO_NAO_QUIS], "Está caro", ha=DIA * 9)
    with _Sessao(marcas.ms_vendedora.id) as consultas:
        esfriando = [e["lead"].id for e in hoje.itens(consultas.db, consultas.usuario)["esfriando"]]
    assert esfriando == [leads[""]]


@pytest.mark.parametrize("voltou,esfria", [(9, True), (59, False)])
def test_quem_comprou_voltou_a_pedir_e_parou_aparece_esfriando(marcas, voltou, esfria):
    """O "Vendeu" de dois meses atrás não vale para o pedido novo. O "recebi, obrigado" do dia seguinte não é um pedido."""
    lead = _dela(marcas)
    _mudar(Lead, Lead.id == lead, ultimo_contato=agora() - timedelta(days=9), criado_em=agora() - timedelta(days=90))
    op = _oportunidade(lead)
    _mudar(Oportunidade, Oportunidade.id == op, status="assumida", motivo="Vendeu", responsavel_id=marcas.ms_vendedora.id,
           criado_em=agora() - timedelta(days=61), assumida_em=agora() - timedelta(days=60))
    _msg(lead, "Preciso de mais 10 certificados" if esfria else "Recebi, obrigado!", ha=DIA * voltou)
    _msg(lead, "Claro! Mando a proposta.", dele=False, ha=DIA * voltou - 30, usuario_id=marcas.ms_vendedora.id)
    with _Sessao(marcas.ms_vendedora.id) as consultas:
        assert bool(hoje.itens(consultas.db, consultas.usuario)["esfriando"]) == esfria


def test_quem_espera_ha_dias_nao_some_com_cem_conversas_ja_respondidas(marcas):
    lead = _dela(marcas)
    _msg(lead, "Vocês conseguem emitir hoje?", ha=DIA * 3)
    with sessao() as db:
        outros = [Lead(empresa=f"{NOME} {i}", tenant_id=marcas.ms, vendedor_id=marcas.ms_vendedora.id, observacoes=NOME,
                       status="Humano assumiu") for i in range(105)]
        db.add_all(outros)
        db.flush()
        for dele, minutos in ((True, 120), (False, 60)):
            db.add_all([Mensagem(lead_id=o.id, tenant_id=marcas.ms, canal="whatsapp", corpo="Obrigada!",
                                 direcao="entrada" if dele else "saida", status="recebida" if dele else "enviada",
                                 criado_em=agora() - timedelta(minutes=minutos)) for o in outros])
    assert _hoje(marcas.ms_vendedora.id)["escreveram"] == [lead]


def test_o_balao_conta_os_retornos_dos_proximos_dias(marcas, robo):
    _retorno_em(marcas, robo, 0, FONE)
    _retorno_em(marcas, robo, 5, "81987008002")
    with _Sessao(marcas.ms_vendedora.id) as consultas:
        dados = consultas.para_hoje()
    assert dados["retornos_combinados_ate_hoje"]["total"] == 1
    assert dados[f"retornos_combinados_nos_{hoje.DIAS_DE_RETORNO}_dias_seguintes"] == 1
    (descricao,) = [f.descricao for f in agente_ferramentas.FERRAMENTAS if f.nome == "get_today"]
    assert "retornos combinados" in descricao and "escreveu de novo" in descricao and "mornas" in descricao


# ---------------------------------------------------------------- a Inteligência e a campanha
@pytest.fixture()
def aprendizados(marcas):
    """Tira o que o teste guardou na Inteligência da MS e as recomendações do Painel master."""
    def limpar():
        with sessao() as db:
            db.execute(delete(Aprendizado).where(Aprendizado.tenant_id == marcas.ms))
            gravar_config(db, aprendizado.OFERTAS, [])
    limpar()
    yield
    limpar()


def test_o_link_da_campanha_so_aparece_para_quem_a_abre(marcas, aprendizados):
    camp = _campanha(marcas.ms, marcas.ms_admin.id)
    with sessao() as db:
        db.add(Aprendizado(tenant_id=marcas.ms, chave="ab|parceiros|x", tipo="ab", status="novo", titulo="A pergunta A",
                           texto="12 de 50 contra 3 de 50.", sugestao="Usar a pergunta A.", firme=True, confianca=97,
                           campanha_id=camp, criado_em=agora(), atualizado_em=agora(), numeros="{}"))
    paginas = [_logar(quem).get("/inteligencia").text for quem in (marcas.ms_admin, marcas.ms_vendedora)]
    assert all("12 de 50 contra 3 de 50." in p for p in paginas)
    assert [f'href="/campanhas/{camp}#teste-ab"' in p for p in paginas] == [True, False]


def test_clicar_duas_vezes_em_usar_a_recomendacao_nao_da_erro(marcas, aprendizados):
    chave = "canal|parceiros|whatsapp"
    with sessao() as db:
        gravar_config(db, aprendizado.OFERTAS, [
            {"chave": chave, "ar": marcas.certy, "por": marcas.ms_admin.id, "em": agora().isoformat()}])
        assert aprendizado.recomendacoes(db, marcas.ms)
    c = _logar(marcas.ms_admin)
    pagina = c.get("/inteligencia").text
    dados = {"csrf": csrf_de(pagina), "marca": re.search(r'name="marca" value="(\d+)"', pagina).group(1), "chave": chave,
             "sim": "1"}
    primeira, segunda = (re.findall(r'<div class="aviso[^"]*"[^>]*>(.*?)</div>', c.post(
        "/inteligencia/recomendacoes", data=dados).text, re.S)[0] for _ in range(2))
    assert primeira == segunda
    assert re.search(r'<form[^>]*action="/inteligencia/recomendacoes"[^>]*data-enviando=', pagina)  # o clique duplo


def test_ninguem_anotou_so_conta_a_resposta_que_da_para_anotar(marcas):
    """A resposta ainda em Novas não está em Atendidas, para onde a frase manda."""
    camp = _campanha(marcas.ms, marcas.ms_vendedora.id)
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    _mudar(Lead, Lead.id == lead, status="Contatado")
    _msg(lead, "Oi, vocês usam certificado?", dele=False, ha=60, campanha_id=camp, angulo="apresentacao")
    with sessao() as db:
        op = sdr.processar_resposta(db, db.get(Lead, lead), "Quero saber mais", "whatsapp")["oportunidade_id"]
    c, frase = _logar(marcas.ms_vendedora), "respondeu e ninguém anotou"
    assert frase not in c.get(f"/campanhas/{camp}").text
    _clicar(marcas.ms_vendedora, f"/oportunidades/{op}/atendida")
    assert frase in c.get(f"/campanhas/{camp}").text
