"""Revisão de 04/12/2026, passo sdr-bX (decisão do dono em 05/12/2026): o SAIR recebido pelo número de WhatsApp de uma
marca vale só para aquela marca. No número oficial (API da Meta), o SAIR e o botão Parar avisos com o aviso de outra
marca mexem só nos leads da AR da conta do número; no número QR (WhatsApp Leads, que bloqueia o contato para todos os
números dele e não diz qual recebeu), o opt-out e o "SAIR só daquela renovação" ficam na AR do número que recebeu o SAIR
(a cópia das conversas e as respostas do lote dizem qual foi). Antes o SAIR valia para todas as ARs, e uma marca
parceira tirava das listas os contatos da MS com um SAIR forjado para o número dela. A Meta e o WhatsApp Leads são
imitados: nada sai de verdade."""

from sqlalchemy import select

from app import config, empresas_novas, rotinas, sdr
from app.banco import agora, gravar_config, sessao
from app.modelos import (Certificado, ConexaoWhatsApp, ContaWhatsAppOficial, Lead, MensagemOficial, MensagemWhatsApp,
                         Tarefa)
from app.seguranca import criptografar
from test_revisao_sdr_b1 import (CAB_PONTE, NUMERO_CERTY, SEGREDO_CERTY, _assinado, _evento, _ponte_ligada, _texto,
                                 _zerar_limites)
from test_revisao_sdr_b2 import _encerrar, _enviada, _lead, _pedidos_de_desbloqueio, _renovacao
from test_whatsapp_oficial import NUMERO_ID, SEGREDO, TOKEN, _ars
from test_whatsapp_oficial_renovacao import _aviso, _conta, _limpar

QR_MS, QR_CERTY = "teste_ms", "teste_grupo-certy"  # os números QR de teste de cada marca (os do test_respostas_por_ar)


def _conta_da_parceira(db, certy: int) -> ContaWhatsAppOficial:
    """A conta oficial do Grupo Certy, com número e chave secreta próprios."""
    conta = db.execute(select(ContaWhatsAppOficial).where(ContaWhatsAppOficial.phone_number_id == NUMERO_CERTY)
                       .execution_options(sem_filtro_de_ar=True)).scalars().first()
    if conta is None:
        conta = ContaWhatsAppOficial(phone_number_id=NUMERO_CERTY, waba_id="5550009710100", tenant_id=certy,
                                     token_cripto=criptografar(TOKEN), verificacao="verificacao-revisao-bx-parceira")
        db.add(conta)
    conta.segredo_cripto = criptografar(SEGREDO_CERTY)
    db.flush()
    return conta


def _apagar_a_conta_da_parceira(conta_id: int):
    """A conta da parceira e as conversas destes testes na tela API Oficial saem (nada aparece nos outros testes)."""
    with sessao() as db:
        for m in db.execute(select(MensagemOficial).where(MensagemOficial.wamid.like("wamid.REVBX-%"))).scalars():
            db.delete(m)
        db.flush()
        conta = db.get(ContaWhatsAppOficial, conta_id)
        if conta is not None:
            db.delete(conta)


def _numeros_qr(db, ms: int, certy: int):
    """Um número QR de cada marca (conexoes_whatsapp: a AR do número)."""
    for conexao, ar in ((QR_MS, ms), (QR_CERTY, certy)):
        if db.get(ConexaoWhatsApp, conexao) is None:
            db.add(ConexaoWhatsApp(id=conexao, nome=f"Número de teste {conexao}", tenant_id=ar))
    db.flush()


def _sair_na_copia(db, id_wl: int, telefone: str, conexao: str) -> None:
    """O SAIR na cópia das conversas do WhatsApp Leads (mensagens_whatsapp), com o número QR por onde chegou."""
    db.add(MensagemWhatsApp(id_wl=id_wl, telefone=telefone, conexao=conexao, direcao="entrada", texto="SAIR",
                            status="recebida", lida=True, criado_em=agora()))
    db.flush()


def _apagar_da_copia(*ids_wl: int):
    with sessao() as db:
        for m in db.execute(select(MensagemWhatsApp).where(MensagemWhatsApp.id_wl.in_(ids_wl))).scalars():
            db.delete(m)


# ---------------------------------------------------------------- número oficial (API da Meta)

