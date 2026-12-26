"""Tela Conversas: as conversas do número conectado (todas) e envio de mensagem para qualquer número.

Cada pessoa vê as conversas do PRÓPRIO número e dos números compartilhados com ela (app/conexoes.py); o
administrador vê todas. As mensagens vêm do WhatsApp Leads pela ponte (tabela mensagens_whatsapp, ver /api/ponte/retorno). O que se
escreve aqui vira um envio "manual" na fila da ponte (ponte_whatsapp.manual) e sai na hora pelo número,
como as respostas escritas na tela Conversas do WhatsApp Leads. Quem pediu SAIR não recebe.

A tela se atualiza sozinha (a conversa aberta a cada 5 s, a lista a cada 15 s). Para gastar pouco do banco da nuvem
(Supabase), cada atualização manda a "marca" do que a tela já tem e o sistema só responde "igual" quando nada mudou;
a conversa e a lista inteiras só vão de novo quando algo mudou (17/11/2026: a conversa inteira, até 300 mensagens,
ia a cada 5 s e a lista era refeita a cada 15 s passando por todas as mensagens; era o que mais gastava).

"Apagar para todos", como no WhatsApp (24/11/2026, pedido da Maria): clicando numa mensagem que saiu, os "Dados da
mensagem" trazem o botão. O pedido vai pela ponte (comando "apagar_mensagem"; o WhatsApp Leads apaga do WhatsApp do
contato) e a mensagem fica "Você apagou esta mensagem" aqui, com quem apagou; o texto continua guardado.

Fotos e áudios (24/11/2026, pedido da Maria: "faça com que whatsapp leads também consiga ler imagens e reproduzir
áudios"): o WhatsApp Leads baixa a foto, a figurinha e o áudio e manda pela ponte (/api/ponte/anexo/<id_wl>, tabela
anexos_whatsapp); a conversa mostra a foto e toca o áudio dentro da mensagem (/conversas/anexo/<id>).

Enviar arquivo (24/11/2026, "dê também a possibilidade de enviar arquivos"): o 📎 da tela manda o arquivo
(/conversas/api/enviar-arquivo, até 15 MB) com o texto como legenda. Ele espera em arquivos_envio até o WhatsApp Leads
buscar (/api/ponte/arquivo/<id>); confirmada a mensagem, vira o anexo dela (a conversa mostra a foto ou o link).

Apagar conversa (25/11/2026, pedido da Maria: "deletar a conversa com o determinado número"): o botão no topo da
conversa tira do sistema, para toda a equipe, as mensagens com o contato por aquele número, com as fotos, os áudios e os
arquivos (/conversas/api/apagar-conversa, permissão conversas.apagar). O WhatsApp Leads apaga a cópia de lá também
(comando "apagar_conversa"), para a conversa não voltar. No WhatsApp do contato e no celular do número nada muda; o
contato, o nome escolhido, a ficha do lead e o SAIR continuam, e a mensagem que ainda está saindo fica.

Número removido (07/12/2026, pedido da Maria: o "Ver conversa" abria em branco): a conversa de um número que saiu do
sistema (WhatsApp > Remover o número) continua na cópia e abre só para ler, para o dono e o administrador
(conexoes.pode_ver_removido), com o aviso e o link para responder por um número ligado. Por ele nada sai.
"""

import hashlib
import json
import re
import secrets
from datetime import timedelta
from pathlib import PurePosixPath
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session, undefer

from .. import autorizacao, config, conexoes, memoria, sdr, util
from ..banco import agora, gravar_config, ler_config, obter_db
from ..integracoes import whatsapp_leads
from ..leads_servico import historico, pode_ver
from ..modelos import (AnexoWhatsApp, ArquivoEnvio, ComandoWhatsApp, ConexaoWhatsApp, ContatoWhatsApp, MensagemOficial,
                       MensagemWhatsApp, PonteWhatsApp, Usuario)
from ..seguranca import exige, registrar_log, verificar_csrf
from ..web import pedaco, tela

rotas = APIRouter()

TELA_ABERTA = "wl_conversas_vista_em"  # com a tela aberta, a ponte com o computador do WhatsApp troca a cada 10 s
VERSAO = "wl_conversas_versao"  # muda quando mensagens são lidas ou um nome muda: as listas abertas se atualizam
# O WhatsApp só apaga para todos até uns 2 dias depois do envio ("cerca de 2 dias", diz a Central de Ajuda dele): o
# mesmo prazo do WhatsApp Leads (whatsapp.HORAS_PARA_APAGAR), que confere de novo pela hora em que a mensagem saiu
HORAS_PARA_APAGAR = 48
# Apagada para todos: some do WhatsApp do contato, mas aqui fica (24/11/2026, pedido da Maria: "apague para o cliente
# mas não para nós", como o sistema de atendimento dela): o aviso em vermelho e o texto embaixo, nas duas direções
APAGADA = "🚫 Você apagou esta mensagem"
APAGADA_PELO_CONTATO = "🚫 Essa mensagem foi apagada pelo contato"
# Arquivos que dá para mandar pelo 📎 (24/11/2026): extensão -> tipo. Foto sai como foto; o resto, como documento.
TIPOS_DE_ARQUIVO = {
    ".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain", ".csv": "text/csv", ".xml": "application/xml", ".zip": "application/zip",
    ".rar": "application/vnd.rar", ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".mp4": "video/mp4"}
MAXIMO_ARQUIVO = 15 * 1024 * 1024
ABRE_NO_NAVEGADOR = {"application/pdf"}  # além de foto e áudio; o resto (Word, planilha...) é baixado


def tipo_de_anexo(tipo: str) -> str:
    """O que a conversa mostra para o arquivo: "imagem" (a foto), "audio" (o tocador) ou "documento" (o link)."""
    if tipo in ("image/jpeg", "image/png", "image/webp", "image/gif"):
        return "imagem"
    return "audio" if (tipo or "").startswith("audio/") else "documento"


def _nome_do_arquivo(nome: str) -> str:
    """O nome como o contato vai ver: sem pastas, sem caracteres que o Windows recusa, até 150 letras."""
    nome = PurePosixPath((nome or "").replace("\\", "/")).name
    nome = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "", nome).strip(" .")
    return nome[-150:] or "arquivo"


def _chave(telefone: str) -> str:
    """Chave da conversa: DDD + número, sem o 55 e com o 9 dos celulares (números estrangeiros: só os dígitos).
    Com o 9 sempre, a conversa é a mesma quer o WhatsApp entregue o número antigo (sem o 9), quer a pessoa
    digite o número completo. Antes a mensagem enviada aqui ia para uma conversa "sem o 9" e não aparecia."""
    return util.com_nono_digito(telefone) or util.so_digitos(telefone)


