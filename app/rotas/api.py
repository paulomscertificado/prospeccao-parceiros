"""API externa: webhook do WhatsApp Cloud API (respostas, status e opt-out automático).

Protegida por: token de verificação, assinatura HMAC da Meta (X-Hub-Signature-256) e limite de pedidos.
"""

import asyncio
import hmac
import json
import logging
import time
from datetime import timedelta
from urllib.parse import urlencode
from weakref import WeakKeyDictionary

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import delete, func, or_, select, update
from starlette.concurrency import run_in_threadpool

from .. import alertas, config, conexoes, mensagens, relogio, sdr, trabalhos, util, whatsapp_oficial
from ..rotinas import responder_automaticamente, rodada
from ..banco import agora, gravar_config, ler_config_int, ler_config_json, sessao, usar_config_da_ar, vez_do_pedido
from ..integracoes import whatsapp_cloud
from ..modelos import ComandoWhatsApp, Historico, Lead, Mensagem, MensagemWhatsApp, Notificacao, PonteWhatsApp, Usuario
from ..seguranca import ip_de, limite_api, registrar_log

rotas = APIRouter(prefix="/api")
log = logging.getLogger(__name__)
# Os avisos da Meta entram na fila das telas (webhook_receber), poucos por vez: a IA pode demorar até 90 s em cada resposta,
# e os outros lugares dos 10 de cada processo ficam para as telas (25/12/2026)
DA_META_POR_VEZ = 4
_vez_da_meta: WeakKeyDictionary = WeakKeyDictionary()  # de cada laço do asyncio, como banco._filas


@rotas.get("/saude")
def saude():
    """Conferido pelo vigia do GitHub (.github/workflows/vigia.yml) e pela conferência diária do servidor
    (servidor/ms_manutencao.py). 503 = o relógio das filas não roda há mais de 30 minutos (relogio.parado_desde;
    revisão de 05/12/2026): com ele parado, os avisos por e-mail do próprio sistema também não rodam, então quem avisa
    é o vigia do GitHub."""
    if alertas.ligado():  # a hora da última rodada só é gravada no servidor (alertas.marcar_rodada)
        with sessao() as db:
            parado = relogio.parado_desde(db)
        if parado is not None:
            return JSONResponse({"ok": False, "erro": f"O relógio das filas não roda desde {parado:%d/%m/%Y %H:%M}."},
                                status_code=503)
    return {"ok": True}


@rotas.get("/webhooks/whatsapp")
def webhook_verificar(request: Request):
    """Verificação do webhook pela Meta: o token tem de ser o de uma conta oficial (Configurações > WhatsApp > API
    oficial da Meta, um por AR) ou o da variável WHATSAPP_VERIFY_TOKEN (forma antiga)."""
    p = request.query_params
    recebido = p.get("hub.verify_token") or ""
    if p.get("hub.mode") == "subscribe" and recebido:
        validos = {config.WHATSAPP_VERIFY_TOKEN} - {""}
        with sessao() as db:
            validos |= {c.verificacao for c in whatsapp_oficial.contas_do_webhook(db) if c.verificacao}
        if any(hmac.compare_digest(recebido.encode(), v.encode()) for v in validos):
            return PlainTextResponse(p.get("hub.challenge", ""))
    return PlainTextResponse("token inválido", status_code=403)


@rotas.post("/webhooks/whatsapp")
async def webhook_receber(request: Request):
    """Respostas, SAIR e situação das mensagens da API oficial. Cada AR tem o seu número (contas_whatsapp_oficial):
    cada evento só vale se a assinatura confere com a chave secreta do app da conta do número dele (a chave de uma marca
    não libera os números das outras; revisão de 04/12/2026), e a resposta vai para o lead da AR desse número (como no
    WhatsApp Leads: "a resposta é da AR que recebeu"). Número sem conta (forma antiga): só com WHATSAPP_APP_SECRET.
    Conta sem chave secreta própria: os números dela aceitam a WHATSAPP_APP_SECRET (decisão do dono em 05/12/2026;
    antes da revisão de 04/12/2026 era assim, e o número dessa conta tinha parado de receber); a chave de uma conta
    nunca libera os números de outra.
    SAIR vale só para a AR do número (decisão do dono em 05/12/2026; antes valia para todas as ARs). O SAIR em resposta
    a um aviso de renovação que saiu por este número (e o botão Parar avisos) param só os avisos daquela renovação, sem
    opt-out (renovacao.sair_dos_avisos, desde 26/11/2026)."""
    if not limite_api.registrar(ip_de(request)):
        return JSONResponse({"erro": "muitos pedidos"}, status_code=429)
    corpo = await request.body()
    # a resposta entra na IA SDR (a internet, até 90 s) e a forma antiga responde sozinha: fora do laço de eventos,
    # para não parar as outras telas enquanto espera (revisão de 05/12/2026)
    poucos = _vez_da_meta.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(DA_META_POR_VEZ))
    async with poucos, vez_do_pedido():  # já com o corpo inteiro: quem espera a vez não segura nada
        return await run_in_threadpool(_receber_eventos, corpo, request.headers.get("x-hub-signature-256", ""))


