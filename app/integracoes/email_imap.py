"""Leitura das RESPOSTAS por e-mail (IMAP): a IA SDR identifica quem respondeu e classifica.

Configure IMAP_HOST, IMAP_USUARIO e IMAP_SENHA no .env (a mesma caixa que envia os e-mails).
Lê os e-mails dos últimos dias (lidos ou não, sem marcar nada como lido) que vieram de um lead cadastrado ou que
respondem a um e-mail enviado pelo sistema (In-Reply-To/References). Cada e-mail é processado uma vez só: o
Message-ID fica guardado na mensagem recebida.
"""

import email
import hashlib
import imaplib
import logging
import re
from datetime import datetime, timedelta, timezone
from email.errors import HeaderParseError
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime

from .. import config

log = logging.getLogger(__name__)


def configurado() -> bool:
    return bool(config.IMAP_HOST and config.IMAP_USUARIO and config.IMAP_SENHA)


def _assunto(valor) -> str:
    """O assunto em texto e numa linha só. Revisão de 04/12/2026: assunto comprido sem acento chega quebrado em duas
    linhas (o programa de e-mail dobra a linha) e a quebra ficava no texto: a resposta automática com ele dava
    ValueError no envio e a leitura parava. Assunto mal codificado (charset que não existe, bytes inválidos: um spam
    basta) dava erro e parava a leitura da caixa toda: vale o texto como veio. Cada e-mail também é lido à parte
    (ler_respostas, ler_devolucoes): um e-mail com outro problema fica de fora sozinho."""
    try:
        texto = str(make_header(decode_header(valor or "")))
    except (LookupError, UnicodeError, ValueError, HeaderParseError):
        texto = str(valor or "")
    return " ".join(texto.replace("\x00", "").split())


def _decodificar(parte) -> str:
    """O texto de uma parte do e-mail. Charset que não existe (spam, programa antigo) dava LookupError e parava a
    leitura: lê como UTF-8 (o que não der vira �). O caractere nulo sai daqui, do assunto, do remetente e do Message-ID:
    o PostgreSQL recusa gravar com ele, e a resposta não entrava e voltava a cada leitura, com a IA, por 3 dias
    (25/12/2026)."""
    dados = parte.get_payload(decode=True) or b""
    try:
        texto = dados.decode(parte.get_content_charset() or "utf-8", "replace")
    except LookupError:
        texto = dados.decode("utf-8", "replace")
    return texto.replace("\x00", "")


def _texto(msg) -> str:
    if msg.is_multipart():
        for parte in msg.walk():
            if parte.get_content_type() == "text/plain" and "attachment" not in str(parte.get("Content-Disposition")):
                return _decodificar(parte)
        for parte in msg.walk():
            if parte.get_content_type() == "text/html":
                html = _decodificar(parte)
                return re.sub(r"<[^>]+>", " ", html)
        return ""
    return _decodificar(msg)


def sem_citacao(texto: str) -> str:
    """Corta o histórico citado ("Em ... escreveu:", linhas com ">") e deixa só a resposta nova."""
    linhas = []
    for linha in texto.splitlines():
        if re.match(r"^\s*>", linha) or re.match(r"^\s*(Em .+escreveu|On .+wrote|-----Original|De:\s)", linha):
            break
        # Gmail quebra "Em dom., 25 de out. de 2026 às 17:42, Fulano <\nemail> escreveu:" em duas linhas
        if re.match(r"^\s*(Em|On) .{0,80}\d{1,2}:\d{2}", linha):
            break
        linhas.append(linha)
    resposta = "\n".join(linhas).strip()
    # assinatura padrão sozinha no fim ("Atenciosamente,") não ajuda a entender a resposta
    return re.sub(r"\n+\s*(Atenciosamente|Att|Abraços|Obrigad[oa])[,.!]?\s*$", "", resposta, flags=re.I).strip()


DIAS_DE_LEITURA = 3
_MESES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
FUSO_BRASILIA = timezone(timedelta(hours=-3))


def _data_imap(d: datetime) -> str:
    return f"{d.day:02d}-{_MESES[d.month - 1]}-{d.year}"  # o IMAP só aceita o mês em inglês


def _ids(valor: str) -> list[str]:
    return re.findall(r"<[^<>\s]+>", valor or "")


def id_da_mensagem(cab) -> str:
    """Message-ID (até 120 letras, o tamanho do campo). Sem ele: uma marca feita do remetente, data e assunto."""
    ids = _ids(cab.get("Message-ID", ""))
    if ids:
        return ids[0].replace("\x00", "")[:120]
    base = f"{cab.get('From', '')}|{cab.get('Date', '')}|{cab.get('Subject', '')}"
    return "sem-id:" + hashlib.sha1(base.encode("utf-8", "replace")).hexdigest()[:24]


