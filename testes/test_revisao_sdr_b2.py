"""Revisão de 04/12/2026, passo sdr-b2 (Renovação): o SAIR é ligado ao aviso de renovação do canal e do número por onde
o cliente respondeu (o e-mail do aviso, que sai umas 2 h depois do WhatsApp, não vale para o SAIR do WhatsApp; o número
oficial olha só o que saiu por ele; o bloqueio do WhatsApp Leads, só o que saiu pelos números QR); a resposta de um
celular com vários leads vai para o que recebeu o último WhatsApp; Reabrir devolve os avisos ao certificado; o teto de
WhatsApps de renovação por dia conta só os avisos da marca. A Meta e o WhatsApp Leads são imitados: nada sai de
verdade."""

import hashlib
import hmac
import json
from collections import Counter
from datetime import date, timedelta

from sqlalchemy import select

from app import empresas_novas, renovacao, rotinas, sdr
from app.banco import agora, sessao
from app.leads_servico import limpar_campos
from app.modelos import (Campanha, Certificado, ComandoWhatsApp, Lead, Mensagem, MensagemOficial, Tarefa, Usuario)
from app.seguranca import limite_api, limite_pedidos
from test_whatsapp_oficial import NUMERO_ID, SEGREDO, _ars
from test_whatsapp_oficial_renovacao import _conta

OFICIAL_MS = f"oficial:{NUMERO_ID}"  # a conexão que whatsapp_oficial.enviar_toque grava no aviso


def _zerar_limites():
    for limite in (limite_api, limite_pedidos):
        for chave in list(limite._eventos):
            limite.zerar(chave)


def _sair_no_oficial(cliente, telefone: str, wamid: str):
    """O cliente escreve SAIR para o número oficial da MS (evento assinado com a chave da conta da MS)."""
    corpo = json.dumps({"entry": [{"changes": [{"value": {
        "metadata": {"phone_number_id": NUMERO_ID},
        "contacts": [{"wa_id": telefone, "profile": {"name": "Cliente"}}],
        "messages": [{"from": telefone, "id": wamid, "type": "text", "text": {"body": "SAIR"}}]}}]}]}).encode()
    assinatura = "sha256=" + hmac.new(SEGREDO.encode(), corpo, hashlib.sha256).hexdigest()
    return cliente.post("/api/webhooks/whatsapp", content=corpo,
                        headers={"x-hub-signature-256": assinatura, "content-type": "application/json"})


def _lead(db, empresa: str, whatsapp: str, ar: int, origem: str = renovacao.ORIGEM_LEAD) -> Lead:
    admin = db.execute(select(Usuario.id).where(Usuario.perfil == "admin")).scalars().first()
    lead = Lead(empresa=empresa, whatsapp=whatsapp, status="Aguardando resposta", vendedor_id=admin, origem=origem,
                tenant_id=ar)
    limpar_campos(lead)
    db.add(lead)
    db.flush()
    return lead


def _renovacao(db, lead: Lead, dias: int = 10) -> tuple[Certificado, Tarefa, Tarefa, Tarefa]:
    """A renovação do lead: o certificado, o 1º aviso (WhatsApp e e-mail, já saíram) e o lembrete marcado."""
    camp = Campanha(nome=f"Renovação revisão b2 {lead.empresa}", tipo="renovacao", status="ativa",
                    usuario_id=lead.vendedor_id, canais="whatsapp,email", aprovado_em=agora(), tenant_id=lead.tenant_id)
    db.add(camp)
    db.flush()
    cert = Certificado(origem="planilha", protocolo=f"REVB2{lead.id}{dias}", cliente_nome=lead.empresa,
                       tipo="e-CNPJ A1 12 meses", data_vencimento=date.today() + timedelta(days=dias), status="Ativo",
                       campanha_id=camp.id, lead_id=lead.id, whatsapp=lead.whatsapp, tenant_id=lead.tenant_id)
    db.add(cert)
    db.flush()
    tarefas = [Tarefa(tipo="prospeccao", lead_id=lead.id, campanha_id=camp.id, certificado_id=cert.id, canal=canal,
                      data=date.today() + timedelta(days=d), hora="10:17", status=status, angulo=angulo,
                      mensagem="Olá! Aviso de vencimento.", tenant_id=lead.tenant_id)
               for canal, angulo, d, status in (("whatsapp", "renov_aviso", 0, "feita"),
                                                ("email", "renov_aviso", 0, "feita"),
                                                ("whatsapp", "renov_lembrete", 4, "pendente"))]
    db.add_all(tarefas)
    db.flush()
    return cert, *tarefas