def test_sair_no_numero_oficial_de_uma_marca_nao_tira_o_contato_da_outra(cliente, monkeypatch):
    """O cenário da revisão: o administrador da marca parceira assina com a chave da conta dela um SAIR para o número
    dela, com o celular de uma contabilidade que as duas marcas têm. Sai só o lead da marca parceira; o da MS continua
    (antes o SAIR valia para todas as ARs). O SAIR para o número da MS tira o lead da MS."""
    _zerar_limites()
    monkeypatch.setattr(config, "WHATSAPP_APP_SECRET", "")
    ms, certy = _ars()
    with sessao() as db:
        _conta(db)
        conta_id = _conta_da_parceira(db, certy).id
        da_ms = _lead(db, "CONTABIL DAS DUAS MARCAS MS REVISAO BX LTDA", "(81) 99473-0001", ms)
        da_certy = _lead(db, "CONTABIL DAS DUAS MARCAS CERTY REVISAO BX LTDA", "(81) 99473-0001", certy)
        db.commit()
        ms_id, certy_id = da_ms.id, da_certy.id
    try:
        sair = _evento(NUMERO_CERTY, _texto("5581994730001", "SAIR", "wamid.REVBX-SAIR-CERTY"))
        assert _assinado(cliente, sair, SEGREDO_CERTY).status_code == 200
        with sessao() as db:
            assert db.get(Lead, certy_id).opt_out  # o SAIR é da marca do número que recebeu
            assert not db.get(Lead, ms_id).opt_out  # o contato continua nas listas da MS
        sair = _evento(NUMERO_ID, _texto("5581994730001", "SAIR", "wamid.REVBX-SAIR-MS"))
        assert _assinado(cliente, sair, SEGREDO).status_code == 200
        with sessao() as db:
            assert db.get(Lead, ms_id).opt_out
    finally:
        _apagar_a_conta_da_parceira(conta_id)


def test_parar_avisos_com_o_aviso_de_outra_marca_nao_mexe_nos_avisos_dela(cliente, monkeypatch):
    """O botão Parar avisos chega pelo número da marca parceira com o aviso de um cliente da MS (payload forjado): o
    botão não é de um aviso da marca do número e segue como resposta comum, e o texto "Parar avisos" vale como SAIR só
    na marca parceira. O lead, o aviso e o certificado da MS continuam (antes o lead da MS ficava com opt-out e os
    avisos dele eram cancelados)."""
    _zerar_limites()
    monkeypatch.setattr(config, "WHATSAPP_APP_SECRET", "")
    ms, certy = _ars()
    with sessao() as db:
        _conta(db)
        conta_id = _conta_da_parceira(db, certy).id
        aviso = _aviso(db, "RENOVACAO PARAR DE OUTRA MARCA REVISAO BX LTDA", "(81) 99473-0002")  # da MS
        da_certy = _lead(db, "CONTABIL PARAR DE OUTRA MARCA REVISAO BX LTDA", "(81) 99473-0002", certy)
        db.commit()
        aviso_id, lead_ms, cert_id, certy_id = aviso.id, aviso.lead_id, aviso.certificado_id, da_certy.id
    try:
        botao = _evento(NUMERO_CERTY, {"from": "5581994730002", "id": "wamid.REVBX-PARAR", "type": "button",
                                       "button": {"payload": f"renov:parar:{aviso_id}", "text": "Parar avisos"}})
        assert _assinado(cliente, botao, SEGREDO_CERTY).status_code == 200
        with sessao() as db:
            assert not db.get(Lead, lead_ms).opt_out
            assert db.get(Tarefa, aviso_id).status == "pendente"  # o aviso da MS continua
            assert db.get(Certificado, cert_id).status == "Ativo"
            assert db.get(Lead, certy_id).opt_out  # na marca do número, "Parar avisos" fora de um aviso dela é o SAIR
    finally:
        _apagar_a_conta_da_parceira(conta_id)
        with sessao() as db:
            _limpar(db, [aviso_id])


# ---------------------------------------------------------------- número QR (WhatsApp Leads)