def _nomes_escolhidos(db: Session) -> dict[str, str]:
    return {c.telefone: c.nome for c in db.execute(select(ContatoWhatsApp)).scalars() if c.nome}


def _de_outra_ar(db: Session, chave: str) -> bool:
    """O telefone já tem nome guardado por outra AR? (o nome é um por telefone até a chave ganhar a AR; white label)"""
    return db.execute(select(ContatoWhatsApp.telefone).where(ContatoWhatsApp.telefone == chave)
                      .execution_options(sem_filtro_de_ar=True)).first() is not None


def _salvar_nome(db: Session, chave: str, nome: str, usuario: Usuario) -> bool:
    """Guarda o nome aqui e pede ao WhatsApp Leads para trocar o nome do contato lá também. False = o telefone já tem
    nome de outra AR: nada muda (nem lá, que é o mesmo computador para as ARs)."""
    nome = nome.strip()[:200]
    contato = db.get(ContatoWhatsApp, chave)
    if contato is None and _de_outra_ar(db, chave):
        return False
    if contato is None:
        db.add(ContatoWhatsApp(telefone=chave, nome=nome))
    else:
        contato.nome, contato.atualizado_em = nome, agora()
    _mudou(db)  # as listas abertas mostram o nome novo
    if nome and config.WHATSAPP_PONTE:
        db.add(ComandoWhatsApp(acao="renomear_contato", usuario_id=usuario.id,
                               dados=json.dumps({"telefone": "55" + chave if len(chave) in (10, 11) else chave,
                                                 "nome": nome}, ensure_ascii=False)))
    return True


def _numeros(db: Session, usuario: Usuario, escolhido: str = "") -> list[str]:
    """Números cujas conversas a pessoa pode ver (todos os dela, ou só o escolhido, se ela puder)."""
    ids = [c.id for c in conexoes.acessiveis(db, usuario)]
    return [escolhido] if escolhido in ids else ids


def _numero_padrao(db: Session, usuario: Usuario, chave: str = "", ar: int | None = None) -> str:
    """O número da conversa nova. O Admin Master pode ter os de várias marcas: vale um da marca do lead deste contato
    (`ar` = a da conversa de um número removido); sem lead, da marca da tela ou, fora delas, da MS, como nas campanhas."""
    if ar is None and conexoes.pode_adicionar(usuario):
        from .. import isolamento, marca

        lead = sdr.lead_pelo_telefone(db, chave)
        ar = (lead.tenant_id if lead else None) or isolamento.ar_da_sessao(db) or marca.ar_padrao(db)
    proprio = conexoes.em_uso(db, usuario, ar=ar)
    if proprio:
        return proprio.id
    acessiveis = conexoes.acessiveis(db, usuario)
    return acessiveis[0].id if acessiveis else ""


def _numero_da_conversa(db: Session, chave: str, numeros: list[str]) -> str:
    """Entre os números que a pessoa vê, o da mensagem mais recente com este contato ("" = nenhum). O "Ver conversa"
    das Oportunidades abre a conversa sem dizer o número: a tela abria o número padrão (o principal), vazio, e a
    resposta, que tinha chegado pelo WhatsApp do Paulo Lucas, não aparecia (24/11/2026, pedido da Maria)."""
    if not chave or not numeros:
        return ""
    return db.execute(select(MensagemWhatsApp.conexao)
                      .where(MensagemWhatsApp.telefone == chave, MensagemWhatsApp.conexao.in_(numeros))
                      .order_by(MensagemWhatsApp.criado_em.desc(), MensagemWhatsApp.id.desc()).limit(1)).scalar() or ""


def _conversou_pelo_oficial(db: Session, usuario: Usuario, chave: str) -> bool:
    """O contato também tem conversa no número oficial (API da Meta) da marca, e a pessoa abre a tela API Oficial: a
    conversa aberta avisa e leva para lá (27/11/2026; os avisos da Renovação da MS saem pelo número oficial)."""
    from .. import whatsapp_oficial

    if not chave or not autorizacao.pode(usuario, "oficial.ver"):
        return False
    return db.execute(select(MensagemOficial.id).where(
        MensagemOficial.telefone == whatsapp_oficial.chave_da_conversa(chave)).limit(1)).first() is not None


def _outros_numeros(db: Session, chave: str, numeros: list[str], aberto: str) -> list[str]:
    """Os outros números (dos que a pessoa vê) que também conversaram com este contato, o mais recente primeiro: a
    conversa aberta avisa e abre a de lá com um clique (em 24/11/2026, 79 contatos tinham conversa em 2 números ou mais)."""
    outros = [n for n in numeros if n != aberto]
    if not chave or not outros:
        return []
    return list(db.execute(select(MensagemWhatsApp.conexao)
                           .where(MensagemWhatsApp.telefone == chave, MensagemWhatsApp.conexao.in_(outros))
                           .group_by(MensagemWhatsApp.conexao)
                           .order_by(func.max(MensagemWhatsApp.criado_em).desc())).scalars())


# Número removido (WhatsApp > Remover o número): a cópia das conversas dele fica, mas a tela só abria os números que
# existem, e o "Ver conversa" dos Leads esfriando abria vazio (pedido da Maria em 07/12/2026: a conversa tinha sido pelo
# número de uma pessoa removido em 11/11; naquele dia, 5 números removidos guardavam 167 mil mensagens). O histórico
# abre só para ler, para o dono e o administrador (conexoes.pode_ver_removido); por ele nada sai.
def _numero_existe(db: Session, numero: str) -> bool:
    """O número ainda está no sistema, em qualquer marca (removido = não)."""
    return bool(numero) and db.execute(select(ConexaoWhatsApp.id).where(ConexaoWhatsApp.id == numero)
                                       .execution_options(sem_filtro_de_ar=True)).first() is not None


def _removidos_da_conversa(db: Session, usuario: Usuario, chave: str) -> list[str]:
    """Os números removidos que conversaram com este contato e cujo histórico a pessoa vê, o mais recente primeiro (só
    as mensagens da marca da pessoa, pelo filtro da AR)."""
    if not chave:
        return []
    por_numero = list(db.execute(select(MensagemWhatsApp.conexao).where(MensagemWhatsApp.telefone == chave)
                                 .group_by(MensagemWhatsApp.conexao)
                                 .order_by(func.max(MensagemWhatsApp.criado_em).desc())).scalars())
    if not por_numero:
        return []
    existem = set(db.execute(select(ConexaoWhatsApp.id).where(ConexaoWhatsApp.id.in_(por_numero))
                             .execution_options(sem_filtro_de_ar=True)).scalars())
    return [n for n in por_numero if n not in existem and conexoes.pode_ver_removido(usuario, n)]


