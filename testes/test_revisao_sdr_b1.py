"""Revisão de 04/12/2026, passo sdr-b1: o webhook da Meta (a chave secreta de cada marca libera só os números dela; o
evento repetido entra uma vez; a chave que não dá mais para ler não vale), os avisos da Renovação pela API oficial
(aviso recusado espera 30 min; "Já renovei" só marca o certificado do aviso), o retorno da ponte com o WhatsApp Leads
(um erro numa parte não desfaz o resto; duas trocas não tratam as mesmas respostas) e a trava da rodada (só quem tem a
trava a solta). A Meta é imitada: nada sai de verdade."""

import hashlib
import hmac
import json
from datetime import date, datetime, timedelta

from cryptography.fernet import Fernet
from sqlalchemy import select

from app import campanhas, config, renovacao, rotinas, sdr, trabalhos, whatsapp_oficial
from app.banco import agora, ler_config_int, sessao
from app.integracoes import whatsapp_cloud
from app.leads_servico import limpar_campos
from app.modelos import (Campanha, Certificado, ContaWhatsAppOficial, Lead, LogAuditoria, Mensagem, MensagemOficial,
                         Oportunidade, PonteWhatsApp, Tarefa, Usuario)
from app.rotas import api as rotas_api
from app.seguranca import criptografar, descriptografar, limite_api, limite_pedidos
from test_whatsapp_oficial import NUMERO_ID, SEGREDO, TOKEN, _ars
from test_whatsapp_oficial_renovacao import _Resposta, _aviso, _conta, _limpar, _no_horario

NUMERO_CERTY = "5550009710001"  # o número oficial (imitado) da marca parceira nestes testes
SEGREDO_CERTY = "segredo-do-app-da-marca-parceira"
NUMERO_SEM_CONTA = "5550009719999"
TOKEN_PONTE = "token-da-ponte-teste"
CAB_PONTE = {"x-token": TOKEN_PONTE}


def _zerar_limites():
    for limite in (limite_api, limite_pedidos):
        for chave in list(limite._eventos):
            limite.zerar(chave)


def _assinado(cliente, dados: dict, segredo: str):
    corpo = json.dumps(dados).encode()
    assinatura = "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return cliente.post("/api/webhooks/whatsapp", content=corpo,
                        headers={"x-hub-signature-256": assinatura, "content-type": "application/json"})


def _mudanca(numero_id: str, mensagens: list | None = None, statuses: list | None = None) -> dict:
    return {"value": {"metadata": {"phone_number_id": numero_id}, "messages": mensagens or [],
                      "statuses": statuses or []}}


def _texto(telefone: str, texto: str, wamid: str) -> dict:
    return {"from": telefone, "id": wamid, "type": "text", "text": {"body": texto}}


def _botao(telefone: str, tarefa_id: int, wamid: str) -> dict:
    return {"from": telefone, "id": wamid, "type": "button",
            "button": {"payload": f"renov:renovei:{tarefa_id}", "text": "Já renovei"}}


def _evento(numero_id: str, *mensagens: dict) -> dict:
    return {"entry": [{"changes": [_mudanca(numero_id, list(mensagens))]}]}


def _as_dez(dia: date) -> datetime:
    return datetime(dia.year, dia.month, dia.day, 10, 0)


def _ponte_ligada(monkeypatch):
    """A ponte com o WhatsApp Leads ligada, sem resposta automática saindo."""
    monkeypatch.setattr(config, "WHATSAPP_PONTE", True)
    monkeypatch.setattr(config, "WHATSAPP_PONTE_TOKEN", TOKEN_PONTE)
    monkeypatch.setattr(rotinas, "responder_automaticamente", lambda *a, **k: None)  # nada sai nestes testes


def _lead_da_ponte(db, empresa: str, whatsapp: str) -> Lead:
    admin = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
    lead = Lead(empresa=empresa, whatsapp=whatsapp, vendedor_id=admin.id)
    limpar_campos(lead)
    db.add(lead)
    db.flush()
    return lead


