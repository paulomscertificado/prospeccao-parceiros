"""Os números da Minha fila e da tela Envios contam tudo (24/12/2026). Antes a conta vinha depois de um corte: os 600
primeiros envios da fila, as 300 mensagens mais novas dos 7 dias e as 3.000 dos 90 dias. A lista na tela continua curta;
os números, os filtros e a busca valem para a fila inteira, e a tela avisa se ela passar da trava."""

import re
from collections import Counter
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, event, func, insert, or_, select, update

from app import banco
from app.banco import agora, sessao
from app.modelos import Campanha, Lead, LogAuditoria, Mensagem, Tarefa, Tenant, Usuario
from app.rotas import fila
from app.seguranca import resumir_senha
from conftest import SENHA
from test_isolamento import _entrar

TELAS = ("/fila", "/envios?aba=proximos")
ATRASADOS, AMANHA, DEPOIS = 300, 250, 200
FILA = ATRASADOS + AMANHA + DEPOIS  # mais que os 600 de antes


def _filtros(html: str) -> dict[str, int]:
    """Quantos cada botão de filtro diz que há."""
    return {nome.strip(): int(n) for nome, n in re.findall(r'>([^<>]+)<span class="n">(\d+)</span>', html)}


def _alto(html: str) -> dict[str, int]:
    """Os números do alto da tela."""
    return {nome: int(n) for nome, n in re.findall(r'rotulo">([^<]+)</div><div class="valor"[^>]*>(\d+)</div>', html)}


def _abas(html: str) -> dict[str, int]:
    """O número ao lado do nome de cada aba (sem o desenho)."""
    return {nome.split(" ", 1)[1].strip(): int(n)
            for nome, n in re.findall(r'>([^<>]+)<span class="selo[^"]*">(\d+)</span></a>', html)}


def _atalhos(html: str) -> dict[str, str]:
    """Para onde vai cada número do alto da tela."""
    return {nome: href.replace("&amp;", "&") for href, nome in re.findall(
        r'<a class="kpi[^"]*" href="([^"]+)"[^>]*>\s*<div class="rotulo">([^<]+)</div>', html)}


def _dias(html: str) -> list[int]:
    """O número no título de cada dia da lista."""
    return [int(n) for n in re.findall(r'<h3 class="dia-fila[^>]*>.*?<span class="selo[^"]*">(\d+)</span></h3>', html, re.S)]


