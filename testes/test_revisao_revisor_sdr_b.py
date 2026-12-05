"""Revisão de 05/12/2026, conferência dos passos sdr-b1, sdr-b2 e sdr-bX. No celular do contador, o número oficial (API
da Meta) e os números QR (WhatsApp Leads) são conversas separadas: a resposta é do lead que recebeu o último WhatsApp
pela conversa por onde ela chegou (antes, do último WhatsApp de qualquer número), e o pedido para sair que a IA SDR
entende ("Quero sair dessa lista") olha o aviso de renovação dessa mesma conversa, como o SAIR escrito. E, no servidor,
o SAIR que veio nas respostas da troca diz por qual número QR ele chegou, como no computador (antes a ponte tirava as
respostas dessa conta). A Meta e o WhatsApp Leads são imitados: nada sai de verdade."""

from datetime import date, timedelta

from sqlalchemy import select

from app import empresas_novas, rotinas, sdr
from app.banco import gravar_config, ler_config_int, sessao
from app.modelos import Certificado, Lead, Mensagem, MensagemOficial, Tarefa
from test_revisao_sdr_b1 import (CAB_PONTE, _assinado, _descartar_oportunidades, _evento, _ponte_ligada, _texto,
                                 _zerar_limites)
from test_revisao_sdr_b2 import OFICIAL_MS, _encerrar, _enviada, _lead, _renovacao
from test_revisao_sdr_bx import QR_CERTY, QR_MS, _numeros_qr
from test_whatsapp_oficial import NUMERO_ID, SEGREDO, _ars
from test_whatsapp_oficial_renovacao import _conta


def _com_entrada(db, *leads: int) -> set[int]:
    """Quais destes leads receberam a resposta (mensagem de entrada)."""
    return set(db.execute(select(Mensagem.lead_id).where(Mensagem.lead_id.in_(leads), Mensagem.direcao == "entrada"))
               .scalars())


def test_resposta_pelo_numero_qr_vai_para_a_empresa_da_conversa_qr(cliente, monkeypatch):
    """O contador tem na MS a empresa nova X (WhatsApp pelo número QR há 1 h) e o cliente Y da Renovação (aviso pelo
    número oficial há 30 min). Ele responde na conversa do número QR: a resposta é de X, e o lembrete da renovação de Y
    continua. Antes ia para Y (o último WhatsApp de qualquer número), o lembrete de Y era cancelado e X seguia
    recebendo os toques."""
    monkeypatch.setattr(rotinas, "responder_automaticamente", lambda *a, **k: None)  # nada sai neste teste
    ms, certy = _ars()
    with sessao() as db:
        _numeros_qr(db, ms, certy)
        x = _lead(db, "EMPRESA NOVA X CONVERSA QR REVISOR LTDA", "(81) 99474-0001", ms, empresas_novas.ORIGEM)
        y = _lead(db, "CLIENTE Y CONVERSA OFICIAL REVISOR LTDA", "(81) 99474-0001", ms)
        _, zap, _, lembrete = _renovacao(db, y)
        _enviada(db, x, "whatsapp", "venda_boas_vindas", 60, conexao=QR_MS)
        _enviada(db, y, "whatsapp", "renov_aviso", 30, zap, modo="oficial", conexao=OFICIAL_MS)
        db.commit()
        x_id, y_id, lembrete_id = x.id, y.id, lembrete.id
    with sessao() as db:
        sdr.aplicar_novidades_whatsapp(db, {"recebidas": [
            {"telefone": "5581994740001", "texto": "Não tenho interesse, obrigado.", "conexao": QR_MS}]})
    with sessao() as db:
        assert _com_entrada(db, x_id, y_id) == {x_id}
        assert db.get(Tarefa, lembrete_id).status == "pendente"  # a renovação de Y segue
        _encerrar(db, x_id, y_id)