def _entradas(db, lead_id: int) -> int:
    return len(db.execute(select(Mensagem.id).where(Mensagem.lead_id == lead_id, Mensagem.direcao == "entrada")).all())


def _descartar_oportunidades(db, *leads: int):
    for op in db.execute(select(Oportunidade).where(Oportunidade.lead_id.in_(leads))).scalars():
        op.status = "descartada"  # não deixa cartões nas telas dos outros testes
    db.commit()


# ---------------------------------------------------------------- sdr-seguranca-1 e sdr-renovacao-1

def test_chave_de_uma_marca_nao_libera_os_numeros_da_outra(cliente, monkeypatch):
    """O corpo assinado com a chave da marca parceira só vale para o número dela. O SAIR e o "Já renovei" no número da
    MS, a conta de mensagens da MS, a resposta pela forma antiga (número sem conta) e os status com o id de uma mensagem
    da MS (do WhatsApp Leads e da tela API Oficial) ficam de fora. Antes valia qualquer chave das contas citadas no
    corpo, para o corpo inteiro. O mesmo SAIR assinado com a chave da MS continua valendo."""
    _zerar_limites()
    monkeypatch.setattr(config, "WHATSAPP_APP_SECRET", "")
    ms, certy = _ars()
    with sessao() as db:
        da_ms = _conta(db)
        da_ms.waba_id = ""  # o webhook completa a conta de mensagens que não tem (só com a chave dela)
        parceira = ContaWhatsAppOficial(phone_number_id=NUMERO_CERTY, waba_id="5550009710100", tenant_id=certy,
                                        token_cripto=criptografar(TOKEN), segredo_cripto=criptografar(SEGREDO_CERTY),
                                        verificacao="verificacao-revisao-b1-parceira")
        lead = Lead(empresa="CONTABIL CHAVE DA OUTRA MARCA LTDA", whatsapp="(81) 99471-0001", tenant_id=ms)
        limpar_campos(lead)
        db.add_all([parceira, lead])
        db.flush()
        pelo_qr = Mensagem(lead_id=lead.id, canal="whatsapp", corpo="Olá! Mensagem pelo QR code.", status="enviada",
                           modo="whatsapp-leads", id_externo="9710001", tenant_id=ms)  # id sequencial do WhatsApp Leads
        db.add(pelo_qr)
        saida_ms = whatsapp_oficial.guardar_conversa(db, da_ms, "(81) 99471-0003", "saida", "Aviso de teste", "modelo",
                                                     "wamid.REVB1-SAIDA-MS")  # na tela API Oficial da MS
        aviso = _aviso(db, "RENOVACAO CHAVE DA OUTRA MARCA LTDA", "(81) 99471-0002")
        db.commit()
        conta_ms, conta_parceira, lead_id, msg_id = da_ms.id, parceira.id, lead.id, pelo_qr.id
        aviso_id, cert_id, saida_id = aviso.id, aviso.certificado_id, saida_ms.id
    try:
        forjado = {"entry": [
            {"id": "5550009710200", "changes": [_mudanca(NUMERO_ID, [
                _texto("5581994710001", "SAIR", "wamid.REVB1-SAIR"),
                _botao("5581994710002", aviso_id, "wamid.REVB1-RENOVEI")])]},
            {"changes": [_mudanca(NUMERO_SEM_CONTA, [
                _texto("5581994710001", "Quero marcar uma reunião", "wamid.REVB1-FORMA-ANTIGA")])]},
            {"changes": [_mudanca(NUMERO_CERTY, [_texto("5581994710009", "Bom dia", "wamid.REVB1-PARCEIRA")],
                                  [{"id": "9710001", "status": "failed", "errors": [{"title": "Falhou"}]},
                                   {"id": "wamid.REVB1-SAIDA-MS", "status": "read"}])]}]}
        assert _assinado(cliente, forjado, SEGREDO_CERTY).status_code == 200  # o evento do número dela vale
        with sessao() as db:
            lead = db.get(Lead, lead_id)
            assert not lead.opt_out and not lead.classificacao_resposta  # nem o SAIR nem a forma antiga
            assert db.get(Mensagem, msg_id).status == "enviada"  # o status não mexe na mensagem da MS
            saida = db.get(MensagemOficial, saida_id)
            assert saida.status == "enviada" and saida.visualizada_em is None  # nem na da tela API Oficial
            assert db.get(Certificado, cert_id).status == "Ativo"  # o "Já renovei" não vale
            assert db.get(ContaWhatsAppOficial, conta_ms).waba_id == ""
            guardadas = {m.wamid: m.tenant_id for m in db.execute(select(MensagemOficial).where(
                MensagemOficial.wamid.like("wamid.REVB1-%"), MensagemOficial.direcao == "entrada")).scalars()}
            assert guardadas == {"wamid.REVB1-PARCEIRA": certy}
        # só eventos do número da MS, com a chave da parceira: recusado
        sair = _evento(NUMERO_ID, _texto("5581994710001", "SAIR", "wamid.REVB1-SAIR-MS"))
        assert _assinado(cliente, sair, SEGREDO_CERTY).status_code == 403
        # o mesmo SAIR com a chave da MS vale (para todas as marcas, como antes)
        assert _assinado(cliente, sair, SEGREDO).status_code == 200
        with sessao() as db:
            assert db.get(Lead, lead_id).opt_out
    finally:
        with sessao() as db:
            db.get(ContaWhatsAppOficial, conta_ms).waba_id = "998877"
            for m in db.execute(select(MensagemOficial).where(MensagemOficial.wamid.like("wamid.REVB1-%"))).scalars():
                db.delete(m)
            db.flush()
            db.delete(db.get(ContaWhatsAppOficial, conta_parceira))
            db.commit()
            _limpar(db, [aviso_id])


