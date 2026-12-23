"""Segurança: senhas com hash, criptografia de dados sensíveis, sessão, CSRF, limites de tentativas,
permissões por perfil e registro de auditoria (logs)."""

import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import config
from .banco import agora, obter_db
from .modelos import LogAuditoria, TentativaErrada, Usuario

ITERACOES = 310_000


# ---------------------------------------------------------------- Senhas

def resumir_senha(senha: str) -> str:
    sal = secrets.token_bytes(16)
    resumo = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), sal, ITERACOES)
    return f"pbkdf2_sha256${ITERACOES}${sal.hex()}${resumo.hex()}"


def senha_confere(senha: str, guardado: str) -> bool:
    try:
        _, iteracoes, sal, resumo = guardado.split("$")
        calculado = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), bytes.fromhex(sal), int(iteracoes))
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(calculado.hex(), resumo)


def problema_na_senha(senha: str) -> str:
    if len(senha) < 8:
        return "A senha precisa ter pelo menos 8 caracteres."
    if senha.isdigit() or senha.isalpha():
        return "Use letras e números na senha."
    return ""


# ---------------------------------------------------------------- Criptografia (ex.: chave Pix do parceiro)

_fernet = Fernet(config.CHAVE_CRIPTOGRAFIA.encode())


def criptografar(texto: str) -> str:
    return _fernet.encrypt(texto.encode("utf-8")).decode() if texto else ""


def descriptografar(texto: str) -> str:
    if not texto:
        return ""
    try:
        return _fernet.decrypt(texto.encode()).decode("utf-8")
    except InvalidToken:
        return "(não foi possível ler: a chave de criptografia mudou)"


# ---------------------------------------------------------------- Limite de tentativas (rate limiting)

class Limitador:
    """Conta eventos por chave numa janela de tempo (memória do servidor)."""

    def __init__(self, maximo: int, janela_seg: int):
        self.maximo, self.janela = maximo, janela_seg
        self._eventos: dict[str, deque] = defaultdict(deque)
        self._trava = threading.Lock()

    def _limpar(self, fila: deque, agora_s: float):
        while fila and fila[0] <= agora_s - self.janela:
            fila.popleft()

    def bloqueado(self, chave: str) -> bool:
        with self._trava:
            fila = self._eventos[chave]
            self._limpar(fila, time.monotonic())
            return len(fila) >= self.maximo

    def registrar(self, chave: str) -> bool:
        """Registra o evento. Devolve False se passou do limite."""
        with self._trava:
            agora_s = time.monotonic()
            fila = self._eventos[chave]
            self._limpar(fila, agora_s)
            if len(fila) >= self.maximo:
                return False
            fila.append(agora_s)
            return True

    def zerar(self, chave: str):
        with self._trava:
            self._eventos.pop(chave, None)


limite_pedidos = Limitador(maximo=240, janela_seg=60)       # pedidos de alteração por minuto, por IP
limite_api = Limitador(maximo=120, janela_seg=60)           # webhooks e API
# white label (plano de segurança): além do IP, por pessoa e por AR (escritórios inteiros podem sair pelo mesmo IP)
limite_pessoa = Limitador(maximo=240, janela_seg=60)        # pedidos de alteração por minuto, por pessoa
limite_ar = Limitador(maximo=1200, janela_seg=60)           # pedidos de alteração por minuto, por AR
PRAZO_ENTRADA_SEG = 2 * 60 * 60  # o Admin Master fica dentro de uma AR por até 2 horas (depois entra de novo)

# ---------------------------------------------------------------- trava da entrada (senha e código do celular)
# 5 erros em 15 minutos travam a entrada por 15 minutos: com o mesmo e-mail no mesmo IP (senha) ou da mesma pessoa
# (código do celular). Contados no banco (tabela tentativas_erradas), iguais em todos os processos do servidor: na
# memória, cada um dos 2 processos contava os seus e eram até 10 erros (caso da Thamires em 26/11/2026; ela e a Maria
# não sabiam da trava, e a tela agora avisa quantas tentativas restam e até que horas fica travada).
TENTATIVAS_ERRADAS = 5
MINUTOS_DA_TRAVA = 15


