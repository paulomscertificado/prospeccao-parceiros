"""Avisos por e-mail quando algo para (auditoria de 11/11/2026, P0.2: em 07/11 os números ficaram 19 horas parados
sem ninguém saber).

A cada 5 minutos (rotinas.rodada) o sistema confere:
- o WhatsApp Leads (a ponte, serviço whatsapp-leads do servidor desde 18/11/2026) parado há mais de 15 minutos;
- número de WhatsApp em uso desconectado há mais de 15 minutos;
- a versão do WhatsApp Leads perto de ser recusada pelo WhatsApp (desde 22/12/2026; avisa 3 semanas antes, com lembrete
  por semana, e só para a MS: Admin Master e administradores da AR MS);
- o banco perto de encher (80% do limite_banco_mb de Configurações > Geral; ele divide o disco do servidor);
- uma rotina (fila de e-mail, fila do WhatsApp, leitura de respostas...) falhando 3 vezes seguidas; nas filas de envio,
  cada marca conta as suas (da_marca);
- e-mails da fila falhando (5 ou mais na última hora) ou a caixa de envio recusando os e-mails da fila automática há
  mais de 1 hora (caixa_com_erro: a fila só espera e não grava "Não saiu");
- número com os contatos frios pausados por pedidos de SAIR (mensagens.limite_de_frios);
- o agendador que ficou mais de 30 minutos sem rodar (aviso quando ele volta; com ele parado, quem avisa é o vigia do
  GitHub pelo /api/saude, que responde 503: relogio.parado_desde);
- a cópia de segurança (backup) do servidor (prospeccao-copia, todo dia às 06:10) parada há mais de 3 dias e meio (a
  conferência diária do servidor já avisa com 30 horas e também quando as cópias param de ir para o Google Drive);
- a API de licenças do Assinador MS (assinador-ms/api_licencas, no mesmo servidor) sem responder em 2 conferências
  seguidas (desde 26/11/2026; o aviso vai só para a MS: Admin Master e administradores da AR MS);
- a manutenção programada do servidor (servidor/ms_manutencao.py, desde 28/11/2026): parada, presa, um passo da
  manutenção de domingo que não terminou ou a conferência achando serviço parado, endereço fora do ar, cadeado
  vencendo, disco cheio ou cópia de segurança atrasada (o aviso vai para a plataforma: Admin Master e a lista).

Cada problema vira UM e-mail para os administradores (ou para a lista em Configurações), um lembrete a cada 12 horas
enquanto durar e um e-mail de "resolvido" quando volta ao normal. Também aparece no sino do sistema. O que já passou
(chave "evento:", como um passo da manutenção de domingo que não terminou) vira um e-mail só, sem lembrete nem
"resolvido". Só roda na nuvem (no computador local o sistema é uma cópia de testes)."""

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import func, select, text

from . import ars, config, relogio
from .banco import agora, gravar_config, ler_config, ler_config_int, ler_config_json, sessao
from .modelos import Mensagem, Notificacao, Tenant, Usuario

log = logging.getLogger(__name__)

ESTADO = "alertas_estado"        # {chave: {"titulo", "texto", "link", "desde", "avisado_em"}}
FALHAS = "alertas_falhas"        # {rotina: {"seguidas", "erro", "desde", "ultimo"}}; "rotina:marca" = da_marca
CAIXAS = "alertas_caixas_email"  # {contas_email.chave: {"desde", "ultimo", "erro"}}: caixa recusando a fila de e-mail
CAIXA_PARADA = timedelta(hours=1)      # a caixa recusa os e-mails da fila há 1 hora: avisa
# A fila não tenta mais pela caixa (nada esperando; cobre o fim de semana): esquece. Vale também para a marca (da_marca)
CAIXA_ESQUECIDA = timedelta(days=3)
LICENCAS = "alertas_licencas"    # {"seguidas", "erro", "desde"}: conferências seguidas da API de licenças sem resposta
LICENCAS_SEGUIDAS = 2            # 2 conferências seguidas (~10 min): reiniciar ou publicar a API não vira aviso
TEMPO_LICENCAS = 10              # segundos esperando o /ready responder
ULTIMA_RODADA = relogio.ULTIMA_RODADA  # "alertas_ultima_rodada"
# Marca que o computador que baixa as cópias para o Google Drive grava no servidor quando o Drive fica com as mais novas
# (servidor/pc/baixar_copias.py), ao lado do arquivo da manutenção; a conferência diária (servidor/ms_manutencao.py)
# trata como problema a marca com mais de 84 h (3 dias e meio: o computador fica desligado no fim de semana, como no
# BACKUP_ATRASADO). Aqui só aparece em Configurações > Integrações.
COPIAS_FORA = "copias_fora.ok"
COPIAS_FORA_ATRASADAS = timedelta(hours=84)
REPETIR = timedelta(hours=12)    # lembrete enquanto o problema durar
ESPERA_PONTE = timedelta(minutes=15)
ESPERA_NUMERO = timedelta(minutes=15)
VERSAO_AVISAR_ANTES = timedelta(days=21)  # a versão do WhatsApp Leads vai vencer: avisa 3 semanas antes
VERSAO_REPETIR = timedelta(days=7)        # e lembra por semana, porque nada parou ainda
FALHAS_SEGUIDAS = 3
BURACO_DO_AGENDADOR = timedelta(minutes=30)
BACKUP_ATRASADO = timedelta(hours=84)  # 3 dias e meio (o fim de semana sem backup não avisa)
# avisa uma vez só: o que já passou e a IA do SDR Core, que só é tentada quando alguém pergunta
SEM_LEMBRETE = ("evento:", "rotina:agente_ia", "rotina:memoria_ia")
SEM_RESOLVIDO = ("pausado:", "evento:")  # some sem e-mail de "resolvido" (vale para o dia / já passou)
MANUTENCAO_SEM_SEMANAL = timedelta(days=8)        # a semanal roda todo domingo às 03:00 (servidor/ms_manutencao.py)
MANUTENCAO_SEM_CONFERENCIA = timedelta(hours=50)  # a conferência roda todo dia às 07:15 e 3 min depois de ligar
MANUTENCAO_PRESA = timedelta(hours=3)             # começou e não terminou (ou reiniciou e a conferência não rodou)
MANUTENCAO_EVENTO = timedelta(hours=24)           # passo da semanal que não terminou: aparece por 24 h
LINK_MANUTENCAO = "/configuracoes?aba=integracoes#avisos"
DOC_MANUTENCAO = "passo a passo em prospeccao-parceiros/docs/manutencao-servidor.md"
MOTIVOS_DA_CONFERENCIA = {"depois_do_reinicio": "depois do reinício da manutenção de domingo",
                          "ligou": "logo depois de o servidor ligar, fora da manutenção",
                          "diaria": "conferência diária", "semanal": "manutenção de domingo",
                          "avulsa": "conferência feita à mão"}