# ---------------------------------------------------------------- sdr-filas-9 e sdr-renovacao-12

def test_evento_repetido_da_meta_entra_uma_vez(cliente):
    """A Meta manda de novo o mesmo evento (mesmo wamid) quando a resposta demora. A resposta entra uma vez na IA SDR
    (com o wamid na mensagem) e o "Já renovei" repetido não abre uma oportunidade falsa ("nenhum certificado ativo")."""
    _zerar_limites()
    ms, _ = _ars()
    with sessao() as db:
        _conta(db)
        lead = Lead(empresa="CONTABIL EVENTO REPETIDO LTDA", whatsapp="(81) 99471-0011", tenant_id=ms)
        limpar_campos(lead)
        db.add(lead)
        aviso = _aviso(db, "RENOVACAO EVENTO REPETIDO LTDA", "(81) 99471-0012")
        db.commit()
        lead_id, aviso_id, lead_do_aviso = lead.id, aviso.id, aviso.lead_id
    resposta = _evento(NUMERO_ID, _texto("5581994710011", "Tenho interesse, pode me ligar?", "wamid.REVB1-REPETIDA"))
    botao = _evento(NUMERO_ID, _botao("5581994710012", aviso_id, "wamid.REVB1-RENOVEI-REPETIDO"))
    for _ in range(2):
        assert _assinado(cliente, resposta, SEGREDO).status_code == 200
        assert _assinado(cliente, botao, SEGREDO).status_code == 200
    with sessao() as db:
        entradas = db.execute(select(Mensagem).where(Mensagem.lead_id == lead_id, Mensagem.direcao == "entrada")
                              ).scalars().all()
        assert [m.id_externo for m in entradas] == ["wamid.REVB1-REPETIDA"]
        assert _entradas(db, lead_do_aviso) == 1
        assert {c.status for c in db.execute(select(Certificado).where(Certificado.lead_id == lead_do_aviso)
                                             ).scalars()} == {"Renovado"}
        assert db.execute(select(Oportunidade.id).where(Oportunidade.lead_id == lead_do_aviso)).first() is None
        _descartar_oportunidades(db, lead_id)
        _limpar(db, [aviso_id])


# ---------------------------------------------------------------- sdr-renovacao-2

