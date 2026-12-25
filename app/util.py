"""Funções pequenas de apoio: normalização (CNPJ, telefone, domínio, e-mail), datas e formatação."""

import re
import unicodedata
from datetime import date, datetime, timedelta

PROVEDORES_GRATUITOS = {
    "gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "yahoo.com.br", "live.com", "icloud.com",
    "bol.com.br", "uol.com.br", "terra.com.br", "ig.com.br", "msn.com", "hotmail.com.br", "outlook.com.br",
}


def so_digitos(texto) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn")


def chave_texto(texto: str) -> str:
    """Texto comparável: minúsculo, sem acento e sem espaços extras."""
    return re.sub(r"\s+", " ", sem_acento(texto or "").lower()).strip()


def sem_nulo(valor):
    """O que veio de fora (um JSON inteiro) sem o caractere nulo (\\x00) nos textos: o PostgreSQL recusa gravar com ele."""
    if isinstance(valor, str):
        return valor.replace("\x00", "")
    if isinstance(valor, list):
        return [sem_nulo(v) for v in valor]
    if isinstance(valor, dict):
        return {chave: sem_nulo(v) for chave, v in valor.items()}
    return valor


# ---------------------------------------------------------------- CNPJ

def normalizar_cnpj(cnpj: str) -> str:
    """CNPJ só com números e letras maiúsculas (desde jul/2026 há CNPJ alfanumérico: 12 posições
    podem ter letras; os 2 dígitos verificadores continuam numéricos)."""
    texto = re.sub(r"[^0-9A-Za-z]", "", str(cnpj or "")).upper()
    return texto


def cnpj_valido(cnpj: str) -> bool:
    d = normalizar_cnpj(cnpj)
    if len(d) != 14 or not d[12:].isdigit() or d == d[0] * 14:
        return False

    def digito(base: str, pesos: list[int]) -> str:
        resto = sum((ord(n) - 48) * p for n, p in zip(base, pesos)) % 11
        return "0" if resto < 2 else str(11 - resto)

    p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    p2 = [6] + p1
    return d[12] == digito(d[:12], p1) and d[13] == digito(d[:13], p2)


def formatar_cnpj(cnpj: str) -> str:
    d = normalizar_cnpj(cnpj)
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    if len(d) == 11 and d.isdigit():
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return cnpj or ""


def achar_cnpjs(texto: str) -> list[str]:
    """CNPJs válidos citados num texto (ex.: rodapé de um site)."""
    achados = []
    for bruto in re.findall(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}", texto or ""):
        d = so_digitos(bruto)
        if cnpj_valido(d) and d not in achados:
            achados.append(d)
    return achados


# ---------------------------------------------------------------- Telefone

def normalizar_telefone(telefone: str) -> str:
    """Telefone brasileiro só com dígitos, com DDD e sem o 55. Vazio se não parecer um telefone."""
    d = so_digitos(telefone)
    if d.startswith("55") and len(d) in (12, 13):
        d = d[2:]
    if d.startswith("0") and len(d) in (11, 12):
        d = d[1:]
    return d if len(d) in (10, 11) else ""


def com_nono_digito(telefone: str) -> str:
    """Celular brasileiro sempre com o 9 da frente. O WhatsApp entrega muitos celulares antigos sem ele
    ((81) 8888-7777 é o mesmo que (81) 98888-7777). Fixo (começa com 2 a 5) fica como está; vazio se não for
    telefone brasileiro."""
    d = normalizar_telefone(telefone)
    if len(d) == 10 and d[2] in "6789":
        return d[:2] + "9" + d[2:]
    return d


def celular(*telefones) -> str:
    """O primeiro celular entre os telefones, só dígitos e com o 9 da frente (DDD + 9 + 8 dígitos); vazio se só houver
    fixo. A Receita (e a CNPJá, que copia dela) guarda quase todos os celulares no formato antigo, sem o 9: em
    16/11/2026 eram 461 mil assim na base da Receita contra 36 com o 9, e nenhum com o 9 na lista da CNPJá."""
    for telefone in telefones:
        d = com_nono_digito(telefone or "")
        if len(d) == 11 and d[2] == "9":
            return d
    return ""


