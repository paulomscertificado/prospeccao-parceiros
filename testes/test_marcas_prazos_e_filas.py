"""O que é de cada marca também nas rotinas, nas filas e nos botões do Admin Master (pedido de 23/12/2026):

- o quadro 4 da Renovação muda só as campanhas em andamento da marca da tela, e um feriado novo, só os avisos dela;
- "Aplicar retenção agora" anonimiza só os leads da marca da tela, com o prazo dela;
- o fim da cadência e os alertas de vencimento contam os dias da marca do lead e do certificado;
- nas filas, a marca com muitos envios esperando, com a conta oficial com problema ou com um erro inesperado (também o
  de antes do envio, e no calendário da Renovação) não tira a vez das outras;
- a configuração aberta em outra marca não grava nesta, e a nota de cada lead usa os pesos da marca dele;
- o aviso atrasado da Renovação sai como a marca da campanha configurou, seja quem for que envie;
- a indicação do Portal e o vencimento sem vendedor vão para um administrador ativo da marca;
- os textos prontos dizem o nome da marca com a preposição certa ("do Grupo Certy"), e o do cliente fica como ele é ("MS
  Engenharia Ltda").

O Admin Master é o `cliente` do conftest; fora das marcas, ele conta como MS. De mentira, só a Meta e os servidores
de e-mail e de WhatsApp."""

import html
import inspect
import json
import re
import threading
import time
from collections import Counter
from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, event, func, insert, select, update

from app import (alertas, assertiva, autorizacao, banco, campanhas, conexoes, config, empresas_novas, feriados,
                 leads_servico, marca, mensagens, modelos_segmento, renovacao, rotinas, score, sdr, tons, vendas_servico,
                 visual, whatsapp_oficial)
from app.banco import (agora, config_da_ar, config_propria_da_ar, gravar_config, gravar_config_da_ar, ler_config,
                       sessao)
from app.integracoes import email_smtp, whatsapp_leads
from app.modelos import (AgendamentoOficial, ArteAviso, Campanha, Categoria, Certificado, Cliente, ComandoWhatsApp,
                         Configuracao, ConfiguracaoAR, ContaAssertiva, ContaWhatsAppOficial, Historico, Lead, LogAuditoria,
                         MarcaAR, Mensagem, ModeloWhatsAppOficial, Parceiro, Tarefa, Template, Tenant, Usuario)
from app.rotas import admin, master
from app.seguranca import criptografar, resumir_senha
from conftest import SENHA, csrf_de, ligar_modulos, no_horario_de_envio
from test_empresas_novas_por_marca import _Formulario
from test_isolamento import _entrar
from test_marcas_admin_master import _dentro
from test_renovacao import _linha, _planilha
from test_renovacao_por_marca import _aviso
from test_revisao_sdr_bx import _apagar_a_conta_da_parceira, _conta_da_parceira
from test_whatsapp_oficial_renovacao import NUMERO_ID, _conta, _meta, _Resposta

ONTEM = date.today() - timedelta(days=1)
# as de verdade: a fixture `filas` troca por outras de mentira
ENVIAR_PELA_META, DENTRO_DO_HORARIO, FORA_DO_HORARIO = (whatsapp_oficial.enviar_toque, mensagens.dentro_do_horario,
                                                        renovacao.fora_do_horario)


# ---------------------------------------------------------------- montagem
@pytest.fixture(scope="module")
def marcas(cliente):
    """MS e Grupo Certy, cada uma com uma administradora, uma vendedora e um escritório parceiro com acesso ao Portal. No
    fim, nada daqui fica nas filas nem nas telas dos outros testes (o banco é um só para a rodada inteira)."""
    empresas = {"ms": ("MS Certificação Digital", "ms"), "certy": ("Grupo Certy", "grupo-certy")}
    with sessao() as db:
        ar = dict(db.execute(select(Tenant.slug, Tenant.id)).all())
        gente = {}
        for sigla, (empresa, slug) in empresas.items():
            escritorio = Parceiro(escritorio=f"Escritório Prazos {sigla}", status="ATIVO", tenant_id=ar[slug])
            db.add(escritorio)
            db.flush()
            for papel, perfil in (("admin", "admin"), ("vendedora", "vendedor"), ("parceira", "parceiro")):
                u = Usuario(nome=f"{papel.title()} Prazos {sigla}", email=f"{papel}.{sigla}.prazos@exemplo.com.br",
                            perfil=perfil, empresa_nome=empresa, tenant_id=ar[slug], senha_hash=resumir_senha(SENHA),
                            parceiro_id=escritorio.id if perfil == "parceiro" else None)
                db.add(u)
                db.flush()
                gente[f"{sigla}_{papel}"] = SimpleNamespace(id=u.id, email=u.email, nome=u.nome)
            gente[f"{sigla}_escritorio"] = escritorio.id
        antes = {t: db.execute(select(func.max(t.id))).scalar() or 0 for t in (Campanha, Lead, Cliente)}
    yield SimpleNamespace(ms=ar["ms"], certy=ar["grupo-certy"], **gente)
    with sessao() as db:
        clientes = select(Cliente.id).where(Cliente.id > antes[Cliente])
        db.execute(update(Tarefa).where(Tarefa.cliente_id.in_(clientes)).values(status="cancelada"))
        db.execute(update(Campanha).where(Campanha.id > antes[Campanha]).values(status="cancelada"))
        db.execute(update(Lead).where(Lead.id > antes[Lead]).values(status="Perdido"))
        ids = [p.id for p in gente.values() if isinstance(p, SimpleNamespace)]
        db.execute(update(Usuario).where(Usuario.id.in_(ids)).values(ativo=False))


@pytest.fixture(autouse=True)
def _configuracoes_como_estavam(cliente):
    """As configurações da plataforma e das marcas voltam ao que eram antes de cada teste."""
    with sessao() as db:
        gerais = dict(db.execute(select(Configuracao.chave, Configuracao.valor)).all())
        das_marcas = {(ar, chave): valor for ar, chave, valor in db.execute(
            select(ConfiguracaoAR.tenant_id, ConfiguracaoAR.chave, ConfiguracaoAR.valor))}
    yield
    with sessao() as db:
        for item in db.execute(select(Configuracao)).scalars().all():
            if item.chave not in gerais:
                db.delete(item)
            elif item.valor != gerais[item.chave]:
                item.valor = gerais[item.chave]
        for item in db.execute(select(ConfiguracaoAR)).scalars().all():
            if (item.tenant_id, item.chave) not in das_marcas:
                db.delete(item)
            elif item.valor != das_marcas[item.tenant_id, item.chave]:
                item.valor = das_marcas[item.tenant_id, item.chave]


# ---------------------------------------------------------------- Renovação: o quadro 4
@pytest.fixture()
def contas_oficiais(marcas):
    """A API oficial da Meta pronta nas duas marcas: conta testada e os modelos do aviso aprovados."""
    with sessao() as db:
        _conta(db)
        conta = _conta_da_parceira(db, marcas.certy)
        conta.testado_em, conta_id = agora(), conta.id
        for uso, nome in whatsapp_oficial.NOMES_DOS_MODELOS.items():
            db.add(ModeloWhatsAppOficial(conta_id=conta_id, uso=uso, nome=nome, status="APPROVED", tenant_id=marcas.certy,
                                         com_imagem=uso == whatsapp_oficial.USO_ARTE, corpo="Olá, {{1}}! {{2}} {{3}}",
                                         rodape=whatsapp_oficial.RODAPE_RENOVACAO))
        db.flush()
        assert not [ar for ar in (marcas.ms, marcas.certy) if whatsapp_oficial.falta_para_renovacao(db, ar)]
    yield
    with sessao() as db:
        db.execute(delete(ModeloWhatsAppOficial).where(ModeloWhatsAppOficial.conta_id == conta_id))
    _apagar_a_conta_da_parceira(conta_id)


def _salvar_quadro_4(cliente, **marcados):
    r = cliente.post("/renovacao/configurar", data={
        "csrf": csrf_de(cliente.get("/renovacao").text), "canal_whatsapp": "on", "canal_email": "on", "hora": "07:45",
        "maximo_dia": "40", "hora_fim": "18:00"} | marcados)
    assert r.status_code == 200 and "Configuração salva" in r.text
    return r.text


@pytest.mark.parametrize("dentro", (False, True), ids=("fora-das-marcas", "dentro-do-certy"))
@pytest.mark.parametrize("ligar", (True, False), ids=("ligar", "desligar"))
def test_o_quadro_4_da_renovacao_muda_so_as_campanhas_da_marca_da_tela(cliente, marcas, contas_oficiais, ligar, dentro):
    """API oficial e e-mail em HTML com a marca: valem também para as campanhas em andamento (a que ainda monta ou espera
    a aprovação também está), só as da marca da tela. Fora das marcas, o Admin Master está na MS."""
    da_tela, da_outra = (marcas.certy, marcas.ms) if dentro else (marcas.ms, marcas.certy)
    situacoes = ("ativa", "aguardando_aprovacao", "gerando", "concluida")
    antes = "0" if ligar else "1"
    with sessao() as db:
        ids = {}
        for ar in (da_tela, da_outra):
            for chave in ("renov_envio_oficial", "renov_email_html"):
                gravar_config_da_ar(db, ar, chave, antes)
            gravar_config_da_ar(db, ar, visual.CHAVE_HTML_DA_MARCA, "1")  # o módulo que mostra o botão do HTML
            for situacao in situacoes:
                camp = Campanha(nome=f"Renovação Quadro {ar}", tipo="renovacao", status=situacao, canais="whatsapp,email",
                                aprovado_em=agora() if situacao == "ativa" else None, envio_oficial=not ligar,
                                email_html=not ligar, tenant_id=ar)
                db.add(camp)
                db.flush()
                ids[ar, situacao] = camp.id
    marcados = {"oficial": "on", "email_html": "on"} if ligar else {}
    if dentro:
        with _dentro(cliente, marcas.certy):
            _salvar_quadro_4(cliente, **marcados)
    else:
        _salvar_quadro_4(cliente, **marcados)
    with sessao() as db:
        ficou = {quais: (bool(c.envio_oficial), c.email_html) for quais, c in
                 ((quais, db.get(Campanha, cid)) for quais, cid in ids.items())}
    mudaram = {(da_tela, situacao) for situacao in situacoes if situacao != "concluida"}
    assert ficou == {quais: (ligar, ligar) if quais in mudaram else (not ligar, not ligar) for quais in ids}


def _muda_de_marca(cliente, marcas, monkeypatch, como: str) -> None:
    """O que pode acontecer com a tela já aberta dentro do Grupo Certy: o Admin Master saiu dele ou entrou na MS em outra
    aba, ou as 2 h da entrada venceram (o clique mesmo é que o tira de lá). E com a aberta fora das marcas: entrou numa."""
    entrar = {"csrf": csrf_de(cliente.get("/minha-conta").text), "motivo": "a marca que mudou com a tela aberta"}
    if como in ("entrou-na-ms", "entrou-no-certy"):
        cliente.post(f"/master/entrar/{marcas.ms if como == 'entrou-na-ms' else marcas.certy}", data=entrar)
    elif como == "venceu":
        with monkeypatch.context() as m:
            m.setattr(master, "PRAZO_ENTRADA_SEG", -60)
            cliente.post(f"/master/entrar/{marcas.certy}", data=entrar, follow_redirects=False)


@pytest.mark.parametrize("acao, como", (
    ("configurar", "saiu"), ("configurar", "venceu"), ("configurar", "entrou-na-ms"), ("montar", "venceu"),
    ("importar", "venceu"), ("mensagens", "saiu"), ("restaurar-mensagens", "venceu"), ("testar", "entrou-na-ms")))
def test_a_renovacao_aberta_em_outra_marca_nao_faz_nada_nesta(cliente, marcas, contas_oficiais, monkeypatch, acao, como):
    """O clique dado na tela do Grupo Certy chega com o Admin Master já na MS: a configuração, os textos, as campanhas em
    andamento e a planilha dela ficam como estão, e nenhuma campanha ou teste sai no nome dela."""
    feitos = []
    monkeypatch.setattr(renovacao, "criar_campanha", lambda *a, **k: feitos.append("campanha"))
    monkeypatch.setattr(renovacao, "enviar_teste", lambda *a, **k: feitos.append("teste") or {
        "enviadas": 0, "arte": False, "erros": []})
    textos = json.dumps({a: {campo: f"Da MS: {{vencimentos}} {a}" for campo in ("assunto", "whatsapp", "email")}
                         for a in renovacao.ANGULOS})
    with sessao() as db:
        for ar, ligado, dias in ((marcas.ms, "1", "30,15,5,1"), (marcas.certy, "0", "12,6,3,1")):
            for chave in ("renov_envio_oficial", "renov_email_html"):
                gravar_config_da_ar(db, ar, chave, ligado)
            gravar_config_da_ar(db, ar, visual.CHAVE_HTML_DA_MARCA, "1")
            gravar_config_da_ar(db, ar, "renov_dias", dias)
        gravar_config_da_ar(db, marcas.ms, "renov_mensagens", textos)
        camp = Campanha(nome="Renovação da Tela Velha", tipo="renovacao", status="ativa", canais="whatsapp,email",
                        aprovado_em=agora(), envio_oficial=True, email_html=True, tenant_id=marcas.ms)
        db.add(camp)
        db.flush()
        camp_id = camp.id

    def como_esta():
        with sessao() as db:
            return (dict(db.execute(select(ConfiguracaoAR.chave, ConfiguracaoAR.valor).where(
                        ConfiguracaoAR.tenant_id == marcas.ms)).all()),
                    db.execute(select(Campanha.envio_oficial, Campanha.email_html).where(Campanha.id == camp_id)).one(),
                    db.execute(select(func.count(Certificado.id))).scalar(), list(feitos))

    with _dentro(cliente, marcas.certy):
        campos = _Formulario(cliente.get("/renovacao").text, f"/renovacao/{acao}").campos
    campos |= {"montar": {"todos": "1", "dias": "12, 6, 3, 1"}, "testar": {"canal": "email"}, "mensagens": {
        f"{a}_{campo}": "Do Grupo Certy: {vencimentos}" for a in renovacao.ANGULOS
        for campo in ("assunto", "whatsapp", "email")}}.get(acao, {})
    planilha = {"arquivo": ("grupo-certy.xlsx", _planilha([_linha(
        9, "9500990001", "e-CNPJ A1 12 meses", "CLIENTE DA TELA VELHA LTDA", "90123456000191", "CLIENTE", "52998224725",
        "tela.velha@prazos.exemplo.com.br", "81999990990")]))}
    antes = como_esta()
    try:
        _muda_de_marca(cliente, marcas, monkeypatch, como)
        r = cliente.post(f"/renovacao/{acao}", data=campos, files=planilha if acao == "importar" else None)
        assert como_esta() == antes
        assert "Nada foi mudado: esta tela tinha sido aberta em outra marca" in r.text and "o que é da MS" in r.text
    finally:
        cliente.post("/master/sair", data={"csrf": csrf_de(cliente.get("/minha-conta").text)})


def test_a_tela_diz_de_quem_sao_as_campanhas_que_o_quadro_4_muda(cliente, marcas, contas_oficiais):
    """Fora das marcas, o Admin Master está na MS: o quadro 4, a confirmação e o registro de atividades dizem isso."""
    with sessao() as db:
        gravar_config_da_ar(db, marcas.ms, "renov_envio_oficial", "1")
        gravar_config_da_ar(db, marcas.certy, "renov_envio_oficial", "1")
    for ar, de_quem, nome in ((marcas.ms, "da MS", "MS Certificação Digital"), (marcas.certy, "do Grupo Certy", "Grupo Certy")):
        with nullcontext() if ar == marcas.ms else _dentro(cliente, ar):
            tela = cliente.get("/renovacao").text
            assert f"Tudo na Renovação é só {de_quem[:2]} {nome}: dono" in tela
            assert ("entre nela pelo Painel master" in tela) == (ar == marcas.ms)
            aviso = _salvar_quadro_4(cliente)
        assert f"Os avisos de WhatsApp {de_quem} voltam a sair pelo número do QR code" in aviso
        with sessao() as db:
            registro = db.execute(select(LogAuditoria.detalhes).where(LogAuditoria.acao == "renovacao_api_oficial")
                                  .order_by(LogAuditoria.id.desc())).scalars().first()
        assert f"desligou o envio pela API oficial dos avisos {de_quem}" in registro


@pytest.mark.parametrize("onde", ("configurar", "montar"))
def test_um_feriado_novo_da_renovacao_muda_de_dia_so_os_avisos_da_marca_da_tela(cliente, marcas, monkeypatch, onde):
    """Pelo Salvar configuração ou pelo Montar campanha, fora das marcas: mudam de dia os avisos da MS. O do Grupo Certy,
    marcado para um feriado dele, é com a tela dele."""
    monkeypatch.setattr(renovacao, "criar_campanha", lambda *a, **k: None)  # o Montar para logo depois do feriado
    dia = date.today() + timedelta(days=(2 - date.today().weekday()) % 7 + 7)  # uma quarta-feira
    feriado = {"feriados": f"{dia:%d/%m/%Y}"}
    with sessao() as db:
        gravar_config_da_ar(db, marcas.certy, "renov_feriados", feriado["feriados"])
        da_ms = _aviso(db, marcas.ms, f"9500771{onde[0]}", "(81) 99999-0771", dia).id
        do_certy = _aviso(db, marcas.certy, f"9500772{onde[0]}", "(81) 99999-0772", dia).id
    if onde == "configurar":
        _salvar_quadro_4(cliente, **feriado)
    else:
        csrf = csrf_de(cliente.get("/renovacao").text)
        cliente.post("/renovacao/montar", data={"csrf": csrf, "quantidade": "10"} | feriado)
    with sessao() as db:
        assert db.get(Tarefa, da_ms).data != dia and db.get(Tarefa, do_certy).data == dia


# ---------------------------------------------------------------- Renovação: o aviso atrasado, na hora de sair
@pytest.fixture()
def aviso_atrasado(marcas):
    """O 1º aviso da Renovação do Grupo Certy, de ontem, para quem vence em 10 dias (o id do toque). Pelos dias da
    plataforma e da MS (30, 15, 5 e 1 dia antes), seria a vez do lembrete; pelos do Grupo Certy (90, 60, 40 e 20), é a do
    último aviso, com o texto dele."""
    textos = {a: {campo: f"{a} do Grupo Certy: {{vencimentos}}" for campo in ("assunto", "whatsapp", "email")}
              for a in renovacao.ANGULOS}
    with sessao() as db:
        for ar, dias in ((None, "30,15,5,1"), (marcas.ms, "30,15,5,1"), (marcas.certy, "90,60,40,20")):
            gravar_config_da_ar(db, ar, "renov_dias", dias) if ar else gravar_config(db, "renov_dias", dias)
        gravar_config_da_ar(db, marcas.certy, "renov_mensagens", json.dumps(textos))
        t = _aviso(db, marcas.certy, "95007731", "(81) 99999-0773", ONTEM, vence_em=11)
        db.get(Campanha, t.campanha_id).usuario_id = marcas.certy_admin.id
        tid = t.id
    yield tid
    with sessao() as db:
        db.get(Tarefa, tid).status = "cancelada"


def test_o_enviar_da_agenda_manda_o_aviso_atrasado_como_a_marca_dele_configurou(cliente, csrf, aviso_atrasado, monkeypatch):
    """O Admin Master, fora das marcas, clica em "Enviar" no aviso do Grupo Certy."""
    saiu = []
    monkeypatch.setattr(sdr, "enviar_whatsapp_conectado", lambda db, texto, usuario, **k: saiu.append(texto))
    r = cliente.post(f"/agenda/{aviso_atrasado}/enviar-whatsapp", data={"csrf": csrf})
    assert "Mensagem colocada na fila" in r.text and len(saiu) == 1
    assert saiu[0].startswith("renov_ultimo do Grupo Certy: "), saiu[0]
    with sessao() as db:
        assert db.get(Tarefa, aviso_atrasado).angulo == "renov_ultimo"


