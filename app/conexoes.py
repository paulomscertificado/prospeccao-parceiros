"""Números de WhatsApp: cada usuário conecta o seu; o dono (ou o administrador) pode compartilhar.

Os números ficam ligados no computador da MS (WhatsApp Leads, um "conector" por número, identificado por
um id: "principal" = o número da MS; "u<id do usuário>" = o número daquele usuário; "u<id do usuário>-<código>" = cada
número que o Admin Master adicionou). Aqui fica quem é o dono de cada número e com quem ele está compartilhado; a
situação (conectado, QR code) vem pela ponte.

Regras:
- cada pessoa usa o próprio número e os números compartilhados com ela; o administrador vê e controla todos;
- só o Admin Master tem mais de um número: adiciona quantos quiser, cada um de uma marca (adicionar, 23/12/2026);
- a IA SDR envia pelo número do responsável pelo lead (o próprio dele ou um compartilhado com ele);
  sem número conectado, o envio espera e a pessoa é avisada para conectar;
- o que é de uma marca (AR) só sai por um número dela (marca_do_envio), seja quem for o responsável: o Admin Master
  também faz campanhas dentro das marcas, e o número principal é da MS.
"""

import json
import re
import secrets

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import aliased, object_session

from . import autorizacao, config
from .integracoes import whatsapp_leads
from .modelos import Campanha, ConexaoWhatsApp, Lead, MensagemWhatsApp, Tarefa, Usuario

PRINCIPAL = "principal"
# Resposta de gente: pelo celular do número ou por uma tela Conversas (a do sistema ou a do WhatsApp Leads). Resposta
# da IA, da automação ou da campanha não conta como "alguém leu" (marcar_respondidas).
ORIGENS_DE_GENTE = ("celular", "manual")


class SemNumero(Exception):
    """Mensagem pronta para mostrar na tela."""


def id_do_usuario(usuario_id: int) -> str:
    return f"u{usuario_id}"


def dono_do_id(id_conexao: str) -> int | None:
    """De quem é o número, ou era, se foi removido: "u<id do dono>" ou "u<id do dono>-<código>" (adicionar)."""
    achado = re.fullmatch(r"u(\d+)(?:-[0-9a-f]+)?", id_conexao or "")
    return int(achado[1]) if achado else None


def garantir_principal(db) -> ConexaoWhatsApp:
    # sem o filtro da AR (white label, Fase 2): o principal é da AR MS e existe uma vez só; numa tela de outra AR ele
    # fica escondido, mas não pode ser criado de novo
    sem_filtro = {"sem_filtro_de_ar": True}
    c = db.execute(select(ConexaoWhatsApp).where(ConexaoWhatsApp.id == PRINCIPAL)
                   .execution_options(**sem_filtro)).scalars().first()
    if c is None:
        dono = db.execute(select(Usuario).where(Usuario.perfil == "admin").order_by(Usuario.id)
                          .execution_options(**sem_filtro)).scalars().first()
        c = ConexaoWhatsApp(id=PRINCIPAL, nome="Número principal da MS", dono_id=dono.id if dono else None)
        db.add(c)
        db.flush()
    return c


def todas(db) -> list[ConexaoWhatsApp]:
    garantir_principal(db)
    return list(db.execute(select(ConexaoWhatsApp).order_by(ConexaoWhatsApp.criado_em)).scalars())


def compartilhada_com(c: ConexaoWhatsApp) -> list[int]:
    try:
        return [int(i) for i in json.loads(c.compartilhada_com or "[]")]
    except (ValueError, TypeError):
        return []


def pode_gerenciar(usuario: Usuario, c: ConexaoWhatsApp) -> bool:
    """Conectar, pausar, desligar e compartilhar: o dono e o administrador."""
    return c.dono_id == usuario.id or autorizacao.pode(usuario, "whatsapp.gerenciar_todos")


def pode_compartilhar(usuario: Usuario, c: ConexaoWhatsApp) -> bool:
    """Escolher com quem o número é compartilhado: o dono, o administrador e o gestor."""
    return pode_gerenciar(usuario, c) or autorizacao.pode(usuario, "whatsapp.compartilhar_todos")


def pode_usar(usuario: Usuario, c: ConexaoWhatsApp) -> bool:
    """Ver as conversas e enviar por este número."""
    return pode_gerenciar(usuario, c) or c.compartilhada_todos or usuario.id in compartilhada_com(c)