def _nome_do_removido(db: Session, numero: str) -> str:
    """Como o número removido aparece na tela: "WhatsApp de <dono> (removido)" (o id diz o dono)."""
    dono_id = conexoes.dono_do_id(numero)
    dono = db.get(Usuario, dono_id) if dono_id else None
    return f"WhatsApp de {dono.nome} (removido)" if dono else "Número removido"


def _pode_ver_numero(db: Session, usuario: Usuario, numero: str) -> bool:
    """As conversas deste número aparecem para a pessoa: um dos números dela ou um removido cujo histórico ela vê."""
    return numero in _numeros(db, usuario) or (
        bool(numero) and conexoes.pode_ver_removido(usuario, numero) and not _numero_existe(db, numero))


def _sem_numero_para_enviar(db: Session, numero: str) -> str:
    """Por que não dá para mandar por este número (o envio e o 📎)."""
    if numero and not _numero_existe(db, numero):
        return ("Este número foi removido do sistema e por ele não sai mais nada. Para responder, abra a conversa por "
                "um dos seus números.")
    return ("Você ainda não tem número de WhatsApp. Conecte em WhatsApp > Meu WhatsApp (ou peça ao administrador para "
            "compartilhar um número).")


def _tela_vista(db: Session) -> None:
    whatsapp_leads.marcar_tela(db, TELA_ABERTA)


def _mudou(db: Session) -> None:
    """Muda a versão das conversas (um código novo a cada vez: duas mudanças no mesmo segundo também contam)."""
    gravar_config(db, VERSAO, secrets.token_hex(8))


def _marca(*partes) -> str:
    """Assinatura curta do que a tela mostra: igual à da última vez = nada mudou."""
    return hashlib.sha256(json.dumps(partes, default=str).encode()).hexdigest()[:20]


def _motivo_para_nao_apagar(m: MensagemWhatsApp) -> str:
    """Por que esta mensagem não pode ser apagada para todos ("" = pode): como no WhatsApp, só a que saiu e chegou ao
    WhatsApp, até 2 dias depois do envio."""
    if m.apagada_em:
        return "Esta mensagem já foi apagada."
    if m.direcao != "saida":
        return "Só dá para apagar as mensagens que saíram por este número (como no WhatsApp)."
    if m.status != "enviada" or not m.id_wl:
        return "Esta mensagem não chegou a sair: não há o que apagar no WhatsApp do contato."
    if m.criado_em < agora() - timedelta(hours=HORAS_PARA_APAGAR):
        return "O WhatsApp só deixa apagar para todos até 2 dias depois do envio."
    return ""


def mensagem_apagada(db: Session, comando: ComandoWhatsApp) -> None:
    """O WhatsApp Leads apagou a mensagem para todos (o comando "apagar_mensagem" voltou sem erro, /api/ponte/retorno):
    a cópia daqui passa a mostrar "Você apagou esta mensagem" com o texto embaixo (para nós ela não some) e quem pediu."""
    try:
        dados = json.loads(comando.dados or "{}")
        id_wl = int(dados.get("id_wl") or 0) if isinstance(dados, dict) else 0
    except (TypeError, ValueError):
        return
    m = db.execute(select(MensagemWhatsApp).where(MensagemWhatsApp.id_wl == id_wl)).scalars().first() if id_wl else None
    if m is not None and m.apagada_em is None:
        m.apagada_em, m.apagada_por_id = agora(), comando.usuario_id
        _mudou(db)  # a lista também mostra (se era a última mensagem da conversa)


def _marcar_lidas(db: Session, da_conversa: tuple) -> None:
    """As mensagens recebidas da conversa ficam lidas (a lista tira o número de não lidas)."""
    feitas = db.execute(update(MensagemWhatsApp).where(*da_conversa, MensagemWhatsApp.direcao == "entrada",
                                                       MensagemWhatsApp.lida.is_(False)).values(lida=True)
                        .execution_options(synchronize_session=False)).rowcount
    if feitas:
        _mudou(db)  # as listas abertas (desta e de outras pessoas) se atualizam
    db.commit()


@rotas.get("/conversas")
def tela_conversas(request: Request, telefone: str = "", numero: str = "",
                   usuario: Usuario = Depends(exige("conversas.ver")), db: Session = Depends(obter_db)):
    _tela_vista(db)
    base = whatsapp_leads.status()
    numeros = [{"id": c.id, "nome": c.nome, "minha": c.dono_id == usuario.id,
                "conectado": bool(conexoes.situacao(c.id, base).get("conectado"))} for c in conexoes.acessiveis(db, usuario)]
    chave = _chave(telefone) if telefone else ""
    # os números da pessoa e os removidos com histórico deste contato (só para ler, 07/12/2026)
    ids = [n["id"] for n in numeros] + _removidos_da_conversa(db, usuario, chave)
    # Sem o número (o "Ver conversa" das Oportunidades) ou com um que a pessoa não vê: abre pelo número em que a
    # conversa com o contato está (a mensagem mais recente); sem conversa, pelo número padrão
    inicial = numero if numero in ids else (_numero_da_conversa(db, chave, ids) or _numero_padrao(db, usuario, chave))
    db.commit()
    return tela(request, "conversas.html", {"telefone_inicial": chave, "ponte": config.WHATSAPP_PONTE,
                                            "numeros": numeros, "numero_inicial": inicial,
                                            "numero_em_uso": _numero_padrao(db, usuario)})