@pytest.mark.parametrize("em_uso", ("plataforma", "ms", "certy"))
def test_o_aviso_atrasado_segue_a_marca_da_campanha_seja_qual_for_a_configuracao_em_uso(marcas, aviso_atrasado, em_uso):
    """Vale para todos os envios (filas, Minha fila, Disparar, Agenda e API oficial). A configuração em uso continua a
    que estava: a fila segue com a marca do toque."""
    ar = {"plataforma": None, "ms": marcas.ms, "certy": marcas.certy}[em_uso]
    with sessao() as db:
        t = db.get(Tarefa, aviso_atrasado)
        banco.usar_config_da_ar(db, ar)
        assert renovacao.ajustar_a_etapa(db, t)
        assert t.angulo == "renov_ultimo" and t.mensagem.startswith("renov_ultimo do Grupo Certy: "), t.mensagem
        assert db.info.get("ar_config") == ar
        db.rollback()


@pytest.mark.parametrize("em_uso", ("plataforma", "ms", "certy"))
@pytest.mark.parametrize("no_certy", ("1", "0"), ids=("com-arte", "sem-arte"))
def test_a_arte_vai_com_o_aviso_como_a_marca_dele_escolheu(marcas, aviso_atrasado, no_certy, em_uso):
    """"Arte do aviso junto" (quadro 4), no WhatsApp e no e-mail do mesmo aviso: a escolha do Grupo Certy é o contrário da
    de fora das marcas e da MS, e vale a dele em todos os envios."""
    ar = {"plataforma": None, "ms": marcas.ms, "certy": marcas.certy}[em_uso]
    nas_outras = "0" if no_certy == "1" else "1"
    with sessao() as db:
        gravar_config(db, "renov_arte", nas_outras)
        gravar_config_da_ar(db, marcas.ms, "renov_arte", nas_outras)
        gravar_config_da_ar(db, marcas.certy, "renov_arte", no_certy)
        gravar_config_da_ar(db, marcas.certy, renovacao.CHAVE_URL_DA_ARTE, "https://arte.exemplo.com.br/aviso")
        zap = db.get(Tarefa, aviso_atrasado)
        email = Tarefa(tipo="prospeccao", canal="email", lead_id=zap.lead_id, campanha_id=zap.campanha_id, data=ONTEM,
                       angulo=zap.angulo, status="pendente", mensagem="Olá!", tenant_id=marcas.certy)
        db.add_all([email, ArteAviso(ponte_id=1, tarefa_id=zap.id, imagem=b"arte", tenant_id=marcas.certy)])
        db.flush()
        banco.usar_config_da_ar(db, ar)
        com_arte = bool(renovacao.arte_do_toque(db, zap)), bool(renovacao.email_com_arte(db, email, "Olá!")[0])
        assert com_arte == ((True, True) if no_certy == "1" else (False, False))
        # outro certificado do cliente, dentro dos 90 dias do Grupo Certy (nas outras marcas, 30): a lista vai no texto
        guia = db.get(Certificado, zap.certificado_id)
        db.add(Certificado(origem="planilha", protocolo="95007732", cliente_nome="OUTRA EMPRESA DO CLIENTE LTDA",
                           tipo=guia.tipo, data_vencimento=guia.data_vencimento + timedelta(days=60), status="Ativo",
                           campanha_id=guia.campanha_id, lead_id=guia.lead_id, tenant_id=marcas.certy))
        db.flush()
        assert renovacao.arte_do_toque(db, zap) is None and db.info.get("ar_config") == ar
        db.rollback()


# ---------------------------------------------------------------- LGPD: a retenção
@pytest.fixture()
def parados(marcas):
    """Leads encerrados, em cada marca um que passou do prazo dela e um que não passou: {(marca, dias parado): id}. O
    prazo da plataforma, que nenhuma das duas usa, levaria os quatro. No fim, nenhum deles está parado: o teste seguinte
    conta só os seus."""
    ids = {}
    with sessao() as db:
        gravar_config(db, "dias_retencao_perdidos", "3000")
        gravar_config_da_ar(db, marcas.ms, "dias_retencao_perdidos", "4000")
        gravar_config_da_ar(db, marcas.certy, "dias_retencao_perdidos", "5000")
        for ar, dias in ((marcas.ms, 4100), (marcas.ms, 3500), (marcas.certy, 5100), (marcas.certy, 4500)):
            lead = Lead(empresa=f"Retenção {ar} {dias}", email=f"r{ar}.{dias}@retencao.exemplo.com.br", status="Perdido",
                        tenant_id=ar)
            db.add(lead)
            db.flush()
            ids[ar, dias] = lead.id
            db.execute(update(Lead).where(Lead.id == lead.id).values(atualizado_em=agora() - timedelta(days=dias)))
    yield ids
    with sessao() as db:
        db.execute(update(Lead).where(Lead.id.in_(ids.values())).values(atualizado_em=agora()))


def _anonimizados(parados: dict) -> set:
    with sessao() as db:
        return {quem for quem, lead_id in parados.items() if db.get(Lead, lead_id).anonimizado}


def _quadro_da_retencao(quem) -> tuple[str, dict]:
    """O quadro "Política de retenção" na tela de `quem` e os campos do botão dele (nenhum: o botão não aparece)."""
    tela = quem.get("/configuracoes?aba=lgpd").text
    quadro = tela[tela.index("Política de retenção"):].split("</div>")[0]
    return quadro, dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', quadro))


@pytest.mark.parametrize("de_dentro", (False, True), ids=("admin-master", "administradoras"))
def test_a_retencao_vale_so_para_a_marca_da_tela_e_com_o_prazo_dela(cliente, marcas, parados, de_dentro):
    """O Admin Master fora das marcas aplica a da MS; dentro do Grupo Certy, a dele. A administradora de uma marca, só a
    dela. O quadro e a pergunta do botão dizem antes de quem são os leads e o prazo: anonimizar não tem volta."""
    def aplicar(quem, dias: int, da_marca: str) -> None:
        quadro, campos = _quadro_da_retencao(quem)
        assert f"<b>{dias}</b> dias" in quadro and da_marca in quadro, quadro
        pergunta = re.search(r'data-confirmar="([^"]+)"', quadro).group(1)
        assert f"os leads {da_marca} " in pergunta and f"mais de {dias} dias?" in pergunta, pergunta
        r = quem.post("/configuracoes/retencao", data=campos)
        assert f"Retenção aplicada nos leads {da_marca}: 1 lead" in r.text
        with sessao() as db:  # o registro diz de quem eram os leads e o prazo
            registro = db.execute(select(LogAuditoria.detalhes).where(LogAuditoria.acao == "aplicou_retencao")
                                  .order_by(LogAuditoria.id.desc())).scalars().first()
        assert f"leads {da_marca}, prazo de {dias} dias" in registro

    aplicar(_entrar(marcas.ms_admin.email) if de_dentro else cliente, 4000, "da MS")
    assert _anonimizados(parados) == {(marcas.ms, 4100)}
    if de_dentro:
        aplicar(_entrar(marcas.certy_admin.email), 5000, "do Grupo Certy")
    else:
        with _dentro(cliente, marcas.certy):
            aplicar(cliente, 5000, "do Grupo Certy")
    assert _anonimizados(parados) == {(marcas.ms, 4100), (marcas.certy, 5100)}


@pytest.mark.parametrize("como", ("saiu", "venceu", "sem-o-campo"))
def test_a_retencao_recusa_a_tela_que_foi_aberta_em_outra_marca(cliente, marcas, parados, monkeypatch, como):
    """O quadro foi lido dentro do Grupo Certy e o clique chega fora dele (saiu em outra aba ou as 2 h da entrada
    venceram), ou a página é antiga e não diz a marca: nada é anonimizado e a tela avisa."""
    with _dentro(cliente, marcas.certy):
        _, campos = _quadro_da_retencao(cliente)
    assert campos["marca"] == str(marcas.certy)
    if como == "venceu":
        monkeypatch.setattr(master, "PRAZO_ENTRADA_SEG", -60)
        cliente.post(f"/master/entrar/{marcas.certy}", data={"csrf": campos["csrf"], "motivo": "a entrada que venceu"},
                     follow_redirects=False)
    elif como == "sem-o-campo":
        del campos["marca"]
    resposta = cliente.post("/configuracoes/retencao", data=campos).text
    assert "Nada foi anonimizado" in resposta and "da MS" in resposta
    assert not _anonimizados(parados)


@pytest.mark.parametrize("prazo", ("0", "-30", "99999999"))
def test_a_retencao_sem_prazo_nao_anonimiza_ninguem(cliente, marcas, parados, prazo):
    """0 (ou menos) dias é "sem prazo", como no campo ao lado (a guarda das conversas), e não "todos agora": a tela diz
    isso e não mostra o botão. Um prazo absurdo também não leva ninguém."""
    with sessao() as db:
        gravar_config_da_ar(db, marcas.ms, "dias_retencao_perdidos", prazo)
        assert leads_servico.aplicar_retencao(db, marcas.ms) == 0
    quadro, campos = _quadro_da_retencao(cliente)
    assert ("sem prazo" in quadro and not campos) if int(prazo) <= 0 else campos["marca"] == str(marcas.ms)
    cliente.post("/configuracoes/retencao", data={"csrf": csrf_de(cliente.get("/minha-conta").text),
                                                  "marca": str(marcas.ms)})
    assert not _anonimizados(parados)


def test_a_retencao_sem_dizer_a_marca_nao_leva_nem_o_lead_que_nao_tem_marca(marcas, parados):
    with sessao() as db:
        db.execute(update(Lead).where(Lead.id == parados[marcas.ms, 4100]).values(tenant_id=None,
                                                                                 atualizado_em=Lead.atualizado_em))
        assert leads_servico.aplicar_retencao(db, None) == 0
        db.rollback()


# ---------------------------------------------------------------- Configurações > Geral, onde cada marca muda os prazos
@pytest.mark.parametrize("aberta_no_certy", (True, False), ids=("aberta-no-certy", "aberta-na-plataforma"))
def test_a_tela_geral_aberta_em_outra_marca_nao_grava_nesta(cliente, marcas, aberta_no_certy):
    """O prazo digitado na tela do Grupo Certy não vira o da plataforma, nem o contrário."""
    chave = "dias_retencao_perdidos"
    with sessao() as db:
        gravar_config(db, chave, "3000")
        gravar_config_da_ar(db, marcas.certy, chave, "5000")
    no_certy, fora = _dentro(cliente, marcas.certy), nullcontext()
    with no_certy if aberta_no_certy else fora:
        campos = _Formulario(cliente.get("/configuracoes?aba=geral").text, "/configuracoes/geral").campos
    with fora if aberta_no_certy else no_certy:
        r = cliente.post("/configuracoes/geral", data=campos | {chave: "77"})
    with sessao() as db:
        assert (ler_config(db, chave), config_propria_da_ar(db, marcas.certy, chave)) == ("3000", "5000")
    de_agora = "da plataforma" if aberta_no_certy else "do Grupo Certy"
    assert "Nada foi mudado: esta tela tinha sido aberta em outra marca" in r.text and f"o que é {de_agora}:" in r.text


def test_a_tela_geral_diz_de_quem_sao_os_valores(cliente, marcas):
    """Dentro de uma marca, o Admin Master muda os valores dela; os que são da plataforma vêm marcados."""
    fora = cliente.get("/configuracoes?aba=geral").text
    assert "padrão da plataforma" in fora and "data-de-todas" not in fora
    # os que a tela diz que são só de cada marca, entre os que ela mostra
    assert {chave for chave, *_ in admin.CAMPOS_GERAIS} & banco.CHAVES_DA_MARCA == {
        "whatsapp_convite", "link_parceria", "programa_parceria"}
    with _dentro(cliente, marcas.certy):
        tela = cliente.get("/configuracoes?aba=geral").text
    assert "padrão da plataforma" not in tela and "Você muda os valores <b>do Grupo Certy</b>" in tela
    marcados = set(re.findall(r'data-de-todas="(\w+)"', tela))
    assert marcados == {chave for chave, *_ in admin.CAMPOS_GERAIS if chave not in banco.CHAVES_DA_AR}
    assert "data-de-todas" not in _entrar(marcas.certy_admin.email).get("/configuracoes?aba=geral").text


# ---------------------------------------------------------------- as outras telas de Configurações
TELAS_DE_CONFIGURACAO = {  # o formulário: (a página dele, o que a pessoa digitou ou marcou antes de salvar)
    "/configuracoes/marca": ("/configuracoes?aba=marca", {
        "nome": "Nome Digitado", "site": "digitado.exemplo.com.br", "plataforma_nome": "Plataforma Digitada"}),
    "/configuracoes/score": ("/configuracoes?aba=score", {"peso_contato": "99", "faixa_medio": "12"}),
    "/configuracoes/feriados": ("/configuracoes?aba=feriados", {
        "nova_uf": "PE", "nova_cidade": "Olinda", "nova_lista": "10/11/2020 Feriado digitado"}),
    "/permissoes/modulos": ("/permissoes?aba=modulos", {"m__ia_comercial": "on"}),
    "/configuracoes/assertiva": ("/configuracoes?aba=integracoes", {
        "client_id": "client-id-digitado", "segredo": "segredo-digitado", "finalidade": "1"}),
    "/configuracoes/assertiva/testar": ("/configuracoes?aba=integracoes", {}),
    "/configuracoes/assertiva/apagar": ("/configuracoes?aba=integracoes", {}),
}


@pytest.fixture()
def configuracoes(marcas, monkeypatch):
    """O que as telas de Configurações gravam: `gravado()` = {(marca, o quê): valor}, com None para a plataforma. A MS e o
    Grupo Certy têm as próprias credenciais da Assertiva, e o módulo que a tela liga está desligado. De mentira: a conversa
    com a Assertiva (`testadas`) e o que mexeria nos leads e nos toques dos outros testes."""
    testadas = []
    monkeypatch.setattr(assertiva, "testar", lambda db, conta: testadas.append(conta.tenant_id) or "Funcionam.")
    monkeypatch.setattr(score, "recalcular_todos", lambda db: 0)
    monkeypatch.setattr(admin, "_remarcar_feriados", lambda db, pessoas=None: 0)
    chaves = {"score_pesos", "score_faixas", "feriados_locais", "plataforma_nome", "plataforma_suporte",
              *(chave for _, chave in autorizacao.MODULOS.values())}

    def linhas(db, tabela) -> list[dict]:
        return [{c.name: getattr(linha, c.name) for c in tabela.__table__.columns}
                for linha in db.execute(select(tabela)).scalars()]

    def gravado() -> dict:
        with sessao() as db:
            return ({(None, c["chave"]): c["valor"] for c in linhas(db, Configuracao) if c["chave"] in chaves}
                    | {(c["tenant_id"], c["chave"]): c["valor"] for c in linhas(db, ConfiguracaoAR) if c["chave"] in chaves}
                    | {(m["tenant_id"] or None, "marca"): (m["nome"], m["site"]) for m in linhas(db, MarcaAR)}
                    | {(c["tenant_id"], "assertiva"): (c["client_id_cripto"], c["segredo_cripto"], c["finalidade"])
                       for c in linhas(db, ContaAssertiva)})

    with sessao() as db:
        antes = {tabela: linhas(db, tabela) for tabela in (MarcaAR, ContaAssertiva)}
        db.execute(delete(ContaAssertiva))
        gravar_config(db, "modulo_ia_comercial", "0")
        for ar in (marcas.ms, marcas.certy):
            gravar_config_da_ar(db, ar, "modulo_ia_comercial", "0")
            db.add(ContaAssertiva(client_id_cripto=criptografar(f"client-id-{ar}"), finalidade=5, tenant_id=ar,
                                  segredo_cripto=criptografar(f"segredo-{ar}")))
    yield SimpleNamespace(gravado=gravado, testadas=testadas)
    with sessao() as db:
        for tabela, de_antes in antes.items():
            db.execute(delete(tabela))
            if de_antes:
                db.execute(insert(tabela), de_antes)
    marca.esquecer()


@pytest.mark.parametrize("formulario, como", (
    ("/configuracoes/marca", "entrou-na-ms"), ("/configuracoes/marca", "saiu"), ("/configuracoes/marca", "entrou-no-certy"),
    ("/configuracoes/score", "entrou-na-ms"), ("/configuracoes/score", "venceu"), ("/configuracoes/score", "entrou-no-certy"),
    ("/configuracoes/feriados", "entrou-na-ms"), ("/configuracoes/feriados", "saiu"),
    ("/configuracoes/feriados", "entrou-no-certy"), ("/permissoes/modulos", "saiu"), ("/permissoes/modulos", "entrou-no-certy"),
    ("/configuracoes/assertiva", "entrou-na-ms"), ("/configuracoes/assertiva/testar", "entrou-na-ms"),
    ("/configuracoes/assertiva/apagar", "entrou-na-ms")))
def test_a_configuracao_aberta_em_outra_marca_nao_grava_nesta(cliente, marcas, configuracoes, monkeypatch, formulario, como):
    """O que foi digitado na tela do Grupo Certy não vai para a MS nem para a plataforma, e o que foi digitado fora das
    marcas não vai para o Grupo Certy. Nem o teste das credenciais da Assertiva é feito com as da outra."""
    pagina, digitado = TELAS_DE_CONFIGURACAO[formulario]
    with nullcontext() if como == "entrou-no-certy" else _dentro(cliente, marcas.certy):
        campos = _Formulario(cliente.get(pagina).text, formulario).campos
    assert "csrf" in campos  # a tela mostrou o formulário
    antes = configuracoes.gravado()
    try:
        _muda_de_marca(cliente, marcas, monkeypatch, como)
        r = cliente.post(formulario, data=campos | digitado)
    finally:
        cliente.post("/master/sair", data={"csrf": csrf_de(cliente.get("/minha-conta").text)})
    assert configuracoes.gravado() == antes and not configuracoes.testadas
    de_agora = {"entrou-na-ms": "da MS", "entrou-no-certy": "do Grupo Certy"}.get(como, "da plataforma")
    assert "Nada foi mudado: esta tela tinha sido aberta em outra marca" in r.text and f"o que é {de_agora}:" in r.text


@pytest.mark.parametrize("formulario", TELAS_DE_CONFIGURACAO)
def test_a_configuracao_salva_onde_foi_aberta_muda_so_a_marca_da_tela(cliente, marcas, configuracoes, formulario):
    """Dentro do Grupo Certy, o dele; fora das marcas, o da plataforma (a Assertiva não tem: ela é de cada marca)."""
    pagina, digitado = TELAS_DE_CONFIGURACAO[formulario]
    for ar in (marcas.certy, None):
        antes = configuracoes.gravado()
        with _dentro(cliente, ar) if ar else nullcontext():
            campos = _Formulario(cliente.get(pagina).text, formulario).campos
            if "assertiva" in formulario and ar is None:
                assert not campos
                continue
            r = cliente.post(formulario, data=campos | digitado)
        agora_ = configuracoes.gravado()
        mudou = {quem for quem, _ in {c for c in antes.keys() | agora_.keys() if antes.get(c) != agora_.get(c)}}
        assert mudou | set(configuracoes.testadas) == {ar} and "aberta em outra marca" not in r.text


