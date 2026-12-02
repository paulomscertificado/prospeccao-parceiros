"""Atrasados e programados nas telas Envios e Minha fila (pedido da Maria em 30/11/2026: "você está misturando os
programados com os atrasados.... está calculando errado").

- atrasado = passou mais de 30 minutos da hora marcada e ainda não saiu, de hoje ou de outro dia;
- o atrasado que o sistema remarcou sozinho para a próxima vaga continua atrasado, com a hora que perdeu ("Remarcado");
- "Programado" é só o que ainda vai sair no horário;
- no Quando, cada envio fica em um só período: atrasados + hoje + amanhã + próximos dias = todos."""

from datetime import date, datetime, timedelta
from itertools import count

from sqlalchemy import create_engine, select, text

from app import banco, campanhas
from app.banco import agora, sessao
from app.campanhas import JanelaDeEnvio
from app.modelos import Campanha, Lead, Tarefa, Usuario
from app.rotas import fila

TERCA = datetime(2026, 11, 17, 14, 0)  # terça-feira, 14:00
HOJE = TERCA.date()
JANELA = JanelaDeEnvio(inicio="08:30", fim="18:00", renov_inicio="10:00", renov_fim="18:00")
_numeros = count(910001)


def _toque(data=HOJE, hora="10:00", canal="whatsapp", campanha=7, atrasado_desde=None, status="pendente"):
    n = next(_numeros)
    lead = Lead(empresa=f"Atraso Teste {n}", whatsapp="(81) 98888-0101", email=f"c{n}@atraso-teste.com.br",
                status="Contatado")
    lead.id = n
    t = Tarefa(tipo="prospeccao", canal=canal, data=data, hora=hora, campanha_id=campanha, status=status,
               atrasado_desde=atrasado_desde)
    t.id, t.lead_id, t.lead = n, n, lead
    return t


def _itens(tarefas, recentes=None, whats_auto=True, no_horario=True, espera_whatsapp=frozenset(), email_auto=True,
           recentes_email=None):
    """Os toques como a tela mostra: campanha 7 com o WhatsApp automático (sai sozinho), dentro do horário."""
    return fila.itens_da_fila(tarefas, HOJE, no_horario, set(), email_auto, whats_auto, {7: "empresas_novas"}, set(),
                              recentes or {}, set(espera_whatsapp), recentes_email or {}, JANELA)


def test_atrasado_e_quem_passou_mais_de_30_minutos_da_hora(monkeypatch):
    monkeypatch.setattr(fila, "agora", lambda: TERCA)
    cedo, quase, passou, tarde = _toque(hora="10:00"), _toque(hora="13:45"), _toque(hora="13:29"), _toque(hora="16:00")
    ontem = _toque(data=HOJE - timedelta(days=1), hora="10:00")
    itens = {p["t"].id: p for p in _itens([cedo, quase, passou, tarde, ontem])}
    assert itens[cedo.id]["atrasado"] and itens[cedo.id]["atraso"] == "atrasado há 4 h"
    assert itens[cedo.id]["situacao"] == "sozinho"  # passou da hora: sai sozinho na próxima vez da fila
    assert not itens[quase.id]["atrasado"]  # 15 minutos: a fila manda um por vez, ainda não é atraso
    assert itens[passou.id]["atrasado"] and itens[passou.id]["atraso"] == "atrasado há 31 min"
    assert not itens[tarde.id]["atrasado"] and itens[tarde.id]["situacao"] == "programado"
    assert itens[ontem.id]["atrasado"] and itens[ontem.id]["atraso"] == "atrasado há 1 dia"
    assert itens[ontem.id]["atrasado_desde"] == datetime(2026, 11, 16, 10, 0)


def test_programado_so_para_quem_ainda_vai_sair_no_horario(monkeypatch):
    monkeypatch.setattr(fila, "agora", lambda: TERCA)
    # passou da hora e espera as 20 h do último WhatsApp para a empresa: atrasado, "Sai sozinho" com o horário previsto
    espera = _toque(hora="10:00")
    p = _itens([espera], recentes={espera.lead_id: datetime(2026, 11, 17, 12, 41)})[0]
    assert p["atrasado"] and p["situacao"] == "sozinho" and p["rotulo"] == "Sai sozinho"
    assert p["previsto"] == "amanhã às 08:41" and "há menos de 20 h" in p["motivo"]
    # ainda no horário (16:00), com a mesma espera das 20 h: continua Programado
    depois = _toque(hora="16:00")
    p = _itens([depois], recentes={depois.lead_id: datetime(2026, 11, 17, 12, 41)})[0]
    assert not p["atrasado"] and p["situacao"] == "programado"