NOMES_ROTINAS = {"fila_email": "fila de e-mails", "fila_whatsapp": "fila do WhatsApp",
                 "fila_whatsapp_oficial": "fila dos avisos pela API oficial do WhatsApp",
                 "sincronizar_whatsapp": "leitura das respostas do WhatsApp", "ler_emails": "leitura das respostas por e-mail",
                 "empresas_novas": "busca diária de Empresas novas", "renovacao": "campanha diária de Renovação", "rotina_hora": "rotina de hora em hora",
                 "fotos_whatsapp_oficial": "download das fotos que chegam no número oficial",
                 "agenda_whatsapp_oficial": "agenda da Renovação pela API oficial do WhatsApp",
                 "agente_ia": "IA do SDR Core (o agente do balão)",
                 "memoria_ia": "leitura das conversas dos leads pela IA do SDR Core",
                 "memoria_dos_leads": "fila da leitura das conversas dos leads",
                 "aprendizados": "contas do que cada marca aprendeu (Inteligência)"}


def ligado() -> bool:
    return config.NA_NUVEM or config.ALERTAS_LIGADOS


def _admins(db, ar=None, todos: bool = False) -> list[Usuario]:
    """Admin Master sempre; os administradores da AR do problema (ou de todas as ARs, se `todos`)."""
    pessoas = db.execute(select(Usuario).where(Usuario.perfil == "admin", Usuario.ativo.is_(True))
                         .order_by(Usuario.id)).scalars().all()
    return [u for u in pessoas if u.master or todos or (ar is not None and u.tenant_id == ar)]


def destinatarios(db, ar=None, todos: bool = False) -> list[str]:
    """Quem recebe os avisos por e-mail (white label, Fase 4): a lista de Configurações (alertas_emails, da
    plataforma) ou, se vazia, o Admin Master; mais os administradores da AR do problema (número desconectado,
    pausa de frios), ou de todas as ARs quando o problema é de todas (WhatsApp Leads parado)."""
    lista = [e.strip() for e in (ler_config(db, "alertas_emails") or "").replace(";", ",").split(",") if "@" in e]
    pessoas = _admins(db, ar, todos)
    if not lista:
        lista = [u.email for u in pessoas if u.master and u.email]
    for u in pessoas:
        if not u.master and u.email and u.email not in lista:
            lista.append(u.email)
    return lista


# ---------------------------------------------------------------- O que está errado agora

def _ler_data(texto) -> datetime | None:
    try:
        return datetime.fromisoformat(str(texto)) if texto else None
    except ValueError:
        return None


def _numeros_em_uso(db) -> set[str]:
    """Números que mandaram WhatsApp nos últimos 7 dias (número parado de quem não usa não gera aviso)."""
    return set(db.execute(select(Mensagem.conexao).where(
        Mensagem.canal == "whatsapp", Mensagem.direcao == "saida", Mensagem.conexao != "",
        Mensagem.criado_em >= agora() - timedelta(days=7)).distinct()).scalars())


def _nomes_dos_numeros(db) -> dict[str, str]:
    from .modelos import ConexaoWhatsApp

    return {c.id: c.nome or c.id for c in db.execute(select(ConexaoWhatsApp)).scalars()}


def _numero_desconectado(nome: str, dados: dict) -> tuple[str, str]:
    """(título, texto) do aviso de um número desconectado, com o motivo que o WhatsApp Leads informa. Só manda ler o QR
    code quando é isso mesmo: em 21/12/2026 o WhatsApp deixou de aceitar a versão do programa, e o aviso mandou ler o QR
    code de dois números que voltaram sozinhos depois da atualização."""
    titulo, situacao = f"WhatsApp desconectado: {nome}", dados.get("estado_codigo") or "desconectado"
    numero = f"O número \"{nome}\" está desconectado"
    paradas = "As mensagens deste número ficam paradas até ele voltar."
    motivo = f". Motivo: {str(dados['erro']).rstrip('.')}" if dados.get("erro") else ""
    if dados.get("motivo") == "versao":
        return f"{titulo} (programa desatualizado)", (
            f"{numero} porque o WhatsApp deixou de aceitar a versão do WhatsApp Leads, o programa do servidor que "
            f"mantém os números conectados. O problema não é no celular, e ler o QR code não resolve. {paradas}\n\n"
            "O que fazer: avisar quem cuida do sistema para atualizar o WhatsApp Leads (passo a passo em "
            "whatsapp-leads/docs/arquitetura.md, \"Quando a neonize vence\"). Até lá, não clicar em Pausar, Desligar "
            "nem Remover na tela WhatsApp: depois da atualização, o número volta sozinho (se ele tinha sido desligado, "
            "será preciso ler o QR code).")
    if situacao in ("conectando", "iniciando"):
        fazer = ("esperar, porque o sistema tenta de novo sozinho. Não precisa ler o QR code. Se o número não voltar "
                 "em 1 hora, avisar quem cuida do sistema para conferir o registro do WhatsApp Leads no servidor "
                 "(journalctl -u whatsapp-leads -n 50).")
        motivo = motivo or ": a conexão caiu e ainda não voltou"
    elif situacao == "erro":
        fazer = ("seguir o que diz o motivo. Se ele não disser o que fazer, avisar quem cuida do sistema antes de "
                 "desligar o número ou de ler o QR code de novo.")
    else:  # pausado, desligado, tirado pelo celular ou com o QR code esperando a leitura
        fazer = ("abrir a tela WhatsApp do sistema e, no cartão deste número, clicar em Conectar com QR code. Se "
                 "aparecer um QR code, ler com o celular desse número.")
    return titulo, f"{numero}{motivo}. {paradas}\n\nO que fazer: {fazer}"