def test_recalcular_o_score_usa_os_pesos_e_as_faixas_da_marca_de_cada_lead(marcas):
    """"Salvar e recalcular" fora das marcas refaz a nota dos leads de todas: a de cada um, com o que a marca dele
    escolheu. A MS, sem os próprios, usa os da plataforma."""
    so_contato = json.dumps({chave: 100 * (chave == "contato") for chave, *_ in score.CRITERIOS})
    with _prazos(score_pesos=("", so_contato),
                 score_faixas=("", json.dumps({"medio": 50, "alto": 100, "maxima": 1000}))) as db:
        leads = {ar: Lead(empresa=f"Nota {ar}", email=f"nota{ar}@prazos.exemplo.com.br", tenant_id=ar)
                 for ar in (marcas.ms, marcas.certy)}
        db.add_all(leads.values())
        db.flush()
        assert score.recalcular_todos(db) >= 2
        assert {ar: (lead.score, lead.potencial) for ar, lead in leads.items()} == {
            marcas.ms: (5, "Baixo potencial"), marcas.certy: (100, "Alto potencial")}


# ---------------------------------------------------------------- rotinas: os prazos de cada marca
@contextmanager
def _prazos(**valores):
    """Uma sessão de rotina com estes prazos: {chave: (da plataforma, do Grupo Certy)}. A MS não tem os dela: valem os
    da plataforma. No fim, nada fica gravado."""
    with sessao() as db:
        db.execute(delete(ConfiguracaoAR).where(ConfiguracaoAR.chave.in_(valores)))
        certy = db.execute(select(Tenant.id).where(Tenant.slug == "grupo-certy")).scalar_one()
        for chave, (da_plataforma, do_certy) in valores.items():
            gravar_config(db, chave, da_plataforma)
            gravar_config_da_ar(db, certy, chave, do_certy)
        yield db
        db.rollback()


def _parado(db, ar: int | None, dias: float) -> Lead:
    """Um lead da marca `ar` que recebeu o último toque há `dias` dias e não respondeu."""
    lead = Lead(empresa=f"Sem Resposta {ar} {dias}", email=f"s{ar}.{dias}@prazos.exemplo.com.br", status="Contatado",
                tenant_id=ar)
    db.add(lead)
    db.flush()
    db.add(Tarefa(tipo="prospeccao", lead_id=lead.id, canal="email", data=date.today() - timedelta(days=int(dias)),
                  status="feita", concluida_em=agora() - timedelta(days=dias), tenant_id=ar))
    db.flush()
    return lead


def test_o_lead_e_dado_como_sem_resposta_nos_dias_da_marca_dele(marcas):
    with _prazos(dias_sem_resposta=("3", "10")) as db:
        leads = {(ar, dias): _parado(db, ar, dias) for ar, dias in
                 ((marcas.ms, 2), (marcas.ms, 5), (marcas.certy, 5), (marcas.certy, 12))}
        campanhas.finalizar_cadencias(db)
        assert {quem for quem, lead in leads.items() if lead.status == "Perdido"} == {(marcas.ms, 5), (marcas.certy, 12)}
        assert campanhas.finalizar_cadencias(db) == 0  # a rodada seguinte não repete


def test_a_marca_suspensa_e_o_lead_sem_marca_tambem_chegam_ao_fim_da_cadencia(marcas):
    with _prazos(dias_sem_resposta=("3", "10")) as db:
        da_suspensa, sem_marca = _parado(db, marcas.certy, 12), _parado(db, marcas.ms, 5)
        db.execute(update(Tenant).where(Tenant.id == marcas.certy).values(situacao="suspensa"))
        db.execute(update(Lead).where(Lead.id == sem_marca.id).values(tenant_id=None))
        campanhas.finalizar_cadencias(db)
        assert (da_suspensa.status, sem_marca.status) == ("Perdido", "Perdido")


@pytest.mark.parametrize("prazo", ("999999", "inf", "", "0", "-3"))
def test_um_prazo_estranho_numa_marca_nao_para_a_outra_nem_encerra_na_hora(marcas, prazo):
    """999999 ("nunca"), em branco ou 0 no Grupo Certy: o lead que ele acabou de chamar continua, e a MS segue com o
    prazo dela. O mesmo com um dia de alerta que não cabe na coluna do certificado."""
    with _prazos(dias_sem_resposta=("3", prazo), alertas_vencimento=("60,30", "99999999999,20")) as db:
        da_ms, do_certy = _parado(db, marcas.ms, 5), _parado(db, marcas.certy, 0.01)
        campanhas.finalizar_cadencias(db)
        assert (da_ms.status, do_certy.status) == ("Perdido", "Contatado")
        cert = _certificado(db, marcas.certy, "Alerta enorme", 90)
        vendas_servico.processar_vencimentos(db)
        assert cert.ultimo_alerta == 3650


def test_a_nota_do_lead_encerrado_continua_com_os_pesos_da_marca(marcas):
    """Encerrar refaz a nota do lead: com os pesos da marca dele, não com os da plataforma."""
    so_contato = json.dumps({chave: 100 * (chave == "contato") for chave, *_ in score.CRITERIOS})
    with _prazos(dias_sem_resposta=("3", "3"), score_pesos=("", so_contato)) as db:
        lead = _parado(db, marcas.certy, 5)
        with config_da_ar(db, marcas.certy):
            score.atualizar(db, lead)
        nota = lead.score
        assert score.calcular(db, lead)[0] != nota  # pelos pesos da plataforma seria outra
        campanhas.finalizar_cadencias(db)
        assert (lead.status, lead.score) == ("Perdido", nota)


def _certificado(db, ar: int, nome: str, dias: int, parceiro_id: int | None = None) -> Certificado:
    cert = Certificado(cliente_nome=nome, tipo="e-CNPJ A1", data_vencimento=date.today() + timedelta(days=dias),
                       status="Ativo", parceiro_id=parceiro_id, tenant_id=ar)
    db.add(cert)
    db.flush()
    return cert


def test_o_alerta_de_vencimento_sai_nos_dias_da_marca_do_certificado(marcas):
    with _prazos(alertas_vencimento=("60,30", "100,20")) as db:
        certs = {(ar, dias): _certificado(db, ar, f"Alerta {ar} {dias}", dias)
                 for ar in (marcas.ms, marcas.certy) for dias in (90, 45, 25)}
        vendas_servico.processar_vencimentos(db)
        assert {quem: cert.ultimo_alerta for quem, cert in certs.items()} == {
            (marcas.ms, 90): None, (marcas.ms, 45): 60, (marcas.ms, 25): 30,
            (marcas.certy, 90): 100, (marcas.certy, 45): 100, (marcas.certy, 25): 100}
        assert vendas_servico.processar_vencimentos(db) == 0  # a rodada seguinte não repete


def test_o_certificado_sem_marca_segue_os_prazos_da_ms(marcas):
    with _prazos(alertas_vencimento=("60", "100")) as db:
        gravar_config_da_ar(db, marcas.ms, "alertas_vencimento", "80")
        cert = _certificado(db, marcas.ms, "Sem marca", 70)
        db.execute(update(Certificado).where(Certificado.id == cert.id).values(tenant_id=None))
        db.expire(cert)
        vendas_servico.processar_vencimentos(db)
        assert cert.tenant_id is None and cert.ultimo_alerta == 80


@pytest.mark.parametrize("onde", ("fora-das-marcas", "dentro-do-certy", "administradora-do-certy"))
def test_as_telas_dizem_os_prazos_da_marca(cliente, marcas, onde):
    """Vencimentos e "Como funcionam os disparos" (Envios) mostram os dias que as rotinas usam: os da marca da tela, já
    com o limite delas (0 vale 1). Fora das marcas, o Admin Master está na MS: os dela, e não os da plataforma."""
    ligar_modulos("vendas")
    with sessao() as db:
        for ar, dias, alertas_ in ((None, "31", "77,33"), (marcas.ms, "19", "88,44,1"), (marcas.certy, "0", "45")):
            for chave, valor in (("dias_sem_resposta", dias), ("alertas_vencimento", alertas_)):
                gravar_config_da_ar(db, ar, chave, valor) if ar else gravar_config(db, chave, valor)

    def confere(quem, alertas_: str, dias: str) -> None:
        assert f"Alertas automáticos {alertas_} antes" in quem.get("/vencimentos").text
        assert f"Sem resposta {dias} depois do último" in quem.get("/envios?aba=regras").text

    if onde == "fora-das-marcas":
        confere(cliente, "da MS: 88, 44 e 1 dia", "19 dias")
        regras = cliente.get("/envios?aba=regras").text
        assert "são os da MS" in regras and "são os mesmos para todas" in regras
        # o que a frase diz ser de todas é mesmo da plataforma
        assert not {"limite_frios_whatsapp", "intervalo_whatsapp_min", "intervalo_whatsapp_max"} & banco.CHAVES_DA_AR
    elif onde == "dentro-do-certy":
        with _dentro(cliente, marcas.certy):
            confere(cliente, "do Grupo Certy: 45 dias", "1 dia")
            assert "são os da" not in cliente.get("/envios?aba=regras").text
    else:
        confere(_entrar(marcas.certy_admin.email), "do Grupo Certy: 45 dias", "1 dia")


def test_o_alto_de_envios_conta_os_envios_e_o_limite_da_mesma_marca(cliente, marcas):
    """O que já saiu hoje e o limite do dia, no alto da tela, são da marca das regras que ela mostra: fora das marcas, a
    MS, e a tela diz isso."""
    def alto(quem) -> dict:
        tela = quem.get("/envios?aba=regras").text
        do_alto = re.findall(r'<div class="rotulo">((?:E-mails|WhatsApp) hoje[^<]*)</div><div class="valor">(\d+) <span[^>]*>/ (\d+)<',
                             tela)
        assert do_alto[0][2] == re.search(r"<b>(\d+) por dia</b>", tela).group(1)  # o mesmo limite nas regras
        assert ("Geral (administrador, dentro da marca)" in tela) == (quem is cliente)
        return {rotulo: (int(quantos), int(limite)) for rotulo, quantos, limite in do_alto}

    saidas = []
    try:
        with _dentro(cliente, marcas.ms):
            da_ms = alto(cliente)
        with sessao() as db:
            for ar, emails, whats in ((None, "80", "40"), (marcas.ms, "50", "25"), (marcas.certy, "60", "30")):
                for chave, valor in (("limite_diario_email", emails), ("limite_diario_whatsapp", whats)):
                    gravar_config_da_ar(db, ar, chave, valor) if ar else gravar_config(db, chave, valor)
            lead = Lead(empresa="Muitos envios hoje", email="muitos@prazos.exemplo.com.br", tenant_id=marcas.certy)
            db.add(lead)
            db.flush()
            for canal in ("email", "whatsapp"):
                for _ in range(20):
                    msg = mensagens.registrar(db, lead.id, canal, "Olá!", None, modo="automatico", status="enviada")
                    msg.conexao = "alto-do-certy" if canal == "whatsapp" else msg.conexao
                    db.flush()
                    saidas.append(msg.id)
        emails, whats = (quantos for quantos, _ in da_ms.values())
        assert alto(cliente) == {"E-mails hoje da MS": (emails, 50), "WhatsApp hoje da MS (número que mais enviou)": (whats, 25)}
        do_certy = alto(_entrar(marcas.certy_admin.email))
        assert do_certy["E-mails hoje"][0] >= 20 and do_certy["WhatsApp hoje (número que mais enviou)"] == (20, 30)
    finally:
        with sessao() as db:
            db.execute(delete(Mensagem).where(Mensagem.id.in_(saidas)))


# ---------------------------------------------------------------- filas: a vez de cada marca
@pytest.fixture()
def filas(marcas, monkeypatch):
    """As filas automáticas no horário de envio, só com o que o teste puser nelas e com a vez da MS (o Grupo Certy
    mandou por último). `saiu` guarda o nome das empresas, na ordem. O que a fila grava e desfaz no meio da rodada fica
    dentro da transação do teste: no fim, nada disto fica no banco."""
    no_horario_de_envio(monkeypatch)
    saiu = []

    def sair(tarefa):
        saiu.append(tarefa.lead.empresa)
        tarefa.status, tarefa.concluida_em = "feita", agora()

    monkeypatch.setattr(feriados, "adiar_se_feriado", lambda db, t: False)
    monkeypatch.setattr(mensagens, "bloqueio_de_envio", lambda db, lead, canal, campanha_id=None: "")
    monkeypatch.setattr(email_smtp, "configurado", lambda: True)
    monkeypatch.setattr(campanhas, "conta_do_toque", lambda db, t, u=None: None)
    monkeypatch.setattr(campanhas, "_chave_pausa", lambda conta: "fila_email_pausada_ate:teste")
    monkeypatch.setattr(campanhas, "_enviar_email_da_tarefa",
                        lambda db, t, u, r, conta=None, registrar_erro_da_caixa=True: sair(t) or "")
    monkeypatch.setattr(whatsapp_leads, "configurado", lambda: True)
    monkeypatch.setattr(whatsapp_leads, "status", lambda *a, **k: {"disponivel": True})
    monkeypatch.setattr(sdr, "enviar_whatsapp_conectado", lambda db, texto, u, lead=None, tarefa=None: sair(tarefa))
    monkeypatch.setattr(whatsapp_oficial, "enviar_toque", lambda db, t, u, pode_pedir_arte=True: sair(t))
    with sessao() as db:
        db.execute(update(Tarefa).where(Tarefa.status == "pendente").values(status="pulada"))
        for chave in ("enviar_email_automatico", "enviar_whatsapp_automatico"):
            gravar_config(db, chave, "1")
            for ar in (marcas.ms, marcas.certy):
                gravar_config_da_ar(db, ar, chave, "1")
        for canal in FILAS:
            gravar_config(db, f"revezamento:{canal}", {str(marcas.ms): "2026-01-01T08:00:00",
                                                       str(marcas.certy): "2026-01-02T08:00:00"})
        db.flush()
        pontos = [db.begin_nested()]

        def gravar():
            pontos.pop().commit()
            pontos.append(db.begin_nested())

        def desfazer():
            pontos.pop().rollback()
            pontos.append(db.begin_nested())

        db.commit, db.rollback = gravar, desfazer
        yield SimpleNamespace(db=db, saiu=saiu)
        del db.commit, db.rollback
        db.rollback()


FILAS = {  # fila: (quem roda, quantos envios a consulta traz, o canal do toque, o que a campanha tem de especial)
    "email": (campanhas.processar_fila, 400, "email", {}),
    "whatsapp": (campanhas.processar_fila_whatsapp, 200, "whatsapp", {"whatsapp_sozinho": True}),
    "whatsapp_oficial": (whatsapp_oficial.processar_fila, 100, "whatsapp", {"envio_oficial": True}),
}


def _esperando(db, ar: int, nome: str, fila: str, quantos: int, hora: str) -> list[Tarefa]:
    """Uma campanha aprovada da marca `ar` com `quantos` toques de ontem, das `hora`, esperando para sair pela `fila`."""
    _, _, canal, especial = FILAS[fila]
    camp = Campanha(nome=f"Campanha {nome}", status="ativa", canais=canal, aprovado_em=agora(), tenant_id=ar, **especial)
    leads = [Lead(empresa=nome, email=f"fila{i}.{ar}@prazos.exemplo.com.br", whatsapp=f"(81) 9{ar}{i:03d}-7700",
                  status="Contatado", tenant_id=ar) for i in range(quantos)]
    db.add_all([camp, *leads])
    db.flush()
    toques = [Tarefa(tipo="prospeccao", lead_id=lead.id, campanha_id=camp.id, canal=canal, data=ONTEM, hora=hora,
                     status="pendente", mensagem="Olá!", tenant_id=ar) for lead in leads]
    db.add_all(toques)
    db.commit()  # já estavam no banco antes da rodada: um erro no meio dela não os desfaz
    return toques


@pytest.mark.parametrize("fila", FILAS)
def test_a_fila_cheia_de_uma_marca_nao_tira_a_vez_da_outra(filas, marcas, fila):
    """A MS tem mais envios esperando do que a consulta da fila traz, todos marcados para antes do único do Grupo Certy:
    com um envio por rodada, sai um de cada marca."""
    rodar, corte, *_ = FILAS[fila]
    _esperando(filas.db, marcas.ms, "Fila cheia da MS", fila, corte + 5, "08:01")
    _esperando(filas.db, marcas.certy, "Fila do Certy", fila, 1, "09:01")
    for _ in range(3):
        rodar(filas.db, maximo=1)
    assert filas.saiu == ["Fila cheia da MS", "Fila do Certy", "Fila cheia da MS"]


@pytest.mark.parametrize("fila", FILAS)
def test_uma_marca_sozinha_na_fila_usa_a_rodada_inteira(filas, marcas, fila):
    """A vez de cada marca não atrasa quem está sozinho: sem nada das outras, sai tudo o que cabe na rodada, na ordem de
    sempre."""
    toques = _esperando(filas.db, marcas.ms, "Só a MS", fila, 4, "08:01")
    FILAS[fila][0](filas.db, maximo=3)
    assert [t.status for t in toques] == ["feita", "feita", "feita", "pendente"]


def test_o_corte_por_marca_das_filas_tambem_vale_no_banco_do_servidor(filas, marcas, monkeypatch):
    """Os testes rodam em SQLite e o servidor em PostgreSQL: o SQL das três filas monta para ele, com o corte por marca e
    com o "esta conversa já começou" (a ordem do WhatsApp) olhando só a campanha e a empresa de cada toque."""
    from sqlalchemy.dialects import postgresql

    comandos, executar = [], filas.db.execute
    _esperando(filas.db, marcas.ms, "Para o PostgreSQL", "whatsapp_oficial", 1, "08:01")  # sem ela, a oficial nem procura
    monkeypatch.setattr(filas.db, "execute", lambda c, *a, **k: comandos.append(c) or executar(c, *a, **k))
    for rodar, *_ in FILAS.values():
        rodar(filas.db, maximo=1)
    do_corte = [sql for sql in (" ".join(str(c.compile(dialect=postgresql.dialect())).split()) for c in comandos)
                if "row_number()" in sql]
    assert len(do_corte) == len(FILAS)
    for sql in do_corte:
        assert "row_number() OVER (PARTITION BY tarefas.tenant_id ORDER BY tarefas.data, " in sql
        assert re.search(r"WHERE anon_1\.na_marca <= \S+ ORDER BY anon_1\.na_fila$", sql), sql
    do_whatsapp = do_corte[list(FILAS).index("whatsapp")]
    assert len(re.findall(r"CASE WHEN \(EXISTS \(SELECT (\w+)\.id FROM tarefas AS \1 WHERE \1\.campanha_id = "
                          r"tarefas\.campanha_id AND \1\.lead_id = tarefas\.lead_id ", do_whatsapp)) == 2, do_whatsapp


def _rodadas_do_email(filas, monkeypatch, quantas: int) -> None:
    """Rodadas do relógio com o intervalo de 3 a 4 minutos ligado, cada uma já depois do intervalo da anterior."""
    monkeypatch.setattr(config, "ESPACAR_ENVIOS", True)
    for _ in range(quantas):
        gravar_config(filas.db, "proximo_envio_automatico:email", "")
        campanhas.processar_fila(filas.db)


def test_o_endereco_recusado_tambem_gasta_a_vez_da_marca(filas, marcas, monkeypatch):
    """Vários endereços que não existem, um atrás do outro, na MS: cada um gasta o intervalo da plataforma, então a vez
    seguinte é do Grupo Certy."""
    da_ms = _esperando(filas.db, marcas.ms, "Endereço que não existe", "email", 3, "08:01")
    _esperando(filas.db, marcas.certy, "Endereço bom", "email", 1, "09:01")
    sair = campanhas._enviar_email_da_tarefa

    def enviar(db, t, *a, **k):
        if t.tenant_id == marcas.ms:
            t.status = "cancelada"
            return campanhas.DESTINATARIO_RECUSADO
        return sair(db, t, *a, **k)

    monkeypatch.setattr(campanhas, "_enviar_email_da_tarefa", enviar)
    _rodadas_do_email(filas, monkeypatch, 2)
    assert filas.saiu == ["Endereço bom"] and [t.status for t in da_ms] == ["cancelada", "pendente", "pendente"]


