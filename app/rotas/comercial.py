"""Parceiros, clientes, vendas, comissões (com calculadora) e vencimentos."""

import re
from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session, load_only

from .. import autorizacao, conexoes, config, marca, metricas, planilhas, renovacao, util
from ..banco import agora, config_da_ar, ler_config_int, obter_db
from ..leads_servico import filtrar_por_usuario
from ..modelos import Certificado, Cliente, Lead, Parceiro, Produto, Tarefa, Usuario, Venda
from ..seguranca import criptografar, descriptografar, exige, registrar_log, ve_tudo, verificar_csrf
from ..vendas_servico import (calcular, certificados_visiveis, descrever_regra, desfazer_renovacao, niveis_alerta,
                              processar_vencimentos, registrar_venda)
from ..web import avisar, tela, voltar
from .renovacao import _na_busca as _certificado_na_busca  # a mesma pesquisa da tela Renovação
from .sdr import _destino_seguro

rotas = APIRouter()
LIMITE_TAMBEM = 50  # linhas da Renovação e dos Leads na busca de Clientes (a tela mostra o total)
# Só o que a busca e a tela usam: o lead tem textos grandes (pesquisa da IA) e a busca passa por todos os da pessoa
CAMPOS_DO_LEAD = (Lead.id, Lead.empresa, Lead.cnpj, Lead.responsavel, Lead.socios, Lead.telefone, Lead.whatsapp,
                  Lead.email, Lead.cidade, Lead.estado, Lead.status, Lead.opt_out, Lead.vendedor_id)


def _vendedores(db):
    return list(db.execute(select(Usuario).where(Usuario.perfil.in_(["vendedor", "gestor", "admin"]),
                                                 Usuario.ativo.is_(True)).order_by(Usuario.nome)).scalars())


def _vendedores_do_parceiro(db, ar: int | None, atual: int | None = None) -> dict[int, str]:
    """{id: nome} para a ficha do parceiro da marca `ar`: só as pessoas dela, porque as tarefas dele (indicação e
    vencimento) são de alguém da marca (vendas_servico.responsavel_padrao). Quem já estava escolhido (`atual`) continua na
    lista, mesmo de outra marca, funcionário ou inativo: salvar a ficha sem mexer no vendedor não o tira."""
    nomes = {v.id: v.nome for v in _vendedores(db) if not conexoes.marca_de_fora(db, v, ar)}
    if atual and atual not in nomes:
        pessoa = db.execute(select(Usuario).where(Usuario.id == atual)).scalars().first()
        if pessoa is None:  # dentro de uma marca, a tela não enxerga as pessoas das outras
            nomes[atual] = "Pessoa de outra marca"
        else:
            de_fora = " (de outra marca)" if conexoes.marca_de_fora(db, pessoa, ar) else ""
            nomes[atual] = pessoa.nome + (de_fora or ("" if pessoa.ativo else " (inativo)"))
    return nomes


def _parceiros_visiveis(db: Session, usuario: Usuario, permissao: str = "parceiros.ver"):
    consulta = autorizacao.filtrar(select(Parceiro).order_by(Parceiro.escritorio), usuario, permissao,
                                   Parceiro.vendedor_id)
    return list(db.execute(consulta).scalars())


def _parceiro(db: Session, pid: int, usuario: Usuario, permissao: str = "parceiros.ver") -> Parceiro:
    return autorizacao.garantir(usuario, permissao, db.get(Parceiro, pid))


def _clientes_visiveis(db: Session, consulta, usuario: Usuario, permissao: str = "clientes.ver"):
    """Clientes dos parceiros que a pessoa alcança (o dono do cliente é o vendedor do parceiro)."""
    if ve_tudo(usuario, permissao):
        return consulta
    ids = [p.id for p in _parceiros_visiveis(db, usuario, permissao)]
    return consulta.where(Cliente.parceiro_id.in_(ids))


def _na_busca(busca: str, textos, numeros) -> bool:
    """Campo de pesquisa de Clientes, com a regra da Renovação (rotas/renovacao.py, _na_busca): só números (CNPJ/CPF ou
    telefone, com ou sem pontos e traços, 3 ou mais) procura nos `numeros`; com letras, cada palavra, sem acento e sem
    diferença de maiúscula, em algum dos `textos`."""
    digitos = util.so_digitos(busca)
    if digitos and not re.search(r"[^\d\s().+/-]", busca):
        return len(digitos) >= 3 and any(digitos in util.so_digitos(x) for x in numeros)
    texto = util.chave_texto(" ".join(x or "" for x in textos))
    return all(p in texto for p in util.chave_texto(busca).split())