def _enviada(db, lead: Lead, canal: str, angulo: str, minutos_atras: int, tarefa: Tarefa | None = None,
             modo: str = "whatsapp-leads", conexao: str = "") -> Mensagem:
    """Uma mensagem que saiu para o lead há `minutos_atras` minutos."""
    msg = Mensagem(lead_id=lead.id, tarefa_id=tarefa.id if tarefa else None,
                   campanha_id=tarefa.campanha_id if tarefa else None, canal=canal, direcao="saida", angulo=angulo,
                   corpo="Olá! Mensagem de teste.", status="enviada", modo=modo, conexao=conexao,
                   tenant_id=lead.tenant_id, criado_em=agora() - timedelta(minutes=minutos_atras))
    db.add(msg)
    db.flush()
    return msg


def _pedidos_de_desbloqueio(db, telefone: str) -> int:
    return sum(json.loads(c.dados or "{}").get("telefone") == telefone for c in db.execute(
        select(ComandoWhatsApp).where(ComandoWhatsApp.acao == "desbloquear_contato")).scalars())


def _encerrar(db, *leads: int):
    """Nada destes testes sai nos outros testes."""
    for t in db.execute(select(Tarefa).where(Tarefa.lead_id.in_(leads), Tarefa.status == "pendente")).scalars():
        t.status = "cancelada"
    for camp in db.execute(select(Campanha).where(Campanha.id.in_(select(Tarefa.campanha_id).where(
            Tarefa.lead_id.in_(leads))))).scalars():
        camp.status = "cancelada"
    db.commit()


# ---------------------------------------------------------------- sdr-renovacao-4

def test_sair_no_whatsapp_nao_e_ligado_ao_email_do_aviso(cliente, monkeypatch):
    """O cenário da revisão: o contador recebe o WhatsApp das Empresas novas da empresa X; meia hora depois sai o e-mail
    do aviso de renovação de outro cliente dele (Y, o mesmo celular; o WhatsApp do aviso saiu umas 2 h antes); ele
    responde SAIR no WhatsApp. O SAIR é do WhatsApp das Empresas novas: X e Y ficam com opt-out e o número continua
    bloqueado no WhatsApp Leads. Antes o e-mail era a "última mensagem": paravam só os avisos de Y, sem opt-out, o
    número era desbloqueado e X continuava recebendo."""
    monkeypatch.setattr(rotinas, "responder_automaticamente", lambda *a, **k: None)  # nada sai neste teste
    telefone = "5581994720101"
    ms, _ = _ars()
    with sessao() as db:
        x = _lead(db, "EMPRESA NOVA X REVISAO B2 LTDA", "(81) 99472-0101", ms, empresas_novas.ORIGEM)
        y = _lead(db, "CLIENTE Y RENOVACAO REVISAO B2 LTDA", "(81) 99472-0101", ms)
        cert, zap, email, lembrete = _renovacao(db, y)
        _enviada(db, y, "whatsapp", "renov_aviso", 150, zap)
        _enviada(db, x, "whatsapp", "venda_boas_vindas", 60)
        _enviada(db, y, "email", "renov_aviso", 30, email, modo="api")
        db.commit()
        x_id, y_id, cert_id, lembrete_id = x.id, y.id, cert.id, lembrete.id
    with sessao() as db:  # o WhatsApp Leads bloqueia o número no SAIR e manda a mensagem
        sdr.aplicar_novidades_whatsapp(db, {"bloqueados": [telefone], "recebidas": [
            {"telefone": telefone, "texto": "SAIR", "conexao": "principal"}]})
    with sessao() as db:
        assert db.get(Lead, x_id).opt_out and db.get(Lead, y_id).opt_out
        assert db.get(Certificado, cert_id).status == "Ativo"  # não virou "SAIR só daquela renovação"
        assert db.get(Tarefa, lembrete_id).status == "cancelada"  # o opt-out para tudo
        assert _pedidos_de_desbloqueio(db, telefone) == 0
        _encerrar(db, x_id, y_id)


