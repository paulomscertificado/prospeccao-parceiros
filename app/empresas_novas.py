"""Empresas novas: campanha diária de VENDA de certificado digital para empresas que acabaram de abrir.

Todo dia (a partir do horário configurado), o sistema:
1. pergunta à API da CNPJá (paga, chave CNPJA_API_KEY) quais empresas ATIVAS foram abertas desde a última busca
   nos estados escolhidos (filtro por data de abertura: founded.gte / founded.lte), as de maior capital social
   primeiro (faixas_de_capital; pedido da Maria em 23/11/2026);
2. cadastra essas empresas como leads (origem "Empresas novas (CNPJá)"), sem duplicar quem já existe;
3. monta a campanha do dia ("Empresas novas 05/11 – PE"), com 3 toques de venda (D1, D3, D7), e deixa
   esperando APROVAÇÃO, como as outras campanhas.

Depois de aprovada, vale tudo o que já existe nas campanhas: e-mail sai sozinho pela fila (horário e limites),
WhatsApp sai sozinho pela fila (campanhas.campanhas_que_saem_sozinhas), respostas viram Oportunidades, opt-out, e-mails
inexistentes saem da campanha e as empresas ficam reservadas para o dono da campanha por 60 dias.

Diferença das campanhas de parceria: aqui a mensagem é de VENDA e pode ter preço (as regras da IA SDR de "nunca
falar valor" valem para parceiros, não para esta oferta). A IA não responde sozinha estes leads: quem conversa é
o time.

Cada marca tem a sua configuração (busca diária, horário, estados, dono, canais, arte e textos), como na Renovação
(banco.CHAVES_SO_DA_AR, 23/12/2026): quem chama diz qual é a marca com usar_config_da_ar (a tela, a rodada diária), e a
busca e a campanha são dela. A conta da CNPJá (chave, créditos e lista de exclusão) é uma só, de todas.
"""

import json
import logging
import re
from datetime import date, datetime, timedelta

import httpx
from sqlalchemy import select

from . import config, util, versoes
from .banco import _ar_da_config, agora, gravar_config, ler_config, sessao, usar_config_da_ar
from .modelos import Campanha, Lead, Usuario

log = logging.getLogger(__name__)

ORIGEM = "Empresas novas (CNPJá)"
TIPO_CAMPANHA = "empresas_novas"
URL_API = "https://api.cnpja.com"
POR_PAGINA = 1000
MAXIMO_PAGINAS = 5  # 5 mil empresas por busca, no máximo (proteção dos créditos)
TENTATIVAS_POR_DIA = 3  # busca diária que dá erro: tenta de novo no máximo 3 vezes no dia (proteção dos créditos)

ANGULOS = {
    "venda_boas_vindas": "Boas-vindas à empresa nova + oferta do e-CNPJ",
    "venda_lembrete": "Lembrete",
    "venda_ultimo": "Último contato (encerramento educado)",
}
PRIMEIRO = "venda_boas_vindas"  # o 1º contato: o toque que pode ter duas versões (app/versoes.py)
CADENCIA_NOME = "Venda – Empresas novas (D1, D3, D7)"
CADENCIA_PASSOS = [(1, "venda_boas_vindas", "Boas-vindas e oferta do certificado"),
                   (3, "venda_lembrete", "Lembrete"),
                   (7, "venda_ultimo", "Último contato")]

PADRAO = {
    "novas_ativo": "0",
    "novas_ufs": "PE",
    "novas_hora": "07:30",
    "novas_maximo_dia": "60",          # empresas por campanha diária (os limites de envio continuam valendo)
    "novas_sem_individual": "0",       # 1 = deixa de fora empresário individual (inclui os MEIs)
    "novas_canais": "whatsapp,email",
    "novas_dono_id": "",
    "novas_ultima_data": "",           # última data de abertura já buscada (AAAA-MM-DD)
    "novas_ultima_busca": "",          # dia em que a busca automática rodou (AAAA-MM-DD)
    "novas_ultimo_resultado": "",
    "novas_excluir_listas": "1",       # 1 = deixa de fora quem já está em alguma lista importada (bases_importadas)
    "novas_visual_id": "",             # visual das campanhas diárias (app/visual.py); vazio = só texto
    "novas_visual_canais": "email",
    "novas_visual_toques": "seguintes",
    "novas_email_html": "1",           # botão "E-mail em HTML com a marca" (só aparece com o módulo liberado)
    "novas_teste_ab": "0",             # 1 = metade das empresas recebe a versão B do 1º contato (app/versoes.py)
    "novas_mensagem_b": "",            # a versão B: {"assunto", "whatsapp", "email"}, também com o teste desligado
}
LIMITE_TESTE = 10  # consulta de teste: 10 empresas = 1 crédito
# "Buscar agora": quantas empresas pedir à CNPJá, escolhido na tela (pedido da Maria em 12/11/2026). A campanha leva
# todas as que vierem e puderem entrar (nada pago fica sem uso). Cada 10 empresas = 1 crédito.
QUANTIDADES_BUSCA = (10, 20, 30, 40, 50, 100)
ATRASO_DIAS = 2    # a busca diária pega as empresas abertas até 2 dias atrás (a Receita publica com atraso)
# Capital social (pedido da Maria em 23/11/2026: "sempre dar preferência às empresas que tenham o maior capital
# social"). A CNPJá não ordena a pesquisa, mas filtra pelo capital (company.equity.gte/lte): a busca pede primeiro as
# empresas da faixa mais alta e desce de faixa até completar a quantidade; a lista e a campanha ficam do maior capital
# para o menor. Cada pedido paga só o que devolve (1 crédito a cada 10 empresas).
FAIXAS_DE_CAPITAL = (1_000_000, 500_000, 200_000, 100_000, 50_000, 20_000, 10_000, 5_000, 1_000, 0)

