"""Vendas, comissões e vencimentos (renovação)."""

from datetime import date, timedelta

from sqlalchemy import false, or_, select
from sqlalchemy.orm import Session

from . import autorizacao, marca, renovacao, util
from .banco import agora, config_da_ar, ler_config
from .leads_servico import historico
from .modelos import Certificado, Cliente, Lead, Parceiro, Produto, Tarefa, Usuario, Venda


# ---------------------------------------------------------------- Calculadora de comissão

def calcular(preco: float, custo: float, comissao_tipo: str, comissao_valor: float) -> dict:
    preco, custo, comissao_valor = float(preco or 0), float(custo or 0), float(comissao_valor or 0)
    comissao = preco * comissao_valor / 100 if comissao_tipo == "percentual" else comissao_valor
    comissao = round(comissao, 2)
    lucro = round(preco - custo - comissao, 2)
    return {
        "receita": round(preco, 2), "custo": round(custo, 2), "comissao": comissao, "lucro_bruto": lucro,
        "margem": round(100 * lucro / preco, 1) if preco else 0.0,
    }


def regra_de_comissao(produto: Produto | None, parceiro: Parceiro | None) -> tuple[str, float]:
    if parceiro and parceiro.comissao_tipo in ("percentual", "fixo"):
        return parceiro.comissao_tipo, parceiro.comissao_valor
    if produto:
        return produto.comissao_tipo, produto.comissao_valor
    return "percentual", 0.0


def descrever_regra(tipo: str, valor: float) -> str:
    if tipo == "fixo":
        return f"{util.moeda(valor)} por certificado"
    return f"{util.porcentagem(valor, 0 if float(valor).is_integer() else 1)} do valor da venda"


# ---------------------------------------------------------------- Venda

def registrar_venda(db: Session, *, cliente: Cliente, produto: Produto | None, parceiro: Parceiro | None,
                    valor: float | None, data: date, tipo: str, vendedor: Usuario | None,
                    certificado_anterior: Certificado | None = None, observacoes: str = "",
                    custo: float | None = None) -> Venda:
    preco = valor if valor not in (None, 0) else (produto.preco if produto else 0)
    custo = custo if custo is not None else (produto.custo if produto else 0)
    tipo_comissao, valor_comissao = regra_de_comissao(produto, parceiro)
    conta = calcular(preco, custo, tipo_comissao, valor_comissao) if parceiro else calcular(preco, custo, "fixo", 0)
    venda = Venda(cliente_id=cliente.id, produto_id=produto.id if produto else None,
                  parceiro_id=parceiro.id if parceiro else None, vendedor_id=vendedor.id if vendedor else None,
                  data=data, tipo=tipo, valor=conta["receita"], custo=conta["custo"], comissao=conta["comissao"],
                  observacoes=observacoes,
                  certificado_anterior_id=certificado_anterior.id if certificado_anterior else None)
    db.add(venda)
    db.flush()
    cliente.status = "Emitido"
    # Certificado novo entra no controle de vencimentos.
    meses = produto.validade_meses if produto else 12
    db.add(Certificado(
        cliente_id=cliente.id, cliente_nome=cliente.nome, cnpj=cliente.cnpj,
        tipo=produto.nome if produto else "Certificado digital", data_emissao=data,
        data_vencimento=util.somar_meses(data, meses), parceiro_id=parceiro.id if parceiro else None,
        venda_id=venda.id, status="Ativo",
    ))
    if certificado_anterior:
        certificado_anterior.status = "Renovado"
        for t in db.execute(select(Tarefa).where(Tarefa.certificado_id == certificado_anterior.id,
                                                 Tarefa.status == "pendente")).scalars():
            t.status, t.concluida_em, t.resultado = "feita", agora(), f"Renovado (venda nº {venda.id})"
    if parceiro:
        ativar_parceiro_na_primeira_venda(db, parceiro, vendedor)
    return venda


def desfazer_renovacao(db: Session, venda: Venda) -> Certificado | None:
    """Venda de renovação excluída (revisão de 04/12/2026): o certificado renovado por ela volta a Ativo (ou Vencido, se
    a data já passou) e as tarefas que ela fechou voltam a pendentes. Antes ele ficava Renovado e o cliente deixava de
    ser lembrado. Devolve o certificado que voltou (None se a venda não guardou qual foi, como as anteriores a esta
    revisão, ou se a situação dele já foi mudada à mão depois da venda)."""
    cert = db.get(Certificado, venda.certificado_anterior_id) if venda.certificado_anterior_id else None
    if cert is None or cert.status != "Renovado":
        return None
    cert.status = "Vencido" if cert.data_vencimento < date.today() else "Ativo"
    for t in db.execute(select(Tarefa).where(Tarefa.certificado_id == cert.id, Tarefa.status == "feita",
                                             Tarefa.resultado == f"Renovado (venda nº {venda.id})")).scalars():
        t.status, t.concluida_em, t.resultado = "pendente", None, ""
    return cert