def quando_extenso(momento: datetime | None, hoje: date | None = None) -> str:
    """Como nos "Dados da mensagem" do WhatsApp: "Hoje às 13:50", "Ontem às 13:50", "23/11 às 13:50" (outro ano:
    "23/11/2025 às 13:50"). Vazio sem data."""
    if momento is None:
        return ""
    hoje = hoje or datetime.now().date()
    dia = momento.date()
    if dia == hoje:
        prefixo = "Hoje"
    elif dia == hoje - timedelta(days=1):
        prefixo = "Ontem"
    else:
        prefixo = momento.strftime("%d/%m" if dia.year == hoje.year else "%d/%m/%Y")
    return f"{prefixo} às {momento:%H:%M}"


def de_timestamp(valor) -> datetime | None:
    """Hora local de um timestamp (segundos; milissegundos também servem), como a Meta manda. None se não der."""
    try:
        numero = int(str(valor or "").strip() or 0)
    except ValueError:
        return None
    if numero > 10 ** 11:
        numero //= 1000
    try:
        return datetime.fromtimestamp(numero).replace(microsecond=0) if numero > 0 else None
    except (OverflowError, OSError, ValueError):
        return None


def formatar_telefone(telefone: str) -> str:
    d = normalizar_telefone(telefone)
    if len(d) == 11:
        return f"({d[:2]}) {d[2:7]}-{d[7:]}"
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return telefone or ""


def link_whatsapp(telefone: str, texto: str = "") -> str:
    from urllib.parse import quote

    d = normalizar_telefone(telefone)
    if not d:
        return ""
    return f"https://wa.me/55{d}" + (f"?text={quote(texto)}" if texto else "")


# ---------------------------------------------------------------- Site, domínio, e-mail, redes

def normalizar_site(site: str) -> str:
    site = (site or "").strip()
    if not site:
        return ""
    if not re.match(r"^https?://", site, re.I):
        site = "https://" + site
    return site.rstrip("/")


def dominio(site_ou_email: str) -> str:
    texto = (site_ou_email or "").strip().lower()
    if "@" in texto and "/" not in texto:
        texto = texto.split("@", 1)[1]
    texto = re.sub(r"^https?://", "", texto)
    texto = texto.split("/")[0].split("?")[0].split(":")[0]
    if texto.startswith("www."):
        texto = texto[4:]
    return texto if "." in texto else ""


DOMINIOS_GENERICOS = {"facebook.com", "instagram.com", "linkedin.com", "wa.me", "api.whatsapp.com",
                      "linktr.ee", "google.com", "goo.gl", "bit.ly", "youtube.com", "twitter.com", "x.com",
                      "tiktok.com", "sites.google.com", "business.site", "m.facebook.com"}


def dominio_proprio(site: str) -> str:
    """Domínio que identifica a empresa (redes sociais e encurtadores não contam)."""
    d = dominio(site)
    return "" if d in DOMINIOS_GENERICOS else d


def email_valido(email: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}", (email or "").strip()))


def dominio_empresarial(email: str) -> str:
    """Domínio do e-mail só quando é da empresa (não Gmail, Hotmail...)."""
    d = dominio(email)
    return "" if d in PROVEDORES_GRATUITOS else d


def normalizar_instagram(valor: str) -> str:
    valor = (valor or "").strip()
    m = re.search(r"instagram\.com/([A-Za-z0-9_.]+)", valor)
    if m:
        valor = m.group(1)
    valor = valor.lstrip("@").strip("/")
    return f"@{valor}" if valor else ""


def link_instagram(valor: str) -> str:
    v = normalizar_instagram(valor)
    return f"https://instagram.com/{v[1:]}" if v else ""