@rotas.get("/conversas/api/lista")
def lista(busca: str = "", numero: str = "", marca: str = "", nao_lidas: str = "", sai_por: str = "",
          usuario: Usuario = Depends(exige("conversas.ver")), db: Session = Depends(obter_db)):
    _tela_vista(db)
    numeros = _numeros(db, usuario, numero)
    # o aviso do alto: o número escolhido em cima da lista ou, na mensagem nova, o número por onde ela sai (sai_por)
    situacao = _situacao(db, numero or (sai_por if sai_por in numeros else _numero_padrao(db, usuario)))
    so_nao_lidas = nao_lidas == "1"  # filtro "Não lidas", como no WhatsApp (23/11/2026)
    # Nenhuma mensagem nova (de nenhum número), nada lido e nenhum nome mudado desde a última vez: a lista é a mesma e
    # não é refeita (é a consulta mais pesada da tela). O maior id vem do índice principal, sem passar pelas mensagens.
    ultima = db.execute(select(func.max(MensagemWhatsApp.id)).execution_options(sem_filtro_de_ar=True)).scalar()
    atual = _marca(ultima, ler_config(db, VERSAO), sorted(numeros), busca.strip(), numero, so_nao_lidas)
    if marca and marca == atual:
        return JSONResponse({"igual": True, "marca": atual, "situacao": situacao})
    nomes_numeros = {c.id: c.nome for c in conexoes.todas(db)}
    nao_lidas_da_conversa = func.sum(((MensagemWhatsApp.direcao == "entrada") & MensagemWhatsApp.lida.is_(False))
                                     .cast(MensagemWhatsApp.id.type))
    # Uma linha por contato e número, a conversa mais recente primeiro (pela data da mensagem)
    consulta = (select(MensagemWhatsApp.conexao, MensagemWhatsApp.telefone,
                       func.max(MensagemWhatsApp.criado_em).label("ultima_em"), nao_lidas_da_conversa.label("nao_lidas"))
                .where(MensagemWhatsApp.conexao.in_(numeros or [""]))
                .group_by(MensagemWhatsApp.conexao, MensagemWhatsApp.telefone)
                .order_by(func.max(MensagemWhatsApp.criado_em).desc()).limit(200))
    if so_nao_lidas:  # só as conversas com recebida não lida (pelo índice das não lidas, sem passar por todas)
        com_nao_lidas = select(MensagemWhatsApp.telefone).where(
            MensagemWhatsApp.conexao.in_(numeros or [""]), MensagemWhatsApp.direcao == "entrada",
            MensagemWhatsApp.lida == False)  # noqa: E712
        consulta = consulta.where(MensagemWhatsApp.telefone.in_(com_nao_lidas)).having(nao_lidas_da_conversa > 0)
    termo = busca.strip()
    if termo:
        filtros = [MensagemWhatsApp.nome.ilike(f"%{termo}%"),
                   MensagemWhatsApp.telefone.in_(select(ContatoWhatsApp.telefone)
                                                 .where(ContatoWhatsApp.nome.ilike(f"%{termo}%")))]
        if util.so_digitos(termo):
            filtros.append(MensagemWhatsApp.telefone.like(f"%{util.so_digitos(termo)}%"))
            if util.com_nono_digito(termo):  # número completo digitado sem o 9: acha a conversa (guardada com o 9)
                filtros.append(MensagemWhatsApp.telefone == util.com_nono_digito(termo))
        consulta = consulta.where(or_(*filtros))
    resultado = []
    escolhidos = _nomes_escolhidos(db)
    linhas = db.execute(consulta).all()
    # A última mensagem e o último nome de todas as conversas da lista em 2 consultas (antes eram 1 ou 2 por conversa,
    # a cada 4 s com a tela aberta: 400 mil consultas em 3 semanas, 14/11/2026)
    ultimas = _ultimas_mensagens(db, {c for c, *_ in linhas}, {t for _, t, *_ in linhas})
    nomes = _ultimos_nomes(db, {t for _, t, *_ in linhas})
    for conexao, telefone, _ultima_em, nao_lidas in linhas:
        m = ultimas.get((conexao, telefone))
        if m is None:
            continue
        nome = escolhidos.get(m.telefone) or m.nome or nomes.get(m.telefone, "")
        resultado.append({"telefone": m.telefone, "telefone_formatado": util.formatar_telefone(m.telefone),
                          "numero": conexao, "numero_nome": nomes_numeros.get(conexao, conexao),
                          "nome": nome, "ultima": (APAGADA if m.direcao == "saida" else APAGADA_PELO_CONTATO)
                          if m.apagada_em else m.texto[:120],
                          "ultima_direcao": m.direcao, "ultima_apagada": bool(m.apagada_em),
                          "quando": _quando_curto(m.criado_em), "nao_lidas": int(nao_lidas or 0)})
    return JSONResponse({"conversas": resultado, "situacao": situacao, "varios_numeros": len(_numeros(db, usuario)) > 1,
                         "marca": atual,
                         # o número vermelho do menu (23/11/2026): abriu a conversa, ele baixa sem recarregar a tela
                         "nao_lidas_total": conexoes.mensagens_nao_lidas(db, usuario)})


def _ultimas_mensagens(db: Session, conexoes_: set, telefones: set) -> dict:
    """{(conexão, telefone): a última mensagem} numa consulta só, só com o que a lista mostra (texto até 120)."""
    if not telefones:
        return {}
    ordem = func.row_number().over(partition_by=(MensagemWhatsApp.conexao, MensagemWhatsApp.telefone),
                                   order_by=(MensagemWhatsApp.criado_em.desc(), MensagemWhatsApp.id.desc())).label("n")
    sub = (select(MensagemWhatsApp.conexao, MensagemWhatsApp.telefone, MensagemWhatsApp.nome,
                  func.substr(MensagemWhatsApp.texto, 1, 120).label("texto"), MensagemWhatsApp.direcao,
                  MensagemWhatsApp.criado_em, MensagemWhatsApp.apagada_em, ordem)
           .where(MensagemWhatsApp.conexao.in_(conexoes_), MensagemWhatsApp.telefone.in_(telefones)).subquery())
    return {(r.conexao, r.telefone): r for r in db.execute(select(sub).where(sub.c.n == 1)).all()}


def _ultimos_nomes(db: Session, telefones: set) -> dict:
    """{telefone: o último nome que veio do WhatsApp}, numa consulta só."""
    if not telefones:
        return {}
    ordem = func.row_number().over(partition_by=MensagemWhatsApp.telefone,
                                   order_by=MensagemWhatsApp.id.desc()).label("n")
    sub = (select(MensagemWhatsApp.telefone, MensagemWhatsApp.nome, ordem)
           .where(MensagemWhatsApp.telefone.in_(telefones), MensagemWhatsApp.nome != "").subquery())
    return {t: n for t, n, _ in db.execute(select(sub).where(sub.c.n == 1)).all()}


def _quando_curto(momento) -> str:
    """Como no WhatsApp: hora (hoje), "Ontem" ou a data."""
    hoje = agora().date()
    if momento.date() == hoje:
        return momento.strftime("%H:%M")
    if (hoje - momento.date()).days == 1:
        return "Ontem"
    return momento.strftime("%d/%m/%y")


def _situacao(db: Session, numero: str) -> dict:
    s = conexoes.situacao(numero) if numero else {"disponivel": True, "conectado": False}
    return {"disponivel": bool(s.get("disponivel")), "conectado": bool(s.get("conectado")), "erro": s.get("erro", ""),
            "sem_numero": not numero, "teste": s.get("tipo") == "teste"}


def _lead_da_conversa(db: Session, chave: str, numero: str):
    """O lead deste contato na marca do número da conversa; sem um nela, o que a pessoa vê. O Admin Master fora das
    marcas vê os números e os leads de todas, e a mesma empresa pode ser lead de duas (22/12/2026)."""
    return sdr.lead_pelo_telefone(db, chave, _marca_da_conversa(db, chave, numero)) or sdr.lead_pelo_telefone(db, chave)