def ativar_parceiro_na_primeira_venda(db: Session, parceiro: Parceiro, usuario: Usuario | None):
    if parceiro.status != "EM ATIVAÇÃO":
        return
    parceiro.status = "ATIVO"
    if parceiro.lead_id:
        lead = db.get(Lead, parceiro.lead_id)
        if lead and lead.status != "Parceiro ativo":
            from .leads_servico import mudar_status

            mudar_status(db, lead, "Parceiro ativo", usuario, "primeira venda do parceiro")


# ---------------------------------------------------------------- Vencimentos e renovação

def niveis_alerta(db: Session) -> list[int]:
    """Os dias dos alertas de vencimento da marca em uso, do maior para o menor (até 10 anos: um número enorme não cabe
    na coluna do certificado)."""
    try:
        niveis = sorted({min(int(x), 3650) for x in ler_config(db, "alertas_vencimento").split(",") if x.strip()},
                        reverse=True)
    except ValueError:
        niveis = [90, 60, 30, 15, 7]
    return niveis or [90, 60, 30, 15, 7]


def _pode_ficar_com(db: Session, pessoa: Usuario | None, ar: int | None) -> bool:
    """A tarefa da marca `ar` pode ser desta pessoa: ativa e da marca (o Admin Master conta como MS)."""
    from . import conexoes

    return pessoa is not None and pessoa.ativo and not conexoes.marca_de_fora(db, pessoa, ar)


def responsavel_padrao(db: Session, parceiro: Parceiro | None, ar: int | None) -> int | None:
    """De quem é a tarefa do cliente indicado no Portal ou do certificado que vai vencer, na marca `ar`: do vendedor do
    parceiro. Sem ele (ou com um que saiu ou é de outra marca), do administrador da marca, do gestor dela ou, por
    último, do Admin Master: a tarefa sem ninguém não aparece para a equipe (como em sdr_notificar_aprovacao)."""
    vendedor = db.get(Usuario, parceiro.vendedor_id) if parceiro and parceiro.vendedor_id else None
    if _pode_ficar_com(db, vendedor, ar):
        return vendedor.id
    chefes = db.execute(select(Usuario).where(Usuario.perfil.in_(["admin", "gestor"]), Usuario.ativo.is_(True))
                        .order_by(Usuario.perfil, Usuario.id)).scalars().all()  # "admin" vem antes de "gestor"
    escolhido = (next((u for u in chefes if _pode_ficar_com(db, u, ar)), None)
                 or next((u for u in chefes if u.master), None))
    return escolhido.id if escolhido else None


def processar_vencimentos(db: Session, hoje: date | None = None) -> int:
    """Gera (ou atualiza) a tarefa de renovação quando o certificado entra em cada faixa de alerta (90, 60, 30, 15 e
    7 dias, ou as da marca dele) e marca como vencidos os que passaram da data. A marca é sempre a do certificado, a
    mesma na rotina de hora em hora e nas telas."""
    hoje = hoje or date.today()
    niveis: dict[int | None, list[int]] = {}  # os de cada marca
    criadas = 0
    ativos = db.execute(select(Certificado).where(Certificado.status.in_(["Ativo", "Em renovação"]))).scalars().all()
    for cert in ativos:
        dias = (cert.data_vencimento - hoje).days
        if dias < 0:
            cert.status = "Vencido"
            continue
        if cert.origem == "planilha":
            continue  # tela Renovação: os avisos são a campanha de renovação (app/renovacao.py), não tarefa manual
        ar = cert.tenant_id or marca.ar_padrao(db)
        if ar not in niveis:
            with config_da_ar(db, ar):
                niveis[ar] = niveis_alerta(db)
        alcancados = [n for n in niveis[ar] if dias <= n]
        if not alcancados:
            continue
        nivel = min(alcancados)
        if cert.ultimo_alerta is not None and cert.ultimo_alerta <= nivel:
            continue
        cert.ultimo_alerta = nivel
        parceiro = db.get(Parceiro, cert.parceiro_id) if cert.parceiro_id else None
        acao = f"Certificado de {cert.cliente_nome} vence em {dias} dias ({cert.data_vencimento:%d/%m/%Y}). CONTATAR CLIENTE"
        tarefa = db.execute(select(Tarefa).where(Tarefa.certificado_id == cert.id, Tarefa.status == "pendente")
                            .limit(1)).scalars().first()
        if tarefa:
            tarefa.acao, tarefa.data = acao, hoje
        else:
            telefone = cert.cliente.telefone if cert.cliente else ""
            db.add(Tarefa(
                tipo="renovacao", certificado_id=cert.id, cliente_id=cert.cliente_id,
                parceiro_id=cert.parceiro_id, usuario_id=responsavel_padrao(db, parceiro, ar),
                canal="whatsapp" if telefone else "ligacao", data=hoje, hora="09:00", acao=acao,
                mensagem=(f"Olá! O certificado digital ({cert.tipo}) de {cert.cliente_nome} vence em "
                          f"{cert.data_vencimento:%d/%m/%Y}. Podemos já agendar a renovação para não ficar sem "
                          f"o certificado?" + (f" Atendimento em parceria com {parceiro.escritorio}." if parceiro else "")),
            ))
            criadas += 1
    _passar_para_a_marca(db)
    return criadas