def _resumo_da_tentativa(chave: str) -> str:
    return hashlib.sha256(chave.encode()).hexdigest()


def trava_de_entrada(db: Session, chave: str) -> tuple[int, datetime | None]:
    """(tentativas que ainda restam, até quando a entrada fica travada; None = não está travada)."""
    horas = db.execute(select(TentativaErrada.criado_em).where(
        TentativaErrada.chave == _resumo_da_tentativa(chave),
        TentativaErrada.criado_em > agora() - timedelta(minutes=MINUTOS_DA_TRAVA))
        .order_by(TentativaErrada.criado_em.desc()).limit(TENTATIVAS_ERRADAS)).scalars().all()
    if len(horas) >= TENTATIVAS_ERRADAS:  # destrava quando a mais antiga das 5 últimas fizer 15 minutos
        return 0, horas[-1] + timedelta(minutes=MINUTOS_DA_TRAVA)
    return TENTATIVAS_ERRADAS - len(horas), None


def registrar_tentativa_errada(db: Session, chave: str) -> None:
    """Conta um erro (quem chama faz o commit). As de mais de 1 dia saem daqui."""
    db.add(TentativaErrada(chave=_resumo_da_tentativa(chave)))
    db.execute(delete(TentativaErrada).where(TentativaErrada.criado_em < agora() - timedelta(days=1)))


def zerar_tentativas(db: Session, chave: str) -> None:
    """Acertou: os erros de antes não contam mais (quem chama faz o commit)."""
    db.execute(delete(TentativaErrada).where(TentativaErrada.chave == _resumo_da_tentativa(chave)))


def ip_de(request: Request) -> str:
    if config.PRODUCAO:
        encaminhado = request.headers.get("x-forwarded-for", "")
        if encaminhado:
            return encaminhado.split(",")[0].strip()
    return request.client.host if request.client else "?"


# ---------------------------------------------------------------- Sessão e CSRF

class PrecisaLogin(Exception):
    pass


class SemPermissao(Exception):
    pass


class PrecisaTrocarSenha(Exception):
    """A pessoa entrou com uma senha provisória (a que o administrador escolheu): até trocar, só abre /trocar-senha."""