def test_sair_num_numero_qr_nao_e_ligado_ao_aviso_do_numero_oficial(cliente):
    """O contador recebeu pelo número QR o WhatsApp das Empresas novas da empresa X e, depois, pelo número oficial (outra
    conversa no celular), o aviso de renovação de outro cliente dele (Y). O SAIR chega pelo bloqueio do WhatsApp Leads
    (número QR): é resposta às Empresas novas, e os dois ficam com opt-out. Antes o aviso do número oficial, o último
    WhatsApp, fazia o SAIR parar só aquela renovação e o número QR era desbloqueado."""
    telefone = "5581994720102"
    ms, _ = _ars()
    with sessao() as db:
        x = _lead(db, "EMPRESA NOVA QR REVISAO B2 LTDA", "(81) 99472-0102", ms, empresas_novas.ORIGEM)
        y = _lead(db, "CLIENTE OFICIAL REVISAO B2 LTDA", "(81) 99472-0102", ms)
        cert, zap, _, _ = _renovacao(db, y)
        _enviada(db, x, "whatsapp", "venda_boas_vindas", 120)
        _enviada(db, y, "whatsapp", "renov_aviso", 30, zap, modo="oficial", conexao=OFICIAL_MS)
        db.commit()
        x_id, y_id, cert_id = x.id, y.id, cert.id
    with sessao() as db:
        sdr.aplicar_novidades_whatsapp(db, {"bloqueados": [telefone]})
    with sessao() as db:
        assert db.get(Lead, x_id).opt_out and db.get(Lead, y_id).opt_out
        assert db.get(Certificado, cert_id).status == "Ativo"
        assert _pedidos_de_desbloqueio(db, telefone) == 0
        _encerrar(db, x_id, y_id)


def test_sair_no_numero_oficial_vale_o_aviso_que_saiu_por_ele(cliente):
    """O cliente recebeu pelo número oficial da MS o aviso de renovação de um certificado e, depois, pelo número QR do
    Grupo Certy, o aviso de outro (o mesmo celular nas duas marcas). Ele escreve SAIR para o número oficial da MS: param
    os avisos da renovação da MS, sem opt-out, e a do Grupo Certy continua. Antes valia o último WhatsApp de qualquer
    número e marca: paravam os avisos do Grupo Certy e os da MS continuavam."""
    _zerar_limites()
    ms, certy = _ars()
    with sessao() as db:
        _conta(db)
        da_ms = _lead(db, "CLIENTE MS OFICIAL REVISAO B2 LTDA", "(81) 99472-0103", ms)
        da_certy = _lead(db, "CLIENTE CERTY QR REVISAO B2 LTDA", "(81) 99472-0103", certy)
        cert_ms, zap_ms, _, lembrete_ms = _renovacao(db, da_ms)
        cert_certy, zap_certy, _, lembrete_certy = _renovacao(db, da_certy, dias=12)
        _enviada(db, da_ms, "whatsapp", "renov_aviso", 120, zap_ms, modo="oficial", conexao=OFICIAL_MS)
        _enviada(db, da_certy, "whatsapp", "renov_aviso", 30, zap_certy, conexao="teste_grupo-certy")
        db.commit()
        ids = {"ms": da_ms.id, "certy": da_certy.id}
        certs, lembretes = (cert_ms.id, cert_certy.id), (lembrete_ms.id, lembrete_certy.id)
    try:
        assert _sair_no_oficial(cliente, "5581994720103", "wamid.REVB2-SAIR-OFICIAL").status_code == 200
        with sessao() as db:
            assert not db.get(Lead, ids["ms"]).opt_out and not db.get(Lead, ids["certy"]).opt_out
            assert db.get(Certificado, certs[0]).status == "Avisos cancelados"  # a renovação da MS parou
            assert db.get(Tarefa, lembretes[0]).status == "cancelada"
            assert db.get(Certificado, certs[1]).status == "Ativo"  # a do Grupo Certy continua
            assert db.get(Tarefa, lembretes[1]).status == "pendente"
    finally:
        with sessao() as db:
            for m in db.execute(select(MensagemOficial).where(MensagemOficial.wamid.like("wamid.REVB2-%"))).scalars():
                db.delete(m)
            db.flush()
            _encerrar(db, *ids.values())