def _receber_eventos(corpo: bytes, assinatura: str):
    try:
        # sem o caractere nulo, como em ponte_retorno: com ele, a resposta do cliente dava erro e se perdia (25/12/2026)
        dados = util.sem_nulo(json.loads(corpo))
    except (json.JSONDecodeError, RecursionError):  # RecursionError: pedido malfeito, com mais de mil níveis
        dados = None
    # com uma conexão das telas: a resposta avisa a equipe por e-mail, e o envio abre outra sessão no meio. Com as duas do
    # mesmo grupo, 8 respostas juntas ficavam uma esperando a outra, e em 30 s uma dava erro (25/12/2026)
    with sessao(do_pedido=True) as db:
        contas = {c.phone_number_id: c for c in whatsapp_oficial.contas_do_webhook(
            db, whatsapp_cloud.numeros_do_webhook(dados) if isinstance(dados, dict) else set())}
        # Revisão de 04/12/2026: antes valia qualquer chave das contas citadas no próprio corpo, para o corpo inteiro (a
        # marca B assinava com a chave dela um evento do número da marca A). Agora a chave da conta libera só os números
        # dela, e a da plataforma só os números sem conta (forma antiga) e os das contas sem chave própria (05/12/2026);
        # o resto do corpo é ignorado. Conta com chave que não dá mais para ler (segredo "") conta como com chave.
        com_chave = {numero for numero, c in contas.items() if c.segredo_cripto}
        liberados = {numero for numero, c in contas.items()
                     if whatsapp_cloud.assinatura_confere(corpo, assinatura, whatsapp_oficial.segredo(c))}
        da_plataforma = whatsapp_cloud.assinatura_confere(corpo, assinatura, config.WHATSAPP_APP_SECRET)
        if not liberados and not da_plataforma:
            return JSONResponse({"erro": "assinatura inválida"}, status_code=403)
        if not isinstance(dados, dict):
            return JSONResponse({"erro": "json inválido"}, status_code=400)

        def vale(numero_id: str) -> bool:
            return numero_id in liberados if numero_id in com_chave else da_plataforma

        for numero_id, conta_id in whatsapp_cloud.contas_por_numero(dados).items():
            oficial = contas.get(numero_id)  # a conta de mensagens vem em cada evento (entry.id): completa a que não tem
            if oficial is not None and vale(numero_id) and not oficial.waba_id:
                oficial.waba_id = conta_id
        recebidas, status = whatsapp_cloud.ler_webhook(dados)
        situacoes = {"sent": "enviada", "delivered": "entregue", "read": "lida", "failed": "falhou"}
        for s in status:
            if not vale(s.get("numero_id", "")):
                continue
            conta = contas.get(s.get("numero_id", ""))
            if conta is not None:  # tela API Oficial: só a mensagem que saiu por este número
                whatsapp_oficial.atualizar_entrega(db, s["id"], s["status"], s.get("erro", ""), s.get("quando"),
                                                   conta_id=conta.id)
            consulta = select(Mensagem).where(Mensagem.id_externo == s["id"])
            if conta is not None:  # só a mensagem da marca do número (os ids do WhatsApp Leads são sequenciais)
                consulta = consulta.where(Mensagem.tenant_id == conta.tenant_id if conta.tenant_id is not None
                                          else Mensagem.tenant_id.is_(None))
            msg = db.execute(consulta.execution_options(sem_filtro_de_ar=True)).scalars().first()
            if msg and s["status"] in situacoes and msg.status != "lida":
                msg.status = situacoes[s["status"]]
                if s["status"] == "failed" and s.get("erro"):
                    msg.erro = s["erro"]
            elif msg is None and s["status"] == "failed" and conta is not None:
                # mensagem que não é de um lead (ex.: o teste da tela): o motivo fica no registro de atividades
                registrar_log(db, None, "whatsapp_oficial_nao_entregue", "whatsapp_oficial",
                              conta.id, f"a Meta não entregou a mensagem {s['id'][:60]}: "
                              f"{s.get('erro') or 'sem motivo'}", modulo="WhatsApp")
        for r in recebidas:
            telefone = util.normalizar_telefone(r["de"])
            if not telefone or not vale(r.get("numero_id", "")):
                continue
            conta = contas.get(r.get("numero_id", ""))
            achado = None
            if conta is not None:  # tudo o que chega no número oficial vai para a tela API Oficial (de cliente ou não)
                # vários leads no telefone: o do último WhatsApp por ESTE número (os QR são outra conversa)
                achado = sdr.lead_pelo_telefone(db, telefone, conta.tenant_id,
                                                conexao=("oficial:" + conta.phone_number_id)[:40])
                nova = whatsapp_oficial.guardar_conversa(
                    db, conta, telefone, "entrada", r["texto"],
                    whatsapp_oficial.TIPO_QUE_CHEGA.get(r.get("tipo", "text") or "text", "midia"), r.get("id", ""),
                    r.get("nome", ""), achado.id if achado is not None else None,
                    midia_id=r.get("midia_id", ""))  # foto: o relógio baixa da Meta (baixar_imagens_recebidas)
                if nova is None and r.get("id"):
                    continue  # a Meta mandou de novo um evento que já chegou (mesmo wamid): já foi tratado (04/12/2026)
            if conta is None:  # forma antiga (variáveis WHATSAPP_*): número único, responde sozinho
                lead = db.execute(select(Lead).where(or_(Lead.chave_whatsapp == telefone, Lead.chave_telefone == telefone))
                                  .limit(1)).scalars().first()
                if lead:
                    analise = sdr.processar_resposta(db, lead, r["texto"], "whatsapp")
                    responder_automaticamente(db, lead, "whatsapp", analise)
                continue
            if str(r.get("botao") or "").startswith("renov:"):  # botão do aviso de vencimento (etapa 2)
                usar_config_da_ar(db, conta.tenant_id)
                if whatsapp_oficial.tratar_botao(db, conta, telefone, r):
                    continue
            if r.get("formulario"):  # o cliente escolheu o dia e o horário no calendário da Renovação (23/11/2026)
                usar_config_da_ar(db, conta.tenant_id)
                if whatsapp_oficial.tratar_formulario(db, conta, telefone, r):
                    continue
            if mensagens.pede_opt_out(r["texto"]):
                from .. import renovacao
                from ..leads_servico import registrar_opt_out

                # SAIR vale só para a marca do número que recebeu (decisão do dono em 05/12/2026): os leads deste
                # telefone na AR da conta. Antes valia para todas as ARs, e uma marca tirava das listas os contatos das
                # outras com um SAIR forjado para o número dela
                do_numero = [l for l in sdr.leads_pelo_telefone(db, telefone) if l.tenant_id == conta.tenant_id]
                # SAIR em resposta a um aviso de renovação: só daquela renovação (pedido da Maria em 26/11/2026). Vale o
                # último aviso que saiu por ESTE número oficial (como enviar_toque grava a conexão): o WhatsApp de um
                # número QR ou de outra marca está em outra conversa no celular (revisão de 04/12/2026)
                respondido = None if any(l.opt_out for l in do_numero) else renovacao.aviso_respondido(
                    db, do_numero, "whatsapp", conexao=("oficial:" + conta.phone_number_id)[:40])
                if respondido is not None:
                    renovacao.sair_dos_avisos(db, respondido[0], "respondeu SAIR no WhatsApp oficial", respondido[1])
                    continue
                for lead in do_numero:  # só os da AR do número
                    if not lead.opt_out:
                        registrar_opt_out(db, lead, None, "respondeu SAIR no WhatsApp oficial")
                continue
            lead = achado
            if lead is None:
                continue
            usar_config_da_ar(db, lead.tenant_id)
            # Etapa 1: a resposta entra na IA SDR (classifica, para os próximos toques, avisa a equipe), mas nada é
            # respondido sozinho por este número: a equipe responde pelo app WhatsApp Business do celular
            sdr.processar_resposta(db, lead, r["texto"], "whatsapp", id_externo=str(r.get("id") or "")[:120],
                                   conexao=("oficial:" + conta.phone_number_id)[:40])  # SAIR: o aviso deste número
        usar_config_da_ar(db, None)
    return {"ok": True}