def _versao_vencendo(db, status: dict, agora_: datetime) -> dict[str, dict]:
    """O WhatsApp recusa as versões antigas do WhatsApp Leads sem avisar (em 21/12/2026 os números caíram à noite).
    Quem estima a data é o WhatsApp Leads ("versao_vence_em", NEONIZE_VENCE_EM no config.py dele), e o aviso acaba
    quando ele passa a informar a data de uma versão nova. Vale o último status recebido, mesmo com a ponte parada:
    senão sairia um "resolvido" sem ninguém ter atualizado. Só para a MS, que cuida do programa."""
    vence = _data_local(status.get("versao_vence_em"))
    if vence is None or agora_ < vence - VERSAO_AVISAR_ANTES:
        return {}
    numeros = (status.get("conexoes") or {}).values()
    titulo, comeco, quando = "agora", "", "o quanto antes"
    if any((n or {}).get("motivo") == "versao" for n in numeros):  # o WhatsApp recusou antes do que se estimava
        prazo = "A de hoje já foi recusada em pelo menos um número: os outros"
    elif agora_ >= vence:
        prazo = f"O prazo estimado da versão de hoje era {vence:%d/%m/%Y}: os"
    else:
        titulo, quando = f"até {vence:%d/%m}", "antes dessa data"
        comeco = "Este é um aviso antecipado: nada parou por causa disso.\n\n"
        prazo = (f"A de hoje deve ser aceita só até {vence:%d/%m/%Y} (estimativa: o WhatsApp não informa a data). "
                 "Depois disso, os")
    return {"versao": {
        "titulo": f"O WhatsApp Leads precisa ser atualizado {titulo}",
        "texto": f"{comeco}O WhatsApp só aceita versões recentes do WhatsApp Leads, o programa do servidor que mantém "
        f"os números conectados. {prazo} números podem desconectar a qualquer hora. Se isso acontecer, nenhum "
        "WhatsApp sai nem chega por eles até a atualização.\n\nO que fazer: pedir a quem cuida do sistema para "
        f"atualizar o WhatsApp Leads {quando} (passo a passo em whatsapp-leads/docs/arquitetura.md, \"Quando a neonize "
        "vence\"). Não precisa mexer no celular nem ler o QR code.",
        "resolvido": ("O WhatsApp Leads foi atualizado", "A versão nova já está no ar. Se alguém pausou ou desligou "
                      "algum número nesse meio-tempo, ele não volta sozinho: é só clicar em Conectar com QR code no "
                      "cartão dele, na tela WhatsApp."),
        "link": "/configuracoes?aba=integracoes#avisos", "repetir": VERSAO_REPETIR, "ar": _ar_ms(db)}}


def tamanho_do_banco_mb(db) -> float | None:
    if db.get_bind().dialect.name != "postgresql":
        return None
    return (db.execute(text("select pg_database_size(current_database())")).scalar() or 0) / 1024 / 1024


# ---------------------------------------------------------------- API de licenças do Assinador MS (26/11/2026)

def _ar_ms(db) -> int | None:
    """A AR MS, dona do Assinador MS: o aviso da API de licenças vai para o Admin Master e os administradores dela."""
    return db.execute(select(Tenant.id).where(Tenant.slug == ars.AR_MS)).scalar()


def _erro_da_api_de_licencas(url: str) -> str:
    """Pergunta ao /ready da API. '' = no ar (200 com {"status": "ready"}); senão, o que deu errado, em poucas palavras."""
    try:
        r = httpx.get(url, timeout=TEMPO_LICENCAS)
    except httpx.TimeoutException:
        return f"não respondeu em {TEMPO_LICENCAS} segundos"
    except httpx.ConnectError:
        return "o serviço não atende: parece parado"
    except httpx.HTTPError as erro:
        return f"falha na conexão ({type(erro).__name__})"
    if r.status_code == 503:
        return "o serviço está ligado, mas o banco de dados das licenças não responde (erro 503)"
    if r.status_code != 200:
        return f"respondeu com o erro {r.status_code}"
    try:
        dados = r.json()
    except ValueError:
        dados = None
    return "" if isinstance(dados, dict) and dados.get("status") == "ready" else "respondeu algo inesperado"


def conferir_licencas(db) -> bool | None:
    """Confere a API de licenças do Assinador MS (no MESMO servidor, config.LICENCAS_READY_URL) e conta as conferências
    seguidas sem resposta em LICENCAS; com LICENCAS_SEGUIDAS, problemas_agora abre o aviso. Chamado por verificar (a
    cada 5 minutos). Devolve se está no ar (None = não confere: fora do servidor ou endereço vazio)."""
    url = config.LICENCAS_READY_URL
    if not url:
        return None
    erro = _erro_da_api_de_licencas(url)
    antes = ler_config_json(db, LICENCAS, {}) or {}
    if not erro:
        log.info("Assinador MS: API de licenças no ar")
        if antes:  # só grava quando havia falha (nada de gravar no banco a cada 5 minutos)
            log.info("Assinador MS: API de licenças voltou depois de %s conferência(s) sem resposta",
                     antes.get("seguidas", 0))
            gravar_config(db, LICENCAS, {})
        return True
    seguidas = int(antes.get("seguidas", 0) or 0) + 1
    gravar_config(db, LICENCAS, {"seguidas": seguidas, "erro": erro, "desde": antes.get("desde") or agora().isoformat()})
    log.warning("Assinador MS: API de licenças sem resposta (%s conferência(s) seguida(s)): %s", seguidas, erro)
    return False