def pode_ver_removido(usuario: Usuario, id_conexao: str) -> bool:
    """Ver o histórico de um número que saiu do sistema (WhatsApp > Remover o número): a conversa continua na cópia
    (mensagens_whatsapp), só para ler. Veem quem cuidava dele: o dono (dono_do_id) e o administrador. Com quem ele
    estava compartilhado não fica guardado depois de removido (07/12/2026)."""
    return dono_do_id(id_conexao) == usuario.id or autorizacao.pode(usuario, "whatsapp.gerenciar_todos")


def _dele(quem: Usuario, c: ConexaoWhatsApp) -> bool:
    return c.dono_id == quem.id or c.id == id_do_usuario(quem.id)


def pode_disparar(quem: Usuario, c: ConexaoWhatsApp, ar: int | None = None) -> bool:
    """Os disparos de `quem` (campanhas, filas, Minha fila) podem sair por este número: é dele ou foi compartilhado com
    ele. Regra da Maria (13/11/2026): "cada usuário tem seu disparo, nunca misture os disparos de um usuário com outro
    usuário". Ser administrador não basta: o administrador vê e cuida de todos os números, mas não dispara pelo de
    outra pessoa sem que ela compartilhe.
    "Toda a equipe" é a equipe da marca (AR) do número, como no e-mail (contas_email.compartilhadas_para_disparo): as
    filas rodam sem o filtro da AR e, sem isso, os WhatsApps de campanha de outra marca saíam pelo número da MS (e as
    respostas chegavam na MS). Revisão de 04/12/2026.
    `ar` = a marca do envio (marca_do_envio): o número tem de ser dela, mesmo o próprio da pessoa (22/12/2026)."""
    return da_marca(c, ar) and (_dele(quem, c) or (c.compartilhada_todos and mesma_marca(quem, c))
                                or quem.id in compartilhada_com(c))


def da_marca(c: ConexaoWhatsApp, ar: int | None) -> bool:
    """O número é da marca `ar`? None = qualquer uma. Número sem AR é de antes das marcas: da MS."""
    return ar is None or c.tenant_id == ar or (c.tenant_id is None and ar == _ms(c))


def mesma_marca(quem: Usuario, c: ConexaoWhatsApp) -> bool:
    """O número e a pessoa são da mesma marca (AR). Sem AR conta como a AR MS: o Admin Master dispara pela MS (os leads
    e as campanhas dele são da AR MS, ars.PADRAO) e o número sem AR é de antes das marcas."""
    if c.tenant_id == quem.tenant_id:
        return True
    if c.tenant_id is not None and quem.tenant_id is not None:
        return False
    ms = _ms(c, quem)
    return ms is not None and (c.tenant_id or ms) == (quem.tenant_id or ms)


def _ms(*linhas) -> int | None:
    """A AR MS, pela sessão de uma das linhas."""
    from . import ars, isolamento

    db = next((s for s in map(object_session, linhas) if s is not None), None)
    return isolamento._id_da_ar(db, ars.AR_MS) if db is not None else None


def acessiveis(db, usuario: Usuario) -> list[ConexaoWhatsApp]:
    return [c for c in todas(db) if pode_usar(usuario, c)]


def mensagens_nao_lidas(db, usuario: Usuario) -> int:
    """O número vermelho do menu Conversas (pedido da Maria em 23/11/2026: "assim como oportunidades tem um contador"):
    as mensagens recebidas que ninguém leu nos números cujas conversas a pessoa vê, a soma dos números da lista da
    tela. Ficam lidas quando alguém abre a conversa na tela Conversas ou responde (marcar_respondidas)."""
    ids = [c.id for c in acessiveis(db, usuario)]
    if not ids:
        return 0
    return db.execute(select(func.count(MensagemWhatsApp.id)).where(
        MensagemWhatsApp.conexao.in_(ids), MensagemWhatsApp.direcao == "entrada",
        MensagemWhatsApp.lida == False)).scalar() or 0  # noqa: E712  ("= false" usa o índice das não lidas, banco.py)


def marcar_respondidas(db, conversas: set[tuple[str, str]] | None = None) -> int:
    """A mensagem recebida que alguém já respondeu (pelo celular do número ou por uma tela Conversas) conta como lida: a
    equipe responde quase tudo pelo celular (até 23/11/2026, 4.477 respostas pelo celular e 73 pela tela) e, sem isso,
    o número do menu Conversas só crescia. `conversas` = {(número, telefone)} que acabaram de chegar pela ponte; None
    = todas (o ajuste de uma vez, banco.marcar_conversas_respondidas). Devolve quantas ficaram lidas."""
    resposta = aliased(MensagemWhatsApp)
    respondida = select(resposta.id).where(
        resposta.conexao == MensagemWhatsApp.conexao, resposta.telefone == MensagemWhatsApp.telefone,
        resposta.direcao == "saida", resposta.origem.in_(ORIGENS_DE_GENTE),
        resposta.criado_em >= MensagemWhatsApp.criado_em).exists()
    filtros = [MensagemWhatsApp.direcao == "entrada", MensagemWhatsApp.lida.is_(False), respondida]
    if conversas is not None:
        if not conversas:
            return 0
        filtros.append(or_(*(and_(MensagemWhatsApp.conexao == numero, MensagemWhatsApp.telefone == telefone)
                             for numero, telefone in conversas)))
    return db.execute(update(MensagemWhatsApp).where(*filtros).values(lida=True)
                      .execution_options(synchronize_session=False)).rowcount or 0