def _senha_com_acento(db, t):
    """O servidor de e-mail nem chega a ver."""
    "ação".encode("ascii")


def _registro_recusado(db, t):
    """O e-mail saiu e o banco não aceitou o registro: até desfazer, a sessão não grava mais nada."""
    t.status = "feita"
    db.execute(insert(Lead).values(id=t.lead_id, empresa="Já existe", tenant_id=t.tenant_id))


def _ultimo_registro_recusado(db, t):
    """O e-mail saiu e o último registro dele ainda não foi para o banco, que só vai recusar depois."""
    db.add(Historico(tipo="contato", canal="email", descricao="Sem o lead", tenant_id=t.tenant_id))


@pytest.mark.parametrize("falhar, nome, o_que_fazer", (
    (_senha_com_acento, "UnicodeEncodeError", "Confira o endereço e a senha da conta de e-mail."),
    (_registro_recusado, "IntegrityError", "Avise quem cuida do sistema."),
    (_ultimo_registro_recusado, "IntegrityError", "Avise quem cuida do sistema.")),
    ids=("senha-com-acento", "erro-do-banco", "erro-do-banco-no-fim"))
def test_o_erro_inesperado_num_email_para_so_a_conta_dele_e_nao_insiste_nele(filas, marcas, monkeypatch, falhar, nome,
                                                                             o_que_fazer):
    """A conta da MS dá um erro que não é recusa do servidor de e-mail: ela espera os 4 minutos entre dois e-mails, quem
    cuida dela é avisado, e os e-mails do Grupo Certy saem. O e-mail que deu erro pode ter saído, então ele não volta
    logo: quando a conta tenta de novo, a vez é da empresa seguinte."""
    da_ms = _esperando(filas.db, marcas.ms, "Conta com erro", "email", 2, "08:01")
    do_certy = _esperando(filas.db, marcas.certy, "Conta em ordem", "email", 2, "09:01")
    sair, tentados, avisos = campanhas._enviar_email_da_tarefa, [], []
    relogio = agora().replace(hour=9, minute=0)  # perto da meia-noite, a espera da empresa acabaria: ela é por dia

    def enviar(db, t, *a, **k):
        if t.tenant_id == marcas.ms:
            tentados.append(t.id)
            falhar(db, t)
        return sair(db, t, *a, **k)

    monkeypatch.setattr(campanhas, "agora", lambda: relogio)
    monkeypatch.setattr(campanhas, "conta_do_toque", lambda db, t, u=None: t.tenant_id)
    monkeypatch.setattr(campanhas, "_chave_pausa", lambda conta: f"fila_email_pausada_ate:teste{conta}")
    monkeypatch.setattr(campanhas.contas_email, "chave", str)
    monkeypatch.setattr(campanhas, "_avisar_caixa_com_erro", lambda db, t, conta, erro: avisos.append((conta, erro)))
    monkeypatch.setattr(campanhas, "_enviar_email_da_tarefa", enviar)
    _rodadas_do_email(filas, monkeypatch, 3)
    assert [t.status for t in do_certy] == ["feita", "feita"] and tentados == [da_ms[0].id]
    assert avisos == [(marcas.ms, f"erro inesperado ({nome}). {o_que_fazer}")]
    assert nome in da_ms[0].resultado
    assert [(t.status, t.data, t.hora) for t in da_ms] == [("pendente", ONTEM, "08:01")] * 2
    relogio += timedelta(minutes=3)
    _rodadas_do_email(filas, monkeypatch, 1)
    assert tentados == [da_ms[0].id]
    relogio += timedelta(minutes=1)  # passou a espera da conta
    _rodadas_do_email(filas, monkeypatch, 1)
    assert tentados == [t.id for t in da_ms]


def _emails_no_relogio(filas, monkeypatch, minutos, da_erro) -> list[tuple[int, int]]:
    """Uma rodada da fila de e-mail em cada um dos `minutos` depois das 9h de hoje (de agora em diante, um teste rodado à
    noite passaria da meia-noite, e a espera das empresas com erro é por dia). `da_erro`: diz se a tentativa (o minuto, o
    toque) dá um erro inesperado. Devolve as tentativas: (o minuto, o id do toque)."""
    inicio = agora().replace(hour=9, minute=0, second=0, microsecond=0)
    tentados, sair = [], campanhas._enviar_email_da_tarefa

    def enviar(db, t, *a, **k):
        tentados.append((minuto, t.id))
        if da_erro(minuto, t):
            _senha_com_acento(db, t)
        return sair(db, t, *a, **k)

    monkeypatch.setattr(campanhas, "agora", lambda: inicio + timedelta(minutes=minuto))
    monkeypatch.setattr(campanhas, "_avisar_caixa_com_erro", lambda *a: None)
    monkeypatch.setattr(campanhas, "_enviar_email_da_tarefa", enviar)
    for minuto in minutos:
        _rodadas_do_email(filas, monkeypatch, 1)
    return tentados


def test_o_email_que_deu_erro_sai_no_mesmo_dia_e_antes_do_toque_seguinte(filas, marcas, monkeypatch):
    """Dois e-mails de ontem para a mesma empresa, com o WhatsApp dela ainda sem sair. O primeiro dá um erro que passa
    logo: a empresa toda espera 30 minutos e é ele que sai, sem mudar de dia (o e-mail de hoje espera o WhatsApp)."""
    primeiro = _esperando(filas.db, marcas.ms, "Empresa nova", "email", 1, "08:01")[0]
    filas.db.get(Campanha, primeiro.campanha_id).tipo = "empresas_novas"
    mesma = {"tipo": "prospeccao", "lead_id": primeiro.lead_id, "campanha_id": primeiro.campanha_id, "data": ONTEM,
             "status": "pendente", "mensagem": "Olá!", "tenant_id": marcas.ms}
    seguinte = Tarefa(canal="email", hora="09:01", **mesma)
    filas.db.add_all([Tarefa(canal="whatsapp", hora="07:01", **mesma), seguinte])
    filas.db.commit()
    falhas = ["uma vez só"]
    tentados = _emails_no_relogio(filas, monkeypatch, (0, 4, 29, 30), lambda minuto, t: falhas and falhas.pop())
    assert tentados == [(0, primeiro.id), (30, primeiro.id)]  # a conta já podia enviar aos 4 minutos
    assert (primeiro.status, primeiro.data, seguinte.status) == ("feita", ONTEM, "pendente")


def test_os_emails_que_sempre_dao_erro_nao_travam_os_outros_da_conta(filas, marcas, monkeypatch):
    """Duas empresas cujo e-mail dá erro toda vez, na frente de outras da mesma conta: depois do primeiro erro elas vão
    para o fim da fila, e só voltam a tentar quando não há outro para sair. No dia seguinte, a ordem é a de sempre."""
    a, b = (t.id for t in _esperando(filas.db, marcas.ms, "Sempre com erro", "email", 2, "08:01"))
    boas = [t.id for t in _esperando(filas.db, marcas.ms, "Em ordem", "email", 3, "09:01")]
    amanha = 24 * 60
    tentados = _emails_no_relogio(filas, monkeypatch, (0, 4, 8, 34, 38, 42, 46, 50, amanha),
                                  lambda minuto, t: t.id not in boas)
    assert tentados == [(0, a), (4, b), (8, boas[0]), (34, boas[1]), (38, boas[2]), (42, a), (46, b), (amanha, a)]


def test_a_conta_que_dava_erro_volta_logo_depois_de_corrigida(filas, marcas, monkeypatch):
    """A senha errada dá erro em todos os e-mails da conta por duas horas: corrigida, eles saem em seguida, sem esperar o
    tempo que o problema durou."""
    a, b, c = (t.id for t in _esperando(filas.db, marcas.ms, "Conta com erro", "email", 3, "08:01"))
    tentados = _emails_no_relogio(filas, monkeypatch, range(0, 141, 4), lambda minuto, t: minuto < 120)
    assert [vez for vez in tentados if vez[0] >= 120] == [(128, a), (132, b), (136, c)]


def _conta_com_problema(monkeypatch, ar: int, erro) -> list[int]:
    """A conta oficial da marca `ar` dá `erro` em todo aviso (ou o erro que a função `erro` dá com ele). Devolve os avisos
    que tentaram sair por ela."""
    tentados, sair = [], whatsapp_oficial.enviar_toque

    def enviar(db, t, usuario, pode_pedir_arte=True):
        if t.tenant_id == ar:
            tentados.append(t.id)
            raise erro(db, t) if callable(erro) else erro
        return sair(db, t, usuario, pode_pedir_arte)

    monkeypatch.setattr(whatsapp_oficial, "enviar_toque", enviar)
    return tentados


@pytest.mark.parametrize("erro", (
    whatsapp_oficial.EnvioOficialRecusado("A API oficial ainda não está pronta: teste a conexão da API oficial."),
    whatsapp_oficial.EnvioOficialRecusado("Error validating access token: Session has expired"),
    whatsapp_oficial.EnvioOficialRecusado("A Meta recusou: Business Account locked", 131031)),
    ids=("sem-o-teste", "token-vencido", "conta-bloqueada"))
def test_o_problema_na_conta_oficial_de_uma_marca_para_so_a_fila_dela(filas, marcas, monkeypatch, erro):
    """A conta da MS com problema: ela para de tentar nesta rodada, com os avisos esperando na mesma hora; os do Grupo
    Certy saem."""
    da_ms = _esperando(filas.db, marcas.ms, "Conta com problema", "whatsapp_oficial", 3, "08:01")
    do_certy = _esperando(filas.db, marcas.certy, "Conta boa", "whatsapp_oficial", 2, "09:01")
    tentados = _conta_com_problema(monkeypatch, marcas.ms, erro)
    feito = whatsapp_oficial.processar_fila(filas.db)
    assert filas.saiu == ["Conta boa", "Conta boa"] and {t.status for t in do_certy} == {"feita"}
    assert len(tentados) == 1 and feito["recusados"] == 1  # não insiste na conta com problema
    assert {(t.status, t.data, t.hora) for t in da_ms} == {("pendente", ONTEM, "08:01")}


def test_sem_conexao_com_a_meta_a_fila_tenta_um_aviso_por_marca(filas, marcas, monkeypatch):
    """Cada tentativa sem resposta pode levar 30 segundos. O aviso que tentou fica para daqui a 30 minutos (ele pode ter
    chegado), e os outros da marca esperam a próxima rodada na mesma hora."""
    da_ms = _esperando(filas.db, marcas.ms, "Sem conexão", "whatsapp_oficial", 3, "08:01")
    _esperando(filas.db, marcas.certy, "Com conexão", "whatsapp_oficial", 1, "09:01")
    tentados = _conta_com_problema(monkeypatch, marcas.ms,
                                   whatsapp_oficial.EnvioOficialRecusado(whatsapp_oficial.whatsapp_cloud.SEM_CONEXAO))
    whatsapp_oficial.processar_fila(filas.db)
    assert filas.saiu == ["Com conexão"] and tentados == [da_ms[0].id]
    assert da_ms[0].data >= date.today() and {(t.data, t.hora) for t in da_ms[1:]} == {(ONTEM, "08:01")}


def _erro_comum(db, t):
    """Depois de o aviso já ter mudado: sem desfazer, ele ficaria como enviado."""
    t.status = "feita"
    return ValueError("um erro que ninguém esperava")


def _erro_do_banco(db, t):
    """O banco recusa o registro: até desfazer, a sessão não faz mais nada, de marca nenhuma."""
    t.status = "feita"
    db.add(Tarefa(tipo="prospeccao", lead_id=987654321, status="feita", data=ONTEM, tenant_id=t.tenant_id))
    db.flush()


@pytest.mark.parametrize("quem_primeiro", ("ms", "certy"))
@pytest.mark.parametrize("falhar, nome", ((_erro_comum, "ValueError"), (_erro_do_banco, "IntegrityError")),
                         ids=("erro-comum", "erro-do-banco"))
def test_o_erro_inesperado_na_conta_oficial_de_uma_marca_nao_para_nem_repete_os_da_outra(filas, marcas, monkeypatch,
                                                                                         falhar, nome, quem_primeiro):
    """Um erro que não é uma recusa da Meta, na conta da MS, antes ou depois da vez do Grupo Certy: os avisos dele saem e
    ficam registrados (o cliente não recebe de novo na rodada seguinte). O que deu erro na MS só tenta de novo daqui a 30
    minutos (ele pode ter saído), e os outros dela continuam na mesma hora."""
    outra = {"ms": marcas.certy, "certy": marcas.ms}[quem_primeiro]
    gravar_config(filas.db, "revezamento:whatsapp_oficial", {str(outra): "2026-01-02T08:00:00"})
    do_certy = _esperando(filas.db, marcas.certy, "Conta em ordem", "whatsapp_oficial", 2, "08:01")
    da_ms = _esperando(filas.db, marcas.ms, "Conta com erro", "whatsapp_oficial", 2, "08:01")
    tentados = _conta_com_problema(monkeypatch, marcas.ms, falhar)
    feito = whatsapp_oficial.processar_fila(filas.db)
    assert feito["enviados"] == 2 and feito["sairam"] == {marcas.certy}
    assert {ar: type(erro).__name__ for ar, erro in feito["inesperados"].items()} == {marcas.ms: nome}
    assert [t.status for t in do_certy] == ["feita", "feita"] and tentados == [da_ms[0].id]
    assert da_ms[0].status == "pendente" and da_ms[0].data >= date.today() and nome in da_ms[0].resultado
    assert (da_ms[1].status, da_ms[1].data, da_ms[1].hora) == ("pendente", ONTEM, "08:01")
    whatsapp_oficial.processar_fila(filas.db)
    assert filas.saiu == ["Conta em ordem"] * 2 and tentados == [t.id for t in da_ms]


@pytest.mark.parametrize("na_ms", ("erro", "arte"))
def test_o_erro_numa_marca_nao_desfaz_o_que_a_rodada_ja_guardou_de_outra(filas, marcas, monkeypatch, na_ms):
    """A rodada começa pela MS e o erro do Grupo Certy vem depois: ficam os 30 minutos de espera do aviso que também deu
    erro na MS, ou o pedido da arte dele."""
    da_ms, = _esperando(filas.db, marcas.ms, "Primeira da rodada", "whatsapp_oficial", 1, "08:01")
    do_certy, = _esperando(filas.db, marcas.certy, "Com erro depois", "whatsapp_oficial", 1, "09:01")

    def enviar(db, t, usuario, pode_pedir_arte=True):
        if t is da_ms and na_ms == "arte":
            whatsapp_oficial.pedir_arte(db, t, {})
            raise whatsapp_oficial.EsperandoArte("A arte está sendo desenhada.")
        raise _erro_comum(db, t)

    monkeypatch.setattr(whatsapp_oficial, "enviar_toque", enviar)
    whatsapp_oficial.processar_fila(filas.db)
    assert do_certy.status == "pendente" and do_certy.data >= date.today()
    pedidos = filas.db.execute(select(func.count(ComandoWhatsApp.id)).where(ComandoWhatsApp.tarefa_id == da_ms.id)).scalar()
    assert (pedidos, da_ms.data >= date.today()) == ((1, False) if na_ms == "arte" else (0, True))


# o que as filas conferem antes de mandar e, no WhatsApp, o envio: (a fila, onde está a função, o nome dela)
ANTES_DO_ENVIO = {
    "email-feriado": ("email", feriados, "adiar_se_feriado"),
    "email-renovacao": ("email", renovacao, "ajustar_a_etapa"),
    "email-conta": ("email", campanhas, "conta_do_toque"),
    "whatsapp-numero": ("whatsapp", campanhas, "_numero_do_envio"),
    "whatsapp-feriado": ("whatsapp", feriados, "adiar_se_feriado"),
    "whatsapp-renovacao": ("whatsapp", renovacao, "ajustar_a_etapa"),
    "whatsapp-envio": ("whatsapp", sdr, "enviar_whatsapp_conectado"),
}


def _erro_ao_conferir(monkeypatch, onde: str, falhar, com_erro) -> list[int]:
    """Um erro inesperado em `onde` (ANTES_DO_ENVIO) nos toques em que `com_erro` diz sim. Devolve os que passaram por lá."""
    _, modulo, nome = ANTES_DO_ENVIO[onde]
    passaram, de_verdade = [], getattr(modulo, nome)

    def conferir(db, *a, **k):
        t = k.get("tarefa") or a[0]
        passaram.append(t.id)
        if com_erro(t):
            raise falhar(db, t)
        return de_verdade(db, *a, **k)

    monkeypatch.setattr(modulo, nome, conferir)
    return passaram


@pytest.mark.parametrize("quem_primeiro", ("ms", "certy"))
@pytest.mark.parametrize("falhar, nome", ((_erro_comum, "ValueError"), (_erro_do_banco, "IntegrityError")),
                         ids=("erro-comum", "erro-do-banco"))
@pytest.mark.parametrize("onde", ANTES_DO_ENVIO)
def test_o_erro_inesperado_antes_do_envio_numa_marca_nao_para_a_fila_das_outras(filas, marcas, monkeypatch, onde, falhar,
                                                                                nome, quem_primeiro):
    """Um erro ao conferir o feriado, a etapa da Renovação ou por onde sai um toque da MS, antes ou depois da vez do Grupo
    Certy: os dele saem, uma vez só. O da MS continua como estava e espera meia hora; a rodada seguinte dela é do próximo."""
    fila = ANTES_DO_ENVIO[onde][0]
    rodar = FILAS[fila][0]
    outra = {"ms": marcas.certy, "certy": marcas.ms}[quem_primeiro]
    gravar_config(filas.db, f"revezamento:{fila}", {str(outra): "2026-01-02T08:00:00"})
    do_certy = _esperando(filas.db, marcas.certy, "Marca em ordem", fila, 2, "08:01")
    da_ms = _esperando(filas.db, marcas.ms, "Marca com erro", fila, 2, "08:01")
    ids = [t.id for t in da_ms]
    passaram = _erro_ao_conferir(monkeypatch, onde, falhar, lambda t: t.tenant_id == marcas.ms)
    feito = rodar(filas.db)
    assert [t.status for t in do_certy] == ["feita", "feita"] and [i for i in passaram if i in ids] == ids[:1]
    assert feito["enviados"] == 2 and feito["sairam"] == {marcas.certy}
    assert {ar: type(erro).__name__ for ar, erro in feito["inesperados"].items()} == {marcas.ms: nome}
    assert [(t.status, t.data, t.hora) for t in da_ms] == [("pendente", ONTEM, "08:01")] * 2
    assert nome in da_ms[0].resultado and not da_ms[1].resultado
    rodar(filas.db)
    assert filas.saiu == ["Marca em ordem"] * 2 and [i for i in passaram if i in ids] == ids


@pytest.mark.parametrize("onde", ("email-conta", "whatsapp-feriado"))
def test_os_toques_que_sempre_dao_erro_antes_do_envio_vao_para_o_fim_da_fila(filas, marcas, monkeypatch, onde):
    """Duas empresas na frente que dão erro toda vez: cada uma gasta uma rodada da marca e só volta a tentar meia hora
    depois, quando não houver outra para sair. No dia seguinte, a ordem é a de sempre."""
    fila, inicio = ANTES_DO_ENVIO[onde][0], agora().replace(hour=10, minute=0)
    com_erro = [t.id for t in _esperando(filas.db, marcas.ms, "Sempre com erro", fila, 2, "08:01")]
    boas = [t.id for t in _esperando(filas.db, marcas.ms, "Em ordem", fila, 3, "09:01")]
    passaram, tentados = _erro_ao_conferir(monkeypatch, onde, _erro_comum, lambda t: t.id in com_erro), []
    monkeypatch.setattr(campanhas, "agora", lambda: inicio + timedelta(minutes=minuto))
    for minuto in (0, 1, 2, 3, 30, 31, 32, 24 * 60):
        passaram.clear()
        FILAS[fila][0](filas.db, maximo=1)
        tentados += [(minuto, i) for i in passaram if i in com_erro + boas]
    (a, b), (c, d, e) = com_erro, boas
    assert tentados == [(0, a), (1, b), (2, c), (3, d), (30, e), (31, a), (32, b), (24 * 60, a)]