# ---------------------------------------------------------------- Manutenção programada do servidor (28/11/2026)

def _data_local(texto) -> datetime | None:
    """Data do arquivo da manutenção na hora local sem fuso, como agora() (aceita também com fuso)."""
    data = _ler_data(texto)
    if data is not None and data.tzinfo is not None:
        data = data.astimezone().replace(tzinfo=None)
    return data


def situacao_da_manutencao() -> tuple[dict | None, str]:
    """O arquivo que a manutenção programada do servidor grava (config.MANUTENCAO_SITUACAO).
    (None, '') = não existe; (None, erro) = não deu para ler."""
    caminho = Path(config.MANUTENCAO_SITUACAO)
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, ""
    except (OSError, ValueError) as erro:
        return None, f"Não consegui ler o arquivo {caminho} ({type(erro).__name__})."
    return (dados, "") if isinstance(dados, dict) else (None, f"O arquivo {caminho} está num formato inesperado.")


def copias_fora_do_servidor() -> dict | None:
    """Quando o computador que baixa as cópias confirmou por último que o Google Drive tem as mais novas (a marca
    COPIAS_FORA, ao lado do arquivo da manutenção). {"em", "atrasada"}; None = sem marca (fora do servidor ou o
    computador ainda não confirmou nenhuma vez). Revisão de 05/12/2026: antes a tela não mostrava se elas paravam."""
    try:
        em = datetime.fromtimestamp(Path(config.MANUTENCAO_SITUACAO).with_name(COPIAS_FORA).stat().st_mtime)
    except (OSError, ValueError):
        return None
    em = em.replace(microsecond=0)
    return {"em": em, "atrasada": agora() - em > COPIAS_FORA_ATRASADAS}


def _lista(itens: list, maximo: int = 8) -> str:
    linhas = [f"- {item}" for item in itens[:maximo]]
    if len(itens) > maximo:
        linhas.append(f"- e mais {len(itens) - maximo}")
    return "\n".join(linhas)


def _problemas_da_manutencao(agora_: datetime) -> dict[str, dict]:
    """A manutenção programada do servidor (servidor/ms_manutencao.py): parada, presa, um passo da manutenção de
    domingo que não terminou (aviso único, chave "evento:") ou a conferência achando problema. Fora do servidor o
    arquivo não existe e nada é avisado; no servidor (produção) arquivo que não existe = manutenção não instalada."""
    dados, erro = situacao_da_manutencao()
    if dados is None:
        if not erro and not config.PRODUCAO:
            return {}
        return {"manutencao:instalacao": {
            "titulo": "Servidor: a manutenção programada não está funcionando",
            "texto": (erro or "A manutenção programada do servidor não está instalada.")
            + " Sem ela, as atualizações, a limpeza e a conferência automática dos serviços não acontecem.\n\n"
            f"O que fazer: avisar quem cuida do sistema ({DOC_MANUTENCAO}).",
            "link": LINK_MANUTENCAO}}
    achados: dict[str, dict] = {}
    semanal = dados.get("semanal") or {}
    conferencia = dados.get("conferencia") or {}
    instalada = _data_local(dados.get("instalada_em"))
    inicio = _data_local(semanal.get("inicio"))
    ultima_semanal = inicio or instalada
    ultima_conferencia = _data_local(conferencia.get("quando")) or instalada
    parado = []
    if ultima_semanal is None or agora_ - ultima_semanal > MANUTENCAO_SEM_SEMANAL:
        parado.append("a manutenção de domingo (03:00) "
                      + (f"não roda desde {ultima_semanal:%d/%m}" if ultima_semanal else "nunca rodou"))
    if ultima_conferencia is None or agora_ - ultima_conferencia > MANUTENCAO_SEM_CONFERENCIA:
        parado.append("a conferência diária (07:15) "
                      + (f"não roda desde {ultima_conferencia:%d/%m às %H:%M}" if ultima_conferencia else "nunca rodou"))
    if parado:
        achados["manutencao:parada"] = {
            "titulo": "Servidor: a manutenção programada parou",
            "texto": "No servidor, " + " e ".join(parado) + ". Sem ela, as atualizações, a limpeza e a conferência "
            "automática dos serviços não acontecem.\n\nO que fazer: avisar quem cuida do sistema para conferir os "
            f"agendamentos ms-manutencao ({DOC_MANUTENCAO}).",
            "link": LINK_MANUTENCAO}
    situacao = semanal.get("situacao")
    if situacao in ("em_andamento", "reiniciando") and inicio is not None and agora_ - inicio > MANUTENCAO_PRESA:
        achados["manutencao:presa"] = {
            "titulo": "Servidor: a manutenção de domingo não terminou",
            "texto": f"A manutenção de {inicio:%d/%m às %H:%M} "
            + ("reiniciou o servidor, mas a conferência de depois do reinício não rodou." if situacao == "reiniciando"
               else "começou e não terminou.")
            + f" Vale conferir se o sistema está funcionando normalmente.\n\nO que fazer: avisar quem cuida do sistema "
            f"({DOC_MANUTENCAO}).",
            "link": LINK_MANUTENCAO, "desde": inicio.isoformat()}
    fim = _data_local(semanal.get("fim"))
    passos = semanal.get("problemas") or []
    if passos and inicio is not None and fim is not None and agora_ - fim <= MANUTENCAO_EVENTO:
        achados[f"evento:manutencao:{inicio:%Y-%m-%d}"] = {
            "titulo": f"Servidor: um passo da manutenção de {inicio:%d/%m} não terminou",
            "texto": "Na manutenção de domingo:\n" + _lista(passos) + "\n\nO servidor continua funcionando e a "
            "manutenção do próximo domingo tenta de novo. Se repetir, avisar quem cuida do sistema "
            f"({DOC_MANUTENCAO}).",
            "link": LINK_MANUTENCAO, "desde": fim.isoformat()}
    quando = _data_local(conferencia.get("quando"))
    erros = conferencia.get("problemas") or []
    if erros and quando is not None and agora_ - quando <= MANUTENCAO_SEM_CONFERENCIA:
        consertado = conferencia.get("consertado") or []
        motivo = MOTIVOS_DA_CONFERENCIA.get(conferencia.get("motivo"), conferencia.get("motivo") or "conferência")
        achados["manutencao:servidor"] = {
            "titulo": "Servidor: a conferência automática encontrou problema",
            "texto": f"Na conferência de {quando:%d/%m às %H:%M} ({motivo}), o servidor estava assim:\n" + _lista(erros)
            + (f"\n\nJá resolvido sozinho:\n{_lista(consertado)}" if consertado else "")
            + f"\n\nO que fazer: avisar quem cuida do sistema ({DOC_MANUTENCAO}).",
            "link": LINK_MANUTENCAO, "desde": quando.isoformat()}
    return achados