def _cliente_na_busca(c: Cliente, busca: str) -> bool:
    """Pedido da Maria em 03/12/2026: achar a empresa pelo nome do responsável (o campo contato, "Responsável (pessoa de
    contato)" no cadastro); antes a busca olhava só o nome e o CNPJ/CPF."""
    return _na_busca(busca, (c.nome, c.contato, c.email, c.cnpj), (c.cnpj, c.telefone))


def _lead_na_busca(lead: Lead, busca: str) -> bool:
    """Nos Leads, também nos sócios (dados públicos da Receita, um por linha): o responsável costuma estar lá."""
    return _na_busca(busca, (lead.empresa, lead.responsavel, lead.socios, lead.email, lead.cnpj),
                     (lead.cnpj, lead.telefone, lead.whatsapp))


def _socios_na_busca(lead: Lead, busca: str) -> list[str]:
    """Os sócios do lead com alguma palavra da busca, para a tela mostrar por que ele apareceu (fora o que já é o
    responsável)."""
    palavras = util.chave_texto(busca).split()
    responsavel = util.chave_texto(lead.responsavel)
    return [s.strip() for s in (lead.socios or "").splitlines()
            if s.strip() and any(p in util.chave_texto(s) for p in palavras)
            and util.chave_texto(s.split("(")[0]) != responsavel][:3]


def _tambem_na_busca(db: Session, busca: str, usuario: Usuario) -> dict:
    """A busca de Clientes também na Renovação e nos Leads (pedido da Maria em 03/12/2026: a tabela de clientes do
    servidor está vazia; as empresas e os responsáveis estão nos certificados da Renovação e nos Leads). Cada parte só
    para quem tem a permissão da tela dela, com o mesmo alcance: Renovação (renovacao.ver) = os certificados da
    planilha, com a pesquisa da própria Renovação; Leads (leads.ver) = só os que a pessoa alcança (todos, os da equipe
    ou os próprios). A marca (AR) já vem filtrada pela sessão do banco da tela (isolamento.py). None = a pessoa não
    tem a permissão e a tela não mostra a parte."""
    resultado = {"achados_renovacao": None, "total_renovacao": 0, "achados_leads": None, "total_leads": 0}
    if not busca:
        return resultado
    if autorizacao.pode(usuario, "renovacao.ver"):
        consulta = select(Certificado).where(Certificado.origem == renovacao.ORIGEM)
        achados = sorted((c for c in db.execute(consulta).scalars() if _certificado_na_busca(c, busca)),
                         key=lambda c: (c.data_vencimento, c.cliente_nome))
        resultado.update(achados_renovacao=achados[:LIMITE_TAMBEM], total_renovacao=len(achados))
    if autorizacao.pode(usuario, "leads.ver"):
        consulta = filtrar_por_usuario(select(Lead).where(Lead.anonimizado.is_(False)), usuario)
        consulta = consulta.options(load_only(*CAMPOS_DO_LEAD)).order_by(Lead.empresa, Lead.id)
        achados = [lead for lead in db.execute(consulta).scalars() if _lead_na_busca(lead, busca)]
        resultado.update(achados_leads=[(lead, _socios_na_busca(lead, busca)) for lead in achados[:LIMITE_TAMBEM]],
                         total_leads=len(achados))
    return resultado


# ---------------------------------------------------------------- Parceiros

@rotas.get("/parceiros")
def parceiros(request: Request, status: str = "", q: str = "", aba: str = "lista", usuario: Usuario = Depends(exige("parceiros.ver")),
              db: Session = Depends(obter_db)):
    ranking = metricas.ranking_parceiros(db, usuario)
    if status:
        ranking = [r for r in ranking if r["status"] == status]
    if q:
        termo = util.chave_texto(q)
        ranking = [r for r in ranking if termo in util.chave_texto(r["nome"]) or termo in util.chave_texto(r["cidade"])]
    return tela(request, "parceiros.html", {
        "linhas": sorted(ranking, key=lambda r: r["nome"].lower()), "status": status, "q": q, "aba": aba,
        "mais_venderam": sorted([r for r in ranking if r["certificados"]], key=lambda r: -r["certificados"])[:10],
        "mais_indicaram": sorted([r for r in ranking if r["indicados"]], key=lambda r: -r["indicados"])[:10],
        "maior_faturamento": sorted([r for r in ranking if r["faturamento"]], key=lambda r: -r["faturamento"])[:10],
        "parados": metricas.parceiros_parados(db, usuario),
        "dias_parado": ler_config_int(db, "dias_parceiro_parado", 30),
    })


def _marca_do_parceiro(db: Session, request: Request, usuario: Usuario, p: Parceiro) -> int | None:
    """A do parceiro; o novo é da marca da tela (fora das marcas, o Admin Master está na MS)."""
    return p.tenant_id or marca.ar_da_tela(request, usuario) or marca.ar_padrao(db)