def test_o_erro_antes_do_envio_numa_marca_nao_desfaz_a_espera_da_outra(filas, marcas, monkeypatch):
    """O e-mail da MS deu erro no envio e pode ter saído: ele não vai de novo na rodada seguinte, mesmo com o erro de um
    do Grupo Certy logo depois do dele."""
    da_ms, = _esperando(filas.db, marcas.ms, "Pode ter saído", "email", 1, "08:01")
    do_certy, = _esperando(filas.db, marcas.certy, "Nem chegou a sair", "email", 1, "09:01")
    enviados = []

    def enviar(db, t, *a, **k):
        enviados.append(t.id)
        _senha_com_acento(db, t)

    monkeypatch.setattr(campanhas, "_enviar_email_da_tarefa", enviar)
    monkeypatch.setattr(campanhas, "_avisar_caixa_com_erro", lambda *a: None)
    passaram = _erro_ao_conferir(monkeypatch, "email-conta", _erro_comum, lambda t: t is do_certy)
    for _ in range(3):
        campanhas.processar_fila(filas.db)
    assert enviados == [da_ms.id] and passaram == [da_ms.id, do_certy.id]
    assert "UnicodeEncodeError" in da_ms.resultado and "ValueError" in do_certy.resultado


@pytest.fixture()
def calendarios(contas_oficiais, filas, marcas, monkeypatch):
    """O calendário da Renovação pelo número oficial nas duas marcas, só com os pedidos que o teste puser. `pedir(marca,
    o que falta sair)`: o "a_enviar" espera o calendário, e o "marcado", a confirmação. `chegou`: os telefones que
    receberam alguma mensagem, na ordem. A Meta é de mentira."""
    db, chegou = filas.db, []
    db.execute(delete(AgendamentoOficial))
    contas = {c.tenant_id: c for c in db.execute(select(ContaWhatsAppOficial)).scalars()}
    for conta in contas.values():
        conta.flow_agenda_id = "flow-de-teste"

    def pedir(ar: int, situacao: str) -> AgendamentoOficial:
        numero = db.execute(select(func.count(AgendamentoOficial.id))).scalar()
        ag = AgendamentoOficial(tenant_id=ar, conta_id=contas[ar].id, usuario_id=marcas.ms_admin.id, situacao=situacao,
                                telefone=f"8199{ar}77{numero:04d}", token=f"agenda:teste-{numero}")
        if situacao == "marcado":
            ag.dia, ag.hora, ag.marcado_em = date.today(), "10:00", agora()
        db.add(ag)
        db.commit()
        return ag

    def mandar(numero, token, telefone, *a, **k) -> str:
        chegou.append(telefone)
        return f"wamid.{telefone}.{len(chegou)}"

    monkeypatch.setattr(whatsapp_oficial, "dados_do_calendario", lambda db, pessoa: {"horarios": []})
    monkeypatch.setattr(whatsapp_oficial.whatsapp_cloud, "enviar_flow", mandar)
    monkeypatch.setattr(whatsapp_oficial.whatsapp_cloud, "enviar_texto_por", mandar)
    return SimpleNamespace(db=db, pedir=pedir, chegou=chegou)


@pytest.mark.parametrize("quem_primeiro", ("ms", "certy"))
@pytest.mark.parametrize("falhar, nome", ((_erro_comum, "ValueError"), (_erro_do_banco, "IntegrityError")),
                         ids=("erro-comum", "erro-do-banco"))
@pytest.mark.parametrize("situacao", ("a_enviar", "marcado"), ids=("calendario", "confirmacao"))
@pytest.mark.parametrize("onde", ("token", "guardar_conversa"), ids=("antes-do-envio", "depois-do-envio"))
def test_o_erro_inesperado_no_calendario_de_uma_marca_nao_para_nem_repete_os_da_outra(calendarios, marcas, monkeypatch, onde,
                                                                                      situacao, falhar, nome, quem_primeiro):
    """Um erro que não é uma recusa da Meta, na conta da MS, antes ou depois de o cliente receber a mensagem. As do Grupo
    Certy saem, uma vez só. A da MS que já saiu também não vai de novo; a que não saiu tenta três vezes, como na recusa da
    Meta, e a marca passa para a seguinte."""
    ordem = (marcas.ms, marcas.certy) if quem_primeiro == "ms" else (marcas.certy, marcas.ms)
    pedidos = {ar: [calendarios.pedir(ar, situacao) for _ in range(2)] for ar in ordem}
    telefones = {ar: [ag.telefone for ag in pedidos[ar]] for ar in ordem}
    de_verdade = getattr(whatsapp_oficial, onde)

    def dar_erro(*a, **k):
        conta = next(c for c in a if isinstance(c, ContaWhatsAppOficial))
        if conta.tenant_id == marcas.ms:
            raise falhar(calendarios.db, conta)
        return de_verdade(*a, **k)

    monkeypatch.setattr(whatsapp_oficial, onde, dar_erro)
    feito = whatsapp_oficial.processar_agendamentos(calendarios.db)
    assert feito["sairam"] == {marcas.certy} and feito["calendarios"] + feito["confirmacoes"] == 2
    assert {ar: type(erro).__name__ for ar, erro in feito["inesperados"].items()} == {marcas.ms: nome}
    for _ in range(9):
        whatsapp_oficial.processar_agendamentos(calendarios.db)
    chegou = {ar: [fone for fone in calendarios.chegou if fone in telefones[ar]] for ar in ordem}
    assert chegou == {marcas.certy: telefones[marcas.certy], marcas.ms: telefones[marcas.ms] if onde != "token" else []}
    enviado = [("enviado", True) if situacao == "a_enviar" else ("marcado", True)] * 2
    como_ficou = {ar: [(ag.situacao, bool(ag.enviado_em or ag.confirmado_em)) for ag in pedidos[ar]] for ar in ordem}
    desistiu = [("erro", False) if situacao == "a_enviar" else ("marcado", True)] * 2
    assert como_ficou == {marcas.certy: enviado, marcas.ms: enviado if onde != "token" else desistiu}
    assert [ag.tentativas for ag in pedidos[marcas.ms]] == ([3, 3] if onde == "token" else [0, 0])


def test_o_erro_num_pedido_deixa_os_outros_da_marca_para_a_rodada_seguinte(calendarios, marcas, monkeypatch):
    """Na rodada do erro, o segundo pedido da MS nem tenta: ele não gasta uma das três tentativas dele com um problema que
    pode ser da conta. Cada pedido sai com a configuração da marca dele."""
    da_ms = [calendarios.pedir(marcas.ms, "a_enviar") for _ in range(2)]
    do_certy = calendarios.pedir(marcas.certy, "a_enviar")
    passaram = []

    def token(conta):
        passaram.append((conta.tenant_id, calendarios.db.info.get("ar_config")))
        if conta.tenant_id == marcas.ms:
            raise ValueError("um erro que ninguém esperava")
        return "token-de-teste"

    monkeypatch.setattr(whatsapp_oficial, "token", token)
    whatsapp_oficial.processar_agendamentos(calendarios.db)
    assert passaram == [(marcas.ms, marcas.ms), (marcas.certy, marcas.certy)]
    assert [ag.tentativas or 0 for ag in da_ms] == [1, 0] and do_certy.situacao == "enviado"


def test_os_muitos_pedidos_de_uma_marca_nao_seguram_o_calendario_da_outra(calendarios, marcas):
    """A MS tem mais pedidos esperando do que cabe na rodada, todos antes do único do Grupo Certy: ele sai na primeira."""
    da_ms = [calendarios.pedir(marcas.ms, "a_enviar").telefone for _ in range(5)]
    do_certy = calendarios.pedir(marcas.certy, "marcado").telefone
    whatsapp_oficial.processar_agendamentos(calendarios.db, maximo=3)
    assert calendarios.chegou == [da_ms[0], do_certy, da_ms[1]]


@pytest.fixture()
def pela_meta(contas_oficiais, filas, marcas, monkeypatch):
    """Três avisos da Renovação esperando em cada marca, com o envio de verdade até a Meta, que é imitada: ela recebe os
    do Grupo Certy e responde aos da MS com o que `responder` mandar. `chamadas`: quantos avisos chegaram a ela."""
    monkeypatch.setattr(whatsapp_oficial, "enviar_toque", ENVIAR_PELA_META)
    monkeypatch.setattr(renovacao, "fora_do_horario", lambda db, *a, **k: "")
    monkeypatch.setattr(renovacao, "arte_do_toque", lambda db, t: None)
    avisos = {ar: [_aviso(filas.db, ar, f"9500880{ar}{i}", f"(81) 9{ar}88{i}-5500", ONTEM) for i in range(3)]
              for ar in (marcas.ms, marcas.certy)}
    for t in avisos[marcas.ms] + avisos[marcas.certy]:
        filas.db.get(Campanha, t.campanha_id).envio_oficial = True
    filas.db.commit()
    caso = SimpleNamespace(db=filas.db, avisos=avisos, chamadas=Counter(), responder=None)

    def pedir(metodo, url, **kw):
        assert url.endswith("/messages"), url
        da_ms = f"/{NUMERO_ID}/" in url
        caso.chamadas[marcas.ms if da_ms else marcas.certy] += 1
        return caso.responder() if da_ms else _Resposta({"messages": [{"id": f"wamid.{sum(caso.chamadas.values())}"}]})

    monkeypatch.setattr(whatsapp_oficial.whatsapp_cloud.httpx, "request", pedir)
    return caso


def _recusa_da_meta(codigo: int):
    return lambda: _Resposta({"error": {"message": f"(#{codigo}) Recusado pela Meta", "code": codigo}}, 400)


def _sem_resposta():
    raise whatsapp_oficial.whatsapp_cloud.httpx.ConnectError("sem rede")


@pytest.mark.parametrize("responder, tentativas", (
    (_recusa_da_meta(131031), 1), (_recusa_da_meta(131042), 1), (_recusa_da_meta(130429), 1), (_recusa_da_meta(80007), 1),
    (_sem_resposta, 1), (_recusa_da_meta(131026), 3)),
    ids=("bloqueada", "pagamento", "limite-de-envio", "limite-da-conta", "sem-conexao", "so-este-telefone"))
def test_o_erro_que_a_meta_devolve_para_a_fila_da_marca_se_for_da_conta(pela_meta, marcas, responder, tentativas):
    """O código da Meta chega até a fila: o que é da conta inteira para os avisos da MS no primeiro; o que é de um
    telefone (131026) não para os outros. Os do Grupo Certy saem sempre."""
    pela_meta.responder = responder
    feito = whatsapp_oficial.processar_fila(pela_meta.db)
    assert feito["enviados"] == 3 and pela_meta.chamadas == {marcas.ms: tentativas, marcas.certy: 3}
    assert {t.status for t in pela_meta.avisos[marcas.ms]} == {"pendente"}


def test_disparar_campanha_para_no_primeiro_aviso_se_o_problema_e_da_conta(pela_meta, marcas):
    pela_meta.responder = _recusa_da_meta(131031)
    da_ms = pela_meta.avisos[marcas.ms]
    camp = pela_meta.db.get(Campanha, da_ms[0].campanha_id)
    for t in da_ms:
        t.campanha_id, t.data = camp.id, date.today()
        pela_meta.db.get(Certificado, t.certificado_id).campanha_id = camp.id
    pela_meta.db.commit()
    feito = campanhas.disparar(pela_meta.db, camp, pela_meta.db.get(Usuario, marcas.ms_admin.id), "whatsapp")
    assert "131031" in feito["parou"] and pela_meta.chamadas == {marcas.ms: 1}


@pytest.mark.parametrize("motivo", ("horario-de-envio", "horario-da-renovacao", "feriado", "pediu-sair"))
def test_cada_aviso_pela_api_oficial_segue_as_regras_da_marca_dele(pela_meta, marcas, monkeypatch, motivo):
    """Uma quarta-feira, às 10:30: a MS só envia depois do meio-dia, está de feriado, ou os clientes dela pediram SAIR. Os
    do Grupo Certy, que já pode enviar, saem."""
    dez_e_meia = datetime(2026, 12, 9, 10, 30)
    if motivo == "horario-de-envio":
        monkeypatch.setattr(mensagens, "dentro_do_horario", DENTRO_DO_HORARIO)
        monkeypatch.setattr(mensagens, "agora", lambda: dez_e_meia)
        for ar, inicio in ((marcas.ms, "12:00"), (marcas.certy, "08:00")):
            gravar_config_da_ar(pela_meta.db, ar, "horario_envio_inicio", inicio)
            gravar_config_da_ar(pela_meta.db, ar, "horario_envio_fim", "18:00")
    elif motivo == "horario-da-renovacao":
        monkeypatch.setattr(renovacao, "fora_do_horario", FORA_DO_HORARIO)
        monkeypatch.setattr(renovacao, "agora", lambda: dez_e_meia)
        for ar, inicio in ((marcas.ms, "12:00"), (marcas.certy, "08:00")):
            gravar_config_da_ar(pela_meta.db, ar, "renov_hora_inicio", inicio)
    elif motivo == "feriado":
        monkeypatch.setattr(feriados, "adiar_se_feriado", lambda db, t: t.tenant_id == marcas.ms)
    else:
        for t in pela_meta.avisos[marcas.ms]:
            t.lead.opt_out = True
    pela_meta.db.commit()
    whatsapp_oficial.processar_fila(pela_meta.db)
    assert pela_meta.chamadas == {marcas.certy: 3}
    assert {t.status for t in pela_meta.avisos[marcas.certy]} == {"feita"}


@pytest.mark.parametrize("rotina, modulo, funcao, nome", (
    ("fila_email", campanhas, "processar_fila", "fila de e-mails"),
    ("fila_whatsapp", campanhas, "processar_fila_whatsapp", "fila do WhatsApp"),
    ("fila_whatsapp_oficial", whatsapp_oficial, "processar_fila", "fila dos avisos pela API oficial do WhatsApp"),
    ("agenda_whatsapp_oficial", whatsapp_oficial, "processar_agendamentos", "agenda da Renovação pela API oficial do WhatsApp")),
    ids=("email", "whatsapp", "whatsapp_oficial", "calendario"))
def test_o_erro_repetido_de_uma_fila_e_um_aviso_por_marca_ate_ela_voltar_a_enviar(marcas, monkeypatch, rotina, modulo, funcao,
                                                                                  nome):
    """Três tentativas com erro nos envios do Grupo Certy, com os da MS saindo: um e-mail só, para o Admin Master e os
    administradores do Grupo Certy, os mesmos que veem o problema em Configurações. A rodada em que nenhum envio dele
    tentou não conta como erro nem como conserto. Ele se resolve quando sai um da marca; se ela passa dias sem nenhum
    tentar, some da lista sem dizer que voltou ao normal."""
    # só o teste conta: o relógio do sistema (main._relogio) roda de minuto em minuto durante os testes, em outra thread
    monkeypatch.setattr(alertas, "ligado", lambda: threading.current_thread() is threading.main_thread())
    monkeypatch.setattr(alertas, "conferir_licencas", lambda db: None)
    rodada = {"enviados": 0, "calendarios": 0, "confirmacoes": 0, "sairam": set(), "inesperados": {}}
    monkeypatch.setattr(modulo, funcao, lambda db: rodada)
    emails, relogio = [], [agora()]
    monkeypatch.setattr(alertas, "agora", lambda: relogio[0])
    monkeypatch.setattr(alertas, "_avisar", lambda db, assunto, corpo, link, ar=None, todos=False: emails.append(
        (assunto, set(alertas.destinatarios(db, ar, todos)))) or True)

    def rodadas(quantas: int, sairam=(), com_erro=()) -> list[str]:
        """Os e-mails sobre a fila que saíram em `quantas` rodadas, com a conferência dos avisos em cada uma."""
        emails.clear()
        rodada.update(sairam=set(sairam), inesperados={ar: ValueError("um erro que ninguém esperava") for ar in com_erro})
        for _ in range(quantas):
            relogio[0] += timedelta(minutes=1)
            rotinas._passo(rotina, getattr(rotinas, f"_{rotina}"))
            alertas.verificar()
        emails[:] = [(assunto, quem) for assunto, quem in emails if nome in assunto]
        assert not [quem for _, quem in emails if marcas.certy_admin.email not in quem or marcas.ms_admin.email in quem]
        return [assunto for assunto, _ in emails]

    def abertos() -> list[bool]:
        """O problema está aberto em Configurações para quem é do Grupo Certy, para quem é da MS e para o Admin Master?"""
        with sessao() as db:
            return [titulo in {p["titulo"] for p in alertas.ativos(db, ar)} for ar in (marcas.certy, marcas.ms, None)]

    titulo = f"Erro repetido na {nome} do Grupo Certy"
    try:
        assert rodadas(2, sairam=[marcas.ms], com_erro=[marcas.certy]) == []
        assert rodadas(10, sairam=[marcas.ms]) == []  # os avisos dela esperam a meia hora
        assert rodadas(5, sairam=[marcas.ms], com_erro=[marcas.certy]) == [f"⚠️ {titulo}"]
        assert rodadas(20) == [] and abertos() == [True, False, True]  # ninguém tentou: o problema continua aberto
        assert rodadas(2, sairam=[marcas.certy]) == [f"✅ Resolvido: {titulo}"] and not any(abertos())
        assert rodadas(3, com_erro=[marcas.certy]) == [f"⚠️ {titulo}"]
        relogio[0] += alertas.CAIXA_ESQUECIDA
        assert rodadas(1) == [] and not any(abertos())  # nada mais tenta sair (ex.: a campanha acabou)
        assert rodadas(2, com_erro=[marcas.certy]) == []  # e a conta recomeça
    finally:
        with sessao() as db:
            gravar_config(db, alertas.FALHAS, {})
            gravar_config(db, alertas.ESTADO, {})


def test_toda_rotina_do_relogio_tem_nome_nos_avisos():
    passos = set(re.findall(r'_passo\("(\w+)"', inspect.getsource(rotinas.rodada)))
    assert "fila_whatsapp_oficial" in passos and passos <= set(alertas.NOMES_ROTINAS)


def test_cada_marca_pede_as_suas_artes_na_mesma_rodada(filas, marcas, monkeypatch):
    """Muitos avisos da MS esperando a arte: ela pede até o limite dela, e o Grupo Certy pede a dele também."""
    _esperando(filas.db, marcas.ms, "Arte da MS", "whatsapp_oficial", whatsapp_oficial.ARTES_POR_RODADA + 3, "08:01")
    _esperando(filas.db, marcas.certy, "Arte do Certy", "whatsapp_oficial", 1, "09:01")
    pediram = Counter()

    def enviar(db, t, usuario, pode_pedir_arte=True):
        pediram[t.tenant_id] += pode_pedir_arte
        raise whatsapp_oficial.EsperandoArte("A arte está sendo desenhada.")

    monkeypatch.setattr(whatsapp_oficial, "enviar_toque", enviar)
    feito = whatsapp_oficial.processar_fila(filas.db)
    assert pediram == {marcas.ms: whatsapp_oficial.ARTES_POR_RODADA, marcas.certy: 1}
    assert feito["esperando_arte"] == whatsapp_oficial.ARTES_POR_RODADA + 4


# ---------------------------------------------------------------- de quem é a tarefa sem vendedor
def _administradores(db, ar: int) -> set[int]:
    return {p.id for p in conexoes.equipe_da_marca(db, ar) if p.perfil == "admin"}


def _admin_master(db) -> int:
    return db.execute(select(Usuario.id).where(Usuario.master.is_(True), Usuario.ativo.is_(True))
                      .order_by(Usuario.id)).scalars().first()