def problemas_agora(db) -> dict[str, dict]:
    """{chave: {"titulo", "texto", "link", "desde"}} dos problemas de agora. "desde" = quando começou (se souber)."""
    from . import marca, mensagens

    agora_ = agora()
    achados: dict[str, dict] = {}

    if config.WHATSAPP_PONTE:
        status = ler_config_json(db, "wl_status", {}) or {}
        achados.update(_versao_vencendo(db, status, agora_))
        visto = _ler_data(status.get("visto_em"))
        if visto is None or agora_ - visto > ESPERA_PONTE:
            achados["ponte"] = {
                "titulo": "WhatsApp parado: o WhatsApp Leads não responde",
                "texto": (f"Desde {visto:%d/%m às %H:%M} " if visto else "Faz tempo que ")
                + "o WhatsApp Leads (o programa do servidor que mantém os WhatsApps conectados) não fala com o "
                "sistema. Enquanto isso nenhum WhatsApp sai nem chega, e as respostas dos leads não aparecem.\n\nO "
                "que fazer: avisar quem cuida do sistema para conferir o serviço whatsapp-leads no servidor (systemctl "
                f"status whatsapp-leads e journalctl -u whatsapp-leads -n 50; {DOC_MANUTENCAO}). A conferência "
                "diária do servidor (07:15) também tenta religar. Não abra o WhatsApp Leads num computador: desde "
                "18/11/2026 ele roda no servidor, e dois ligados disputam os mesmos números.",
                "link": "/whatsapp", "desde": visto.isoformat() if visto else "", "todos": True}
        else:
            em_uso = _numeros_em_uso(db)
            nomes = _nomes_dos_numeros(db)
            from .modelos import ConexaoWhatsApp

            ar_do_numero = dict(db.execute(select(ConexaoWhatsApp.id, ConexaoWhatsApp.tenant_id)).all())
            listados = status.get("conexoes")
            if listados is None:  # versão antiga do WhatsApp Leads: um número só
                listados = {"principal": {"conectado": status.get("conectado"), "estado": status.get("estado")}}
            # Número que o WhatsApp Leads não conhece sai pelo principal (WhatsApp Leads, automacoes.Fila._enviar):
            # é o principal que precisa estar conectado.
            vigiados = {cx if cx in listados else "principal" for cx in em_uso}
            for id_conexao in sorted(vigiados):
                dados = listados.get(id_conexao) or {}
                if not dados.get("conectado"):
                    titulo, texto = _numero_desconectado(nomes.get(id_conexao, id_conexao), dados)
                    achados[f"numero:{id_conexao}"] = {
                        "titulo": titulo, "texto": texto, "link": "/whatsapp", "espera": ESPERA_NUMERO,
                        "ar": ar_do_numero.get(id_conexao)}
            pausa = ler_config_int(db, "pausa_frios_sair", 0)
            for id_conexao in sorted(em_uso) if pausa else []:
                if mensagens.pedidos_para_sair_hoje(db, id_conexao) >= pausa:
                    nome = nomes.get(id_conexao, id_conexao)
                    achados[f"pausado:{id_conexao}:{agora_.date().isoformat()}"] = {
                        "titulo": f"WhatsApp {nome}: contatos frios pausados hoje",
                        "texto": (f"Hoje {pausa} ou mais pessoas pediram para sair "
                                  f"depois de receber mensagem do número \"{nome}\". Para proteger o número contra "
                                  "bloqueio, os contatos frios dele ficam parados até amanhã (quem já conversou com a "
                                  "empresa continua recebendo).\n\nVale revisar o texto da campanha e a lista de empresas."),
                        "link": "/envios", "ar": ar_do_numero.get(id_conexao)}

    # Do tempo da Vercel: só vale depois que o cron da Vercel (plano Pro) chamou a cada minuto
    # (relogio.registrar_nuvem). Desde 18/11/2026 quem chama é o relógio do servidor (prospeccao-relogio), que conta
    # como "outro": com ele parado este aviso não roda, e quem avisa é o vigia do GitHub pelo /api/saude (503,
    # relogio.parado_desde).
    parado = relogio.nuvem_atrasada(db)
    if parado is not None:
        achados["relogio"] = {
            "titulo": "Relógio das filas: o agendador de fora parou de chamar",
            "texto": (f"Desde {parado:%d/%m às %H:%M} o agendador de fora do servidor, que chamava o sistema a cada "
                      "minuto, não chama mais. As filas continuam andando com o relógio do próprio servidor "
                      "(agendamento prospeccao-relogio).\n\nO que fazer: avisar quem cuida do sistema para conferir o "
                      f"relógio no servidor (systemctl status prospeccao-relogio.timer; {DOC_MANUTENCAO})."),
            "link": "/configuracoes?aba=integracoes", "desde": parado.isoformat()}

    tamanho = tamanho_do_banco_mb(db)
    contratado = ler_config_int(db, "limite_banco_mb", int(config.CONFIG_PADRAO["limite_banco_mb"]))
    if tamanho is not None and contratado and tamanho >= 0.8 * contratado:
        achados["banco"] = {
            "titulo": f"Banco de dados quase cheio: {tamanho:.0f} de {contratado} MB",
            "texto": (f"O banco do sistema está com {tamanho:.0f} MB ({tamanho / contratado:.0%} do limite de "
                      "Configurações > Geral > Avisos e LGPD). Ele divide o disco do servidor com os outros sistemas e "
                      "as cópias de segurança: se o disco encher, o sistema para de gravar (leads, mensagens, "
                      "respostas).\n\nO que fazer: avisar quem cuida do sistema para conferir o espaço livre no "
                      f"servidor ({DOC_MANUTENCAO}) e, se sobrar espaço, aumentar o limite em Configurações > Geral."),
            "link": "/configuracoes?aba=integracoes"}

    for rotina, dados in (ler_config_json(db, FALHAS, {}) or {}).items():
        if (dados or {}).get("seguidas", 0) >= FALHAS_SEGUIDAS:
            if _esquecida(rotina, dados, agora_):
                continue
            qual, _, da_ar = rotina.partition(":")  # "fila_whatsapp_oficial:2": só a parte da marca 2 (da_marca)
            nome, ar = NOMES_ROTINAS.get(qual, qual), int(da_ar or 0) or None
            if da_ar:
                nome += f" {marca.frase(marca.da_ar(db, ar), 'de', nome=True)}"
            fazer, link = ("avisar quem cuida do sistema (o erro completo fica no registro do serviço prospeccao no "
                           "servidor: journalctl -u prospeccao)."), "/envios"
            if rotina in ("agente_ia", "memoria_ia"):
                fazer, link = ("conferir os créditos, o limite de gasto e a chave em platform.claude.com. Enquanto isso, o "
                               "agente continua com as opções prontas."), "/configuracoes?aba=integracoes#chave-agente"
            achados[f"rotina:{rotina}"] = {
                "titulo": f"Erro repetido na {nome}",
                "texto": (f"A {nome} falhou {dados['seguidas']} vezes seguidas. Último erro: {dados.get('erro', '')}"
                          f"\n\nO que fazer: {fazer}"),
                "link": link, "desde": dados.get("desde", ""), "ar": ar}

    backup = ler_config_json(db, "backup_ultimo", {}) or {}
    feito = _ler_data(backup.get("em"))
    if feito is not None and agora_ - feito > BACKUP_ATRASADO:
        achados["backup"] = {
            "titulo": "A cópia de segurança (backup) não é feita há dias",
            "texto": (f"O último backup do banco foi em {feito:%d/%m às %H:%M}. Ele é feito no servidor todo dia às "
                      "06:10 (agendamento prospeccao-copia) e depois o computador que guarda as cópias o baixa para o "
                      "Google Drive.\n\nO que fazer: avisar quem cuida do sistema para conferir a cópia no servidor "
                      f"(systemctl status prospeccao-copia e journalctl -u prospeccao-copia; {DOC_MANUTENCAO})."),
            "link": "/configuracoes?aba=integracoes", "desde": feito.isoformat()}

    licencas = ler_config_json(db, LICENCAS, {}) or {}
    if int(licencas.get("seguidas", 0) or 0) >= LICENCAS_SEGUIDAS:  # contadas por conferir_licencas (2 seguidas)
        comeco = _ler_data(licencas.get("desde"))
        achados["licencas"] = {
            "titulo": "Assinador MS: o servidor de licenças não responde",
            "texto": (f"Desde {comeco:%d/%m às %H:%M} " if comeco else "Há alguns minutos ")
            + f"o servidor de licenças do Assinador MS não responde ({licencas.get('erro') or 'sem resposta'}). "
            "Os clientes que já entraram no programa continuam assinando por até 72 horas com a licença guardada no "
            "computador, mas ninguém consegue entrar na conta (nem num computador novo) e as licenças não são renovadas "
            "enquanto ele não voltar.\n\nO que fazer: avisar quem cuida do sistema para conferir o serviço "
            "assinador-licencas no servidor (passo a passo em assinador-ms/docs/licencas/operacao.md).",
            "link": "/configuracoes?aba=integracoes#avisos", "desde": licencas.get("desde", ""), "ar": _ar_ms(db)}

    achados.update(_problemas_da_manutencao(agora_))

    desde = agora_ - timedelta(hours=1)
    falhas, total = db.execute(select(
        func.count(Mensagem.id).filter(Mensagem.status == "falhou"), func.count(Mensagem.id)).where(
        Mensagem.canal == "email", Mensagem.direcao == "saida", Mensagem.criado_em >= desde)).one()
    if falhas >= 5 and falhas >= total / 2:
        achados["email"] = {
            "titulo": "E-mails da fila não estão saindo",
            "texto": (f"Na última hora {falhas} de {total} e-mails falharam. Pode ser a senha de app do Google, a caixa "
                      "de envio cheia ou o servidor recusando.\n\nO que fazer: abrir Envios > Enviados (filtro "
                      "\"Não saiu\") para ver o erro e conferir Configurações > E-mail."),
            "link": "/envios"}
    achados.update(_caixas_com_erro(db, agora_))
    return achados