def _passar_para_a_marca(db: Session) -> None:
    """A tarefa pendente de vencimento ou de indicação do Portal que está com quem saiu ou é de outra marca vai para quem
    responsavel_padrao escolher: ninguém da marca a veria na própria Agenda. Confere por marca, pessoa e parceiro, e não
    tarefa por tarefa: são poucas combinações, e a tela Vencimentos passa por aqui toda vez que abre."""
    paradas = (Tarefa.tipo.in_(["renovacao", "indicacao"]), Tarefa.status == "pendente", Tarefa.lead_id.is_(None))
    chaves = (Tarefa.tenant_id, Tarefa.usuario_id, Tarefa.parceiro_id)
    pessoas = {u.id: u for u in db.execute(select(Usuario)).scalars()}
    for combinacao in db.execute(select(*chaves).where(*paradas).distinct()).all():
        da_marca, dona, parceiro = combinacao
        ar = da_marca or marca.ar_padrao(db)
        if _pode_ficar_com(db, pessoas.get(dona), ar):
            continue
        nova = responsavel_padrao(db, db.get(Parceiro, parceiro) if parceiro else None, ar)
        if nova != dona:
            for t in db.execute(select(Tarefa).where(*paradas, *(c == v for c, v in zip(chaves, combinacao)))).scalars():
                t.usuario_id = nova


def sem_os_da_renovacao(consulta):
    """Tira da consulta os certificados da planilha da Renovação: são cuidados na tela Renovação, e as telas do módulo
    Vendas (Vencimentos, exportação, quadro do Dashboard, renovação pela venda) não os mostram nem mexem neles. Antes
    (revisão de 04/12/2026), com o módulo Vendas ligado, qualquer vendedor os via e exportava, e marcá-los como
    Renovado fechava os avisos da Renovação."""
    return consulta.where(or_(Certificado.origem.is_(None), Certificado.origem != renovacao.ORIGEM))


def certificados_visiveis(consulta, usuario: Usuario, permissao: str = "vencimentos.ver"):
    """Os certificados das telas do módulo Vendas que a pessoa alcança: sem os da Renovação, os dos parceiros da carteira
    dela nesta permissão e os sem parceiro (como antes); sem a permissão, nenhum. O mesmo filtro da tela Vencimentos,
    também no quadro do Dashboard e na IA Comercial."""
    consulta = sem_os_da_renovacao(consulta)
    if not autorizacao.pode(usuario, permissao):
        return consulta.where(false())
    if autorizacao.ve_tudo(usuario, permissao):
        return consulta
    parceiros = autorizacao.filtrar(select(Parceiro.id), usuario, permissao, Parceiro.vendedor_id)
    return consulta.where(or_(Certificado.parceiro_id.in_(parceiros), Certificado.parceiro_id.is_(None)))


def receita_renovacao_estimada(db: Session, dias: int = 90) -> tuple[int, float]:
    """(quantidade, valor) dos certificados que vencem nos próximos N dias, pelo preço atual do produto."""
    hoje = date.today()
    certs = db.execute(select(Certificado).where(
        Certificado.status.in_(["Ativo", "Em renovação"]),
        Certificado.data_vencimento >= hoje, Certificado.data_vencimento <= hoje + timedelta(days=dias),
    )).scalars().all()
    precos = {p.nome: p.preco for p in db.execute(select(Produto)).scalars()}
    vendas_valores = [v for (v,) in db.execute(select(Venda.valor))]
    ticket = sum(vendas_valores) / len(vendas_valores) if vendas_valores else 0
    total = sum(precos.get(c.tipo, ticket) for c in certs)
    return len(certs), round(total, 2)