@pytest.fixture(scope="module")
def grande(cliente):
    """Uma pessoa da MS com 750 envios esperando, 354 mensagens nos últimos 7 dias (as que não saíram e as que esperam na
    fila do WhatsApp são as mais antigas) e mais 3.042 até 90 dias atrás, 6 respostas por e-mail e 60 disparos no
    registro. E uma administradora do Grupo Certy."""
    hoje, momento = date.today(), agora()
    with sessao() as db:
        ar = dict(db.execute(select(Tenant.slug, Tenant.id)).all())
        ms, certy = ar["ms"], ar["grupo-certy"]
        dona, outra = (Usuario(nome=nome, email=email, perfil=perfil, senha_hash=resumir_senha(SENHA), tenant_id=marca)
                       for nome, email, perfil, marca in (
                           ("Dona Fila Grande", "dona.fila.grande@exemplo.com.br", "vendedor", ms),
                           ("Admin Da Outra Marca", "certy.fila.grande@exemplo.com.br", "admin", certy)))
        db.add_all([dona, outra])
        db.flush()
        camp = Campanha(nome="Fila Grande Inteira", categorias="contabil", cidade="Recife", estado="PE", status="ativa",
                        aprovado_em=momento, usuario_id=dona.id, tipo="parceiros", tenant_id=ms)
        db.add(camp)
        db.flush()
        primeiro = (db.execute(select(func.max(Lead.id))).scalar() or 0) + 1
        ids = range(primeiro, primeiro + FILA)
        db.execute(insert(Lead), [dict(id=i, tenant_id=ms, vendedor_id=dona.id, status="Contatado", cidade="Recife",
                                       estado="PE", whatsapp="(81) 98888-0101", email=f"fila{i}@exemplo.com.br",
                                       empresa="Última Da Fila Ltda" if i == ids[-1] else f"Fila Grande {i} Ltda")
                                  for i in ids])

        def toque(lead, canal, dias, hora):
            return dict(lead_id=lead, tenant_id=ms, campanha_id=camp.id, canal=canal, tipo="prospeccao",
                        status="pendente", data=hoje + timedelta(days=dias), hora=hora, acao=canal, mensagem="Oi")

        db.execute(insert(Tarefa),
                   [toque(i, "whatsapp", -3, "10:00") for i in ids[:ATRASADOS]]
                   + [toque(i, "email", 1, "10:00") for i in ids[ATRASADOS:-DEPOIS]]
                   + [toque(i, "email", 5, "17:59") for i in ids[-DEPOIS:]])

        def mensagens(quantas, status, dias, canal="email"):
            return [dict(tenant_id=ms, usuario_id=dona.id, lead_id=ids[n % FILA], campanha_id=camp.id, canal=canal,
                         status=status, direcao="saida", modo="api", corpo="Olá", angulo="apresentacao",
                         criado_em=momento - timedelta(days=dias, seconds=n)) for n in range(quantas)]

        db.execute(insert(Mensagem),
                   mensagens(330, "enviada", 2) + mensagens(20, "falhou", 5) + mensagens(4, "na_fila", 5, "whatsapp")
                   + mensagens(2, "na_fila", 9, "whatsapp") + mensagens(3000, "entregue", 20) + mensagens(40, "falhou", 80)
                   + [{**m, "lead_id": ids[-1], "direcao": "entrada"} for m in mensagens(6, "recebida", 3)])
        db.execute(insert(LogAuditoria), [dict(
            tenant_id=ms, usuario_id=dona.id, usuario_nome=dona.nome, acao="disparou_campanha_whatsapp",
            entidade="campanha", entidade_id=camp.id, detalhes="1 envio manual",
            criado_em=momento - timedelta(days=1, seconds=n)) for n in range(60)])
        dados = SimpleNamespace(ms=ms, certy=certy, campanha=camp.id, dona=dona.email, do_certy=outra.email)
        pessoas = [dona.id, outra.id]
    yield dados
    with sessao() as db:  # nada daqui fica nas filas, nos limites nem nas telas dos outros testes
        db.execute(delete(LogAuditoria).where(LogAuditoria.usuario_id.in_(pessoas)))
        db.execute(delete(Mensagem).where(Mensagem.campanha_id == dados.campanha))
        db.execute(delete(Tarefa).where(Tarefa.campanha_id == dados.campanha))
        db.execute(update(Campanha).where(Campanha.id == dados.campanha).values(status="cancelada"))
        db.execute(delete(Lead).where(Lead.id.in_(ids)))
        db.execute(update(Usuario).where(Usuario.id.in_(pessoas)).values(ativo=False))


@pytest.mark.parametrize("tela", TELAS)
def test_os_filtros_contam_a_fila_inteira(grande, tela):
    dona = _entrar(grande.dona)
    e = "&" if "?" in tela else "?"
    pagina = dona.get(tela).text
    filtros = _filtros(pagina)
    assert {k: filtros[k] for k in ("Todos", "Atrasados", "Hoje", "Amanhã", "Próximos dias")} == {
        "Todos": FILA, "Atrasados": ATRASADOS, "Hoje": 0, "Amanhã": AMANHA, "Próximos dias": DEPOIS}
    assert filtros["Aguardando seu clique"] == ATRASADOS and filtros["Programado"] == AMANHA + DEPOIS
    assert _abas(pagina)["Próximos envios"] == FILA
    assert f"Aparecem os {fila.LIMITE_MOSTRAR} primeiros de {FILA}:" in pagina  # a lista continua curta
    assert pagina.count('class="linha-fila linha-prox"') == fila.LIMITE_MOSTRAR
    # o título do dia conta o dia inteiro, não só os que aparecem; o dia que não aparece na lista não tem título
    assert _dias(pagina) == [ATRASADOS] and _dias(dona.get(f"{tela}{e}canal=email").text) == [AMANHA]
    # o último da fila aparece na busca e no filtro do dia dele
    ultimo = dona.get(f"{tela}{e}busca=ultima da fila").text
    assert "Última Da Fila Ltda" in ultimo and _filtros(ultimo)["Todos"] == 1
    assert "passou de" not in pagina  # nada ficou de fora: sem aviso