@rotas.get("/parceiros/{pid:int}")
def parceiro_ficha(request: Request, pid: int, usuario: Usuario = Depends(exige("parceiros.ver")), db: Session = Depends(obter_db)):
    if pid == 0:
        p = Parceiro(escritorio="", status="EM ATIVAÇÃO", data_entrada=date.today(), comissao_tipo="", comissao_valor=0)
        return tela(request, "parceiro.html", {"p": p, "novo": True,
                                               "vendedores": _vendedores_do_parceiro(db, _marca_do_parceiro(db, request, usuario, p))})
    p = _parceiro(db, pid, usuario)
    clientes = db.execute(select(Cliente).where(Cliente.parceiro_id == p.id).order_by(Cliente.criado_em.desc())).scalars().all()
    vendas = db.execute(select(Venda).where(Venda.parceiro_id == p.id).order_by(Venda.data.desc())).scalars().all()
    certificados = db.execute(select(Certificado).where(Certificado.parceiro_id == p.id)
                              .order_by(Certificado.data_vencimento)).scalars().all()
    tipo, valor = (p.comissao_tipo, p.comissao_valor) if p.comissao_tipo else ("", 0)
    acesso = db.execute(select(Usuario).where(Usuario.parceiro_id == p.id)).scalars().first()
    return tela(request, "parceiro.html", {
        "p": p, "novo": False, "clientes": clientes, "vendas": vendas, "certificados": certificados,
        "vendedores": _vendedores_do_parceiro(db, _marca_do_parceiro(db, request, usuario, p), p.vendedor_id),
        "chave_pix": descriptografar(p.chave_pix_cripto) if autorizacao.pode(usuario, "parceiros.comercial") else "",
        "regra": descrever_regra(tipo, valor) if tipo else "Regra padrão de cada produto",
        "totais": {"indicados": len(clientes), "vendidos": len(vendas), "receita": sum(v.valor for v in vendas),
                   "comissao": sum(v.comissao for v in vendas),
                   "a_pagar": sum(v.comissao for v in vendas if not v.comissao_paga),
                   "ultima_venda": vendas[0].data if vendas else None},
        "acesso": acesso, "lead": db.get(Lead, p.lead_id) if p.lead_id else None,
    })


@rotas.post("/parceiros/{pid:int}", dependencies=[Depends(verificar_csrf)])
async def parceiro_salvar(request: Request, pid: int, usuario: Usuario = Depends(exige("parceiros.editar")), db: Session = Depends(obter_db)):
    form = await request.form()
    p = Parceiro() if pid == 0 else _parceiro(db, pid, usuario, "parceiros.editar")
    p.escritorio = str(form.get("escritorio", "")).strip()
    if not p.escritorio:
        avisar(request, "Informe o nome do escritório.", "erro")
        return voltar(f"/parceiros/{pid}")
    cnpj = str(form.get("cnpj", ""))
    if cnpj and not util.cnpj_valido(cnpj):
        avisar(request, "CNPJ inválido. Confira os números.", "erro")
        return voltar(f"/parceiros/{pid}")
    p.cnpj = util.formatar_cnpj(cnpj) if cnpj else ""
    for campo in ("responsavel", "email", "cidade", "observacoes"):
        setattr(p, campo, str(form.get(campo, "")).strip())
    p.telefone = util.formatar_telefone(str(form.get("telefone", "")))
    p.estado = str(form.get("estado", "")).upper()[:2]
    p.data_entrada = util.para_data(form.get("data_entrada")) or p.data_entrada or date.today()
    if form.get("status") in config.STATUS_PARCEIRO:
        p.status = form.get("status")
    if autorizacao.pode(usuario, "parceiros.comercial"):
        vendedor, ar = util.para_int(form.get("vendedor_id")), _marca_do_parceiro(db, request, usuario, p)
        if vendedor and vendedor not in _vendedores_do_parceiro(db, ar, p.vendedor_id):
            avisar(request, f"Escolha um vendedor {marca.frase(marca.da_ar(db, ar), 'de')}.", "erro")
            return voltar(f"/parceiros/{pid}")
        p.vendedor_id = vendedor or None
        tipo = str(form.get("comissao_tipo", ""))
        p.comissao_tipo = tipo if tipo in ("percentual", "fixo") else ""
        p.comissao_valor = util.para_float(form.get("comissao_valor")) if p.comissao_tipo else 0
        pix = str(form.get("chave_pix", "")).strip()
        if pix != descriptografar(p.chave_pix_cripto):
            p.chave_pix_cripto = criptografar(pix)
    elif pid == 0:
        p.vendedor_id = usuario.id
    if pid == 0:
        db.add(p)
    db.flush()
    registrar_log(db, usuario, "salvou_parceiro", "parceiro", p.id, p.escritorio, request)
    db.commit()
    avisar(request, "Parceiro salvo.")
    return voltar(f"/parceiros/{p.id}")