def _quando(cab) -> datetime | None:
    try:
        d = parsedate_to_datetime(cab.get("Date", ""))
    except (TypeError, ValueError, IndexError):
        return None
    if d.tzinfo is None:
        return d
    return d.astimezone(FUSO_BRASILIA).replace(tzinfo=None)


def _acesso(conta) -> tuple[str, int, str, str]:
    """(servidor, porta, login, senha) da caixa: None = a principal (Configurações > E-mail)."""
    if conta is None or conta.principal:
        return config.IMAP_HOST, config.IMAP_PORTA, config.IMAP_USUARIO, config.IMAP_SENHA
    from .. import contas_email

    c = contas_email.credenciais(conta)
    return c.imap_host, c.imap_porta, c.login, c.senha


def _servidor_recusado(conta, servidor: str) -> bool:
    """Conta de uma pessoa cujo servidor de leitura não leva só a endereços da internet (app/rede.py): o sistema não
    conecta, senão a tela E-mail serviria para descobrir os serviços de dentro do servidor. A principal é a de
    Configurações > E-mail, que só o Admin Master muda."""
    if conta is None or conta.principal:
        return False
    from .. import contas_email

    return not contas_email.servidor_da_internet(servidor)


def ler_respostas(emails_de_leads: set[str], enviados: set[str] | None = None, ja_processados: set[str] | None = None,
                  desde: datetime | None = None, maximo: int = 30, conta=None) -> list[dict]:
    """[{"de", "assunto", "texto", "message_id", "responde_a"}] dos e-mails recentes de leads (ou que respondem a um
    e-mail enviado pelo sistema) ainda não processados. Não marca nada como lido: a caixa fica como a equipe deixou.
    enviados: Message-IDs dos e-mails que o sistema mandou; ja_processados: Message-IDs já tratados;
    desde: ignora e-mails mais antigos (a 1ª leitura não reprocessa respostas já tratadas).
    Devoluções ("Endereço não encontrado", "Undeliverable") ficam de fora: não são resposta do lead."""
    from .. import arquivo_env, email_validacao

    arquivo_env.carregar_do_banco(forcar=True)  # na nuvem: a senha salva há pouco já vale aqui
    servidor, porta, login, senha = _acesso(conta)
    if not (servidor and login and senha):
        return []
    if _servidor_recusado(conta, servidor):
        log.warning("Leitura IMAP não feita (%s): o servidor %s não foi encontrado na internet", login, servidor)
        return []
    enviados, ja_processados = enviados or set(), ja_processados or set()
    inicio = datetime.now(FUSO_BRASILIA).replace(tzinfo=None) - timedelta(days=DIAS_DE_LEITURA)
    if desde and desde > inicio:
        inicio = desde
    achados = []
    try:
        with imaplib.IMAP4_SSL(servidor, porta, timeout=30) as caixa:
            caixa.login(login, senha)
            caixa.select("INBOX", readonly=True)  # só leitura: nada fica marcado como lido
            _, dados = caixa.search(None, "SINCE", _data_imap(inicio))
            for num in dados[0].split()[-300:]:
                try:
                    _, cab_bruto = caixa.fetch(num, "(BODY.PEEK[HEADER.FIELDS (FROM DATE SUBJECT MESSAGE-ID "
                                                    "IN-REPLY-TO REFERENCES CONTENT-TYPE)])")
                    cab = email.message_from_bytes(cab_bruto[0][1])
                    message_id = id_da_mensagem(cab)
                    if message_id in ja_processados:
                        continue
                    de = str(cab.get("From", ""))  # nome com acento sem codificar vem como Header: vira texto
                    if email_validacao.parece_devolucao(de, _assunto(cab.get("Subject", "")),
                                                        cab.get("Content-Type", "")):
                        continue  # "Endereço não encontrado" NÃO é resposta do lead (é tratada em ler_devolucoes)
                    quando = _quando(cab)
                    if quando and quando < inicio:
                        continue
                    remetente = email.utils.parseaddr(de)[1].replace("\x00", "").lower()
                    responde_a = [i[:120] for i in _ids(cab.get("In-Reply-To", "")) + _ids(cab.get("References", ""))]
                    if remetente not in emails_de_leads and not any(i in enviados for i in responde_a):
                        continue  # não é de lead nem responde a um e-mail nosso
                    _, conteudo = caixa.fetch(num, "(BODY.PEEK[])")
                    msg = email.message_from_bytes(conteudo[0][1])
                    achados.append({"de": remetente, "assunto": _assunto(msg.get("Subject", "")),
                                    "texto": sem_citacao(_texto(msg))[:4000], "message_id": message_id,
                                    "responde_a": responde_a})
                    if len(achados) >= maximo:
                        break
                except (imaplib.IMAP4.error, OSError):
                    raise  # a conexão com a caixa caiu: para a leitura dela (abaixo)
                except Exception:  # noqa: BLE001 — e-mail com problema (até um spam) não para a leitura dos outros
                    log.exception("Leitura IMAP (%s): o e-mail %s ficou de fora", login, num)
    except (imaplib.IMAP4.error, OSError) as erro:
        log.warning("Leitura IMAP falhou (%s): %s", login, erro)
    return achados