def test_resposta_pelo_numero_oficial_vai_para_o_cliente_do_aviso(cliente, monkeypatch):
    """O contrário: o aviso de renovação de Y saiu pelo número oficial há 2 h e, depois, o WhatsApp das Empresas novas
    de X pelo número QR. O que o contador escreve para o número oficial é de Y (na tela API Oficial e na IA SDR), e os
    toques de X continuam. Antes ia para X, o último WhatsApp de qualquer número."""
    _zerar_limites()
    monkeypatch.setattr(rotinas, "responder_automaticamente", lambda *a, **k: None)
    ms, certy = _ars()
    with sessao() as db:
        _conta(db)
        _numeros_qr(db, ms, certy)
        x = _lead(db, "EMPRESA NOVA X CONVERSA QR DOIS REVISOR LTDA", "(81) 99474-0002", ms, empresas_novas.ORIGEM)
        y = _lead(db, "CLIENTE Y CONVERSA OFICIAL DOIS REVISOR LTDA", "(81) 99474-0002", ms)
        _, zap, _, _ = _renovacao(db, y)
        _enviada(db, y, "whatsapp", "renov_aviso", 120, zap, modo="oficial", conexao=OFICIAL_MS)
        _enviada(db, x, "whatsapp", "venda_boas_vindas", 30, conexao=QR_MS)
        toque_x = Tarefa(tipo="prospeccao", lead_id=x.id, canal="whatsapp", data=date.today() + timedelta(days=2),
                         hora="10:00", status="pendente", angulo="venda_lembrete", mensagem="Lembrete.", tenant_id=ms)
        db.add(toque_x)
        db.commit()
        x_id, y_id, toque_id = x.id, y.id, toque_x.id
    try:
        resposta = _evento(NUMERO_ID, _texto("5581994740002", "Pode me ligar amanhã para renovar?",
                                             "wamid.REVSDRB-OFICIAL"))
        assert _assinado(cliente, resposta, SEGREDO).status_code == 200
        with sessao() as db:
            assert _com_entrada(db, x_id, y_id) == {y_id}
            guardada = db.execute(select(MensagemOficial).where(MensagemOficial.wamid == "wamid.REVSDRB-OFICIAL")
                                  .execution_options(sem_filtro_de_ar=True)).scalars().one()
            assert guardada.lead_id == y_id  # a conversa da tela API Oficial é a de Y
            assert db.get(Tarefa, toque_id).status == "pendente"  # os toques de X continuam
    finally:
        with sessao() as db:
            for m in db.execute(select(MensagemOficial).where(MensagemOficial.wamid.like("wamid.REVSDRB-%"))
                                .execution_options(sem_filtro_de_ar=True)).scalars():
                db.delete(m)
            db.commit()
            _descartar_oportunidades(db, x_id, y_id)
            _encerrar(db, x_id, y_id)


def test_sair_nas_respostas_da_troca_diz_o_numero_qr_tambem_no_servidor(cliente, monkeypatch):
    """No servidor (ponte), o SAIR veio nas respostas da mesma troca, pelo número QR do Grupo Certy, e a cópia das
    conversas não o trouxe (ex.: deu erro ao guardar). Sai só o lead do Grupo Certy. Antes a ponte tirava as respostas
    da conta dos bloqueados e valia a marca do último WhatsApp pelos números QR: a MS, que não recebeu o SAIR."""
    _ponte_ligada(monkeypatch)
    ms, certy = _ars()
    with sessao() as db:
        _numeros_qr(db, ms, certy)
        da_ms = _lead(db, "CONTABIL TROCA MS REVISOR LTDA", "(81) 99474-0003", ms, empresas_novas.ORIGEM)
        da_certy = _lead(db, "CONTABIL TROCA CERTY REVISOR LTDA", "(81) 99474-0003", certy, empresas_novas.ORIGEM)
        _enviada(db, da_certy, "whatsapp", "venda_boas_vindas", 120, conexao=QR_CERTY)
        _enviada(db, da_ms, "whatsapp", "venda_boas_vindas", 30, conexao=QR_MS)
        gravar_config(db, "wl_conv_pendente", "0")
        db.commit()
        ms_id, certy_id = da_ms.id, da_certy.id
        base = ler_config_int(db, "wl_ultimo_id", 0)
    novidades = {"bloqueados": ["+5581994740003"], "envios": [], "ultimo_id": base + 1,
                 "recebidas": [{"id": base + 1, "telefone": "5581994740003", "texto": "SAIR", "conexao": QR_CERTY}]}
    r = cliente.post("/api/ponte/retorno", headers=CAB_PONTE, json={"novidades": novidades})
    assert r.status_code == 200
    with sessao() as db:
        assert db.get(Lead, certy_id).opt_out
        assert not db.get(Lead, ms_id).opt_out  # o contato continua nas listas da MS
        _encerrar(db, ms_id, certy_id)