def test_chave_que_nao_da_para_ler_nao_vale(cliente, monkeypatch):
    """O banco voltou com outra chave de criptografia: a frase de aviso de descriptografar (que está no código público)
    não vale como chave do webhook nem como token, e a Renovação pede a chave e o token de novo."""
    _zerar_limites()
    monkeypatch.setattr(config, "WHATSAPP_APP_SECRET", "")
    _, certy = _ars()
    outra_chave = Fernet(Fernet.generate_key())
    with sessao() as db:
        conta = ContaWhatsAppOficial(phone_number_id=NUMERO_CERTY, tenant_id=certy, token_cripto=criptografar(TOKEN),
                                     segredo_cripto=outra_chave.encrypt(b"chave-antiga").decode(),
                                     verificacao="verificacao-revisao-b1-ilegivel", testado_em=agora())
        db.add(conta)
        db.commit()
        conta_id = conta.id
    frase = descriptografar(outra_chave.encrypt(b"qualquer").decode())
    assert frase.startswith("(não foi possível")
    try:
        with sessao() as db:
            conta = db.get(ContaWhatsAppOficial, conta_id)
            assert whatsapp_oficial.segredo(conta) == ""
            assert "chave secreta" in whatsapp_oficial.falta_para_renovacao(db, certy)
        evento = _evento(NUMERO_CERTY, _texto("5581994710021", "SAIR", "wamid.REVB1-FRASE"))
        assert _assinado(cliente, evento, frase).status_code == 403
        with sessao() as db:
            conta = db.get(ContaWhatsAppOficial, conta_id)
            conta.token_cripto = outra_chave.encrypt(TOKEN.encode()).decode()
            assert whatsapp_oficial.token(conta) == ""
            assert "o token" in whatsapp_oficial.falta_para_renovacao(db, certy)
            db.rollback()
    finally:
        with sessao() as db:
            db.delete(db.get(ContaWhatsAppOficial, conta_id))


# ---------------------------------------------------------------- sdr-renovacao-3

def _meta_recusando(monkeypatch) -> list:
    """A Meta imitada recusando todo aviso (ex.: o modelo foi pausado). Devolve para quem cada um tentou sair."""
    destinos = []

    def pedir(metodo, url, **kw):
        if url.endswith("/messages"):
            destinos.append(str((kw.get("json") or {}).get("to") or ""))
            return _Resposta({"error": {"message": "(#132015) Modelo pausado", "code": 132015}}, 400)
        return _Resposta({})

    monkeypatch.setattr(whatsapp_cloud.httpx, "request", pedir)
    return destinos


def test_aviso_recusado_pela_meta_espera_30_minutos_tambem_o_de_ontem(cliente, monkeypatch):
    """O aviso de ontem que a Meta recusa não volta a cada minuto: a nova tentativa fica para daqui a 30 min (antes só o
    de hoje era remarcado). O que perdeu a hora há mais de 2 dias volta para essa hora e espera o clique da equipe."""
    destinos = _meta_recusando(monkeypatch)
    _no_horario(monkeypatch)
    hoje = date.today()
    with sessao() as db:
        conta = _conta(db)
        whatsapp_oficial.modelos_da_conta(db, conta)[whatsapp_oficial.USO_ARTE].status = "PAUSED"  # só o de texto
        ontem = _aviso(db, "AVISO RECUSADO ONTEM LTDA", "(81) 99471-0031")
        ontem.data, ontem.hora = hoje - timedelta(days=1), "10:00"
        antigo = _aviso(db, "AVISO RECUSADO ANTIGO LTDA", "(81) 99471-0032")
        antigo.data, antigo.hora = hoje, "00:00"  # remarcado para hoje, mas perdeu a hora há 3 dias
        antigo.atrasado_desde = _as_dez(hoje - timedelta(days=3))
        db.commit()
        ids = [ontem.id, antigo.id]
    try:
        with sessao() as db:
            whatsapp_oficial.processar_fila(db)
        assert sum("994710031" in d for d in destinos) == 1 and sum("994710032" in d for d in destinos) == 1
        with sessao() as db:
            t = db.get(Tarefa, ids[0])
            assert t.status == "pendente" and "Modelo pausado" in t.resultado
            assert campanhas.momento_do_toque(t.data, t.hora) > agora() + timedelta(minutes=25)
            assert t.atrasado_desde == _as_dez(hoje - timedelta(days=1))  # as telas mostram a hora perdida
            t = db.get(Tarefa, ids[1])  # de volta à hora perdida (as telas: "atrasado há 3 dias", espera o clique)
            assert (t.data, t.hora, t.status, t.atrasado_desde) == (hoje - timedelta(days=3), "10:00", "pendente", None)
        destinos.clear()
        with sessao() as db:  # a rodada do minuto seguinte não chama a Meta de novo
            whatsapp_oficial.processar_fila(db)
        assert not [d for d in destinos if "99471003" in d]
    finally:
        with sessao() as db:
            _conta(db)  # os modelos voltam aprovados
            db.commit()
            _limpar(db, ids)