# ---------------------------------------------------------------- Clientes

@rotas.get("/clientes")
def clientes(request: Request, q: str = "", parceiro: str = "", status: str = "",
             usuario: Usuario = Depends(exige("clientes.ver")), db: Session = Depends(obter_db)):
    # "Todos os parceiros" manda o campo vazio (?parceiro=): com o filtro declarado como número, a busca dava o erro 422
    # "Input should be a valid integer" (02/12/2026). Vazio ou sem número = todos. O mesmo em Comissões e Vencimentos.
    parceiro = util.para_int(parceiro)
    q = q.strip()[:80]
    consulta = _clientes_visiveis(db, select(Cliente).order_by(Cliente.criado_em.desc()), usuario)
    if parceiro:
        consulta = consulta.where(Cliente.parceiro_id == parceiro)
    if status:
        consulta = consulta.where(Cliente.status == status)
    if q:  # sem acento: a comparação é feita aqui (o PostgreSQL do servidor e o SQLite dos testes não ignoram acento)
        lista = [c for c in db.execute(consulta).scalars() if _cliente_na_busca(c, q)][:500]
    else:
        lista = db.execute(consulta.limit(500)).scalars().all()
    return tela(request, "clientes.html", {"clientes": lista, "q": q, "hoje": date.today(),
                                           "parceiro": parceiro, "status": status,
                                           "parceiros": _parceiros_visiveis(db, usuario),
                                           **_tambem_na_busca(db, q, usuario)})


@rotas.post("/clientes/{cid:int}", dependencies=[Depends(verificar_csrf)])
async def cliente_salvar(request: Request, cid: int, usuario: Usuario = Depends(exige("clientes.editar")), db: Session = Depends(obter_db)):
    form = await request.form()
    c = Cliente(origem="Direto") if cid == 0 else autorizacao.garantir(usuario, "clientes.editar", db.get(Cliente, cid))
    c.nome = str(form.get("nome", "")).strip()
    if not c.nome:
        avisar(request, "Informe o nome do cliente.", "erro")
        return voltar("/clientes")
    c.cnpj = util.formatar_cnpj(str(form.get("cnpj", "")))
    c.contato = str(form.get("contato", "")).strip()
    c.telefone = util.formatar_telefone(str(form.get("telefone", "")))
    c.email = str(form.get("email", "")).strip().lower()
    novo_parceiro = util.para_int(form.get("parceiro_id"))
    if novo_parceiro and novo_parceiro != c.parceiro_id and not autorizacao.pode(
            usuario, "clientes.editar", db.get(Parceiro, novo_parceiro) or Parceiro(vendedor_id=-1)):
        avisar(request, "Escolha um parceiro da sua carteira.", "erro")
        return voltar("/clientes")
    c.parceiro_id = novo_parceiro
    if c.parceiro_id and cid == 0:
        c.origem = "Indicação"
    if form.get("status") in config.STATUS_CLIENTE:
        c.status = form.get("status")
    c.observacoes = str(form.get("observacoes", ""))
    if cid == 0:
        db.add(c)
    db.commit()
    avisar(request, "Cliente salvo.")
    return voltar(_destino_seguro(str(form.get("voltar_para") or ""), "/clientes"))


# ---------------------------------------------------------------- Vendas

def _somas(db: Session, consulta) -> dict:
    """Quantidade e somas de TODAS as vendas da consulta (a tabela da tela mostra só as primeiras linhas). Até a revisão
    de 04/12/2026 os quadros de Vendas e o total de Comissões somavam só as 500 ou 1000 linhas da tabela."""
    qtd, valor, custo, comissao = db.execute(consulta.order_by(None).with_only_columns(
        func.count(Venda.id), func.coalesce(func.sum(Venda.valor), 0), func.coalesce(func.sum(Venda.custo), 0),
        func.coalesce(func.sum(Venda.comissao), 0))).one()
    return {"qtd": qtd or 0, "receita": float(valor), "custo": float(custo), "comissao": float(comissao),
            "lucro": float(valor) - float(custo) - float(comissao)}


