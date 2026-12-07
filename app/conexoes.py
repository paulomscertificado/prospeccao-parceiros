"""Números de WhatsApp: cada usuário conecta o seu; o dono (ou o administrador) pode compartilhar.

Os números ficam ligados no computador da MS (WhatsApp Leads, um "conector" por número, identificado por
um id: "principal" = o número da MS; "u<id do usuário>" = o número daquele usuário). Aqui fica quem é o
dono de cada número e com quem ele está compartilhado; a situação (conectado, QR code) vem pela ponte.

Regras:
- cada pessoa usa o próprio número e os números compartilhados com ela; o administrador vê e controla todos;
- a IA SDR envia pelo número do responsável pelo lead (o próprio dele ou um compartilhado com ele);
  sem número conectado, o envio espera e a pessoa é avisada para conectar.
"""

import json

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import aliased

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
    (mensagens_whatsapp), só para ler. Veem quem cuidava dele: o dono (o id é "u<id do dono>") e o administrador. Com
    quem ele estava compartilhado não fica guardado depois de removido (07/12/2026)."""
    return id_conexao == id_do_usuario(usuario.id) or autorizacao.pode(usuario, "whatsapp.gerenciar_todos")


def pode_disparar(quem: Usuario, c: ConexaoWhatsApp) -> bool:
    """Os disparos de `quem` (campanhas, filas, Minha fila) podem sair por este número: é dele ou foi compartilhado com
    ele. Regra da Maria (13/11/2026): "cada usuário tem seu disparo, nunca misture os disparos de um usuário com outro
    usuário". Ser administrador não basta: o administrador vê e cuida de todos os números, mas não dispara pelo de
    outra pessoa sem que ela compartilhe.
    "Toda a equipe" é a equipe da marca (AR) do número, como no e-mail (contas_email.compartilhadas_para_disparo): as
    filas rodam sem o filtro da AR e, sem isso, os WhatsApps de campanha de outra marca saíam pelo número da MS (e as
    respostas chegavam na MS). Revisão de 04/12/2026."""
    return (c.dono_id == quem.id or c.id == id_do_usuario(quem.id)
            or (c.compartilhada_todos and _mesma_marca(quem, c)) or quem.id in compartilhada_com(c))


def _mesma_marca(quem: Usuario, c: ConexaoWhatsApp) -> bool:
    """O número e a pessoa são da mesma marca (AR). Sem AR conta como a AR MS: o Admin Master dispara pela MS (os leads
    e as campanhas dele são da AR MS, ars.PADRAO) e o número sem AR é de antes das marcas."""
    if c.tenant_id == quem.tenant_id:
        return True
    if c.tenant_id is not None and quem.tenant_id is not None:
        return False
    from sqlalchemy.orm import object_session

    from . import ars, isolamento

    db = object_session(c) or object_session(quem)
    ms = isolamento._id_da_ar(db, ars.AR_MS) if db is not None else None
    return ms is not None and (c.tenant_id or ms) == (quem.tenant_id or ms)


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
    c = db.get(ConexaoWhatsApp, id_do_usuario(usuario.id))
    if c is None and criar:
        c = ConexaoWhatsApp(id=id_do_usuario(usuario.id), nome=f"WhatsApp de {usuario.nome}", dono_id=usuario.id)
        db.add(c)
        db.flush()
    return c


def situacao(id_conexao: str, base: dict | None = None) -> dict:
    """Situação de UM número: {"disponivel" (computador ligado), "conectado", "estado", "estado_codigo", "numero",
    "erro", "qr", "enviadas_hoje"}."""
    base = base if base is not None else whatsapp_leads.status()
    if not base.get("disponivel"):
        return {"disponivel": False, "conectado": False, "estado": "Computador desligado", "estado_codigo": "",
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


def em_modo_teste(id_conexao: str, base: dict | None = None) -> bool:
    """O número está em MODO TESTE no WhatsApp Leads: o envio é só simulado e a mensagem NÃO chega."""
    return situacao(id_conexao, base).get("tipo") == "teste"


def para_enviar(db, quem: Usuario | None) -> str:
    """Número por onde sai o envio de `quem`: o próprio, se conectado; senão um compartilhado com ele e conectado
    (nunca o de outra pessoa sem compartilhar, nem para o administrador: pode_disparar).
    Sempre um número DE VERDADE antes de um em MODO TESTE (que só simula: em 11 e 12/11/2026, 14 mensagens de campanha
    saíram pelo principal em modo teste e não chegaram, com um número de verdade conectado). Só com números em modo
    teste: no sistema de verdade (config.PRODUCAO) o envio ESPERA e avisa (em 17/11/2026 o número do Paulo Lucas caiu às
    13:19 e 45 WhatsApps de campanha "saíram" pelo principal em modo teste até as 19:50, sem chegar); só num sistema
    de teste ou demonstração sai pelo de modo teste."""
    if quem is None:
        raise SemNumero("Este lead não tem responsável. Defina o vendedor/funcionário do lead.")
    base = whatsapp_leads.status()
    if not base.get("disponivel"):
        raise SemNumero(base.get("erro") or "O computador com o WhatsApp Leads está desligado.")
    proprio = minha(db, quem)
    outros = sorted((c for c in todas(db) if c.id != (proprio.id if proprio else "") and pode_disparar(quem, c)),
                    key=lambda c: (c.id != PRINCIPAL, c.criado_em))
    conectados = [c for c in ([proprio] if proprio else []) + outros if situacao(c.id, base).get("conectado")]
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
    raise SemNumero(f"{quem.nome} ainda não conectou o WhatsApp. Conecte em WhatsApp > Meu WhatsApp para enviar "
                    "(ou peça ao administrador para compartilhar um número).")


def da_campanha(db, campanha: Campanha | None, quem: Usuario | None = None) -> str:
    """Número fixado pelo administrador na campanha ("" = automático, pelo responsável). Desconectado: avisa. Número
    que não é de `quem` nem compartilhado com ele não vale: o disparo sai pelo do responsável (regra da Maria em
    13/11/2026: nunca misturar os disparos de um usuário com os de outro)."""
    if campanha is None or not campanha.conexao_id:
        return ""
    c = db.get(ConexaoWhatsApp, campanha.conexao_id)
    if c is None or (quem is not None and not pode_disparar(quem, c)):
        return ""
    base = whatsapp_leads.status()
    if not base.get("disponivel"):
        raise SemNumero(base.get("erro") or "O computador com o WhatsApp Leads está desligado.")
    if not situacao(c.id, base).get("conectado"):
        raise SemNumero(f"O número escolhido para esta campanha ({c.nome}) está desconectado. Conecte em WhatsApp "
                        "ou troque o número na página da campanha.")
    return c.id


def para_o_menu(db, usuario: Usuario) -> dict:
    """Bolinha do item WhatsApp do menu: o número da própria pessoa (ou o primeiro que ela pode usar)."""
    base = whatsapp_leads.status()
    proprio = minha(db, usuario)
    alvo = proprio or next(iter(acessiveis(db, usuario)), None)
    if alvo is None:
        return {"disponivel": base.get("disponivel", False), "conectado": False, "estado_codigo": "sem_numero"}
    return situacao(alvo.id, base)