# ---------------------------------------------------------------- sdr-renovacao-9

def test_ja_renovei_so_marca_o_certificado_do_aviso(cliente):
    """O cliente tem o e-CNPJ do aviso e um e-CPF de outra onda. A equipe marcou o e-CNPJ como "Não renovará" e o
    cliente toca em "Já renovei" na mensagem antiga: o e-CPF continua Ativo e a equipe confere (oportunidade morna).
    Antes o único certificado ativo que sobrou virava Renovado sem ninguém conferir."""
    _zerar_limites()
    with sessao() as db:
        _conta(db)
        aviso = _aviso(db, "ECNPJ E ECPF API LTDA", "(81) 99471-0051")
        ms, lead_id = aviso.tenant_id, aviso.lead_id
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
        outra_onda = Campanha(nome="Renovação e-CPF outra onda", tipo="renovacao", status="ativa", usuario_id=admin.id,
                              canais="whatsapp", aprovado_em=agora(), envio_oficial=True, tenant_id=ms)
        db.add(outra_onda)
        db.flush()
        ecpf = Certificado(origem="planilha", protocolo=f"ECPF{lead_id}", cliente_nome="CONTATO DE EXEMPLO",
                           tipo="e-CPF A1 12 meses", cnpj="", responsavel="CONTATO DE EXEMPLO",
                           data_vencimento=date.today() + timedelta(days=40), status="Ativo",
                           campanha_id=outra_onda.id, lead_id=lead_id, whatsapp="(81) 99471-0051", tenant_id=ms)
        db.add(ecpf)
        db.flush()
        renovacao.mudar_situacao(db, db.get(Certificado, aviso.certificado_id), "Não renovará", None)  # a equipe
        db.commit()
        aviso_id, ecpf_id = aviso.id, ecpf.id
    evento = _evento(NUMERO_ID, _botao("5581994710051", aviso_id, "wamid.REVB1-RENOVEI-ANTIGO"))
    assert _assinado(cliente, evento, SEGREDO).status_code == 200
    with sessao() as db:
        assert db.get(Certificado, ecpf_id).status == "Ativo"
        op = db.execute(select(Oportunidade).where(Oportunidade.lead_id == lead_id)).scalars().one()
        assert op.classificacao == "JÁ RENOVOU" and op.temperatura == "morna" and "outro ativo" in op.resumo
        _descartar_oportunidades(db, lead_id)
        _limpar(db, [aviso_id])


# ---------------------------------------------------------------- sdr-filas-5