@rotas.get("/vendas")
def vendas(request: Request, periodo: str = "90d", parceiro: int | None = None, cliente: int | None = None,
           renovar: int | None = None, usuario: Usuario = Depends(exige("vendas.ver")), db: Session = Depends(obter_db)):
    p = metricas.periodo(periodo)
    consulta = autorizacao.filtrar(select(Venda).where(Venda.data >= p.inicio).order_by(Venda.data.desc(), Venda.id.desc()),
                                   usuario, "vendas.ver", Venda.vendedor_id)
    if parceiro:
        consulta = consulta.where(Venda.parceiro_id == parceiro)
    lista = db.execute(consulta.limit(500)).scalars().all()
    cert_renovar = db.get(Certificado, renovar) if renovar else None
    if cert_renovar is not None and (cert_renovar.origem == renovacao.ORIGEM  # o da Renovação fica na tela Renovação
                                     or not autorizacao.pode(usuario, "vendas.ver", cert_renovar, sem_dono=True)):
        cert_renovar = None
    return tela(request, "vendas.html", {
        "vendas": lista, "periodo": periodo, "p": p, "parceiro": parceiro,
        "totais": _somas(db, consulta),
        "produtos": db.execute(select(Produto).where(Produto.ativo.is_(True)).order_by(Produto.nome)).scalars().all(),
        "parceiros": [x for x in _parceiros_visiveis(db, usuario, "vendas.ver") if x.status != "BLOQUEADO"],
        "clientes": db.execute(_clientes_visiveis(db, select(Cliente).order_by(Cliente.nome), usuario, "vendas.ver")
                               .limit(1000)).scalars().all(),
        "cliente_sel": cliente, "renovar": cert_renovar, "vendedores": _vendedores(db),
    })


@rotas.post("/vendas/nova", dependencies=[Depends(verificar_csrf)])
async def venda_nova(request: Request, usuario: Usuario = Depends(exige("vendas.criar")), db: Session = Depends(obter_db)):
    form = await request.form()
    cliente = db.get(Cliente, util.para_int(form.get("cliente_id")) or 0)
    parceiro = db.get(Parceiro, util.para_int(form.get("parceiro_id")) or 0)
    # Só clientes e parceiros da carteira de quem registra (trocar o número no formulário não abre a de outro)
    if cliente is not None:
        autorizacao.garantir(usuario, "vendas.ver", cliente)
    if parceiro is not None:
        autorizacao.garantir(usuario, "vendas.ver", parceiro)
    if not cliente:
        nome = str(form.get("cliente_nome", "")).strip()
        if not nome:
            avisar(request, "Escolha um cliente ou digite o nome de um cliente novo.", "erro")
            return voltar("/vendas")
        cliente = Cliente(nome=nome, cnpj=util.formatar_cnpj(str(form.get("cliente_cnpj", ""))),
                          telefone=util.formatar_telefone(str(form.get("cliente_telefone", ""))),
                          parceiro_id=parceiro.id if parceiro else None, origem="Indicação" if parceiro else "Direto")
        db.add(cliente)
        db.flush()
    if parceiro is None and cliente.parceiro_id:
        parceiro = db.get(Parceiro, cliente.parceiro_id)
    if parceiro and parceiro.status == "BLOQUEADO":
        avisar(request, "Este parceiro está BLOQUEADO e não pode receber comissão.", "erro")
        return voltar("/vendas")
    produto = db.get(Produto, util.para_int(form.get("produto_id")) or 0)
    vendedor = (db.get(Usuario, util.para_int(form.get("vendedor_id")) or 0)
                if autorizacao.pode(usuario, "vendas.atribuir") else usuario)
    anterior = db.get(Certificado, util.para_int(form.get("certificado_id")) or 0) if form.get("certificado_id") else None
    if anterior is not None:
        if anterior.origem == renovacao.ORIGEM:  # os da Renovação são cuidados na tela Renovação (revisão de 04/12/2026)
            raise HTTPException(404)
        autorizacao.garantir(usuario, "vendas.ver", anterior, sem_dono=True)
    venda = registrar_venda(
        db, cliente=cliente, produto=produto, parceiro=parceiro, valor=util.para_float(form.get("valor")) or None,
        data=util.para_data(form.get("data")) or date.today(),
        tipo="renovacao" if form.get("tipo") == "renovacao" or anterior else "nova",
        vendedor=vendedor or usuario, certificado_anterior=anterior, observacoes=str(form.get("observacoes", "")))
    registrar_log(db, usuario, "registrou_venda", "venda", venda.id, f"{cliente.nome} {util.moeda(venda.valor)}", request)
    db.commit()
    avisar(request, f"Venda registrada: {util.moeda(venda.valor)}"
                    + (f", comissão de {util.moeda(venda.comissao)} para {parceiro.escritorio}." if parceiro else ".")
                    + " O certificado já entrou no controle de vencimentos.")
    return voltar("/vendas")