def test_o_alto_e_os_quadros_da_minha_fila_contam_tudo(grande):
    pagina = _entrar(grande.dona).get("/fila").text
    alto = _alto(pagina)
    assert (alto["Para sair hoje"], alto["Atrasados"]) == (0, ATRASADOS)
    assert (alto["Na fila do WhatsApp"], alto["Enviadas hoje"], alto["Não saíram"]) == (4, 0, 20)
    assert f">Fila Grande Inteira ({FILA})</option>" in pagina  # no filtro de campanha
    # "Quantos saem por hora": cada envio está num dia ou em "Sem hora para sair"
    por_dia = [int(n) for n in re.findall(r"✉️ <b>(\d+)</b> e-mail", pagina)]
    sem_hora = re.search(r"Sem hora para sair: <b>(\d+)</b> WhatsApp\s+e <b>(\d+)</b> e-mail", pagina)
    assert int(sem_hora.group(1)) == ATRASADOS and sum(por_dia) + int(sem_hora.group(2)) == AMANHA + DEPOIS


def test_o_historico_conta_todos_e_acha_o_que_nao_saiu(grande):
    """O número "Não saíram" abre a lista só deles: no meio dos 300 mais novos, os mais antigos não apareciam."""
    dona = _entrar(grande.dona)
    pagina = dona.get("/fila?aba=historico").text
    assert _abas(pagina) == {"Próximos envios": FILA, "Na fila do WhatsApp": 4, "Histórico (7 dias)": 350}
    assert _filtros(pagina) == {"Enviada": 330, "Não saiu": 20}
    assert "Aparecem os 300 mais novos de 350" in pagina and pagina.count(">Enviada</span>") == 300
    atalho = re.search(r'href="(/fila\?[^"]+)" title="Ver o que não saiu"', pagina).group(1).replace("&amp;", "&")
    nao_sairam = dona.get(atalho).text
    assert nao_sairam.count('<span class="selo selo-erro">Não saiu</span>') == 20 and ">Enviada</span>" not in nao_sairam
    assert _filtros(nao_sairam) == {"Enviada": 330, "Não saiu": 20} and "mais novos de" not in nao_sairam
    # a aba conta todos e abre todos, também quando o filtro de situação está ligado
    for endereco in (atalho, atalho.replace("aba=historico&", "")):
        da_aba = re.search(r'href="([^"]+)">📋 Histórico', dona.get(endereco).text).group(1).replace("&amp;", "&")
        assert "Aparecem os 300 mais novos de 350" in dona.get(da_aba).text
    fila_do_whatsapp = dona.get("/fila?aba=fila").text
    assert fila_do_whatsapp.count('<div class="linha-fila"><div class="quando">') == 4
    assert fila_do_whatsapp.count("últimos 7 dias") == 3  # o quadro do alto, o título da aba e o "Não saíram"


def test_o_registro_diz_quando_mostra_so_os_mais_novos(grande):
    pagina = _entrar(grande.dona).get("/fila?aba=registro").text
    assert pagina.count("💬 Disparou a campanha pelo WhatsApp") == 50 and "Aparecem os 50 mais novos de 60." in pagina


