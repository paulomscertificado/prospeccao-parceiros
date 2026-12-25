"""Tela Empresas novas: campanha diária de venda de certificado para empresas recém-abertas (API CNPJá)."""

import json
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import (aprendizado, aprendizado_contas, autorizacao, campanhas as _campanhas, conexoes, empresas_novas, marca,
                util, vagas, vagas_email, versoes)
from ..banco import gravar_config, ler_config_int, obter_db, usar_config_da_ar
from ..modelos import Tarefa, Usuario
from ..seguranca import diferencas, exige, registrar_log, verificar_csrf
from ..web import aberta_em_outra_marca, avisar, tela, voltar

rotas = APIRouter()


def _na_marca_da_tela(db: Session, request: Request, usuario: Usuario) -> int | None:
    """Cada marca tem a sua configuração e os seus textos (22 e 23/12/2026): lidos e gravados na marca da tela. O Admin
    Master fora das marcas mexe nos da MS, como na Renovação (as campanhas que ele monta são dela), nunca nos da
    plataforma. Devolve a marca."""
    ar = marca.ar_da_tela(request, usuario) or marca.ar_padrao(db)
    usar_config_da_ar(db, ar)
    return ar


@rotas.get("/empresas-novas")
def tela_empresas_novas(request: Request, usuario: Usuario = Depends(exige("campanhas.configurar")),
                        db: Session = Depends(obter_db)):
    from .. import visual

    ar = _na_marca_da_tela(db, request, usuario)
    # as campanhas seguem a hierarquia: as da pessoa e as de quem está abaixo (o administrador vê todas)
    campanhas = [c for c in empresas_novas.campanhas_recentes(db) if autorizacao.pode(usuario, "campanhas.ver", c)]
    contagem = dict(db.execute(select(Tarefa.campanha_id, func.count(func.distinct(Tarefa.lead_id)))
                               .where(Tarefa.campanha_id.in_([c.id for c in campanhas]))
                               .group_by(Tarefa.campanha_id)).all()) if campanhas else {}
    usuarios = db.execute(select(Usuario).where(Usuario.ativo.is_(True), Usuario.perfil != "parceiro")
                          .order_by(Usuario.nome)).scalars().all()
    dono, arte = empresas_novas.dono(db), empresas_novas.arte(db)
    pedir_dono = None if dono else _campanhas.pedir_dono(db, usuario, ar)
    envia = dono or (None if pedir_dono else usuario)  # o "Buscar agora" sem dono escolhido sai em nome de quem clica
    escritas = versoes.ler(empresas_novas.versoes_de_hoje(db))
    return tela(request, "empresas_novas.html", {
        "cfg": {c: empresas_novas.cfg(db, c) for c in empresas_novas.PADRAO},
        "mensagens": empresas_novas.mensagens(db), "marca_da_tela": marca.da_ar(db, ar),
        "aprendeu": aprendizado.para_a_campanha(db, ar, "empresas_novas"),
        "angulos": empresas_novas.ANGULOS, "primeiro": empresas_novas.PRIMEIRO, "versao_b": empresas_novas.versao_b(db),
        "teste_ab": aprendizado_contas.nomes_das_versoes(escritas["a"], escritas["b"]) if escritas["b"] else None,
        "tem_chave": bool(empresas_novas.chave_api()), "campanhas": campanhas, "empresas_por_campanha": contagem,
        "usuarios": usuarios, "equipe": conexoes.equipe_da_marca(db, ar), "dono": dono, "pedir_dono": pedir_dono,
        "hoje": date.today(),
        "ontem": date.today() - timedelta(days=1), "buscas": empresas_novas.buscas_recentes(db),
        "limite_teste": empresas_novas.LIMITE_TESTE, "quantidades": empresas_novas.QUANTIDADES_BUSCA,
        "limite_frios": ler_config_int(db, "limite_frios_whatsapp", 0),
        "visuais": [v for v in visual.disponiveis(db, "empresas_novas") if v.tenant_id in (None, ar)],
        "envio": visual.envio_atual(db, arte.id if arte else None, empresas_novas.cfg(db, "novas_visual_canais"),
                                    empresas_novas.cfg(db, "novas_visual_toques"),
                                    empresas_novas.cfg(db, "novas_email_html") != "0"),
        "email_html_liberado": visual.html_da_marca_ligado(db),
        # vagas de WhatsApp do número de quem envia (23/11) e as de e-mail da marca (25/11/2026)
        "vagas": vagas.para_tela(db, envia, ar=ar) if envia else None,
        "vagas_email": vagas_email.para_tela(db, envia, ar=ar) if envia else None,
    })