def token_csrf(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf"] = token
    return token


async def verificar_csrf(request: Request):
    """Dependência dos formulários: confere o token CSRF em todo POST."""
    if request.method != "POST":
        return
    esperado = request.session.get("csrf", "")
    recebido = request.headers.get("x-csrf-token", "")
    if not recebido:
        form = await request.form()
        recebido = str(form.get("csrf", ""))
    if not esperado or not hmac.compare_digest(esperado, recebido):
        raise SemPermissao("O formulário expirou. Recarregue a página e tente de novo.")
    if not limite_pedidos.registrar(ip_de(request)):
        raise SemPermissao("Muitas ações em pouco tempo. Espere um minuto e tente de novo.")
    pessoa, ar = request.session.get("usuario_id"), request.session.get("ar")
    if pessoa and not limite_pessoa.registrar(f"u{pessoa}"):
        raise SemPermissao("Muitas ações em pouco tempo. Espere um minuto e tente de novo.")
    if ar and not limite_ar.registrar(f"ar{ar}"):
        raise SemPermissao("Muitas ações da sua empresa ao mesmo tempo. Espere um minuto e tente de novo.")


def entrar(request: Request, usuario: Usuario):
    """Abre a sessão. Só chamar depois da senha e, para quem precisa, do código do celular (rotas/auth.py)."""
    request.session.clear()
    request.session.update({
        "usuario_id": usuario.id,
        "versao": usuario.versao_sessao,
        "ultimo_uso": int(time.time()),
        "csrf": secrets.token_urlsafe(32),
        "2fa": True,
        "ar": usuario.tenant_id,  # limite de pedidos por AR (verificar_csrf)
    })


def _pessoa_da_sessao(request: Request, db: Session) -> Usuario:
    """Quem está nesta sessão, conferido: sessão ociosa, senha trocada em outro lugar, código do celular e AR suspensa
    (PrecisaLogin se algo falhar). Não confere a senha provisória: isso é com usuario_logado."""
    usuario_id = request.session.get("usuario_id")
    if not usuario_id:
        raise PrecisaLogin()
    ultimo = request.session.get("ultimo_uso", 0)
    if time.time() - ultimo > config.MINUTOS_SESSAO_OCIOSA * 60:
        request.session.clear()
        raise PrecisaLogin("Sua sessão expirou. Entre de novo.")
    usuario = db.get(Usuario, usuario_id)
    if not usuario or not usuario.ativo or usuario.versao_sessao != request.session.get("versao"):
        request.session.clear()
        raise PrecisaLogin()
    from .dois_fatores import precisa

    if precisa(usuario) and not request.session.get("2fa"):  # sessão aberta antes do 2FA ser exigido
        request.session.clear()
        raise PrecisaLogin("Por segurança, entre de novo: o acesso de administrador e gestor agora pede também o "
                           "código do celular.")
    if not usuario.master and usuario.tenant_id:  # white label, Fase 3: AR suspensa no painel /master não entra
        from .modelos import Tenant

        ar = db.get(Tenant, usuario.tenant_id)
        if ar is not None and ar.situacao == "suspensa":
            request.session.clear()
            raise PrecisaLogin("O acesso da sua AR está suspenso. Fale com o administrador da plataforma.")
    request.session["ultimo_uso"] = int(time.time())
    return usuario


def usuario_logado(request: Request, db: Session = Depends(obter_db)) -> Usuario:
    """O porteiro de todas as telas (direto ou por autorizacao.exige)."""
    usuario = _pessoa_da_sessao(request, db)
    if usuario.senha_provisoria:  # entrou com a senha que recebeu: nenhuma tela abre antes da troca (26/11/2026)
        raise PrecisaTrocarSenha()
    request.state.usuario = usuario
    if usuario.master and request.session.get("ar_entrada"):
        _prazo_da_entrada(request, db, usuario)
    from .isolamento import ligar

    # white label: daqui em diante esta tela só enxerga a AR da pessoa (Admin Master: a AR em que entrou, ou todas)
    ligar(db, usuario, request.session.get("ar_entrada") if usuario.master else None)
    return usuario


def usuario_para_trocar_senha(request: Request, db: Session = Depends(obter_db)) -> Usuario:
    """O porteiro da tela "Troque a sua senha" (/trocar-senha): quem entrou (senha e, para quem precisa, o código do
    celular) e ainda está com a senha provisória. A tela não mostra o menu nem liga a AR: só troca a senha."""
    return _pessoa_da_sessao(request, db)


def fechar_entradas(db: Session, usuario: Usuario) -> None:
    """Fecha as entradas abertas do Admin Master nas ARs (acessos_master.fim)."""
    from .banco import agora
    from .modelos import AcessoMaster

    for aberto in db.execute(select(AcessoMaster).where(AcessoMaster.usuario_id == usuario.id,
                                                        AcessoMaster.fim.is_(None))).scalars():
        aberto.fim = agora()


def _prazo_da_entrada(request: Request, db: Session, usuario: Usuario) -> None:
    """A entrada do Admin Master numa AR vale por PRAZO_ENTRADA_SEG; depois ele volta para a plataforma e precisa
    entrar de novo (com outro motivo). Entrada de antes do prazo existir ganha o prazo a partir de agora."""
    ate = request.session.get("ar_entrada_ate")
    if not ate:
        request.session["ar_entrada_ate"] = int(time.time()) + PRAZO_ENTRADA_SEG
        return
    if time.time() <= ate:
        return
    from . import marca

    nome = request.session.pop("ar_entrada_nome", "") or "AR"
    onde = marca.frase(marca.da_ar(db, request.session.pop("ar_entrada", None)), "em", nome=nome)
    request.session.pop("ar_entrada_ate", None)
    fechar_entradas(db, usuario)
    registrar_log(db, usuario, "saiu_da_ar", "tenant", None, f"{nome} (prazo de 2 horas)", request)
    db.commit()
    avisos = request.session.get("avisos", [])
    avisos.append(["alerta", f"Sua entrada {onde} terminou (prazo de 2 horas). Para continuar, entre de novo pelo "
                             "Painel master."])
    request.session["avisos"] = avisos[-5:]


def exige(*permissoes: str):
    """Dependência das rotas: só deixa passar quem tem as permissões (ver app/autorizacao.py)."""
    from .autorizacao import exige as _exige

    return _exige(*permissoes)


def ve_tudo(usuario: Usuario, permissao: str = "leads.ver") -> bool:
    """A pessoa alcança os registros de todos nesta permissão (não só os próprios ou os da equipe)?"""
    from .autorizacao import ve_tudo as _ve_tudo

    return _ve_tudo(usuario, permissao)


# ---------------------------------------------------------------- Auditoria

# o módulo de cada registro pelo tipo de coisa que mudou (tela Configurações > Registro de atividades)
MODULOS_DO_REGISTRO = {
    "configuracao": "Configurações", "campanha": "Campanhas", "usuario": "Usuários", "lead": "Leads",
    "tenant": "Plataforma", "email": "E-mail", "certificado": "Certificados", "visual": "Visuais", "venda": "Vendas",
    "papel": "Permissões", "equipe": "Permissões", "tarefa": "Agenda", "base": "Listas", "whatsapp": "WhatsApp",
    "template": "Modelos", "relatorio": "Relatórios", "produto": "Comissões", "parceiro": "Parceiros",
    "oportunidade": "Oportunidades", "mensagens_whatsapp": "Conversas", "fila": "Fila", "cliente": "Clientes",
    "categoria": "Categorias", "cadencia": "Cadências", "agente": "SDR Core"}


def diferencas(antes: dict, depois: dict) -> dict:
    """{campo: [antes, depois]} só do que mudou, para o registro de atividades."""
    return {c: [antes.get(c), v] for c, v in depois.items() if str(antes.get(c, "")) != str(v if v is not None else "")}


def _valor_do_registro(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, (dict, list)):
        valor = json.dumps(valor, ensure_ascii=False, sort_keys=True)
    return str(valor)[:200]


def registrar_log(db: Session, usuario: Usuario | None, acao: str, entidade: str = "",
                  entidade_id: int | None = None, detalhes: str = "", request: Request | None = None,
                  mudancas: dict | None = None, modulo: str = ""):
    """Grava uma linha no registro de atividades (só inclusão: nada no sistema apaga), com o módulo e, quando houver,
    o "antes e depois" (`mudancas`: {campo: [antes, depois]}, ver `diferencas`). E-mails e telefones saem mascarados
    (util.mascarar_contatos), no texto livre e nos valores."""
    from .util import mascarar_contatos

    texto_mudancas = ""
    if mudancas:
        limpas = {str(campo)[:60]: [mascarar_contatos(_valor_do_registro(a)), mascarar_contatos(_valor_do_registro(d))]
                  for campo, (a, d) in mudancas.items()}
        texto_mudancas = json.dumps(limpas, ensure_ascii=False)[:4000]
    db.add(LogAuditoria(
        usuario_id=usuario.id if usuario else None,
        usuario_nome=usuario.nome if usuario else "sistema",
        acao=acao, entidade=entidade, entidade_id=entidade_id, detalhes=mascarar_contatos(detalhes)[:2000],
        modulo=(modulo or MODULOS_DO_REGISTRO.get(entidade, ""))[:30], mudancas=texto_mudancas,
        ip=ip_de(request) if request else "", criado_em=agora(),
    ))


def existe_usuario(db: Session) -> bool:
    return db.execute(select(Usuario.id).limit(1)).first() is not None


def marcar_login(db: Session, usuario: Usuario):
    usuario.ultimo_login = datetime.now().replace(microsecond=0)
