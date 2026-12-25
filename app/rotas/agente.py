"""SDR Core, o agente do balão (app/agente.py): a tela /agente e os endereços que o balão chama (static/agente.js).
Pedido da Maria em 23/12/2026. Quem usa: `agente.usar`; nome, saudação, opções prontas e instruções da marca:
`agente.configurar`; limites de perguntas: só o Admin Master."""

import json

from fastapi import APIRouter, Body, Depends, Form, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import agente, autorizacao, isolamento, memoria
from ..banco import gravar_config_da_ar, obter_db
from ..modelos import Usuario
from ..seguranca import SemPermissao, diferencas, registrar_log, verificar_csrf
from ..web import avisar, tela, voltar

rotas = APIRouter()
usar = autorizacao.exige("agente.usar")
configurar = autorizacao.exige("agente.configurar")

FORA_DE_UMA_MARCA = "Entre numa marca pelo Painel master para usar o agente."
OUTRA_MARCA = "Você mudou de marca em outra aba. Recarregue a página para continuar."


def _marca(db: Session) -> int | None:
    """A marca desta sessão (a da pessoa ou a em que o Admin Master entrou). Nunca vem do navegador."""
    ar = isolamento.ar_da_sessao(db)
    return ar if ar and ar > 0 else None


def _aberta_em_outra_marca(da_tela, ar: int | None) -> bool:
    """A tela foi aberta em outra marca: o Admin Master trocou de marca em outra aba ou a entrada dele venceu (2 h). O
    que vem do navegador só é comparado, nunca escolhe a marca."""
    return str(da_tela) != str(ar or 0)


def marca_da_tela(request: Request, _usuario: Usuario = Depends(usar), db: Session = Depends(obter_db)) -> int | None:
    """A marca desta sessão, para tudo o que o balão pede. Ele manda junto a marca em que a tela foi aberta (X-Marca): se
    não for a mesma, nada é lido nem escrito."""
    ar = _marca(db)
    if _aberta_em_outra_marca(request.headers.get("x-marca"), ar):
        raise SemPermissao(OUTRA_MARCA)
    return ar


def _numero(valor) -> int | None:
    """Um id que veio do navegador (o PostgreSQL recusa o que não cabe numa coluna de número)."""
    texto = str(valor or "")
    return int(texto) if texto.isdecimal() and 0 < int(texto) < 2**31 else None


def _erro(texto: str, codigo: int) -> JSONResponse:
    return JSONResponse({"erro": texto}, status_code=codigo)


@rotas.get("/agente")
def pagina(request: Request, usuario: Usuario = Depends(usar), db: Session = Depends(obter_db)):
    ar, dados = _marca(db), {}
    if ar and autorizacao.pode(usuario, "agente.configurar"):
        por_mes, por_dia = agente.limites(db, ar)
        dados = {"ajustes": agente.ajustes_da_marca(db, ar), "usadas": agente.usadas_no_mes(db, ar), "por_mes": por_mes,
                 "por_dia": por_dia, "leituras_por_dia": memoria.limite_do_dia(db, ar),
                 "lidas_hoje": memoria.lidas_hoje(db, ar),
                 "custo": agente.custo_do_mes(db, ar) + memoria.custo_do_mes(db, ar) if usuario.master else None,
                 "notas": agente.notas_da_marca(db, ar), "nomes_dos_motivos": {
                     codigo: nome for lado in agente.MOTIVOS_DA_NOTA.values() for codigo, nome in lado.items()},
                 "nome_padrao": agente.NOME, "letras_das_instrucoes": agente.LETRAS_DAS_INSTRUCOES,
                 "quantos_atalhos": agente.ATALHOS_DA_MARCA, "dias_guarda": agente.DIAS_GUARDA}
    return tela(request, "agente.html", dados)