# ---------------------------------------------------------------- Agendador (sistema na nuvem)

def _senha_confere(recebida: str, esperada: str) -> bool:
    return bool(esperada) and hmac.compare_digest(recebida.encode(), esperada.encode())


# A trava da rodada dura mais que uma rodada lenta (ex.: a leitura dos e-mails esperando a IA, 90 s e mais 2 tentativas
# por resposta). Eram 300 s, o tempo máximo da função na Vercel; no servidor nada corta a rodada (o curl do relógio
# desiste em 290 s, a rodada continua) e a chamada do minuto seguinte entrava junto com ela. E só quem pegou a trava a
# solta (trabalhos.soltar_trava com o dono): a rodada atrasada não solta a da que entrou depois (revisão de 04/12/2026).
SEGUNDOS_DA_TRAVA_DA_RODADA = 600


@rotas.get("/cron")
def cron(request: Request):
    """Chamado a cada minuto pela Vercel Cron (ou cron-job.org) com "Authorization: Bearer CRON_SECRET".
    Faz a rodada do relógio (fila de e-mail, respostas, rotinas de hora em hora) e anda os trabalhos longos."""
    if not config.CRON_SECRET:
        return JSONResponse({"erro": "Falta CRON_SECRET nas variáveis do sistema."}, status_code=503)
    if not _senha_confere(request.headers.get("authorization", "").removeprefix("Bearer ").strip(), config.CRON_SECRET):
        return JSONResponse({"erro": "senha inválida"}, status_code=403)
    # Fase 0 (white label): com o plano Pro, o cron da Vercel chama a cada minuto e o computador da MS vira reserva
    # (?reserva=1): ele só faz a rodada se a nuvem não chamou nos últimos minutos (app/relogio.py).
    quem = relogio.origem(request.headers.get("user-agent", ""), request.query_params.get("reserva") == "1")
    if quem == "nuvem":
        relogio.registrar_nuvem()
    elif quem == "reserva" and relogio.reserva_dispensada():
        return {"rodada": False, "etapas": 0, "reserva": "dispensada"}
    prazo = time.monotonic() + config.SEGUNDOS_POR_RODADA
    resultado = {"rodada": False, "etapas": 0}
    dono = trabalhos.pegar_trava("rodada", SEGUNDOS_DA_TRAVA_DA_RODADA)
    if dono is not None:  # duas chamadas ao mesmo tempo não podem enviar o mesmo e-mail
        try:
            rodada(None)
            resultado["rodada"] = True
        finally:
            trabalhos.soltar_trava("rodada", dono)  # só a dela: a de outra rodada que entrou depois fica
    resultado["etapas"] = trabalhos.rodar_pendentes(prazo)
    from ..modelos import Trabalho

    with sessao() as db:  # o agendador do Windows usa isto: com trabalho na fila, chama a cada minuto mesmo à noite
        resultado["pendentes"] = db.execute(select(func.count(Trabalho.id)).where(
            Trabalho.status.in_(["na_fila", "rodando"]))).scalar() or 0
    return resultado


# ---------------------------------------------------------------- Ponte com o WhatsApp Leads (sistema na nuvem)

def _ponte_autorizada(request: Request) -> bool:
    return config.WHATSAPP_PONTE and _senha_confere(request.headers.get("x-token", ""), config.WHATSAPP_PONTE_TOKEN)


@rotas.get("/ponte/teste")
def ponte_teste(request: Request):
    """Usado pelo ligar_nuvem.bat do WhatsApp Leads para conferir endereço e token."""
    if not _ponte_autorizada(request):
        return JSONResponse({"erro": "token inválido"}, status_code=403)
    return {"ok": True}


@rotas.get("/ponte/midia/{mid:int}")
def ponte_midia(request: Request, mid: int):
    """Imagem de um visual para o computador com o WhatsApp Leads mandar junto com a mensagem (senha da ponte)."""
    from fastapi.responses import Response

    from ..modelos import VisualCampanha

    if not _ponte_autorizada(request):
        return JSONResponse({"erro": "token inválido"}, status_code=403)
    with sessao() as db:
        v = db.get(VisualCampanha, mid)
        if v is None or not v.imagem:
            return JSONResponse({"erro": "imagem não encontrada"}, status_code=404)
        return Response(v.imagem, media_type=v.imagem_tipo or "application/octet-stream",
                        headers={"X-Hash": v.imagem_hash})


@rotas.get("/ponte/arquivo/{aid:int}")
def ponte_arquivo(request: Request, aid: int):
    """Arquivo escolhido na tela Conversas para o computador com o WhatsApp Leads mandar (senha da ponte; ele confere
    o hash)."""
    from fastapi.responses import Response

    from ..modelos import ArquivoEnvio

    if not _ponte_autorizada(request):
        return JSONResponse({"erro": "token inválido"}, status_code=403)
    with sessao() as db:
        a = db.get(ArquivoEnvio, aid)
        if a is None or not a.dados:
            return JSONResponse({"erro": "arquivo não encontrado"}, status_code=404)
        return Response(a.dados, media_type=a.tipo or "application/octet-stream", headers={"X-Hash": a.hash})


def _arquivo_enviado(db, item: PonteWhatsApp, id_wl, deu_certo: bool) -> None:
    """O WhatsApp Leads respondeu sobre a mensagem com arquivo da tela Conversas: saiu para a fila de lá = o arquivo vira
    o anexo da mensagem (a conversa mostra a foto, toca o áudio ou dá o link do documento); com erro, não fica."""
    from ..modelos import AnexoWhatsApp, ArquivoEnvio

    a = db.get(ArquivoEnvio, item.arquivo_id)
    if a is None:
        return
    try:
        id_wl = int(id_wl or 0)
    except (TypeError, ValueError):
        id_wl = 0
    if deu_certo and id_wl and db.execute(select(AnexoWhatsApp.id).where(AnexoWhatsApp.id_wl == id_wl)).first() is None:
        db.add(AnexoWhatsApp(id_wl=id_wl, tipo=a.tipo, nome=a.nome, dados=a.dados, tamanho=a.tamanho,
                             tenant_id=item.tenant_id))
    db.delete(a)