def test_sair_no_numero_qr_vale_so_para_a_marca_do_numero(cliente, monkeypatch):
    """O contador tem as duas marcas no celular, cada uma pelo número QR dela, e responde SAIR na conversa com o número
    do Grupo Certy (a MS mandou depois). O WhatsApp Leads bloqueia o contato e a ponte traz a lista de bloqueados; a
    cópia das conversas diz por qual número o SAIR passou: sai só o lead do Grupo Certy. Antes o SAIR valia para todas
    as ARs."""
    _ponte_ligada(monkeypatch)
    ms, certy = _ars()
    with sessao() as db:
        _numeros_qr(db, ms, certy)
        da_ms = _lead(db, "CONTABIL QR DAS DUAS MS REVISAO BX LTDA", "(81) 99473-0003", ms, empresas_novas.ORIGEM)
        da_certy = _lead(db, "CONTABIL QR DAS DUAS CERTY REVISAO BX LTDA", "(81) 99473-0003", certy,
                         empresas_novas.ORIGEM)
        _enviada(db, da_certy, "whatsapp", "venda_boas_vindas", 120, conexao=QR_CERTY)
        _enviada(db, da_ms, "whatsapp", "venda_boas_vindas", 30, conexao=QR_MS)
        _sair_na_copia(db, 974730003, "81994730003", QR_CERTY)
        db.commit()
        ms_id, certy_id = da_ms.id, da_certy.id
    try:
        r = cliente.post("/api/ponte/retorno", headers=CAB_PONTE,
                         json={"novidades": {"bloqueados": ["+5581994730003"], "envios": []}})
        assert r.status_code == 200 and r.json()["opt_out"] == 1
        with sessao() as db:
            assert db.get(Lead, certy_id).opt_out
            assert not db.get(Lead, ms_id).opt_out  # o contato continua nas listas da MS
            _encerrar(db, ms_id, certy_id)
    finally:
        _apagar_da_copia(974730003)


def test_sair_nas_respostas_do_lote_vale_so_para_a_marca_do_numero(cliente, monkeypatch):
    """No computador (sem a ponte), o SAIR vem nas respostas do mesmo lote, com o número QR que recebeu."""
    monkeypatch.setattr(rotinas, "responder_automaticamente", lambda *a, **k: None)  # nada sai neste teste
    ms, certy = _ars()
    with sessao() as db:
        _numeros_qr(db, ms, certy)
        da_ms = _lead(db, "CONTABIL LOTE MS REVISAO BX LTDA", "(81) 99473-0004", ms, empresas_novas.ORIGEM)
        da_certy = _lead(db, "CONTABIL LOTE CERTY REVISAO BX LTDA", "(81) 99473-0004", certy, empresas_novas.ORIGEM)
        _enviada(db, da_ms, "whatsapp", "venda_boas_vindas", 120, conexao=QR_MS)
        _enviada(db, da_certy, "whatsapp", "venda_boas_vindas", 30, conexao=QR_CERTY)
        db.commit()
        ms_id, certy_id = da_ms.id, da_certy.id
    with sessao() as db:
        sdr.aplicar_novidades_whatsapp(db, {"bloqueados": ["5581994730004"], "recebidas": [
            {"telefone": "5581994730004", "texto": "SAIR", "conexao": QR_MS}]})
    with sessao() as db:
        assert db.get(Lead, ms_id).opt_out
        assert not db.get(Lead, certy_id).opt_out
        _encerrar(db, ms_id, certy_id)


def test_bloqueio_sem_a_mensagem_do_sair_vale_a_marca_do_ultimo_whatsapp_qr(cliente):
    """Bloqueado sem a mensagem do SAIR (ex.: à mão no WhatsApp Leads): vale a marca do último WhatsApp que saiu por
    um número QR para o contato (o do número oficial está em outra conversa no celular). Com a cópia das conversas
    ainda chegando (lote cheio), nada muda: o SAIR pode estar nela, e a próxima troca resolve."""
    ms, certy = _ars()
    with sessao() as db:
        _numeros_qr(db, ms, certy)
        da_ms = _lead(db, "CONTABIL SEM O SAIR MS REVISAO BX LTDA", "(81) 99473-0005", ms, empresas_novas.ORIGEM)
        da_certy = _lead(db, "CONTABIL SEM O SAIR CERTY REVISAO BX LTDA", "(81) 99473-0005", certy,
                         empresas_novas.ORIGEM)
        _enviada(db, da_ms, "whatsapp", "venda_boas_vindas", 120, conexao=QR_MS)
        _enviada(db, da_certy, "whatsapp", "venda_boas_vindas", 30, conexao=QR_CERTY)
        _enviada(db, da_ms, "whatsapp", "renov_aviso", 5, modo="oficial", conexao=f"oficial:{NUMERO_ID}")
        db.commit()
        ms_id, certy_id = da_ms.id, da_certy.id
    try:
        with sessao() as db:
            gravar_config(db, "wl_conv_pendente", "1")
        with sessao() as db:
            sdr.aplicar_novidades_whatsapp(db, {"bloqueados": ["5581994730005"]})
        with sessao() as db:
            assert not db.get(Lead, ms_id).opt_out and not db.get(Lead, certy_id).opt_out  # espera a cópia
            gravar_config(db, "wl_conv_pendente", "0")
        with sessao() as db:
            sdr.aplicar_novidades_whatsapp(db, {"bloqueados": ["5581994730005"]})
        with sessao() as db:
            assert db.get(Lead, certy_id).opt_out
            assert not db.get(Lead, ms_id).opt_out
    finally:
        with sessao() as db:
            gravar_config(db, "wl_conv_pendente", "0")
            _encerrar(db, ms_id, certy_id)