MENSAGENS_PADRAO = {
    "venda_boas_vindas": {
        "assunto": "Certificado digital para a {empresa}",
        "whatsapp": ("Olá! Tudo bem? Vi que a {empresa} acabou de abrir. Parabéns pela nova empresa!\n\n"
                     "Sou {vendedor}, da {minha_empresa}. "
                     "Para emitir nota fiscal eletrônica, acessar o e-CAC e cumprir as obrigações da empresa, "
                     "normalmente é preciso o certificado digital e-CNPJ.\n\n"
                     "Posso te ajudar a emitir o seu?\n\n(Se não quiser receber mensagens, é só responder SAIR.)"),
        "email": ("Olá! Tudo bem?\n\nVi que a {empresa} acabou de abrir. Parabéns pela nova empresa!\n\n"
                  "Sou {vendedor}, da {minha_empresa}. Para "
                  "emitir nota fiscal eletrônica, acessar o e-CAC e cumprir as obrigações da empresa, normalmente é "
                  "preciso o certificado digital e-CNPJ.\n\n"
                  "Posso te ajudar a emitir o seu? É só responder este e-mail."),
    },
    "venda_lembrete": {
        "assunto": "Certificado digital da {empresa}",
        "whatsapp": ("Olá! Passando para lembrar: se a {empresa} precisar do certificado digital e-CNPJ para emitir "
                     "nota fiscal ou acessar o e-CAC, posso te ajudar. Quer que eu te explique como funciona?"),
        "email": ("Olá!\n\nPassando para lembrar: se a {empresa} precisar do certificado digital e-CNPJ para "
                  "emitir nota fiscal ou acessar o e-CAC, posso te ajudar.\n\nQuer que eu te explique como "
                  "funciona? É só responder."),
    },
    "venda_ultimo": {
        "assunto": "Encerrando meu contato — {minha_empresa}",
        "whatsapp": ("Olá! Este é meu último contato sobre o certificado digital da {empresa}. Se precisar, é só "
                     "responder aqui que eu te atendo. Sucesso com a nova empresa!"),
        "email": ("Olá!\n\nEste é meu último contato sobre o certificado digital da {empresa}. Se em algum momento "
                  "precisar, é só responder este e-mail que eu te atendo.\n\nSucesso com a nova empresa!"),
    },
}

NATUREZA_EMPRESARIO_INDIVIDUAL = 2135  # inclui os MEIs


class ErroCnpja(Exception):
    """Erro da API da CNPJá com texto pronto para a tela."""


# ---------------------------------------------------------------- Configurações

def cfg(db, chave: str) -> str:
    valor = ler_config(db, chave)
    return valor if valor != "" else PADRAO.get(chave, "")


def mensagens(db) -> dict:
    """Os textos de venda dos 3 toques, os da marca que vale nesta sessão (22/12/2026: cada marca tem os seus). A que
    ainda não salvou os dela usa os da plataforma, de antes da separação; o que faltar vem dos iniciais."""
    try:
        salvas = json.loads(ler_config(db, "novas_mensagens") or "{}")
    except ValueError:
        salvas = {}
    return {a: {**MENSAGENS_PADRAO[a], **(salvas.get(a) or {})} for a in MENSAGENS_PADRAO}


def versao_b(db) -> dict:
    """A segunda versão do 1º contato, escrita na tela pela marca que vale nesta sessão (campos vazios: ninguém escreveu).
    A de uma marca nunca vale para outra."""
    try:
        salva = json.loads(cfg(db, "novas_mensagem_b") or "{}")
    except ValueError:
        salva = {}
    return {campo: str(salva.get(campo) or "") for campo in MENSAGENS_PADRAO[PRIMEIRO]}


def versoes_de_hoje(db, canais: str = "") -> str:
    """O 1º contato como está na tela agora, para a campanha guardar (Campanha.versoes): a versão A e, com o teste A/B
    ligado, a B. `canais` = os da campanha (vazio: os da configuração)."""
    a, b = mensagens(db)[PRIMEIRO], versao_b(db)
    ligado = cfg(db, "novas_teste_ab") == "1" and all(b.values())
    return versoes.guardar(PRIMEIRO, a, versoes.que_sai(a, b, (canais or cfg(db, "novas_canais")).split(","))
                           if ligado else None)


def chave_api() -> str:
    from . import arquivo_env

    arquivo_env.carregar_do_banco()
    return config.CNPJA_API_KEY


def dono(db) -> Usuario | None:
    """Quem assina as campanhas diárias da marca desta configuração: só uma pessoa dela."""
    from . import conexoes

    uid = util.para_int(cfg(db, "novas_dono_id"))
    pessoa = db.get(Usuario, uid) if uid else None
    return None if pessoa is None or conexoes.marca_de_fora(db, pessoa, _ar_da_config(db)) else pessoa


def arte(db):
    """O visual das campanhas diárias da marca desta configuração: só um dela, ativo e liberado para esta área."""
    from .modelos import VisualCampanha

    vid, ar = util.para_int(cfg(db, "novas_visual_id")), _ar_da_config(db)
    visual = db.get(VisualCampanha, vid) if vid else None
    if visual is None or not visual.ativo or "empresas_novas" not in (visual.usar_em or "").split(","):
        return None
    return visual if ar is None or visual.tenant_id in (None, ar) else None


def marca_da_busca(db, quem: Usuario | None) -> int | None:
    """A marca da busca, e da campanha que sai dela: a da configuração em uso (a da tela ou a da rodada diária); sem
    nenhuma, a de quem assina."""
    from . import cadencias

    return _ar_da_config(db) or cadencias.marca_da_campanha(db, dono(db) or quem)


# ---------------------------------------------------------------- API da CNPJá

def _pedir(caminho: str, params: dict | None = None, metodo: str = "GET", corpo: dict | None = None) -> dict:
    chave = chave_api()
    if not chave:
        raise ErroCnpja("a chave da API da CNPJá ainda não foi colocada (Configurações > Integrações)")
    try:
        if metodo == "GET":
            r = httpx.get(URL_API + caminho, params=params, headers={"Authorization": chave}, timeout=60)
        else:
            r = httpx.request(metodo, URL_API + caminho, params=params, json=corpo, headers={"Authorization": chave},
                              timeout=60)
    except httpx.HTTPError as erro:
        raise ErroCnpja(f"a CNPJá não respondeu ({erro}). Tento de novo mais tarde") from None
    if r.status_code == 401:
        raise ErroCnpja("a chave da API da CNPJá está errada. Copie de novo em cnpja.com > Chave de API")
    if r.status_code == 429:
        corpo = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if "credit" in str(corpo.get("message", "")):
            raise ErroCnpja("acabaram os créditos da CNPJá. Compre mais créditos ou espere o próximo mês")
        raise ErroCnpja("muitas consultas por minuto na CNPJá. Tento de novo mais tarde")
    if r.status_code >= 400:
        raise ErroCnpja(f"a CNPJá respondeu erro {r.status_code}: {r.text[:200]}")
    return r.json()


def saldo() -> dict:
    """Créditos da conta (não gasta crédito)."""
    return _pedir("/credit")


