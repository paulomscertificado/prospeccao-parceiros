"""O que a memória lê da conversa e o que as rotinas fazem com isso (revisão de 24/12/2026): a recusa educada e o robô do
escritório, a próxima ação de quem está com a equipe, o retorno combinado e a IA fora do ar. A IA aqui é de mentira."""
import json
import re
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

import app.banco
from app import agente_ia, agente_instrucoes, aprendizado_contas, config, hoje, leads_servico, memoria, reservas, sdr
from app.banco import agora, ler_config, sessao, usar_config_da_ar
from app.modelos import Historico, Lead, MemoriaLead, Mensagem, Oportunidade, Parceiro, Tarefa, Usuario
from conftest import csrf_de
from test_agente import _logar
from test_memoria import (NOME, VAZIO, _campanha, _fila, _lead, _limpo, _memoria, _msg, _pede_retorno, _responde,  # noqa: F401
                          _retornos, _visao, marcas, robo)
from test_memoria_telas import _cartao, _hoje, _texto

SEGUNDA = datetime(2027, 1, 11, 9, 0)  # sem feriado nem fim de semana por perto: o retorno cai no dia que ele pediu


@pytest.fixture()
def relogio(monkeypatch):
    """O agora dos módulos que contam aqui."""
    r = SimpleNamespace(agora=SEGUNDA)
    for modulo in (app.banco, hoje, leads_servico, memoria, reservas, sdr):
        monkeypatch.setattr(modulo, "agora", lambda: r.agora)
    return r