def test_sair_por_email_vale_o_aviso_por_email(cliente):
    """A resposta por e-mail olha os e-mails: o cliente responde SAIR ao e-mail do aviso de renovação e, entre o e-mail e
    a resposta, recebeu um WhatsApp de outra campanha. Param só os avisos daquela renovação, sem opt-out (como no
    WhatsApp). Antes o WhatsApp era a "última mensagem" e o SAIR do e-mail parava tudo."""
    ms, _ = _ars()
    with sessao() as db:
        lead = _lead(db, "CLIENTE EMAIL REVISAO B2 LTDA", "(81) 99472-0104", ms)
        cert, _, email, lembrete = _renovacao(db, lead)
        _enviada(db, lead, "email", "renov_aviso", 120, email, modo="api")
        _enviada(db, lead, "whatsapp", "venda_boas_vindas", 30)
        sdr.processar_resposta(db, lead, "SAIR", "email")
        assert not lead.opt_out
        assert cert.status == "Avisos cancelados" and lembrete.status == "cancelada"
        db.rollback()


# ---------------------------------------------------------------- sdr-renovacao-8

def test_resposta_de_celular_com_varias_empresas_vai_para_a_que_recebeu(cliente, monkeypatch):
    """Duas empresas novas com o mesmo celular (o do contador) na MS, e uma terceira que nunca recebeu nada. O WhatsApp de
    hoje foi para a mais recente; a resposta entra nela (e cancela os toques dela), e a de semanas atrás continua como
    estava. Antes ia para a que o banco devolvesse primeiro (a mais antiga)."""
    monkeypatch.setattr(rotinas, "responder_automaticamente", lambda *a, **k: None)
    telefone = "5581994720105"
    ms, _ = _ars()
    with sessao() as db:
        empresas = [_lead(db, f"EMPRESA NOVA {nome} REVISAO B2 LTDA", "(81) 99472-0105", ms, empresas_novas.ORIGEM)
                    for nome in ("ANTIGA", "RECENTE", "SEM MENSAGEM")]
        antiga, recente, sem_mensagem = empresas
        _enviada(db, antiga, "whatsapp", "venda_boas_vindas", 60 * 24 * 20)  # há 20 dias
        _enviada(db, recente, "whatsapp", "venda_boas_vindas", 30)
        toques = {}
        for lead in (antiga, recente):
            t = Tarefa(tipo="prospeccao", lead_id=lead.id, canal="whatsapp", data=date.today() + timedelta(days=2),
                       hora="10:00", status="pendente", angulo="venda_lembrete", mensagem="Lembrete.", tenant_id=ms)
            db.add(t)
            db.flush()
            toques[lead.id] = t.id
        db.commit()
        ids = [e.id for e in empresas]
        assert [l.id for l in sdr.leads_pelo_telefone(db, telefone, ms)] == [recente.id, antiga.id, sem_mensagem.id]
        assert sdr.lead_pelo_telefone(db, telefone, ms).id == recente.id
    with sessao() as db:
        sdr.aplicar_novidades_whatsapp(db, {"recebidas": [
            {"telefone": telefone, "texto": "Não tenho interesse, obrigado.", "conexao": "principal"}]})
    with sessao() as db:
        donos = set(db.execute(select(Mensagem.lead_id).where(Mensagem.lead_id.in_(ids), Mensagem.direcao == "entrada"))
                    .scalars())
        assert donos == {ids[1]}  # a recente
        assert db.get(Tarefa, toques[ids[1]]).status == "cancelada"
        assert db.get(Tarefa, toques[ids[0]]).status == "pendente"  # a antiga não foi mexida
        _encerrar(db, *ids)


