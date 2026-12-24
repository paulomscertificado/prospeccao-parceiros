"""As vagas de envio no SDR Core, o agente do balão (pedido de 24/12/2026: "veja quantas vagas de disparos eu tenho
hoje"). A consulta da IA (agente_ferramentas, get_slots) e a opção pronta (agente_atalhos.vagas_hoje) dão os números dos
quadros da Nova campanha (vagas.para_tela e vagas_email.para_tela) sem passar do limite por dia do número, dizem por que não
cabe mais nada e avisam quando algo fora do quadro segura o envio. E a fila da equipe é contada inteira."""
import json
import re
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest

from app import agente_atalhos, agente_ferramentas, autorizacao, feriados, isolamento, marca, mensagens, vagas, vagas_email
from app.banco import FabricaSessao, agora, gravar_config, usar_config_da_ar
from app.integracoes import whatsapp_leads
from app.modelos import Campanha, ConexaoWhatsApp, ContaEmail, Lead, MarcaAR, Mensagem, Tarefa, Tenant, Usuario

# 07:30 às 20:00: um dia inteiro tem 64 WhatsApps (6 por hora) e 80 e-mails (o limite do dia)
REGRAS = {"horario_envio_inicio": "07:30", "horario_envio_fim": "20:00", "pular_fim_de_semana": "1",
          "limite_hora_whatsapp": "6", "limite_diario_whatsapp": "100", "limite_frios_whatsapp": "0", "pausa_frios_sair": "0",
          "limite_hora_email": "20", "limite_diario_email": "80", "enviar_whatsapp_automatico": "1",
          "enviar_email_automatico": "1", "modulo_campanhas": "1"}
ENDERECO = "conta.da.vaga@vagas-agente.teste"


@contextmanager
def _marca(monkeypatch, hora="12:18", dia=None, numero="WhatsApp de Vaga", conta=ENDERECO, estado=None, nome="Marca das vagas",
           **regras):
    """Uma marca só deste teste, com uma pessoa, o número e a conta dela, na hora `hora` do próximo dia útil (ou de `dia`).
    `estado`: o do número no WhatsApp Leads (None = conectado). Nada fica no banco."""
    db = FabricaSessao()
    try:
        ar = Tenant(slug="vagas-do-agente", nome=nome)
        db.add(ar)
        db.flush()
        marca.esquecer(ar.id)
        usar_config_da_ar(db, ar.id)
        for chave, valor in {**REGRAS, **regras}.items():
            gravar_config(db, chave, valor)
        pessoa = Usuario(nome="Vaga Teste", email="pessoa@vagas-agente.teste", perfil="vendedor", senha_hash="x", tenant_id=ar.id)
        db.add(pessoa)
        db.flush()
        conexao = f"u{pessoa.id}"
        if numero:
            db.add(ConexaoWhatsApp(id=conexao, nome=numero, dono_id=pessoa.id, tenant_id=ar.id))
        if conta:
            db.add(ContaEmail(nome="Conta da vaga", dono_id=pessoa.id, endereco=conta, tenant_id=ar.id, ativa=True))
        db.flush()
        sem = feriados.dias_sem_envio(db, pessoa)
        if dia is None:
            dia = date.today() + timedelta(days=3)
            while dia.weekday() >= 5 or dia in sem:
                dia += timedelta(days=1)
        momento = datetime.combine(dia, time.fromisoformat(hora))
        for modulo in (vagas, vagas_email, mensagens):
            monkeypatch.setattr(modulo, "agora", lambda: momento)
        monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {
            "disponivel": True, "conexoes": {conexao: estado or {"conectado": True}}})
        isolamento.ligar(db, pessoa, None)
        camp = Campanha(nome="Campanha das vagas", tipo="parceiros", status="ativa", usuario_id=pessoa.id, tenant_id=ar.id,
                        canais="whatsapp,email", aprovado_em=agora())
        db.add(camp)
        db.flush()
        yield SimpleNamespace(db=db, ar=ar.id, pessoa=pessoa, dia=dia, momento=momento, campanha=camp, conexao=conexao,
                              consultas=agente_ferramentas.Consultas(db, pessoa, ar.id))
    finally:
        db.rollback()
        db.close()