def _pediu(marcas, robo, relogio, dia, frase, hora="", **campos) -> int:
    """Um lead da vendedora que pediu o retorno há 10 minutos, já lido pela IA."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, **campos)
    _pede(robo, relogio, lead, dia, frase, hora)
    return lead


def _pede(robo, relogio, lead, dia, frase, hora="", mensagem=1) -> None:
    _msg(lead, frase, quando=relogio.agora - timedelta(minutes=10))
    _responde(robo, acao="aguardar", retorno=_pede_retorno(dia, frase=frase, hora=hora, mensagem=mensagem))
    assert memoria.ler(lead)
    with sessao() as db:  # a tarefa nasce com a hora de verdade
        db.execute(update(Tarefa).where(Tarefa.lead_id == lead, Tarefa.status == "pendente").values(criado_em=relogio.agora))


def _cuidar() -> None:
    with sessao() as db:
        memoria.cuidar(db)


def _chega(lead, texto) -> dict:
    """A mensagem do lead pelo caminho de verdade (como chega do WhatsApp)."""
    with sessao() as db:
        usar_config_da_ar(db, db.get(Lead, lead).tenant_id)
        return sdr.processar_resposta(db, db.get(Lead, lead), texto, "whatsapp")


def _marcados(quem, op) -> list[str]:
    """O que já vem marcado em "No que deu?" no cartão da resposta."""
    cartao = re.search(rf'id="op-{op}".*?MARCAR COMO ATENDIDO', _logar(quem).get("/oportunidades").text, re.S).group(0)
    return re.findall(r"<option selected>([^<]+)</option>", cartao)


# ---------------------------------------------------------------- a recusa educada e o robô do escritório
RECUSAS = ["Agradecemos o contato, mas no momento não temos interesse. Quem sabe mais para frente voltamos a falar.",
           "Obrigado por entrar em contato, mas já temos parceiro. Qualquer coisa mais pra frente a gente se fala!",
           "Agradecemos seu contato, porém não temos interesse. Pode entrar em contato no próximo ano."]
ROBOS = ["Olá! Agradecemos seu contato. No momento não podemos atender, em breve retornaremos.",
         "Recebemos sua mensagem! Nosso horário de atendimento é de segunda a sexta, das 8h às 18h.",
         "Agradecemos seu contato! Estamos em recesso. Entre em contato a partir de janeiro."]
DO_ROBO = "Exemplo Contabilidade agradece seu contato. Como podemos ajudar?"


@pytest.mark.parametrize("texto", RECUSAS)
def test_recusa_educada_nao_vira_robo(marcas, texto):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    camp = _campanha(marcas.ms, marcas.ms_vendedora.id)
    _msg(lead, "Oi! Vocês já têm parceiro?", dele=False, campanha_id=camp, angulo="apresentacao")
    with sessao() as db:
        db.get(Lead, lead).status = "Contatado"
        db.add(Tarefa(tipo="prospeccao", lead_id=lead, tenant_id=marcas.ms, campanha_id=camp, canal="whatsapp",
                      data=date.today() + timedelta(days=3), status="pendente", angulo="receita", mensagem="Outro toque"))
    analise = _chega(lead, texto)
    with sessao() as db:
        toques = db.execute(select(Tarefa.status).where(Tarefa.lead_id == lead)).scalars().all()
        assert db.get(Lead, lead).status != "Contatado"
    assert (analise["classe"] != config.CLASSE_AUTOMATICA, toques) == (True, ["cancelada"])
    assert _chega(_lead(marcas.ms), ROBOS[2])["classe"] == config.CLASSE_AUTOMATICA  # o robô com época continua robô


@pytest.mark.parametrize("texto", ["Agradecemos o contato, mas não temos interesse no momento.",
                                   "Obrigado por entrar em contato, mas já temos parceiro para certificado.",
                                   "Agradecemos o contato. Pode remover meu número da lista, por favor."])
def test_a_ia_le_a_recusa_educada(marcas, texto):
    lead = _lead(marcas.ms)
    _msg(lead, texto, ha=60)
    _msg(lead, DO_ROBO, ha=50, modo="robo")
    with sessao() as db:
        assert [f.texto for f in memoria.conversa(db, db.get(Lead, lead))] == [texto]


def test_a_ausencia_do_escritorio_nao_e_ele_escrevendo_de_novo(marcas, robo):
    """Do lead que está com a equipe, a frase de robô aparece na primeira vez, porque uma pessoa também a escreve; a segunda
    igual mostra que é o robô."""
    def chega(texto, *antes) -> tuple:
        """`antes`: o que ele já tinha escrito dias atrás, com a resposta da equipe depois."""
        lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, humano_id=marcas.ms_vendedora.id)
        for velha in antes:
            _msg(lead, velha, ha=2 * 1440)
        _msg(lead, "Oi! Conseguiu ver?", dele=False, ha=1440, usuario_id=marcas.ms_vendedora.id)
        with sessao() as db:
            memoria.da(db, db.get(Lead, lead), criar=True).lida_ate = agora() - timedelta(minutes=30)
        _chega(lead, texto)
        with sessao() as db:
            db.execute(update(Mensagem).where(Mensagem.lead_id == lead, Mensagem.criado_em >= agora() - timedelta(hours=1)).values(
                criado_em=agora() - timedelta(minutes=20)))
        with sessao() as db:
            lidas = [f.texto for f in memoria.conversa(db, db.get(Lead, lead)) if f.de == "lead"]
        return lead in _hoje(marcas.ms_vendedora.id)["escreveram"], lead in _fila(marcas.ms), texto in lidas

    assert [chega(texto) for texto in (DO_ROBO, ROBOS[0], RECUSAS[0])] == [(True,) * 3] * 3
    assert [chega(texto, texto) for texto in (DO_ROBO, *ROBOS)] == [(False,) * 3] * 4
    assert chega("Pode mandar a proposta?", ROBOS[0], ROBOS[0]) == (True,) * 3


@pytest.mark.parametrize("campos", [{"humano": True}, {"parceiro": True}])
def test_com_a_equipe_a_acao_nao_e_a_da_resposta_de_antes(marcas, robo, campos):
    """A mensagem de quem já está com a equipe não é classificada: a classe do cadastro é a da resposta velha."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, classificacao_resposta="SEM INTERESSE")
    with sessao() as db:
        if "humano" in campos:
            db.get(Lead, lead).humano_id = marcas.ms_vendedora.id
        else:
            p = Parceiro(escritorio=NOME, tenant_id=marcas.ms)
            db.add(p)
            db.flush()
            db.get(Lead, lead).parceiro_id = p.id
    _msg(lead, "Mudei de ideia, quero fechar. Como faço?", ha=30)
    assert _visao(lead, marcas.ms_vendedora.id)["acao"]["texto"] == "Responder à última mensagem dele."


@pytest.mark.parametrize("texto", [
    "Meu certificado vence em janeiro, me liga", "Mês que vem vence o meu, me liga", "Me liga hoje, que semana que vem viajo",
    "Vamos marcar pra semana que vem, me liga", "Preciso para janeiro, me chama", "Vocês me ligaram em outubro, me liga de novo",
    "Não precisamos agora, em março me chama", "Em janeiro a gente se fala", "Hoje não dá, me liga semana que vem"])