def test_bloqueio_sem_nada_que_diga_a_marca_vale_para_todas(cliente):
    """Bloqueado sem a mensagem do SAIR e sem nenhum WhatsApp pelos números QR para o contato: não dá para saber a
    marca, e o pedido para parar vale para todas (como antes)."""
    ms, certy = _ars()
    with sessao() as db:
        da_ms = _lead(db, "CONTABIL SEM PISTA MS REVISAO BX LTDA", "(81) 99473-0007", ms, empresas_novas.ORIGEM)
        da_certy = _lead(db, "CONTABIL SEM PISTA CERTY REVISAO BX LTDA", "(81) 99473-0007", certy,
                         empresas_novas.ORIGEM)
        gravar_config(db, "wl_conv_pendente", "0")
        db.commit()
        ms_id, certy_id = da_ms.id, da_certy.id
    with sessao() as db:
        sdr.aplicar_novidades_whatsapp(db, {"bloqueados": ["5581994730007"]})
    with sessao() as db:
        assert db.get(Lead, ms_id).opt_out and db.get(Lead, certy_id).opt_out
        _encerrar(db, ms_id, certy_id)


def test_sair_no_qr_para_so_a_renovacao_da_marca_do_numero(cliente):
    """O mesmo celular recebe pelo número QR da MS o aviso de renovação de um certificado e, depois, pelo número QR do
    Grupo Certy, o aviso de outro. Ele responde SAIR na conversa com a MS: param só os avisos da renovação da MS, sem
    opt-out, e o WhatsApp Leads tira o bloqueio; a renovação do Grupo Certy continua. Antes valia o último WhatsApp
    pelos números QR de qualquer marca: paravam os avisos do Grupo Certy e os da MS continuavam."""
    ms, certy = _ars()
    with sessao() as db:
        _numeros_qr(db, ms, certy)
        da_ms = _lead(db, "CLIENTE MS QR REVISAO BX LTDA", "(81) 99473-0006", ms)
        da_certy = _lead(db, "CLIENTE CERTY QR REVISAO BX LTDA", "(81) 99473-0006", certy)
        cert_ms, zap_ms, _, lembrete_ms = _renovacao(db, da_ms)
        cert_certy, zap_certy, _, lembrete_certy = _renovacao(db, da_certy, dias=12)
        _enviada(db, da_ms, "whatsapp", "renov_aviso", 120, zap_ms, conexao=QR_MS)
        _enviada(db, da_certy, "whatsapp", "renov_aviso", 30, zap_certy, conexao=QR_CERTY)
        _sair_na_copia(db, 974730006, "81994730006", QR_MS)
        db.commit()
        ms_id, certy_id = da_ms.id, da_certy.id
        ids = {"cert_ms": cert_ms.id, "lembrete_ms": lembrete_ms.id, "cert_certy": cert_certy.id,
               "lembrete_certy": lembrete_certy.id}
    try:
        with sessao() as db:
            sdr.aplicar_novidades_whatsapp(db, {"bloqueados": ["5581994730006"]})
        with sessao() as db:
            assert not db.get(Lead, ms_id).opt_out and not db.get(Lead, certy_id).opt_out
            assert db.get(Certificado, ids["cert_ms"]).status == "Avisos cancelados"
            assert db.get(Tarefa, ids["lembrete_ms"]).status == "cancelada"
            assert db.get(Certificado, ids["cert_certy"]).status == "Ativo"  # a renovação do Grupo Certy continua
            assert db.get(Tarefa, ids["lembrete_certy"]).status == "pendente"
            assert _pedidos_de_desbloqueio(db, "5581994730006") == 1
            _encerrar(db, ms_id, certy_id)
    finally:
        _apagar_da_copia(974730006)