def _nao_saiu(db, item: PonteWhatsApp, aviso: str) -> None:
    """A mensagem que uma pessoa mandou (tela Conversas ou botão de teste) e o WhatsApp Leads recusou ou não confirmou: fica
    na conversa como "não saiu", com o motivo (item.erro), e quem mandou recebe o aviso. Antes ela sumia da conversa e
    ninguém ficava sabendo (25/12/2026). A das campanhas tem o registro dela (Mensagem), que passa a "falhou". O arquivo
    não fica, só o nome dele. A linha do tempo do lead também avisa (_na_ficha_do_lead)."""
    from ..modelos import ArquivoEnvio
    from .conversas import _chave, tipo_de_anexo

    if not item.manual:
        return
    _na_ficha_do_lead(db, item, aviso)
    try:
        with db.begin_nested():  # à parte, como o arquivo: um erro aqui não segura o retorno
            chave, texto = _chave(item.telefone)[:20], item.texto
            a = db.get(ArquivoEnvio, item.arquivo_id) if item.arquivo_id else None
            if a is not None:  # como o WhatsApp Leads escreve a mensagem com arquivo
                rotulo = "[imagem]" if tipo_de_anexo(a.tipo) == "imagem" else "[documento]"
                texto = f"{rotulo} {a.nome}" + (f"\n{texto}" if texto else "")
            # id_wl negativo: ela nunca entrou na fila de lá (o id daqui não se confunde com os de lá)
            db.add(MensagemWhatsApp(id_wl=-item.id, telefone=chave, conexao=item.conexao, direcao="saida", texto=texto,
                                    status="erro", erro=item.erro, origem="manual", lida=True, criado_em=item.criado_em,
                                    tenant_id=item.tenant_id))
            if item.usuario_id and db.get(Usuario, item.usuario_id) is not None:
                quem = item.nome or util.formatar_telefone(chave)
                db.add(Notificacao(usuario_id=item.usuario_id, texto=f"Mensagem para {quem} {aviso}"[:300],
                                   link="/conversas?" + urlencode({"telefone": chave, "numero": item.conexao})))
    except Exception:  # noqa: BLE001
        log.exception("A mensagem %s da ponte, que não saiu, não ficou na conversa", item.id)


def _na_ficha_do_lead(db, item: PonteWhatsApp, aviso: str) -> None:
    """A mensagem ou o arquivo da tela Conversas que não saiu, na linha do tempo do lead, com o motivo: ela dizia só
    "Mensagem enviada" (25/12/2026). A linha do envio fica, e o aviso vai com a hora dela: não é um contato novo ("Leads
    esfriando"). O lead é o dessa linha, porque o mesmo telefone pode estar em vários. Sem ela, não há o que avisar: quem
    recebeu não é lead, ou era o teste de um botão."""
    from ..modelos import AnexoWhatsApp, ArquivoEnvio
    from ..novidades import _curto
    from .conversas import linha_do_envio

    try:
        with db.begin_nested():  # à parte, como na conversa: um erro aqui não segura o retorno
            arquivo = ""
            if item.arquivo_id:  # o que já estava na fila de lá virou o anexo da mensagem (_arquivo_enviado)
                arquivo = (db.scalar(select(ArquivoEnvio.nome).where(ArquivoEnvio.id == item.arquivo_id))
                           or db.scalar(select(AnexoWhatsApp.nome).where(AnexoWhatsApp.id_wl == int(item.id_wl or 0))) or "")
            linha, telefones = linha_do_envio(item.texto, arquivo), sdr.variantes_do_telefone(item.telefone)
            envio = db.execute(select(Historico.lead_id, Historico.criado_em).join(Lead, Lead.id == Historico.lead_id).where(
                Historico.descricao == linha, Historico.usuario_id == item.usuario_id,
                Historico.criado_em.between(item.criado_em, item.criado_em + timedelta(minutes=1)),
                or_(Lead.chave_whatsapp.in_(telefones), Lead.chave_telefone.in_(telefones)))
                .order_by(Historico.id).limit(1)).first()
            if envio is not None:
                o_que, texto = "O arquivo" if arquivo else "A mensagem", _curto(linha.split(": ", 1)[1], 80)
                db.add(Historico(lead_id=envio.lead_id, tipo="whatsapp", canal="whatsapp", criado_em=envio.criado_em,
                                 descricao=f'{o_que} "{texto}", da tela Conversas, {aviso}'))
    except Exception:  # noqa: BLE001
        log.exception("A mensagem %s da ponte, que não saiu, não ficou na ficha do lead", item.id)


@rotas.post("/ponte/arte/{pid:int}")
async def ponte_arte(request: Request, pid: int):
    """A arte do aviso de vencimento que o computador desenhou para a mensagem `pid` da ponte (senha da ponte): fica
    guardada para ir no e-mail do mesmo aviso (renovacao.email_com_arte)."""
    from ..modelos import ArteAviso

    if not _ponte_autorizada(request):
        return JSONResponse({"erro": "token inválido"}, status_code=403)
    dados = await request.body()
    if not dados.startswith(b"\x89PNG") or len(dados) > 3_000_000:
        return JSONResponse({"erro": "imagem inválida"}, status_code=400)
    with sessao() as db:
        item = db.get(PonteWhatsApp, pid)
        if item is None or not item.arte:
            return JSONResponse({"erro": "mensagem não encontrada"}, status_code=404)
        try:
            tarefa_id = int(json.loads(item.arte).get("tarefa") or 0) or None
        except (ValueError, TypeError, AttributeError):
            tarefa_id = None
        existente = db.execute(select(ArteAviso).where(ArteAviso.ponte_id == pid)).scalars().first()
        if existente is not None:
            existente.imagem = dados
        else:
            db.add(ArteAviso(ponte_id=pid, tarefa_id=tarefa_id, imagem=dados))
    return {"ok": True}


# Foto, figurinha e áudio das Conversas (24/11/2026): o tipo que a tela mostra/toca -> o que a mensagem tem
TIPOS_DE_ANEXO = {"image/jpeg": "imagem", "image/png": "imagem", "image/webp": "imagem", "image/gif": "imagem",
                  "audio/mpeg": "audio", "audio/ogg": "audio", "audio/mp4": "audio", "audio/aac": "audio"}
MAXIMO_ANEXO = 15 * 1024 * 1024