def _marca_da_conversa(db: Session, chave: str, numero: str) -> int | None:
    """A marca do número. A do que já saiu do sistema é a das mensagens que ficaram."""
    return sdr.ar_da_conexao(db, numero) or db.execute(select(MensagemWhatsApp.tenant_id).where(
        MensagemWhatsApp.telefone == chave, MensagemWhatsApp.conexao == numero)
        .order_by(MensagemWhatsApp.id.desc()).limit(1)).scalar()


@rotas.get("/conversas/api/conversa/{telefone}")
def conversa(telefone: str, numero: str = "", marca: str = "", usuario: Usuario = Depends(exige("conversas.ver")),
             db: Session = Depends(obter_db)):
    _tela_vista(db)
    chave = _chave(telefone)
    removidos = _removidos_da_conversa(db, usuario, chave)  # só o histórico (07/12/2026)
    numeros = _numeros(db, usuario) + removidos
    # sem número (ou com um que a pessoa não vê): o da conversa com o contato, senão o padrão
    numero = numero if numero in numeros else (_numero_da_conversa(db, chave, numeros)
                                               or _numero_padrao(db, usuario, chave))
    if not numero:
        return JSONResponse({"erro": "Você ainda não tem número de WhatsApp. Conecte em WhatsApp > Meu WhatsApp."},
                            status_code=403)
    removido = numero in removidos
    situacao = ({"disponivel": True, "conectado": False, "erro": "", "sem_numero": False, "removido": True}
                if removido else _situacao(db, numero))
    da_conversa = (MensagemWhatsApp.telefone == chave, MensagemWhatsApp.conexao == numero)
    # Primeiro só o que muda: as 30 mensagens mais novas (id e status, sem o texto) e o que está saindo agora. A conversa
    # inteira (até 300 mensagens, com o texto) só vai quando algo mudou: numa conversa longa eram ~60 KB a cada 5 s.
    recentes = db.execute(select(MensagemWhatsApp.id, MensagemWhatsApp.status, MensagemWhatsApp.direcao,
                                 MensagemWhatsApp.lida, MensagemWhatsApp.entregue_em, MensagemWhatsApp.visualizada_em,
                                 MensagemWhatsApp.apagada_em, MensagemWhatsApp.anexo)
                          .where(*da_conversa).order_by(MensagemWhatsApp.id.desc()).limit(30)).all()
    pendentes = [p for p in db.execute(select(PonteWhatsApp).where(
        PonteWhatsApp.manual.is_(True), PonteWhatsApp.conexao == numero,
        PonteWhatsApp.status.in_(["aguardando", "retirada"])).order_by(PonteWhatsApp.id)).scalars().all()
        if _chave(p.telefone) == chave]
    # o contato recebeu ou leu (✓✓), a mensagem foi apagada ou a foto/o áudio chegou: também muda a marca, e a conversa
    # aberta se redesenha
    atual = _marca(chave, numero, [(r.id, r.status, bool(r.entregue_em), bool(r.visualizada_em), bool(r.apagada_em),
                                    r.anexo) for r in recentes], [p.id for p in pendentes])
    igual = bool(marca) and marca == atual
    if not igual or any(r.direcao == "entrada" and not r.lida for r in recentes):
        _marcar_lidas(db, da_conversa)
    if igual:
        return JSONResponse({"igual": True, "marca": atual, "situacao": situacao})
    mensagens = list(db.execute(select(MensagemWhatsApp.id, MensagemWhatsApp.id_wl, MensagemWhatsApp.direcao,
                                       MensagemWhatsApp.texto, MensagemWhatsApp.status, MensagemWhatsApp.erro,
                                       MensagemWhatsApp.origem, MensagemWhatsApp.nome, MensagemWhatsApp.criado_em,
                                       MensagemWhatsApp.entregue_em, MensagemWhatsApp.visualizada_em,
                                       MensagemWhatsApp.apagada_em, MensagemWhatsApp.apagada_por_id,
                                       MensagemWhatsApp.anexo).where(*da_conversa)
                                .order_by(MensagemWhatsApp.criado_em.desc(), MensagemWhatsApp.id.desc())
                                .limit(300)).all())[::-1]
    lead = _lead_da_conversa(db, chave, numero)
    escolhido = db.get(ContatoWhatsApp, chave)
    nome = (escolhido.nome if escolhido and escolhido.nome else "") \
        or next((m.nome for m in reversed(mensagens) if m.nome), "") or (lead.responsavel or lead.empresa if lead else "")
    # "Apagar para todos" (24/11/2026): quem responde pelas Conversas, nas mensagens que ainda dá para apagar (pelo
    # número removido nada sai, nem o pedido para apagar)
    pode_apagar = autorizacao.pode(usuario, "conversas.enviar") and config.WHATSAPP_PONTE and not removido
    ids_apagaram = {m.apagada_por_id for m in mensagens if m.apagada_por_id}
    quem_apagou = dict(db.execute(select(Usuario.id, Usuario.nome).where(Usuario.id.in_(ids_apagaram))).all()) \
        if ids_apagaram else {}
    com_nome = [m.id_wl for m in mensagens if m.anexo == "documento"]  # o nome do arquivo mandado pela tela
    nomes_anexos = dict(db.execute(select(AnexoWhatsApp.id_wl, AnexoWhatsApp.nome)
                                   .where(AnexoWhatsApp.id_wl.in_(com_nome))).all()) if com_nome else {}
    ids_arquivos = [p.arquivo_id for p in pendentes if p.arquivo_id]  # saindo agora, com arquivo
    nomes_arquivos = dict(db.execute(select(ArquivoEnvio.id, ArquivoEnvio.nome)
                                     .where(ArquivoEnvio.id.in_(ids_arquivos))).all()) if ids_arquivos else {}
    return JSONResponse({
        "telefone": chave, "telefone_formatado": util.formatar_telefone(chave), "nome": nome, "numero": numero,
        "mensagens": [{"id": m.id, "direcao": m.direcao, "texto": m.texto, "status": m.status, "erro": m.erro,
                       "origem": m.origem, "quando": m.criado_em.strftime("%d/%m %H:%M"),
                       "dia": m.criado_em.strftime("%Y-%m-%d"), "hora": m.criado_em.strftime("%H:%M"),
                       # "Dados da mensagem" (23/11/2026): quando o contato recebeu e quando leu
                       "entregue": util.quando_extenso(m.entregue_em), "lida": util.quando_extenso(m.visualizada_em),
                       "apagada": util.quando_extenso(m.apagada_em),
                       "apagada_por": quem_apagou.get(m.apagada_por_id, ""),
                       # a foto (ou figurinha) e o áudio dentro da mensagem (24/11/2026)
                       "anexo": m.anexo or "", "anexo_url": f"/conversas/anexo/{m.id}" if m.anexo else "",
                       "anexo_nome": nomes_anexos.get(m.id_wl, "") if m.anexo == "documento" else "",
                       "pode_apagar": bool(pode_apagar) and not _motivo_para_nao_apagar(m)}
                      for m in mensagens],
        "enviando": [{"texto": p.texto, "quando": p.criado_em.strftime("%d/%m %H:%M"),
                      "dia": p.criado_em.strftime("%Y-%m-%d"), "hora": p.criado_em.strftime("%H:%M"),
                      "arquivo": nomes_arquivos.get(p.arquivo_id, "") if p.arquivo_id else ""} for p in pendentes],
        "lead": {"id": lead.id, "empresa": lead.empresa, "status": lead.status, "opt_out": lead.opt_out}
        if lead and pode_ver(usuario, lead) else None,
        # o mesmo contato também conversou por outro número da pessoa: a tela avisa e abre a de lá (24/11/2026)
        "outros_numeros": _outros_numeros(db, chave, numeros, numero),
        # e pelo número oficial (API da Meta), cuja conversa fica na tela API Oficial (27/11/2026, pedido da Maria: o
        # "Ver conversa" de um "Quero renovar" abria aqui, vazio)
        "no_oficial": _conversou_pelo_oficial(db, usuario, chave),
        # número removido do sistema (07/12/2026): só o histórico; a tela avisa e leva ao número para responder
        "removido": removido,
        "nomes_removidos": {n: _nome_do_removido(db, n) for n in removidos},
        "responder_pelo": _numero_padrao(db, usuario, ar=db.execute(
            select(MensagemWhatsApp.tenant_id).where(*da_conversa).limit(1)).scalar()) if removido else "",
        "situacao": situacao,
        "marca": atual,
    })