def test_remarcado_pelo_sistema_continua_atrasado_com_a_hora_que_perdeu(monkeypatch):
    monkeypatch.setattr(fila, "agora", lambda: TERCA)
    remarcado = _toque(hora="16:21", atrasado_desde=datetime(2026, 11, 13, 10, 41))  # perdeu sexta, 13/11
    p = _itens([remarcado])[0]
    assert p["atrasado"] and p["situacao"] == "remarcado" and p["rotulo"] == "Remarcado"
    assert p["atraso"] == "atrasado há 4 dias" and p["previsto"] == "hoje às 16:21"
    assert p["motivo"].startswith("Era para 13/11 às 10:41 e não saiu: o sistema remarcou para hoje às 16:21")
    amanha = _toque(data=HOJE + timedelta(days=1), hora="09:12", atrasado_desde=datetime(2026, 11, 16, 15, 3))
    p = _itens([amanha])[0]
    assert p["atrasado"] and p["situacao"] == "remarcado"
    assert p["motivo"] == "Era para 16/11 às 15:03 e não saiu: o sistema remarcou para amanhã às 09:12 (sai sozinho)"


def test_remarcado_mostra_remarcado_ou_o_que_falta_para_sair(monkeypatch):
    monkeypatch.setattr(fila, "agora", lambda: datetime(2026, 11, 17, 7, 0))  # antes do horário de envio
    remarcado = _toque(hora="16:21", atrasado_desde=datetime(2026, 11, 13, 10, 41))
    p = _itens([remarcado], no_horario=False)[0]
    assert p["situacao"] == "remarcado"  # vai sair sozinho na vaga nova: "Remarcado", não "Fora do horário"
    assert p["motivo"] == ("Era para 13/11 às 10:41 e não saiu: o sistema remarcou para hoje às 16:21. "
                           "Aguardando o horário de envio")
    monkeypatch.setattr(fila, "agora", lambda: TERCA)
    p = _itens([remarcado], whats_auto=False)[0]
    assert p["situacao"] == "clique" and p["atrasado"]  # depende de um clique: a situação mostra o que falta
    assert p["motivo"].startswith("Era para 13/11 às 10:41 e não saiu: o sistema remarcou para hoje às 16:21. ")


def test_quantos_saem_por_hora_com_o_email_que_espera_o_whatsapp(monkeypatch):
    """E-mail de hoje que passou da hora e espera o WhatsApp da empresa (a fila de e-mail segura o e-mail só até acabar
    o dia dele): se o WhatsApp espera um clique, o e-mail sai no próximo horário de envio depois do dia dele; se o
    WhatsApp sai na próxima rodada, o e-mail sai logo depois e conta agora."""
    monkeypatch.setattr(fila, "agora", lambda: TERCA)
    zap = _toque(hora="10:00")
    mail = _toque(canal="email", hora="12:00")
    mail.lead, mail.lead_id = zap.lead, zap.lead_id
    itens = _itens([zap, mail], whats_auto=False, espera_whatsapp={mail.id})
    assert [p["situacao"] for p in itens] == ["clique", "sozinho"] and all(p["atrasado"] for p in itens)
    assert itens[1]["previsto"] == "amanhã às 08:30"
    assert itens[1]["motivo"].endswith("se o WhatsApp não sair até o fim do dia do e-mail, o e-mail sai sem esperar")
    r = fila.por_hora(itens, HOJE)
    assert r["sem_hora"] == {"whatsapp": 1, "email": 0}
    assert [d["titulo"] for d in r["dias"]] == ["Amanhã"] and dict(r["dias"][0]["horas"])[8]["email"] == 1
    # o quadro mostra os próximos 7 dias: o que sai depois disso não faz um dia pela metade
    longe = _toque(data=HOJE + timedelta(days=12), hora="09:31", atrasado_desde=datetime(2026, 11, 16, 10, 41))
    assert [d["dia"] for d in fila.por_hora(_itens([longe]), HOJE)["dias"]] == []
    itens = _itens([zap, mail], espera_whatsapp={mail.id})  # WhatsApp automático ligado: ele sai na próxima rodada
    assert [p["situacao"] for p in itens] == ["sozinho", "sozinho"] and itens[1]["previsto"] == "hoje às 14:00"
    r = fila.por_hora(itens, HOJE)
    assert r["sem_hora"] == {"whatsapp": 0, "email": 0}
    assert dict(r["dias"][0]["horas"])[14] == {"whatsapp": 1, "email": 1}
    # a empresa recebeu e-mail às 13:00: o e-mail espera também as 20 h (sai amanhã às 09:00, depois do WhatsApp)
    itens = _itens([zap, mail], espera_whatsapp={mail.id}, recentes_email={mail.lead_id: datetime(2026, 11, 17, 13, 0)})
    assert itens[1]["previsto"] == "amanhã às 09:00"
    # e-mail que não sai sozinho (envio automático de e-mail desligado): sem hora para sair, mesmo com o WhatsApp saindo
    itens = _itens([zap, mail], espera_whatsapp={mail.id}, email_auto=False)
    assert itens[1]["situacao"] == "email_manual"
    assert fila.por_hora(itens, HOJE)["sem_hora"] == {"whatsapp": 0, "email": 1}