def _caixas_com_erro(db, agora_: datetime) -> dict[str, dict]:
    """Caixa de envio recusando os e-mails da fila automática (caixa_com_erro): a fila não grava "Não saiu" (o toque
    só espera), então o aviso acima não via. Um aviso por caixa depois de 1 hora assim ("espera"), para os
    administradores da AR dela (a principal é da plataforma). Fica de fora a conta removida ou pausada e a que a fila
    não tenta há dias."""
    from . import contas_email

    achados = {}
    for chave, dados in (ler_config_json(db, CAIXAS, {}) or {}).items():
        dados = dados or {}
        desde, ultimo = _ler_data(dados.get("desde")), _ler_data(dados.get("ultimo"))
        if desde is None or ultimo is None or agora_ - ultimo > CAIXA_ESQUECIDA:
            continue
        if chave == contas_email.chave(None):
            nome, onde, link, ar = "o e-mail principal", "Configurações > E-mail", "/configuracoes?aba=email", None
        else:
            numero = chave.rsplit(":", 1)[-1]
            conta = db.get(contas_email.ContaEmail, int(numero)) if numero.isdigit() else None
            if conta is None or not conta.ativa:
                continue
            nome, onde, link, ar = conta.endereco, "Contas de e-mail", "/email", contas_email._ar_da_conta(db, conta)
        achados[f"caixa:{chave}"] = {
            "titulo": f"E-mails da fila não estão saindo: {nome}",
            "texto": (f"Desde {desde:%d/%m às %H:%M} a caixa de envio ({nome}) recusa os e-mails das campanhas. "
                      f"Último erro: {dados.get('erro') or 'sem detalhe'}\n\nOs e-mails esperam na fila e saem "
                      "sozinhos quando a caixa voltar. Pode ser a senha de app do Google, a conta bloqueada ou o "
                      f"servidor recusando.\n\nO que fazer: conferir a senha da conta em {onde} e enviar o e-mail de "
                      "teste."),
            "link": link, "desde": desde.isoformat(), "espera": CAIXA_PARADA, "ar": ar}
    return achados