@rotas.post("/ponte/anexo/{id_wl:int}")
async def ponte_anexo(request: Request, id_wl: int):
    """A foto, a figurinha ou o áudio da mensagem `id_wl` do WhatsApp Leads (senha da ponte; corpo = o arquivo, o tipo no
    content-type): fica em anexos_whatsapp e a tela Conversas mostra a foto e toca o áudio dentro da mensagem (pedido
    da Maria em 24/11/2026). 409 = a mensagem ainda não chegou aqui (o computador manda de novo na próxima troca); 410 =
    ela já veio e não está mais aqui ("Apagar conversa", 25/11/2026): o computador não manda mais."""
    from ..modelos import AnexoWhatsApp

    if not _ponte_autorizada(request):
        return JSONResponse({"erro": "token inválido"}, status_code=403)
    tipo = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if tipo not in TIPOS_DE_ANEXO:
        return JSONResponse({"erro": "tipo de arquivo que a tela não mostra"}, status_code=415)
    dados = await request.body()
    if not dados or len(dados) > MAXIMO_ANEXO:
        return JSONResponse({"erro": "arquivo vazio ou grande demais"}, status_code=413)
    with sessao() as db:
        m = db.execute(select(MensagemWhatsApp).where(MensagemWhatsApp.id_wl == id_wl)).scalars().first()
        if m is None and id_wl <= ler_config_int(db, "wl_conv_ultimo_id", 0):
            return JSONResponse({"erro": "a mensagem não está mais aqui (conversa apagada)"}, status_code=410)
        if m is None:
            return JSONResponse({"erro": "a mensagem ainda não chegou"}, status_code=409)
        anexo = db.execute(select(AnexoWhatsApp).where(AnexoWhatsApp.id_wl == id_wl)).scalars().first()
        if anexo is None:  # da mesma AR da mensagem (a ponte não tem AR)
            db.add(AnexoWhatsApp(id_wl=id_wl, tipo=tipo, dados=dados, tamanho=len(dados), tenant_id=m.tenant_id))
        else:
            anexo.tipo, anexo.dados, anexo.tamanho = tipo, dados, len(dados)
        m.anexo = TIPOS_DE_ANEXO[tipo]
    return {"ok": True}


@rotas.post("/ponte/arte-pedido/{cid:int}")
async def ponte_arte_pedido(request: Request, cid: int):
    """A arte de um aviso da Renovação que vai pela API oficial da Meta: a nuvem pediu ao computador do WhatsApp Leads
    (comando "desenhar_arte", whatsapp_oficial.pedir_arte), ele desenha e devolve aqui (senha da ponte)."""
    from ..modelos import ArteAviso

    if not _ponte_autorizada(request):
        return JSONResponse({"erro": "token inválido"}, status_code=403)
    dados = await request.body()
    if not dados.startswith(b"\x89PNG") or len(dados) > 3_000_000:
        return JSONResponse({"erro": "imagem inválida"}, status_code=400)
    with sessao() as db:
        comando = db.get(ComandoWhatsApp, cid)
        if comando is None or comando.acao != whatsapp_oficial.ACAO_ARTE or not comando.tarefa_id:
            return JSONResponse({"erro": "pedido não encontrado"}, status_code=404)
        existente = db.execute(select(ArteAviso).where(ArteAviso.tarefa_id == comando.tarefa_id,
                                                       ArteAviso.ponte_id == 0)).scalars().first()
        if existente is not None:
            existente.imagem = dados
        else:
            db.add(ArteAviso(ponte_id=0, tarefa_id=comando.tarefa_id, imagem=dados, tenant_id=comando.tenant_id))
        comando.status, comando.erro = "feito", ""
    return {"ok": True}


# Revisão de 05/12/2026 (whatsapp-leads-2): a mensagem é marcada "retirada" (e o pedido "retirado") antes da resposta
# da troca. Se essa resposta se perde (este sistema reiniciando, a rede, o tempo esgotado), o computador nunca recebeu
# o item e, antes, ele ficava "retirada" para sempre: a mensagem não saía e ninguém era avisado. Agora, sem a
# confirmação depois de ESPERA_DA_CONFIRMACAO, a mensagem volta a "aguardando" e vai de novo na troca seguinte. Não sai
# duas vezes: o WhatsApp Leads (desde a mesma revisão) guarda o id daqui em cada mensagem da fila dele e, se o mesmo
# envio chega de novo, devolve a confirmação da que já tem em vez de pôr outra na fila (integracao.envio_repetido, só
# nos últimos 7 dias: por isso a retirada com mais de LIMITE_PARA_DEVOLVER vira erro em vez de voltar). Os pedidos da
# tela WhatsApp não voltam (lá o mesmo pedido seria feito de novo): viram erro, com o aviso, e a tela para de esperar.
# Só vale para o que foi retirado por esta versão (retirada_em gravado): o WhatsApp Leads de antes não guardava o id
# daqui, e o item antigo poderia sair duas vezes.
# A espera: o computador leva até 50 mensagens por troca e cada aviso da Renovação com arte gasta até ~90 s de Chrome
# (50 x 90 s = 75 min no pior caso) antes de confirmar; o normal é confirmar em segundos. Três horas ficam bem acima do
# pior lote, com folga para uma troca lenta, e ainda entregam no mesmo dia a mensagem que se perdeu.
ESPERA_DA_CONFIRMACAO = timedelta(hours=3)
LIMITE_PARA_DEVOLVER = timedelta(days=6)  # o WhatsApp Leads reconhece o envio repetido por 7 dias
SEM_CONFIRMACAO = ("O WhatsApp Leads não confirmou esta mensagem: pode ter saído ou não. Confira na "
                   "conversa e mande de novo se precisar.")
PEDIDO_SEM_RESPOSTA = ("O WhatsApp Leads não respondeu a este pedido em 3 horas. Confira a tela WhatsApp "
                       "e peça de novo se precisar.")


def _sem_confirmacao(db) -> None:
    """Na troca, antes de escolher o que vai: a mensagem retirada há mais de ESPERA_DA_CONFIRMACAO sem confirmação volta
    a "aguardando" (com mais de LIMITE_PARA_DEVOLVER, vira erro); o pedido vira erro (ver o comentário acima)."""
    limite, velho = agora() - ESPERA_DA_CONFIRMACAO, agora() - LIMITE_PARA_DEVOLVER
    for item in db.execute(select(PonteWhatsApp).where(
            PonteWhatsApp.status == "retirada", PonteWhatsApp.retirada_em.is_not(None),
            PonteWhatsApp.retirada_em < limite)).scalars():
        if item.retirada_em >= velho:
            item.status, item.retirada_em = "aguardando", None
            log.warning("Mensagem %s da ponte sem confirmação do WhatsApp Leads: vai de novo na próxima troca", item.id)
            continue
        item.status, item.erro = "erro", SEM_CONFIRMACAO
        msg = db.execute(select(Mensagem).where(Mensagem.modo == "whatsapp-leads",
                                                Mensagem.id_externo == f"p{item.id}")).scalars().first()
        if msg:
            msg.status, msg.erro = "falhou", SEM_CONFIRMACAO
        _nao_saiu(db, item, "ficou sem confirmação: pode ter saído ou não. Confira na conversa e mande de novo se precisar.")
        if item.arquivo_id:
            _arquivo_enviado(db, item, None, False)
    for c in db.execute(select(ComandoWhatsApp).where(
            ComandoWhatsApp.status == "retirado", ComandoWhatsApp.retirada_em.is_not(None),
            ComandoWhatsApp.retirada_em < limite)).scalars():
        c.status, c.erro = "erro", PEDIDO_SEM_RESPOSTA
    db.flush()