# ---------------------------------------------------------------- sdr-renovacao-5

def test_reabrir_devolve_os_avisos_ao_certificado(cliente):
    """Dois certificados do contato na mesma onda. A equipe marca o primeiro como Renovado por engano (os avisos passam
    para o segundo) e clica em Reabrir: os avisos voltam a ser guiados por ele, e ele volta à lista do aviso. Antes ficava
    Ativo, preso à campanha e sem aviso nenhum (fora de certificados_do_aviso e de a_avisar). Com a campanha já acabada,
    Reabrir continua devolvendo o certificado à fila."""
    ms, _ = _ars()
    with sessao() as db:
        lead = _lead(db, "CONTADOR DOIS CERTIFICADOS REVISAO B2 LTDA", "(81) 99472-0106", ms)
        primeiro, _, _, lembrete = _renovacao(db, lead)
        segundo = Certificado(origem="planilha", protocolo=f"REVB2{lead.id}SEG", cliente_nome="SEGUNDO CLIENTE LTDA",
                              tipo="e-CNPJ A1 12 meses", data_vencimento=primeiro.data_vencimento + timedelta(days=3),
                              status="Ativo", campanha_id=primeiro.campanha_id, lead_id=lead.id,
                              whatsapp=lead.whatsapp, tenant_id=ms)
        db.add(segundo)
        db.flush()
        renovacao.mudar_situacao(db, primeiro, "Renovado", None)
        assert lembrete.status == "pendente" and lembrete.certificado_id == segundo.id
        assert renovacao.mudar_situacao(db, primeiro, "Ativo", None) == 0  # Reabrir
        assert primeiro.status == "Ativo" and primeiro.campanha_id == segundo.campanha_id
        assert lembrete.certificado_id == primeiro.id
        assert [c.id for c in renovacao.certificados_do_aviso(db, lembrete)] == [primeiro.id, segundo.id]
        # a campanha acabou (nenhum aviso em aberto): Reabrir devolve à fila, como antes
        renovacao.mudar_situacao(db, primeiro, "Renovado", None)
        lembrete.status = "cancelada"
        renovacao.mudar_situacao(db, primeiro, "Ativo", None)
        assert primeiro.campanha_id is None
        db.rollback()