@rotas.get("/empresas-novas/busca/{busca_id:int}")
def ver_busca(request: Request, busca_id: int, usuario: Usuario = Depends(exige("campanhas.configurar")),
              db: Session = Depends(obter_db)):
    """Lista das empresas que a CNPJá devolveu nessa busca (com quem ficou de fora e por quê) e a campanha, do maior
    capital social para o menor."""
    from fastapi import HTTPException

    from ..modelos import BuscaCnpja, Campanha, EmpresaCnpja

    busca = db.get(BuscaCnpja, busca_id)
    if busca is None:
        raise HTTPException(404)
    empresas = db.execute(select(EmpresaCnpja).where(EmpresaCnpja.busca_id == busca_id)
                          .order_by(EmpresaCnpja.motivo_fora != "", func.coalesce(EmpresaCnpja.capital, -1).desc(),
                                    EmpresaCnpja.razao_social)).scalars().all()
    usar_config_da_ar(db, busca.tenant_id)  # a campanha é da marca que buscou, também com a lista aberta fora dela
    return tela(request, "empresas_novas_busca.html", {
        "busca": busca, "empresas": empresas,
        "pedir_dono": None if empresas_novas.dono(db) else _campanhas.pedir_dono(db, usuario, busca.tenant_id),
        "campanha": db.get(Campanha, busca.campanha_id) if busca.campanha_id else None,
        "quem": db.get(Usuario, busca.usuario_id) if busca.usuario_id else None,
    })


@rotas.post("/empresas-novas/testar", dependencies=[Depends(verificar_csrf)])
def testar_api(request: Request, marca_da_tela: str = Form("", alias="marca"),
               usuario: Usuario = Depends(exige("campanhas.configurar")), db: Session = Depends(obter_db)):
    if aberta_em_outra_marca(request, db, marca_da_tela, _na_marca_da_tela(db, request, usuario)):
        return voltar("/empresas-novas")
    try:
        r = empresas_novas.testar(db, usuario)
    except empresas_novas.ErroCnpja as erro:
        texto = str(erro)
        avisar(request, f"O teste não deu certo: {texto[:1].upper()}{texto[1:]}.", "erro")
        return voltar("/empresas-novas")
    registrar_log(db, usuario, "testou_api_cnpja", "busca_cnpja", r["busca_id"], f"{r['encontradas']} empresas", request)
    db.commit()
    avisar(request, f"Teste feito: {r['encontradas']} empresas abertas em {r['dia']:%d/%m/%Y} (cerca de 1 crédito). Cada teste olha um dia diferente. Confira a lista abaixo; se estiver "
                    "certa, monte a campanha com o botão no fim da página.")
    return voltar(f"/empresas-novas/busca/{r['busca_id']}")