@rotas.post("/vendas/{vid:int}/excluir", dependencies=[Depends(verificar_csrf)])
def venda_excluir(request: Request, vid: int, usuario: Usuario = Depends(exige("vendas.excluir")), db: Session = Depends(obter_db)):
    v = db.get(Venda, vid)
    if not v:
        raise HTTPException(404)
    for c in db.execute(select(Certificado).where(Certificado.venda_id == v.id)).scalars():
        db.delete(c)
    anterior = desfazer_renovacao(db, v)  # renovação: o certificado renovado volta a Ativo e os lembretes voltam
    renovacao_sem_anterior = anterior is None and v.tipo == "renovacao"
    registrar_log(db, usuario, "excluiu_venda", "venda", v.id, f"{v.cliente.nome} {util.moeda(v.valor)}", request)
    db.delete(v)
    db.commit()
    avisar(request, "Venda excluída (o certificado dela saiu do controle de vencimentos).")
    if anterior is not None:
        avisar(request, f"O certificado que ela renovou ({anterior.cliente_nome}, vence "
                        f"{anterior.data_vencimento:%d/%m/%Y}) voltou para {anterior.status}.")
    elif renovacao_sem_anterior:  # as vendas de antes de 04/12/2026 não guardam qual certificado renovaram
        avisar(request, "Se esta venda renovou um certificado que ficou como Renovado, volte a situação dele em "
                        "Vencimentos.", "alerta")
    return voltar("/vendas")


# ---------------------------------------------------------------- Comissões e calculadora

@rotas.get("/comissoes")
def comissoes(request: Request, situacao: str = "a_pagar", parceiro: str = "",
              usuario: Usuario = Depends(exige("comissoes.ver")), db: Session = Depends(obter_db)):
    parceiro = util.para_int(parceiro)  # "Todos os parceiros" manda vazio (veja Clientes)
    consulta = autorizacao.filtrar(select(Venda).where(Venda.comissao > 0).order_by(Venda.data.desc()), usuario,
                                   "comissoes.ver", Venda.vendedor_id)
    if situacao == "a_pagar":
        consulta = consulta.where(Venda.comissao_paga.is_(False))
    elif situacao == "pagas":
        consulta = consulta.where(Venda.comissao_paga.is_(True))
    if parceiro:
        consulta = consulta.where(Venda.parceiro_id == parceiro)
    lista = db.execute(consulta.limit(1000)).scalars().all()
    # o resumo por parceiro e o total somam todas as vendas da seleção, não só as 1000 da tabela (revisão de 04/12/2026)
    grupos = db.execute(consulta.order_by(None).with_only_columns(
        Venda.parceiro_id, func.count(Venda.id), func.coalesce(func.sum(Venda.comissao), 0))
        .group_by(Venda.parceiro_id).order_by(func.max(Venda.data).desc())).all()
    nomes = {pa.id: pa for pa in db.execute(select(Parceiro).where(
        Parceiro.id.in_([pid for pid, _, _ in grupos if pid]))).scalars()}
    por_parceiro = [{"parceiro": nomes.get(pid), "qtd": qtd, "total": float(total)} for pid, qtd, total in grupos]
    produtos = db.execute(select(Produto).order_by(Produto.nome)).scalars().all()
    calculos = {pr.id: calcular(pr.preco, pr.custo, pr.comissao_tipo, pr.comissao_valor) for pr in produtos}
    return tela(request, "comissoes.html", {
        "vendas": lista, "situacao": situacao, "parceiro": parceiro, "por_parceiro": por_parceiro,
        "total": sum(item["total"] for item in por_parceiro), "qtd_total": sum(item["qtd"] for item in por_parceiro),
        "produtos": produtos, "calculos": calculos,
        "parceiros": _parceiros_visiveis(db, usuario),
        "regras_especiais": db.execute(select(Parceiro).where(Parceiro.comissao_tipo != "")).scalars().all(),
        "descrever_regra": descrever_regra,
    })


@rotas.post("/comissoes/pagar", dependencies=[Depends(verificar_csrf)])
async def comissoes_pagar(request: Request, usuario: Usuario = Depends(exige("comissoes.pagar")), db: Session = Depends(obter_db)):
    form = await request.form()
    ids = [int(i) for i in form.getlist("ids") if str(i).isdigit()]
    vendas = db.execute(select(Venda).where(Venda.id.in_(ids), Venda.comissao_paga.is_(False))).scalars().all()
    for v in vendas:
        v.comissao_paga, v.comissao_paga_em = True, date.today()
    registrar_log(db, usuario, "pagou_comissoes", "venda", None,
                  f"{len(vendas)} comissões, total {util.moeda(sum(v.comissao for v in vendas))}", request)
    db.commit()
    avisar(request, f"{len(vendas)} comissões marcadas como pagas ({util.moeda(sum(v.comissao for v in vendas))}).")
    return voltar("/comissoes")