def ler_devolucoes(desde: datetime, maximo: int = 200, conta=None) -> list[dict]:
    """Mensagens de devolução ("Endereço não encontrado", "Undeliverable"...) desde a data. Não marca nada como lido.
    [{"message_id", "destinatarios", "permanente", "motivo", "ids_originais"}] — ver app/email_validacao.py."""
    from .. import arquivo_env, email_validacao

    arquivo_env.carregar_do_banco(forcar=True)
    servidor, porta, login, senha = _acesso(conta)
    if not (servidor and login and senha):
        return []
    if _servidor_recusado(conta, servidor):
        log.warning("Leitura das devoluções não feita (%s): o servidor %s não foi encontrado na internet", login,
                    servidor)
        return []
    achados = []
    try:
        with imaplib.IMAP4_SSL(servidor, porta, timeout=30) as caixa:
            caixa.login(login, senha)
            caixa.select("INBOX", readonly=True)
            _, dados = caixa.search(None, "SINCE", _data_imap(desde))
            for num in dados[0].split()[-1500:]:
                try:
                    _, cab_bruto = caixa.fetch(
                        num, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID CONTENT-TYPE DATE)])")
                    cab = email.message_from_bytes(cab_bruto[0][1])
                    assunto = _assunto(cab.get("Subject", ""))
                    de = str(cab.get("From", ""))  # nome com acento sem codificar vem como Header: vira texto
                    if not email_validacao.parece_devolucao(de, assunto, cab.get("Content-Type", "")):
                        continue
                    _, conteudo = caixa.fetch(num, "(BODY.PEEK[])")
                    analise = email_validacao.analisar_devolucao(email.message_from_bytes(conteudo[0][1]))
                    analise["message_id"] = id_da_mensagem(cab)
                    achados.append(analise)
                    if len(achados) >= maximo:
                        break
                except (imaplib.IMAP4.error, OSError):
                    raise  # a conexão com a caixa caiu: para a leitura dela (abaixo)
                except Exception:  # noqa: BLE001 — e-mail com problema (até um spam) não para a leitura dos outros
                    log.exception("Leitura das devoluções (%s): o e-mail %s ficou de fora", login, num)
    except (imaplib.IMAP4.error, OSError) as erro:
        log.warning("Leitura das devoluções falhou (%s): %s", login, erro)
    return achados


def testar(conta=None) -> str:
    """Entra na caixa e conta os e-mails não lidos. Devolve um texto para a tela (ou lança ErroImap).
    conta: ContaEmail (None = a principal)."""
    from .. import arquivo_env

    arquivo_env.carregar_do_banco(forcar=True)  # na nuvem: a senha salva há pouco já vale aqui
    servidor, porta, login, senha = _acesso(conta)
    if not (servidor and login and senha):
        raise ErroImap("A leitura das respostas não está configurada.")
    if _servidor_recusado(conta, servidor):
        raise ErroImap(f"O servidor de leitura {servidor} não foi encontrado na internet. Confira o servidor (IMAP) "
                       "que o seu provedor informa (endereços da rede interna não são aceitos).")
    try:
        with imaplib.IMAP4_SSL(servidor, porta, timeout=30) as caixa:
            caixa.login(login, senha)
            caixa.select("INBOX", readonly=True)
            _, dados = caixa.search(None, "UNSEEN")
            return f"Leitura funcionando: a caixa {login} tem {len(dados[0].split())} e-mails não lidos."
    except imaplib.IMAP4.error:
        raise ErroImap("O servidor recusou o login de leitura. No Google, use a mesma SENHA DE APP do envio e "
                       "confira se o IMAP está ativado no Gmail (Configurações > Encaminhamento e POP/IMAP).") from None
    except OSError as erro:
        # o detalhe (recusado, tempo esgotado, erro de TLS) fica só no registro do servidor: na tela ele mostraria o
        # que está aberto em cada porta
        log.warning("Teste da leitura IMAP falhou (%s, %s:%s): %s", login, servidor, porta, erro)
        raise ErroImap(f"Não consegui conectar ao servidor de leitura {servidor} (porta {porta}). Confira com o seu "
                       "provedor o servidor (IMAP) e se ele aceita IMAP com SSL na porta 993.") from None


class ErroImap(Exception):
    pass