# ---------------------------------------------------------------- Mandar, lembrar e avisar que resolveu

def _avisar(db, assunto: str, corpo: str, link: str, ar=None, todos: bool = False) -> bool:
    """E-mail + aviso no sino: Admin Master (e a lista da plataforma) e os administradores da AR do problema.
    Devolve se o e-mail saiu."""
    from .integracoes import email_smtp

    for admin in _admins(db, ar, todos):
        db.add(Notificacao(usuario_id=admin.id, texto=assunto[:300], link=link))
    if not email_smtp.configurado():
        log.warning("Aviso sem e-mail (e-mail de envio não configurado): %s", assunto)
        return False
    saiu = False
    for destino in destinatarios(db, ar, todos):
        try:
            email_smtp.enviar(destino, f"[Prospecção] {assunto}"[:200],
                              f"{corpo}\n\nAbrir o sistema: {config.URL_PUBLICA}{link}\n\n"
                              "(Aviso automático do sistema de Prospecção.)", com_rodape=False)
            saiu = True
        except email_smtp.ErroEmail as erro:
            log.warning("Aviso por e-mail não saiu para %s: %s", destino, erro)
    return saiu


def _duracao(inicio: datetime, fim: datetime) -> str:
    minutos = max(int((fim - inicio).total_seconds() // 60), 0)
    if minutos < 60:
        return f"{minutos} min"
    horas, resto = divmod(minutos, 60)
    return f"{horas} h {resto:02d} min" if horas < 48 else f"{horas // 24} dias"


def verificar(db=None) -> dict:
    """Confere tudo e manda os avisos novos, os lembretes e os "resolvido". Devolve o que fez."""
    if db is None:
        with sessao() as nova:
            return verificar(nova)
    agora_ = agora()
    estado: dict = ler_config_json(db, ESTADO, {}) or {}
    feito = {"novos": 0, "lembretes": 0, "resolvidos": 0}
    try:
        conferir_licencas(db)  # conta as falhas seguidas da API de licenças do Assinador MS (lidas em problemas_agora)
    except Exception:  # noqa: BLE001 - não pode impedir os outros avisos
        log.exception("Não consegui conferir a API de licenças do Assinador MS")
    atuais = problemas_agora(db)
    for chave, p in atuais.items():
        anterior = estado.get(chave) or {}
        desde = _ler_data(anterior.get("desde")) or _ler_data(p.get("desde")) or agora_
        espera = p.get("espera") or timedelta(0)
        saiu = anterior.get("saiu", True)  # o último e-mail; se não saiu, tenta de novo em 12 h também no aviso semanal
        repetir = saiu and p.get("repetir") or REPETIR
        registro = {"titulo": p["titulo"], "texto": p["texto"], "link": p["link"], "desde": desde.isoformat(),
                    "avisado_em": anterior.get("avisado_em", ""), "ar": p.get("ar"), "todos": p.get("todos", False),
                    "resolvido": p.get("resolvido"), "saiu": saiu}
        avisado = _ler_data(registro["avisado_em"])
        if avisado is None and agora_ - desde >= espera:
            registro["saiu"] = _avisar(db, f"⚠️ {p['titulo']}", p["texto"], p["link"], p.get("ar"),
                                       p.get("todos", False))
            registro["avisado_em"] = agora_.isoformat()
            feito["novos"] += 1
        elif avisado is not None and agora_ - avisado >= repetir and not chave.startswith(SEM_LEMBRETE):
            comeco = "O primeiro aviso saiu" if p.get("repetir") else "Começou"  # com ritmo próprio: nada parou ainda
            registro["saiu"] = _avisar(db, f"⚠️ Continua: {p['titulo']}",
                                       f"{comeco} há {_duracao(desde, agora_)}.\n\n{p['texto']}", p["link"],
                                       p.get("ar"), p.get("todos", False))
            registro["avisado_em"] = agora_.isoformat()
            feito["lembretes"] += 1
        estado[chave] = registro
    falhas = ler_config_json(db, FALHAS, {}) or {}
    for chave in [c for c in estado if c not in atuais]:
        anterior, rotina = estado.pop(chave), chave.removeprefix("rotina:")
        if _esquecida(rotina, falhas.get(rotina) or {}, agora_):
            continue  # nada mais tenta sair por ela, e nada saiu: não dá para dizer que voltou ao normal
        if anterior.get("avisado_em") and not chave.startswith(SEM_RESOLVIDO):
            desde = _ler_data(anterior.get("desde")) or agora_
            titulo, texto = anterior.get("resolvido") or (
                anterior["titulo"],
                f"Voltou ao normal às {agora_:%H:%M} de {agora_:%d/%m} (durou {_duracao(desde, agora_)}).")
            _avisar(db, f"✅ Resolvido: {titulo}", texto, anterior.get("link", "/"), anterior.get("ar"),
                    anterior.get("todos", False))
            feito["resolvidos"] += 1
    gravar_config(db, ESTADO, estado)
    db.commit()
    return feito


def ativos(db, ar: int | None = None) -> list[dict]:
    """Os problemas avisados que ainda estão abertos (para a tela de Configurações). Com `ar` (quem vê é de uma AR): os
    da plataforma e os dessa AR; o de outra AR (número dela, API de licenças do Assinador MS) fica de fora, como o e-mail."""
    estado = ler_config_json(db, ESTADO, {}) or {}
    return [{"chave": c, **v} for c, v in sorted(estado.items(), key=lambda kv: kv[1].get("desde", ""))
            if ar is None or v.get("ar") in (None, ar)]


# ---------------------------------------------------------------- Chamado pelas rotinas

def da_marca(rotina: str, ar: int | None) -> str:
    """O nome de uma rotina em falhou e funcionou quando a falha é só de uma marca: cada uma conta as suas, e o aviso vai
    também para os administradores dela."""
    return f"{rotina}:{ar or 0}"


def _esquecida(rotina: str, dados: dict, agora_: datetime) -> bool:
    """A parte de uma marca (da_marca) só conta quando ela tem o que enviar: passou dias sem nenhuma tentativa, sai da
    lista dos problemas."""
    ultimo = _ler_data(dados.get("ultimo"))
    return ":" in rotina and ultimo is not None and agora_ - ultimo > CAIXA_ESQUECIDA


def falhou(rotina: str, erro: Exception) -> None:
    """Uma rotina deu erro: conta as falhas seguidas (3 seguidas = aviso)."""
    if not ligado():
        return
    try:
        with sessao() as db:
            falhas, agora_ = ler_config_json(db, FALHAS, {}) or {}, agora()
            dados = falhas.get(rotina) or {}
            if not dados or _esquecida(rotina, dados, agora_):
                dados = {"seguidas": 0, "desde": agora_.isoformat()}  # é um problema novo
            dados["ultimo"] = agora_.isoformat()
            dados["seguidas"] = int(dados.get("seguidas", 0)) + 1
            dados["erro"] = (str(erro).splitlines() or [type(erro).__name__])[0][:300] or type(erro).__name__
            falhas[rotina] = dados
            gravar_config(db, FALHAS, falhas)
            db.commit()
    except Exception:  # noqa: BLE001 - o banco pode ser o problema: só registra no log
        log.exception("Não consegui guardar a falha da rotina %s", rotina)


def funcionou(rotina: str) -> None:
    """A rotina rodou sem erro: zera as falhas dela (só grava se havia falha)."""
    if not ligado():
        return
    try:
        with sessao() as db:
            falhas = ler_config_json(db, FALHAS, {}) or {}
            if rotina in falhas:
                falhas.pop(rotina)
                gravar_config(db, FALHAS, falhas)
                db.commit()
    except Exception:  # noqa: BLE001
        log.exception("Não consegui zerar as falhas da rotina %s", rotina)


def caixa_com_erro(db, conta: str, erro: str) -> None:
    """A fila automática de e-mail não conseguiu mandar pela caixa `conta` (contas_email.chave): senha de app recusada,
    conta bloqueada, servidor fora. A fila não grava "Não saiu" a cada tentativa nem dá erro na rodada (o toque só
    espera, campanhas.processar_fila), então o aviso "E-mails da fila não estão saindo" conta pela hora do primeiro
    erro (1 hora assim: _caixas_com_erro). Grava na sessão da fila (vai junto com a pausa da conta). Revisão de
    04/12/2026: antes, a causa mais comum de fila de e-mail parada não chegava aos administradores por e-mail."""
    if not ligado():
        return
    caixas = ler_config_json(db, CAIXAS, {}) or {}
    agora_ = agora()
    anterior = caixas.get(conta) or {}
    ultimo = _ler_data(anterior.get("ultimo"))
    continua = ultimo is not None and agora_ - ultimo <= CAIXA_ESQUECIDA  # senão é um problema novo
    caixas[conta] = {"desde": (anterior.get("desde") if continua else "") or agora_.isoformat(timespec="seconds"),
                     "ultimo": agora_.isoformat(timespec="seconds"), "erro": str(erro or "")[:300]}
    gravar_config(db, CAIXAS, caixas)


def caixa_voltou(db, conta: str) -> None:
    """Saiu um e-mail pela caixa `conta`: o erro dela acabou (só grava se havia erro)."""
    if not ligado():
        return
    caixas = ler_config_json(db, CAIXAS, {}) or {}
    if conta in caixas:
        caixas.pop(conta)
        gravar_config(db, CAIXAS, caixas)


def marcar_rodada() -> None:
    """Chamado a cada rodada do agendador: se ele ficou mais de 30 minutos sem rodar, avisa (quando volta)."""
    if not ligado():
        return
    try:
        with sessao() as db:
            agora_ = agora()
            ultima = _ler_data(ler_config(db, ULTIMA_RODADA))
            gravar_config(db, ULTIMA_RODADA, agora_.isoformat(timespec="seconds"))
            if ultima is not None and agora_ - ultima > BURACO_DO_AGENDADOR:
                _avisar(db, "⚠️ O agendador ficou parado e voltou agora",
                        f"Entre {ultima:%d/%m %H:%M} e {agora_:%d/%m %H:%M} ({_duracao(ultima, agora_)}) ninguém "
                        "chamou o sistema: nenhum e-mail saiu, nenhuma resposta foi lida e nenhuma campanha andou. "
                        "Já voltou a funcionar.\n\nQuem chama o sistema a cada minuto é o relógio do próprio servidor "
                        "(agendamento prospeccao-relogio). Uma parada assim costuma ser o servidor desligado ou o "
                        "relógio desligado ou com erro: se ninguém sabe o motivo, avisar quem cuida do sistema para "
                        "conferir o registro do relógio no servidor (journalctl -u prospeccao-relogio; "
                        f"{DOC_MANUTENCAO}).",
                        "/envios")
            db.commit()
    except Exception:  # noqa: BLE001
        log.exception("Não consegui marcar a rodada do agendador")