@rotas.post("/empresas-novas/busca/{busca_id:int}/campanha", dependencies=[Depends(verificar_csrf)])
def campanha_da_busca(request: Request, busca_id: int, dono_id: str = Form(""),
                      usuario: Usuario = Depends(exige("campanhas.configurar")), db: Session = Depends(obter_db)):
    from fastapi import HTTPException

    from ..modelos import BuscaCnpja

    busca = db.get(BuscaCnpja, busca_id)
    if busca is None:
        raise HTTPException(404)
    if busca.campanha_id:
        return voltar(f"/campanhas/{busca.campanha_id}")
    usar_config_da_ar(db, busca.tenant_id)
    dono, falta = _campanhas.dono_escolhido(db, usuario, busca.tenant_id, dono_id, assina=empresas_novas.dono(db))
    if falta:
        avisar(request, falta, "erro")
        return voltar(f"/empresas-novas/busca/{busca_id}")
    camp = empresas_novas.criar_campanha_da_busca(db, busca, dono)
    if camp is None:
        avisar(request, "Nenhuma empresa desta lista pode entrar na campanha (todas ficaram de fora).", "erro")
        return voltar(f"/empresas-novas/busca/{busca_id}")
    registrar_log(db, usuario, "campanha_da_busca_cnpja", "campanha", camp.id, f"busca {busca_id}", request)
    db.commit()
    avisar(request, "A campanha está sendo montada e vai pedir aprovação (leva alguns minutos).")
    return voltar(f"/campanhas/{camp.id}")


@rotas.post("/empresas-novas/configurar", dependencies=[Depends(verificar_csrf)])
async def configurar(request: Request, usuario: Usuario = Depends(exige("campanhas.configurar")),
                     db: Session = Depends(obter_db)):
    from .. import config

    form = await request.form()
    ar = _na_marca_da_tela(db, request, usuario)
    if aberta_em_outra_marca(request, db, form.get("marca"), ar):
        return voltar("/empresas-novas#configurar")
    # estados marcados (um por caixinha) ou digitados ("PE, PB")
    pedidos = ",".join(str(v) for v in form.getlist("ufs")).replace(";", ",").split(",")
    ufs = ",".join(dict.fromkeys(u for u in (p.strip().upper() for p in pedidos) if u in config.UFS))
    if not ufs:
        avisar(request, "Marque pelo menos um estado.", "erro")
        return voltar("/empresas-novas#configurar")
    canais = ",".join(c for c in ("whatsapp", "email") if form.get(f"canal_{c}"))
    if not canais:
        avisar(request, "Escolha pelo menos um canal (WhatsApp ou e-mail).", "erro")
        return voltar("/empresas-novas")
    from .. import visual

    escolha = visual.escolha_do_envio(db, form, "empresas_novas") if "envio_html" in form else None
    if "envio_html" in form and escolha is None:  # "Como enviar as campanhas" com HTML e sem modelo (23/11/2026)
        avisar(request, "Escolha o modelo de HTML do envio (ou \"Apenas mensagens de texto\").", "erro")
        return voltar("/empresas-novas#configurar")
    maximo = max(1, min(500, util.para_int(form.get("maximo_dia")) or 60))
    hora = str(form.get("hora", "07:30"))[:5] or "07:30"
    dono_id = util.para_int(form.get("dono_id"))
    if dono_id not in {p.id for p in conexoes.equipe_da_marca(db, ar)}:  # quem assina é da marca
        dono_id = None
    for chave_cfg, valor in [("novas_ativo", "1" if form.get("ativo") else "0"), ("novas_ufs", ufs),
                             ("novas_canais", canais), ("novas_maximo_dia", str(maximo)), ("novas_hora", hora),
                             ("novas_sem_individual", "1" if form.get("sem_individual") else "0"),
                             ("novas_dono_id", str(dono_id or "")),
                             ("novas_excluir_listas", "1" if form.get("excluir_listas") else "0")]:
        gravar_config(db, chave_cfg, valor)
    if escolha is not None:  # "Como enviar as campanhas"
        vid, canais_visual, toques, email_html = escolha
        gravar_config(db, "novas_email_html", "1" if email_html else "0")
    else:  # formulário de antes: as caixinhas do visual e do e-mail com a marca
        vid, canais_visual, toques = visual.escolha_do_formulario(db, form, "empresas_novas")
        if visual.html_da_marca_ligado(db):  # o botão só aparecia com o módulo liberado para a marca
            gravar_config(db, "novas_email_html", "1" if form.get("email_html") else "0")
    gravar_config(db, "novas_visual_id", str(vid or ""))
    gravar_config(db, "novas_visual_canais", canais_visual)
    gravar_config(db, "novas_visual_toques", toques)
    registrar_log(db, usuario, "configurou_empresas_novas", "configuracao", None, request=request)
    db.commit()
    if form.get("ativo") and not empresas_novas.chave_api():
        avisar(request, "Configuração salva, mas falta a chave da API da CNPJá para a busca diária funcionar.", "erro")
    elif form.get("ativo") and not dono_id:
        avisar(request, "Configuração salva, mas escolha quem é o dono das campanhas diárias.", "erro")
    else:
        avisar(request, "Configuração salva." + (" A busca automática roda todo dia a partir das " + hora + "."
                                                 if form.get("ativo") else ""))
    return voltar("/empresas-novas")