@rotas.post("/ponte/troca")
async def ponte_troca(request: Request):
    """O computador com o WhatsApp Leads avisa o status e leva as mensagens que estão esperando."""
    if not _ponte_autorizada(request):
        return JSONResponse({"erro": "token inválido"}, status_code=403)
    try:
        dados = await request.json()
    except ValueError:
        return JSONResponse({"erro": "json inválido"}, status_code=400)
    with sessao() as db:
        _gravar_status(db, dados.get("status") or {})
        _sem_confirmacao(db)  # o que se perdeu numa troca de antes volta agora (revisão de 05/12/2026)
        envios = []
        # "retirada" antes de devolver: se a resposta se perder, a mensagem NÃO é enviada duas vezes.
        for item in db.execute(select(PonteWhatsApp).where(PonteWhatsApp.status == "aguardando")
                               .order_by(PonteWhatsApp.id).limit(50)).scalars():
            item.status, item.retirada_em = "retirada", agora()
            envio = {"id": item.id, "telefone": item.telefone, "nome": item.nome, "texto": item.texto,
                     "resposta": item.resposta, "manual": item.manual, "conexao": item.conexao or "principal"}
            if item.arte:  # aviso de vencimento (Renovação): o computador desenha a arte do site com estes dados
                try:
                    envio["arte"] = json.loads(item.arte)
                except ValueError:
                    pass
            if item.midia_id:  # imagem do visual: o computador baixa em /api/ponte/midia/<id> (e guarda pelo hash)
                from ..modelos import VisualCampanha

                v = db.get(VisualCampanha, item.midia_id)
                if v is not None and v.imagem_hash:
                    envio["midia"] = {"id": v.id, "hash": v.imagem_hash, "tipo": v.imagem_tipo}
            if item.arquivo_id:  # arquivo da tela Conversas: o computador baixa em /api/ponte/arquivo/<id>
                from ..modelos import ArquivoEnvio

                a = db.get(ArquivoEnvio, item.arquivo_id)
                if a is not None:
                    envio["arquivo"] = {"id": a.id, "hash": a.hash, "tipo": a.tipo, "nome": a.nome}
            envios.append(envio)
        comandos = []
        for c in db.execute(select(ComandoWhatsApp).where(ComandoWhatsApp.status == "aguardando")
                            .order_by(ComandoWhatsApp.id).limit(10)).scalars():
            c.status, c.retirada_em = "retirado", agora()
            comandos.append({"id": c.id, "acao": c.acao, "dados": json.loads(c.dados or "{}")})
        desde = ler_config_int(db, "wl_ultimo_id", 0)
        desde_conversas = ler_config_int(db, "wl_conv_ultimo_id", 0)
        # Rápido (3 s; o computador usa no mínimo 5) com a tela WhatsApp aberta, com pedidos ou enquanto as conversas
        # antigas são copiadas; 10 s com a tela Conversas aberta (antes 5 s: cada troca são consultas no banco da nuvem;
        # 17/11/2026); 30 s parado (o computador então usa o ritmo dele: 1 min de dia, 5 min à noite).
        if comandos or envios or ler_config_int(db, "wl_conv_pendente", 0) or _tela_aberta(db, "wl_tela_vista_em"):
            intervalo = 3
        elif _tela_aberta(db, "wl_conversas_vista_em"):
            intervalo = 10
        else:
            intervalo = 30
    return {"desde": desde, "envios": envios, "comandos": comandos, "intervalo": intervalo,
            "desde_conversas": desde_conversas}


CAMPOS_STATUS = ("conectado", "tipo", "estado", "numero", "enviadas_hoje", "limite_diario", "dentro_do_horario",
                 "horario", "estado_codigo", "erro", "qr", "regras", "conexoes",
                 "espera",  # de quantos em quantos segundos o computador dá sinal (1 min de dia, 5 min à noite)
                 "versao_vence_em")  # até quando o WhatsApp deve aceitar a versão dele (alertas._versao_vencendo)


STATUS_IGUAL_SEG = 50  # status igual ao gravado: só grava de novo (para o "visto_em") depois disto


def _gravar_status(db, recebido: dict) -> None:
    from datetime import datetime

    status = json.loads(json.dumps({k: recebido.get(k) for k in CAMPOS_STATUS}, default=str))
    # O computador manda o status a cada troca (de 5 em 5 s com a tela aberta). Igual ao gravado e com o último sinal
    # recente, não grava de novo: cada gravação é uma escrita no banco da nuvem (17/11/2026). O "visto_em" fica no
    # máximo 50 s para trás, longe do limite que diz "computador desligado" (whatsapp_leads.SEGUNDOS_SEM_SINAL, 3 min).
    anterior = ler_config_json(db, "wl_status", {})
    if isinstance(anterior, dict):
        try:
            visto = datetime.fromisoformat(str(anterior.pop("visto_em", "")))
            if anterior == status and 0 <= (agora() - visto).total_seconds() < STATUS_IGUAL_SEG:
                return
        except ValueError:
            pass
    status["visto_em"] = agora().isoformat()
    gravar_config(db, "wl_status", status)


def _data_wl(valor):
    """Data e hora do WhatsApp Leads ("AAAA-MM-DD HH:MM:SS", hora local). None se vazia ou inválida."""
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(valor)[:19]) if valor else None
    except ValueError:
        return None


NAO_SAIU = ("erro", "cancelada")  # no WhatsApp Leads, de vez: ele não tenta de novo (com o celular desligado, ela espera)