def faixas_de_capital() -> list[dict]:
    """Os filtros de capital social da busca (FAIXAS_DE_CAPITAL), da faixa mais alta para a mais baixa, sem
    sobreposição: R$ 1 milhão ou mais, de R$ 500 mil a R$ 999.999,99 e assim por diante; a última vai até R$ 999,99
    (com as de capital zero)."""
    faixas, teto = [], None
    for piso in FAIXAS_DE_CAPITAL:
        faixa = {"company.equity.gte": piso} if piso else {}
        if teto is not None:
            faixa["company.equity.lte"] = round(teto - 0.01, 2)
        faixas.append(faixa)
        teto = piso
    return faixas


def buscar_abertas(desde: date, ate: date, ufs: list[str], limite: int | None = None, lista_exclusao: str = "",
                   por_capital: bool = False, custo: dict | None = None) -> list[dict]:
    """Estabelecimentos ATIVOS abertos entre as datas nos estados, de QUALQUER atividade (a venda do e-CNPJ serve
    para toda empresa nova). Custa 1 crédito a cada 10 empresas. limite: no máximo essa quantidade (teste: 10).
    lista_exclusao: código da lista de CNPJs na CNPJá (taxId.nin) com quem já veio antes: a CNPJá nem devolve (nem
    cobra) essas empresas de novo. por_capital (com limite): as de maior capital social primeiro, faixa por faixa
    (faixas_de_capital), até completar o limite. custo: recebe "pedidos" e "creditos" (1 a cada 10 empresas de cada
    pedido)."""
    filtros = {"founded.gte": desde.isoformat(), "founded.lte": ate.isoformat(),
               "address.state.in": ",".join(ufs), "status.id.in": "2"}
    if lista_exclusao:
        filtros["taxId.nin"] = lista_exclusao
    faixas = faixas_de_capital() if por_capital and limite else [{}]
    registros: list[dict] = []
    for faixa in faixas:
        if limite and len(registros) >= limite:
            break
        faltam = limite - len(registros) if limite else 0
        params = {**filtros, **faixa, "limit": min(POR_PAGINA, faltam) if faltam else POR_PAGINA}
        for _ in range(MAXIMO_PAGINAS):
            try:
                pagina = _pedir("/office", params)
            except ErroCnpja as erro:
                if faixa and not registros and "erro 400" in str(erro):
                    # a CNPJá recusou a pesquisa com o filtro de capital: busca do jeito de antes, sem as faixas (a
                    # lista e a campanha continuam do maior capital para o menor, com o que vier)
                    log.warning("CNPJá recusou a busca por faixas de capital social (%s): busca sem as faixas", erro)
                    return buscar_abertas(desde, ate, ufs, limite, filtros.get("taxId.nin", ""), custo=custo)
                if "taxId.nin" in params and ("erro 400" in str(erro) or "erro 404" in str(erro)):
                    log.warning("Lista de exclusão da CNPJá recusada (%s): busca sem ela", erro)
                    params.pop("taxId.nin")  # lista apagada na CNPJá: busca sem ela (a exclusão daqui continua valendo)
                    filtros.pop("taxId.nin", None)  # nem nas faixas seguintes
                    _esquecer_lista_exclusao()
                    continue
                if registros:
                    # o que veio antes já foi pago: fica com isso (e é guardado) em vez de perder tudo e pagar de novo
                    # na próxima tentativa
                    log.warning("CNPJá falhou no meio da busca (%s): seguindo com %s empresas", erro, len(registros))
                    return registros[:limite] if limite else registros
                raise
            recebidos = pagina.get("records") or []
            if custo is not None:
                custo["pedidos"] = custo.get("pedidos", 0) + 1
                custo["creditos"] = custo.get("creditos", 0) + -(-len(recebidos) // 10)
            registros += recebidos
            proximo = pagina.get("next")
            if not proximo or (limite and len(registros) >= limite):
                break
            params = {"token": proximo}
    return registros[:limite] if limite else registros


LISTA_EXCLUSAO_TITULO = "Prospeccao MS - ja buscadas"


def _esquecer_lista_exclusao() -> None:
    with sessao() as db:
        gravar_config(db, "novas_lista_exclusao", "")


def lista_exclusao(db) -> str:
    """Código (na CNPJá) da lista com TODOS os CNPJs que já vieram nas buscas daqui. Vai em cada pesquisa
    (taxId.nin): buscar de novo o mesmo dia não gasta crédito com quem já veio. Vazio = ainda não existe."""
    if not config.LISTA_EXCLUSAO_CNPJA:
        return ""
    return ler_config(db, "novas_lista_exclusao")


def atualizar_lista_exclusao(db) -> str:
    """Manda para a CNPJá a lista de todos os CNPJs já buscados, os de todas as marcas: a conta é uma só (cria a lista na
    1ª vez). Criar e atualizar lista com CNPJs não gasta crédito. Falha aqui não pode parar a busca: devolve o código que
    tinha e segue."""
    from .modelos import EmpresaCnpja

    if not config.LISTA_EXCLUSAO_CNPJA:
        return ""
    cnpjs = sorted({c for (c,) in db.execute(select(EmpresaCnpja.cnpj).where(EmpresaCnpja.cnpj != "")
                                             .execution_options(sem_filtro_de_ar=True)) if len(c) == 14})
    atual = ler_config(db, "novas_lista_exclusao")
    if not cnpjs:
        return atual
    try:
        if atual:
            try:
                _pedir(f"/list/{atual}", metodo="PATCH", corpo={"items": cnpjs})
                return atual
            except ErroCnpja as erro:
                if "erro 404" not in str(erro) and "erro 400" not in str(erro):
                    raise
        criada = _pedir("/list", metodo="POST", corpo={
            "title": LISTA_EXCLUSAO_TITULO, "items": cnpjs,
            "description": "Empresas que o sistema de Prospecção da MS já buscou (não buscar de novo)."})
        gravar_config(db, "novas_lista_exclusao", criada.get("id", ""))
        return criada.get("id", "")
    except ErroCnpja as erro:
        log.warning("Não consegui atualizar a lista de exclusão na CNPJá: %s", erro)
        return atual


def reaproveitaveis(db, desde: date, ate: date, ufs: list[str], ar: int | None) -> list[dict]:
    """Empresas abertas no período que já vieram (e foram pagas) numa busca da marca `ar` que NÃO virou campanha, ex.: um
    teste. Como a lista de exclusão faz a CNPJá não devolver de novo, elas entram na busca nova a partir do que está
    guardado. As buscas das outras marcas são delas."""
    from .modelos import BuscaCnpja, EmpresaCnpja

    com_campanha = {c for (c,) in db.execute(select(EmpresaCnpja.cnpj).join(BuscaCnpja, BuscaCnpja.id == EmpresaCnpja.busca_id)
                                             .where(BuscaCnpja.campanha_id.is_not(None), BuscaCnpja.tenant_id == ar))}
    vistas, linhas = set(), []
    for e in db.execute(select(EmpresaCnpja).join(BuscaCnpja, BuscaCnpja.id == EmpresaCnpja.busca_id).where(
            BuscaCnpja.campanha_id.is_(None), BuscaCnpja.tenant_id == ar, EmpresaCnpja.motivo_fora == "",
            EmpresaCnpja.aberta_em >= desde, EmpresaCnpja.aberta_em <= ate, EmpresaCnpja.uf.in_(ufs))
            .order_by(EmpresaCnpja.id)).scalars():
        if e.cnpj in com_campanha or e.cnpj in vistas:
            continue
        vistas.add(e.cnpj)
        linhas.append({c: getattr(e, c) for c in (
            "cnpj", "razao_social", "nome_fantasia", "cnae", "cnae_texto", "uf", "cidade", "endereco", "aberta_em",
            "situacao", "porte", "natureza", "natureza_id", "capital", "telefones_fixos", "celulares", "emails")})
    return linhas


def telefones(registro: dict) -> tuple[list[str], list[str]]:
    """(fixos, celulares) com DDD. A CNPJá diz o tipo (LANDLINE / MOBILE); sem tipo, o celular é deduzido."""
    fixos, celulares = [], []
    for t in registro.get("phones") or []:
        area, numero = util.so_digitos(t.get("area", "")), util.so_digitos(t.get("number", ""))
        if not area or not numero:
            continue
        movel = celular(area, numero)
        if t.get("type") == "MOBILE" or (not t.get("type") and movel):
            alvo, valor = celulares, movel or area + numero
        else:
            alvo, valor = fixos, area + numero
        if valor not in alvo:
            alvo.append(valor)
    return fixos, celulares


def _capital(valor) -> float | None:
    """O capital social que a CNPJá informa (company.equity, em reais). None: não veio."""
    try:
        return round(float(valor), 2) if valor not in (None, "") else None
    except (TypeError, ValueError):
        return None


def dados_da_empresa(registro: dict) -> dict:
    """Registro da CNPJá → linha da lista de empresas encontradas (EmpresaCnpja)."""
    empresa = registro.get("company") or {}
    endereco = registro.get("address") or {}
    atividade = registro.get("mainActivity") or {}
    natureza = empresa.get("nature") or {}
    fixos, celulares = telefones(registro)
    emails = []
    for e in registro.get("emails") or []:
        endereco_email = (e.get("address") or "").strip().lower()
        if util.email_valido(endereco_email) and endereco_email not in emails:
            emails.append(endereco_email)
    rua = " ".join(x for x in (endereco.get("street"), endereco.get("number"), endereco.get("details")) if x)
    try:
        aberta = datetime.strptime((registro.get("founded") or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        aberta = None
    return {
        "cnpj": util.normalizar_cnpj(registro.get("taxId", ""))[:14],
        "razao_social": (empresa.get("name") or "")[:200], "nome_fantasia": (registro.get("alias") or "")[:200],
        "cnae": str(atividade.get("id") or "").zfill(7)[:7] if atividade.get("id") else "",
        "cnae_texto": (atividade.get("text") or "")[:200],
        "uf": (endereco.get("state") or "")[:2], "cidade": (endereco.get("city") or "")[:120],
        "endereco": f"{rua} – {endereco.get('district', '')} – CEP {endereco.get('zip', '')}".strip(" –")[:250],
        "aberta_em": aberta, "situacao": ((registro.get("status") or {}).get("text") or "Ativa")[:40],
        "porte": ((empresa.get("size") or {}).get("text") or "")[:60], "natureza": (natureza.get("text") or "")[:120],
        "natureza_id": natureza.get("id"), "capital": _capital(empresa.get("equity")),
        "telefones_fixos": ",".join(fixos)[:120],
        "celulares": ",".join(celulares)[:120], "emails": ",".join(emails),
    }


def celular(area: str, numero: str) -> str:
    """WhatsApp provável: 11 dígitos com o 9. A Receita guarda muitos celulares sem o 9 (8 dígitos)."""
    area, numero = util.so_digitos(area), util.so_digitos(numero)
    if len(area) != 2:
        return ""
    if len(numero) == 9 and numero[0] == "9":
        return area + numero
    if len(numero) == 8 and numero[0] in "6789":
        return area + "9" + numero
    return ""


def para_lead(e) -> dict:
    """Empresa encontrada (EmpresaCnpja) → dados do lead. Telefone = fixo (ou o celular); WhatsApp = celular."""
    fixos = [t for t in (e.telefones_fixos or "").split(",") if t]
    celulares = [t for t in (e.celulares or "").split(",") if t]
    emails = [m for m in (e.emails or "").split(",") if m]
    obs = [f"Aberta em {e.aberta_em:%d/%m/%Y}." if e.aberta_em else "",
           f"Capital social: {util.moeda(e.capital)}." if e.capital else "",
           f"Atividade: {e.cnae_texto}." if e.cnae_texto else "", f"Natureza: {e.natureza}." if e.natureza else "",
           f"Outros telefones: {', '.join(util.formatar_telefone(t) for t in (fixos + celulares)[1:])}."
           if len(fixos + celulares) > 1 else "",
           f"Outros e-mails: {', '.join(emails[1:])}." if len(emails) > 1 else ""]
    return {
        "empresa": (e.razao_social or e.nome_fantasia)[:200], "cnpj": e.cnpj,
        "telefone": (fixos or celulares or [""])[0], "whatsapp": celulares[0] if celulares else "",
        "email": emails[0] if emails else "", "cidade": e.cidade, "estado": e.uf, "endereco": e.endereco,
        "porte": e.porte, "tipo_empresa": (e.natureza or "")[:80], "observacoes": " ".join(o for o in obs if o),
        "capital": e.capital or 0,  # só para a ordem da campanha (criar_campanha); o lead não tem esse campo
    }


def _data_br(texto: str | None) -> str:
    try:
        return datetime.strptime(texto[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return texto or ""


# ---------------------------------------------------------------- Campanha do dia

def garantir_cadencia(db):
    from .modelos import Cadencia, PassoCadencia

    cad = db.execute(select(Cadencia).where(Cadencia.nome == CADENCIA_NOME)).scalars().first()
    if cad is None:
        cad = Cadencia(nome=CADENCIA_NOME, descricao="Venda de certificado digital para empresas recém-abertas.")
        for dia, angulo, acao in CADENCIA_PASSOS:
            cad.passos.append(PassoCadencia(dia=dia, canal="auto", acao=acao, angulo=angulo))
        db.add(cad)
        db.flush()
    return cad


def textos_do_lead(db, lead: Lead, usuario: Usuario | None, primeiro: dict | None = None) -> dict:
    """Mensagens dos 3 toques para a empresa ({empresa}, {vendedor}, {cidade} trocados), em nome da marca do lead.
    `primeiro` = a versão do 1º contato que ela recebe."""
    from . import marca

    vendedor = util.primeiro_nome(usuario.nome) if usuario and usuario.perfil != "parceiro" else "a equipe"
    # campanha de uma marca que não é a da pessoa (o Admin Master dentro dela): vale a marca da campanha, sem a empresa
    # que a pessoa representa na Minha conta
    ar = getattr(lead, "tenant_id", None)
    quem = None if ar and ar != (getattr(usuario, "tenant_id", None) or marca.ar_padrao(db)) else usuario
    m = marca.da_pessoa(quem, ar)
    assinatura = marca.assinatura(quem, vendedor, ar)
    valores = {"empresa": util.nome_para_mensagem(lead.empresa), "vendedor": vendedor, "cidade": lead.cidade or "", "minha_empresa": m["nome"]}

    def trocar(texto: str) -> str:
        texto = marca.aplicar(texto or "", quem, ar, modelo=True)  # antes do nome do cliente (mensagens.do_modelo)
        texto = re.sub(r"\{(empresa|vendedor|cidade|minha_empresa)\}", lambda x: valores[x.group(1)], texto)
        return marca.aplicar(texto, quem, ar)

    escritas = mensagens(db)
    escritas[PRIMEIRO] |= primeiro or {}
    return {a: {"whatsapp": trocar(m["whatsapp"]), "email": trocar(m["email"]) + assinatura,
                "assunto": trocar(m["assunto"])[:200], "fonte": "empresas_novas"}
            for a, m in escritas.items()}


def registrar_busca(db, registros: list[dict], desde: date, ate: date, ufs: list[str], usuario: Usuario | None,
                    teste: bool = False, automatica: bool = False, reaproveitadas: list[dict] | None = None,
                    creditos: int | None = None):
    """Guarda a lista das empresas que a API devolveu (para o usuário conferir) e marca quem fica de fora da campanha:
    repetida, empresário individual/MEI (se configurado), já está numa lista importada (lista de exclusão) ou já é
    lead em atendimento/que pediu para sair. A busca é de uma marca (marca_da_busca), e as buscas e os leads que contam
    são os dela."""
    from .bases_importadas import BaseDados, EmpresaBase
    from .modelos import BuscaCnpja, EmpresaCnpja

    ar = marca_da_busca(db, usuario)
    busca = BuscaCnpja(tenant_id=ar, usuario_id=usuario.id if usuario else None, desde=desde, ate=ate,
                       ufs=",".join(ufs)[:120], teste=teste, automatica=automatica,
                       encontradas=len(registros),
                       creditos=creditos if creditos is not None else -(-len(registros) // 10))
    db.add(busca)
    db.flush()
    # reaproveitadas: já pagas numa busca que não virou campanha (ver reaproveitaveis): entram sem gastar crédito
    linhas = [dados_da_empresa(r) for r in registros] + list(reaproveitadas or [])
    # do maior capital social para o menor (pedido da Maria em 23/11/2026): a ordem da lista e da campanha
    linhas.sort(key=lambda linha: -(linha.get("capital") or 0))
    busca.encontradas = len(linhas)
    cnpjs = [l["cnpj"] for l in linhas if l["cnpj"]]
    em_listas: dict[str, str] = {}
    if cnpjs and cfg(db, "novas_excluir_listas") == "1":
        for i in range(0, len(cnpjs), 500):
            for cnpj, nome in db.execute(select(EmpresaBase.cnpj, BaseDados.nome)
                                         .join(BaseDados, BaseDados.id == EmpresaBase.base_id)
                                         .where(EmpresaBase.cnpj.in_(cnpjs[i:i + 500]))):
                em_listas.setdefault(cnpj, nome)
    # Empresa que já veio numa busca anterior que virou campanha (manual, diária ou teste aproveitado): não entra de
    # novo (senão a mesma empresa receberia a campanha duas vezes). Teste que não virou campanha não conta.
    ja_vieram: dict[str, date] = {}
    for i in range(0, len(cnpjs), 500):
        for cnpj, quando in db.execute(select(EmpresaCnpja.cnpj, BuscaCnpja.criado_em)
                                       .join(BuscaCnpja, BuscaCnpja.id == EmpresaCnpja.busca_id)
                                       .where(EmpresaCnpja.cnpj.in_(cnpjs[i:i + 500]), EmpresaCnpja.busca_id != busca.id,
                                              EmpresaCnpja.motivo_fora == "", BuscaCnpja.campanha_id.is_not(None),
                                              BuscaCnpja.tenant_id == ar)):
            ja_vieram.setdefault(cnpj, quando)
    leads = {}
    if cnpjs:
        for i in range(0, len(cnpjs), 500):
            for lead in db.execute(select(Lead).where(Lead.chave_cnpj.in_(cnpjs[i:i + 500]),
                                                      Lead.tenant_id == ar)).scalars():
                leads[lead.chave_cnpj] = lead
    sem_individual = cfg(db, "novas_sem_individual") == "1"
    vistos = set()
    for linha in linhas:
        motivo = ""
        lead = leads.get(linha["cnpj"])
        if not linha["cnpj"] or not (linha["razao_social"] or linha["nome_fantasia"]):
            motivo = "sem CNPJ ou sem nome"
        elif util.chave_texto(linha["situacao"]) != "ativa":
            # a busca já pede só ativas (status.id.in=2), mas a CNPJá às vezes devolve quem foi baixada no mesmo dia
            motivo = f"situação {linha['situacao']} na Receita (só entram empresas ativas)"
        elif linha["cnpj"] in vistos:
            motivo = "repetida na resposta da API"
        elif sem_individual and linha["natureza_id"] == NATUREZA_EMPRESARIO_INDIVIDUAL:
            motivo = "empresário individual / MEI (configurado para ficar de fora)"
        elif linha["cnpj"] in ja_vieram:
            motivo = f"já veio na busca de {ja_vieram[linha['cnpj']]:%d/%m/%Y %H:%M}"
        elif linha["cnpj"] in em_listas:
            motivo = f"já está na lista \"{em_listas[linha['cnpj']]}\""
        elif lead and (lead.opt_out or lead.perdido or lead.etapa >= 1 or lead.automacao_pausada):
            motivo = "já é lead em atendimento ou pediu para não receber mensagens"
        vistos.add(linha["cnpj"])
        db.add(EmpresaCnpja(busca_id=busca.id, motivo_fora=motivo, lead_id=lead.id if lead else None, **linha))
    db.flush()
    busca.fora = sum(1 for _ in db.execute(select(EmpresaCnpja.id).where(EmpresaCnpja.busca_id == busca.id,
                                                                         EmpresaCnpja.motivo_fora != "")))
    return busca


def incluir_emails(db, camp: Campanha) -> int:
    """Campanha de Empresas novas montada antes de 12/11/2026 (só WhatsApp para quem tem celular): cria o e-mail de
    cada toque de WhatsApp que ainda não saiu, para as empresas com e-mail válido, como a montagem faz agora
    (cadencias.aplicar com foco_whatsapp): texto de e-mail guardado no próprio toque, marcado para depois do WhatsApp
    (e a fila de e-mail ainda espera o WhatsApp da empresa sair). Toque que já teve e-mail (mesmo cancelado) não ganha
    outro. Devolve quantos e-mails criou."""
    from . import cadencias
    from .modelos import Tarefa

    if camp.tipo != TIPO_CAMPANHA or "email" not in (camp.canais or "").split(","):
        return 0
    ja_tem = {(lid, pid, ang) for lid, pid, ang in db.execute(
        select(Tarefa.lead_id, Tarefa.passo_id, Tarefa.angulo).where(Tarefa.campanha_id == camp.id,
                                                                     Tarefa.canal == "email"))}
    criados = 0
    for t in db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id, Tarefa.canal == "whatsapp",
                                             Tarefa.tipo == "prospeccao", Tarefa.status.in_(("rascunho", "pendente")))
                        .order_by(Tarefa.data, Tarefa.hora, Tarefa.id)).scalars().all():
        lead = t.lead
        if ((t.lead_id, t.passo_id, t.angulo) in ja_tem or not lead or not lead.email or lead.email_invalido
                or not (lead.whatsapp or "").strip() or not (t.mensagem_email or "").strip()):
            continue
        data, hora = cadencias.depois_de(db, t.data, t.hora or "09:00")
        db.add(Tarefa(tipo="prospeccao", lead_id=t.lead_id, passo_id=t.passo_id, campanha_id=t.campanha_id,
                      usuario_id=t.usuario_id, canal="email", data=data, hora=hora, acao="Contato por email",
                      assunto=t.assunto_email or "", mensagem=t.mensagem_email, mensagem_email=t.mensagem_email,
                      assunto_email=t.assunto_email or "", angulo=t.angulo, versao=t.versao, status=t.status,
                      com_visual=t.com_visual))
        t.mensagem_email = t.assunto_email = ""  # cada mensagem num canal só: o mesmo toque nunca sai duas vezes
        ja_tem.add((t.lead_id, t.passo_id, t.angulo))
        criados += 1
    return criados


def criar_campanha_da_busca(db, busca, usuario: Usuario, quantidade: int | None = None) -> Campanha | None:
    """Campanha de venda, da marca da busca, com as empresas dela que podem entrar (sem gastar crédito: usa a lista
    guardada). quantidade: no máximo quantas entram (a busca automática passa o máximo por dia); sem ela, entram todas as
    da lista que podem entrar (como promete o botão "Montar a campanha com estas empresas")."""
    from .modelos import EmpresaCnpja

    empresas = db.execute(select(EmpresaCnpja).where(EmpresaCnpja.busca_id == busca.id, EmpresaCnpja.motivo_fora == "")
                          .order_by(EmpresaCnpja.id)).scalars().all()
    periodo = f"{busca.desde:%d/%m}" if busca.desde == busca.ate else f"{busca.desde:%d/%m} a {busca.ate:%d/%m}"
    camp = criar_campanha(db, [para_lead(e) for e in empresas], usuario, f"{periodo} – {busca.ufs.replace(',', ', ')}",
                          quantidade=quantidade or len(empresas), ar=busca.tenant_id)
    if camp:
        busca.campanha_id = camp.id
        db.commit()
    return camp


def criar_campanha(db, dados: list[dict], usuario: Usuario, rotulo: str,
                   quantidade: int | None = None, ar: int | None = None) -> Campanha | None:
    """Cria a campanha do dia (status "gerando") com as empresas (dados de lead), no máximo `quantidade` (sem ela, o
    máximo por dia da configuração), na marca `ar` (sem ela, a da tela ou a de `usuario`); o trabalho em etapas cadastra
    os leads e monta as mensagens. Devolve None se não houver nada novo."""
    from . import trabalhos

    dados = [d for d in dados if d["empresa"] and d["cnpj"]]
    if not dados:
        return None
    # quem a campanha consegue alcançar (celular ou e-mail) primeiro e, entre essas, o maior capital social (pedido da
    # Maria em 23/11/2026: "sempre dar preferência às empresas que tenham o maior capital social"); no mesmo capital,
    # quem tem celular e e-mail
    dados.sort(key=lambda d: (not (d["whatsapp"] or d["email"]), -(d.get("capital") or 0), not d["whatsapp"],
                              not d["email"]))
    canais = cfg(db, "novas_canais")
    camp = Campanha(tenant_id=ar, nome=f"Empresas novas {rotulo}"[:160], tipo=TIPO_CAMPANHA,
                    objetivo="Vender certificado digital",
                    estado=",".join(_ufs(db))[:2], cidade="",
                    quantidade=quantidade or util.para_int(cfg(db, "novas_maximo_dia")) or 60,
                    canais=canais, status="gerando", usuario_id=usuario.id, inicio=date.today(),
                    cadencia_id=garantir_cadencia(db).id, pedido=f"Empresas abertas {rotulo} (API CNPJá)")
    escolhido = arte(db)
    if escolhido is not None:
        camp.visual_id = escolhido.id
        camp.visual_canais, camp.visual_toques = cfg(db, "novas_visual_canais"), cfg(db, "novas_visual_toques")
    camp.email_html = cfg(db, "novas_email_html") != "0"
    db.add(camp)
    db.commit()
    trabalhos.iniciar("campanha", camp.id, usuario.id, {"fase": "novas", "registros": dados})
    return camp


def etapa_importar(campanha_id: int, estado: dict, prazo: float) -> bool:
    """Fase "novas" da montagem: cadastra as empresas (em lotes) e escreve as mensagens. True = pronta para montar."""
    import time

    from . import cadencias, campanhas, reservas
    from .leads_servico import criar_lead

    registros = estado["registros"]
    estado.setdefault("feitos", 0)
    estado.setdefault("escolhidos", [])
    with sessao() as db:
        camp = db.get(Campanha, campanha_id)
        usuario = db.get(Usuario, camp.usuario_id)
        maximo = camp.quantidade or 60
        # em segundo plano a sessão vê todas as marcas: a empresa repetida e os textos são os da marca da campanha
        ar = cadencias.marca_da_campanha(db, usuario, camp)

    while estado["feitos"] < len(registros) and len(estado["escolhidos"]) < maximo:
        if time.monotonic() > prazo:
            return False
        lote = registros[estado["feitos"]:estado["feitos"] + 20]
        with sessao() as db:
            usuario = db.get(Usuario, usuario.id)
            for dados in lote:
                if len(estado["escolhidos"]) >= maximo:
                    break
                # Repetida só pelo CNPJ: muitas empresas novas usam o telefone/e-mail do contador, e o controle de
                # duplicados normal (que também olha telefone e e-mail) juntaria empresas diferentes num lead só.
                chave = util.normalizar_cnpj(dados["cnpj"])
                lead = db.execute(select(Lead).where(Lead.chave_cnpj == chave, Lead.tenant_id == ar)
                                  ).scalars().first() if chave else None
                motivo = "mesmo CNPJ" if lead else ""
                if lead is None:
                    lead, _ = criar_lead(db, dados, usuario, origem=ORIGEM, checar_duplicado=False, ar=ar)
                if not lead or lead.id in estado["escolhidos"]:
                    continue
                if motivo:  # já existia: só entra se ninguém trabalhou com ela e não está com outra pessoa
                    if lead.opt_out or lead.perdido or lead.etapa >= 1 or lead.automacao_pausada \
                            or reservas.de_outro(lead, usuario.id):
                        continue
                    for campo in ("whatsapp", "email", "telefone"):
                        if not getattr(lead, campo) and dados.get(campo):
                            setattr(lead, campo, dados[campo])
                estado["escolhidos"].append(lead.id)
            db.commit()
        estado["feitos"] += len(lote)
    with sessao() as db:
        camp = db.get(Campanha, campanha_id)
        usuario = db.get(Usuario, camp.usuario_id)
        usar_config_da_ar(db, ar)
        camp.versoes = versoes_de_hoje(db, camp.canais)  # daqui em diante valem estes textos, mesmo que a tela mude
        escritas, canais = versoes.ler(camp.versoes), [c for c in camp.canais.split(",") if c]
        estado["versoes"] = versoes.sortear(escritas, campanha_id, estado["escolhidos"], [
            i for i in estado["escolhidos"] if not campanhas.tem_canal(db.get(Lead, i), canais)])
        estado["textos"] = {str(i): textos_do_lead(db, db.get(Lead, i), usuario, escritas[estado["versoes"][i]])
                            for i in estado["escolhidos"]}
        estado["so_fixo"] = [i for i in estado["escolhidos"]
                             if not (db.get(Lead, i).whatsapp or db.get(Lead, i).email)]
    estado.pop("registros", None)  # não precisa mais guardar a lista inteira
    return True


def _ufs(db) -> list[str]:
    return [u.strip().upper() for u in re.split(r"[,; ]+", cfg(db, "novas_ufs")) if len(u.strip()) == 2] or ["PE"]


def buscar_e_criar(db, usuario: Usuario, desde: date, ate: date, automatica: bool = False,
                   quantidade: int | None = None) -> dict:
    """Busca na API, guarda a lista e cria a campanha. quantidade: quantas empresas o usuário escolheu no "Buscar
    agora" (QUANTIDADES_BUSCA); sem ela (busca automática), vale o máximo por dia. Devolve {"encontradas",
    "campanha_id", "busca_id", "fora"} (lança ErroCnpja)."""
    ufs = _ufs(db)
    if quantidade:
        # "Buscar agora": pede à CNPJá exatamente o que o usuário escolheu e a campanha leva todas as que vierem e
        # puderem entrar. Antes pedia o dobro do máximo por dia e a campanha só levava o máximo: em 11/11/2026 cada
        # busca pagou 20 empresas (máximo 10) e as outras 10 nunca foram contatadas.
        limite, na_campanha = min(POR_PAGINA * MAXIMO_PAGINAS, quantidade), None
    else:
        # Busca automática: pede o dobro do máximo da campanha diária (para sobrar depois das exclusões) e a campanha
        # leva o máximo.
        maximo = util.para_int(cfg(db, "novas_maximo_dia")) or 60
        limite, na_campanha = min(POR_PAGINA * MAXIMO_PAGINAS, maximo * 2), maximo
    # Lista de exclusão na CNPJá: quem já veio em qualquer busca anterior não volta (nem é cobrado) de novo. As já
    # pagas que ainda não entraram em campanha (ex.: de um teste) entram pelo que está guardado aqui (até o limite; as
    # que passarem ficam para a próxima busca).
    reaproveitadas = reaproveitaveis(db, desde, ate, ufs, marca_da_busca(db, usuario))[:limite]
    # as de maior capital social primeiro: a CNPJá devolve faixa por faixa, da mais alta para a mais baixa
    custo = {"pedidos": 0, "creditos": 0}
    registros = buscar_abertas(desde, ate, ufs, limite=max(1, limite - len(reaproveitadas)),
                               lista_exclusao=lista_exclusao(db), por_capital=True, custo=custo) \
        if len(reaproveitadas) < limite else []
    busca = registrar_busca(db, registros, desde, ate, ufs, usuario, automatica=automatica, reaproveitadas=reaproveitadas,
                            creditos=custo["creditos"])
    db.commit()
    atualizar_lista_exclusao(db)
    db.commit()
    camp = criar_campanha_da_busca(db, busca, usuario, quantidade=na_campanha)
    return {"encontradas": busca.encontradas, "campanha_id": camp.id if camp else None, "busca_id": busca.id,
            "fora": busca.fora, "pagas": len(registros)}


def dia_do_teste(db, hoje: date | None = None) -> date:
    """Cada teste olha UM dia de abertura diferente (o mais recente que ainda não foi testado, entre 1 e 10 dias
    atrás). Antes o teste pedia sempre "os últimos 7 dias" e a CNPJá devolvia as mesmas 10 empresas, na mesma ordem."""
    from .modelos import BuscaCnpja

    hoje = hoje or date.today()
    testados = {d for (d,) in db.execute(select(BuscaCnpja.desde).where(BuscaCnpja.teste.is_(True),
                                                                     BuscaCnpja.desde == BuscaCnpja.ate))}
    for atras in range(1, 11):
        dia = hoje - timedelta(days=atras)
        if dia not in testados:
            return dia
    return hoje - timedelta(days=1)


def testar(db, usuario: Usuario | None) -> dict:
    """Consulta de TESTE: no máximo 10 empresas (1 crédito) abertas num dia, com os filtros configurados.
    Só guarda a lista para conferência; a campanha sai depois, por um botão na lista (sem gastar crédito)."""
    dia = dia_do_teste(db)
    ufs = _ufs(db)
    registros = buscar_abertas(dia, dia, ufs, limite=LIMITE_TESTE, lista_exclusao=lista_exclusao(db))
    busca = registrar_busca(db, registros, dia, dia, ufs, usuario, teste=True)
    db.commit()
    atualizar_lista_exclusao(db)
    db.commit()
    return {"encontradas": len(registros), "busca_id": busca.id, "fora": busca.fora, "dia": dia}


def buscas_recentes(db, limite: int = 30):
    from .modelos import BuscaCnpja

    return db.execute(select(BuscaCnpja).order_by(BuscaCnpja.criado_em.desc()).limit(limite)).scalars().all()


def marcas_com_busca() -> list[tuple[int, str]]:
    """As marcas (id, nome) com a busca diária ligada, para o relógio rodar a de cada uma. Ficam de fora a suspensa e a
    que está com as campanhas desligadas no Painel master: ninguém de lá abre a tela para aprovar ou desligar."""
    from .autorizacao import modulos_ligados
    from .modelos import Tenant

    ligadas = []
    with sessao() as db:
        for ar, nome in db.execute(select(Tenant.id, Tenant.nome).where(Tenant.situacao != "suspensa")
                                   .order_by(Tenant.id)).all():
            usar_config_da_ar(db, ar)
            if cfg(db, "novas_ativo") == "1" and modulos_ligados(db)["campanhas"]:
                ligadas.append((ar, nome))
    return ligadas


def rodada_diaria(ar: int) -> str:
    """A busca do dia da marca `ar`, com a configuração dela, chamada pelo relógio (rotinas._empresas_novas): uma vez por
    dia, depois do horário configurado. Devolve o que aconteceu."""
    with sessao() as db:
        usar_config_da_ar(db, ar)
        if cfg(db, "novas_ativo") != "1" or not chave_api():
            return ""
        hoje = date.today()
        if cfg(db, "novas_ultima_busca") == hoje.isoformat() or agora().strftime("%H:%M") < cfg(db, "novas_hora"):
            return ""
        usuario = dono(db)
        if usuario is None:
            gravar_config(db, "novas_ultimo_resultado", "Escolha quem é o dono das campanhas diárias.")
            return ""
        # Janela de datas de abertura SEM sobreposição: continua do dia seguinte ao último já buscado. Termina
        # "atraso" dias atrás porque a Receita (e a CNPJá) publica as empresas abertas com alguns dias de atraso: buscar
        # o próprio dia trazia poucas e as que apareciam depois ficavam de fora para sempre.
        ate = hoje - timedelta(days=ATRASO_DIAS)
        ultima = cfg(db, "novas_ultima_data")
        desde = (date.fromisoformat(ultima) + timedelta(days=1)) if ultima else ate
        desde = max(desde, ate - timedelta(days=6))  # parado muitos dias: no máximo 7 dias de uma vez
        if desde > ate:
            gravar_config(db, "novas_ultima_busca", hoje.isoformat())
            return ""  # esses dias já foram buscados
        # Tentativas de hoje: no máximo TENTATIVAS_POR_DIA (cada tentativa pode gastar crédito).
        dia_tentativas, _, feitas = cfg(db, "novas_tentativas").partition(":")
        feitas = util.para_int(feitas) if dia_tentativas == hoje.isoformat() else 0
        if feitas >= TENTATIVAS_POR_DIA:
            gravar_config(db, "novas_ultima_busca", hoje.isoformat())
            return ""
        gravar_config(db, "novas_tentativas", f"{hoje.isoformat()}:{feitas + 1}")
        # Gravado ANTES de buscar: se algo quebrar no meio (depois de pagar a CNPJá), não busca de novo a cada 15 min.
        gravar_config(db, "novas_ultima_busca", hoje.isoformat())
        db.commit()
        try:
            r = buscar_e_criar(db, usuario, desde, ate, automatica=True)
        except ErroCnpja as erro:
            db.rollback()
            ultima_vez = feitas + 1 >= TENTATIVAS_POR_DIA
            texto = (f"{agora():%d/%m %H:%M} – não deu certo: {erro}."
                     + (" Tento de novo amanhã." if ultima_vez else ""))
            gravar_config(db, "novas_ultimo_resultado", texto)
            if not ultima_vez:
                gravar_config(db, "novas_ultima_busca", "")  # tenta de novo na próxima volta do relógio
            return texto
        gravar_config(db, "novas_ultima_data", ate.isoformat())
        periodo = f"{desde:%d/%m}" if desde == ate else f"{desde:%d/%m} a {ate:%d/%m}"
        texto = (f"{agora():%d/%m %H:%M} – {r['encontradas']} empresas abertas em {periodo} encontradas"
                 + (f" ({r['fora']} ficaram de fora)" if r.get("fora") else "")
                 + ("; campanha do dia montada (aguarda aprovação)." if r["campanha_id"] else "; nenhuma nova."))
        gravar_config(db, "novas_ultimo_resultado", texto)
        return texto


def campanhas_recentes(db, limite: int = 30) -> list[Campanha]:
    return db.execute(select(Campanha).where(Campanha.tipo == TIPO_CAMPANHA)
                      .order_by(Campanha.criado_em.desc()).limit(limite)).scalars().all()


def e_lead_de_venda(lead: Lead) -> bool:
    """Lead de venda (Empresas novas) ou de renovação do certificado (tela Renovação): quem responde é o time, não a
    SDR de parcerias."""
    return (lead.origem or "").startswith(("Empresas novas", "Renovação"))