def minha(db, usuario: Usuario, criar: bool = False) -> ConexaoWhatsApp | None:
    """O número da própria pessoa; o do Admin Master, que pode ter vários, é o primeiro que ele adicionou."""
    c = db.get(ConexaoWhatsApp, id_do_usuario(usuario.id)) or next(
        (c for c in todas(db) if c.dono_id == usuario.id and c.id != PRINCIPAL), None)
    if c is None and criar:
        c = ConexaoWhatsApp(id=id_do_usuario(usuario.id), nome=f"WhatsApp de {usuario.nome}", dono_id=usuario.id)
        db.add(c)
        db.flush()
    return c


def _enviando(numeros: list[ConexaoWhatsApp], base: dict) -> ConexaoWhatsApp | None:
    """O primeiro que envia de verdade: conectado e fora do modo teste."""
    return next((c for c in numeros if situacao(c.id, base).get("conectado") and not em_modo_teste(c.id, base)), None)


def em_uso(db, usuario: Usuario, base: dict | None = None, ar: int | None = None) -> ConexaoWhatsApp | None:
    """O número próprio que as telas usam (bolinha do menu, botão de enviar, conversa nova, conta da Minha fila). O
    Admin Master pode ter vários: é aquele por onde os envios dele saem (para_enviar), o primeiro conectado de verdade;
    sem nenhum, o primeiro que ele adicionou. `ar` = a marca do contato: só os que são dela, mesmo desconectados (a
    mensagem espera, em vez de sair pelo de outra marca); se ele não tem nenhum lá, valem todos."""
    proprio = minha(db, usuario)
    if proprio is None or not pode_adicionar(usuario):
        return proprio
    dele = [c for c in numeros_para_disparar(db, usuario) if _dele(usuario, c)]
    dele = [c for c in dele if da_marca(c, ar)] or dele
    return _enviando(dele, base if base is not None else whatsapp_leads.status()) or dele[0]


def pode_adicionar(usuario: Usuario) -> bool:
    """Ter mais de um número: só o Admin Master (pedido da Maria em 23/12/2026, "adicionar os números que eu quiser").
    Dono do principal, ele não tinha nem o botão de conectar um. As outras pessoas têm o delas (minha)."""
    return autorizacao.e_master(usuario)


def adicionar(db, usuario: Usuario, nome: str, ar: int) -> ConexaoWhatsApp:
    """Mais um número do Admin Master, da marca `ar`. O id é sempre um novo: o do número removido continua nas conversas
    guardadas e na campanha que o escolheu, e outro número não pode herdar."""
    c = ConexaoWhatsApp(id=f"{id_do_usuario(usuario.id)}-{secrets.token_hex(4)}", dono_id=usuario.id, tenant_id=ar,
                        nome=(" ".join(nome.split()) or f"WhatsApp de {usuario.nome}")[:120])
    db.add(c)
    db.flush()
    return c


def situacao(id_conexao: str, base: dict | None = None) -> dict:
    """Situação de UM número: {"disponivel" (computador ligado), "conectado", "estado", "estado_codigo", "numero",
    "erro", "qr", "enviadas_hoje"}."""
    base = base if base is not None else whatsapp_leads.status()
    if not base.get("disponivel"):
        return {"disponivel": False, "conectado": False, "estado": "WhatsApp Leads fora do ar", "estado_codigo": "",
                "erro": base.get("erro", ""), "qr": ""}
    lista = base.get("conexoes")
    if lista is None and id_conexao == PRINCIPAL:  # versão antiga do WhatsApp Leads (um número só)
        return {**base, "disponivel": True}
    dados = (lista or {}).get(id_conexao)
    if not dados:
        return {"disponivel": True, "conectado": False, "estado": "Não conectado", "estado_codigo": "desconectado",
                "erro": "", "qr": ""}
    return {"disponivel": True, **dados}