def _guardar_conversas(db, conversas: dict) -> None:
    """Cópia das conversas do WhatsApp Leads (todas as mensagens) para a tela Conversas."""
    from datetime import datetime

    mensagens = conversas.get("mensagens") or []
    ids = [int(m["id"]) for m in mensagens]
    existentes = set(db.execute(select(MensagemWhatsApp.id_wl).where(MensagemWhatsApp.id_wl.in_(ids))).scalars()) if ids else set()
    tocadas = set()  # conversas com resposta de gente ou recebida não lida: a recebida já respondida fica lida
    criadas = []  # as mensagens novas deste lote (o anexo do arquivo mandado pela tela, logo abaixo)
    for m in mensagens:
        if int(m["id"]) in existentes:
            continue
        # celular sempre com o 9 (o WhatsApp entrega números antigos sem ele): é a chave da conversa na tela
        telefone = util.com_nono_digito(m.get("telefone", "")) or util.so_digitos(m.get("telefone", ""))
        try:
            criado = datetime.fromisoformat(str(m.get("criado_em", ""))[:19])
        except ValueError:
            criado = agora()
        nova = MensagemWhatsApp(id_wl=int(m["id"]), telefone=telefone[:20], nome=str(m.get("nome") or "")[:200],
                                conexao=str(m.get("conexao") or "principal")[:40],
                                direcao=str(m.get("direcao", ""))[:10], texto=str(m.get("texto") or ""),
                                status=str(m.get("status") or "")[:20], erro=str(m.get("erro") or "")[:500],
                                origem=str(m.get("origem") or "")[:30], criado_em=criado,
                                lida=m.get("direcao") != "entrada" or m.get("origem") == "historico",
                                entregue_em=_data_wl(m.get("entregue_em")),
                                visualizada_em=_data_wl(m.get("visualizada_em")),
                                apagada_em=_data_wl(m.get("apagada_em")))
        db.add(nova)
        criadas.append(nova)
        if (nova.direcao == "saida" and nova.origem in conexoes.ORIGENS_DE_GENTE) or (
                nova.direcao == "entrada" and not nova.lida):
            tocadas.add((nova.conexao, nova.telefone))
    if criadas:  # a mensagem com o arquivo mandado pela tela Conversas: o anexo entrou antes dela (confirmados)
        from ..modelos import AnexoWhatsApp
        from .conversas import tipo_de_anexo

        tipos = dict(db.execute(select(AnexoWhatsApp.id_wl, AnexoWhatsApp.tipo)
                                .where(AnexoWhatsApp.id_wl.in_([n.id_wl for n in criadas]))).all())
        for nova in criadas:
            if nova.id_wl in tipos:
                nova.anexo = tipo_de_anexo(tipos[nova.id_wl])
    if tocadas:  # respondeu pelo celular ou por uma tela = leu (o número vermelho do menu Conversas, 23/11/2026)
        db.flush()
        conexoes.marcar_respondidas(db, tocadas)
    # Status das mensagens: UMA consulta, só com as colunas que mudam. Antes era uma consulta por mensagem, com a linha
    # inteira, a cada 30 s (3 s com a tela aberta): era o que mais gastava o tráfego do Supabase (14/11/2026).
    # Também a hora em que o contato recebeu e leu ("Dados da mensagem", 23/11/2026) e a em que a mensagem foi apagada
    # para todos (24/11/2026): só entram, nunca somem.
    novos = {int(s["id"]): (str(s.get("status") or "")[:20], str(s.get("erro") or "")[:500],
                            _data_wl(s.get("entregue_em")), _data_wl(s.get("visualizada_em")),
                            _data_wl(s.get("apagada_em")))
             for s in conversas.get("status") or []}
    apagou_alguma, nao_sairam = False, {nova.id_wl: nova.erro for nova in criadas if nova.status in NAO_SAIU}
    if novos:
        for id_, id_wl, atual, erro, entregue, visualizada, apagada in db.execute(
                select(MensagemWhatsApp.id, MensagemWhatsApp.id_wl, MensagemWhatsApp.status, MensagemWhatsApp.erro,
                       MensagemWhatsApp.entregue_em, MensagemWhatsApp.visualizada_em, MensagemWhatsApp.apagada_em)
                .where(MensagemWhatsApp.id_wl.in_(list(novos)))).all():
            status, erro_novo, entregue_nova, visualizada_nova, apagada_nova = novos[id_wl]
            valores = {"status": status, "erro": erro_novo} if (atual, erro or "") != (status, erro_novo) else {}
            if status in NAO_SAIU and atual not in NAO_SAIU:
                nao_sairam[id_wl] = erro_novo
            if entregue_nova and entregue_nova != entregue:
                valores["entregue_em"] = entregue_nova
            if visualizada_nova and visualizada_nova != visualizada:
                valores["visualizada_em"] = visualizada_nova
            if apagada_nova and not apagada:  # também a recebida que o contato apagou (o texto fica, 24/11/2026)
                valores["apagada_em"] = apagada_nova
                apagou_alguma = True
            if valores:
                db.execute(update(MensagemWhatsApp).where(MensagemWhatsApp.id == id_).values(**valores))
    if apagou_alguma:  # a lista aberta mostra o aviso, se era a última mensagem da conversa
        from .conversas import _mudou

        _mudou(db)
    if nao_sairam:  # a escrita por uma pessoa (o número não tem WhatsApp, por exemplo): a ficha do lead também avisa
        itens = db.execute(select(PonteWhatsApp).where(
            PonteWhatsApp.manual.is_(True), PonteWhatsApp.id_wl.in_([str(id_wl) for id_wl in nao_sairam]))
            .order_by(PonteWhatsApp.id)).scalars()
        for item in {i.id_wl: i for i in itens}.values():  # uma só: o id de lá pode repetir o de uma antiga
            _na_ficha_do_lead(db, item, f"não saiu: {nao_sairam[int(item.id_wl)] or 'sem motivo'}")
    if "ultimo_id" in conversas:
        gravar_config(db, "wl_conv_ultimo_id", str(int(conversas["ultimo_id"])))
    gravar_config(db, "wl_conv_pendente", "1" if len(mensagens) >= 300 else "0")


def _tela_aberta(db, chave: str) -> bool:
    """Alguém está com a tela WhatsApp ("wl_tela_vista_em") ou Conversas ("wl_conversas_vista_em") aberta? Cada tela
    anota isso no máximo a cada 10 s (whatsapp_leads.marcar_tela): vale por 30 s."""
    from datetime import datetime

    from ..banco import ler_config

    try:
        return (agora() - datetime.fromisoformat(ler_config(db, chave))).total_seconds() < 30
    except ValueError:
        return False