def _toques(cena, quantos, canal, dia, hora="14:05", **outros) -> list[Tarefa]:
    """`quantos` envios marcados, cada um para uma empresa."""
    leads = [Lead(empresa=f"Empresa {canal} {dia} {i}", whatsapp=f"(81) 9{85000000 + i}", vendedor_id=cena.pessoa.id,
                  email=f"contato{i}@vagas-agente-empresa.teste", status="Abordagem criada", tenant_id=cena.ar)
             for i in range(quantos)]
    cena.db.add_all(leads)
    cena.db.flush()
    toques = [Tarefa(tipo="prospeccao", canal=canal, data=dia, hora=hora, status="pendente", mensagem="Olá!", acao="Toque",
                     lead_id=lead.id, campanha_id=cena.campanha.id, usuario_id=cena.pessoa.id, tenant_id=cena.ar, **outros)
              for lead in leads]
    cena.db.add_all(toques)
    cena.db.flush()
    return toques


def _sairam(cena, quantos, canal) -> None:
    cena.db.add_all([Mensagem(canal=canal, direcao="saida", status="enviada", corpo="Olá!", tenant_id=cena.ar,
                              conexao=cena.conexao if canal == "whatsapp" else "", criado_em=cena.momento)
                     for _ in range(quantos)])
    cena.db.flush()


def _pronta(cena) -> str:
    """A resposta da opção pronta, com o hífen comum no lugar do que não quebra a linha."""
    return agente_atalhos.vagas_hoje(cena.consultas, "/").replace("\u2011", "-")


# ---------------------------------------------------------------- os números são os do quadro
def test_as_vagas_do_balao_sao_as_dos_quadros(cliente, monkeypatch):
    with _marca(monkeypatch) as cena:
        _toques(cena, 2, "whatsapp", cena.dia)
        _toques(cena, 3, "email", cena.dia)
        _sairam(cena, 4, "email")
        amanha = next(d["dia"] for d in vagas.para_tela(cena.db, cena.pessoa)["dias"] if not d["hoje"])
        _toques(cena, 5, "whatsapp", amanha)
        d = cena.consultas.vagas_de_envio()

        assert d["whatsapp"]["numero"] == "WhatsApp de Vaga" and "avisos" not in d["whatsapp"]
        assert d["whatsapp"]["hoje"] == {"livres": 35, "cabem": 37, "ja_marcados": 2, "a_partir_das": "13:30", "ja_sairam": 0}
        assert d["email"]["hoje"] == {"livres": 73, "cabem": 76, "ja_marcados": 3, "a_partir_das": "13:30", "ja_sairam": 4}
        assert (d["whatsapp"]["num_dia_inteiro"], d["email"]["num_dia_inteiro"]) == (64, 80)
        assert d["horario_de_envio"].startswith("07:30 às 20:00, sem o almoço (12:00 às 13:30)")
        assert len(d["proximos_dias_de_envio"]) == agente_ferramentas.DIAS_DE_VAGAS - 1
        assert d["proximos_dias_de_envio"][0]["whatsapp"] == {"livres": 59, "cabem": 64, "ja_marcados": 5}

        # dia por dia, o mesmo que a pessoa vê na Nova campanha
        for canal, quadro in (("whatsapp", vagas.para_tela(cena.db, cena.pessoa)),
                              ("email", vagas_email.para_tela(cena.db, cena.pessoa))):
            do_quadro = [(x["livres"], x["cabem"], x["marcados"]) for x in quadro["dias"]]
            do_balao = [tuple(x[canal][c] for c in ("livres", "cabem", "ja_marcados")) for x in d["proximos_dias_de_envio"][:4]]
            assert do_quadro == [tuple(d[canal]["hoje"][c] for c in ("livres", "cabem", "ja_marcados"))] + do_balao


def test_a_opcao_pronta_responde_em_portugues_simples(cliente, monkeypatch):
    with _marca(monkeypatch) as cena:
        _toques(cena, 1, "whatsapp", cena.dia)
        _sairam(cena, 1, "email")
        texto = _pronta(cena)
        assert texto.startswith(
            "**Hoje ainda cabem 36 WhatsApps e 79 e-mails.**\n"
            "- **WhatsApp de Vaga:** 36 vagas livres de 37, a partir das 13:30 (1 já está marcada). Nenhum saiu hoje.\n"
            "- **E-mail (da marca toda):** 79 vagas livres de 79, a partir das 13:30. 1 já saiu hoje.\n\n"
            "**Vagas livres nos próximos dias de envio:**\n- ")
        dias = re.findall(r"^- (?:amanhã, )?(\w{3} \d\d/\d\d): 64 WhatsApps e 80 e-mails$", texto, re.M)
        assert len(dias) == 4 and not {d[:3] for d in dias} & {"sáb", "dom"}
        assert texto.endswith("A vaga de hoje que passa sem uso não volta. O quadro completo fica na [Nova campanha]"
                              "(/campanhas/nova), no passo \"Quantas empresas?\".")