def test_quero_sair_pelo_numero_qr_e_opt_out_mesmo_com_aviso_no_numero_oficial(cliente, monkeypatch):
    """O cliente Y da Renovação recebeu um WhatsApp pelo número QR (há 1 h) e, depois, o aviso de vencimento pelo
    número oficial (há 30 min). Na conversa do número QR ele escreve "Quero sair dessa lista" (a IA SDR entende SAIR):
    é opt-out, como o SAIR escrito para o número QR. Antes valia o aviso do número oficial, de outra conversa: parava
    só aquela renovação, sem opt-out, e o contato seguia nas listas."""
    monkeypatch.setattr(rotinas, "responder_automaticamente", lambda *a, **k: None)
    ms, certy = _ars()
    with sessao() as db:
        _numeros_qr(db, ms, certy)
        y = _lead(db, "CLIENTE Y SAIR PELO QR REVISOR LTDA", "(81) 99474-0004", ms)
        cert, zap, _, _ = _renovacao(db, y)
        _enviada(db, y, "whatsapp", "venda_boas_vindas", 60, conexao=QR_MS)
        _enviada(db, y, "whatsapp", "renov_aviso", 30, zap, modo="oficial", conexao=OFICIAL_MS)
        db.commit()
        y_id, cert_id = y.id, cert.id
    with sessao() as db:
        sdr.aplicar_novidades_whatsapp(db, {"recebidas": [
            {"telefone": "5581994740004", "texto": "Quero sair dessa lista", "conexao": QR_MS}]})
    with sessao() as db:
        assert db.get(Lead, y_id).opt_out
        assert db.get(Certificado, cert_id).status == "Ativo"  # não virou "SAIR só daquela renovação"
        _encerrar(db, y_id)


def test_quero_sair_pelo_numero_oficial_para_so_o_aviso_dele(cliente, monkeypatch):
    """O contrário: o aviso de vencimento de Y saiu pelo número oficial (há 2 h) e, depois, um WhatsApp pelo número QR
    (há 30 min). Para o número oficial ele escreve "Quero sair dessa lista": param só os avisos daquela renovação, sem
    opt-out, como o SAIR escrito para o número oficial. Antes valia o WhatsApp do número QR, de outra conversa."""
    _zerar_limites()
    monkeypatch.setattr(rotinas, "responder_automaticamente", lambda *a, **k: None)
    ms, certy = _ars()
    with sessao() as db:
        _conta(db)
        _numeros_qr(db, ms, certy)
        y = _lead(db, "CLIENTE Y SAIR PELO OFICIAL REVISOR LTDA", "(81) 99474-0005", ms)
        cert, zap, _, _ = _renovacao(db, y)
        _enviada(db, y, "whatsapp", "renov_aviso", 120, zap, modo="oficial", conexao=OFICIAL_MS)
        _enviada(db, y, "whatsapp", "venda_boas_vindas", 30, conexao=QR_MS)
        db.commit()
        y_id, cert_id = y.id, cert.id
    try:
        resposta = _evento(NUMERO_ID, _texto("5581994740005", "Quero sair dessa lista", "wamid.REVSDRB-SAIR"))
        assert _assinado(cliente, resposta, SEGREDO).status_code == 200
        with sessao() as db:
            assert not db.get(Lead, y_id).opt_out
            assert db.get(Certificado, cert_id).status == "Avisos cancelados"  # só aquela renovação
    finally:
        with sessao() as db:
            for m in db.execute(select(MensagemOficial).where(MensagemOficial.wamid.like("wamid.REVSDRB-%"))
                                .execution_options(sem_filtro_de_ar=True)).scalars():
                db.delete(m)
            db.commit()
            _descartar_oportunidades(db, y_id)
            _encerrar(db, y_id)