def test_email_que_espera_dois_whatsapps_sai_depois_dos_dois_ou_no_fim_do_dia(monkeypatch):
    """A fila de e-mail segura o e-mail enquanto a empresa tem algum WhatsApp antes dele, até acabar o dia do e-mail:
    se um deles espera um clique, o e-mail espera até lá, mesmo com o outro saindo na próxima rodada."""
    monkeypatch.setattr(fila, "agora", lambda: TERCA)
    w1 = _toque(data=HOJE - timedelta(days=1), hora="10:00")  # de ontem: sai sozinho na próxima rodada
    w2 = _toque(hora="09:00")  # espera o toque anterior (w1) sair
    mail = _toque(canal="email", hora="11:00")
    for t in (w2, mail):
        t.lead, t.lead_id = w1.lead, w1.lead_id
    itens = fila.itens_da_fila([w1, w2, mail], HOJE, True, set(), True, True, {7: "empresas_novas"}, {w2.id}, {},
                               {mail.id}, {}, JANELA)
    por_id = {p["t"].id: p for p in itens}
    assert por_id[w1.id]["situacao"] == "sozinho" and por_id[w2.id]["situacao"] == "clique"
    assert por_id[mail.id]["previsto"] == "amanhã às 08:30" and por_id[mail.id]["situacao"] == "sozinho"
    assert fila.por_hora(itens, HOJE)["sem_hora"] == {"whatsapp": 1, "email": 0}
    # só o w1 (saindo agora) antes do e-mail: o e-mail sai logo depois dele
    itens = fila.itens_da_fila([w1, mail], HOJE, True, set(), True, True, {7: "empresas_novas"}, set(), {}, {mail.id},
                               {}, JANELA)
    assert itens[1]["previsto"] == "hoje às 14:00"
    # WhatsApp com mais de 2 dias de atraso não segura o e-mail na fila: também não tira a hora dele aqui
    antigo = _toque(data=HOJE - timedelta(days=3), hora="10:00")
    antigo.lead, antigo.lead_id = w1.lead, w1.lead_id
    itens = fila.itens_da_fila([antigo, w1, mail], HOJE, True, set(), True, True, {7: "empresas_novas"}, set(), {},
                               {mail.id}, {}, JANELA)
    assert itens[0]["situacao"] == "clique" and itens[2]["previsto"] == "hoje às 14:00"