def test_uma_vaga_so_vem_no_singular(cliente, monkeypatch):
    with _marca(monkeypatch, conta="", numero="Principal") as cena:
        _toques(cena, 36, "whatsapp", cena.dia)
        texto = _pronta(cena)
        assert texto.startswith("**Hoje ainda cabe 1 WhatsApp.**\n- **WhatsApp (Principal):** 1 vaga livre de 37, a partir das "
                                "13:30 (36 já estão marcadas).")


# ---------------------------------------------------------------- por que não cabe mais nada
def _sabado() -> date:
    return date.today() + timedelta(days=(5 - date.today().weekday()) % 7 + 7)


@pytest.mark.parametrize("hora,dia,motivo", [
    ("19:50", None, "não cabe mais nada no horário de envio (07:30 às 20:00)"),
    ("23:10", None, "não cabe mais nada no horário de envio (07:30 às 20:00)"),
    ("10:00", _sabado(), "o envio automático é de segunda a sexta")])
def test_sem_vaga_hoje_a_resposta_diz_por_que(cliente, monkeypatch, hora, dia, motivo):
    monkeypatch.setattr(feriados, "da_pessoa", lambda db, pessoa, anos=None: {})  # o sábado pode cair num feriado
    with _marca(monkeypatch, hora=hora, dia=dia) as cena:
        d = cena.consultas.vagas_de_envio()
        for canal in ("whatsapp", "email"):
            assert d[canal]["hoje"] == {"livres": 0, "cabem": 0, "ja_marcados": 0, "ja_sairam": 0, "por_que": motivo}
        texto = _pronta(cena)
        assert texto.startswith(f"**Hoje não cabe mais nenhum envio automático.**\n- **WhatsApp de Vaga:** nenhuma vaga hoje: "
                                f"{motivo}. Nenhum saiu hoje.")
        assert "não volta" not in texto and "64 WhatsApps e 80 e-mails" in texto  # e quando cabe de novo


def test_no_feriado_a_resposta_diz_qual(cliente, monkeypatch):
    dia = date.today() + timedelta(days=3)
    monkeypatch.setattr(feriados, "da_pessoa", lambda db, pessoa, anos=None: {dia: "Padroeira da cidade"})
    with _marca(monkeypatch, dia=dia) as cena:
        for canal in ("whatsapp", "email"):
            hoje = cena.consultas.vagas_de_envio()[canal]["hoje"]
            assert hoje["livres"] == 0 and hoje["por_que"] == "é feriado (Padroeira da cidade)"


def test_dia_lotado_e_limite_do_dia_usado(cliente, monkeypatch):
    with _marca(monkeypatch, limite_diario_email="3") as cena:
        _toques(cena, 40, "whatsapp", cena.dia)
        _sairam(cena, 3, "email")
        d = cena.consultas.vagas_de_envio()
        assert d["whatsapp"]["hoje"]["por_que"] == "o que ainda cabia já está marcado"
        assert d["email"]["hoje"]["por_que"] == "os 3 e-mails por dia da marca já saíram"


# ---------------------------------------------------------------- o que segura o envio fora do quadro
def test_sem_numero_e_sem_conta_nao_ha_vaga_a_contar(cliente, monkeypatch):
    with _marca(monkeypatch, numero="", conta="") as cena:
        d = cena.consultas.vagas_de_envio()
        assert set(d["whatsapp"]) == set(d["email"]) == {"falta"} and "proximos_dias_de_envio" not in d
        texto = _pronta(cena)
        assert texto.startswith("**Os seus envios ainda não têm por onde sair:**\n- **WhatsApp:** Falta um número de WhatsApp "
                                "conectado, e sem ele os seus WhatsApps esperam.")
        assert "\n- **E-mail:** Falta uma conta de e-mail ativa" in texto and "vagas livres" not in texto.lower()


@pytest.mark.parametrize("regras,estado,trecho", [
    ({}, {"conectado": False}, "Este número está desconectado"),
    ({}, {"conectado": True, "tipo": "teste"}, "modo teste"),
    ({"limite_frios_whatsapp": "15"}, None, "No máximo 15 por dia podem ir para quem ainda não conversou com a marca"),
    ({"enviar_whatsapp_automatico": "0"}, None, "O envio automático de WhatsApp está desligado")])