def test_reabrir_depois_do_sair_com_avisos_de_outra_onda_volta_para_a_fila(cliente):
    """O contato pediu SAIR de um aviso (os avisos daquela renovação pararam) e tem, na mesma campanha, os avisos de
    outro certificado que vence bem depois. A equipe reabre o certificado: ele volta para a fila e pode entrar numa
    campanha nova. Antes ficava preso à campanha, sem aviso nenhum."""
    ms, _ = _ars()
    with sessao() as db:
        lead = _lead(db, "CLIENTE REABRIR SAIR REVISAO B2 LTDA", "(81) 99472-0107", ms)
        cert, zap, _, lembrete = _renovacao(db, lead)
        depois = Certificado(origem="planilha", protocolo=f"REVB2{lead.id}DEP", cliente_nome="OUTRA ONDA LTDA",
                             tipo="e-CPF A1 12 meses",
                             data_vencimento=cert.data_vencimento + timedelta(days=renovacao.janela(db) + 5),
                             status="Ativo", campanha_id=cert.campanha_id, lead_id=lead.id, whatsapp=lead.whatsapp,
                             tenant_id=ms)
        db.add(depois)
        db.flush()
        da_outra_onda = Tarefa(tipo="prospeccao", lead_id=lead.id, campanha_id=cert.campanha_id,
                               certificado_id=depois.id, canal="whatsapp", data=date.today() + timedelta(days=20),
                               hora="10:17", status="pendente", angulo="renov_aviso", mensagem="Olá!", tenant_id=ms)
        db.add(da_outra_onda)
        db.flush()
        assert renovacao.sair_dos_avisos(db, lead, "teste", zap)
        assert cert.status == "Avisos cancelados" and lembrete.status == "cancelada"
        assert da_outra_onda.status == "pendente"
        renovacao.mudar_situacao(db, cert, "Ativo", None)  # Reabrir
        assert cert.status == "Ativo" and cert.campanha_id is None and not cert.fora_motivo
        assert cert.id in {c.id for c in renovacao.a_avisar(db, ar=ms)}  # entra na próxima campanha
        assert da_outra_onda.certificado_id == depois.id  # os avisos da outra onda não mudam
        db.rollback()


# ---------------------------------------------------------------- sdr-renovacao-13

def test_teto_de_whatsapps_por_dia_conta_so_os_avisos_da_marca(cliente, monkeypatch):
    """A montagem, a aprovação e a rotina de hora em hora (feriados) rodam sem tela e enxergam todas as marcas: os
    avisos de uma campanha do Grupo Certy ocupavam as vagas do teto diário da MS (o teto é o do número de cada marca).
    Agora cada uma conta só os avisos das campanhas dela."""
    ms, certy = _ars()
    hoje, dia = date.today(), date.today() + timedelta(days=3)
    with sessao() as db:
        antes_ms, antes_todas = renovacao.carga_marcada(db, hoje, ar=ms)[dia], renovacao.carga_marcada(db, hoje)[dia]
        lead = _lead(db, "CLIENTE TETO CERTY REVISAO B2 LTDA", "(81) 99472-0108", certy)
        _, _, _, lembrete = _renovacao(db, lead)
        lembrete.data = dia
        db.flush()
        assert renovacao.carga_marcada(db, hoje, ar=ms)[dia] == antes_ms  # o aviso do Grupo Certy não conta na MS
        assert renovacao.carga_marcada(db, hoje, ar=certy)[dia] >= 1
        assert renovacao.carga_marcada(db, hoje)[dia] == antes_todas + 1  # sem marca: todas, como antes
        # quem calcula as datas conta na marca da campanha
        marcas = []

        def espiao(db, desde, ignorar_campanha=None, ar=None):
            marcas.append(ar)
            return Counter()

        monkeypatch.setattr(renovacao, "carga_marcada", espiao)
        renovacao.datas_da_campanha(db, [], ar=certy)  # montagem
        camp = db.get(Campanha, lembrete.campanha_id)
        atrasado = Tarefa(tipo="prospeccao", lead_id=lead.id, campanha_id=camp.id, canal="whatsapp",
                          data=hoje - timedelta(days=1), hora="10:00", status="rascunho", angulo="renov_aviso",
                          mensagem="Olá!", tenant_id=certy)
        db.add(atrasado)
        db.flush()
        renovacao.reajustar_na_aprovacao(db, camp, [atrasado])  # aprovada depois
        monkeypatch.setattr(renovacao, "dias_sem_envio", lambda db, pessoa=None: frozenset({dia}))  # o dia é feriado
        renovacao._remarcar_feriados_da_marca(db, hoje, False, certy)
        assert marcas == [certy, certy, certy]
        db.rollback()