def test_sem_a_ia_ninguem_adivinha_quando_chamar(marcas, texto):
    """Por palavras, "vence em janeiro, me liga" parecia "me liga em janeiro", e quem tinha pressa ouvia "voltamos a falar mais
    para frente". Sem a IA, quem fala em data fica para uma pessoa ler."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    analise = _chega(lead, texto)
    with sessao() as db:
        assert db.get(Lead, lead).status != "Perdido" and analise["oportunidade_id"]
    assert "mais para frente" not in analise["resposta_sugerida"]


def test_o_audio_nao_apaga_o_interesse_que_ele_ja_mostrou(marcas):
    quente, recusou = (_lead(marcas.ms, classificacao_resposta=c) for c in ("QUER PROPOSTA", "SEM INTERESSE"))
    for lead in (quente, recusou):
        _chega(lead, "[áudio]")
    with sessao() as db:
        assert db.get(Lead, quente).classificacao_resposta == "QUER PROPOSTA"
        assert db.get(Lead, recusou).classificacao_resposta != "SEM INTERESSE"


@pytest.mark.parametrize("texto, pediu", [
    ("Agradecemos o contato! Pode mandar a proposta.", True), ("O link expirou por inatividade, manda outro?", True),
    ("Olá! Recebemos sua mensagem. Digite 1 para Fiscal, 2 para Pessoal ou 0 para sair.", False)])
def test_quem_ja_esta_com_a_equipe_e_responde_com_frase_de_robo(marcas, robo, texto, pediu):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, humano_id=marcas.ms_vendedora.id)
    if not pediu:  # o robô já tinha respondido igual
        _msg(lead, texto, ha=1440, modo="robo")
    _msg(lead, "Posso te mandar a proposta?", dele=False, ha=120, usuario_id=marcas.ms_vendedora.id)
    _chega(lead, texto)
    with sessao() as db:
        db.execute(update(Mensagem).where(Mensagem.lead_id == lead, Mensagem.direcao == "entrada",
                                          Mensagem.criado_em >= agora() - timedelta(minutes=5)).values(
            criado_em=agora() - timedelta(minutes=20)))
    assert (lead in _hoje(marcas.ms_vendedora.id)["escreveram"], lead in _fila(marcas.ms)) == (pediu, pediu)
    with sessao() as db:
        assert (texto in [f.texto for f in memoria.conversa(db, db.get(Lead, lead))]) == pediu


# ---------------------------------------------------------------- o retorno combinado
def test_o_aviso_de_vencimento_que_sai_sozinho_nao_e_a_equipe_falando(marcas, robo, relogio):
    lead = _pediu(marcas, robo, relogio, SEGUNDA.date() + timedelta(days=2), "me chama na quarta",
                  humano_id=marcas.ms_vendedora.id)
    relogio.agora += timedelta(days=2)
    aviso = dict(dele=False, campanha_id=_campanha(marcas.ms, marcas.ms_admin.id), angulo="renov_aviso")
    _msg(lead, "Seu certificado vence em 30 dias", quando=relogio.agora, **aviso)
    _cuidar()
    assert _retornos(lead)[0].status == "pendente"

    espera = _lead(marcas.ms, dono=marcas.ms_vendedora.id, humano_id=marcas.ms_vendedora.id)
    _msg(espera, "Conseguem emitir ainda hoje?", quando=relogio.agora - timedelta(hours=1))
    _msg(espera, "Seu certificado vence em 30 dias", quando=relogio.agora, **aviso)
    assert espera in _hoje(marcas.ms_vendedora.id)["escreveram"]
    _msg(espera, "Conseguimos, sim!", dele=False, quando=relogio.agora, usuario_id=marcas.ms_vendedora.id)
    assert espera not in _hoje(marcas.ms_vendedora.id)["escreveram"]


@pytest.mark.parametrize("dias", [0, 1])
def test_o_retorno_com_hora_espera_a_hora_que_ele_pediu(marcas, robo, relogio, dias):
    """"Me liga (amanhã) às 16h": o "combinado!" das 9:40 do dia não é a ligação das 16h."""
    lead = _pediu(marcas, robo, relogio, SEGUNDA.date() + timedelta(days=dias), "me liga às 16h", hora="16:00")
    for hora, ficou in ((time(9, 40), "pendente"), (time(16, 5), "feita")):
        relogio.agora = datetime.combine(SEGUNDA.date() + timedelta(days=dias), hora)
        _msg(lead, "Combinado!", dele=False, quando=relogio.agora, usuario_id=marcas.ms_vendedora.id)
        _cuidar()
        assert _retornos(lead)[0].status == ficou, hora


def test_falar_um_pouco_antes_da_hora_ja_e_o_retorno(marcas, robo, relogio):
    lead = _pediu(marcas, robo, relogio, SEGUNDA.date(), "me liga às 15h", hora="15:00")
    relogio.agora = datetime.combine(SEGUNDA.date(), time(14, 50))
    _msg(lead, "Oi, João! Falamos agora por telefone.", dele=False, quando=relogio.agora, usuario_id=marcas.ms_vendedora.id)
    _cuidar()
    assert _retornos(lead)[0].status == "feita"


def test_o_combinado_de_quem_pediu_em_cima_da_hora_nao_e_a_ligacao(marcas, robo, relogio):
    """Às 14h30 ele pede "me liga às 15h", a IA lê e a vendedora responde "Combinado!": o retorno espera as 15h."""
    relogio.agora = datetime.combine(SEGUNDA.date(), time(14, 30))
    lead = _pediu(marcas, robo, relogio, SEGUNDA.date(), "me liga às 15h", hora="15:00")
    for hora, ficou in ((time(14, 41), "pendente"), (time(15, 2), "feita")):
        relogio.agora = datetime.combine(SEGUNDA.date(), hora)
        _msg(lead, "Combinado!", dele=False, quando=relogio.agora, usuario_id=marcas.ms_vendedora.id)
        _cuidar()
        assert _retornos(lead)[0].status == ficou, hora


@pytest.mark.parametrize("pediu,falou,marcado", [(time(13, 55), time(13, 57), True), (time(14, 30), time(14, 32), True),
                                                 (time(13, 55), time(14, 40), False), (time(14, 30), time(15, 5), False),
                                                 (time(15, 5), time(15, 6), False)])
def test_me_liga_as_15h_lido_depois_das_15h(marcas, robo, relogio, pediu, falou, marcado):
    """A IA só volta à mesma conversa duas horas depois da última leitura. Se ninguém falou com ele na hora combinada, o retorno
    aparece para hoje; o "Combinado!" não é a ligação."""
    dia = SEGUNDA.date()
    relogio.agora = datetime.combine(dia, time(16, 10))
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(lead, "Agora não posso, me liga às 15h", quando=datetime.combine(dia, pediu))
    _msg(lead, "Combinado!", dele=False, quando=datetime.combine(dia, falou), usuario_id=marcas.ms_vendedora.id)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(dia, frase="me liga às 15h", hora="15:00"))
    memoria.ler(lead)
    assert [(t.data, t.hora) for t in _retornos(lead) if t.status == "pendente"] == [(dia, "15:00")] * marcado
    assert (lead in _hoje(marcas.ms_vendedora.id)["retomar"]) == marcado


def test_o_proximo_contato_que_a_pessoa_escreveu_fica(marcas, robo, relogio):
    na_ficha, quarta = SEGUNDA.date() + timedelta(days=30), SEGUNDA.date() + timedelta(days=2)

    def proximo(lead):
        with sessao() as db:
            return db.get(Lead, lead).proximo_contato

    antes = _pediu(marcas, robo, relogio, quarta, "me chama na quarta", proximo_contato=na_ficha)
    depois = _pediu(marcas, robo, relogio, quarta, "me chama na quarta")
    assert (proximo(antes), proximo(depois)) == (na_ficha, quarta)
    with sessao() as db:  # falou com ele no dia e escreveu quando volta a falar
        db.get(Lead, depois).proximo_contato = na_ficha
    relogio.agora += timedelta(days=2)
    _msg(depois, "Oi, João!", dele=False, quando=relogio.agora, usuario_id=marcas.ms_vendedora.id)
    _cuidar()
    assert (_retornos(depois)[0].status, proximo(depois)) == ("feita", na_ficha)


@pytest.mark.parametrize("escrita,fica", [(SEGUNDA.date() + timedelta(days=30), True), (SEGUNDA.date() - timedelta(days=3), False)])
def test_ja_falei_antes_do_dia_deixa_a_data_que_a_pessoa_escreveu(marcas, robo, relogio, escrita, fica):
    """O botão apagava o "Próximo contato" da ficha. O que já passou não diz mais nada: dá lugar ao retorno."""
    quarta = SEGUNDA.date() + timedelta(days=2)
    lead = _pediu(marcas, robo, relogio, quarta, "me chama na quarta", proximo_contato=escrita)

    def proximo():
        with sessao() as db:
            return db.get(Lead, lead).proximo_contato

    assert proximo() == (escrita if fica else quarta)
    c = _logar(marcas.ms_vendedora)
    c.post(f"/agenda/{_retornos(lead)[0].id}/feita", data={"csrf": csrf_de(c.get("/agenda").text), "voltar_para": "/agenda"})
    assert (_retornos(lead)[0].status, proximo()) == ("feita", escrita if fica else None)


def test_me_liga_amanha_de_novo_no_dia_seguinte_e_outro_pedido(marcas, robo, relogio):
    lead = _pediu(marcas, robo, relogio, SEGUNDA.date() + timedelta(days=1), "Me liga amanhã")
    relogio.agora += timedelta(days=1)
    _pede(robo, relogio, lead, SEGUNDA.date() + timedelta(days=2), "Me liga amanhã", mensagem=2)
    assert [(t.data - SEGUNDA.date()).days for t in _retornos(lead) if t.status == "pendente"] == [2]


@pytest.mark.parametrize("hora,falaram,marcado", [("", False, True), ("08:30", False, True), ("", True, False)])
def test_me_liga_amanha_lido_so_no_dia_vale_para_hoje(marcas, robo, relogio, hora, falaram, marcado):
    """As leituras do dia tinham acabado (ou ele escreveu à noite): a IA lê o "me liga amanhã" de ontem às 9h do dia."""
    lead, ontem = _lead(marcas.ms, dono=marcas.ms_vendedora.id), relogio.agora - timedelta(hours=17)
    _msg(lead, "Hoje não consigo, me liga amanhã", quando=ontem)
    _msg(lead, "Combinado!", dele=False, quando=ontem + timedelta(minutes=5), usuario_id=marcas.ms_vendedora.id)
    if falaram:
        _msg(lead, "Oi, João! Posso te ligar?", dele=False, quando=relogio.agora - timedelta(minutes=20),
             usuario_id=marcas.ms_vendedora.id)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(SEGUNDA.date(), frase="me liga amanhã", hora=hora))
    assert memoria.ler(lead)
    assert [(t.data, t.status) for t in _retornos(lead)] == [(SEGUNDA.date(), "pendente")] * marcado
    assert not (hora and marcado) or _retornos(lead)[0].hora == hora


def test_quem_recusou_antes_e_agora_pede_um_dia_continua_marcado(marcas, robo, relogio):
    """A equipe marcou Perdido (Sem interesse) e um mês depois ele escreve: a rotina de hora não pode cancelar o dia."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    relogio.agora -= timedelta(days=30)
    with sessao() as db:
        leads_servico.mudar_status(db, db.get(Lead, lead), "Perdido", db.get(Usuario, marcas.ms_vendedora.id), "Sem interesse")
        db.flush()
        db.execute(update(Historico).where(Historico.lead_id == lead).values(criado_em=relogio.agora))
    relogio.agora += timedelta(days=30)
    _pede(robo, relogio, lead, SEGUNDA.date() + timedelta(days=28), "Pensei melhor! Me chama mês que vem")
    _cuidar()
    assert [(t.status, t.resultado) for t in _retornos(lead)] == [("pendente", "")]