@rotas.post("/empresas-novas/mensagens", dependencies=[Depends(verificar_csrf)])
async def salvar_mensagens(request: Request, usuario: Usuario = Depends(exige("campanhas.configurar")),
                           db: Session = Depends(obter_db)):
    from .. import sdr

    form = await request.form()
    ar = _na_marca_da_tela(db, request, usuario)
    if aberta_em_outra_marca(request, db, form.get("marca"), ar):
        return voltar("/empresas-novas#mensagens")
    novas = {}
    for angulo in empresas_novas.ANGULOS:
        item = {campo: str(form.get(f"{angulo}_{campo}", "")).strip() for campo in ("assunto", "whatsapp", "email")}
        if not all(item.values()):
            avisar(request, "Preencha o assunto, o WhatsApp e o e-mail de todos os toques.", "erro")
            return voltar("/empresas-novas#mensagens")
        if not all(sdr.texto_sem_spam(v) for v in item.values()):
            avisar(request, "Tire as frases de spam (\"excelente oportunidade\", \"promoção\", \"não perca\"...).", "erro")
            return voltar("/empresas-novas#mensagens")
        novas[angulo] = item
    # o teste A/B do 1º contato (25/12/2026): a versão B só é conferida com ele ligado; desligado, fica guardada
    ligado, b = bool(form.get("teste_ab")), {c: str(form.get(f"b_{c}", "")).strip() for c in ("assunto", "whatsapp", "email")}
    if ligado and (erro := versoes.o_que_falta(novas[empresas_novas.PRIMEIRO], b,
                                               empresas_novas.cfg(db, "novas_canais").split(","))):
        avisar(request, erro, "erro")
        return voltar("/empresas-novas#mensagens")
    antes = {"teste_ab": empresas_novas.cfg(db, "novas_teste_ab")}
    gravar_config(db, "novas_mensagens", json.dumps(novas, ensure_ascii=False))
    gravar_config(db, "novas_mensagem_b", json.dumps(b, ensure_ascii=False) if any(b.values()) else "")
    gravar_config(db, "novas_teste_ab", "1" if ligado else "0")
    registrar_log(db, usuario, "editou_mensagens_empresas_novas", "configuracao", None, request=request,
                  mudancas=diferencas(antes, {"teste_ab": "1" if ligado else "0"}))
    db.commit()
    de_quem = marca.da_ar(db, ar)["frase"]("de")
    avisar(request, f"Mensagens salvas. Valem para as próximas campanhas de Empresas novas {de_quem}."
                    + (" Com o teste A/B, metade das empresas recebe a versão B do 1º contato." if ligado else ""))
    return voltar("/empresas-novas#mensagens")


@rotas.post("/empresas-novas/restaurar-mensagens", dependencies=[Depends(verificar_csrf)])
def restaurar_mensagens(request: Request, marca_da_tela: str = Form("", alias="marca"),
                        usuario: Usuario = Depends(exige("campanhas.configurar")), db: Session = Depends(obter_db)):
    ar = _na_marca_da_tela(db, request, usuario)
    if aberta_em_outra_marca(request, db, marca_da_tela, ar):
        return voltar("/empresas-novas#mensagens")
    for chave, valor in (("novas_mensagens", ""), ("novas_mensagem_b", ""), ("novas_teste_ab", "0")):
        gravar_config(db, chave, valor)
    db.commit()
    avisar(request, f"Mensagens {marca.da_ar(db, ar)['frase']('de')} voltaram ao texto inicial.")
    return voltar("/empresas-novas#mensagens")