def test_retorno_da_ponte_grava_os_confirmados_mesmo_com_erro_numa_resposta(cliente, monkeypatch):
    """Uma resposta que dá erro (ex.: o aviso ao vendedor recusado) não desfaz os confirmados nem a outra resposta, o
    wl_ultimo_id anda e o erro fica no registro. O mesmo lote mandado de novo (o computador desistiu de esperar) não
    entra duas vezes. Antes tudo era desfeito, o envio ficava "na fila" para sempre e o erro voltava a cada troca."""
    _ponte_ligada(monkeypatch)
    original = sdr.processar_resposta

    def processar(db, lead, texto, *a, **k):
        if texto == "resposta que dá erro":
            raise ValueError("Header values may not contain linefeed or carriage return characters")
        return original(db, lead, texto, *a, **k)

    monkeypatch.setattr(sdr, "processar_resposta", processar)
    with sessao() as db:
        com_erro = _lead_da_ponte(db, "CONTABIL RESPOSTA COM ERRO LTDA", "(81) 99471-0041")
        boa = _lead_da_ponte(db, "CONTABIL RESPOSTA BOA LTDA", "(81) 99471-0042")
        item = PonteWhatsApp(telefone="(81) 99471-0042", texto="Olá! Teste da ponte.", status="retirada")
        db.add(item)
        db.flush()
        enviada = Mensagem(lead_id=boa.id, canal="whatsapp", corpo="Olá! Teste da ponte.", status="na_fila",
                           modo="whatsapp-leads", id_externo=f"p{item.id}")
        db.add(enviada)
        db.commit()
        com_erro_id, boa_id, item_id, enviada_id = com_erro.id, boa.id, item.id, enviada.id
        base = ler_config_int(db, "wl_ultimo_id", 0)
    novidades = {"recebidas": [{"id": base + 1, "telefone": "5581994710041", "texto": "resposta que dá erro"},
                               {"id": base + 2, "telefone": "5581994710042", "texto": "Tenho interesse, me liga"}],
                 "envios": [], "bloqueados": [], "ultimo_id": base + 2}
    r = cliente.post("/api/ponte/retorno", headers=CAB_PONTE,
                     json={"confirmados": [{"id": item_id, "id_wl": 9710002}], "novidades": novidades})
    assert r.status_code == 200 and r.json()["respostas"] == 1
    with sessao() as db:
        assert db.get(PonteWhatsApp, item_id).status == "na_fila"
        assert db.get(Mensagem, enviada_id).id_externo == "9710002"  # o status de lá volta a achar a mensagem
        assert ler_config_int(db, "wl_ultimo_id", 0) == base + 2
        assert _entradas(db, boa_id) == 1 and _entradas(db, com_erro_id) == 0
        log = db.execute(select(LogAuditoria).where(LogAuditoria.acao == "resposta_whatsapp_com_erro")
                         .order_by(LogAuditoria.id.desc())).scalars().first()
        assert log is not None and str(base + 1) in log.detalhes and "linefeed" in log.detalhes
    # o computador desistiu de esperar e manda o mesmo lote de novo
    r = cliente.post("/api/ponte/retorno", headers=CAB_PONTE, json={"novidades": novidades})
    assert r.status_code == 200 and r.json()["respostas"] == 0
    with sessao() as db:
        assert _entradas(db, boa_id) == 1 and ler_config_int(db, "wl_ultimo_id", 0) == base + 2
        _descartar_oportunidades(db, boa_id)


def test_erro_na_copia_das_conversas_nao_desfaz_os_confirmados(cliente, monkeypatch):
    """A cópia das conversas deu erro: os confirmados ficam gravados e as respostas são tratadas (as conversas vêm de
    novo na próxima troca). Antes o erro desfazia tudo e voltava a cada troca."""
    _ponte_ligada(monkeypatch)

    def falhar(db, conversas):
        raise ValueError("valor grande demais para a coluna")

    monkeypatch.setattr(rotas_api, "_guardar_conversas", falhar)
    with sessao() as db:
        lead = _lead_da_ponte(db, "CONTABIL CONVERSAS COM ERRO LTDA", "(81) 99471-0061")
        item = PonteWhatsApp(telefone="(81) 99471-0061", texto="Olá! Teste da ponte.", status="retirada")
        db.add(item)
        db.flush()
        enviada = Mensagem(lead_id=lead.id, canal="whatsapp", corpo="Olá! Teste da ponte.", status="na_fila",
                           modo="whatsapp-leads", id_externo=f"p{item.id}")
        db.add(enviada)
        db.commit()
        lead_id, item_id, enviada_id = lead.id, item.id, enviada.id
        base = ler_config_int(db, "wl_ultimo_id", 0)
    novidades = {"recebidas": [{"id": base + 1, "telefone": "5581994710061", "texto": "Tenho interesse, me liga"}],
                 "envios": [], "bloqueados": [], "ultimo_id": base + 1}
    r = cliente.post("/api/ponte/retorno", headers=CAB_PONTE, json={
        "confirmados": [{"id": item_id, "id_wl": 9710061}], "novidades": novidades,
        "conversas": {"mensagens": [], "status": [], "ultimo_id": 1}})
    assert r.status_code == 200 and r.json()["respostas"] == 1
    with sessao() as db:
        assert db.get(PonteWhatsApp, item_id).status == "na_fila"
        assert db.get(Mensagem, enviada_id).id_externo == "9710061"
        assert _entradas(db, lead_id) == 1 and ler_config_int(db, "wl_ultimo_id", 0) == base + 1
        _descartar_oportunidades(db, lead_id)