def normalizar_link(valor: str) -> str:
    valor = (valor or "").strip()
    if valor and not valor.startswith("http"):
        valor = "https://" + valor.lstrip("/")
    return valor


# ---------------------------------------------------------------- Números e datas

def hora_hhmm(valor, padrao: str = "") -> str:
    """Horário no formato HH:MM, com o zero: "8:12", "08:12", "8h12", "8h" e "8" viram "08:12" ou "08:00". `padrao`
    quando não dá para entender. Os horários das configurações são comparados como texto: "8:12" sem o zero parecia
    vir depois de "15:48", e a fila do Grupo Certy ficou parada (19/11/2026)."""
    texto = str(valor or "").strip().lower().replace("h", ":").replace(".", ":")
    achou = re.fullmatch(r"(\d{1,2})(?::(\d{1,2}))?:?", texto)
    if not achou:
        return padrao
    hora, minuto = int(achou.group(1)), int(achou.group(2) or 0)
    if hora > 23 or minuto > 59:
        return padrao
    return f"{hora:02d}:{minuto:02d}"


def para_int(valor) -> int | None:
    d = so_digitos(valor)
    return int(d) if d else None


def para_float(valor, invalido: float | None = 0.0) -> float | None:
    """Aceita "1.234,56", "1234.56", "R$ 100" e "1.500" (sem vírgula, ponto seguido de 3 dígitos = milhar: 1500; até a
    revisão de 04/12/2026 virava 1,5 e a venda de R$ 1.500 ficava com R$ 1,50). Texto que não é número devolve
    `invalido` (0, se não for informado)."""
    texto = str(valor or "").replace("R$", "").replace(" ", "").strip()
    if not texto:
        return 0.0
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"[1-9]\d{0,2}(\.\d{3})+", texto):  # "1.500" e "1.500.000"; "150.00" e "10.5" continuam decimais
        texto = texto.replace(".", "")
    try:
        return float(texto)
    except ValueError:
        return invalido


def para_data(valor) -> date | None:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor or "").strip()[:10]
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            pass
    return None


def somar_meses(d: date, meses: int) -> date:
    mes = d.month - 1 + meses
    ano = d.year + mes // 12
    mes = mes % 12 + 1
    import calendar

    dia = min(d.day, calendar.monthrange(ano, mes)[1])
    return date(ano, mes, dia)