def test_envios_conta_os_90_dias_inteiros(grande):
    dona = _entrar(grande.dona)
    pagina = dona.get("/envios?periodo=90d").text
    filtros = _filtros(pagina)
    assert (filtros["7 dias"], filtros["30 dias"], filtros["90 dias"]) == (354, 3356, 3396)
    assert {k: filtros[k] for k in ("Enviada", "Entregue", "Na fila", "Não saiu", "Respostas recebidas")} == {
        "Enviada": 330, "Entregue": 3000, "Na fila": 6, "Não saiu": 60, "Respostas recebidas": 6}
    alto = _alto(pagina)
    assert (alto["Na fila"], alto["Não saíram"], alto["Respostas"]) == (6, 60, 6)
    assert "Mostrando os 300 mais novos de 3396." in pagina and pagina.count('<div class="envio">') == 300
    with sessao() as db:  # os 330 mais novos são do mesmo dia (ou de dois, perto da meia-noite)
        por_dia = Counter(quando.date() for quando in db.execute(select(Mensagem.criado_em).where(
            Mensagem.campanha_id == grande.campanha, Mensagem.status == "enviada")).scalars())
    titulos = _dias(pagina)
    assert titulos and titulos == [por_dia[d] for d in sorted(por_dia, reverse=True)][:len(titulos)]
    # os mais antigos aparecem com o nome da empresa, o texto e a campanha
    nao_sairam = dona.get("/envios?periodo=90d&status=falhou").text
    assert nao_sairam.count('<span class="selo selo-erro">Não saiu</span>') == 60
    assert nao_sairam.count('<div class="corpo">Olá</div>') == 60 and "Contato fora dos leads" not in nao_sairam
    assert "Fila Grande Inteira" in nao_sairam
    ultima = dona.get("/envios?periodo=90d&busca=ultima da fila").text  # sem acento
    assert _filtros(ultima)["90 dias"] == 3000 // FILA and "Última Da Fila Ltda" in ultima


@pytest.mark.parametrize("filtro, nao_sairam", [
    ("", 20), ("?periodo=hoje", 0), ("?periodo=90d&canal=whatsapp", 60), ("?periodo=90d&busca=ultima da fila", 60),
    ("?periodo=90d&campanha=999999&status=entregue", 60)])
def test_o_numero_do_alto_de_envios_abre_a_mesma_quantidade(grande, filtro, nao_sairam):
    """Os números do alto não seguem a campanha, o canal nem a busca, e "Na fila" conta os 90 dias: o clique também."""
    dona = _entrar(grande.dona)
    pagina = dona.get(f"/envios{filtro}").text
    alto, atalhos = _alto(pagina), _atalhos(pagina)
    assert (alto["Na fila"], alto["Não saíram"], alto["Respostas"]) == (6, nao_sairam, 6 if nao_sairam else 0)
    for nome in ("Na fila", "Não saíram", "Respostas"):
        assert _abas(dona.get(atalhos[nome]).text)["Enviados"] == alto[nome], nome


def test_o_filtro_de_envios_tem_todas_as_campanhas_e_a_que_esta_aberta(grande):
    """As mais novas não escondem as antigas, e a arquivada aparece quando é a escolhida: antes a tela contava só ela com
    "Todas as campanhas" escrito no filtro."""
    dona = _entrar(grande.dona)
    opcao = f'<option value="{grande.campanha}" '
    with sessao() as db:
        minha = db.get(Campanha, grande.campanha)
        db.add_all([Campanha(nome=f"Mais nova {n}", categorias="contabil", cidade="Recife", estado="PE", status="cancelada",
                             usuario_id=minha.usuario_id, tipo="parceiros", tenant_id=grande.ms,
                             criado_em=minha.criado_em + timedelta(minutes=n + 1)) for n in range(101)])
    try:
        assert opcao in dona.get("/envios").text
        with sessao() as db:
            db.get(Campanha, grande.campanha).arquivada = True
        assert opcao not in dona.get("/envios").text  # arquivada: fora do filtro
        assert opcao + "selected>Fila Grande Inteira</option>" in dona.get(f"/envios?campanha={grande.campanha}").text
        # a de outra marca, ou de outra pessoa, continua sem aparecer
        assert "Fila Grande Inteira" not in _entrar(grande.do_certy).get(f"/envios?campanha={grande.campanha}").text
    finally:
        with sessao() as db:
            db.get(Campanha, grande.campanha).arquivada = False
            db.execute(delete(Campanha).where(Campanha.tenant_id == grande.ms, Campanha.nome.like("Mais nova %")))