def responsavel(db, lead: Lead | None = None, usuario: Usuario | None = None, tarefa: Tarefa | None = None) -> Usuario | None:
    """De quem é o envio: o vendedor/funcionário do lead; senão quem está agindo, quem recebeu a tarefa, o dono
    da campanha e, por último, o dono do número principal."""
    for uid in (lead.vendedor_id if lead else None, usuario.id if usuario else None,
                tarefa.usuario_id if tarefa else None):
        if uid:
            return db.get(Usuario, uid)
    if tarefa and tarefa.campanha_id:
        camp = db.get(Campanha, tarefa.campanha_id)
        if camp and camp.usuario_id:
            return db.get(Usuario, camp.usuario_id)
    principal = garantir_principal(db)
    return db.get(Usuario, principal.dono_id) if principal.dono_id else None


def marca_do_envio(db, lead: Lead | None = None, tarefa: Tarefa | None = None) -> int | None:
    """Em nome de qual marca (AR) o envio sai: a da campanha do toque; fora de campanha, a do lead; sem lead (o cliente
    indicado no Portal, o certificado que vai vencer), a da tarefa. Dela vêm o número, a caixa de e-mail e o nome da
    empresa no texto, seja quem for o responsável. None = não se sabe (vale a dele)."""
    camp = db.get(Campanha, tarefa.campanha_id) if tarefa is not None and tarefa.campanha_id else None
    return next((x.tenant_id for x in (camp, lead, tarefa) if x is not None and x.tenant_id), None)


def marca_de_fora(db, quem: Usuario, ar: int | None) -> str:
    """Quem envia não é da marca do envio (ex.: o Admin Master numa campanha feita dentro dela): a marca, para os avisos
    ("do Grupo Certy"). Vazio = a pessoa é da marca."""
    from . import marca

    if ar is None or (quem.tenant_id or marca.ar_padrao(db)) == ar:
        return ""
    return marca.frase(marca.da_ar(db, ar), "de", nome=True)


def equipe_da_marca(db, ar: int | None) -> list[Usuario]:
    """As pessoas ativas da equipe que são da marca `ar` (o Admin Master conta como MS): quem pode ser escolhido para
    assinar as campanhas dela nos quadros de configuração (Renovação e Empresas novas)."""
    pessoas = db.execute(select(Usuario).where(Usuario.ativo.is_(True), Usuario.perfil != "parceiro")
                         .order_by(Usuario.nome)).scalars()
    return [p for p in pessoas if not marca_de_fora(db, p, ar)]


def em_modo_teste(id_conexao: str, base: dict | None = None) -> bool:
    """O número está em MODO TESTE no WhatsApp Leads: o envio é só simulado e a mensagem NÃO chega."""
    return situacao(id_conexao, base).get("tipo") == "teste"


def numeros_para_disparar(db, quem: Usuario, ar: int | None = None) -> list[ConexaoWhatsApp]:
    """Os números por onde os disparos de `quem` podem sair (pode_disparar), na ordem de uso: os dele, o principal e os
    compartilhados com ele; entre iguais, o mais antigo (a ordem de `todas`)."""
    return sorted((c for c in todas(db) if pode_disparar(quem, c, ar)),
                  key=lambda c: (c.id == PRINCIPAL or not _dele(quem, c), c.id != PRINCIPAL))