def proximo_dia_util(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def pascoa(ano: int) -> date:
    """Domingo de Páscoa do ano (cálculo do calendário gregoriano, de Meeus/Jones/Butcher)."""
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    semana = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * semana) // 451
    mes, dia = divmod(h + semana - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


FERIADOS_FIXOS = ((1, 1, "Confraternização Universal"), (4, 21, "Tiradentes"), (5, 1, "Dia do Trabalho"),
                  (9, 7, "Independência do Brasil"), (10, 12, "Nossa Senhora Aparecida"), (11, 2, "Finados"),
                  (11, 15, "Proclamação da República"), (11, 20, "Consciência Negra"), (12, 25, "Natal"))


def feriados_nacionais(ano: int) -> dict[date, str]:
    """Feriados nacionais do ano, com os de data móvel em que o comércio para (Carnaval, Sexta-feira Santa e Corpus
    Christi)."""
    p = pascoa(ano)
    dias = {date(ano, mes, dia): nome for mes, dia, nome in FERIADOS_FIXOS}
    dias.update({p - timedelta(days=48): "Carnaval", p - timedelta(days=47): "Carnaval",
                 p - timedelta(days=2): "Sexta-feira Santa", p + timedelta(days=60): "Corpus Christi"})
    return dias


def moeda(valor) -> str:
    valor = float(valor or 0)
    texto = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


def porcentagem(valor, casas: int = 1) -> str:
    return f"{float(valor or 0):.{casas}f}%".replace(".", ",")


def data_br(valor) -> str:
    if not valor:
        return ""
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y %H:%M")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    return str(valor)


def so_data_br(valor) -> str:
    if not valor:
        return ""
    if isinstance(valor, datetime):
        valor = valor.date()
    return valor.strftime("%d/%m/%Y")


def nome_para_mensagem(empresa: str) -> str:
    """Razão social sem os números que a Receita põe no nome do MEI ("12.345.678 FULANO DE TAL 12345678901")."""
    nome = re.sub(r"^\s*\d{2}\.?\d{3}\.?\d{3}\s+", "", empresa or "")
    nome = re.sub(r"\s+\d{11}\s*$", "", nome)
    return nome.strip() or (empresa or "").strip()


def primeiro_nome(nome: str) -> str:
    partes = (nome or "").strip().split()
    return partes[0].capitalize() if partes else ""


def taxa(parte, total) -> float:
    return round(100.0 * parte / total, 1) if total else 0.0


# ---------------------------------------------------------------- Registro de atividades (LGPD)
_EMAIL_NO_TEXTO = re.compile(r"\b([A-Za-z0-9._%+-]{1,64})@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b")
# telefone de 10 a 13 dígitos, com ou sem 55, DDD entre parênteses, espaço ou hífen (não pega CNPJ nem datas)
_TELEFONE_NO_TEXTO = re.compile(r"(?<![\d/.])(?:\+?55[\s-]?)?\(?(\d{2})\)?[\s-]?(9?\d{4})[\s-]?(\d{4})(?![\d/.])")


def mascarar_contatos(texto: str) -> str:
    """E-mails e telefones mascarados no texto livre do registro de atividades (plano de segurança, LGPD): o registro
    mostra o que aconteceu sem espalhar contato de ninguém. "maria@empresa.com.br" vira "ma***@empresa.com.br" e
    "(81) 99999-8888" vira "(81) *****-8888"."""
    if not texto:
        return texto
    texto = _EMAIL_NO_TEXTO.sub(lambda m: m.group(1)[:2] + "***@" + m.group(2), texto)
    return _TELEFONE_NO_TEXTO.sub(lambda m: f"({m.group(1)}) *****-{m.group(3)}", texto)


# até 64 letras antes do @, o máximo que existe: sem esse limite, uma mensagem enorme sem espaços parava o servidor
_EMAIL_SOLTO = re.compile(r"[\w.%+-]{1,64}@[\w-]+(?:\.[\w-]+)+")
_CPF_NO_TEXTO = re.compile(r"(?<!\d)\d{3}\.\d{3}\.\d{3}-?\d{2}(?!\d)")
# de 8 a 15 números escritos de qualquer jeito, também com travessão: telefone com ou sem DDD, 0800, link do WhatsApp, CPF
# sem pontos. Fica o que vem no primeiro grupo: valor em reais, CNPJ e data
_TELEFONE_SOLTO = re.compile(r"(R\$\s*[\d.,]+|(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)"
                             r"|(?<!\d)20\d\d-[01]\d-[0-3]\d(?!\d)|(?<!\d)[0-3]\d[.-][01]\d[.-](?:19|20)\d\d(?!\d))"
                             r"|(?<!\d)\+?\(?\d(?:[\s().\u2010-\u2015\u2212-]{0,3}\d){7,14}(?!\d)")


def tirar_contatos(texto: str) -> str:
    """O texto sem e-mail, telefone nem CPF, para o que vai à IA do SDR Core (app/agente_ferramentas.py). Diferente de
    mascarar_contatos, que deixa um pedaço à mostra para a equipe se achar no registro de atividades."""
    if not texto:
        return ""
    texto = _CPF_NO_TEXTO.sub("[CPF]", _EMAIL_SOLTO.sub("[e-mail]", texto))
    return _TELEFONE_SOLTO.sub(lambda m: m.group(1) or "[telefone]", texto)