def _tarefa(db, cert: Certificado) -> Tarefa:
    db.flush()
    return db.execute(select(Tarefa).where(Tarefa.certificado_id == cert.id)).scalar_one()


def test_o_vencimento_sem_vendedor_vai_para_um_administrador_da_marca(marcas):
    """A do Grupo Certy, para a administradora dele; a da MS, para o Admin Master, como sempre. Com vendedor da marca, é
    dele. A marca é a do certificado, também quando o parceiro é de outra."""
    with sessao() as db:
        com_vendedor = Parceiro(escritorio="Escritório com vendedora", status="ATIVO", tenant_id=marcas.certy,
                                vendedor_id=marcas.certy_vendedora.id)
        db.add(com_vendedor)
        db.flush()
        certs = {"ms": _certificado(db, marcas.ms, "Sem parceiro da MS", 5),
                 "certy": _certificado(db, marcas.certy, "Sem parceiro do Certy", 5),
                 "certy_parceiro": _certificado(db, marcas.certy, "De parceiro do Certy", 5, marcas.certy_escritorio),
                 "certy_parceiro_da_ms": _certificado(db, marcas.certy, "De parceiro da MS", 5, marcas.ms_escritorio),
                 "certy_vendedora": _certificado(db, marcas.certy, "Com vendedora", 5, com_vendedor.id)}
        vendas_servico.processar_vencimentos(db)
        de_quem = {quem: _tarefa(db, cert).usuario_id for quem, cert in certs.items()}
        assert de_quem["ms"] == _admin_master(db)
        assert de_quem["certy"] in _administradores(db, marcas.certy)
        assert de_quem["certy_parceiro"] == de_quem["certy_parceiro_da_ms"] == de_quem["certy"]
        assert de_quem["certy_vendedora"] == marcas.certy_vendedora.id
        db.rollback()


@pytest.mark.parametrize("vendedor", ("que-saiu", "da-outra-marca", "admin-master"))
def test_o_vendedor_do_parceiro_so_recebe_a_tarefa_se_for_da_marca_e_estiver_ativo(marcas, vendedor):
    with sessao() as db:
        db.get(Usuario, marcas.certy_vendedora.id).ativo = False
        db.get(Parceiro, marcas.certy_escritorio).vendedor_id = {
            "que-saiu": marcas.certy_vendedora.id, "da-outra-marca": marcas.ms_vendedora.id,
            "admin-master": _admin_master(db)}[vendedor]
        cert = _certificado(db, marcas.certy, "Vendedor de fora", 5, marcas.certy_escritorio)
        vendas_servico.processar_vencimentos(db)
        assert _tarefa(db, cert).usuario_id in _administradores(db, marcas.certy)
        db.rollback()


def test_a_tarefa_que_ja_estava_com_alguem_de_fora_passa_para_a_marca(marcas):
    """A de vencimento, na mesma faixa de alerta ou na próxima, e a indicação do Portal. A de quem é da marca continua com
    a pessoa, e a que já foi feita, com quem a fez."""
    with sessao() as db:
        gravar_config_da_ar(db, marcas.certy, "alertas_vencimento", "30,7")
        certs = {quem: _certificado(db, marcas.certy, f"Tarefa antiga: {quem}", 25)
                 for quem in ("mesma faixa", "próxima faixa", "da vendedora", "já feita", "de ninguém")}
        vendas_servico.processar_vencimentos(db)
        tarefas = {quem: _tarefa(db, cert) for quem, cert in certs.items()}
        tarefas["indicação"] = Tarefa(tipo="indicacao", parceiro_id=marcas.certy_escritorio, canal="whatsapp",
                                      data=date.today(), acao="Contatar cliente indicado", tenant_id=marcas.certy)
        db.add(tarefas["indicação"])
        for t in tarefas.values():
            t.usuario_id = _admin_master(db)
        tarefas["da vendedora"].usuario_id = marcas.certy_vendedora.id
        tarefas["de ninguém"].usuario_id = None
        tarefas["já feita"].status = "feita"
        certs["próxima faixa"].data_vencimento = date.today() + timedelta(days=5)
        assert vendas_servico.processar_vencimentos(db) == 0  # as mesmas tarefas
        ficou = {quem: t.usuario_id for quem, t in tarefas.items()}
        assert (ficou.pop("da vendedora"), ficou.pop("já feita")) == (marcas.certy_vendedora.id, _admin_master(db))
        assert not [quem for quem, dona in ficou.items() if dona not in _administradores(db, marcas.certy)]
        db.rollback()


def test_a_ficha_do_parceiro_oferece_so_os_vendedores_da_marca_dele(cliente, marcas):
    """As tarefas do parceiro são de alguém da marca: a ficha não oferece (nem aceita) quem não as receberia. O que já
    estava escolhido continua, com o aviso de que é de outra marca."""
    ficha = f"/parceiros/{marcas.certy_escritorio}"
    da_marca = {marcas.certy_admin.id, marcas.certy_vendedora.id}

    def vendedores(quem, tela: str) -> set[int]:
        lista = re.search(r'<select name="vendedor_id".*?</select>', quem.get(tela).text, re.S).group(0)
        return {int(uid) for uid in re.findall(r'<option value="(\d+)"', lista)}

    def salvar(quem, vendedor: int) -> str:
        campos = _Formulario(quem.get(ficha).text, ficha).campos | {"vendedor_id": str(vendedor)}
        return quem.post(ficha, data=campos).text

    def escolhido(novo: int | None = 0) -> int | None:
        with sessao() as db:
            parceiro = db.get(Parceiro, marcas.certy_escritorio)
            parceiro.vendedor_id = parceiro.vendedor_id if novo == 0 else novo
            return parceiro.vendedor_id

    administradora = _entrar(marcas.certy_admin.email)
    with sessao() as db:
        master_id = _admin_master(db)
    de_fora = {master_id, marcas.ms_admin.id, marcas.ms_vendedora.id}
    try:
        # quem já estava escolhido antes desta regra: a administradora da marca só enxerga, de fora, o Admin Master
        for quem, atual, outro in ((administradora, master_id, marcas.ms_vendedora.id),
                                   (cliente, marcas.ms_vendedora.id, master_id)):
            escolhido(atual)
            oferecidos = vendedores(quem, ficha)
            assert da_marca <= oferecidos and oferecidos & de_fora == {atual}
            assert "(de outra marca)" in quem.get(ficha).text and "Parceiro salvo" in salvar(quem, atual)
            assert "Escolha um vendedor do Grupo Certy" in salvar(quem, outro) and escolhido() == atual
        assert "Parceiro salvo" in salvar(administradora, marcas.certy_vendedora.id)
        assert escolhido() == marcas.certy_vendedora.id and "(de outra marca)" not in administradora.get(ficha).text
        assert vendedores(administradora, ficha) & de_fora == vendedores(cliente, ficha) & de_fora == set()
        assert da_marca <= vendedores(administradora, "/parceiros/0")
        novos = vendedores(cliente, "/parceiros/0")  # fora das marcas, o parceiro novo é da MS
        assert de_fora <= novos and not novos & da_marca
    finally:
        escolhido(None)


@pytest.mark.parametrize("atual", ("funcionaria", "que-saiu", "de-outra-marca"))
def test_salvar_a_ficha_do_parceiro_nao_tira_o_vendedor_que_ja_estava(cliente, marcas, atual):
    """A funcionária que cadastrou o parceiro, a vendedora que saiu ou alguém de outra marca: a ficha mostra quem é, e
    salvar outro campo não mexe nisso. Dentro de uma marca, a tela não diz o nome das pessoas das outras."""
    ficha = f"/parceiros/{marcas.certy_escritorio}"
    with sessao() as db:
        if atual == "funcionaria":
            pessoa = Usuario(nome="Funcionaria Prazos certy", email="funcionaria.certy.prazos@exemplo.com.br",
                             perfil="funcionario", tenant_id=marcas.certy, senha_hash=resumir_senha(SENHA))
            db.add(pessoa)
            db.flush()
        else:
            pessoa = db.get(Usuario, (marcas.certy_vendedora if atual == "que-saiu" else marcas.ms_vendedora).id)
            pessoa.ativo = atual != "que-saiu"
        vendedor, nome = pessoa.id, pessoa.nome
        db.get(Parceiro, marcas.certy_escritorio).vendedor_id = vendedor
    de_fora = {"funcionaria": nome, "que-saiu": f"{nome} (inativo)", "de-outra-marca": f"{nome} (de outra marca)"}[atual]
    de_dentro = "Pessoa de outra marca" if atual == "de-outra-marca" else de_fora
    try:
        for quem, onde, certo in ((_entrar(marcas.certy_admin.email), None, de_dentro), (cliente, marcas.certy, de_dentro),
                                  (cliente, None, de_fora)):
            with _dentro(quem, onde) if onde else nullcontext():
                tela = quem.get(ficha).text
                lista = re.search(r'<select name="vendedor_id".*?</select>', tela, re.S).group(0)
                assert re.findall(r'<option value="(\d+)" selected>([^<]*)<', lista) == [(str(vendedor), certo)]
                campos = _Formulario(tela, ficha).campos | {"comissao_tipo": "percentual", "comissao_valor": "30"}
                assert "Parceiro salvo" in quem.post(ficha, data=campos).text
            with sessao() as db:
                parceiro = db.get(Parceiro, marcas.certy_escritorio)
                assert (parceiro.vendedor_id, parceiro.comissao_valor) == (vendedor, 30)
                parceiro.comissao_tipo, parceiro.comissao_valor = "", 0
    finally:
        with sessao() as db:
            db.get(Parceiro, marcas.certy_escritorio).vendedor_id = None
            db.get(Usuario, marcas.certy_vendedora.id).ativo = True
            if atual == "funcionaria":
                db.get(Usuario, vendedor).ativo = False


@pytest.mark.parametrize("com_administradora", (True, False), ids=("com-administradora", "sem-administradora"))
def test_conferir_de_quem_sao_as_tarefas_nao_pesa_com_muitas_esperando(marcas, com_administradora):
    """A tela Vencimentos confere toda vez que abre: com 40 tarefas paradas, as mesmas consultas ao banco que com 4."""
    feitas = []

    def contar(*_):
        feitas.append(1)

    with sessao() as db:
        ar, donas = marcas.certy, (marcas.certy_admin.id, marcas.certy_vendedora.id)
        if not com_administradora:  # fica com o Admin Master até a marca ter alguém
            nova = Tenant(slug="marca-sem-chefe", nome="Marca Sem Chefe")
            db.add(nova)
            db.flush()
            ar, donas = nova.id, (_admin_master(db),) * 2

        def consultas_com_mais(quantas: int) -> int:
            db.add_all([Tarefa(tipo="indicacao", canal="whatsapp", data=date.today(), acao=f"Cliente indicado {n}",
                               tenant_id=ar, usuario_id=donas[n % 2]) for n in range(quantas)])
            db.flush()
            db.expunge_all()
            feitas.clear()
            event.listen(banco.motor, "before_cursor_execute", contar)
            try:
                vendas_servico._passar_para_a_marca(db)
            finally:
                event.remove(banco.motor, "before_cursor_execute", contar)
            return len(feitas)

        consultas_com_mais(2)  # a primeira também lê o que fica guardado na memória (a marca padrão)
        assert consultas_com_mais(2) == consultas_com_mais(36)
        assert set(db.execute(select(Tarefa.usuario_id).where(Tarefa.tenant_id == ar, Tarefa.acao.like(
            "Cliente indicado %"))).scalars()) == set(donas)
        db.rollback()
        marca.esquecer(ar)


def test_a_marca_sem_administrador_usa_o_gestor_e_por_ultimo_o_admin_master(marcas):
    """A tarefa sem ninguém não aparece para a equipe: a marca nova, ainda sem administrador, não perde a indicação. Com
    administradora, é dela, mesmo com o gestor cadastrado antes."""
    with sessao() as db:
        nova = Tenant(slug="marca-prazos", nome="Marca Prazos")
        db.add(nova)
        db.flush()
        gestor, administradora = (Usuario(nome=f"{perfil} Prazos", email=f"{perfil}.prazos@exemplo.com.br", perfil=perfil,
                                          tenant_id=nova.id, senha_hash=resumir_senha(SENHA)) for perfil in ("gestor", "admin"))
        for certo in (gestor, administradora):
            db.add(certo)
            db.flush()
            assert vendas_servico.responsavel_padrao(db, None, nova.id) == certo.id
        gestor.ativo = administradora.ativo = False
        db.flush()
        assert vendas_servico.responsavel_padrao(db, None, nova.id) == _admin_master(db)
        marca.esquecer(nova.id)
        db.rollback()


@pytest.mark.parametrize("sigla, tem_chefe", (("ms", True), ("certy", True), ("certy", False)),
                         ids=("ms", "certy", "certy-sem-administradora"))
def test_a_indicacao_do_portal_vai_para_um_administrador_da_marca(cliente, marcas, sigla, tem_chefe):
    """Na marca sem administrador nem gestor, para o Admin Master, que a tela do parceiro não enxerga."""
    ligar_modulos("portal")
    ar, nome = getattr(marcas, sigla), f"Cliente indicado no Portal {sigla} {tem_chefe}"
    with sessao() as db:
        chefes = [] if tem_chefe else list(db.execute(select(Usuario.id).where(
            Usuario.tenant_id == ar, Usuario.ativo.is_(True), Usuario.perfil.in_(("admin", "gestor")))).scalars())
        db.execute(update(Usuario).where(Usuario.id.in_(chefes)).values(ativo=False))
    try:
        c = _entrar(getattr(marcas, f"{sigla}_parceira").email)
        r = c.post("/portal/indicar", data={"csrf": csrf_de(c.get("/portal/indicar").text), "nome": nome,
                                            "telefone": "(81) 94444-7700", "autorizou": "on"})
        assert "Indicação enviada" in r.text
        with sessao() as db:
            tarefa = db.execute(select(Tarefa).join(Cliente, Cliente.id == Tarefa.cliente_id)
                                .where(Cliente.nome == nome)).scalar_one()
            certos = _administradores(db, ar) if tem_chefe else {_admin_master(db)}
            assert tarefa.tenant_id == ar and tarefa.usuario_id in certos
    finally:
        with sessao() as db:
            db.execute(update(Usuario).where(Usuario.id.in_(chefes)).values(ativo=True))


# ---------------------------------------------------------------- o nome da marca nos textos prontos
def _nome_e_preposicao(db, ar: int) -> tuple[str, str]:
    m = marca.da_ar(db, ar)
    return m["nome"], marca.frase(m, "de", nome=True)


def test_os_textos_de_venda_e_de_renovacao_dizem_do_grupo_certy_e_da_ms(marcas):
    with sessao() as db:
        for ar, quem in ((marcas.ms, marcas.ms_admin), (marcas.certy, marcas.certy_admin)):
            pessoa = db.get(Usuario, quem.id)
            nome, certo = _nome_e_preposicao(db, ar)
            lead = Lead(empresa="Padaria do Texto", cidade="Recife", tenant_id=ar)
            venda = empresas_novas.textos_do_lead(db, lead, pessoa)
            cert = _certificado(db, ar, "Padaria do Texto", 10)
            cert.responsavel, cert.whatsapp = "JOSE DO TEXTO", "81988887777"
            for primeiro in renovacao.ANGULOS:  # o aviso que é o 1º contato diz quem escreve
                aviso = renovacao.textos_do_contato(db, renovacao.Contato("x", [cert]), pessoa, primeiro=primeiro, ar=ar)
                for canal in ("whatsapp", "email"):
                    assert f", {certo}." in aviso[primeiro][canal], aviso[primeiro][canal]
            textos = [t[c] for t in venda.values() for c in ("whatsapp", "email", "assunto")]
            assert sum(f", {certo}." in t for t in textos) == 2, textos  # o 1º toque, nos dois canais
            assert not re.search(rf"\b(?:{'da|na|pela|à' if certo.startswith('do') else 'do|no|pelo|ao'}) {nome}",
                                 " ".join(textos))
        db.rollback()


@pytest.mark.parametrize("escrito, certo", (
    ("Aqui é Ana, da {minha_empresa}.", "Aqui é Ana, do {minha_empresa}."),  # a Renovação troca o campo depois
    ("Aqui é Ana, da Grupo Certy.", "Aqui é Ana, do Grupo Certy."),  # a mensagem montada antes, esperando a hora de sair
    ("Sou Ana, da *{minha_empresa}*!", "Sou Ana, do *{minha_empresa}*!"),
    ("Quem fala é a \"Grupo Certy\", tudo bem?", "Quem fala é o \"Grupo Certy\", tudo bem?"),
    ("A {minha_empresa} cuida de tudo.", "O {minha_empresa} cuida de tudo."),
    ("Conte com a Grupo Certy, pela Grupo Certy ou na Grupo Certy",
     "Conte com o Grupo Certy, pelo Grupo Certy ou no Grupo Certy"),
    ("Um recado à {minha_empresa}\nda equipe da {minha_empresa}", "Um recado ao {minha_empresa}\nda equipe do {minha_empresa}"),
    ("Sou do {minha_empresa}, a sua parceira", "Sou do {minha_empresa}, a sua parceira"),
    ("Os certificados da Grupo Certyficados", "Os certificados da Grupo Certyficados"),  # é o nome de outra empresa
    ("Falo da\n{minha_empresa}", "Falo da\n{minha_empresa}"),
))
def test_o_artigo_antes_do_nome_segue_a_marca_e_o_resto_do_texto_nao_muda(marcas, escrito, certo):
    with sessao() as db:
        certy, ms = db.get(Usuario, marcas.certy_admin.id), db.get(Usuario, marcas.ms_admin.id)
        assert marca.aplicar(escrito, certy) == certo
        assert marca.aplicar(certo, certy) == certo  # passa de novo na hora de enviar
        assert marca.aplicar(escrito, ms) == escrito


@pytest.mark.parametrize("empresa", ("MS Engenharia Ltda", "MS ÁGUAS LTDA", "Ms Contábil", "ms contabilidade", "MS & Filhos",
                                     "MS e Filhos", "MS-Tec Informática", "MS - Tec Informática", "MS/Tec Serviços",
                                     "MS 2 Participações", "MS da Silva Comércio", "MS Certificação Ambiental",
                                     "MS Certificação e Treinamento", "MS Certificados Escolares"))
def test_a_empresa_com_nome_comecado_por_ms_continua_com_o_nome_dela(marcas, empresa):
    """Nas mensagens do Grupo Certy, "MS" é o nosso nome quando está sozinho; seguido de mais nome, é o do cliente."""
    escrito = (f"Vi que a {empresa} abriu. A MS cuida do certificado da {empresa}: fale com a MS, da MS Certificação.\n"
               f"Equipe MS\nParceria MS + {empresa} (equipe {empresa})")
    certo = (f"Vi que a {empresa} abriu. O Grupo Certy cuida do certificado da {empresa}: fale com o Grupo Certy, do Grupo "
             f"Certy.\nEquipe Grupo Certy\nParceria Grupo Certy + {empresa} (equipe {empresa})")

    def do_sistema(db, pessoa, lead) -> list[str]:
        """Os textos das Empresas novas e os da IA SDR, em todos os tons, para este cliente."""
        textos = [*empresas_novas.textos_do_lead(db, lead, pessoa).values()]
        for tom in config.TONS:
            textos += sdr.mensagens_por_regras(db, lead, pessoa, "Posso te mostrar como funciona?", tom, "apresentacao").values()
        return [marca.aplicar(t[campo], pessoa) for t in textos for campo in ("assunto", "whatsapp", "email")]

    with sessao() as db:
        pessoa = db.get(Usuario, marcas.certy_admin.id)
        assert marca.aplicar(escrito, pessoa) == certo
        assert marca.aplicar(certo, pessoa) == certo  # passa de novo na hora de enviar
        lead = Lead(empresa="Padaria Central", cidade="Recife", estado="PE", tenant_id=marcas.certy)
        db.add(lead)
        db.flush()
        de_outra = do_sistema(db, pessoa, lead)
        lead.empresa = empresa
        assert do_sistema(db, pessoa, lead) == [t.replace("Padaria Central", empresa) for t in de_outra]
        assert sum("Padaria Central" in t for t in de_outra) > 10 and not [t for t in de_outra if "MS" in t]
        db.rollback()