@pytest.mark.parametrize("tela", TELAS)
def test_a_tela_avisa_quando_a_fila_passa_da_trava(grande, monkeypatch, tela):
    dona = _entrar(grande.dona)
    monkeypatch.setattr(fila, "LIMITE_PENDENTES", FILA)
    assert "passou de" not in dona.get(tela).text  # coube certinho
    monkeypatch.setattr(fila, "LIMITE_PENDENTES", FILA - 1)
    pagina = dona.get(tela).text
    aviso = re.search(r'<div class="aviso aviso-alerta">(<b>A fila passou de.*?)</div>', pagina, re.S).group(1)
    assert f"A fila passou de {FILA - 1} envios:" in aviso and "\n" not in aviso  # a caixa de aviso respeita as quebras
    assert _filtros(pagina)["Todos"] == FILA - 1 and _filtros(pagina)["Atrasados"] == ATRASADOS  # os atrasados primeiro


@pytest.mark.parametrize("tela", TELAS)
def test_a_fila_grande_nao_faz_uma_consulta_por_envio(grande, monkeypatch, tela):
    dona, consultas = _entrar(grande.dona), []

    def anotar(_conexao, _cursor, comando, *_resto):
        consultas.append(comando)

    def quantas() -> int:
        consultas.clear()
        assert dona.get(tela).status_code == 200
        return len(consultas)

    event.listen(banco.motor_das_telas, "before_cursor_execute", anotar)
    try:
        inteira = quantas()
        monkeypatch.setattr(fila, "LIMITE_PENDENTES", ATRASADOS + 10)  # com WhatsApp e e-mail, mas menos da metade
        pequena = quantas()
    finally:
        event.remove(banco.motor_das_telas, "before_cursor_execute", anotar)
    assert pequena <= inteira <= pequena + 1  # as empresas vêm em lotes de 500


def test_a_conta_e_so_da_marca_de_quem_olha(grande):
    quem = _entrar(grande.do_certy)
    with sessao() as db:
        esperando = db.execute(select(func.count()).select_from(Tarefa).join(Campanha, Tarefa.campanha_id == Campanha.id).where(
            Tarefa.tenant_id == grande.certy, Tarefa.status == "pendente", Campanha.status == "ativa",
            Tarefa.canal.in_(["email", "whatsapp"]),
            or_(Tarefa.data <= date.today() + timedelta(days=7), Tarefa.atrasado_desde.is_not(None)))).scalar()
        sairam = db.execute(select(func.count()).select_from(Mensagem).where(
            Mensagem.tenant_id == grande.certy, Mensagem.status == "falhou", Mensagem.canal.in_(["email", "whatsapp"]),
            Mensagem.criado_em >= agora() - timedelta(days=90))).scalar()
        registros = db.execute(select(func.count()).select_from(LogAuditoria).where(
            LogAuditoria.tenant_id == grande.certy, LogAuditoria.criado_em >= agora() - timedelta(days=30),
            or_(LogAuditoria.acao.like("disparou_campanha%"), LogAuditoria.acao == "testou_campanha"))).scalar()
    for tela in ("/fila?de=todos", "/envios?aba=proximos"):
        pagina = quem.get(tela).text
        assert _filtros(pagina)["Todos"] == esperando and "Fila Grande" not in pagina
    assert _alto(quem.get("/envios?periodo=90d").text)["Não saíram"] == sairam
    assert "Fila Grande" not in quem.get("/fila?de=todos&aba=historico").text
    registro = quem.get("/fila?de=todos&aba=registro").text
    assert "Fila Grande" not in registro and ("mais novos de" in registro) == (registros > 50)