def test_duas_trocas_nao_tratam_as_mesmas_respostas_ao_mesmo_tempo(cliente, monkeypatch):
    """O computador desistiu de esperar e mandou o lote de novo enquanto a primeira troca ainda tratava as respostas
    (a IA demorando): a segunda não trata nenhuma nem anda o wl_ultimo_id; o que sobrar vem na troca seguinte. Antes as
    duas tratavam as mesmas respostas (mensagem em dobro, IA cobrada duas vezes, aviso repetido)."""
    _ponte_ligada(monkeypatch)
    with sessao() as db:
        lead_id = _lead_da_ponte(db, "CONTABIL DUAS TROCAS LTDA", "(81) 99471-0071").id
        db.commit()
        base = ler_config_int(db, "wl_ultimo_id", 0)
    novidades = {"recebidas": [{"id": base + 1, "telefone": "5581994710071", "texto": "Tenho interesse, me liga"}],
                 "envios": [], "bloqueados": [], "ultimo_id": base + 1}
    primeira = trabalhos.pegar_trava("ponte_respostas", 600)  # a primeira troca está nelas
    assert primeira is not None
    try:
        r = cliente.post("/api/ponte/retorno", headers=CAB_PONTE, json={"novidades": novidades})
        assert r.status_code == 200 and r.json()["respostas"] == 0
        with sessao() as db:
            assert _entradas(db, lead_id) == 0 and ler_config_int(db, "wl_ultimo_id", 0) == base
    finally:
        trabalhos.soltar_trava("ponte_respostas", primeira)
    r = cliente.post("/api/ponte/retorno", headers=CAB_PONTE, json={"novidades": novidades})  # a troca seguinte
    assert r.status_code == 200 and r.json()["respostas"] == 1
    with sessao() as db:
        assert _entradas(db, lead_id) == 1 and ler_config_int(db, "wl_ultimo_id", 0) == base + 1
        _descartar_oportunidades(db, lead_id)


# ---------------------------------------------------------------- sdr-filas-6

def test_trava_so_e_solta_por_quem_a_tem(cliente, monkeypatch):
    """A rodada A passou do tempo da trava e a B entrou. Quando A termina, não pode soltar a trava de B (antes soltava,
    e uma terceira rodada entrava junto com B)."""
    nome = "teste-trava-com-dono"
    a = trabalhos.pegar_trava(nome, 600)
    assert a is not None

    class _Depois(datetime):  # passaram 11 minutos: a trava de A venceu
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(minutes=11)

    monkeypatch.setattr(trabalhos, "datetime", _Depois)
    b = trabalhos.pegar_trava(nome, 600)
    assert b is not None and b != a
    trabalhos.soltar_trava(nome, a)  # A terminou atrasada
    assert trabalhos.pegar_trava(nome, 600) is None  # a trava continua de B
    trabalhos.soltar_trava(nome, b)
    assert trabalhos.pegar_trava(nome, 600) is not None
    trabalhos.soltar_trava(nome)
    assert rotas_api.SEGUNDOS_DA_TRAVA_DA_RODADA > 300  # mais que uma rodada lenta (eram os 300 s da Vercel)