def test_avisa_quando_o_whatsapp_nao_sai_mesmo_com_vaga(cliente, monkeypatch, regras, estado, trecho):
    with _marca(monkeypatch, estado=estado, **regras) as cena:
        d = cena.consultas.vagas_de_envio()
        assert d["whatsapp"]["hoje"]["livres"] == 37  # o número é o do quadro; o aviso vai junto
        assert len(d["whatsapp"]["avisos"]) == 1 and trecho in d["whatsapp"]["avisos"][0]
        assert trecho in _pronta(cena) and "avisos" not in d["email"]


# ---------------------------------------------------------------- o limite por dia do número, que o quadro não conta
def test_perto_do_limite_do_numero_so_cabe_o_que_falta_dele(cliente, monkeypatch):
    """O limite por dia é maior que o ritmo, mas o número já mandou quase tudo (envios pelo clique contam)."""
    with _marca(monkeypatch) as cena:
        _sairam(cena, 90, "whatsapp")
        _toques(cena, 4, "whatsapp", cena.dia)
        zap = cena.consultas.vagas_de_envio()["whatsapp"]
        assert zap["hoje"] == {"livres": 6, "cabem": 10, "ja_marcados": 4, "a_partir_das": "13:30", "ja_sairam": 90}
        assert (zap["limite_por_dia"], zap["num_dia_inteiro"]) == (100, 64)
        assert _pronta(cena).startswith(
            "**Hoje ainda cabem 6 WhatsApps e 80 e-mails.**\n"
            "- **WhatsApp de Vaga:** 6 vagas livres de 10, a partir das 13:30 (4 já estão marcadas). 90 já saíram hoje. O limite "
            "de 100 WhatsApps por dia deste número já está descontado aqui; o quadro da tela conta só o ritmo e pode mostrar "
            "mais.\n")
        # o quadro da tela continua contando só o ritmo
        assert next(d for d in vagas.para_tela(cena.db, cena.pessoa)["dias"] if d["hoje"])["livres"] == 33


@pytest.mark.parametrize("sairam", [40, 45])
def test_com_o_limite_do_numero_usado_nao_cabe_mais_whatsapp(cliente, monkeypatch, sairam):
    with _marca(monkeypatch, limite_diario_whatsapp="40") as cena:
        _sairam(cena, sairam, "whatsapp")
        assert "já mandou 40 mensagens hoje" in mensagens.limite_do_numero(cena.db, cena.conexao)  # a fila recusa
        d = cena.consultas.vagas_de_envio()
        assert d["whatsapp"]["hoje"] == {"livres": 0, "cabem": 0, "ja_marcados": 0, "ja_sairam": sairam,
                                         "por_que": "este número já mandou os 40 WhatsApps do dia"}
        # e nenhum dia passa do limite
        assert d["whatsapp"]["num_dia_inteiro"] == 40
        assert {dia["whatsapp"]["cabem"] for dia in d["proximos_dias_de_envio"]} == {40}
        texto = _pronta(cena)
        assert texto.startswith("**Hoje ainda cabem 80 e-mails.**\n- **WhatsApp de Vaga:** nenhuma vaga hoje: este número já "
                                f"mandou os 40 WhatsApps do dia. {sairam} já saíram hoje.")
        assert "40 WhatsApps e 80 e-mails" in texto


def test_numero_sem_limite_por_dia_segue_o_ritmo(cliente, monkeypatch):
    with _marca(monkeypatch, limite_diario_whatsapp="0") as cena:
        _sairam(cena, 120, "whatsapp")
        zap = cena.consultas.vagas_de_envio()["whatsapp"]
        assert zap["hoje"]["livres"] == 37 and not {"avisos", "limite_por_dia"} & set(zap)


def test_a_ia_recebe_o_limite_de_cada_campanha(cliente, monkeypatch):
    """A pergunta "quantas empresas cabem numa campanha?" usa esta consulta, e uma campanha não usa todas as vagas do dia."""
    with _marca(monkeypatch, limite_diario_campanha="60") as cena:
        assert "no máximo 60 mensagens por dia" in cena.consultas.vagas_de_envio()["limite_por_campanha"]
        gravar_config(cena.db, "limite_diario_campanha", "0")
        assert "limite_por_campanha" not in cena.consultas.vagas_de_envio()