@rotas.post("/produtos/{pid:int}", dependencies=[Depends(verificar_csrf)])
async def produto_salvar(request: Request, pid: int, usuario: Usuario = Depends(exige("produtos.editar")), db: Session = Depends(obter_db)):
    form = await request.form()
    pr = Produto() if pid == 0 else db.get(Produto, pid)
    if pr is None:
        raise HTTPException(404)
    valores = {campo: util.para_float(form.get(campo), invalido=None) for campo in ("preco", "custo", "comissao_valor")}
    if None in valores.values():  # texto que não é número virava preço 0 sem aviso (revisão de 04/12/2026)
        avisar(request, "Não salvei: o preço, o custo e a comissão precisam ser números (ex.: 150,00 ou 1.500,00).",
               "erro")
        return voltar("/comissoes#produtos")
    pr.nome = str(form.get("nome", "")).strip() or "Produto"
    pr.preco = valores["preco"]
    pr.custo = valores["custo"]
    pr.comissao_tipo = "fixo" if form.get("comissao_tipo") == "fixo" else "percentual"
    pr.comissao_valor = valores["comissao_valor"]
    pr.validade_meses = util.para_int(form.get("validade_meses")) or 12
    pr.ativo = form.get("ativo") == "on"
    if pid == 0:
        db.add(pr)
    registrar_log(db, usuario, "salvou_produto", "produto", pr.id, pr.nome, request)
    db.commit()
    avisar(request, "Produto salvo.")
    return voltar("/comissoes#produtos")


# ---------------------------------------------------------------- Vencimentos

@rotas.get("/vencimentos")
def vencimentos(request: Request, janela: str = "30", parceiro: str = "", usuario: Usuario = Depends(exige("vencimentos.ver")),
                db: Session = Depends(obter_db)):
    parceiro = util.para_int(parceiro)  # "Todos os parceiros" manda vazio (veja Clientes)
    processar_vencimentos(db)
    db.commit()
    hoje = date.today()
    consulta = select(Certificado).order_by(Certificado.data_vencimento)
    if janela == "vencidos":
        consulta = consulta.where(Certificado.status == "Vencido")
    elif janela == "todos":
        pass
    else:
        dias = util.para_int(janela) or 30
        consulta = consulta.where(Certificado.status.in_(["Ativo", "Em renovação"]),
                                  Certificado.data_vencimento <= hoje + timedelta(days=dias))
    if parceiro:
        consulta = consulta.where(Certificado.parceiro_id == parceiro)
    # os da carteira da pessoa (e os sem parceiro), sem os da planilha da Renovação (revisão de 04/12/2026)
    consulta = certificados_visiveis(consulta, usuario)
    certs = db.execute(consulta.limit(1000)).scalars().all()
    faixas = {}
    for dias in (7, 15, 30, 60, 90):
        faixas[dias] = sum(1 for c in db.execute(certificados_visiveis(select(Certificado.data_vencimento).where(
            Certificado.status.in_(["Ativo", "Em renovação"]), Certificado.data_vencimento >= hoje,
            Certificado.data_vencimento <= hoje + timedelta(days=dias)), usuario)).all())
    ar = marca.ar_da_tela(request, usuario) or marca.ar_padrao(db)  # fora das marcas, o Admin Master está na MS
    with config_da_ar(db, ar):
        alertas = niveis_alerta(db)  # os que processar_vencimentos usa nos certificados da marca
    return tela(request, "vencimentos.html", {
        "certs": certs, "janela": janela, "parceiro": parceiro, "faixas": faixas, "alertas": alertas,
        "alertas_de_quem": marca.frase(marca.da_ar(db, ar), "de"),
        "parceiros": _parceiros_visiveis(db, usuario, "vencimentos.ver"), "hoje": hoje,
        "tarefas": {t.certificado_id: t for t in db.execute(select(Tarefa).where(
            Tarefa.certificado_id.is_not(None), Tarefa.status == "pendente")).scalars()},
    })


@rotas.post("/vencimentos/{cid:int}/status", dependencies=[Depends(verificar_csrf)])
def vencimento_status(request: Request, cid: int, status: str = Form(...), usuario: Usuario = Depends(exige("vencimentos.editar")),
                      db: Session = Depends(obter_db)):
    c = autorizacao.garantir(usuario, "vencimentos.editar", db.get(Certificado, cid), sem_dono=True)
    # os da Renovação são cuidados na tela Renovação: marcá-los aqui como Renovado fechava os avisos (revisão de 04/12/2026)
    if status not in config.STATUS_CERTIFICADO or c.origem == renovacao.ORIGEM:
        raise HTTPException(404)
    c.status = status
    if status in ("Não renovará", "Renovado"):
        for t in db.execute(select(Tarefa).where(Tarefa.certificado_id == c.id, Tarefa.status == "pendente")).scalars():
            t.status, t.concluida_em, t.resultado = "feita", agora(), status
    db.commit()
    avisar(request, f"Certificado de {c.cliente_nome}: {status}.")
    return voltar("/vencimentos")