@rotas.post("/empresas-novas/buscar", dependencies=[Depends(verificar_csrf)])
async def buscar_agora(request: Request, usuario: Usuario = Depends(exige("campanhas.configurar")),
                       db: Session = Depends(obter_db)):
    form = await request.form()
    ar = _na_marca_da_tela(db, request, usuario)
    if aberta_em_outra_marca(request, db, form.get("marca"), ar):
        return voltar("/empresas-novas")
    desde = util.para_data(form.get("desde")) or date.today()
    ate = util.para_data(form.get("ate")) or date.today()
    if desde > ate:
        desde, ate = ate, desde
    if (ate - desde).days > 7:
        avisar(request, "Busque no máximo 7 dias de uma vez (cada empresa encontrada gasta créditos da CNPJá).", "erro")
        return voltar("/empresas-novas")
    # Quantas empresas buscar, escolhido na tela (10 a 100); valor fora da lista vira 10 (o que gasta menos)
    quantidade = util.para_int(form.get("quantidade"))
    if quantidade not in empresas_novas.QUANTIDADES_BUSCA:
        quantidade = empresas_novas.QUANTIDADES_BUSCA[0]
    # de quem é a campanha: do dono escolhido na configuração da marca; sem ele, de quem busca ou, quando ele não é da
    # marca (o Admin Master dentro dela), da pessoa que escolheu ao lado do botão. Antes de gastar os créditos
    dono, falta = _campanhas.dono_escolhido(db, usuario, ar, form.get("dono_id"), assina=empresas_novas.dono(db))
    if falta:
        avisar(request, falta, "erro")
        return voltar("/empresas-novas")
    try:
        # fora do laço de eventos: a CNPJá pode levar minutos, e o processo segue atendendo as outras telas, o webhook
        # da Meta e o relógio enquanto isso (numa rota async, a chamada direta parava tudo o que caísse nele)
        r = await run_in_threadpool(empresas_novas.buscar_e_criar, db, dono, desde, ate, quantidade=quantidade)
    except empresas_novas.ErroCnpja as erro:
        texto = str(erro)
        avisar(request, f"A busca não deu certo: {texto[:1].upper()}{texto[1:]}.", "erro")
        return voltar("/empresas-novas")
    registrar_log(db, usuario, "buscou_empresas_novas", "campanha", r["campanha_id"],
                  f"{r['encontradas']} encontradas (pediu {quantidade})", request)
    db.commit()
    if r["campanha_id"]:
        avisar(request, f"Você pediu {quantidade} empresas: {r['encontradas']} encontradas, as de maior capital social "
                        f"primeiro ({r['fora']} ficaram de fora). A campanha está sendo montada com todas as que podem "
                        "entrar e vai pedir aprovação (leva alguns minutos).")
    else:
        avisar(request, f"{r['encontradas']} empresas encontradas, nenhuma nova para contatar nesse período.")
    return voltar(f"/empresas-novas/busca/{r['busca_id']}")


@rotas.post("/empresas-novas/saldo", dependencies=[Depends(verificar_csrf)])
def ver_saldo(request: Request, usuario: Usuario = Depends(exige("campanhas.configurar"))):
    try:
        s = empresas_novas.saldo()
    except empresas_novas.ErroCnpja as erro:
        texto = str(erro)
        avisar(request, f"{texto[:1].upper()}{texto[1:]}.", "erro")
        return voltar("/empresas-novas")
    total = (s.get("perpetual") or 0) + (s.get("transient") or 0)
    avisar(request, f"A chave da CNPJá funciona. Saldo: {total} créditos ({s.get('transient', 0)} do mês e "
                    f"{s.get('perpetual', 0)} acumulados). Cada 10 empresas encontradas gastam 1 crédito.")
    return voltar("/empresas-novas")