def test_email_proprio_pausado_diz_o_que_fazer(cliente, monkeypatch):
    """Quem tem e-mail próprio só envia por ele: cadastrar ou pedir outra conta não resolveria."""
    with _marca(monkeypatch) as cena:
        cena.db.query(ContaEmail).filter(ContaEmail.dono_id == cena.pessoa.id).one().ativa = False
        cena.db.flush()
        falta = cena.consultas.vagas_de_envio()["email"]["falta"]
        assert falta.startswith("O seu e-mail está pausado em [Contas de e-mail](/email)") and "compartilhada" not in falta
        texto = _pronta(cena)
        assert texto.startswith("**Hoje ainda cabem 37 WhatsApps.**") and "- **E-mail:** O seu e-mail está pausado" in texto


def test_sem_noticia_do_whatsapp_a_resposta_avisa(cliente, monkeypatch):
    with _marca(monkeypatch) as cena:
        monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"disponivel": False, "erro": "parado"})
        assert "não está respondendo agora" in cena.consultas.vagas_de_envio()["whatsapp"]["avisos"][0]


# ---------------------------------------------------------------- quem vê e o que não sai
def test_o_endereco_da_conta_e_o_telefone_nao_saem(cliente, monkeypatch):
    with _marca(monkeypatch, numero="Vendas (81) 98877-1234") as cena:
        pronta = _pronta(cena)
        texto, erro = agente_ferramentas.executar(cena.consultas, "get_slots", {})
        assert not erro and json.loads(texto)["email"]["hoje"]["livres"] == 80
        for resposta in (texto, pronta):
            assert "@" not in resposta and "98877" not in resposta and "Vendas" in resposta


def test_so_quem_cria_campanha_ve_as_vagas(cliente, monkeypatch):
    with _marca(monkeypatch) as cena:
        def com(*permissoes):
            cena.pessoa.__dict__["_permissoes"] = {p: autorizacao.TUDO for p in permissoes}
            return [a["codigo"] for a in agente_atalhos.para_mostrar(cena.pessoa, "/", [])]

        assert "vagas" in com("campanhas.criar") and "/campanhas/nova" in cena.consultas.vagas_de_envio()["onde_ver"]
        assert "vagas" in com("campanhas.configurar") and "/empresas-novas" in cena.consultas.vagas_de_envio()["onde_ver"]
        assert "vagas" not in com("campanhas.ver", "fila.ver")
        with pytest.raises(agente_ferramentas.ErroDaConsulta):
            cena.consultas.vagas_de_envio()


def test_o_admin_master_ve_o_que_falta_naquela_marca(cliente, monkeypatch):
    """O número e a conta dele são da MS: dentro de outra marca não servem, e as vagas são as de quem for dono da campanha."""
    with _marca(monkeypatch, nome="Grupo Vagas") as cena:
        master = cena.db.query(Usuario).filter(Usuario.master.is_(True)).first()
        isolamento.ligar(cena.db, master, cena.ar)
        d = agente_ferramentas.Consultas(cena.db, master, cena.ar).vagas_de_envio()
        assert "Grupo Vagas" in d["whatsapp"]["falta"] and "Grupo Vagas" in d["email"]["falta"]
        assert "Lá você escolhe de quem é a campanha" in d["onde_ver"]


def test_o_admin_master_dentro_da_marca_segue_os_feriados_dela(cliente, monkeypatch):
    """Com um número dele na marca, ele vê as vagas; o dia parado é o do lugar da marca, e não o da cidade dele."""
    with _marca(monkeypatch, nome="Grupo Vagas") as cena:
        master = cena.db.query(Usuario).filter(Usuario.master.is_(True)).first()
        cena.db.add(ConexaoWhatsApp(id="vagas-do-master", nome="Número do master", dono_id=master.id, tenant_id=cena.ar))
        lugar = cena.db.get(MarcaAR, cena.ar) or MarcaAR(tenant_id=cena.ar)
        lugar.uf, lugar.cidade = "PE", "Recife"
        cena.db.add(lugar)
        cena.db.flush()
        marca.esquecer(cena.ar)
        isolamento.ligar(cena.db, master, cena.ar)

        def do_master() -> dict:
            return agente_ferramentas.Consultas(cena.db, master, cena.ar).vagas_de_envio()["whatsapp"]["hoje"]

        monkeypatch.setattr(feriados, "da_pessoa", lambda db, pessoa, anos=None: {cena.dia: "Feriado da cidade dele"})
        assert do_master()["livres"] == 37
        feriados.gravar_locais(cena.db, {"PE": f"{cena.dia:%d/%m/%Y} Dia do estado da marca"})
        assert do_master() == {"livres": 0, "cabem": 0, "ja_marcados": 0, "ja_sairam": 0,
                               "por_que": "é feriado (Dia do estado da marca)"}
        marca.esquecer(cena.ar)