def test_textos_e_horarios_do_email_que_espera_o_whatsapp(monkeypatch):
    zap = _toque(hora="08:00")
    mail = _toque(canal="email", hora="10:00")
    mail.lead, mail.lead_id = zap.lead, zap.lead_id
    # antes de abrir o horário de envio, com o WhatsApp esperando um clique: diz que espera os dois
    monkeypatch.setattr(fila, "agora", lambda: datetime(2026, 11, 17, 7, 0))
    p = _itens([zap, mail], whats_auto=False, no_horario=False, espera_whatsapp={mail.id})[1]
    assert p["situacao"] == "horario" and p["previsto"] == "amanhã às 08:30"
    assert p["motivo"] == ("Aguardando o horário de envio e o WhatsApp desta empresa; se o WhatsApp não sair até o fim "
                           "do dia do e-mail, o e-mail sai sem esperar")
    monkeypatch.setattr(fila, "agora", lambda: TERCA)
    # e-mail de sexta: no dia dele, o WhatsApp de hoje já terá mais de 2 dias de atraso e não segura mais o e-mail
    sexta = _toque(canal="email", data=HOJE + timedelta(days=3), hora="12:00")
    sexta.lead, sexta.lead_id = zap.lead, zap.lead_id
    p = _itens([zap, sexta], whats_auto=False, espera_whatsapp={sexta.id})[1]
    assert p["previsto"] == "20/11 às 12:00"
    # quem dá a hora é o WhatsApp (15:00, depois das 20 h do e-mail): o motivo não fala das 20 h do e-mail
    zap10, mail12 = _toque(hora="10:00"), _toque(canal="email", hora="12:00")
    mail12.lead, mail12.lead_id = zap10.lead, zap10.lead_id
    itens = _itens([zap10, mail12], espera_whatsapp={mail12.id}, recentes={zap10.lead_id: datetime(2026, 11, 16, 19, 0)},
                   recentes_email={zap10.lead_id: datetime(2026, 11, 16, 18, 30)})
    assert itens[0]["previsto"] == "hoje às 15:00" and itens[1]["previsto"] == "hoje às 15:00"
    assert itens[1]["motivo"] == "Sai sozinho depois do WhatsApp desta empresa (o WhatsApp tem prioridade)"


def test_ordem_do_banco_poe_os_atrasados_primeiro_pela_hora_que_perderam(cliente):
    """A ordem das telas (fila.ORDEM_DA_FILA, no banco): pelo dia e pela hora que o toque perdeu (o remarcado pelo
    sistema) ou pelos marcados (os outros), para os limites de linhas nunca cortarem um atrasado."""
    hoje = date.today()
    ontem, amanha = hoje - timedelta(days=1), hoje + timedelta(days=1)
    with sessao() as db:
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
        camp = Campanha(nome="Ordem Dos Atrasados", status="ativa", usuario_id=admin.id, canais="whatsapp",
                        tipo="empresas_novas", aprovado_em=agora())
        db.add(camp)
        db.flush()
        toques = {}
        for nome, dia, hora, desde in (
                ("remarcado de ontem", hoje + timedelta(days=12), "09:31", datetime.combine(ontem, datetime.min.time()).replace(hour=10, minute=41)),
                ("ontem 08:00", ontem, "08:00", None),
                ("remarcado de hoje 14:00", hoje, "14:30", datetime.combine(hoje, datetime.min.time()).replace(hour=14)),
                ("hoje 13:29", hoje, "13:29", None), ("hoje 13:31", hoje, "13:31", None), ("hoje 16:00", hoje, "16:00", None),
                ("amanhã 08:41", amanha, "08:41", None)):
            t = Tarefa(tipo="prospeccao", campanha_id=camp.id, canal="whatsapp", data=dia, hora=hora, status="pendente",
                       mensagem="Olá!", atrasado_desde=desde)
            db.add(t)
            db.flush()
            toques[t.id] = nome
        ordem = [toques[i] for i in db.execute(select(Tarefa.id).where(Tarefa.campanha_id == camp.id)
                                               .order_by(*fila.ORDEM_DA_FILA)).scalars()]
        assert ordem == ["ontem 08:00", "remarcado de ontem", "hoje 13:29", "hoje 13:31", "remarcado de hoje 14:00",
                         "hoje 16:00", "amanhã 08:41"]
        db.rollback()


def test_cada_envio_fica_em_um_so_periodo_e_a_soma_da_o_todos(monkeypatch):
    monkeypatch.setattr(fila, "agora", lambda: TERCA)
    tarefas = [_toque(data=HOJE - timedelta(days=2), hora="10:15"),  # atrasado de outro dia
               _toque(hora="09:40"),  # atrasado de hoje
               _toque(data=HOJE + timedelta(days=1), hora="11:02",
                      atrasado_desde=datetime(2026, 11, 16, 10, 41)),  # remarcado para amanhã: continua atrasado
               _toque(hora="17:31"),  # hoje, ainda no horário
               _toque(data=HOJE + timedelta(days=1), hora="09:12"),  # amanhã
               _toque(data=HOJE + timedelta(days=3), hora="14:40")]  # próximos dias
    itens = _itens(tarefas)
    conta = {k: sum(1 for p in itens if fila._no_periodo(p, k, HOJE)) for k, _ in fila.PERIODOS}
    assert conta == {"todos": 6, "atrasados": 3, "hoje": 1, "amanha": 1, "proximos": 1}
    assert sum(conta[k] for k in ("atrasados", "hoje", "amanha", "proximos")) == conta["todos"]
    assert "ate_hoje" not in dict(fila.PERIODOS)  # "Hoje e atrasados" juntava os de hoje com os atrasados
    grupos = fila._agrupar_por_dia(itens, HOJE)
    assert [g["titulo"] for g in grupos] == ["Atrasados", "Hoje", "Amanhã", "Sexta-feira"]
    # em Atrasados, o mais antigo primeiro (pela hora que perdeu)
    assert [p["t"].id for p in grupos[0]["itens"]] == [tarefas[0].id, tarefas[2].id, tarefas[1].id]