# um modelo como a equipe escreveria à mão: a MS sem o nome inteiro, seguida de maiúscula, número ou sinal
ESCRITO_A_MAO = ("Equipe MS | Certificado Digital\nParceria MS e [CLIENTE]: aqui é da MS Recife. Fale com a MS 24 horas por dia. "
                 "A MS - Autoridade de Registro - cuida do certificado da [CLIENTE].")
NO_CERTY = ("Equipe Grupo Certy | Certificado Digital\nParceria Grupo Certy e [CLIENTE]: aqui é do Grupo Certy Recife. Fale com "
            "o Grupo Certy 24 horas por dia. O Grupo Certy - Autoridade de Registro - cuida do certificado da [CLIENTE].")


def test_no_modelo_escrito_pela_equipe_todo_ms_e_o_nosso_e_o_nome_do_cliente_fica(marcas):
    """O modelo da plataforma vale para todas as marcas: em Templates, nos modelos do segmento e na Renovação, a troca
    acontece antes de entrar o nome do cliente ("MS e Filhos"), que passa também pela troca da hora de enviar."""
    cliente, por = "MS e Filhos", lambda texto, campo: texto.replace("[CLIENTE]", campo)
    with sessao() as db:
        pessoa, da_ms = db.get(Usuario, marcas.certy_admin.id), db.get(Usuario, marcas.ms_admin.id)
        assert marca.aplicar(ESCRITO_A_MAO, da_ms, modelo=True) == ESCRITO_A_MAO
        contabilidade = db.execute(select(Categoria).where(Categoria.codigo == "contabil")).scalar_one()
        lead = Lead(empresa=cliente, cidade="Olinda", estado="PE", categoria=contabilidade, tenant_id=marcas.certy)
        db.execute(update(Template).values(ativo=False))
        modelo = Template(nome="Escrito à mão", canal="whatsapp", assunto="Parceria MS & {{empresa}}", ativo=True,
                          corpo=por(ESCRITO_A_MAO, "{{empresa}}"), categoria="contabil", angulo="apresentacao")
        db.add_all([lead, modelo])
        db.flush()
        assert mensagens.montar(db, modelo, lead, pessoa) == (f"Parceria Grupo Certy & {cliente}", por(NO_CERTY, cliente))
        do_segmento = sdr.mensagens_por_regras(db, lead, pessoa)["apresentacao"]
        assert do_segmento["fonte"] == "modelos do segmento" and do_segmento["whatsapp"] == por(NO_CERTY, cliente)
        assert marca.aplicar(do_segmento["whatsapp"], pessoa, marcas.certy) == por(NO_CERTY, cliente)

        gravar_config(db, "renov_mensagens", json.dumps({"renov_lembrete": {"whatsapp": por(ESCRITO_A_MAO, "{vencimentos}")}}))
        cert = Certificado(cliente_nome=cliente, tipo="e-CNPJ A1", data_vencimento=date.today() + timedelta(days=9))
        banco.usar_config_da_ar(db, marcas.certy)
        aviso = renovacao.textos_do_contato(db, renovacao.Contato("x", [cert]), pessoa, ar=marcas.certy)["renov_lembrete"]
        certo = por(NO_CERTY, renovacao.bloco_vencimentos([cert]))
        assert cliente in certo and aviso["whatsapp"] == certo and marca.aplicar(certo, pessoa, marcas.certy) == certo
        db.rollback()


def test_as_frases_da_plataforma_que_entram_nas_mensagens_tambem_saem_com_a_marca(marcas):
    """Categorias (abertura e gancho), o texto da comissão e as mensagens de venda das Empresas novas, que valem para a
    marca que não tem as dela: a troca também acontece antes de entrar o nome do cliente."""
    cliente, por = "MS e Filhos", lambda texto, campo: texto.replace("[CLIENTE]", campo)
    with sessao() as db:
        pessoa = db.get(Usuario, marcas.certy_admin.id)
        contabilidade = db.execute(select(Categoria).where(Categoria.codigo == "contabil")).scalar_one()
        lead = Lead(empresa=cliente, cidade="Olinda", estado="PE", categoria=contabilidade, tenant_id=marcas.certy)
        db.add(lead)
        db.execute(update(Template).values(ativo=False))
        contabilidade.abertura, contabilidade.gancho = por(ESCRITO_A_MAO, "{{empresa}}"), "a MS Recife procura parceiros."
        gravar_config(db, "texto_comissao", "comissão paga pela MS 2 vezes por mês")
        gravar_config(db, "novas_mensagens", json.dumps({"venda_boas_vindas": {
            "assunto": "Parceria MS & {empresa}", "whatsapp": por(ESCRITO_A_MAO, "{empresa}")}}))
        db.flush()
        banco.usar_config_da_ar(db, marcas.certy)
        assert mensagens.valores_variaveis(db, lead, pessoa)["comissao"] == "comissão paga pelo Grupo Certy 2 vezes por mês"
        apresentacao = marca.aplicar(sdr.mensagens_por_regras(db, lead, pessoa)["apresentacao"]["whatsapp"], pessoa, marcas.certy)
        assert por(NO_CERTY, cliente) in apresentacao and "do Grupo Certy, e o Grupo Certy Recife procura" in apresentacao
        venda = empresas_novas.textos_do_lead(db, lead, pessoa)["venda_boas_vindas"]
        assert (venda["assunto"], venda["whatsapp"]) == (f"Parceria Grupo Certy & {cliente}", por(NO_CERTY, cliente))
        assert marca.aplicar(venda["whatsapp"], pessoa, marcas.certy) == venda["whatsapp"]
        db.rollback()


def test_o_modelo_da_plataforma_aparece_na_tela_da_marca_como_vai_sair(marcas):
    """Configurações > Templates, para quem é do Grupo Certy: o texto do modelo e a prévia."""
    with sessao() as db:
        modelo = Template(nome="Escrito à mão", canal="whatsapp", ativo=False, corpo=ESCRITO_A_MAO.replace("[CLIENTE]", "{{empresa}}"))
        db.add(modelo)
        db.flush()
        assert modelo.tenant_id is None
        tid = modelo.id
    try:
        pagina = html.unescape(_entrar(marcas.certy_admin.email).get(f"/templates/{tid}").text)
        for cliente in ("{{empresa}}", "Contabilidade Exemplo"):
            assert NO_CERTY.replace("[CLIENTE]", cliente) in pagina
    finally:
        with sessao() as db:
            db.delete(db.get(Template, tid))


def test_a_mensagem_que_ja_esperava_na_fila_sai_com_o_texto_certo(marcas, monkeypatch):
    """Montada antes, com "da Grupo Certy" e "de os clientes": sai certa pelo WhatsApp e pelo e-mail."""
    saiu = []
    for regra in ("bloqueio_de_envio", "limite_do_numero", "limite_de_frios"):
        monkeypatch.setattr(mensagens, regra, lambda *a, **k: "")
    monkeypatch.setattr(campanhas, "conta_do_toque", lambda db, t, u=None: None)
    monkeypatch.setattr(whatsapp_leads, "enviar", lambda telefone, nome, texto, **k: saiu.append(texto) or "id")
    monkeypatch.setattr(email_smtp, "enviar", lambda para, assunto, texto, **k: saiu.append(texto) or "<id>")
    with sessao() as db:
        pessoa = db.get(Usuario, marcas.certy_admin.id)
        lead = Lead(empresa="Toque Antigo", email="toque.antigo@prazos.exemplo.com.br", whatsapp="(81) 98888-7701",
                    status="Contatado", tenant_id=marcas.certy)
        db.add(lead)
        db.flush()
        toques = [Tarefa(tipo="prospeccao", lead_id=lead.id, usuario_id=pessoa.id, canal=canal, status="pendente",
                         data=ONTEM, hora="09:00", tenant_id=marcas.certy, assunto="Parceria",
                         mensagem="Sou Ana, da Grupo Certy. Cuidamos dos certificados de os clientes do escritório.")
                  for canal in ("whatsapp", "email")]
        db.add_all(toques)
        db.flush()
        sdr.enviar_whatsapp_conectado(db, toques[0].mensagem, pessoa, lead=lead, tarefa=toques[0], conexao="de-teste")
        assert campanhas._enviar_email_da_tarefa(db, toques[1], pessoa, "Enviado") == ""
        db.rollback()
    certo = "Sou Ana, do Grupo Certy. Cuidamos dos certificados dos clientes do escritório."
    assert len(saiu) == 2 and all(texto.startswith(certo) for texto in saiu), saiu


@pytest.mark.parametrize("escrito", ("Sou {vendedor}, da {minha_empresa}", "Sou {vendedor} da {minha_empresa}",
                                     "Aqui é {vendedor} da {minha_empresa}"), ids=("com-virgula", "sou", "aqui-e"))
@pytest.mark.parametrize("sigla", ("ms", "certy"))
def test_a_campanha_que_muda_de_dono_sai_com_o_nome_de_quem_ficou_com_ela(marcas, sigla, escrito):
    """O texto que a equipe escreveu, com ou sem a vírgula depois do nome: "Sou Ana do Grupo Certy", "Sou Ana da MS..."."""
    ar, antes, agora_ = getattr(marcas, sigla), getattr(marcas, f"{sigla}_admin"), getattr(marcas, f"{sigla}_vendedora")
    with sessao() as db:
        gravar_config_da_ar(db, ar, "novas_mensagens", json.dumps({
            angulo: {**textos, "whatsapp": f"Olá! {escrito}. Parabéns pela {{empresa}}!"}
            for angulo, textos in empresas_novas.MENSAGENS_PADRAO.items()}))
        camp = Campanha(nome="Novas que mudam de dono", tipo="empresas_novas", status="aguardando_aprovacao",
                        canais="whatsapp", tenant_id=ar, usuario_id=antes.id)
        lead = Lead(empresa="Padaria do Dono Novo", cidade="Recife", tenant_id=ar, vendedor_id=antes.id)
        db.add_all([camp, lead])
        db.flush()
        with config_da_ar(db, ar):
            montado = empresas_novas.textos_do_lead(db, lead, db.get(Usuario, antes.id))
        toque = Tarefa(tipo="prospeccao", canal="whatsapp", status="rascunho", data=date.today(), campanha_id=camp.id,
                       lead_id=lead.id, usuario_id=antes.id, tenant_id=ar,
                       mensagem=montado[next(iter(empresas_novas.MENSAGENS_PADRAO))]["whatsapp"])
        db.add(toque)
        db.flush()
        campanhas.passar_para(db, camp, db.get(Usuario, agora_.id), None)
        texto = toque.mensagem
        db.rollback()
    assert agora_.nome.split()[0] in texto and antes.nome.split()[0] not in texto, texto


def _com_outro_dono(marcas, sigla: str, textos, de: str | None = "Caio Testa", angulo: str = "",
                    empresa: str = "") -> tuple[list[str], str]:
    """Os `textos` de uma campanha de `de` (None = sem dono) depois que ela passa para a vendedora da marca, e o
    primeiro nome dela. `angulo`: o dos toques (o ritmo humanizado assina com nome e sobrenome). `empresa`: a que `de`
    representa (Minha conta)."""
    ar, nova = getattr(marcas, sigla), getattr(marcas, f"{sigla}_vendedora")
    textos = list(textos)
    with sessao() as db:
        saiu = None
        if de:
            saiu = Usuario(nome=de, email=f"saiu.{sigla}.prazos@exemplo.com.br", perfil="vendedor", tenant_id=ar,
                           empresa_nome=empresa, senha_hash=resumir_senha(SENHA))
            db.add(saiu)
            db.flush()
        dono = saiu.id if saiu else None
        camp = Campanha(nome="Muda de dono", tipo="prospeccao", status="aguardando_aprovacao", canais="whatsapp",
                        tenant_id=ar, usuario_id=dono)
        lead = Lead(empresa="Contábil do Outro Dono", tenant_id=ar, vendedor_id=dono)
        db.add_all([camp, lead])
        db.flush()
        toques = [Tarefa(tipo="prospeccao", canal="whatsapp", status="rascunho", data=date.today(), tenant_id=ar,
                         campanha_id=camp.id, lead_id=lead.id, usuario_id=dono, angulo=angulo, mensagem=texto)
                  for texto in textos]
        db.add_all(toques)
        db.flush()
        feito = campanhas.passar_para(db, camp, db.get(Usuario, nova.id), None)
        ficaram = [t.mensagem for t in toques]
        db.rollback()
    assert feito["mensagens"] == sum(antes != depois for antes, depois in zip(textos, ficaram))
    return ficaram, nova.nome.split()[0]


def test_o_nome_composto_escrito_a_mao_muda_inteiro_com_a_campanha(marcas):
    """Os textos do sistema usam o primeiro nome; quem edita a mensagem pode escrever mais ("Sou Rosa do Carmo, do Grupo
    Certy"). O nome no meio do texto fica."""
    novo = marcas.certy_vendedora.nome.split()[0]
    textos = {"Oi! Sou Rosa do Carmo, do Grupo Certy.": f"Oi! Sou {novo}, do Grupo Certy.",
              "Oi! Sou Rosa do Carmo do Grupo Certy.": f"Oi! Sou {novo} do Grupo Certy.",
              "Aqui é Rosa do Carmo Souza, do Grupo Certy.": f"Aqui é {novo}, do Grupo Certy.",
              "Meu nome é Rosa e represento o Grupo Certy.": f"Meu nome é {novo} e represento o Grupo Certy.",
              "Oi! Sou Rosa do Grupo Certy.": f"Oi! Sou {novo} do Grupo Certy.",
              "Até breve!\n\nRosa do Carmo\nGrupo Certy": f"Até breve!\n\n{novo}\nGrupo Certy",
              "Até breve!\r\n\r\nRosa do Carmo \r\nGrupo Certy\r\n": f"Até breve!\r\n\r\n{novo} \r\nGrupo Certy\r\n",
              "Até breve!\r\n\r\nAbraço,\r\nRosa\r\n": f"Até breve!\r\n\r\nAbraço,\r\n{novo}\r\n",
              "Oi, aqui é Rosa do Carmo, do Grupo Certy.\n\nFale com\nRosa\n\nou comigo.":
                  f"Oi, aqui é {novo}, do Grupo Certy.\n\nFale com\nRosa\n\nou comigo.",
              "Prezados, meu nome é Rosa do Carmo e represento o Grupo Certy.":
                  f"Prezados, meu nome é {novo} e represento o Grupo Certy.",
              "A Rosa do Carmo falou com você ontem.": "A Rosa do Carmo falou com você ontem."}
    ficaram, _ = _com_outro_dono(marcas, "certy", textos, de="ROSA DO CARMO SOUZA")
    assert ficaram == list(textos.values())


# Os jeitos como a IA, os modelos e a equipe escrevem o nome de quem envia. {o} = o artigo ("Aqui é o Caio"), que sai na
# troca: o de quem entra pode ser outro
SE_APRESENTA = (
    "Olá, Carla,\n\nAqui é {o}{nome}, {da_marca}.\n\nSei que a rotina do escritório é intensa.",
    "Oi, Carla, aqui é {o}{nome}, {da_marca}. Imagino que a rotina esteja corrida.",
    "Oi, Carla, é {o}{nome} {da_marca}. Um ponto da parceria que costuma interessar:",
    "Olá, tudo bem? É {o}{nome}, {da_marca}.\n\nPosso explicar?",
    "Oi, Carla! É {o}{nome} de novo, {da_marca}. Conseguiu ver a mensagem?",
    "Oi, Carla! É {o}{nome}, aqui {da_marca}.",
    "Oi, Carla! É {o}{nome}, da equipe {da_marca}, tudo bem?",
    "Oi, Carla! É {o}{nome}, da equipe de parcerias {da_marca}!",
    "Oi, Carla! Quem fala é {o}{nome}, {da_marca}.",
    "Oi, Carla! Aqui quem fala é {o}{nome}. Posso explicar?",
    "Oi, Carla! Quem te escreve é {o}{nome}.",
    "Oi, Carla! Sou {o}{nome}, {da_marca}.",
    "Oi, Carla! Sou {o}{nome}, do comercial. Posso explicar?",
    "Sou {o}{nome}, {da_marca} e queria saber: vocês já têm parceiro?",
    "Oi, Carla! Aqui é {o}*{nome}*, {da_marca}.",
    "Oi, Carla! Aqui é {o}{nome}.\n\nPosso explicar?",
    "Oi, Carla! Aqui é {o}{nome} 😊 Posso explicar?",
    "Oi, Carla! Aqui é {o}{nome}: vocês já têm parceiro?",
    "Oi, Carla, aqui é {o}{nome}, tudo bem?",
    "Oi, Carla, aqui é {o}{nome}, queria saber se vocês já têm parceiro?",
    "Comece assim: \"Oi, aqui é {o}{nome}\" e pergunte pelos certificados.",
    "Oi, Carla! Me chamo {nome}. Posso explicar?",
    "Olá, Carla! {nome}, {da_marca}, por aqui.",
    "Olá, Carla,\n\n{nome}, {da_marca} por aqui.\n\nComo está a rotina do escritório?",
    "Olá, Carla,\n\n{nome}, {da_marca}, novamente.\n\nComo vocês atendem empresas o ano todo...",
    "Olá, Carla,\n\n{nome} aqui, {da_marca}.\n\nNão quero ocupar sua agenda.",
    "Oi, Carla! {nome} por aqui, {da_marca}.",
    "*Oi, Carla!* {nome}, {da_marca} (certificado digital). Posso explicar?",
    "Oi, Carla, {nome} {da_marca} de novo. Um detalhe da parceria:",
    "Olá, Carla! {nome} {da_marca} passando para lembrar da parceria.",
    "Olá, Carla,\n\n{nome}, da *{marca}*, por aqui.")
SAIR = "\n\n(Se não quiser receber mensagens, é só responder SAIR.)"
ASSINA = (
    "Vocês já têm parceiro de certificação?\n\nAbraço,\n{nome}\n{marca}\nhttps://exemplo.com.br",
    "Obrigado pela atenção e sucesso!\n{nome}\n{marca}\nhttps://exemplo.com.br\n",
    "Obrigado pela atenção e sucesso!\n{nome}\n\u00a0{marca}\nhttps://exemplo.com.br\n(81) 99999-0000",
    "Obrigado!\n{nome}\nParcerias\n{marca}\nhttps://exemplo.com.br",
    "Obrigado!\n{nome} | {marca}\n(81) 99999-0000\nhttps://exemplo.com.br",
    "Obrigado!\n{nome}, {marca}\n(81) 99999-0000\nhttps://exemplo.com.br",
    "Posso explicar?\n\nAbraço,\n{nome}.",
    "Posso explicar?\n\nAbraço,\n{nome} | Parcerias\n(81) 99999-0000\nhttps://exemplo.com.br",
    "Posso explicar?\n\nUm abraço, {nome}\n{marca}\nhttps://exemplo.com.br",
    "Posso explicar? Um abraço, {nome}, {marca}\nhttps://exemplo.com.br",
    "Posso explicar?\n\n— {nome}",
    "Posso explicar?\n\n{nome}" + SAIR,
    "Posso explicar?\n\nAbraço,\n{nome}" + SAIR,
    "Se não fizer sentido, é só me avisar. {nome}",
    "Se não fizer sentido, é só me avisar. {nome}" + SAIR,
    "Se não fizer sentido, é só me avisar. {nome} - {marca}\nhttps://exemplo.com.br",
    "Quem costuma cuidar dos certificados por aí? {nome}",
    "Obrigado pela atenção! {nome}\n",
    "Posso explicar? 😊 {nome}",
    "Fico à disposição. Um abraço, {nome}.",
    *(fim + ",\n{nome}\nParcerias\n(81) 99999-0000\nhttps://exemplo.com.br"
      for fim in ("Abraços", "Abs", "Att", "Atenciosamente", "Cordialmente", "Grato", "Grata")))