def test_empresas_novas_assinadas_por_outra_pessoa(cliente, monkeypatch):
    """O quadro do "Buscar agora" conta as vagas de quem assina, que podem ser de outro número: o balão diz de quem são."""
    with _marca(monkeypatch) as cena:
        vera = Usuario(nome="Vera Assina", email="vera@vagas-agente.teste", perfil="gestor", senha_hash="x", tenant_id=cena.ar)
        cena.db.add(vera)
        cena.db.flush()

        def onde(assina, *permissoes) -> str:
            cena.pessoa.__dict__["_permissoes"] = {p: autorizacao.TUDO for p in permissoes}
            gravar_config(cena.db, "novas_dono_id", str(assina.id) if assina else "")
            return cena.consultas.vagas_de_envio()["onde_ver"]

        da_vera = ("As campanhas de Empresas novas saem pelo WhatsApp de quem assina (Vera Assina): as vagas delas estão em "
                   "[Empresas novas](/empresas-novas), em \"Buscar agora\".")
        nova = "O quadro completo fica na [Nova campanha](/campanhas/nova), no passo \"Quantas empresas?\"."
        assert onde(vera, "campanhas.criar", "campanhas.configurar") == f"{nova} {da_vera}"
        assert onde(vera, "campanhas.configurar") == da_vera
        assert onde(vera, "campanhas.criar") == nova  # quem não abre Empresas novas não precisa saber
        for assina in (cena.pessoa, None):
            assert onde(assina, "campanhas.criar", "campanhas.configurar") == nova
            assert onde(assina, "campanhas.configurar").startswith("O quadro completo fica em [Empresas novas]")


def test_a_opcao_aparece_com_as_perguntas_da_marca(cliente, monkeypatch):
    """Cabem 6 opções de cada vez, e as 2 que a marca pode escrever vêm antes das gerais."""
    with _marca(monkeypatch) as cena:
        monkeypatch.setattr(agente_atalhos.agente_ia, "disponivel", lambda: True)
        cena.pessoa.__dict__["_permissoes"] = {p: autorizacao.TUDO for p in (
            "leads.ver", "oportunidades.ver", "campanhas.ver", "campanhas.criar", "renovacao.ver")}
        opcoes = agente_atalhos.para_mostrar(cena.pessoa, "/", ["Uma pergunta da marca", "Outra pergunta da marca"])
        assert len(opcoes) == 6 and opcoes[-1]["codigo"] == "vagas"


# ---------------------------------------------------------------- a fila da equipe, inteira
def test_a_fila_conta_todos_os_envios(cliente, monkeypatch):
    """O balão dizia só os 600 primeiros, e a fila da equipe era maior."""
    with _marca(monkeypatch) as cena:
        hoje = date.today()
        _toques(cena, 640, "email", hoje - timedelta(days=4), "09:00")
        _toques(cena, 30, "whatsapp", hoje + timedelta(days=1), "10:00")
        _toques(cena, 25, "email", hoje + timedelta(days=5), "11:00")
        remarcado = _toques(cena, 1, "whatsapp", hoje + timedelta(days=20), "08:00",
                            atrasado_desde=datetime.combine(hoje - timedelta(days=9), time(9, 0)))[0]
        fila = cena.consultas.fila(equipe=True)
        assert "aviso" not in fila
        assert (fila["atrasados"], fila["para_hoje"], fila["para_amanha"], fila["nos_dias_seguintes"]) == (641, 0, 30, 25)
        # os primeiros da lista continuam os mesmos: o remarcado pelo sistema e os mais atrasados
        assert len(fila["lista"]) == agente_ferramentas.LISTA
        assert fila["lista"][0]["empresa"] == remarcado.lead.empresa and "atrasado_desde" in fila["lista"][0]
        assert all("email" in i["empresa"] for i in fila["lista"][1:])
        assert len(cena.consultas.leads) == agente_ferramentas.LISTA