@rotas.get("/conversas/api/memoria/{telefone}")
def memoria_da_conversa(request: Request, telefone: str, numero: str = "", usuario: Usuario = Depends(exige("conversas.ver")),
                        db: Session = Depends(obter_db)):
    """A faixa em cima da conversa: em que ponto ela está, a próxima ação e a sugestão de mensagem. Só do lead da marca do
    número aberto, para quem vê o lead ou as respostas da equipe (Oportunidades)."""
    chave, nada = _chave(telefone), HTMLResponse("")
    removido = numero in _removidos_da_conversa(db, usuario, chave)
    if not removido and numero not in _numeros(db, usuario):
        return nada
    lead = sdr.lead_pelo_telefone(db, chave, _marca_da_conversa(db, chave, numero))
    abre = lead is not None and autorizacao.pode(usuario, "leads.ver", lead)
    if lead is None or lead.opt_out or not (abre or autorizacao.pode(usuario, "oportunidades.ver")):
        return nada
    v = memoria.visao(db, usuario, lead)
    if v is None or not (v["lida"] or v["fatos"] or v["retorno"] or v["acao"]):
        return nada
    return pedaco(request, "_memoria_conversa.html", {
        "lead": lead, "v": v, "abre_ficha": abre,
        "pode_escrever": not removido and autorizacao.pode(usuario, "conversas.enviar")})


def linha_do_envio(texto: str, arquivo: str = "") -> str:
    """O que se manda por esta tela, na linha do tempo do lead. Se não sair, é por este texto que se acha a linha, e o lead
    dela (rotas/api.py, _na_ficha_do_lead)."""
    if arquivo:
        return f"Arquivo enviado pela tela Conversas: {arquivo}" + (f" ({texto[:300]})" if texto else "")
    return f"Mensagem enviada pela tela Conversas: {texto[:300]}"


@rotas.post("/conversas/api/enviar", dependencies=[Depends(verificar_csrf)])
async def enviar(request: Request, usuario: Usuario = Depends(exige("conversas.enviar")), db: Session = Depends(obter_db)):
    dados = await request.json()
    texto = str(dados.get("texto", "")).strip()
    chave = util.com_nono_digito(str(dados.get("telefone", "")))
    if not chave:
        return JSONResponse({"erro": "Digite um celular com DDD, por exemplo (81) 99999-0000."}, status_code=400)
    if not texto:
        return JSONResponse({"erro": "Escreva a mensagem."}, status_code=400)
    if not config.WHATSAPP_PONTE:
        return JSONResponse({"erro": "Neste computador, use a tela Conversas do próprio WhatsApp Leads."}, status_code=400)
    numero = str(dados.get("numero") or "") or _numero_padrao(db, usuario, chave)
    lead = _lead_da_conversa(db, chave, numero)
    if lead and lead.opt_out:
        return JSONResponse({"erro": "Este contato pediu para não receber mensagens (opt-out)."}, status_code=409)
    nome = str(dados.get("nome", "")).strip()[:200] or (lead.responsavel or lead.empresa if lead else "")
    if numero not in _numeros(db, usuario):
        return JSONResponse({"erro": _sem_numero_para_enviar(db, numero)}, status_code=403)
    try:
        whatsapp_leads.enviar("55" + chave, nome, texto, db=db, manual=True, usuario_id=usuario.id, conexao=numero)
    except whatsapp_leads.ErroWhatsAppLeads as erro:
        return JSONResponse({"erro": str(erro)}, status_code=409)
    if lead:
        historico(db, lead.id, "whatsapp", linha_do_envio(texto), usuario, canal="whatsapp")
    if str(dados.get("nome", "")).strip() and not db.get(ContatoWhatsApp, chave):
        _salvar_nome(db, chave, str(dados["nome"]), usuario)  # nome digitado na "Nova mensagem" (se for desta AR)
    db.commit()
    aviso = "" if conexoes.situacao(numero).get("conectado") else "O celular está desconectado: a mensagem sai quando conectar."
    return {"ok": True, "telefone": chave, "numero": numero, "aviso": aviso}


@rotas.post("/conversas/api/nome", dependencies=[Depends(verificar_csrf)])
async def editar_nome(request: Request, usuario: Usuario = Depends(exige("conversas.enviar")), db: Session = Depends(obter_db)):
    """Editar o nome do contato (vale na tela Conversas e no WhatsApp Leads)."""
    dados = await request.json()
    chave = _chave(str(dados.get("telefone", "")))
    nome = str(dados.get("nome", "")).strip()
    if not chave:
        return JSONResponse({"erro": "Contato sem telefone."}, status_code=400)
    if not nome:
        return JSONResponse({"erro": "Digite o nome do contato."}, status_code=400)
    if not _salvar_nome(db, chave, nome, usuario):
        return JSONResponse({"erro": "Este telefone já tem um nome guardado por outra AR."}, status_code=409)
    db.commit()
    return {"ok": True, "nome": nome[:200]}


EXTENSOES_DO_ANEXO = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif",
                      "audio/mpeg": "mp3", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/aac": "aac"}