def test_whatsapp_automatico_desligado_nao_diz_que_esta_atrasado(monkeypatch):
    monkeypatch.setattr(fila, "agora", lambda: TERCA)
    p = _itens([_toque(hora="16:00")], whats_auto=False)[0]
    assert p["situacao"] == "clique" and "atrasado mais de" not in p["motivo"]
    assert "A fila manda o WhatsApp sozinha" in p["motivo"]


def test_guardar_atraso_so_quando_o_toque_ja_estava_atrasado():
    momento, ontem = TERCA, HOJE - timedelta(days=1)
    t = _toque(hora="16:21")  # o sistema acabou de mudar de ontem 10:41 para hoje 16:21
    campanhas.guardar_atraso(t, ontem, "10:41", momento)
    assert t.atrasado_desde == datetime(2026, 11, 16, 10, 41)
    t.hora = "17:03"
    campanhas.guardar_atraso(t, HOJE, "16:21", momento)  # remarcado de novo: fica a primeira hora perdida
    assert t.atrasado_desde == datetime(2026, 11, 16, 10, 41)
    recente = _toque(hora="14:21")
    campanhas.guardar_atraso(recente, HOJE, "13:50", momento)  # 10 minutos: ainda não era atraso
    assert recente.atrasado_desde is None
    futuro = _toque(data=HOJE + timedelta(days=2), hora="10:03")
    campanhas.guardar_atraso(futuro, HOJE + timedelta(days=1), "10:41", momento)  # hora lotada num dia que vem
    assert futuro.atrasado_desde is None
    igual = _toque(data=ontem, hora="10:41")
    campanhas.guardar_atraso(igual, ontem, "10:41", momento)  # não mudou de lugar: o atraso aparece pela data
    assert igual.atrasado_desde is None
    rascunho = _toque(hora="16:21", status="rascunho")
    campanhas.guardar_atraso(rascunho, ontem, "10:41", momento)  # campanha esperando aprovação: não é atraso
    assert rascunho.atrasado_desde is None
    recusado = _toque(hora="14:30")  # a API oficial recusou às 14:00 o aviso das 13:55: tenta de novo às 14:30
    campanhas.guardar_atraso(recusado, HOJE, "13:55", momento, falhou=True)  # tentou e não saiu: já é atraso
    assert recusado.atrasado_desde == datetime(2026, 11, 17, 13, 55)