@rotas.post("/agente/configurar", dependencies=[Depends(verificar_csrf)])
def salvar(request: Request, da_tela: str = Form("", alias="marca"), nome: str = Form(""), saudacao: str = Form(""),
           atalho: list[str] = Form([]), instrucoes: str = Form(""), limite_mes: str = Form(""), limite_dia: str = Form(""),
           limite_memoria: str = Form(""), usuario: Usuario = Depends(configurar), db: Session = Depends(obter_db)):
    ar = _marca(db)
    if ar is None:
        avisar(request, FORA_DE_UMA_MARCA, "alerta")
        return voltar("/agente")
    if _aberta_em_outra_marca(da_tela, ar):
        avisar(request, "Nada foi salvo: esta tela tinha sido aberta em outra marca. Confira abaixo de qual marca é o "
                        "agente e faça de novo.", "erro")
        return voltar("/agente")
    antes = agente.ajustes_da_marca(db, ar)
    antes["limite_mes"], antes["limite_dia"] = agente.limites(db, ar)
    antes["limite_memoria"] = memoria.limite_do_dia(db, ar)
    atalhos = [t for t in (" ".join(texto.split())[:80] for texto in atalho) if t][:agente.ATALHOS_DA_MARCA]
    novos = {"agente_nome": " ".join(nome.split())[:24], "agente_saudacao": " ".join(saudacao.split())[:160],
             "agente_atalhos": json.dumps(atalhos, ensure_ascii=False) if atalhos else "",
             "agente_instrucoes": instrucoes.replace("\r\n", "\n").strip()[:agente.LETRAS_DAS_INSTRUCOES]}
    if usuario.master:  # os limites são dinheiro da plataforma
        for chave, texto in (("agente_limite_mes", limite_mes), ("agente_limite_dia", limite_dia),
                             ("agente_limite_memoria", limite_memoria)):
            if texto.strip().isdecimal():
                novos[chave] = str(min(int(texto), 100_000))
    for chave, valor in novos.items():
        gravar_config_da_ar(db, ar, chave, valor)
    db.flush()
    depois = agente.ajustes_da_marca(db, ar)
    depois["limite_mes"], depois["limite_dia"] = agente.limites(db, ar)
    depois["limite_memoria"] = memoria.limite_do_dia(db, ar)
    registrar_log(db, usuario, "configurou o agente da marca", "agente", None, request=request,
                  mudancas=diferencas(antes, depois))
    db.commit()
    avisar(request, "Pronto: o agente já usa o que você salvou.")
    return voltar("/agente")


# ---------------------------------------------------------------- o que o balão chama

@rotas.get("/api/agente/conversas")
def conversas(usuario: Usuario = Depends(usar), db: Session = Depends(obter_db),
              ar: int | None = Depends(marca_da_tela)):
    return {"conversas": agente.conversas(db, usuario, ar) if ar else []}


@rotas.get("/api/agente/conversas/{conversa_id}")
def uma_conversa(conversa_id: str, usuario: Usuario = Depends(usar), db: Session = Depends(obter_db),
                 ar: int | None = Depends(marca_da_tela)):
    conversa = agente.achar_conversa(db, usuario, ar, _numero(conversa_id)) if ar else None
    if conversa is None:
        return _erro("Esta conversa não existe mais.", 404)
    return {"conversa": {"id": conversa.id, "titulo": conversa.titulo}, "mensagens": agente.mensagens(db, conversa)}


@rotas.post("/api/agente/conversas/{conversa_id}/apagar", dependencies=[Depends(verificar_csrf)])
def apagar(conversa_id: str, usuario: Usuario = Depends(usar), db: Session = Depends(obter_db),
           ar: int | None = Depends(marca_da_tela)):
    conversa = agente.achar_conversa(db, usuario, ar, _numero(conversa_id)) if ar else None
    if conversa is not None:  # já apagada (dois cliques, outra aba): o resultado é o mesmo
        agente.apagar(db, conversa)
        db.commit()
    return {"ok": True}


@rotas.get("/api/agente/mensagens/{mensagem_id}")
def uma_mensagem(mensagem_id: str, usuario: Usuario = Depends(usar), db: Session = Depends(obter_db),
                 ar: int | None = Depends(marca_da_tela)):
    """O balão pergunta por aqui até a resposta ficar pronta."""
    numero = _numero(mensagem_id)
    mensagem = agente.mensagem(db, usuario, ar, numero) if ar and numero else None
    return mensagem or _erro("Esta conversa não existe mais.", 404)


@rotas.post("/api/agente/mensagens/{mensagem_id}/nota", dependencies=[Depends(verificar_csrf)])
def nota(mensagem_id: str, dados: dict = Body(...), usuario: Usuario = Depends(usar), db: Session = Depends(obter_db),
         ar: int | None = Depends(marca_da_tela)):
    """Os polegares embaixo da resposta. `boa`: true, false ou null (tirar a nota)."""
    numero, boa, motivos = _numero(mensagem_id), dados.get("boa"), dados.get("motivos")
    if boa not in (True, False, None):
        return _erro("Não entendi a nota.", 400)
    try:
        feita = agente.notar(db, usuario, ar, numero, boa, motivos if isinstance(motivos, list) else []) \
            if ar and numero else None
        db.commit()
    except IntegrityError:  # dois cliques ao mesmo tempo: a nota já está lá
        db.rollback()
        return _erro("Tente de novo.", 409)
    return feita or _erro("Esta conversa não existe mais.", 404)


@rotas.post("/api/agente/perguntar", dependencies=[Depends(verificar_csrf)])
def perguntar(dados: dict = Body(...), usuario: Usuario = Depends(usar), db: Session = Depends(obter_db),
              ar: int | None = Depends(marca_da_tela)):
    try:
        return agente.perguntar(db, usuario, ar, str(dados.get("texto") or ""), str(dados.get("atalho") or ""),
                                _numero(dados.get("conversa")), str(dados.get("pagina") or "")[:200],
                                _numero(dados.get("no_lugar_de")))
    except agente.NaoDeu as erro:
        return _erro(str(erro), erro.codigo)