def _em_partes(request: Request, dados: bytes, tipo: str, cabecalhos: dict) -> Response:
    """O arquivo inteiro ou só o pedaço pedido (cabeçalho Range): o Safari do iPhone pede o áudio aos pedaços e não
    toca se a resposta vier sempre inteira."""
    total = len(dados)
    faixa = re.fullmatch(r"bytes=(\d*)-(\d*)", (request.headers.get("range") or "").strip())
    if not faixa or not (faixa.group(1) or faixa.group(2)):
        return Response(dados, media_type=tipo, headers=cabecalhos)
    if faixa.group(1):
        inicio = int(faixa.group(1))
        fim = min(int(faixa.group(2)), total - 1) if faixa.group(2) else total - 1
    else:  # "bytes=-500": os últimos 500
        inicio, fim = max(total - int(faixa.group(2)), 0), total - 1
    if inicio >= total or inicio > fim:
        return Response(status_code=416, headers={**cabecalhos, "Content-Range": f"bytes */{total}"})
    return Response(dados[inicio:fim + 1], status_code=206, media_type=tipo,
                    headers={**cabecalhos, "Content-Range": f"bytes {inicio}-{fim}/{total}"})


@rotas.get("/conversas/anexo/{mid}")
def anexo_da_mensagem(mid: int, request: Request, usuario: Usuario = Depends(exige("conversas.ver")),
                      db: Session = Depends(obter_db)):
    """A foto (ou figurinha), o áudio e o arquivo mandado pela tela (24/11/2026): dentro da conversa e, com um clique,
    inteiro numa aba nova (o PDF abre; Word, planilha e outros são baixados). Só nos números cujas conversas a pessoa
    vê (como a conversa), também no histórico de um número removido (07/12/2026)."""
    m = db.execute(select(MensagemWhatsApp).where(MensagemWhatsApp.id == mid)).scalars().first()
    if m is None or not m.anexo or not _pode_ver_numero(db, usuario, m.conexao):
        return JSONResponse({"erro": "Arquivo não encontrado."}, status_code=404)
    anexo = db.execute(select(AnexoWhatsApp).where(AnexoWhatsApp.id_wl == m.id_wl)
                       .options(undefer(AnexoWhatsApp.dados))).scalars().first()
    if anexo is None or not anexo.dados:
        return JSONResponse({"erro": "Arquivo não encontrado."}, status_code=404)
    nome = anexo.nome or f"whatsapp-{mid}.{EXTENSOES_DO_ANEXO.get(anexo.tipo, 'bin')}"
    abre = tipo_de_anexo(anexo.tipo) != "documento" or anexo.tipo in ABRE_NO_NAVEGADOR
    simples = re.sub(r"[^A-Za-z0-9._ -]", "_", nome)  # o nome com acento vai no filename* (RFC 6266)
    return _em_partes(request, anexo.dados, anexo.tipo or "application/octet-stream", {
        "Cache-Control": "private, max-age=86400", "Accept-Ranges": "bytes", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"{'inline' if abre else 'attachment'}; filename=\"{simples}\"; "
                               f"filename*=UTF-8''{quote(nome)}"})


async def _receber_o_arquivo(request: Request) -> None:
    """Recebe o arquivo inteiro antes de o pedido entrar na fila das telas e pegar a conexão do banco (obter_db). Quando ele
    parava no meio, com a internet do celular caindo, o lugar na fila ficava preso (25/12/2026). Sem login, nem recebe."""
    if request.session.get("usuario_id"):
        await request.form()


@rotas.post("/conversas/api/enviar-arquivo", dependencies=[Depends(verificar_csrf), Depends(_receber_o_arquivo)])
async def enviar_arquivo(request: Request, usuario: Usuario = Depends(exige("conversas.enviar")),
                         db: Session = Depends(obter_db)):
    """O 📎 da tela (pedido da Maria em 24/11/2026: "dê também a possibilidade de enviar arquivos"): o arquivo vai com o
    texto como legenda. Foto sai como foto; PDF, Word, planilha, áudio, vídeo e os outros, como documento, com o nome.
    Até 15 MB e só os tipos de TIPOS_DE_ARQUIVO. As mesmas regras do envio de texto: números que a pessoa vê, SAIR."""
    form = await request.form()  # já recebido (_receber_o_arquivo)
    arquivo = form.get("arquivo")
    if arquivo is None or not hasattr(arquivo, "read"):
        return JSONResponse({"erro": "Escolha o arquivo."}, status_code=400)
    nome = _nome_do_arquivo(getattr(arquivo, "filename", "") or "")
    tipo = TIPOS_DE_ARQUIVO.get(PurePosixPath(nome).suffix.lower())
    if not tipo:
        return JSONResponse({"erro": "Esse tipo de arquivo não pode ser enviado. Mande PDF, foto (JPG, PNG), Word, "
                                     "Excel, PowerPoint, texto, XML, ZIP, áudio ou vídeo MP4."}, status_code=415)
    dados = await arquivo.read(MAXIMO_ARQUIVO + 1)
    if not dados:
        return JSONResponse({"erro": "O arquivo está vazio."}, status_code=400)
    if len(dados) > MAXIMO_ARQUIVO:
        return JSONResponse({"erro": "O arquivo passa de 15 MB. Mande um arquivo menor."}, status_code=413)
    texto = str(form.get("texto") or "").strip()
    chave = util.com_nono_digito(str(form.get("telefone") or ""))
    if not chave:
        return JSONResponse({"erro": "Digite um celular com DDD, por exemplo (81) 99999-0000."}, status_code=400)
    if not config.WHATSAPP_PONTE:
        return JSONResponse({"erro": "Neste computador, use a tela Conversas do próprio WhatsApp Leads."}, status_code=400)
    numero = str(form.get("numero") or "") or _numero_padrao(db, usuario, chave)
    lead = _lead_da_conversa(db, chave, numero)
    if lead and lead.opt_out:
        return JSONResponse({"erro": "Este contato pediu para não receber mensagens (opt-out)."}, status_code=409)
    digitado = str(form.get("nome") or "").strip()
    contato = digitado[:200] or (lead.responsavel or lead.empresa if lead else "")
    if numero not in _numeros(db, usuario):
        return JSONResponse({"erro": _sem_numero_para_enviar(db, numero)}, status_code=403)
    guardado = ArquivoEnvio(nome=nome, tipo=tipo, dados=dados, tamanho=len(dados), usuario_id=usuario.id,
                            hash=hashlib.sha256(dados).hexdigest())
    db.add(guardado)
    db.flush()
    try:
        whatsapp_leads.enviar("55" + chave, contato, texto, db=db, manual=True, usuario_id=usuario.id, conexao=numero,
                              arquivo_id=guardado.id)
    except whatsapp_leads.ErroWhatsAppLeads as erro:
        db.rollback()
        return JSONResponse({"erro": str(erro)}, status_code=409)
    if lead:
        historico(db, lead.id, "whatsapp", linha_do_envio(texto, nome), usuario, canal="whatsapp")
    if digitado and not db.get(ContatoWhatsApp, chave):
        _salvar_nome(db, chave, digitado, usuario)  # nome digitado na "Nova mensagem" (se for desta AR)
    db.commit()
    aviso = "" if conexoes.situacao(numero).get("conectado") else "O celular está desconectado: o arquivo sai quando conectar."
    return {"ok": True, "telefone": chave, "numero": numero, "aviso": aviso}