@pytest.mark.parametrize("como", ["recusou depois", "já falaram"])
def test_o_dia_combinado_que_ja_foi_resolvido_nao_volta(marcas, robo, relogio, como):
    """Ele pediu um dia e depois recusou, ou alguém clicou em "Já falei": no dia, a tela não diz "Ele pediu para falar em"."""
    sexta = SEGUNDA.date() + timedelta(days=11)
    lead = _pediu(marcas, robo, relogio, sexta, "me chama no dia 22")
    if como == "recusou depois":
        relogio.agora += timedelta(days=2)
        _msg(lead, "Fechei com outro, não precisa mais me chamar", quando=relogio.agora - timedelta(minutes=10))
        _responde(robo, intencao="sem_interesse", interesse="nenhum", acao="encerrar", acao_texto="Agradecer e encerrar.")
        assert memoria.ler(lead)
    else:
        c = _logar(marcas.ms_vendedora)
        c.post(f"/agenda/{_retornos(lead)[0].id}/feita", data={"csrf": csrf_de(c.get("/agenda").text), "voltar_para": "/agenda"})
    assert [t.status for t in _retornos(lead)] == ["cancelada" if como == "recusou depois" else "feita"]
    relogio.agora = datetime.combine(sexta, time(9))
    assert "Ele pediu para falar em" not in str(_visao(lead, marcas.ms_vendedora.id)["acao"])