@rotas.post("/ponte/retorno")
async def ponte_retorno(request: Request):
    """O computador devolve o id de cada mensagem na fila de lá e as novidades (respostas, status, quem saiu).
    Revisão de 04/12/2026: os confirmados, os pedidos e o status são gravados primeiro, as conversas à parte, e cada
    resposta é tratada na sua vez (_aplicar_novidades). Antes era tudo uma transação só: um erro numa resposta desfazia
    também os confirmados e voltava a cada troca, travando o retorno de vez."""
    if not _ponte_autorizada(request):
        return JSONResponse({"erro": "token inválido"}, status_code=403)
    try:
        # sem o caractere nulo: o banco recusa o texto com ele, e uma mensagem só parava a cópia das conversas de todos os
        # números (o mesmo lote voltava a cada troca) ou deixava a resposta do lead fora da IA SDR (25/12/2026)
        dados = util.sem_nulo(await request.json())
    except ValueError:
        return JSONResponse({"erro": "json inválido"}, status_code=400)
    with sessao() as db:
        for c in dados.get("confirmados", []):
            item = db.get(PonteWhatsApp, int(c.get("id", 0)))
            if item is None:
                continue
            msg = db.execute(select(Mensagem).where(Mensagem.modo == "whatsapp-leads",
                                                    Mensagem.id_externo == f"p{item.id}")).scalars().first()
            if c.get("erro"):
                repetida = item.status == "erro"  # o computador manda a mesma resposta até o retorno dar certo
                item.status, item.erro = "erro", str(c["erro"])[:500]
                if msg:
                    msg.status, msg.erro = "falhou", item.erro
                if not repetida:
                    _nao_saiu(db, item, f"não saiu: {item.erro}")
            else:
                if item.status == "erro":  # dada por perdida (_sem_confirmacao), e saiu: na conversa fica a cópia que vem de lá
                    db.execute(delete(MensagemWhatsApp).where(MensagemWhatsApp.id_wl == -item.id))
                item.status, item.id_wl = "na_fila", str(c.get("id_wl", ""))
                if msg:
                    msg.id_externo = item.id_wl
            if item.arquivo_id:  # arquivo da tela Conversas: vira o anexo da mensagem (ou sai, se não foi)
                try:
                    with db.begin_nested():  # à parte: o anexo que não grava fica fora da conversa, mas não segura o
                        # retorno. O computador manda os mesmos confirmados, com as respostas dos clientes, até dar certo
                        _arquivo_enviado(db, item, c.get("id_wl"), not c.get("erro"))
                except Exception:  # noqa: BLE001
                    log.exception("O arquivo da mensagem %s da ponte não ficou na conversa", item.id)
        for c in dados.get("comandos") or []:
            comando = db.get(ComandoWhatsApp, int(c.get("id") or 0))
            if comando:
                comando.status, comando.erro = ("erro", str(c["erro"])[:500]) if c.get("erro") else ("feito", "")
                if comando.acao == "apagar_mensagem" and comando.status == "feito":  # "Apagar para todos" (Conversas)
                    from .conversas import mensagem_apagada

                    mensagem_apagada(db, comando)
        if dados.get("status"):  # status logo depois dos pedidos (ex.: QR code novo)
            _gravar_status(db, dados["status"])
    if dados.get("conversas"):
        try:
            with sessao() as db:  # à parte: um erro aqui não desfaz os confirmados nem deixa as respostas de fora
                _guardar_conversas(db, dados["conversas"])
        except Exception:  # noqa: BLE001 - elas vêm de novo na próxima troca (o wl_conv_ultimo_id não andou)
            log.exception("Erro ao guardar a cópia das conversas do WhatsApp Leads")
    novidades = dados.get("novidades") or {}
    # numa linha de execução à parte: a IA e o e-mail de aviso não param as outras telas deste processo
    resultado = (await asyncio.to_thread(_aplicar_novidades, novidades)) if novidades else {}
    return {"ok": True, **resultado}


SEGUNDOS_DA_TRAVA_DAS_RESPOSTAS = 600  # uma troca tratando as respostas do WhatsApp Leads (a IA pode demorar)


def _aplicar_novidades(novidades: dict) -> dict:
    """As novidades do WhatsApp Leads: primeiro o status dos envios e quem saiu; depois cada resposta na sua transação,
    com o wl_ultimo_id andando junto. A resposta que dá erro fica no registro de atividades e o retorno segue com as
    outras; a que já foi tratada não entra de novo se o computador mandar o mesmo lote outra vez (ele manda de novo
    quando a resposta daqui demora mais de 30 s), nem enquanto a primeira troca ainda está nelas (trava)."""
    resultado = {"respostas": 0, "status": 0, "opt_out": 0}
    try:
        with sessao() as db:  # as respostas ficam para depois; aqui só dizem por qual número QR chegou o SAIR de quem
            # foi bloqueado (sdr.leads_do_sair_no_qr), mesmo sem a cópia das conversas (revisão de 05/12/2026)
            sem_as_respostas = {**novidades, "recebidas": [], "recebidas_do_lote": novidades.get("recebidas") or []}
            resultado.update(sdr.aplicar_novidades_whatsapp(db, sem_as_respostas))
    except Exception:  # noqa: BLE001 - um erro aqui não pode deixar as respostas de fora
        log.exception("Erro no status dos envios ou nos bloqueados do WhatsApp Leads")
    recebidas = novidades.get("recebidas") or []
    dono = trabalhos.pegar_trava("ponte_respostas", SEGUNDOS_DA_TRAVA_DAS_RESPOSTAS) if recebidas else None
    if recebidas and dono is None:
        # outra troca ainda está tratando as respostas: aqui o wl_ultimo_id não anda, e o que ela não tratar volta na
        # próxima troca
        return resultado
    try:
        for recebida in recebidas:
            numero = int(recebida.get("id") or 0)
            try:
                with sessao() as db:
                    if numero and numero <= ler_config_int(db, "wl_ultimo_id", 0):
                        continue  # já tratada
                    resultado["respostas"] += sdr.aplicar_novidades_whatsapp(db, {"recebidas": [recebida]})["respostas"]
                    if numero:
                        gravar_config(db, "wl_ultimo_id", str(numero))
            except Exception as erro:  # noqa: BLE001 - uma resposta com problema não pode travar as outras
                log.exception("Erro ao tratar a resposta %s do WhatsApp Leads", numero)
                with sessao() as db:
                    registrar_log(db, None, "resposta_whatsapp_com_erro", "mensagens_whatsapp", None,
                                  f"A resposta {numero} que chegou pelo WhatsApp Leads deu erro e não entrou na IA SDR "
                                  f"(a conversa está na tela Conversas): {str(erro)[:300] or erro.__class__.__name__}",
                                  modulo="WhatsApp")
    finally:
        if dono is not None:
            trabalhos.soltar_trava("ponte_respostas", dono)
    if "ultimo_id" in novidades:
        with sessao() as db:  # nunca volta (outra troca pode ter ido mais longe)
            ultimo = max(int(novidades["ultimo_id"]), ler_config_int(db, "wl_ultimo_id", 0))
            gravar_config(db, "wl_ultimo_id", str(ultimo))
    return resultado