def test_envios_e_minha_fila_mostram_o_remarcado_em_atrasados(cliente, monkeypatch):
    ontem = date.today() - timedelta(days=1)
    perdeu = datetime(ontem.year, ontem.month, ontem.day, 10, 41)
    with sessao() as db:
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
        camp = Campanha(nome="Atrasados Remarcados Tela", status="ativa", usuario_id=admin.id, canais="whatsapp",
                        tipo="empresas_novas", aprovado_em=agora())
        db.add(camp)
        db.flush()
        for nome, dias, hora, desde in (("Remarcada Na Tela Ltda", 1, "10:12", perdeu),
                                        # perdeu anteontem; a vaga nova está a mais de 7 dias
                                        ("Remarcada Longe Ltda", 12, "09:31", perdeu - timedelta(days=1)),
                                        ("Clique Antigo Ltda", -3, "15:07", None),  # atrasado há 3 dias: espera clique
                                        ("No Horario Um Ltda", 1, "08:41", None),
                                        ("No Horario Dois Ltda", 1, "08:52", None)):
            lead = Lead(empresa=nome, whatsapp="(81) 98888-0103", status="Contatado", vendedor_id=admin.id)
            db.add(lead)
            db.flush()
            db.add(Tarefa(tipo="prospeccao", lead_id=lead.id, campanha_id=camp.id, canal="whatsapp",
                          data=date.today() + timedelta(days=dias), hora=hora, status="pendente", mensagem="Olá!",
                          atrasado_desde=desde))
        db.commit()
        camp_id = camp.id

    def proximos(url: str) -> str:
        return cliente.get(url).text.split("Toques das campanhas ativas que ainda", 1)[1]

    try:
        tela = proximos(f"/envios?aba=proximos&campanha={camp_id}")
        assert "Remarcada Na Tela Ltda" in tela and 'selo-alerta">Remarcado<' in tela and "atrasado há 1 dia" in tela
        assert f"Era para {ontem:%d/%m} às 10:41 e não saiu" in tela
        assert "Remarcada Longe Ltda" in tela  # a vaga nova está a mais de 7 dias, mas o atraso continua à mostra
        chips = cliente.get(f"/envios?aba=proximos&campanha={camp_id}").text  # os filtros ficam acima do texto
        assert 'Atrasados <span class="n">3</span>' in chips and 'Amanhã <span class="n">2</span>' in chips
        assert "Hoje e atrasados" not in cliente.get("/envios?aba=proximos").text
        assert "Remarcada Na Tela Ltda" in proximos(f"/envios?aba=proximos&campanha={camp_id}&quando=atrasados")
        amanha = proximos(f"/envios?aba=proximos&campanha={camp_id}&quando=amanha")
        assert "Remarcada Na Tela Ltda" not in amanha and "No Horario Um Ltda" in amanha
        minha_fila = cliente.get(f"/fila?campanha={camp_id}").text
        assert "Remarcada Na Tela Ltda" in minha_fila and 'selo-alerta">Remarcado<' in minha_fila
        assert "Remarcada Longe Ltda" in minha_fila
        # o quadro "Quantos saem por hora" fica nos próximos 7 dias: a vaga longe não vira um dia pela metade
        quadro = minha_fila.split('class="por-hora"', 1)[1].split('class="dia-fila', 1)[0]
        assert f"{date.today() + timedelta(days=12):%d/%m}" not in quadro
        # os atrasados vêm primeiro, pela hora que perderam (o mais antigo antes), mesmo o remarcado para longe: com
        # espaço para 2, aparecem o que espera o clique há 3 dias e o remarcado que perdeu anteontem; nenhum que está
        # no horário
        monkeypatch.setattr(fila, "LIMITE_MOSTRAR", 2)
        for pagina in (proximos(f"/envios?aba=proximos&campanha={camp_id}"), cliente.get(f"/fila?campanha={camp_id}").text):
            assert "Clique Antigo Ltda" in pagina and "Remarcada Longe Ltda" in pagina
            assert "Remarcada Na Tela Ltda" not in pagina and "No Horario Um Ltda" not in pagina
            assert pagina.index("Clique Antigo Ltda") < pagina.index("Remarcada Longe Ltda")
    finally:
        with sessao() as db:  # não deixa o toque na fila dos outros testes
            for t in db.execute(select(Tarefa).where(Tarefa.campanha_id == camp_id)).scalars():
                t.status = "cancelada"
            db.get(Campanha, camp_id).status = "cancelada"


def test_a_coluna_nova_nasce_no_banco_do_sistema_no_ar(monkeypatch, tmp_path):
    """A coluna nova nasce sozinha nos bancos que já existem (banco.migrar_colunas, o mesmo caminho do servidor; aqui
    num SQLite antigo). Os toques que já existem ficam sem a hora perdida: os remarcados antes de 30/11/2026 aparecem
    pela hora nova."""
    motor_antigo = create_engine(f"sqlite:///{(tmp_path / 'antes.db').as_posix()}")
    with motor_antigo.begin() as con:
        con.execute(text("CREATE TABLE tarefas (id INTEGER PRIMARY KEY, data DATE, hora VARCHAR(5), status VARCHAR(20))"))
        con.execute(text("INSERT INTO tarefas (id, data, hora, status) VALUES (1, '2026-11-27', '10:41', 'pendente')"))
    monkeypatch.setattr(banco, "motor", motor_antigo)
    try:
        assert "tarefas.atrasado_desde" in banco.migrar_colunas()
        with motor_antigo.connect() as con:
            assert con.execute(text("SELECT atrasado_desde FROM tarefas WHERE id = 1")).scalar() is None
    finally:
        motor_antigo.dispose()