def test_o_retorno_em_que_alguem_mudou_so_a_hora_nao_e_cancelado(marcas, robo, relogio):
    lead = _pediu(marcas, robo, relogio, SEGUNDA.date() + timedelta(days=4), "me chama na sexta")
    with sessao() as db:
        db.execute(update(Tarefa).where(Tarefa.lead_id == lead).values(hora="23:45"))  # o sistema nunca escolhe esta
    relogio.agora += timedelta(days=1)
    _msg(lead, "Vocês emitem para CPF também?", quando=relogio.agora - timedelta(minutes=10))
    _responde(robo)
    assert memoria.ler(lead) and _retornos(lead)[0].status == "pendente"


def test_retorno_esquecido_nao_segura_a_reserva(marcas, robo, relogio):
    lead = _pediu(marcas, robo, relogio, SEGUNDA.date() + timedelta(days=2), "me chama na quarta",
                  reservado_por_id=marcas.ms_vendedora.id, reservado_ate=SEGUNDA + timedelta(hours=1))
    for dias, com in ((2, marcas.ms_vendedora.id), (4, None)):  # no dia combinado ainda segura; esquecido, não
        relogio.agora = SEGUNDA + timedelta(days=dias)
        with sessao() as db:
            reservas.liberar_vencidas(db)
        with sessao() as db:
            assert db.get(Lead, lead).reservado_por_id == com, dias