@rotas.post("/vencimentos/importar", dependencies=[Depends(verificar_csrf)])
async def vencimentos_importar(request: Request, arquivo: UploadFile = File(...), usuario: Usuario = Depends(exige("vencimentos.importar")),
                               db: Session = Depends(obter_db)):
    conteudo = await arquivo.read()
    if len(conteudo) > 10 * 1024 * 1024:  # plano de segurança: todo envio de arquivo tem limite de tamanho
        avisar(request, "Arquivo grande demais (máximo 10 MB). Divida em partes.", "erro")
        return voltar("/vencimentos")
    try:
        linhas = planilhas.ler_linhas(arquivo.filename, conteudo)
    except planilhas.ErroPlanilha as erro:
        avisar(request, str(erro), "erro")
        return voltar("/vencimentos")
    parceiros = list(db.execute(select(Parceiro)).scalars())
    por_nome = {util.chave_texto(p.escritorio): p for p in parceiros}
    por_cnpj = {util.normalizar_cnpj(p.cnpj): p for p in parceiros if p.cnpj}
    importados, erros, duplicados, na_renovacao = 0, [], 0, 0
    for numero, linha in enumerate(linhas, start=2):
        d = planilhas.mapear(linha, planilhas.SINONIMOS_CERTIFICADO)
        vencimento = util.para_data(d.get("data_vencimento"))
        if not d.get("cliente") or not vencimento:
            erros.append(f"linha {numero}: falta o cliente ou a data de vencimento")
            continue
        documento = util.formatar_cnpj(d.get("cnpj", ""))
        # com CPF/CNPJ na linha, o cliente e o certificado repetido são achados pelo documento; pelo nome, só sem ele
        # (ou com um documento que não é CPF nem CNPJ, como "-"). Até a revisão de 04/12/2026 era sempre pelo nome, e
        # dois homônimos (comum em e-CPF) viravam um só cliente, com o telefone do primeiro
        pelo_documento = len(util.normalizar_cnpj(documento)) in (11, 14)
        mesmo_cert = Certificado.cnpj == documento if pelo_documento else Certificado.cliente_nome == d["cliente"]
        origens = {o for (o,) in db.execute(select(Certificado.origem).where(
            mesmo_cert, Certificado.data_vencimento == vencimento))}
        if origens:
            # o que só existe na Renovação não aparece nesta tela (sdr-c1): conta à parte, para o aviso dizer onde está
            # (revisão de 05/12/2026; a regra de repetidos é a mesma)
            if origens == {renovacao.ORIGEM}:
                na_renovacao += 1
            else:
                duplicados += 1
            continue
        parceiro = por_cnpj.get(util.normalizar_cnpj(d.get("parceiro", ""))) or por_nome.get(util.chave_texto(d.get("parceiro", "")))
        cliente = db.execute(select(Cliente).where(
            Cliente.cnpj == documento if pelo_documento else Cliente.nome == d["cliente"])).scalars().first()
        if not cliente:
            cliente = Cliente(nome=d["cliente"], cnpj=documento, telefone=util.formatar_telefone(d.get("telefone", "")),
                              email=d.get("email", ""), parceiro_id=parceiro.id if parceiro else None,
                              status="Emitido", origem="Importação")
            db.add(cliente)
            db.flush()
        db.add(Certificado(cliente_id=cliente.id, cliente_nome=d["cliente"], cnpj=documento, tipo=d.get("tipo", ""),
                           data_emissao=util.para_data(d.get("data_emissao")), data_vencimento=vencimento,
                           parceiro_id=parceiro.id if parceiro else None,
                           status="Vencido" if vencimento < date.today() else "Ativo"))
        importados += 1
    processar_vencimentos(db)
    registrar_log(db, usuario, "importou_vencimentos", "certificado", None, f"{importados} importados", request)
    db.commit()
    texto = f"{importados} certificados importados, {duplicados} já existiam."
    if na_renovacao:
        texto += (f" {na_renovacao} já estavam na Renovação e não entraram: eles aparecem na tela Renovação, não "
                  "aqui.")
    if erros:
        texto += " Problemas: " + "; ".join(erros[:10]) + ("..." if len(erros) > 10 else "")
    avisar(request, texto, "alerta" if erros else "ok")
    return voltar("/vencimentos")