@rotas.post("/conversas/api/mensagem/{mid}/apagar", dependencies=[Depends(verificar_csrf)])
def apagar_para_todos(mid: int, request: Request, usuario: Usuario = Depends(exige("conversas.enviar")),
                      db: Session = Depends(obter_db)):
    """"Apagar para todos", como no WhatsApp (pedido da Maria em 24/11/2026: "suba a opção de apagar mensagem"): a
    mensagem que saiu some do WhatsApp do contato. Pode quem responde pelas Conversas, nos números que vê (os mesmos do
    envio). O pedido vai para o WhatsApp Leads pela ponte; a tela acompanha em /conversas/api/apagar/{pedido}."""
    m = db.execute(select(MensagemWhatsApp).where(MensagemWhatsApp.id == mid)).scalars().first()
    if m is None or m.conexao not in _numeros(db, usuario):
        return JSONResponse({"erro": "Mensagem não encontrada."}, status_code=404)
    motivo = _motivo_para_nao_apagar(m)
    if motivo:
        return JSONResponse({"erro": motivo}, status_code=409)
    if not config.WHATSAPP_PONTE:
        return JSONResponse({"erro": "Neste computador, use a tela Conversas do próprio WhatsApp Leads."}, status_code=400)
    pedido = ComandoWhatsApp(acao="apagar_mensagem", usuario_id=usuario.id,
                             dados=json.dumps({"conexao": m.conexao, "id_wl": m.id_wl}))
    db.add(pedido)
    db.flush()
    registrar_log(db, usuario, "apagou_mensagem_whatsapp", "mensagem_whatsapp", m.id,
                  f"Apagar para todos (Conversas): mensagem de {m.criado_em:%d/%m %H:%M} para {m.telefone}, "
                  f"pelo número {m.conexao}", request, modulo="Conversas")
    db.commit()
    return {"ok": True, "pedido": pedido.id}


@rotas.get("/conversas/api/apagar/{pedido}")
def situacao_do_apagar(pedido: int, usuario: Usuario = Depends(exige("conversas.enviar")),
                       db: Session = Depends(obter_db)):
    """Como está o "Apagar para todos" que a pessoa pediu: esperando o WhatsApp Leads, apagada ou erro (com o motivo)."""
    c = db.execute(select(ComandoWhatsApp).where(ComandoWhatsApp.id == pedido)).scalars().first()
    if c is None or c.acao != "apagar_mensagem" or c.usuario_id != usuario.id:
        return JSONResponse({"erro": "Pedido não encontrado."}, status_code=404)
    return {"situacao": {"feito": "apagada", "erro": "erro"}.get(c.status, "esperando"), "erro": c.erro or ""}


@rotas.post("/conversas/api/apagar-conversa", dependencies=[Depends(verificar_csrf)])
async def apagar_conversa(request: Request, usuario: Usuario = Depends(exige("conversas.apagar")),
                          db: Session = Depends(obter_db)):
    """"Apagar conversa" (pedido da Maria em 25/11/2026): as mensagens com o contato pelo número saem do sistema para
    toda a equipe, com as fotos, os áudios e os arquivos, e o WhatsApp Leads apaga a cópia de lá (comando
    "apagar_conversa", até a última mensagem que veio de lá: a que chegar depois fica). A mensagem que ainda está saindo
    (na fila) fica. Só nos números que a pessoa vê. No WhatsApp do contato e no celular do número nada muda."""
    dados = await request.json()
    chave = _chave(str(dados.get("telefone", "")))
    numero = str(dados.get("numero") or "")
    if not chave or numero not in _numeros(db, usuario):
        return JSONResponse({"erro": "Conversa não encontrada."}, status_code=404)
    if not config.WHATSAPP_PONTE:
        return JSONResponse({"erro": "Neste computador, use a tela Conversas do próprio WhatsApp Leads."}, status_code=400)
    linhas = db.execute(select(MensagemWhatsApp.id, MensagemWhatsApp.id_wl, MensagemWhatsApp.status)
                        .where(MensagemWhatsApp.telefone == chave, MensagemWhatsApp.conexao == numero)).all()
    apagar = [r for r in linhas if r.status != "na_fila"]  # a que ainda está saindo fica (e aparece quando sair)
    if not apagar:
        return JSONResponse({"erro": "Esta conversa não tem mensagens para apagar."}, status_code=409)
    ids_wl = [r.id_wl for r in apagar]
    db.execute(delete(AnexoWhatsApp).where(AnexoWhatsApp.id_wl.in_(ids_wl)).execution_options(synchronize_session=False))
    db.execute(delete(MensagemWhatsApp).where(MensagemWhatsApp.id.in_([r.id for r in apagar]))
               .execution_options(synchronize_session=False))
    db.add(ComandoWhatsApp(acao="apagar_conversa", usuario_id=usuario.id, dados=json.dumps(
        {"telefone": "55" + chave if len(chave) in (10, 11) else chave, "conexao": numero, "ate_id": max(ids_wl)})))
    conexao = db.get(conexoes.ConexaoWhatsApp, numero)
    nome_numero = conexao.nome if conexao and conexao.nome else numero
    registrar_log(db, usuario, "apagou_conversa_whatsapp", "conversa_whatsapp", None,
                  f"Apagar conversa (Conversas): {len(apagar)} mensagens com {chave}, pelo número {nome_numero}",
                  request, modulo="Conversas")
    lead = _lead_da_conversa(db, chave, numero)
    if lead:  # a ficha do lead conta por que a conversa sumiu (sem o conteúdo)
        historico(db, lead.id, "whatsapp", f"Conversa do WhatsApp apagada na tela Conversas ({len(apagar)} mensagens, "
                                           f"pelo número {nome_numero}).", usuario, canal="whatsapp")
        if (sdr.ar_da_conexao(db, numero) or lead.tenant_id) == lead.tenant_id:  # a de outra marca não ensinou nada sobre ele
            memoria.esquecer_conversa(db, lead)  # o resumo e as anotações da IA saíram dela
    _mudou(db)  # as listas abertas (desta e de outras pessoas) tiram a conversa
    db.commit()
    return {"ok": True, "apagadas": len(apagar), "ficaram": len(linhas) - len(apagar)}