def test_quem_pediu_para_sair_nao_tem_mensagem_pronta(marcas, robo):
    lead = _lead(marcas.ms, humano_id=marcas.ms_vendedora.id)
    _msg(lead, "Já pedi três vezes, quero falar com o responsável")
    _responde(robo, intencao="descadastro", acao="transferir_humano", mensagem="Posso explicar melhor a parceria?")
    assert memoria.ler(lead) and _visao(lead, marcas.ms_admin.id)["mensagem"] == ""


def test_a_objecao_velha_nao_conta_como_de_depois_da_aprovacao(marcas, robo):
    """A conversa é lida de novo hoje, mas a objeção é de 40 dias atrás e a sugestão foi aprovada há 10."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    dita = _msg(lead, "Já temos um fornecedor", ha=60 * 24 * 40)
    _msg(lead, "E como é o prazo dele?", dele=False, ha=60 * 24 * 40 - 5, usuario_id=marcas.ms_vendedora.id)
    _msg(lead, "Oi, tudo bem?", ha=30)
    _responde(robo, objecoes=[{"tipo": "fornecedor_atual", "frase": "Já temos um fornecedor", "mensagem": 1,
                               "situacao": "superada", "abordagem": "pergunta"}])
    assert memoria.ler(lead)
    (objecao,) = json.loads(_memoria(lead).objecoes)
    assert aprendizado_contas._hora(objecao["quando"]) == dita


# ---------------------------------------------------------------- a resposta mais nova que a leitura, em Oportunidades
@pytest.mark.parametrize("intencao,interesse,nova", [
    ("sem_interesse", "nenhum", "Pensei melhor: quanto custa o e-CNPJ?"), ("sem_interesse", "nenhum", "[áudio]"),
    ("fornecedor_atual", "baixo", "")])
def test_nao_quis_nunca_vem_marcado(marcas, robo, intencao, interesse, nova):
    """Um clique em "Marcar como atendido" sem olhar encerrava quem acabou de abrir espaço."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    op = _chega(lead, "Já temos fornecedor, obrigado")["oportunidade_id"]
    _responde(robo, intencao=intencao, interesse=interesse, acao="responder")
    assert memoria.ler(lead)
    with sessao() as db:  # a resposta e a leitura foram ontem
        db.execute(update(Mensagem).where(Mensagem.lead_id == lead).values(criado_em=agora() - timedelta(days=1)))
        db.execute(update(MemoriaLead).where(MemoriaLead.lead_id == lead).values(lida_ate=agora() - timedelta(hours=20)))
    if nova:
        op = _chega(lead, nova)["oportunidade_id"]
    assert _marcados(marcas.ms_vendedora, op) == []