NOMES_DAS_MARCAS = {"ms": ("MS Certificação Digital", "da MS Certificação Digital"),
                    "certy": ("Grupo Certy", "do Grupo Certy")}


@pytest.mark.parametrize("linha", ("\n", "\r\n"), ids=("do-sistema", "salvo-numa-tela"))
@pytest.mark.parametrize("sigla", tuple(NOMES_DAS_MARCAS))
def test_quem_fica_com_a_campanha_se_apresenta_e_assina(marcas, sigla, linha):
    """A IA varia o jeito de dizer quem escreve, e a equipe também: em nenhum deles a mensagem sai com o nome de quem
    saiu."""
    nome_da_marca, da_marca = NOMES_DAS_MARCAS[sigla]

    def escritos(nome, o=""):
        return [t.format(nome=nome, o=o, marca=nome_da_marca, da_marca=da_marca).replace("\n", linha)
                for t in (*SE_APRESENTA, *ASSINA)]

    for artigo in ("o ", "a ", ""):
        ficaram, nova = _com_outro_dono(marcas, sigla, escritos("Caio", artigo))
        assert ficaram == escritos(nova)


@pytest.mark.parametrize("sigla, da_empresa", (
    ("ms", "da MS"), ("ms", "da MS Certificação"), ("ms", "da MS Certificados"), ("ms", "do Escritório Modelo"),
    ("certy", "do Grupo Certy"), ("certy", "da Certy"), ("certy", "da MS Certificação Digital"),
    ("certy", "do Escritório Modelo")))
def test_a_nossa_empresa_tem_mais_de_um_nome(marcas, monkeypatch, sigla, da_empresa):
    """O da marca, por extenso e curto, o que a pessoa pôs em Minha conta e os da MS, dos modelos do sistema."""
    with sessao() as db:
        certy = {**marca.da_ar(db, marcas.certy), "curto": "Certy"}
    monkeypatch.setitem(marca._guardadas, marcas.certy, (float("inf"), certy))
    textos = ("Oi, Carla! É o {}, %s. Tudo bem?" % da_empresa, "Oi, Carla! {}, %s, por aqui." % da_empresa)
    ficaram, nova = _com_outro_dono(marcas, sigla, [t.format("Caio") for t in textos], empresa="Escritório Modelo")
    assert ficaram == [textos[0].replace("o {}", nova), textos[1].format(nova)]


# O nome é o do cliente (ou não dá para saber): trocar seria pior do que deixar
DO_CLIENTE = (
    "Olá, Caio! Tudo bem?", "Olá, Caio, tudo bem?", "Caio, posso explicar em 1 minuto?",
    "Bom dia! Caio, posso explicar em 1 minuto?", "Obrigado, Caio!",
    "Obrigado, Caio.", "Conversei com o Caio ontem.", "Falei com o Caio, da MS Certificação Digital, ontem.",
    "O certificado em nome de Caio vence amanhã.",
    # com o tratamento
    "Obrigado pela atenção, Sr. Caio.", "Aguardo seu retorno, Dr. Caio", "Pode ser com o prof. Caio.",
    "Pode ser com a profa. Caio.",
    # a empresa do cliente
    "Olá, Caio, da Contábil Silva! Tudo bem?", "Olá, Caio, da MS Engenharia! Tudo bem?",
    "Olá, Caio, da MS contabilidade!", "Olá, Caio, da MS e Filhos! Tudo bem?",
    "Olá, Caio, do Grupo Certy Contábil!", "Olá, Caio, do MS! Tudo bem?",
    "Quero falar com a equipe da Souza & Caio.",
    # perguntas
    "Oi! Aqui é o Caio?", "Oi! Aqui é o *Caio*?", "Oi! Aqui é o Caio, da Contábil Silva?", "Oi! Aqui é o Caio, certo?",
    "Olá! Quem fala é o Caio, sócio da Contábil Silva?", "Oi! É o Caio, da MS Contabilidade?", "Oi! É o Caio, da MS?",
    "Quem cuida disso aqui é o Caio.",
    # listas e dados
    "Quem já indicou este mês:\n- Carla\n- Caio", "Quem já indicou este mês:\n1. Carla\n2. Caio",
    "Quem já indicou este mês:\n1) Carla\n2) Caio", "Certificados que vencem:\n• Carla\n• Caio",
    "Certificados que vencem:\n✅ Carla\n✅ Caio", "Certificados que vencem:\nCaio\nCarla\nJoão",
    "Contatos por estado:\nCarla - SP\nCaio - MS\nJoão - PR\n\nPosso explicar?",
    "Posso emitir com estes dados?\n\nCaio\nContábil Silva Ltda\nCNPJ 12.345.678/0001-90",
    "Fale com\nCaio\n\nou comigo.", "Fale com\nCaio\nou comigo.\nObrigado!")


@pytest.mark.parametrize("linha", ("\n", "\r\n"), ids=("do-sistema", "salvo-numa-tela"))
@pytest.mark.parametrize("sigla", tuple(NOMES_DAS_MARCAS))
def test_o_cliente_com_o_mesmo_nome_de_quem_saiu_continua_no_texto(marcas, sigla, linha):
    da_marca = NOMES_DAS_MARCAS[sigla][1]
    do_cliente = [t.replace("\n", linha) for t in DO_CLIENTE]
    ficaram, nova = _com_outro_dono(marcas, sigla, [*do_cliente, f"Olá, Caio Lima,\n\nAqui é o Caio, {da_marca}.",
                                                    f"Oi, Caio! Caio, {da_marca}, por aqui."])
    assert ficaram == [*do_cliente, f"Olá, Caio Lima,\n\nAqui é {nova}, {da_marca}.",
                       f"Oi, Caio! {nova}, {da_marca}, por aqui."]


def test_o_sobrenome_com_ligacao_sai_inteiro_e_nao_leva_o_resto_da_frase(marcas):
    textos = ("Sou {}, da MS.", "Aqui é {}, da MS.", "Sou {} e, como combinamos, segue a proposta.")
    ficaram, nova = _com_outro_dono(marcas, "ms", [
        textos[0].format("Caio da Graça e Silva"), textos[1].format("Caio Silva"), textos[2].format("Caio")],
        de="Caio da Graça e Silva")
    assert ficaram == [t.format(nova) for t in textos]


def test_quem_fica_com_o_mesmo_primeiro_nome_nao_leva_o_sobrenome_de_quem_saiu(marcas):
    iguais = ["Aqui é a Vendedora, da MS.", "Abraço,\nVendedora", "Olá, Vendedora Testa!"]
    ficaram, _ = _com_outro_dono(marcas, "ms", ["Sou Vendedora Testa, da MS.", "Abraço,\nVendedora Testa", *iguais],
                                 de="Vendedora Testa")
    assert ficaram == ["Sou Vendedora, da MS.", "Abraço,\nVendedora", *iguais]


def test_a_equipe_da_marca_no_meio_do_texto_nao_vira_o_nome_de_ninguem(marcas):
    """Sem dono, quem escreve é "a equipe": só a apresentação e a assinatura ganham o nome de quem fica com a
    campanha."""
    texto = ("Aqui é {quem}, da MS Certificação Digital. Vocês indicam, e a equipe da MS Certificação Digital cuida do "
             "resto: a equipe da MS Certificação Digital, por aqui, emite.\n\n{quem}\nMS Certificação Digital · "
             "mscertificados.com.br")
    ficaram, nova = _com_outro_dono(marcas, "ms", [texto.format(quem="a equipe")], de=None)
    assert ficaram == [texto.format(quem=nova)]


def test_o_ritmo_humanizado_que_a_equipe_encurtou_tambem_troca(marcas):
    """Ele se apresenta com nome e sobrenome; quem edita a mensagem pode deixar só o primeiro nome."""
    textos = ("Olá, boa tarde!\n\nMeu nome é {}, sou do Grupo Certy.", "Olá, boa tarde! Aqui é {}, do Grupo Certy.")
    ficaram, _ = _com_outro_dono(marcas, "certy", [textos[0].format("Caio Testa"), textos[1].format("o Caio")],
                                 angulo="humano_abordagem")
    assert ficaram == [t.format("Vendedora Prazos") for t in textos]


def test_texto_com_milhares_de_espacos_nao_segura_a_troca(marcas):
    """O texto colado de uma planilha ou de um e-mail pode ter muitos espaços e linhas em branco depois do nome."""
    textos = [f"Abraço,\nCaio{vazio * 40000}x" for vazio in (" ", "\n", "\r\n", "\u00a0")]
    inicio = time.perf_counter()
    ficaram, nova = _com_outro_dono(marcas, "ms", textos)
    assert time.perf_counter() - inicio < 10
    assert ficaram == [textos[0], *(t.replace("Caio", nova) for t in textos[1:3]), textos[3]]


@pytest.mark.parametrize("nome, curto, artigo, certo", (
    ("Banco Gama", "Ban", "a", "do Banco Gama"),  # o nome curto é só um pedaço da palavra
    ("Grupo Certy", "Certy", "a", "do Grupo Certy"),  # nas telas, "a Certy"; o nome por extenso continua "o Grupo"
    ("AR Certy", "Certy", "o", "da AR Certy"),
    ("Certificadora Grupo Alfa", "Grupo Alfa", "o", "da Certificadora Grupo Alfa"),
    ("Certificado Fácil", "Fácil", "o", "do Certificado Fácil"),  # a primeira palavra não diz: o da marca
    ("Ponto Certo", "Ponto Certo", "a", "da Ponto Certo"),  # escolhido em Configurações > Marca > Como se fala
    ("Ponto Certo Certificados", "Ponto Certo", "a", "da Ponto Certo Certificados"),
    ("MS Certificação Digital", "MS", "a", "da MS Certificação Digital"),
))
def test_o_artigo_do_nome_por_extenso(nome, curto, artigo, certo):
    assert marca.frase({"nome": nome, "curto": curto, "artigo": artigo}, "de", nome=True) == certo


def test_o_nome_curto_nao_muda_o_artigo_do_nome_por_extenso_nas_mensagens(marcas):
    with sessao() as db:
        linha = db.execute(select(MarcaAR).where(MarcaAR.tenant_id == marcas.certy)).scalars().first() or MarcaAR(
            tenant_id=marcas.certy)
        linha.curto, linha.artigo = "Certy", ""
        db.add(linha)
        db.flush()
        marca.esquecer(marcas.certy)
        try:
            pessoa = db.get(Usuario, marcas.certy_admin.id)
            assert marca.da_ar(db, marcas.certy)["artigo"] == "a"
            assert marca.aplicar("Aqui é Ana, da {minha_empresa}. Fale com a MS.", pessoa, marcas.certy) == (
                "Aqui é Ana, do {minha_empresa}. Fale com o Grupo Certy.")
        finally:
            db.rollback()
            marca.esquecer(marcas.certy)


def test_as_telas_do_admin_master_dizem_do_grupo_certy_e_da_ms(cliente, csrf, marcas, monkeypatch):
    with sessao() as db:
        ars = {}
        for ar, artigo in ((marcas.ms, "a"), (marcas.certy, "o")):
            with config_da_ar(db, ar):
                ligados = {f"m__{m}": "on" for m, ligado in autorizacao.modulos_ligados(db).items() if ligado}
            ars[ar] = (artigo, db.get(Tenant, ar).nome, ligados)
    painel = cliente.get("/master").text
    try:
        for ar, (artigo, nome, ligados) in ars.items():
            for texto in (f"Suspender {artigo} {nome}?", f"Motivo de entrar n{artigo} {nome}",
                          f"Salvar módulos d{artigo} {nome}"):
                assert texto in painel, texto
            salvos = cliente.post(f"/master/ar/{ar}/modulos", data={"csrf": csrf} | ligados).text
            assert f"Módulos d{artigo} {nome} salvos." in salvos
            entrar = {"csrf": csrf, "motivo": "conferir os textos da entrada"}
            dentro = cliente.post(f"/master/entrar/{ar}", data=entrar).text
            assert f"Você entrou n{artigo} {nome}: por até 2 horas" in dentro
            assert f"Você está dentro <b>d{artigo} {nome}</b>: vê e mexe só no que é desta AR" in dentro
            with monkeypatch.context() as m:
                m.setattr(master, "PRAZO_ENTRADA_SEG", -60)  # a entrada já nasce vencida: a tela seguinte avisa e sai
                vencida = cliente.post(f"/master/entrar/{ar}", data=entrar).text
            assert f"Sua entrada n{artigo} {nome} terminou" in vencida and "Você está dentro" not in vencida
    finally:
        cliente.post("/master/sair", data={"csrf": csrf})  # uma falha no meio não deixa os outros testes dentro da marca


def test_a_tela_da_renovacao_diz_do_grupo_certy(cliente, marcas):
    """Os quadros 1 e 4: de quem é a configuração e quem ainda não tem a arte do aviso."""
    da_equipe = _entrar(marcas.certy_admin.email).get("/renovacao").text
    assert "Tudo na Renovação é só do Grupo Certy: dono" in da_equipe
    assert "O Grupo Certy ainda não tem a página da arte do aviso" in da_equipe
    with _dentro(cliente, marcas.certy):
        assert "O Grupo Certy ainda não tem a arte do" in cliente.get("/renovacao").text


def test_as_telas_de_mensagens_mostram_como_o_nome_da_marca_sai(cliente, marcas):
    """A dica do campo {minha_empresa}, na Renovação e nas Empresas novas."""
    dica = '("da {minha_empresa}" sai "do Grupo Certy")'
    with _dentro(cliente, marcas.certy):
        for tela in ("/renovacao", "/empresas-novas"):
            assert dica in cliente.get(tela).text, tela


def test_o_aviso_da_api_oficial_diz_de_quem_e(cliente, marcas, contas_oficiais, monkeypatch):
    """O modelo pedido à Meta e a prévia dele na tela WhatsApp. O da MS é o mesmo texto que ela já aprovou."""
    chamadas = _meta(monkeypatch)
    for ar, certo in ((marcas.ms, "Aqui é da MS Certificação Digital."), (marcas.certy, "Aqui é do Grupo Certy.")):
        with _dentro(cliente, ar):
            assert certo in cliente.get("/whatsapp").text
        with sessao() as db:
            conta = whatsapp_oficial.conta_da_ar(db, ar)
            for modelo in whatsapp_oficial.modelos_da_conta(db, conta).values():
                db.delete(modelo)
            db.flush()
            chamadas.clear()
            assert whatsapp_oficial.pedir_modelos_renovacao(db, conta) == []
            pedidos = [next(parte["text"] for parte in kw["json"]["components"] if parte["type"] == "BODY")
                       for metodo, url, kw in chamadas if metodo == "POST" and url.endswith("/message_templates")]
            gravados = [modelo.corpo for modelo in whatsapp_oficial.modelos_da_conta(db, conta).values()]
            assert len(pedidos) == len(gravados) == len(whatsapp_oficial.NOMES_DOS_MODELOS)
            assert all(corpo.startswith(f"Olá, {{{{1}}}}! {certo}\n") for corpo in pedidos + gravados), pedidos + gravados
            db.rollback()


def test_a_ia_sabe_de_quem_e_a_mensagem(marcas, monkeypatch):
    """O pedido para a IA escrever os toques: "a SDR virtual do Grupo Certy", "da MS Certificação Digital"."""
    pedidos = []

    def perguntar(db, pedido, *a, **k):
        pedidos.append(pedido)
        raise sdr.ia.ErroDaIA("de mentira")

    monkeypatch.setattr(sdr.ia, "disponivel", lambda *a, **k: True)
    monkeypatch.setattr(sdr.ia, "perguntar", perguntar)
    with sessao() as db:
        for ar, quem, certo in ((marcas.ms, marcas.ms_admin, "da MS Certificação Digital"),
                                (marcas.certy, marcas.certy_admin, "do Grupo Certy")):
            lead = Lead(empresa="Empresa da IA", cidade="Recife", tenant_id=ar)
            db.add(lead)
            db.flush()
            sdr.gerar_mensagens(db, lead, db.get(Usuario, quem.id))
            assert pedidos.pop().startswith(f"Você é a SDR virtual {certo}.")
        db.rollback()


SEM_CONTRAIR = re.compile(r"\b(?:de|em|por) (?:o|a|os|as)\b|\{", re.I)  # "de os clientes", "em o caixa", {campo} sem valor


def test_os_modelos_do_segmento_dizem_dos_clientes(cliente):
    """"os certificados dos clientes do escritório", "cada renovação das empresas atendidas": nos modelos por segmento e
    nos textos de cada tom, em todos os segmentos."""
    for codigo, segmento in modelos_segmento.SEGMENTOS.items():
        assert re.match(r"(?:os|as) \w", segmento["clientes"]), segmento["clientes"]  # "d{clientes}" precisa disto
        for m in modelos_segmento.modelos_do_segmento(codigo):
            texto = m["corpo"].replace("{{", "").replace("}}", "")
            assert not SEM_CONTRAIR.search(texto), texto
    with sessao() as db:
        valores = {"nome": "Ana", "empresa": "Empresa dos Textos", "vendedor": "Bia", "cidade": "Recife"}
        categorias = db.execute(select(Categoria).where(Categoria.codigo.in_(modelos_segmento.SEGMENTOS))).scalars().all()
        assert len(categorias) == len(modelos_segmento.SEGMENTOS)
        for tom in tons.REGISTRO:
            for categoria in [*categorias, None]:  # None = o segmento não está confirmado
                lead = Lead(empresa="Empresa dos Textos", cidade="Recife", categoria=categoria)
                prontos = [t for t, _ in tons.textos(db, lead, None, valores, tom, "Vamos conversar?",
                                                     categoria is not None).values()]
                for angulo in tons.SEGUINTES[tons.REGISTRO[tom]]:
                    prontos.append(tons.primeiro_toque(db, lead, None, valores, tom, angulo, "Vamos conversar?",
                                                       categoria is not None)[0])
                for texto in prontos:
                    assert not SEM_CONTRAIR.search(texto), texto
        db.rollback()


def test_o_texto_ja_gravado_tambem_passa_a_dizer_dos_clientes(cliente, marcas):
    """O texto do sistema é corrigido onde já estava gravado (o modelo, na publicação; a mensagem montada e a cópia do
    modelo, ao sair); o que a equipe escreveu nele fica."""
    antes = ("Os certificados de os clientes do escritório são renovados de tempos em tempos. Escrito pela equipe: fale de "
             "os meninos e do bairro onde os clientes do escritório moram.")
    depois = antes.replace("certificados de os clientes", "certificados dos clientes")
    assert "dados:modelos-dos-clientes" in banco.AJUSTES_DE_DADOS  # sem isto, a publicação não corrige os modelos
    with sessao() as db:
        modelo = db.execute(select(Template).where(Template.categoria == "contabil", Template.canal == "whatsapp",
                                                   Template.corpo.like("%renovados de tempos em tempos%"))).scalar_one()
        modelo.corpo = antes
        db.flush()
        modelos_segmento.garantir(db)
        assert modelo.corpo == depois
        for quem in (marcas.ms_admin, marcas.certy_admin):
            assert marca.aplicar(antes, db.get(Usuario, quem.id)) == depois
        db.rollback()
    # o segmento que não está confirmado
    assert modelos_segmento.dos_clientes("os certificados de os clientes de vocês") == "os certificados dos clientes de vocês"