def para_enviar(db, quem: Usuario | None, ar: int | None = None) -> str:
    """Número por onde sai o envio de `quem`: o próprio, se conectado; senão um compartilhado com ele e conectado
    (nunca o de outra pessoa sem compartilhar, nem para o administrador), na ordem de numeros_para_disparar. `ar` = a
    marca do envio (marca_do_envio): só vale um número dela; sem nenhum, o envio espera.
    Sempre um número DE VERDADE antes de um em MODO TESTE (que só simula: em 11 e 12/11/2026, 14 mensagens de campanha
    saíram pelo principal em modo teste e não chegaram, com um número de verdade conectado). Só com números em modo
    teste: no sistema de verdade (config.PRODUCAO) o envio ESPERA e avisa (em 17/11/2026 o número do Paulo Lucas caiu às
    13:19 e 45 WhatsApps de campanha "saíram" pelo principal em modo teste até as 19:50, sem chegar); só num sistema
    de teste ou demonstração sai pelo de modo teste."""
    if quem is None:
        raise SemNumero("Este lead não tem responsável. Defina o vendedor/funcionário do lead.")
    base = whatsapp_leads.status()
    if not base.get("disponivel"):
        raise SemNumero(base.get("erro") or "O WhatsApp Leads não está respondendo.")
    numeros = numeros_para_disparar(db, quem, ar)
    conectados = [c for c in numeros if situacao(c.id, base).get("conectado")]
    escolhido = next((c for c in conectados if not em_modo_teste(c.id, base)), None)
    if escolhido is None and conectados:
        if config.PRODUCAO:
            nomes = ", ".join(c.nome for c in conectados)
            # "ainda não conectou": a fila deixa o toque esperando e avisa a pessoa (campanhas._avisar_para_conectar)
            raise SemNumero(f"{quem.nome} ainda não conectou um número de verdade: só há número em MODO TESTE "
                            f"({nomes}), e em modo teste a mensagem NÃO chega. O envio espera: conecte um número em "
                            "WhatsApp > Meu WhatsApp (ou peça ao administrador para compartilhar um).")
        escolhido = conectados[0]  # sistema de teste ou demonstração: só simula
    if escolhido is not None:
        return escolhido.id
    de_fora = marca_de_fora(db, quem, ar)
    if de_fora and not any(_dele(quem, c) for c in numeros):
        # nenhum número da pessoa é desta marca. "ainda não conectou" também aqui: a fila espera e avisa
        falta = (f"o compartilhado com {quem.nome} ({numeros[0].nome}) não está conectado agora" if numeros else
                 f"falta {quem.nome} adicionar um número {de_fora} ou receber um compartilhado")
        raise SemNumero(f"{quem.nome} ainda não conectou um WhatsApp {de_fora}, e o envio de uma marca só sai por um "
                        f"número dela: {falta} (tela WhatsApp). Se a campanha é de {quem.nome}, também dá para passar "
                        f"para uma pessoa {de_fora}.")
    raise SemNumero(f"{quem.nome} ainda não conectou o WhatsApp {de_fora}".rstrip() + ". Conecte em WhatsApp > Meu "
                    "WhatsApp para enviar (ou peça ao administrador para compartilhar um número).")


def da_campanha(db, campanha: Campanha | None, quem: Usuario | None = None) -> str:
    """Número fixado pelo administrador na campanha ("" = automático, pelo responsável). Desconectado: avisa. Número
    que não é de `quem` nem compartilhado com ele não vale: o disparo sai pelo do responsável (regra da Maria em
    13/11/2026: nunca misturar os disparos de um usuário com os de outro). Nem o de outra marca que a da campanha."""
    if campanha is None or not campanha.conexao_id:
        return ""
    c = db.get(ConexaoWhatsApp, campanha.conexao_id)
    if c is None or not da_marca(c, campanha.tenant_id) or (quem is not None and not pode_disparar(quem, c)):
        return ""
    base = whatsapp_leads.status()
    if not base.get("disponivel"):
        raise SemNumero(base.get("erro") or "O WhatsApp Leads não está respondendo.")
    if not situacao(c.id, base).get("conectado"):
        raise SemNumero(f"O número escolhido para esta campanha ({c.nome}) está desconectado. Conecte em WhatsApp "
                        "ou troque o número na página da campanha.")
    return c.id


def do_envio(db, lead: Lead | None = None, usuario: Usuario | None = None, tarefa: Tarefa | None = None) -> str:
    """O número por onde sai o WhatsApp deste lead ou toque: o fixado na campanha ou o do responsável, sempre da marca
    do envio. Lança SemNumero."""
    quem = responsavel(db, lead, usuario, tarefa)
    camp = db.get(Campanha, tarefa.campanha_id) if tarefa is not None and tarefa.campanha_id else None
    return da_campanha(db, camp, quem) or para_enviar(db, quem, marca_do_envio(db, lead, tarefa))


def para_o_menu(db, usuario: Usuario, ar: int | None = None) -> dict:
    """Bolinha do item WhatsApp do menu, que também decide o botão de enviar: o número da própria pessoa (ou o primeiro
    que ela pode usar). O do Admin Master é aquele por onde os envios dele saem (para_enviar), também um compartilhado
    com ele, na marca em que ele entrou (`ar`) ou, fora delas, em qualquer uma; se ele não tem nenhum lá, o de sempre
    (o envio ainda pode sair pelo do responsável do lead)."""
    base = whatsapp_leads.status()
    dele = numeros_para_disparar(db, usuario, ar) if pode_adicionar(usuario) else []
    alvo = (_enviando(dele, base) or next(iter(dele), None) or em_uso(db, usuario, base)
            or next(iter(acessiveis(db, usuario)), None))
    if alvo is None:
        return {"disponivel": base.get("disponivel", False), "conectado": False, "estado_codigo": "sem_numero"}
    return situacao(alvo.id, base)