def test_combinou_retorno_so_vem_marcado_com_a_leitura_em_dia(marcas, robo):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(lead, "me chama mês que vem", ha=60)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    assert memoria.ler(lead)
    assert _visao(lead, marcas.ms_admin.id)["resultado_provavel"] == "Combinou retorno"
    _msg(lead, "Pensando bem, não precisa", quando=agora() + timedelta(seconds=2))
    assert _visao(lead, marcas.ms_admin.id)["resultado_provavel"] == ""


@pytest.mark.parametrize("nova,pede", [("[áudio]", "Ouvir o áudio no WhatsApp"), ("Mudei de ideia! Quanto custa?", "QUER PREÇO")])
def test_o_cartao_da_resposta_nova_nao_mostra_a_leitura_velha(marcas, robo, nova, pede):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _chega(lead, "Não temos interesse no momento")
    _responde(robo, resumo="Disse que não quer.", intencao="sem_interesse", interesse="nenhum", acao="encerrar")
    assert memoria.ler(lead)
    with sessao() as db:
        db.execute(update(Mensagem).where(Mensagem.lead_id == lead).values(criado_em=agora() - timedelta(days=3)))
        db.execute(update(MemoriaLead).where(MemoriaLead.lead_id == lead).values(lida_ate=agora() - timedelta(days=3)))
    op = _chega(lead, nova)["oportunidade_id"]
    cartao = re.search(rf'id="op-{op}".*?MARCAR COMO ATENDIDO', _logar(marcas.ms_vendedora).get("/oportunidades").text, re.S).group(0)
    assert pede.lower() in cartao.lower() and "Disse que não quer." not in cartao
    assert _visao(lead, marcas.ms_vendedora.id)["acao"]["texto"] != sdr.PROXIMO_PASSO["SEM INTERESSE"]


def test_quem_espera_ha_mais_tempo_nao_some_atras_dos_ja_respondidos(marcas, robo):
    espera = _lead(marcas.ms, dono=marcas.ms_vendedora.id, humano_id=marcas.ms_vendedora.id)
    _msg(espera, "E a proposta, vocês mandam?", ha=60 * 24 * 5)
    with sessao() as db:
        leads = [Lead(empresa=f"{NOME} {n}", tenant_id=marcas.ms, status="Respondeu", observacoes=NOME,
                      vendedor_id=marcas.ms_vendedora.id) for n in range(100)]
        db.add_all(leads)
        db.flush()
        for lead in leads:
            for dele, dias in ((True, 2), (False, 1)):
                db.add(Mensagem(lead_id=lead.id, tenant_id=marcas.ms, canal="whatsapp", corpo="Obrigado!", modo="manual",
                                direcao="entrada" if dele else "saida", status="recebida" if dele else "enviada",
                                criado_em=agora() - timedelta(days=dias)))
    assert _hoje(marcas.ms_vendedora.id)["escreveram"] == [espera]


# ---------------------------------------------------------------- o que a ficha diz da leitura
def test_ler_agora_com_a_ia_fora_do_ar_diz_quando_ela_volta(marcas, robo, monkeypatch):
    dez = datetime.combine(date.today(), time(10))
    monkeypatch.setattr(memoria, "agora", lambda: dez)
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(lead, "Quanto custa?", quando=dez - timedelta(hours=1))
    monkeypatch.setattr(memoria, "em_segundo_plano", lambda funcao: funcao())
    robo.resposta = agente_ia.SemResposta("A IA não respondeu.", "sem crédito")
    c = _logar(marcas.ms_vendedora)
    csrf = csrf_de(c.get(f"/leads/{lead}").text)
    for _ in range(2):  # o clique que encontra a IA fora do ar e o de quem insiste
        cartao = _texto(_cartao(c.post(f"/leads/{lead}/memoria/ler", data={"csrf": csrf}).text))
        assert "A IA está fora do ar. A leitura começa sozinha às 10:30." in cartao and "está lendo" not in cartao
    assert len(robo.pedidos) == 1
    _responde(robo)
    monkeypatch.setattr(memoria, "agora", lambda: dez + timedelta(minutes=31))
    assert memoria.rodada() == 1 and _memoria(lead).pedida_em is None  # o pedido não se perdeu


def test_a_conversa_que_a_ia_recusa_nao_para_as_outras(marcas, robo):
    """Um pedido recusado (erro 400) é daquela conversa. Antes, a IA ficava "fora do ar" para todas as marcas, de 30 em 30
    minutos, enquanto alguém esperasse por ela."""
    ruim = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(ruim, "Esta ela recusa", ha=10)
    boas = [_lead(ar) for ar in (marcas.ms, marcas.ms, marcas.certy)]
    for lead in boas:
        _msg(lead, "Quanto custa o e-CNPJ?", ha=60)

    def responde(pedido):
        if any("Esta ela recusa" in m["texto"] for m in pedido["mensagens"]):
            return agente_ia.SemResposta(agente_ia.INDISPONIVEL, f"{agente_ia.PEDIDO_RECUSADO}: Error code: 400")
        return dict(VAZIO)

    robo.resposta = responde
    with sessao() as db:
        memoria.pedir(db, db.get(Lead, ruim))
    for vez in range(1, 7):
        memoria.rodada()
        assert len(robo.avisos) == vez
        espera = _memoria(ruim).espera_ate - agora()
        assert timedelta(0) < espera <= timedelta(hours=memoria.ESPERAS[min(vez, 3) - 1])
        with sessao() as db:
            assert ler_config(db, memoria.PAUSADA) == ""
            db.execute(update(MemoriaLead).where(MemoriaLead.lead_id == ruim).values(espera_ate=agora() - timedelta(minutes=1)))
    assert all(_memoria(lead).lida_ate for lead in boas) and _memoria(ruim).lida_ate is None  # e continua na fila


def test_a_ficha_diz_o_dia_em_que_a_ia_tenta_de_novo(marcas, robo, monkeypatch):
    dez = datetime.combine(date.today(), time(10))
    monkeypatch.setattr(memoria, "agora", lambda: dez)
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(lead, "Quanto custa?", quando=dez - timedelta(hours=1))
    c = _logar(marcas.ms_vendedora)

    def ficha():
        memoria._nao_leu(lead)
        return _texto(_cartao(c.get(f"/leads/{lead}").text))

    assert ["Ela tenta de novo às 11:00." in ficha(), "Ela tenta de novo às 16:00." in ficha(),
            f"Ela tenta de novo às 10:00 do dia {dez + timedelta(days=1):%d/%m}." in ficha()] == [True] * 3
    with sessao() as db:  # a conversa do parceiro só é lida a pedido
        p = Parceiro(escritorio=NOME, tenant_id=marcas.ms)
        db.add(p)
        db.flush()
        db.get(Lead, lead).parceiro_id = p.id
        db.execute(update(MemoriaLead).where(MemoriaLead.lead_id == lead).values(erros=0))
    assert "tenta de novo às" not in (texto := ficha()) and "para tentar de novo." in texto


def test_marcar_como_atendido_nao_diz_que_a_ultima_mensagem_e_nossa(marcas, robo):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(lead, "Quanto custa?", ha=60)
    with sessao() as db:
        db.add(Oportunidade(lead_id=lead, tenant_id=marcas.ms, status="assumida", responsavel_id=marcas.ms_vendedora.id,
                            assumida_em=agora() - timedelta(minutes=5)))
    acao = _visao(lead, marcas.ms_vendedora.id)["acao"]
    assert acao["codigo"] == "aguardar" and "A vez é dele" in acao["motivo"] and "mensagem é nossa" not in acao["motivo"]


def test_as_duas_ias_recebem_as_mesmas_regras_de_conversa():
    """A mensagem sugerida (memoria.py) e o balão (agente_instrucoes.py) não podem mandar coisas opostas."""
    for texto in (memoria.INSTRUCOES, agente_instrucoes.INSTRUCOES):
        assert all(regra in texto.lower() for regra in ("segunda opção", "agora não", "contador", "praticidade"))
    assert "A mensagem sugerida e a mensagem pronta" in agente_instrucoes.INSTRUCOES
