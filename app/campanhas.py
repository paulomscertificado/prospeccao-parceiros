"""Campaign Manager da IA SDR.

Fluxo: pedido em texto ("quero parceiros entre empresas que atendem PMEs em São Paulo")
 → categorias + região (a IA pergunta o que faltar) → busca na base da Receita → dedup
 → pesquisa pública + perfil + score (em paralelo) → seleciona os melhores → mensagens únicas
 → tarefas em RASCUNHO → APROVAÇÃO HUMANA → fila (e-mail automático com limites; WhatsApp/LinkedIn
 assistidos) → respostas → handoff. Depois do último toque sem resposta: "Sem resposta" (não insiste).
"""

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import aliased, load_only, selectinload

from . import base_receita, bases_importadas, cadencias, config, contas_email, email_validacao, reservas, ia, mensagens, prospeccao, sdr, trabalhos, util
from . import textos_prontos, versoes
from .banco import (agora, algum_valor, config_da_ar, gravar_config, ler_config, ler_config_int, ler_config_json,
                    sessao, usar_config_da_ar)
from .leads_servico import criar_lead, historico, limpar_campos, mudar_status, preencher, registrar_contato
from .modelos import Cadencia, Campanha, Categoria, Lead, Tarefa, Tenant, Usuario
from .modelos import NOME_CADENCIA_SDR

log = logging.getLogger(__name__)

PALAVRAS_CATEGORIA = [
    (r"contad|contab|contabil", "contabil"), (r"administradora|condom", "condominio"),
    (r"nota fiscal|nf-?e|emissor", "nf"), (r"software contab", "software_contabil"),
    (r"\berp\b|software de gest|sistema de gest|softwares?\b|sistemas\b", "erp"), (r"\bbpo\b|financeir", "bpo"),
    (r"\brh\b|folha|recursos humanos", "rh"), (r"consultori", "consultoria"), (r"despachant", "despachante"),
    (r"tecnologia|\bti\b", "tecnologia"), (r"associa", "associacao"), (r"cowork", "coworking"),
    (r"franquia|franqueador", "franquia"),
]
SUGESTAO_PMES = ["contabil", "bpo", "erp", "nf", "rh"]  # "empresas que atendem PMEs"


# ---------------------------------------------------------------- Entender o pedido

ESQUEMA_PEDIDO = {
    "type": "object",
    "properties": {
        "categorias": {"type": "array", "items": {"type": "string"}},
        "cidade": {"type": "string"}, "estado": {"type": "string"},
        "quantidade": {"type": ["integer", "null"]},
        "canais": {"type": "array", "items": {"type": "string", "enum": ["whatsapp", "email", "linkedin"]}},
        "objetivo": {"type": "string"}, "justificativa": {"type": "string"},
    },
    "required": ["categorias", "cidade", "estado", "quantidade", "canais", "objetivo", "justificativa"],
    "additionalProperties": False,
}


def interpretar_pedido(db, texto: str) -> dict:
    """Transforma o pedido em campos da campanha. 'faltando' diz o que a IA precisa perguntar."""
    codigos = {c.codigo: c.nome for c in db.execute(select(Categoria).where(Categoria.ativa.is_(True))).scalars()}
    base = prospeccao.interpretar_pedido(texto)
    t = util.chave_texto(texto)
    categorias = [cod for padrao, cod in PALAVRAS_CATEGORIA if re.search(padrao, t) and cod in codigos]
    justificativa = ""
    if not categorias and re.search(r"pme|pequenas e medias|pequenas empresas|atendem empresas", t):
        categorias = [c for c in SUGESTAO_PMES if c in codigos]
        justificativa = ("Para empresas que atendem PMEs, sugerimos as categorias com relacionamento recorrente e "
                         "demanda por certificado: contábeis, BPO financeiro, ERPs, emissores de NF e RH.")
    resultado = {"categorias": list(dict.fromkeys(categorias)), "cidade": base.get("cidade", ""),
                 "estado": base.get("estado", ""), "quantidade": base.get("quantidade"), "canais": [],
                 "objetivo": "Encontrar parceiros", "justificativa": justificativa, "fonte": "regras"}
    if ia.disponivel() and texto.strip():
        pedido = (f"Interprete o pedido de campanha de prospecção de PARCEIROS de uma Autoridade de Registro de "
                  f"certificados digitais.\n"
                  f"Categorias disponíveis (use só estes códigos): "
                  f"{'; '.join(f'{k} = {v}' for k, v in codigos.items())}.\n"
                  "Se o pedido falar de um público (ex.: empresas que atendem PMEs), escolha as categorias que atendem "
                  "esse público e explique em justificativa. Deixe cidade/estado vazios se não forem citados "
                  "(estado = sigla UF). quantidade null se não citada.\n\nPEDIDO: " + texto[:1000])
        try:
            dados = ia.perguntar(db, pedido, ESQUEMA_PEDIDO, max_tokens=1200)
            dados["categorias"] = [c for c in dados.get("categorias", []) if c in codigos] or resultado["categorias"]
            for campo in ("cidade", "estado", "quantidade"):
                dados[campo] = dados.get(campo) or resultado[campo]
            dados["estado"] = (dados.get("estado") or "").upper()[:2]
            dados["fonte"] = "ia"
            resultado = dados
        except ia.ErroDaIA as erro:
            log.warning("Interpretação por IA falhou: %s", erro)
    faltando = []
    if not resultado.get("cidade") or resultado.get("estado") not in config.UFS:
        faltando.append("regiao")
    if not resultado.get("categorias"):
        faltando.append("segmento")
    resultado["faltando"] = faltando
    return resultado


def cadencia_sdr(db) -> Cadencia | None:
    return db.execute(select(Cadencia).where(Cadencia.nome == NOME_CADENCIA_SDR)).scalars().first()


# ---------------------------------------------------------------- Geração (segundo plano)

def _anotar(campanha_id: int, etapa: str, status: str | None = None, erro: str = ""):
    with sessao() as db:
        c = db.get(Campanha, campanha_id)
        c.etapa = etapa[:200]
        if status:
            c.status = status
        if erro:
            c.erro = erro


def _pesquisar(lead_id: int, usar_ia: bool) -> None:
    """Pesquisa UMA empresa. Qualquer problema (site quebrado, fonte fora do ar) fica só nela: a campanha segue."""
    from .pesquisa import pesquisar_lead

    try:
        with sessao() as db:
            lead = db.get(Lead, lead_id)
            if lead and not lead.pesquisado_em:
                usar_config_da_ar(db, lead.tenant_id)  # em segundo plano não há a marca da tela (a nota é a da marca)
                pesquisar_lead(db, lead, usar_ia=usar_ia)
    except Exception as erro:  # noqa: BLE001 - uma empresa com problema não pode travar a campanha
        log.warning("Pesquisa da empresa %s falhou: %s", lead_id, erro)
        with sessao() as db:
            lead = db.get(Lead, lead_id)
            if lead and not lead.pesquisado_em:
                usar_config_da_ar(db, lead.tenant_id)
                lead.pesquisado_em = agora()  # não tenta de novo a cada rodada
                from . import score

                score.atualizar(db, lead)  # nota e fit com os dados da Receita (sem o site)
                historico(db, lead.id, "sistema", "Não foi possível pesquisar o site desta empresa "
                          f"({str(erro)[:150]}). Ela segue com os dados da Receita.", None)


def _mensagens(lead_id: int, usuario_id: int, cta: str, tom: str, primeiro: str = "apresentacao") -> tuple[int, dict]:
    """Mensagens de UMA empresa. Se a IA falhar, usa os modelos por regras (a campanha não para). `primeiro` = o
    ângulo do 1º toque da cadência, o que termina na pergunta final escolhida."""
    with sessao() as db:
        lead = db.get(Lead, lead_id)
        usar_config_da_ar(db, lead.tenant_id)  # o WhatsApp do convite, a comissão e o link são os da marca
        # quem criou a campanha assina e envia (mesmo que a ficha já tivesse outro vendedor: ver _montar)
        usuario = db.get(Usuario, usuario_id)
        try:
            return lead_id, sdr.gerar_mensagens(db, lead, usuario, cta, tom, primeiro)
        except Exception as erro:  # noqa: BLE001
            log.warning("Mensagens da empresa %s: IA falhou (%s), usando os modelos", lead_id, erro)
            return lead_id, sdr.mensagens_por_regras(db, lead, usuario, cta, tom, primeiro)


def _leads_em_outras_campanhas(db, campanha_id: int) -> set[int]:
    """Leads com envio ainda por fazer em outra campanha em andamento: não entram em duas campanhas ao mesmo tempo.
    (Depois que a outra campanha acaba, quem decide é a reserva: ver app/reservas.py.)"""
    return set(db.execute(
        select(Tarefa.lead_id).join(Campanha, Tarefa.campanha_id == Campanha.id)
        .where(Tarefa.campanha_id != campanha_id, Tarefa.lead_id.is_not(None),
               Tarefa.status.in_(["pendente", "rascunho"]),
               Campanha.status.in_(["gerando", "aguardando_aprovacao", "ativa", "pausada"]))
        .distinct()).scalars())


MAXIMO_BUSCA = 4000  # empresas olhadas por segmento, no máximo, para completar a campanha


def celular_do_lead(lead: Lead) -> str:
    """Um celular (DDD + 9 + 8 dígitos) do telefone do lead ou do anotado da Receita nas observações. Celular no
    formato antigo, sem o 9 (como a Receita guarda), ganha o 9 (util.celular)."""
    return util.celular(lead.telefone, *re.findall(r"\(?\d{2}\)?\s?9\d{4}-?\d{4}", lead.observacoes or ""))


NOMES_DOS_CAMPOS = {"empresa": "nome", "cnpj": "CNPJ", "telefone": "telefone", "whatsapp": "WhatsApp",
                    "email": "e-mail", "endereco": "endereço", "cidade": "cidade", "estado": "estado",
                    "porte": "porte", "regime": "regime", "responsavel": "responsável", "cargo": "cargo",
                    "multiplos_socios": "vários sócios", "observacoes": "observações", "fonte_url": "fonte"}


def _completar_com_a_base(db, lead: Lead, dados: dict, celular: str, origem: str, camp: Campanha, nome_base: str,
                          usuario, whatsapp: bool, inicio: str = "") -> None:
    """Empresa que já estava cadastrada e foi achada de novo na base da campanha (pedido da Maria em 16/11/2026: as
    empresas da lista dela apareciam com a origem "base da Receita", de uma busca antiga). Ganha os dados que faltam
    (só campos vazios: nada é apagado nem trocado), o celular da base como WhatsApp (campanha com WhatsApp) e, se a
    base é uma lista importada, a origem da lista no lugar da antiga, que fica no histórico. Origem que não veio de
    uma base ("Cadastro manual", indicação, planilha...) fica. Empresa de outra AR não é mexida."""
    if lead.tenant_id and camp.tenant_id and lead.tenant_id != camp.tenant_id:
        return
    completados = preencher(lead, dados, so_vazios=True)
    if celular and whatsapp and not lead.whatsapp:
        lead.whatsapp = celular
        completados.append("whatsapp")
    conhecidos = {util.com_nono_digito(lead.telefone or ""), util.com_nono_digito(lead.whatsapp or "")}
    if celular and celular not in conhecidos and util.formatar_telefone(celular) not in (lead.observacoes or ""):
        nota = f"Celular informado à Receita: {util.formatar_telefone(celular)} (confirmar se é WhatsApp)."
        lead.observacoes = f"{lead.observacoes.rstrip()}\n{nota}" if (lead.observacoes or "").strip() else nota
        completados.append("observacoes")
    antiga = lead.origem or ""
    if bases_importadas.e_lista(camp.base or "") and origem != antiga and (not antiga or antiga.startswith("Prospecção:")):
        lead.origem = origem
    if completados:
        limpar_campos(lead)  # formata e recalcula as chaves (telefone, WhatsApp, e-mail)
    partes = []
    if lead.origem != antiga:
        partes.append(f"origem trocada de \"{antiga or 'sem origem'}\" para \"{lead.origem}\"")
    if completados:
        partes.append("dados completados: " + ", ".join(NOMES_DOS_CAMPOS.get(c, c) for c in dict.fromkeys(completados)))
    if partes:
        inicio = inicio or f"Empresa achada de novo na {nome_base} pela campanha \"{camp.nome}\""
        historico(db, lead.id, "sistema", f"{inicio}: {'; '.join(partes)}.", usuario)


def tem_canal(lead: Lead, canais: list[str]) -> bool:
    email = lead.email and not lead.email_invalido  # e-mail que não existe não conta como canal
    return any({"whatsapp": lead.whatsapp, "email": email, "linkedin": lead.linkedin}.get(c) for c in canais or ["whatsapp", "email"])


def _buscar_candidatos(campanha_id: int) -> list[int]:
    """Etapa 1: empresas da base escolhida (Receita ou lista importada) nas categorias e na região (o dobro, para poder escolher).
    Cada campanha pega empresas DIFERENTES: pula quem já está em outra campanha ativa, quem já foi contatado,
    pediu para sair ou foi encerrado, e procura mais fundo na base até completar a quantidade."""
    with sessao() as db:
        camp = db.get(Campanha, campanha_id)
        usuario = db.get(Usuario, camp.usuario_id)
        ar = cadencias.marca_da_campanha(db, usuario, camp)  # só os leads da marca da campanha contam (criar_lead)
        usar_config_da_ar(db, ar)
        cods = [c for c in camp.categorias.split(",") if c]
        cats = {c.codigo: c for c in db.execute(select(Categoria).where(Categoria.codigo.in_(cods))).scalars()}
        quantidade = max(1, camp.quantidade or 50)
        base = camp.base or bases_importadas.RECEITA
        nome_base = bases_importadas.nome(db, base)
        if not bases_importadas.disponivel(db, base):
            raise RuntimeError(f"A {nome_base} não tem empresas (importe em Configurações > Integrações).")
        candidatos: list[int] = []
        canais = [c for c in camp.canais.split(",") if c]
        so_fixo: list[int] = []
        ja_usados = _leads_em_outras_campanhas(db, campanha_id)
        por_categoria = max(1, -(-quantidade * 2 // max(1, len(cods))))
        for cod in cods:
            achados, vistos, limite_busca = 0, set(), por_categoria
            while achados < por_categoria:
                # campanha com WhatsApp: quem tem celular na base vem primeiro (pedido da Maria em 16/11/2026)
                resultados = bases_importadas.buscar(db, base, camp.cidade, camp.estado, limite_busca, [cod],
                                                     preferir_celular="whatsapp" in canais)
                for dados in resultados:
                    if achados >= por_categoria:
                        break
                    if dados["cnpj"] in vistos:
                        continue  # já olhada na volta anterior
                    vistos.add(dados["cnpj"])
                    origem = dados.pop("origem")
                    celular = dados.pop("celular", "")
                    dados.pop("categoria", None)
                    lead, motivo = criar_lead(db, dados, usuario, origem=origem, ar=ar, prospeccao=True)
                    if not lead or lead.id in candidatos:
                        continue
                    if lead.id in ja_usados:
                        continue  # já está em outra campanha: esta campanha pega outras empresas
                    if reservas.de_outro(lead, camp.usuario_id):
                        continue  # travada com outro usuário (60 dias ou até ele liberar)
                    if motivo and (lead.opt_out or lead.perdido or lead.etapa >= 1 or lead.automacao_pausada):
                        continue  # já cadastrado e já trabalhado: não entra de novo
                    if motivo == "CNPJ":  # já estava cadastrada: ganha da base o que falta (e a origem, se for lista).
                        # Achada pelo telefone/e-mail/site pode ser outra empresa (o mesmo contador): não mistura.
                        _completar_com_a_base(db, lead, dados, celular, origem, camp, nome_base, usuario,
                                              whatsapp="whatsapp" in canais)
                    if lead.categoria_id is None and cod in cats:
                        lead.categoria = cats[cod]
                    if "whatsapp" in canais and not lead.whatsapp:
                        lead.whatsapp = celular or celular_do_lead(lead)  # o celular da base, com o 9 da frente
                        limpar_campos(lead)  # formata e recalcula a chave: sem ela, a resposta não acha a empresa
                    if "email" in canais and lead.email:
                        email_validacao.utilizavel(db, lead)  # domínio sem e-mail: já entra sem esse canal
                    if not tem_canal(lead, canais):
                        if not lead.telefone:
                            continue  # sem nenhum contato: não dá nem para pesquisar
                        so_fixo.append(lead.id)  # só fixo: entra também; o time pesquisa o WhatsApp na internet
                    candidatos.append(lead.id)
                    achados += 1
                # acabaram as empresas da região, ou já olhamos o bastante
                if len(resultados) < limite_busca * 3 or limite_busca * 3 >= MAXIMO_BUSCA:
                    break
                limite_busca = min(limite_busca * 4, MAXIMO_BUSCA // 3)
        if not candidatos:
            nomes = ", ".join(c.nome for c in cats.values()) or "das categorias escolhidas"
            lugar = f"\"{camp.cidade}\"/{camp.estado}" if camp.cidade else camp.estado
            raise RuntimeError(f"Não encontrei empresas novas de {nomes} em {lugar} na {nome_base}. Confira o nome da "
                               "cidade (ou do bairro) e o estado, ou escolha outro segmento ou outra base.")
        return list(dict.fromkeys(candidatos))


def etapa_gerar(campanha_id: int, _usuario_id, estado: dict, prazo: float) -> bool:
    """Monta a campanha em etapas (ver app/trabalhos.py) e deixa esperando aprovação.
    estado["fase"]: buscar → pesquisar → mensagens → montar."""
    fase = estado.setdefault("fase", "buscar")
    if fase == "novas":  # Empresas novas: as empresas vêm da API da CNPJá (app/empresas_novas.py)
        from . import empresas_novas

        _anotar(campanha_id, f"Cadastrando as empresas abertas ({estado.get('feitos', 0)} lidas)...", "gerando")
        if not empresas_novas.etapa_importar(campanha_id, estado, prazo):
            return False
        if not estado["escolhidos"]:
            raise RuntimeError("Nenhuma empresa nova para contatar (todas já estavam cadastradas e em atendimento).")
        estado["fase"] = fase = "montar"
    if fase == "renovacao":  # Renovação: os clientes vêm da planilha de renovação (app/renovacao.py)
        from . import renovacao

        _anotar(campanha_id, f"Preparando os avisos de renovação ({estado.get('feitos', 0)} contatos)...", "gerando")
        if not renovacao.etapa_preparar(campanha_id, estado, prazo):
            return False
        if not estado["escolhidos"]:
            motivos = "; ".join(f"{n} {m}" for m, n in (estado.get("fora") or {}).items())
            raise RuntimeError("Nenhum cliente para avisar agora" + (f" ({motivos})." if motivos else "."))
        estado["fase"] = fase = "montar"
    if fase == "buscar":
        with sessao() as db:
            onde = bases_importadas.nome(db, (db.get(Campanha, campanha_id).base or "receita"))
        _anotar(campanha_id, f"Procurando empresas na {onde}...", "gerando")
        estado.update(candidatos=_buscar_candidatos(campanha_id), feitos=0, fase="pesquisar")
        fase = "pesquisar"
    if fase == "pesquisar":
        candidatos, usar_ia = estado["candidatos"], ia.disponivel()
        _anotar(campanha_id, f"Pesquisando {len(candidatos)} empresas (site, Receita, perfil)...")
        with ThreadPoolExecutor(max_workers=5) as grupo:
            for lote, proximo in trabalhos.em_lotes(candidatos, estado["feitos"], 5, prazo):
                list(grupo.map(lambda i: _pesquisar(i, usar_ia), lote))
                estado["feitos"] = proximo
                _anotar(campanha_id, f"Pesquisando empresas: {proximo} de {len(candidatos)}...")
        if estado["feitos"] < len(candidatos):
            return False
        with sessao() as db:
            leads = [db.get(Lead, i) for i in candidatos]
            elegiveis = [l for l in leads if l and l.fit != "Sem fit" and not l.opt_out and not l.perdido]
            canais = [c for c in db.get(Campanha, campanha_id).canais.split(",") if c]
            for l in elegiveis:
                if "whatsapp" in canais and not l.whatsapp:
                    l.whatsapp = celular_do_lead(l)  # celular informado à Receita: a campanha tenta o WhatsApp nele
                    limpar_campos(l)  # formata e recalcula a chave: sem ela, a resposta não acha a empresa
            # Quem já tem WhatsApp/e-mail vem primeiro; quem só tem telefone fixo entra também (WhatsApp sem número:
            # o time pesquisa o contato na internet e cadastra na própria campanha). Na campanha com WhatsApp, quem
            # tem o número vem antes de quem só tem e-mail (pedido da Maria em 16/11/2026).
            elegiveis.sort(key=lambda l: (not tem_canal(l, canais), "whatsapp" in canais and not l.whatsapp,
                                          -l.score, l.id))
            quantidade_c = max(1, db.get(Campanha, campanha_id).quantidade or 50)
            estado["so_fixo"] = [l.id for l in elegiveis[:quantidade_c] if not tem_canal(l, canais)]
            quantidade = max(1, db.get(Campanha, campanha_id).quantidade or 50)
            estado.update(escolhidos=[l.id for l in elegiveis[:quantidade]], textos={}, fase="mensagens")
        fase = "mensagens"
    if fase == "mensagens":
        with sessao() as db:
            camp = db.get(Campanha, campanha_id)
            cta, cta_b, tom, usuario_id = camp.cta, camp.cta_b, camp.tom, camp.usuario_id
            cad = db.get(Cadencia, camp.cadencia_id) if camp.cadencia_id else cadencia_sdr(db)
            # a pergunta final escolhida fecha o 1º toque da cadência, seja ele qual for (04/12/2026)
            primeiro = cadencias.angulo_do_primeiro_toque(cad)
            prontos = textos_prontos.e_de_textos_prontos(cad)
            escritas = versoes.ler(camp.versoes)  # o 1º contato escrito na Nova campanha (25/12/2026)
        escolhidos, textos = estado["escolhidos"], estado["textos"]
        if prontos:  # ritmo humanizado (15/12/2026): os textos prontos entram na montagem (cadencias.aplicar), sem IA
            _anotar(campanha_id, f"Montando os toques de {len(escolhidos)} empresas com os textos prontos...")
            estado["versoes"] = versoes.sortear(escritas, campanha_id, escolhidos, estado.get("so_fixo", []))
        else:
            _anotar(campanha_id, f"Escrevendo mensagens únicas para {len(escolhidos)} empresas...")
            com_a_outra = sdr.metade_do_teste(campanha_id, escolhidos) if cta_b else set()  # teste A/B
            with ThreadPoolExecutor(max_workers=4) as grupo:
                for lote, _ in trabalhos.em_lotes(escolhidos, len(textos), 4, prazo):
                    for lead_id, msgs in grupo.map(lambda i: _mensagens(
                            i, usuario_id, cta_b if i in com_a_outra else cta, tom, primeiro), lote):
                        textos[str(lead_id)] = msgs
                    _anotar(campanha_id, f"Escrevendo mensagens: {len(textos)} de {len(escolhidos)}...")
            if len(textos) < len(escolhidos):
                return False
        estado["fase"] = "montar"
    from . import renovacao

    _montar(campanha_id, estado["escolhidos"], {int(k): v for k, v in estado["textos"].items()}, estado.get("so_fixo", []),
            datas=renovacao.datas_do_estado(estado), ondas=renovacao.ondas_do_estado(estado),
            letras={int(k): v for k, v in (estado.get("versoes") or {}).items()})
    return True


def _montar(campanha_id: int, escolhidos: list[int], textos: dict[int, dict], so_fixo: list[int] | None = None,
            datas: dict | None = None, ondas: dict | None = None, letras: dict[int, str] | None = None) -> None:
    with sessao() as db:
        camp = db.get(Campanha, campanha_id)
        # em segundo plano não há a marca da tela: o horário, a aprovação e os textos são os da marca da campanha
        usar_config_da_ar(db, camp.tenant_id)
        usuario = db.get(Usuario, camp.usuario_id)
        cad = db.get(Cadencia, camp.cadencia_id) if camp.cadencia_id else cadencia_sdr(db)
        leads = [l for l in (db.get(Lead, i) for i in escolhidos) if l]
        ar = cadencias.marca_da_campanha(db, usuario, camp)
        # última defesa: daqui em diante o lead troca de responsável e fica reservado, e o de outra marca não pode
        de_fora = [l.id for l in leads if l.tenant_id != ar]
        if de_fora:
            log.warning("Campanha %s: %s lead(s) de outra marca ficaram de fora", camp.id, len(de_fora))
            leads, so_fixo = [l for l in leads if l.id not in de_fora], [i for i in so_fixo or [] if i not in de_fora]
            if not leads:
                raise RuntimeError("As empresas escolhidas são leads de outra marca. Monte a campanha de novo.")
        for lead in leads:
            if lead.vendedor_id != usuario.id and _livre_para_campanha(lead):
                # o lead passa a ser de quem criou a campanha: assina as mensagens e envia pelo WhatsApp/e-mail dela
                if lead.vendedor_id:
                    anterior = db.get(Usuario, lead.vendedor_id)
                    historico(db, lead.id, "sistema", f"Responsável passou de {anterior.nome if anterior else '?'} "
                                                      f"para {usuario.nome} (entrou na campanha \"{camp.nome}\").",
                              usuario)
                lead.vendedor_id = usuario.id
            if not reservas.de_outro(lead, usuario.id):
                reservas.reservar(db, lead, usuario, f"campanha \"{camp.nome}\"")
        r = cadencias.aplicar(db, cad, leads, usuario, camp.inicio or date.today(), camp.id, textos,
                              [c for c in camp.canais.split(",") if c], "rascunho", camp.cta, camp.tom,
                              foco_whatsapp=camp.tipo in TIPOS_WHATSAPP_PRIMEIRO,  # venda/renovação: WhatsApp primeiro
                              datas_por_lead=datas,  # renovação: datas contadas do vencimento
                              hora_minima=_hora_minima(db, camp),  # renovação: "das 10:00 às 18:00"
                              hora_maxima=_hora_maxima(db, camp), feriados=_feriados(db, camp),
                              letras=letras)  # a versão do 1º contato de cada empresa (app/versoes.py)
        if camp.tipo == "renovacao":
            from . import renovacao

            db.flush()
            renovacao.depois_de_montar(db, camp)
            if ondas:  # certificado do mesmo contato vencendo bem depois: os próprios avisos, na mesma campanha
                r["tarefas"] += renovacao.montar_ondas(db, camp, cad, usuario, ondas)
            db.flush()
            renovacao.emails_no_dia_do_whatsapp(db, camp)  # o e-mail do aviso no dia do WhatsApp dele (26/11/2026)
        camp.etapa = (f"Pronta: {r['leads']} {'contatos' if camp.tipo == 'renovacao' else 'empresas'}, "
                      f"{r['tarefas']} mensagens"
                      + (f" ({len(r['pulados'])} puladas)" if r["pulados"] else "") + ".")
        if so_fixo:
            from .modelos import Notificacao

            camp.etapa += (f" {len(so_fixo)} empresas ainda sem WhatsApp (só telefone fixo): pesquise o contato na "
                           "internet e cadastre na campanha.")
            camp.so_fixo = ",".join(str(i) for i in so_fixo)
            db.add(Notificacao(usuario_id=usuario.id, link=f"/campanhas/{camp.id}#ligacoes",
                               texto=f"{len(so_fixo)} empresas da campanha \"{camp.nome}\" estão sem WhatsApp: pesquise e cadastre o número"))
        if ler_config(db, "aprovacao_obrigatoria") == "0":
            aprovar(db, camp, usuario)
        else:
            camp.status = "aguardando_aprovacao"
            sdr_notificar_aprovacao(db, camp)


def _hora_minima(db, camp: Campanha) -> str:
    """A partir de que horário saem os toques desta campanha ("" = o horário de envio geral)."""
    if camp.tipo != "renovacao":
        return ""
    from . import renovacao
    from .banco import config_da_ar

    with config_da_ar(db, camp.tenant_id):  # o horário da Renovação da marca da campanha (24/11/2026)
        return renovacao.hora_inicio(db)


def _hora_maxima(db, camp: Campanha) -> str:
    """Até que horário saem os toques desta campanha ("" = o horário de envio geral)."""
    if camp.tipo != "renovacao":
        return ""
    from . import renovacao
    from .banco import config_da_ar

    with config_da_ar(db, camp.tenant_id):
        return renovacao.hora_fim(db)


def _feriados(db, camp: Campanha) -> frozenset:
    """Dias em que os toques desta campanha não saem, além do fim de semana: os feriados de quem é a campanha
    (nacionais + estado + cidade dela, app/feriados.py; pedido da Maria em 18/11/2026) e, na Renovação, também os
    "Outros feriados" da tela dela."""
    from . import feriados

    dono = db.get(Usuario, camp.usuario_id) if camp.usuario_id else None
    if camp.tipo == "renovacao":
        from . import renovacao
        from .banco import config_da_ar

        with config_da_ar(db, camp.tenant_id):  # os "Outros feriados" da Renovação da marca da campanha
            return renovacao.dias_sem_envio(db, dono)
    return feriados.dias_sem_envio(db, dono)


def gerar(campanha_id: int) -> None:
    """Monta a campanha inteira de uma vez (testes e scripts)."""
    estado: dict = {}
    while not etapa_gerar(campanha_id, None, estado, float("inf")):
        pass


def sdr_notificar_aprovacao(db, camp: Campanha) -> None:
    """Avisa no sininho os administradores e gestores da marca da campanha (o aviso traz o nome dela). O Admin Master
    conta na MS, e recebe também o da campanha que ele mesmo criou dentro de outra marca e o da marca que não tem
    administrador nem gestor ativo."""
    from .modelos import Notificacao

    chefes = db.execute(select(Usuario).where(Usuario.perfil.in_(["admin", "gestor"]), Usuario.ativo.is_(True))
                        .order_by(Usuario.id)).scalars().all()
    da_marca = {u.id for u in sdr._da_mesma_ar(db, chefes, camp)} or {u.id for u in chefes if u.master}
    for u in chefes:
        if u.id in da_marca or u.id == camp.usuario_id:
            db.add(Notificacao(usuario_id=u.id, texto=f"Campanha \"{camp.nome}\" pronta: APROVAÇÃO NECESSÁRIA",
                               link=f"/campanhas/{camp.id}"))


def _falhou(campanha_id: int, erro: str) -> None:
    _anotar(campanha_id, "Não foi possível montar a campanha.", "erro", erro)


trabalhos.tipo("campanha", _falhou)(etapa_gerar)


def gerar_em_segundo_plano(campanha_id: int) -> None:
    _anotar(campanha_id, "Na fila: começa em até 1 minuto..." if config.NA_NUVEM else "Começando...", "gerando")
    trabalhos.iniciar("campanha", campanha_id)


def pode_corrigir(camp: Campanha) -> bool:
    """A campanha não foi montada (cidade sem empresas na base, segmento vazio...) e dá para trocar as escolhas e
    montar a MESMA campanha de novo: botão "Corrigir e montar de novo" (pedido da Maria em 24/11/2026: "sugiro uma
    opção para editar ou refazer campanha"). Só as da IA SDR: as de Empresas novas e de Renovação têm a busca e os
    avisos próprios."""
    return camp.status == "erro" and (camp.tipo or "parceiros") == "parceiros"


def etapa_personalizar(campanha_id: int, usuario_id: int, estado: dict, prazo: float) -> bool:
    """Troca a mensagem do PRIMEIRO passo de cada lead da campanha por uma mensagem escrita pela IA (em etapas)."""
    with sessao() as db:
        if "tarefas" not in estado:
            primeiras: dict[int, int] = {}
            for t in db.execute(select(Tarefa).where(Tarefa.campanha_id == campanha_id, Tarefa.status == "pendente")
                                .order_by(Tarefa.data, Tarefa.id)).scalars():
                if t.lead_id:
                    primeiras.setdefault(t.lead_id, t.id)
            estado.update(tarefas=list(primeiras.values()), i=0, feitas=0)
    tarefas = estado["tarefas"]
    for lote, proximo in trabalhos.em_lotes(tarefas, estado["i"], 1, prazo):
        with sessao() as db:
            campanha = db.get(Campanha, campanha_id)
            usar_config_da_ar(db, campanha.tenant_id)
            usuario = db.get(Usuario, usuario_id)
            tarefa = db.get(Tarefa, lote[0])
            # o texto pronto do ritmo humanizado não é trocado pela IA (15/12/2026), nem o das versões (25/12/2026)
            if (tarefa and tarefa.lead and tarefa.canal in ("whatsapp", "email") and not textos_prontos.do_ritmo(tarefa)
                    and not tarefa.versao):
                try:
                    r = ia.gerar_abordagem(db, tarefa.lead, usuario)
                except ia.ErroDaIA as erro:
                    campanha.status_ia = f"Parou: {erro}"[:120]
                    return True
                if tarefa.canal == "whatsapp":
                    tarefa.mensagem = r["mensagem_whatsapp"]
                else:
                    tarefa.assunto, tarefa.mensagem = r["assunto_email"], r["mensagem_email"]
                estado["feitas"] += 1
            campanha.status_ia = f"Personalizando: {proximo} de {len(tarefas)}"
        estado["i"] = proximo
    if estado["i"] < len(tarefas):
        return False
    with sessao() as db:
        db.get(Campanha, campanha_id).status_ia = f"Concluído: {estado['feitas']} mensagens personalizadas pela IA"
    return True


def _personalizacao_falhou(campanha_id: int, _erro: str) -> None:
    with sessao() as db:
        db.get(Campanha, campanha_id).status_ia = "Parou por um erro inesperado (veja o registro do sistema)."


trabalhos.tipo("personalizar", _personalizacao_falhou)(etapa_personalizar)


def personalizar(campanha_id: int, usuario_id: int) -> None:
    trabalhos.iniciar("personalizar", campanha_id, usuario_id)


# ---------------------------------------------------------------- Aprovação

def resumo_aprovacao(db, camp: Campanha) -> dict:
    # as empresas e os segmentos juntos: 1 ou 2 consultas por empresa deixavam a página de uma campanha grande lenta (25/12/2026)
    tarefas = db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id, Tarefa.status.in_(["rascunho", "pendente"]))
                         .options(selectinload(Tarefa.lead).selectinload(Lead.categoria))
                         .order_by(Tarefa.lead_id, Tarefa.data)).scalars().all()
    leads = {t.lead_id for t in tarefas}
    por_canal: dict[str, int] = {}
    for t in tarefas:
        por_canal[t.canal] = por_canal.get(t.canal, 0) + 1
    por_categoria: dict[str, int] = {}
    for lead_id in leads:
        lead = db.get(Lead, lead_id)
        nome = lead.categoria.nome if lead and lead.categoria else "Sem categoria"
        por_categoria[nome] = por_categoria.get(nome, 0) + 1
    automatico = ler_config(db, "enviar_email_automatico") == "1"
    from .integracoes import email_smtp

    return {"tarefas": tarefas, "leads": len(leads), "por_canal": por_canal, "por_categoria": por_categoria,
            "email_automatico": automatico and email_smtp.configurado(),
            "contatos_estimados": len(tarefas)}


def aprovar(db, camp: Campanha, usuario: Usuario, vagas_usadas: dict | None = None) -> int:
    """Rascunhos viram tarefas de verdade (datas a partir de hoje). Os WhatsApps entram nas vagas do número (app/vagas.py,
    pedido da Maria em 23/11/2026) e depois os e-mails nas vagas de e-mail da marca (app/vagas_email.py, 25/11/2026): o
    que não cabe no dia marcado vai para o próximo dia com vaga, sem acumular com as outras campanhas; `vagas_usadas`
    recebe o resumo (vagas.planejar; o do e-mail em "email") para a mensagem da tela."""
    rascunhos = db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id, Tarefa.status == "rascunho")).scalars().all()
    for t in [t for t in rascunhos if t.canal not in ("email", "whatsapp")]:
        t.status = "cancelada"  # campanhas antigas com ligação: a campanha só manda e-mail e WhatsApp
    rascunhos = [t for t in rascunhos if t.status == "rascunho"]
    if rascunhos and camp.tipo == "renovacao":
        from . import renovacao

        # aprovada depois do dia em que foi montada: as datas são contadas de novo do vencimento (empurrar tudo para
        # frente, como nas outras, jogaria avisos para depois do vencimento), com os dias, o horário e os feriados da
        # marca da campanha, seja quem aprova (o Admin Master fora das marcas usava os da plataforma; 26/11/2026)
        with config_da_ar(db, camp.tenant_id):
            rascunhos = renovacao.reajustar_na_aprovacao(db, camp, rascunhos)
    if rascunhos:
        primeiro = min(t.data for t in rascunhos)
        atraso = 0 if camp.tipo == "renovacao" else max(0, (date.today() - primeiro).days)
        minimo, maximo = _hora_minima(db, camp), _hora_maxima(db, camp)
        sem_envio = _feriados(db, camp)
        for t in rascunhos:
            t.status = "pendente"
            if (t.hora or "09:00").endswith(":00"):  # campanha montada antes (09:00 do passo): vira horário natural
                t.hora = cadencias.hora_natural(db, minimo=minimo, maximo=maximo)  # (escolhido à mão, como 10:20, fica)
            t.data = util.proximo_dia_util(t.data + timedelta(days=atraso)) if atraso else t.data
            while atraso and t.data in sem_envio:  # empurrada para frente: nunca para um feriado de quem envia
                t.data = util.proximo_dia_util(t.data + timedelta(days=1))
        _sem_horario_no_passado(db, rascunhos, minimo, maximo, sem_envio)
        if camp.tipo != "renovacao":  # Renovação: datas pelo vencimento (tem prazo)
            from . import vagas, vagas_email

            anterior = db.info.get("ar_config")
            usar_config_da_ar(db, camp.tenant_id)  # o horário, o ritmo e os limites da marca da campanha
            try:
                feito = {} if camp.envio_oficial else vagas.planejar(db, rascunhos, minimo=minimo, maximo=maximo)
                # depois do WhatsApp: o e-mail nunca vai para antes de onde ficou (continua depois do WhatsApp do toque)
                feito["email"] = vagas_email.planejar(db, rascunhos, minimo=minimo, maximo=maximo)
            finally:
                usar_config_da_ar(db, anterior)
            if vagas_usadas is not None:
                vagas_usadas.update(feito)
        if camp.tipo == "renovacao":
            from . import renovacao

            db.flush()
            # o e-mail do aviso no dia do WhatsApp dele, também nas campanhas montadas antes de 26/11/2026 (o e-mail
            # do WhatsApp do fim da tarde ia para o dia útil seguinte) e nas aprovadas depois do dia da montagem
            renovacao.emails_no_dia_do_whatsapp(db, camp)
    camp.status = "ativa"
    camp.aprovado_por_id = usuario.id if usuario else None
    camp.aprovado_em = agora()
    return len(rascunhos)


def _sem_horario_no_passado(db, tarefas: list[Tarefa], minimo: str = "", maximo: str = "",
                            feriados: frozenset = frozenset()) -> int:
    """Aprovada depois do horário marcado (ex.: montada de manhã e aprovada à tarde): o toque de hoje que já passou ganha
    um horário novo daqui a pouco (ou vai para o próximo dia, se o horário de envio de hoje acabou). Os toques seguintes
    da mesma empresa nunca ficam antes dele. Devolve quantos mudaram."""
    agora_txt = agora().strftime("%Y-%m-%d %H:%M")
    mudou = 0
    por_lead: dict[int, list[Tarefa]] = {}
    for t in tarefas:
        por_lead.setdefault(t.lead_id, []).append(t)
    for lista in por_lead.values():
        lista.sort(key=lambda t: (t.data, t.hora or "", t.id or 0))
        anterior = None
        for t in lista:
            if f"{t.data:%Y-%m-%d} {t.hora or '00:00'}" <= agora_txt:
                t.data, t.hora = cadencias.dia_e_hora_futuros(db, t.data, minimo=minimo, maximo=maximo,
                                                              feriados=feriados)
                mudou += 1
            if anterior and (t.data, t.hora or "") < (anterior.data, anterior.hora or ""):
                t.data, t.hora = cadencias.dia_e_hora_futuros(db, anterior.data, minimo=minimo, maximo=maximo,
                                                              feriados=feriados)
                if (t.data, t.hora) <= (anterior.data, anterior.hora or ""):
                    t.data, t.hora = cadencias.dia_e_hora_futuros(db, anterior.data + timedelta(days=1),
                                                                  minimo=minimo, maximo=maximo, feriados=feriados)
                mudou += 1
            anterior = t
    return mudou


def cancelar(db, camp: Campanha, usuario: Usuario) -> int:
    tarefas = db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id,
                                              Tarefa.status.in_(["rascunho", "pendente"]))).scalars().all()
    if camp.tipo == "renovacao":
        from . import renovacao

        renovacao.liberar_da_campanha(db, camp)  # quem não recebeu nenhum aviso volta para a fila da Renovação
    for t in tarefas:
        t.status, t.concluida_em, t.resultado = "cancelada", agora(), f"Campanha cancelada por {usuario.nome}"
        if t.lead and t.lead.status == "Abordagem criada":
            t.lead.status = "Pesquisando" if t.lead.pesquisado_em else "Novo"
    camp.status = "cancelada"
    return len(tarefas)


def cancelar_toques(db, tarefas: list[Tarefa], usuario: Usuario, origem: str = "Minha fila") -> int:
    """Botão Cancelar da Minha fila e de Envios: cancela só os toques escolhidos que ainda não saíram (os outros toques
    da empresa continuam). A empresa que fica sem nenhum toque em aberto volta para "Pesquisando"/"Novo", como ao
    cancelar a campanha, e pode entrar em outra campanha. Devolve quantos foram cancelados."""
    cancelados = 0
    afetados: dict[int, Lead] = {}
    for t in tarefas:
        if t.status not in ("pendente", "rascunho"):
            continue  # já saiu ou já foi cancelado
        t.status, t.concluida_em = "cancelada", agora()
        t.resultado = f"Cancelado por {usuario.nome} ({origem})"
        cancelados += 1
        if t.lead_id:
            afetados[t.lead_id] = t.lead
            historico(db, t.lead_id, "campanha", f"Envio de {config.CANAIS.get(t.canal, t.canal)} programado para "
                                                 f"{t.data:%d/%m} cancelado por {usuario.nome} ({origem}).", usuario)
    db.flush()
    for lead_id, lead in afetados.items():
        em_aberto = db.execute(select(Tarefa.id).where(Tarefa.lead_id == lead_id, Tarefa.tipo == "prospeccao",
                                                       Tarefa.status.in_(["pendente", "rascunho"])).limit(1)).first()
        if not em_aberto and lead is not None and lead.status == "Abordagem criada":
            lead.status = "Pesquisando" if lead.pesquisado_em else "Novo"
    return cancelados


def excluir(db, camp: Campanha, usuario: Usuario) -> None:
    """Apaga a campanha. Antes cancela o que estava programado; as empresas (leads) e o histórico das mensagens
    já enviadas continuam no sistema."""
    from sqlalchemy import delete, update

    from .modelos import Mensagem, Trabalho

    cancelar(db, camp, usuario)
    if camp.tipo == "renovacao":
        from . import renovacao

        renovacao.antes_de_excluir(db, camp)  # os certificados soltam a campanha (quem já recebeu aviso fica marcado)
    db.execute(update(Mensagem).where(Mensagem.campanha_id == camp.id).values(campanha_id=None))
    db.execute(delete(Tarefa).where(Tarefa.campanha_id == camp.id, Tarefa.status.in_(["cancelada", "rascunho"])))
    db.execute(update(Tarefa).where(Tarefa.campanha_id == camp.id).values(campanha_id=None))
    db.execute(delete(Trabalho).where(Trabalho.tipo.in_(["campanha", "personalizar"]), Trabalho.ref_id == camp.id))
    db.delete(camp)


def andamento(db, camp: Campanha) -> list[dict]:
    """Por empresa: cada toque da campanha (canal, data) e a situação: programado, enviado, não saiu, cancelado."""
    from .modelos import Mensagem

    # sem os textos, que aqui não aparecem, e com as empresas juntas (sem 1 consulta para cada uma)
    tarefas = db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id)
                         .options(selectinload(Tarefa.lead), load_only(Tarefa.lead_id, Tarefa.canal, Tarefa.data, Tarefa.hora,
                                                                       Tarefa.angulo, Tarefa.status, Tarefa.resultado))
                         .order_by(Tarefa.lead_id, Tarefa.data, Tarefa.id)).scalars().all()
    envios = {m.tarefa_id: m for m in db.execute(
        select(Mensagem.tarefa_id, Mensagem.status, Mensagem.criado_em, Mensagem.erro)
        .where(Mensagem.campanha_id == camp.id, Mensagem.tarefa_id.is_not(None)))}
    respondeu = set(db.execute(select(Mensagem.lead_id).where(Mensagem.campanha_id == camp.id,
                                                              Mensagem.respondida.is_(True))).scalars())
    linhas: dict[int, dict] = {}
    for t in tarefas:
        if not t.lead:
            continue
        linha = linhas.setdefault(t.lead_id, {"lead": t.lead, "toques": [], "respondeu": t.lead_id in respondeu})
        m = envios.get(t.id)
        if m:
            situacao = {"enviada": "enviado", "entregue": "enviado", "lida": "enviado", "na_fila": "na_fila",
                        "falhou": "falhou", "copiada": "manual"}.get(m.status, "enviado")
        else:
            situacao = {"rascunho": "rascunho", "pendente": "programado", "feita": "enviado", "cancelada": "cancelado",
                        "pulada": "cancelado"}.get(t.status, t.status)
        linha["toques"].append({"canal": t.canal, "data": t.data, "hora": t.hora or "", "angulo": t.angulo, "situacao": situacao,
                                "quando": m.criado_em if m else None, "erro": m.erro if m else ""})
        linha.setdefault("tarefas", []).append(t)
    for linha in linhas.values():  # tirada da campanha: nada mais sai para ela
        tarefas = linha.pop("tarefas")
        linha["removida"] = all(t.status == "cancelada" and (t.resultado or "").startswith("Removido da campanha")
                                for t in tarefas)
        linha["motivo"] = (tarefas[0].resultado or "").partition(": ")[2] if linha["removida"] else ""
    return sorted(linhas.values(), key=lambda l: l["removida"])


def mensagens_para_teste(db, campanhas_ids: list[int]) -> dict[int, dict[str, int]]:
    """Quantas mensagens de e-mail e de WhatsApp (ainda não enviadas) cada campanha tem: {id: {"email": n, "whatsapp": n}}.
    Quem conta é o banco, com a regra de _texto_do_canal: a página de uma campanha trazia todos os textos de até 50 delas
    só para isto (25/12/2026)."""
    contagem: dict[int, dict[str, int]] = {i: {"email": 0, "whatsapp": 0} for i in campanhas_ids}
    if not campanhas_ids:
        return contagem

    def tem(texto):
        return func.trim(texto, " \t\r\n") != ""

    def com_texto(canal: str, reserva):
        return func.count(case((or_(and_(Tarefa.canal == canal, tem(Tarefa.mensagem)), tem(reserva)), 1)))

    for cid, email, whatsapp in db.execute(
            select(Tarefa.campanha_id, com_texto("email", Tarefa.mensagem_email), com_texto("whatsapp", Tarefa.mensagem_whatsapp))
            .where(Tarefa.campanha_id.in_(campanhas_ids), Tarefa.status.in_(["rascunho", "pendente"]))
            .group_by(Tarefa.campanha_id)):
        contagem[cid] = {"email": email, "whatsapp": whatsapp}
    return contagem


def _texto_do_canal(t: Tarefa, canal: str) -> tuple[str, str]:
    """(assunto, texto) do toque no canal pedido: a mensagem principal ou o modelo guardado do outro canal."""
    if t.canal == canal and (t.mensagem or "").strip():
        return t.assunto or "", t.mensagem
    if canal == "whatsapp":
        return "", (t.mensagem_whatsapp or "").strip()
    if canal == "email":
        return t.assunto_email or t.assunto or "", (t.mensagem_email or "").strip()
    return "", ""


def enviar_teste(db, camp: Campanha, usuario: Usuario, canal: str, destino: str,
                 empresas: int = 1, todos_os_toques: bool = False) -> dict:
    """Ambiente de teste: manda as mensagens de UM canal da campanha (e-mail ou WhatsApp) para o e-mail/WhatsApp DE
    QUEM ESTÁ TESTANDO, com "[TESTE]" no começo. Nenhum lead recebe nada, nada conta nos limites e a campanha
    não muda de situação. "com_visual" = quantos foram com o HTML (e-mail) ou a imagem (WhatsApp) do visual."""
    from . import conexoes
    from .integracoes import email_smtp, whatsapp_leads

    tarefas = db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id,
                                              Tarefa.status.in_(["rascunho", "pendente"]))
                         .order_by(Tarefa.lead_id, Tarefa.data, Tarefa.id)).scalars().all()
    tarefas = [t for t in tarefas if _texto_do_canal(t, canal)[1]]
    if duas := versoes.em_teste(camp):  # teste A/B do 1º contato: uma empresa de cada versão por vez
        da_versao: dict[str, list[int]] = {}
        for t in tarefas:
            if t.lead_id not in (delas := da_versao.setdefault(t.versao or "fora", [])):
                delas.append(t.lead_id)
        ordem = {i: (n, letra) for letra, delas in da_versao.items() for n, i in enumerate(delas)}
        tarefas.sort(key=lambda t: ordem[t.lead_id])
    escolhidas, leads = [], []
    for t in tarefas:
        if t.lead_id not in leads:
            if len(leads) >= max(1, min(empresas, 5)):
                continue
            leads.append(t.lead_id)
        elif not todos_os_toques:
            continue
        escolhidas.append(t)
    feito = {"enviadas": 0, "erros": [], "com_visual": 0}
    numero, conta = "", None
    if canal == "email" and escolhidas:
        try:
            conta = contas_email.para_enviar(db, usuario)
        except contas_email.SemConta as erro:
            feito["erros"].append(f"E-mail: {erro}")
            return feito
    if canal == "whatsapp" and escolhidas:
        try:
            numero = conexoes.da_campanha(db, camp) or conexoes.para_enviar(db, usuario, camp.tenant_id)
        except conexoes.SemNumero as erro:
            feito["erros"].append(f"WhatsApp: {erro}")
            return feito
    for t in escolhidas:
        empresa = t.lead.empresa if t.lead else "empresa"
        rotulo = f"[TESTE · {empresa} · {textos_prontos.nome_do_toque(t.angulo, t.acao)}" + (
            f" · versão {t.versao.upper()}]" if duas and t.versao else "]")
        assunto, texto = _texto_do_canal(t, canal)
        if textos_prontos.do_ritmo(t):
            texto = textos_prontos.com_a_saudacao_da_hora(texto)  # como no envio de verdade
        try:
            from . import visual

            if canal == "email":
                from . import marca

                # a marca da AR da campanha (o Admin Master testa por dentro da AR)
                assunto = marca.aplicar(assunto, usuario, camp.tenant_id)
                texto = marca.aplicar(texto, usuario, camp.tenant_id)
                html = visual.html_do_email(db, t, t.lead, usuario, f"{rotulo}\n\n{texto}")
                email_smtp.enviar(destino, f"[TESTE] {assunto or marca.da_pessoa(usuario, camp.tenant_id)['nome']}",
                                  f"{rotulo}\n\n{visual.texto_que_vai(db, t, texto, html)}", lead_id=None, conta=conta,
                                  html=html)
                feito["com_visual"] += bool(html)
            else:
                # no teste a imagem vai mesmo para contato frio: quem recebe é a própria pessoa que testa
                imagem = visual.imagem_do_whatsapp(db, t, t.lead, so_para_quem_conversou=False)
                from . import renovacao

                whatsapp_leads.enviar(destino, "Teste", f"{rotulo}\n\n{texto}", db=db, manual=True,
                                      usuario_id=usuario.id, conexao=numero, midia_id=imagem.id if imagem else None,
                                      arte=None if imagem or not config.WHATSAPP_PONTE
                                      else renovacao.arte_do_toque(db, t))
                feito["com_visual"] += bool(imagem)
            feito["enviadas"] += 1
        except (email_smtp.ErroEmail, whatsapp_leads.ErroWhatsAppLeads) as erro:
            feito["erros"].append(f"{'E-mail' if canal == 'email' else 'WhatsApp'}: {erro}")
            break
    return feito


def whatsapp_de_hoje(db, camp: Campanha) -> list[Tarefa]:
    """Mensagens de WhatsApp da campanha para hoje (ou atrasadas): enviadas com 1 clique na própria campanha."""
    return list(db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id, Tarefa.canal == "whatsapp",
                                                Tarefa.status == "pendente", Tarefa.data <= date.today())
                           .order_by(Tarefa.data, Tarefa.hora, Tarefa.id).limit(100)).scalars())


# ---------------------------------------------------------------- Fila e fim de cadência (rotina)

# Envios automáticos: um de cada vez por canal, sempre num intervalo diferente. E-mail: 3 a 4 minutos entre eles.
# WhatsApp: o de Configurações > Geral (intervalo_whatsapp, 8 a 12 minutos desde 17/11/2026).
# O relógio roda a cada minuto, então o próximo fica liberado entre 2,5 e 3,5 min depois: na prática sai 3 ou 4 min
# depois do anterior (sorteado), nunca vários no mesmo minuto.
INTERVALO_AUTOMATICO_SEG = (150, 210)


def _vez_do_canal(db, canal: str) -> bool:
    """Já passou o intervalo desde o último envio automático deste canal?"""
    if not config.ESPACAR_ENVIOS:
        return True
    return ler_config(db, f"proximo_envio_automatico:{canal}") <= agora().isoformat(timespec="seconds")


def intervalo_automatico(db, canal: str) -> tuple[float, float]:
    """Segundos entre dois envios automáticos do canal (a fila sorteia entre os dois). WhatsApp: o de Configurações >
    Geral (intervalo_whatsapp_min/max, em minutos), 8 a 12 desde 17/11/2026: o número do Paulo Lucas foi restringido
    pelo WhatsApp ("pode caracterizar envio de spam") depois de 66 mensagens no dia, 65 para quem nunca tinha
    respondido, uma a cada 3 a 4 minutos. Vale para CADA número (desde 23/11/2026; antes era um WhatsApp automático
    por vez para a plataforma toda e os números dividiam uns 75 envios por dia): vagas.por_hora conta as vagas com ele."""
    if canal != "whatsapp":
        return INTERVALO_AUTOMATICO_SEG
    minimo = max(1, ler_config_int(db, "intervalo_whatsapp_min", 8))
    maximo = max(minimo, ler_config_int(db, "intervalo_whatsapp_max", 12))
    return minimo * 60.0, maximo * 60.0


def texto_do_intervalo(db, canal: str = "whatsapp") -> str:
    """"8 a 12 minutos": o intervalo da fila automática, para as telas."""
    minimo, maximo = (round(s / 60) for s in intervalo_automatico(db, canal))
    return f"{minimo} minutos" if minimo == maximo else f"{minimo} a {maximo} minutos"


def _anotar_envio(db, canal: str) -> None:
    """Depois de um envio automático: sorteia quando o próximo deste canal pode sair."""
    import random

    if config.ESPACAR_ENVIOS:
        proximo = agora() + timedelta(seconds=random.uniform(*intervalo_automatico(db, canal)))
        gravar_config(db, f"proximo_envio_automatico:{canal}", proximo.isoformat(timespec="seconds"))


def _revezar(db, canal: str, linhas) -> list[int]:
    """Fila justa entre as ARs (white label, Fase 4): a vez vai primeiro para a AR que mandou há mais tempo; dentro
    da AR, a ordem de sempre. A regra da Maria (um envio automático por vez, 3 a 4 minutos entre eles) continua
    valendo para a plataforma toda: só muda QUEM tem a vez. `linhas` = (id da tarefa, AR)."""
    ultimos = ler_config_json(db, f"revezamento:{canal}", {}) or {}
    ordem = {id_: i for i, (id_, _ar) in enumerate(linhas)}
    return [id_ for id_, _ar in sorted(linhas, key=lambda l: (ultimos.get(str(l[1]), ""), ordem[l[0]]))]


def _anotar_vez(db, canal: str, ar) -> None:
    ultimos = ler_config_json(db, f"revezamento:{canal}", {}) or {}
    ultimos[str(ar)] = agora().isoformat(timespec="seconds")
    gravar_config(db, f"revezamento:{canal}", ultimos)


def _da_vez(db, consulta, ordem: list, por_marca: int):
    """O que a fila olha nesta rodada, (id da tarefa, AR): os primeiros `por_marca` toques de CADA marca, na `ordem` de
    sempre, para o _revezar. O corte é por marca, e não um só para todas: a fila cheia de uma não tira a vez das outras.
    `consulta` pronta, com todos os filtros (Tarefa.id e Tarefa.tenant_id)."""
    vez = consulta.add_columns(func.row_number().over(partition_by=Tarefa.tenant_id, order_by=ordem).label("na_marca"),
                               func.row_number().over(order_by=ordem).label("na_fila")).subquery()
    return db.execute(select(vez.c.id, vez.c.tenant_id).where(vez.c.na_marca <= por_marca)
                      .order_by(vez.c.na_fila)).all()


def _ja_na_hora(hoje: date, hora: str):
    """Filtro SQL: toques de dias anteriores ou de hoje cujo horário já chegou. Antes isso era conferido um a um
    depois da consulta, e os toques de mais tarde ocupavam as vagas da consulta (limit) à toa."""
    return or_(Tarefa.data < hoje, and_(Tarefa.data == hoje, func.coalesce(Tarefa.hora, "") <= hora))


def _limite_da_campanha(motivo: str) -> bool:
    """O bloqueio é só desta campanha (limite diário da campanha): as outras campanhas continuam saindo."""
    return "desta campanha" in motivo.lower()


def _em_espera(db, canal: str) -> dict[str, str]:
    """As empresas cujo toque deu um erro inesperado hoje nesta fila: {lead: até quando ela espera}."""
    return (ler_config_json(db, EMPRESAS_EM_ESPERA.format(canal), {}) or {}).get(agora().date().isoformat(), {})


def _fazer_esperar(db, canal: str, em_espera: dict[str, str], t: Tarefa) -> None:
    """A empresa deste toque espera 30 min e, no resto do dia, fica no fim da fila (_as_em_espera_por_ultimo)."""
    em_espera[str(t.lead_id)] = (agora() + timedelta(minutes=30)).isoformat(timespec="seconds")
    gravar_config(db, EMPRESAS_EM_ESPERA.format(canal), {agora().date().isoformat(): em_espera})


def _as_em_espera_por_ultimo(em_espera: dict[str, str]) -> list:
    """O começo da ordem da fila: a empresa que sempre dá erro não toma a vez das outras."""
    leads = [int(lead) for lead in em_espera if lead.isdigit()]
    return [case((Tarefa.lead_id.in_(leads), 1), else_=0)] if leads else []


def _nao_saiu_por_erro(db, canal: str, t: Tarefa, inesperado: Exception, em_espera: dict[str, str], feito: dict) -> None:
    """Um erro que não é uma recusa no toque da vez, com o que era dele já desfeito (db.begin_nested): a empresa espera.
    Quem chama para a marca dele só nesta rodada: a próxima começa pelo toque seguinte dela."""
    log.error("Erro inesperado no toque %s da fila (%s)", t.id, canal, exc_info=inesperado)
    t.resultado = f"Não saiu: erro inesperado ({type(inesperado).__name__}). Avise quem cuida do sistema."
    _fazer_esperar(db, canal, em_espera, t)
    feito["erros"] += 1
    feito["inesperados"][t.tenant_id] = inesperado


def _conferir_email(db, t: Tarefa) -> tuple[str, object]:
    """Este e-mail da fila sai agora? Já com as configurações da marca dele. Devolve (o que houve, a conta por onde ele
    sai): "sai", "bloqueado" (só ele espera), "campanha" ou "marca" (ela chegou ao limite do dia: os outros dela também
    esperam) ou "" (a marca não envia agora, ou ele não sai mais)."""
    from . import feriados, renovacao

    lead = t.lead
    if ler_config(db, "enviar_email_automatico") != "1" or not mensagens.dentro_do_horario(db):
        return "", None  # esta AR desligou o envio sozinho ou está fora do horário dela
    if not sdr.recebe_automatico(lead, t) or not lead.email:  # aviso de renovação: menos SAIR, sempre (26/11/2026)
        t.status, t.concluida_em, t.resultado = "cancelada", agora(), "Automação parada para este lead"
        return "", None
    bloqueio = mensagens.bloqueio_de_envio(db, lead, "email", t.campanha_id)
    if bloqueio:
        if _limite_da_campanha(bloqueio):
            return "campanha", None
        return "marca" if "limite" in bloqueio.lower() and "domínio" not in bloqueio else "bloqueado", None
    if feriados.adiar_se_feriado(db, t):
        return "bloqueado", None  # feriado de quem envia: o toque passou para o próximo dia de envio
    if not renovacao.ajustar_a_etapa(db, t):
        return "", None  # Renovação: o aviso desta etapa já saiu por e-mail (este ficou cancelado)
    try:
        conta = conta_do_toque(db, t)
    except contas_email.SemConta as erro:
        _avisar_sem_conta(db, t, str(erro))
        return "bloqueado", None  # o responsável ainda não tem e-mail: espera e avisa
    if ler_config(db, _chave_pausa(conta)) > agora().isoformat(timespec="seconds"):
        return "bloqueado", None  # esta conta deu erro há pouco: espera antes de tentar de novo (as outras seguem)
    return "sai", conta


def processar_fila(db, maximo: int = 25) -> dict:
    """Envia os e-mails automáticos das campanhas aprovadas, respeitando horário, limites e o intervalo de 3 a 4
    minutos entre um e-mail e outro (_vez_do_canal). `sairam`: as marcas de que saiu e-mail; `inesperados`: {marca: o
    erro} das que pararam nesta rodada por um erro que não é uma recusa. Os dois contam para o aviso "Erro repetido"
    (rotinas._contar_por_marca)."""
    from .integracoes import email_smtp

    feito = {"enviados": 0, "bloqueados": 0, "erros": 0, "sairam": set(), "inesperados": {}}
    # white label: cada AR liga/desliga o envio e tem o próprio horário; a fila só para de vez se nenhuma quiser
    if not algum_valor(db, "enviar_email_automatico", "1") or not email_smtp.configurado():
        return feito
    if not mensagens.dentro_do_horario_de_alguma_ar(db):
        return feito
    if not _vez_do_canal(db, "email"):
        return feito  # o último e-mail automático saiu há menos de 3 minutos
    from . import renovacao

    if renovacao.encerrar_toques(db):  # aviso de renovação de certificado vencido ou renovado não sai
        db.flush()
    hora = agora().strftime("%H:%M")
    # Só o que já está na hora (filtro no banco) e uma consulta folgada: toques que esperam (responsável sem e-mail,
    # caixa pausada, campanha no limite do dia) não podem tomar as vagas e travar os das outras campanhas.
    consulta = (select(Tarefa.id, Tarefa.tenant_id).join(Campanha, Tarefa.campanha_id == Campanha.id)
                .where(Tarefa.status == "pendente", Tarefa.tipo == "prospeccao", Tarefa.canal == "email",
                       _ja_na_hora(date.today(), hora), Campanha.status == "ativa",
                       Campanha.aprovado_em.is_not(None),  # só campanhas aprovadas na IA SDR
                       # Empresas novas: o WhatsApp tem prioridade, o e-mail do toque só sai depois dele
                       ~and_(Campanha.tipo.in_(TIPOS_WHATSAPP_PRIMEIRO), _whatsapp_da_empresa_pendente(date.today())),
                       # nunca dois e-mails automáticos para a mesma empresa em menos de 20 h (17/11/2026)
                       ~_recebeu_ha_pouco(db, "email", Tarefa.lead_id)))
    em_espera = _em_espera(db, "email")
    ordem = [*_as_em_espera_por_ultimo(em_espera), Tarefa.data, Tarefa.hora, Tarefa.id]
    # Renovação: só de segunda a sexta, no horário e fora dos feriados DA MARCA (pedido da Maria; cada marca o seu
    # desde 24/11/2026): saem da rodada só os avisos das marcas que estão fora do horário agora
    fora = renovacao.ars_fora_do_horario(db)
    if fora:
        consulta = consulta.where(~and_(Campanha.tipo == renovacao.TIPO_CAMPANHA,
                                        renovacao.das_marcas(Tarefa.tenant_id, fora)))
    campanhas_no_limite: set[int] = set()
    ars_paradas: set = set()  # AR no limite dela ou com um erro inesperado nesta rodada: só ela espera (fila justa)
    receberam: set[int] = set()  # empresas que já ganharam e-mail nesta rodada (sem a pausa de 3-4 min: testes)
    for t in _em_lotes(db, _revezar(db, "email", _da_vez(db, consulta, ordem, max(maximo * 3, 400)))):
        if feito["enviados"] >= maximo:
            break
        if t.tenant_id in ars_paradas or t.lead_id in receberam:
            continue
        if em_espera.get(str(t.lead_id), "") > agora().isoformat(timespec="seconds"):
            continue  # o e-mail desta empresa deu um erro inesperado há pouco: a vez é das outras
        if t.campanha_id in campanhas_no_limite:
            feito["bloqueados"] += 1
            continue
        usar_config_da_ar(db, t.tenant_id)  # daqui em diante, as configurações da AR desta tarefa
        try:
            with db.begin_nested():  # um erro aqui desfaz só o que é deste toque, mesmo o que o banco recusar
                houve, conta = _conferir_email(db, t)
        except Exception as inesperado:  # noqa: BLE001 — o erro no toque de uma marca não para a fila das outras
            _nao_saiu_por_erro(db, "email", t, inesperado, em_espera, feito)
            ars_paradas.add(t.tenant_id)
            continue
        if houve != "sai":
            feito["bloqueados"] += bool(houve)
            if houve == "campanha":
                campanhas_no_limite.add(t.campanha_id)
            elif houve == "marca":
                ars_paradas.add(t.tenant_id)
            continue
        pausa = PAUSA_FILA_EMAIL
        try:
            erro = _enviar_email_da_tarefa(db, t, None, "Enviado automaticamente pela fila", conta,
                                           registrar_erro_da_caixa=False)
            db.flush()  # o banco recusou o registro do envio? o erro aparece aqui, e não no meio da vez de outra marca
        except Exception as inesperado:  # noqa: BLE001 — a conta de uma marca não para a fila das outras
            # ex.: senha ou endereço de envio com acento, que o servidor de e-mail nem chega a ver
            do_banco = isinstance(inesperado, SQLAlchemyError) or not db.is_active
            if do_banco:
                db.rollback()  # sem isto, nada mais grava nesta rodada, de marca nenhuma
            log.error("Erro inesperado no e-mail do toque %s", t.id, exc_info=inesperado)
            erro = (f"erro inesperado ({type(inesperado).__name__}). "
                    + ("Avise quem cuida do sistema." if do_banco else "Confira o endereço e a senha da conta de e-mail."))
            t.resultado = f"Não saiu: {erro}"
            # O problema pode ser só deste e-mail: a conta espera os 4 min entre dois e-mails (ele pode ter saído) e segue
            # com as outras empresas. A dele espera 30 min, para não receber o mesmo e-mail de novo logo. O dia e a hora
            # do toque ficam: o de hoje espera o WhatsApp da empresa, o atrasado não (_whatsapp_da_empresa_pendente), e
            # com outra data o toque seguinte dela sairia antes dele.
            pausa = 4
            _fazer_esperar(db, "email", em_espera, t)
        if erro == DESTINATARIO_RECUSADO:
            feito["erros"] += 1
            if config.ESPACAR_ENVIOS:
                _anotar_vez(db, "email", t.tenant_id)  # a tentativa valeu a vez desta AR: a próxima é de outra
                _anotar_envio(db, "email")  # o servidor foi chamado: o próximo também espera o intervalo
                break
            continue  # só o e-mail deste lead não sai: a fila segue com os outros
        if erro:
            feito["erros"] += 1
            gravar_config(db, _chave_pausa(conta), (agora() + timedelta(minutes=pausa)).isoformat(timespec="seconds"))
            log.warning("Conta de e-mail %s pausada por %s min: %s", contas_email.chave(conta), pausa, erro)
            _avisar_caixa_com_erro(db, t, conta, erro)
            continue  # problema nesta caixa de envio: não insiste nela agora
        feito["enviados"] += 1
        feito["sairam"].add(t.tenant_id)
        receberam.add(t.lead_id)
        _anotar_vez(db, "email", t.tenant_id)
        if config.ESPACAR_ENVIOS:
            _anotar_envio(db, "email")
            break  # um por vez: o próximo sai daqui a 3 ou 4 minutos
    usar_config_da_ar(db, None)
    return feito


DESTINATARIO_RECUSADO = "destinatario"
PAUSA_FILA_EMAIL = 15  # minutos sem tentar depois de um erro da caixa de envio
# Configuração da plataforma, uma por fila ("email" e "whatsapp"): {o dia: {lead: até quando ele espera}} (_em_espera)
EMPRESAS_EM_ESPERA = "fila_{}_em_espera"


def _chave_pausa(conta) -> str:
    return "fila_email_pausada_ate:" + contas_email.chave(conta)


def conta_do_toque(db, t: Tarefa, usuario: Usuario | None = None):
    """Conta de e-mail por onde sai o toque: a do responsável pelo lead, da marca da campanha (app/contas_email.py)."""
    from . import conexoes

    return contas_email.para_enviar(db, conexoes.responsavel(db, t.lead, usuario, t),
                                    conexoes.marca_do_envio(db, t.lead, t))


def _avisar_caixa_com_erro(db, t: Tarefa, conta, erro: str) -> None:
    """A caixa de envio recusou (senha errada, servidor fora): um aviso por dia para cada pessoa que cuida dela —
    o responsável pelo lead e quem pode trocar a senha da conta (principal: os administradores)."""
    from . import alertas, autorizacao, conexoes
    from .modelos import Notificacao

    alertas.caixa_com_erro(db, contas_email.chave(conta), erro)  # 1 hora assim: aviso por e-mail aos administradores
    hoje = date.today().isoformat()
    pessoas = {}
    quem = conexoes.responsavel(db, t.lead, None, t)
    if quem is not None:
        pessoas[quem.id] = quem
    if conta is None or conta.principal:
        for u in db.execute(select(Usuario).where(Usuario.ativo.is_(True))).scalars():
            if autorizacao.pode(u, "email.gerenciar_todas"):
                pessoas[u.id] = u
    elif conta.dono_id:
        pessoas.setdefault(conta.dono_id, None)
    for uid in pessoas:
        marca = f"aviso_caixa_email:{contas_email.chave(conta)}:{uid}"
        if ler_config(db, marca) == hoje:
            continue
        gravar_config(db, marca, hoje)
        db.add(Notificacao(usuario_id=uid, link="/email",
                           texto=f"E-mails de campanha parados (eles esperam na fila): {erro}"[:300]))


def _avisar_sem_conta(db, t: Tarefa, motivo: str) -> None:
    """Responsável sem e-mail para enviar: avisa uma vez por dia (o toque continua esperando). O Admin Master pode ter o
    da MS e não ter o da marca da campanha: um aviso por marca."""
    from . import conexoes
    from .modelos import Notificacao

    quem = conexoes.responsavel(db, t.lead, None, t)
    if quem is None:
        return
    ar = conexoes.marca_do_envio(db, t.lead, t)
    marca = f"aviso_sem_email:{quem.id}" + (f":{ar}" if conexoes.marca_de_fora(db, quem, ar) else "")
    if ler_config(db, marca) == date.today().isoformat():
        return
    gravar_config(db, marca, date.today().isoformat())
    db.add(Notificacao(usuario_id=quem.id, link="/email", texto=f"E-mails de campanha esperando: {motivo}"[:300]))


def _enviar_email_da_tarefa(db, t: Tarefa, usuario: Usuario | None, resultado: str, conta=None,
                            registrar_erro_da_caixa: bool = True) -> str:
    """Envia o e-mail do toque e registra (enviada ou falhou). Devolve "" se saiu; DESTINATARIO_RECUSADO se o
    endereço do lead foi recusado (só este toque é cancelado); senão o erro (da caixa de envio ou falta de conta).
    conta: por onde sai (None = a do responsável pelo lead).
    registrar_erro_da_caixa=False (fila automática): erro da caixa de envio (senha, servidor) não vira "Não saiu" a
    cada tentativa; o toque só continua esperando e quem cuida da conta recebe um aviso por dia."""
    from .integracoes import email_smtp

    lead = t.lead
    if not email_validacao.utilizavel(db, lead):
        t.status, t.concluida_em = "cancelada", agora()
        t.resultado = f"E-mail não existe: {lead.email_motivo or 'endereço inválido'}"[:500]
        return DESTINATARIO_RECUSADO
    if conta is None:
        try:
            conta = conta_do_toque(db, t, usuario)
        except contas_email.SemConta as erro:
            return str(erro)
    from . import conexoes, marca

    from . import visual

    quem, ar = conexoes.responsavel(db, lead, usuario, t), conexoes.marca_do_envio(db, lead, t)
    t.assunto, t.mensagem = marca.aplicar(t.assunto, quem, ar), marca.aplicar(t.mensagem, quem, ar)
    if textos_prontos.do_ritmo(t):  # ritmo humanizado: "Olá, bom dia/boa tarde/boa noite!" pela hora do envio
        t.mensagem = textos_prontos.com_a_saudacao_da_hora(t.mensagem)
    html = visual.html_do_email(db, t, lead, quem, t.mensagem, email_smtp.link_descadastro(lead.id))
    corpo = visual.texto_que_vai(db, t, t.mensagem, html)  # do 2º toque em diante, só o HTML (23/11/2026)
    imagens = {}
    if not html:  # Renovação: a arte do aviso que foi no WhatsApp do mesmo aviso vai também no e-mail
        from . import renovacao

        html, imagens = renovacao.email_com_arte(db, t, t.mensagem, email_smtp.link_descadastro(lead.id))
        if not html and visual.usa_html_da_marca_na_renovacao(db, t):  # sem a arte: o e-mail com a marca
            html = visual.html_da_marca(db, t.tenant_id, t.mensagem, email_smtp.link_descadastro(lead.id))
    try:
        id_externo = email_smtp.enviar(lead.email, t.assunto or marca.da_pessoa(quem, ar)["nome"], corpo,
                                       lead_id=lead.id, conta=conta, html=html, **({"imagens": imagens} if imagens else {}))
    except email_smtp.ErroEmail as erro:
        do_lead = isinstance(erro, email_smtp.ErroDestinatario)
        if not do_lead and not registrar_erro_da_caixa:
            return str(erro) or "erro no servidor de e-mail"
        falha = mensagens.registrar(db, lead.id, "email", corpo, usuario, modo="api", status="falhou",
                                    assunto=t.assunto, tarefa_id=t.id, erro=str(erro), campanha_id=t.campanha_id,
                                    angulo=t.angulo, categoria_id=lead.categoria_id)
        falha.conexao = contas_email.chave(conta)
        if do_lead:
            email_validacao.marcar_invalido(db, lead, f"o servidor recusou o endereço ({str(erro)[:120]})", usuario)
            t.status, t.concluida_em, t.resultado = "cancelada", agora(), f"E-mail não saiu: {str(erro)[:200]}"
            historico(db, lead.id, "sistema", f"E-mail recusado: {erro} Confira o endereço do lead.", usuario, "email")
            return DESTINATARIO_RECUSADO
        return str(erro) or "erro no servidor de e-mail"
    saiu = mensagens.registrar(db, lead.id, "email", corpo, usuario, modo="api", status="enviada",
                               assunto=t.assunto, tarefa_id=t.id, id_externo=id_externo, campanha_id=t.campanha_id,
                               angulo=t.angulo, categoria_id=lead.categoria_id)
    saiu.conexao = contas_email.chave(conta)
    from . import alertas

    alertas.caixa_voltou(db, saiu.conexao)  # a caixa voltou a mandar: some o aviso "E-mails da fila não estão saindo"
    t.status, t.concluida_em, t.resultado = "feita", agora(), resultado
    registrar_contato(db, lead, "email", f"E-mail enviado pela IA SDR ({textos_prontos.nome_do_toque(t.angulo, t.acao)}).",
                      usuario)
    return ""


def para_disparar(db, camp: Campanha) -> dict[str, list[Tarefa]]:
    """Toques de hoje (ou atrasados) da campanha ativa que podem sair por clique, por canal: 1 por empresa. Usa o
    modelo guardado do outro canal quando o toque está marcado no outro canal."""
    feito: dict[str, list[Tarefa]] = {"whatsapp": [], "email": []}
    if camp.status != "ativa":
        return feito
    tarefas = db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id, Tarefa.status == "pendente",
                                              Tarefa.data <= date.today())
                         .order_by(Tarefa.data, Tarefa.hora, Tarefa.id)).scalars().all()
    vistos: dict[str, set] = {"whatsapp": set(), "email": set()}
    for t in tarefas:
        lead = t.lead
        if not sdr.recebe_automatico(lead, t):
            continue
        for canal in ("whatsapp", "email"):
            contato = lead.whatsapp if canal == "whatsapp" else lead.email  # WhatsApp em branco: não sai
            if contato and _texto_do_canal(t, canal)[1] and t.lead_id not in vistos[canal]:
                vistos[canal].add(t.lead_id)
                feito[canal].append(t)
    return feito


def trocar_canal(t: Tarefa, canal: str) -> None:
    """Passa o toque para o outro canal usando a versão reserva; o texto do canal antigo fica guardado como reserva."""
    if t.canal == canal:
        return
    assunto, texto = _texto_do_canal(t, canal)
    if t.canal == "email" and not t.mensagem_email:
        t.mensagem_email, t.assunto_email = t.mensagem, t.assunto
    if t.canal == "whatsapp" and not t.mensagem_whatsapp:
        t.mensagem_whatsapp = t.mensagem
    t.canal, t.mensagem, t.assunto = canal, texto, assunto


def texto_do_canal(t: Tarefa, canal: str) -> tuple[str, str]:
    return _texto_do_canal(t, canal)


FORA_DO_TESTE = " Esta empresa saiu da conta do teste A/B: ela já não recebe nenhuma das duas versões."


def editar_texto_do_canal(db, t: Tarefa, canal: str, texto: str, assunto: str = "") -> bool:
    """Grava o texto (e o assunto, no e-mail) da versão daquele canal: a principal ou a reserva. Devolve se a mudança tirou
    a empresa do teste A/B do 1º contato (versoes.escrita_a_mao)."""
    texto, antes = texto.strip(), _texto_do_canal(t, canal)
    if t.canal == canal:
        t.mensagem = texto
        if canal == "email":
            t.assunto = assunto[:200]
    elif canal == "whatsapp":
        t.mensagem_whatsapp = texto
    else:
        t.mensagem_email, t.assunto_email = texto, assunto[:200]
    return mudou_de_verdade(antes, _texto_do_canal(t, canal)) and versoes.escrita_a_mao(db, t)


def mudou_de_verdade(antes: tuple, depois: tuple) -> bool:
    """O assunto ou o texto mudou, sem contar espaços e quebras de linha (a caixa de texto da tela os muda sozinha)."""
    return [" ".join((x or "").split()) for x in antes] != [" ".join((x or "").split()) for x in depois]


def canais_do_toque(t: Tarefa) -> list[str]:
    """Canais em que o toque tem mensagem pronta (o marcado primeiro)."""
    outros = [c for c in ("email", "whatsapp") if c != t.canal]
    return [c for c in [t.canal] + outros if c in ("email", "whatsapp") and _texto_do_canal(t, c)[1]]


def enviar_toque_agora(db, t: Tarefa, usuario: Usuario, canal: str = "") -> str:
    """Clique em "Enviar agora" / "Enviar de novo" (Minha fila): manda este toque já, pelo canal dele, com as mesmas
    regras (horário, limites, controle de frequência, opt-out). Devolve "" se saiu ou o motivo de não ter saído."""
    lead = t.lead
    canal = canal or t.canal
    if canal not in ("email", "whatsapp"):
        return "Este toque não é de e-mail nem de WhatsApp."
    if not _texto_do_canal(t, canal)[1]:
        return f"Este toque não tem versão de {'e-mail' if canal == 'email' else 'WhatsApp'}."
    if canal == "whatsapp" and not (lead and (lead.whatsapp or "").strip()):
        return sdr.SEM_WHATSAPP
    if canal == "email" and not (lead and lead.email):
        return "Este lead não tem e-mail."
    original = (t.canal, t.mensagem, t.assunto, t.mensagem_whatsapp, t.mensagem_email, t.assunto_email, t.angulo,
                t.acao, t.passo_id)
    trocar_canal(t, canal)
    erro = _enviar_toque(db, t, usuario)
    if erro:  # não saiu: o toque volta ao canal (e ao aviso, renovacao.ajustar_a_etapa) que estava
        (t.canal, t.mensagem, t.assunto, t.mensagem_whatsapp, t.mensagem_email, t.assunto_email, t.angulo, t.acao,
         t.passo_id) = original
    return erro


def _enviar_toque(db, t: Tarefa, usuario: Usuario) -> str:
    lead = t.lead
    if not sdr.recebe_automatico(lead, t):
        return "A automação está parada para este lead (respondeu, opt-out ou está com alguém)."
    if not _texto_do_canal(t, t.canal)[1]:
        return "Este toque está sem mensagem."
    if not mensagens.dentro_do_horario(db):
        return "Fora do horário de envio (Configurações). Tente de novo no horário comercial."
    if t.campanha_id:
        from . import renovacao

        camp = db.get(Campanha, t.campanha_id)
        if camp is not None and camp.tipo == renovacao.TIPO_CAMPANHA:
            from .banco import config_da_ar

            with config_da_ar(db, camp.tenant_id):  # o horário da Renovação da marca da campanha (24/11/2026)
                fora = renovacao.fora_do_horario(
                    db, margem_minutos=renovacao.MARGEM_WHATSAPP_MINUTOS if t.canal == "whatsapp" else 0)
            if fora:
                return fora + "."
    if t.canal == "email" and not lead.email:
        return "Este lead não tem e-mail."
    bloqueio = mensagens.bloqueio_de_envio(db, lead, t.canal, t.campanha_id)
    if bloqueio:
        return bloqueio
    from . import renovacao

    if not renovacao.ajustar_a_etapa(db, t):  # Renovação: o texto da etapa dos dias que faltam (19/11/2026)
        return "Este aviso não sai mais: o aviso desta etapa já foi enviado para este cliente."
    t.status = "pendente"
    if t.canal == "email":
        erro = _enviar_email_da_tarefa(db, t, usuario, f"Enviado por {usuario.nome} (Minha fila)")
        if erro == DESTINATARIO_RECUSADO:
            return ("O e-mail deste lead foi recusado (endereço inválido ou inexistente). Corrija o e-mail na ficha "
                    "do lead; este toque foi cancelado.")
        if erro:
            return f"O e-mail não saiu: {erro}"
        return ""
    camp = db.get(Campanha, t.campanha_id) if t.campanha_id else None
    if camp is not None and camp.envio_oficial:  # Renovação pela API oficial da Meta (número oficial da AR)
        from . import whatsapp_oficial

        try:
            whatsapp_oficial.enviar_toque(db, t, usuario)
        except whatsapp_oficial.EnvioOficialRecusado as erro:
            return str(erro)
        t.resultado = f"Enviado por {usuario.nome} pela API oficial da Meta (Minha fila)"
        return ""
    try:
        sdr.enviar_whatsapp_conectado(db, t.mensagem, usuario, lead=lead, tarefa=t)
    except sdr.EnvioRecusado as erro:
        return str(erro)
    t.resultado = f"Enviado por {usuario.nome} (Minha fila)"
    return ""


def disparar(db, camp: Campanha, usuario: Usuario, canal: str) -> dict:
    """Clique em "Disparar campanha" (WhatsApp ou e-mail): manda AGORA, pelo canal escolhido, o toque de hoje de
    cada empresa. Continua 1 a 1, com horário, limites, controle de frequência e opt-out; o WhatsApp entra na fila
    do WhatsApp Leads (pausas e limite diário de lá). O que não sair agora continua programado."""
    from collections import Counter

    # "motivos": por que cada uma não saiu (antes tudo virava "controle de frequência ou opt-out", até o
    # WhatsApp em branco na ficha, e a pessoa não sabia o que corrigir)
    feito = {"enviados": 0, "bloqueados": 0, "erros": [], "parou": "", "motivos": Counter()}
    if canal not in ("whatsapp", "email"):
        return feito
    if not mensagens.dentro_do_horario(db):
        feito["parou"] = "fora do horário de envio (Configurações). Tente de novo no horário comercial"
        return feito
    if camp.tipo == "renovacao":
        from . import renovacao
        from .banco import config_da_ar

        with config_da_ar(db, camp.tenant_id):  # o horário da Renovação da marca da campanha (24/11/2026)
            fora = renovacao.fora_do_horario(
                db, margem_minutos=renovacao.MARGEM_WHATSAPP_MINUTOS if canal == "whatsapp" else 0)
        if fora:
            feito["parou"] = fora
            return feito
    for t in para_disparar(db, camp)[canal]:
        lead = t.lead
        trocar_canal(t, canal)
        bloqueio = mensagens.bloqueio_de_envio(db, lead, canal, t.campanha_id)
        if bloqueio:
            feito["bloqueados"] += 1
            if "limite" in bloqueio.lower() and "domínio" not in bloqueio:
                feito["parou"] = bloqueio
                break
            feito["motivos"][motivo_curto(bloqueio)] += 1
            continue
        if camp.tipo == "renovacao":
            from . import renovacao

            if not renovacao.ajustar_a_etapa(db, t):  # o texto da etapa dos dias que faltam (19/11/2026)
                feito["bloqueados"] += 1
                feito["motivos"]["o aviso desta etapa já tinha saído"] += 1
                continue
        if canal == "email":
            erro = _enviar_email_da_tarefa(db, t, usuario, f"Disparado por {usuario.nome}")
            if erro == DESTINATARIO_RECUSADO:
                feito["erros"].append(f"{lead.empresa}: e-mail recusado (endereço inválido)")
                continue
            if erro:
                feito["erros"].append(f"O e-mail não saiu: {erro}")
                break
        elif camp.envio_oficial:  # Renovação pela API oficial da Meta
            from . import whatsapp_oficial

            try:
                whatsapp_oficial.enviar_toque(db, t, usuario)
            except whatsapp_oficial.EnvioOficialRecusado as erro:
                texto_erro = str(erro)
                if whatsapp_oficial.problema_da_conta(erro):
                    feito["parou"] = texto_erro
                    break
                feito["bloqueados"] += 1
                feito["motivos"][motivo_curto(texto_erro)] += 1
                continue
            t.resultado = f"Disparado por {usuario.nome} pela API oficial da Meta"
        else:
            try:
                sdr.enviar_whatsapp_conectado(db, t.mensagem, usuario, lead=lead, tarefa=t)
            except sdr.EnvioRecusado as erro:
                texto_erro = str(erro)
                if any(p in texto_erro.lower() for p in ("limite", "desligado", "não conectou", "desconectado",
                                                           "whatsapp leads")):
                    feito["parou"] = texto_erro
                    break
                feito["bloqueados"] += 1
                feito["motivos"][motivo_curto(texto_erro)] += 1
                continue
            t.resultado = f"Disparado por {usuario.nome}"
        feito["enviados"] += 1
    return feito


def motivo_curto(texto: str) -> str:
    """Por que uma mensagem do disparo não saiu, em poucas palavras (as do mesmo motivo são contadas juntas)."""
    t = (texto or "").lower()
    if texto == sdr.SEM_WHATSAPP or "não tem whatsapp/telefone" in t:
        return "campo WhatsApp em branco na ficha"
    if "opt-out" in t:
        return "pediu para não receber mensagens (opt-out)"
    if "controle de frequência" in t:
        return "recebeu mensagem há pouco (controle de frequência)"
    if "inválido" in t or "anonimizado" in t:
        return "número marcado como inválido"
    if "contatos frios" in t and "pausad" in t:
        return "número pausado hoje: pedidos para sair"
    if "ritmo humanizado" in t and "fica pendente" in t:  # textos_prontos.perto_do_fim_do_whatsapp
        return ("fim do horário do WhatsApp (o ritmo humanizado não vai nos últimos "
                f"{textos_prontos.MARGEM_DO_WHATSAPP} minutos)")
    if "contatos frios" in t:
        return "número chegou ao teto de contatos frios do dia"
    return (texto or "motivo desconhecido").strip().rstrip(".")


def resumo_dos_motivos(motivos) -> str:
    """Ex.: "campo WhatsApp em branco na ficha (3); recebeu mensagem há pouco (controle de frequência) (1)"."""
    return "; ".join(f"{m} ({n})" for m, n in motivos.most_common())


def whatsapp_liberado(db, lead: Lead) -> bool:
    """A IA SDR só manda WhatsApp SOZINHA para quem já conversou com a MS: autorizou receber (consentimento)
    ou já mandou mensagem pelo WhatsApp. Nas campanhas que não saem sozinhas (campanhas_que_saem_sozinhas), o
    primeiro contato frio continua com 1 clique de uma pessoa
    (conexão por QR code + política do WhatsApp: mensagem automática para quem não conhece o número = bloqueio)."""
    return bool(lead.consentimento) or lead.id in leads_que_conversaram(db, [lead.id])


# Renovação (app/renovacao.py, pedido da Maria em 12/11/2026): "as mesmas funcionalidades das Empresas novas".
TIPOS_QUE_SAEM_SOZINHOS = ("empresas_novas", "renovacao")
# Empresas novas (pedido da Maria em 12/11/2026): quem tem WhatsApp e e-mail recebe os dois em cada toque, mas o WhatsApp
# tem prioridade: o e-mail do toque é marcado para umas 2 h depois dele (cadencias.depois_de) e a fila de e-mail só o
# solta depois que o WhatsApp da empresa saiu (_whatsapp_da_empresa_pendente). Renovação: igual. E-mail ATRASADO (marcado
# para um dia que já passou) não espera mais o WhatsApp: com a fila do WhatsApp cheia, os e-mails acumulavam junto
# (pedido da Maria em 17/11/2026: "soltar os e-mails").
TIPOS_WHATSAPP_PRIMEIRO = ("empresas_novas", "renovacao")
NOMES_DOS_TIPOS = {"empresas_novas": "campanha de Empresas novas aprovada",
                   "renovacao": "campanha de Renovação aprovada"}
DIAS_ATRASO_AUTOMATICO = 2  # toque com mais atraso que isto não sai sozinho (espera o clique): evita rajada
# A fila automática nunca manda duas mensagens do mesmo canal para a mesma empresa em menos que isto, mesmo com o
# intervalo mínimo desligado (0) em Configurações. WhatsApp: em 12/11/2026 a Britânica recebeu o 1º e o 2º toque com
# 10 minutos de diferença (1º toque atrasado + 2º do dia, com horas_entre_contatos_whatsapp = 0 na nuvem). E-mail
# (pedido da Maria em 17/11/2026): 8 empresas de Empresas novas receberam 2 e-mails no mesmo dia em 16-17/11 (dois
# toques marcados para o mesmo dia, ou dois atrasados soltos juntos, com 3 minutos de diferença), com
# horas_entre_contatos_email = 0 na nuvem. Cada canal tem o seu controle: um e-mail não segura o WhatsApp.
HORAS_MINIMAS_FILA_AUTOMATICA = 20
# Telas Envios e Minha fila (pedido da Maria em 30/11/2026: "você está misturando os programados com os atrasados"): o
# toque está ATRASADO quando passou mais que isto da hora marcada e ele ainda não saiu, de hoje ou de outro dia. A fila
# manda um WhatsApp a cada 8 a 12 minutos em cada número: sem a folga, quase todo envio apareceria atrasado por alguns
# minutos antes de sair. Mudou? Mude também o "30 minutos" dos textos de envios.html, fila.html e do LEIAME.
TOLERANCIA_ATRASO = timedelta(minutes=30)


def momento_do_toque(dia: date, hora: str | None) -> datetime:
    """O dia e a hora marcados do toque. Hora vazia ou inválida: 09:00, como as telas mostram."""
    try:
        return datetime(dia.year, dia.month, dia.day, int((hora or "")[:2]), int((hora or "")[3:5]))
    except ValueError:
        return datetime(dia.year, dia.month, dia.day, 9, 0)


def atrasado_desde(t: Tarefa, momento: datetime) -> datetime | None:
    """Desde quando o toque que ainda não saiu está atrasado (a hora que ele perdeu), ou None se não está. O que o
    sistema remarcou porque estava atrasado continua atrasado, desde a primeira hora perdida (t.atrasado_desde)."""
    if t.atrasado_desde is not None:
        return t.atrasado_desde
    marcado = momento_do_toque(t.data, t.hora)
    return marcado if marcado < momento - TOLERANCIA_ATRASO else None


def guardar_atraso(t: Tarefa, dia_antes: date, hora_antes: str | None, momento: datetime,
                   falhou: bool = False) -> None:
    """O sistema mudou sozinho o dia ou a hora do toque pendente `t`, que estava marcado para dia_antes às hora_antes.
    Se ele já estava atrasado, guarda a hora que ele perdeu (só a primeira), para as telas continuarem mostrando o
    atraso. `falhou`: o toque tentou sair na hora dele e não saiu (a nova tentativa vai para mais tarde): já conta como
    atrasado, sem esperar a folga. Só para as telas: as filas e as vagas seguem t.data/t.hora."""
    if t.status != "pendente" or t.atrasado_desde is not None or (t.data, t.hora) == (dia_antes, hora_antes):
        return
    antes = momento_do_toque(dia_antes, hora_antes)
    ja_atrasado = (antes <= momento) if falhou else (antes < momento - TOLERANCIA_ATRASO)
    if ja_atrasado:
        t.atrasado_desde = antes


def horas_minimas_automatico(db, canal: str = "whatsapp") -> int:
    """Intervalo entre duas mensagens automáticas do canal para a mesma empresa: o de Configurações, nunca menos de
    20 h."""
    return max(mensagens.horas_entre_contatos(db, canal), HORAS_MINIMAS_FILA_AUTOMATICA)


def _recebeu_ha_pouco(db, canal: str, lead_id):
    """Condição do banco (filas automáticas): a empresa recebeu mensagem deste canal há menos de
    horas_minimas_automatico. Mesma conta de mensagens.ultimo_envio: a resposta automática da IA não conta."""
    from .modelos import Mensagem

    return (select(Mensagem.id).where(
        Mensagem.lead_id == lead_id, Mensagem.canal == canal, Mensagem.direcao == "saida",
        Mensagem.angulo != "resposta", Mensagem.status.in_(mensagens.ENVIADAS),
        Mensagem.criado_em > agora() - timedelta(hours=horas_minimas_automatico(db, canal))).exists())


def ultimos_envios_recentes(db, ids, canal: str = "whatsapp") -> dict[int, datetime]:
    """Dos leads informados, os que receberam mensagem deste canal há menos de horas_minimas_automatico, com a hora do
    último envio: o toque automático deles espera completar o intervalo (a regra de _recebeu_ha_pouco). As telas
    Minha fila e Envios mostram quando o toque sai (17/11/2026)."""
    from .modelos import Mensagem

    ids = [i for i in set(ids or []) if i]
    if not ids:
        return {}
    desde = agora() - timedelta(hours=horas_minimas_automatico(db, canal))
    return dict(db.execute(select(Mensagem.lead_id, func.max(Mensagem.criado_em)).where(
        Mensagem.lead_id.in_(ids), Mensagem.canal == canal, Mensagem.direcao == "saida",
        Mensagem.angulo != "resposta", Mensagem.status.in_(mensagens.ENVIADAS), Mensagem.criado_em > desde)
        .group_by(Mensagem.lead_id)).all())


def leads_com_contato_recente(db, ids, canal: str = "whatsapp") -> set[int]:
    """Dos leads informados, os que receberam mensagem deste canal há menos de horas_minimas_automatico (o toque
    automático deles espera: a regra de _recebeu_ha_pouco)."""
    return set(ultimos_envios_recentes(db, ids, canal))


def leads_com_whatsapp_recente(db, ids) -> set[int]:
    """Dos leads informados, os que receberam WhatsApp há menos de 20 h (o toque automático deles espera)."""
    return leads_com_contato_recente(db, ids, "whatsapp")


@dataclass(frozen=True)
class JanelaDeEnvio:
    """Quando as filas automáticas enviam, para a previsão de saída nas telas Minha fila e Envios (pedido da Maria em
    17/11/2026: "coloque o horário exato que vai sair o disparo"): dia útil, dentro do horário de envio; na Renovação
    também sem os feriados e no horário dela (o WhatsApp para 10 minutos antes do fim, como na fila)."""
    inicio: str = "08:30"
    fim: str = "18:00"
    renov_inicio: str = "08:30"
    renov_fim: str = "18:00"
    feriados_renovacao: frozenset = frozenset()
    horas_whatsapp: int = HORAS_MINIMAS_FILA_AUTOMATICA
    horas_email: int = HORAS_MINIMAS_FILA_AUTOMATICA

    def horas(self, canal: str) -> int:
        return self.horas_email if canal == "email" else self.horas_whatsapp

    def proxima(self, momento: datetime, renovacao: bool = False, canal: str = "whatsapp") -> datetime | None:
        """O primeiro momento, a partir de `momento`, em que a fila automática pode enviar (None: nenhum horário nos
        próximos 15 dias, ex.: horário de envio vazio nas Configurações)."""
        from .renovacao import MARGEM_WHATSAPP_MINUTOS

        abre, fecha = cadencias._minutos(self.inicio, 0), cadencias._minutos(self.fim, 24 * 60)
        if renovacao:
            abre = max(abre, cadencias._minutos(self.renov_inicio, 0))
            fecha = min(fecha, cadencias._minutos(self.renov_fim, 24 * 60)
                        - (MARGEM_WHATSAPP_MINUTOS if canal == "whatsapp" else 0))
        if abre >= fecha:
            return None
        for dias in range(15):
            dia = momento.date() + timedelta(days=dias)
            if dia.weekday() >= 5 or (renovacao and dia in self.feriados_renovacao):
                continue
            meia_noite = datetime.combine(dia, datetime.min.time())
            inicio, fim = meia_noite + timedelta(minutes=abre), meia_noite + timedelta(minutes=fecha)
            if dias == 0:
                if momento >= fim:
                    continue
                return max(momento, inicio)
            return inicio
        return None


def janela_de_envio(db) -> JanelaDeEnvio:
    """A janela das filas automáticas com as configurações de agora (as da AR de quem vê a tela)."""
    from . import renovacao, util

    inicio = util.hora_hhmm(ler_config(db, "horario_envio_inicio"), "08:30")
    fim = util.hora_hhmm(ler_config(db, "horario_envio_fim"), "18:00")
    return JanelaDeEnvio(inicio=inicio, fim=fim, renov_inicio=renovacao.hora_inicio(db) or inicio,
                         renov_fim=renovacao.hora_fim(db) or fim, feriados_renovacao=renovacao.dias_sem_envio(db),
                         horas_whatsapp=horas_minimas_automatico(db, "whatsapp"),
                         horas_email=horas_minimas_automatico(db, "email"))


def campanhas_que_saem_sozinhas(db) -> dict[int, str]:
    """Campanhas cujo WhatsApp sai sozinho depois da aprovação, mesmo para quem nunca conversou com a MS
    ({id: tipo}): as de Empresas novas (pedido da Maria em 11/11/2026: "se eu aprovei a campanha, era para entrar na
    fila de disparos") e as de parceiros em que o admin ligou o "WhatsApp sai sozinho" (Campanha.whatsapp_sozinho,
    pedido de 12/11/2026). Saem pela mesma fila automática, com as mesmas travas: um a cada 3 minutos, limite por
    hora, por dia e por número, teto de contatos frios por número, horário de envio, controle de frequência e SAIR.
    Nas outras campanhas de parceiros o contato frio continua com o clique de uma pessoa."""
    linhas = db.execute(select(Campanha.id, Campanha.tipo).where(
        or_(Campanha.tipo.in_(TIPOS_QUE_SAEM_SOZINHOS), Campanha.whatsapp_sozinho.is_(True)),
        Campanha.status == "ativa", Campanha.aprovado_em.is_not(None))).all()
    return {cid: tipo for cid, tipo in linhas}


def motivo_automatico(automaticas, campanha_id) -> str:
    """Por que o WhatsApp desta campanha sai sozinho (para a Minha fila e o registro do envio)."""
    tipo = automaticas.get(campanha_id) if isinstance(automaticas, dict) else TIPOS_QUE_SAEM_SOZINHOS[0]
    if tipo in TIPOS_QUE_SAEM_SOZINHOS:
        return NOMES_DOS_TIPOS.get(tipo, "campanha aprovada")
    return "campanha aprovada com WhatsApp automático"


def toque_sai_sozinho(t: Tarefa, automaticas, hoje: date | None = None) -> bool:
    """O toque é de uma campanha que sai sozinha e não está atrasado demais?"""
    hoje = hoje or date.today()
    return t.campanha_id in automaticas and t.data >= hoje - timedelta(days=DIAS_ATRASO_AUTOMATICO)


def _toque_anterior_pendente():
    """Condição do banco: a mesma empresa tem, na mesma campanha, um WhatsApp anterior que ainda não saiu. Assim o
    "último contato" nunca sai antes da apresentação (ex.: 1º toque parado há dias esperando o clique e os
    seguintes chegando no dia deles)."""
    anterior = aliased(Tarefa)
    hora_ant, hora = func.coalesce(anterior.hora, ""), func.coalesce(Tarefa.hora, "")
    return (select(anterior.id).where(
        anterior.campanha_id == Tarefa.campanha_id, anterior.lead_id == Tarefa.lead_id, anterior.canal == "whatsapp",
        anterior.status == "pendente", anterior.id != Tarefa.id,
        or_(anterior.data < Tarefa.data,
            and_(anterior.data == Tarefa.data, or_(hora_ant < hora, and_(hora_ant == hora, anterior.id < Tarefa.id)))))
        .exists())


def _whatsapp_da_empresa_pendente(hoje: date):
    """Condição do banco (fila de e-mail): a mesma empresa tem, na mesma campanha, um WhatsApp marcado para antes (ou
    para a mesma hora) que ainda não saiu e ainda pode sair sozinho (até DIAS_ATRASO_AUTOMATICO de atraso, com o
    campo WhatsApp preenchido). Assim o e-mail das Empresas novas sai depois do WhatsApp; WhatsApp travado (esperando
    clique) ou sem número não segura o e-mail. E-mail atrasado (de um dia que já passou) não espera (17/11/2026)."""
    zap = aliased(Tarefa)
    dono = aliased(Lead)
    hora_zap, hora = func.coalesce(zap.hora, ""), func.coalesce(Tarefa.hora, "")
    return (select(zap.id).join(dono, dono.id == zap.lead_id).where(
        Tarefa.data >= hoje,  # o e-mail ainda é de hoje (ou de depois): atrasado sai sem esperar o WhatsApp
        zap.campanha_id == Tarefa.campanha_id, zap.lead_id == Tarefa.lead_id, zap.canal == "whatsapp",
        zap.status == "pendente", zap.id != Tarefa.id, zap.data >= hoje - timedelta(days=DIAS_ATRASO_AUTOMATICO),
        func.trim(func.coalesce(dono.whatsapp, "")) != "",
        or_(zap.data < Tarefa.data, and_(zap.data == Tarefa.data, hora_zap <= hora))).exists())


def emails_que_esperam_whatsapp(db, tarefas, hoje: date | None = None) -> set[int]:
    """Dos e-mails informados, os de Empresas novas que esperam o WhatsApp da mesma empresa sair primeiro (a mesma
    regra da fila de e-mail, _whatsapp_da_empresa_pendente), para as telas Minha fila e Envios."""
    hoje = hoje or date.today()
    # e-mail atrasado (de um dia que já passou) não espera o WhatsApp (17/11/2026)
    emails = [t for t in tarefas if t.canal == "email" and t.campanha_id and t.lead_id and t.data >= hoje]
    if not emails:
        return set()
    tipos = dict(db.execute(select(Campanha.id, Campanha.tipo).where(
        Campanha.id.in_({t.campanha_id for t in emails}))).all())
    emails = [t for t in emails if tipos.get(t.campanha_id) in TIPOS_WHATSAPP_PRIMEIRO]
    if not emails:
        return set()
    zaps: dict[tuple[int, int], list[tuple]] = {}
    for cid, lid, data, hora in db.execute(
            select(Tarefa.campanha_id, Tarefa.lead_id, Tarefa.data, Tarefa.hora).join(Lead, Lead.id == Tarefa.lead_id)
            .where(Tarefa.status == "pendente", Tarefa.canal == "whatsapp",
                   Tarefa.data >= hoje - timedelta(days=DIAS_ATRASO_AUTOMATICO),
                   func.trim(func.coalesce(Lead.whatsapp, "")) != "",
                   Tarefa.lead_id.in_({t.lead_id for t in emails}),
                   Tarefa.campanha_id.in_({t.campanha_id for t in emails}))):
        zaps.setdefault((cid, lid), []).append((data, hora or ""))
    return {t.id for t in emails if any(z <= (t.data, t.hora or "") for z in zaps.get((t.campanha_id, t.lead_id), []))}


def toques_com_anterior_pendente(db, tarefas, hoje: date | None = None) -> set[int]:
    """Dos toques de WhatsApp informados, os que estão parados atrás de um toque ATRASADO da mesma empresa (mesma
    campanha), para as telas Minha fila e Envios (a fila automática segue _toque_anterior_pendente). Na cadência
    normal (1º toque amanhã, 3º daqui a 3 dias) o seguinte não aparece como parado: ele sai depois do anterior."""
    hoje = hoje or date.today()
    tarefas = [t for t in tarefas if t.canal == "whatsapp" and t.campanha_id and t.lead_id]
    if not tarefas:
        return set()
    linhas = db.execute(select(Tarefa.id, Tarefa.campanha_id, Tarefa.lead_id, Tarefa.data, Tarefa.hora).where(
        Tarefa.status == "pendente", Tarefa.canal == "whatsapp",
        Tarefa.lead_id.in_({t.lead_id for t in tarefas}), Tarefa.campanha_id.in_({t.campanha_id for t in tarefas}))).all()
    primeiro: dict[tuple[int, int], tuple] = {}
    for tid, cid, lid, data, hora in linhas:
        chave, ordem = (cid, lid), (data, hora or "", tid)
        if chave not in primeiro or ordem < primeiro[chave]:
            primeiro[chave] = ordem
    parado = {chave for chave, (data, _hora, _tid) in primeiro.items() if data < hoje}  # o primeiro em aberto atrasou
    return {t.id for t in tarefas if (t.campanha_id, t.lead_id) in parado
            and primeiro[(t.campanha_id, t.lead_id)][2] != t.id}


def leads_que_conversaram(db, ids) -> set[int]:
    """Dos leads informados, os que já mandaram mensagem DE GENTE pelo WhatsApp (a regra de whatsapp_liberado, numa
    consulta só: a tela Minha fila confere centenas de toques de uma vez). Resposta de robô, chatbot ou ausência não
    conta (auditoria de 11/11/2026: 37 respostas de robô liberavam WhatsApp sozinho): as marcadas como "robo" e as
    antigas que têm cara de robô (sdr.e_resposta_automatica)."""
    from .modelos import Mensagem

    ids = [i for i in set(ids or []) if i]
    if not ids:
        return set()
    linhas = db.execute(select(Mensagem.lead_id, Mensagem.corpo).where(
        Mensagem.lead_id.in_(ids), Mensagem.canal == "whatsapp", Mensagem.status == "recebida",
        Mensagem.modo != "robo")).all()
    return {lid for lid, corpo in linhas if not sdr.e_resposta_automatica(corpo or "")}


def _em_lotes(db, ids: list[int], tamanho: int = 10):
    """As tarefas da fila em lotes de 10, com o lead junto (selectinload), na ordem dos ids. A rodada costuma parar no
    primeiro envio: antes ela trazia as 200 (ou 400) tarefas inteiras e cada lead numa consulta separada, a cada 3
    minutos (tráfego do Supabase grátis, 14/11/2026)."""
    for inicio in range(0, len(ids), tamanho):
        parte = ids[inicio:inicio + tamanho]
        carregadas = {t.id: t for t in db.execute(select(Tarefa).where(Tarefa.id.in_(parte))
                                                   .options(selectinload(Tarefa.lead))).scalars()}
        for tarefa_id in parte:
            if tarefa_id in carregadas:
                yield carregadas[tarefa_id]


def _whatsapp_da_fila(db, t: Tarefa, hoje: date, automaticas: dict, numeros: dict, usados: set) -> str:
    """Um WhatsApp da fila, já com as configurações da marca dele. Devolve o que houve: "enviado", "bloqueado" (só ele
    espera), "campanha" ou "marca" (ela chegou ao limite do dia: os outros dela também esperam), "desligado" (o WhatsApp
    Leads não responde: espera a fila toda) ou "" (ainda não é a vez dele, ou ele não sai mais)."""
    from . import feriados, renovacao

    lead = t.lead
    if ler_config(db, "enviar_whatsapp_automatico") != "1" or not mensagens.dentro_do_horario(db):
        return ""  # esta AR desligou o envio sozinho ou está fora do horário dela
    if not (lead.whatsapp or "").strip():
        return ""  # campo WhatsApp em branco: a mensagem espera alguém cadastrar o número
    automatica = toque_sai_sozinho(t, automaticas, hoje)
    if not sdr.recebe_automatico(lead, t) or not (t.mensagem or "").strip():
        return ""  # lead respondeu, saiu ou está com um humano (aviso de renovação: só quem pediu SAIR para)
    if not automatica and not whatsapp_liberado(db, lead):
        return ""  # contato frio de campanha de parceiros: fica na Agenda para o clique
    numero = _numero_do_envio(db, t, numeros)
    if config.ESPACAR_ENVIOS and numero and (numero in usados or not _vez_do_numero(db, numero)):
        return ""  # este número ainda está no intervalo (8 a 12 min): os envios dos outros números seguem
    if feriados.adiar_se_feriado(db, t):
        return "bloqueado"  # feriado da cidade (ou nacional) de quem envia: o toque passou para o próximo dia de envio
    if not renovacao.ajustar_a_etapa(db, t):
        return ""  # Renovação: o aviso desta etapa já saiu por WhatsApp (este ficou cancelado)
    try:
        sdr.enviar_whatsapp_conectado(db, t.mensagem, None, lead=lead, tarefa=t)
    except sdr.EnvioRecusado as erro:
        texto = str(erro).lower()
        if "ainda não conectou" in texto:  # o responsável não tem número: avisa (1 vez por dia) e segue
            _avisar_para_conectar(db, lead, t)
            return "bloqueado"
        if "número escolhido para esta campanha" in texto:  # desconectado: só esta campanha espera
            # antes das outras palavras: o nome dele vem no texto ("WhatsApp Leads 2")
            _avisar_numero_escolhido(db, db.get(Campanha, t.campanha_id), str(erro))
            return "bloqueado"
        if "limite" in texto and "este número" in texto:
            return "bloqueado"  # este número chegou ao limite: os leads de outros números seguem
        if _limite_da_campanha(texto):
            return "campanha"
        if "whatsapp leads" in texto or "desligado" in texto:
            return "desligado"
        return "marca" if "limite" in texto else "bloqueado"
    t.resultado = (f"Enviada sozinha ({motivo_automatico(automaticas, t.campanha_id)})" if automatica
                   else "Enviada sozinha pela IA SDR (contato já conversou com a empresa)")
    _anotar_vez(db, "whatsapp", t.tenant_id)
    if config.ESPACAR_ENVIOS and numero:
        _anotar_envio_do_numero(db, numero)  # o próximo DESTE número só daqui a 8 a 12 minutos
        usados.add(numero)
    return "enviado"


def processar_fila_whatsapp(db, maximo: int = 3) -> dict:
    """Envia pelo WhatsApp conectado (WhatsApp Leads) os passos de WhatsApp das campanhas aprovadas, só para
    leads liberados (ver whatsapp_liberado). Poucos por rodada: a fila de lá ainda aplica pausas e limite diário.
    `sairam` e `inesperados`: as marcas de que saiu WhatsApp e as que pararam por um erro, como em processar_fila."""
    from .integracoes import whatsapp_leads

    feito = {"enviados": 0, "bloqueados": 0, "erros": 0, "sairam": set(), "inesperados": {}}
    # white label: cada AR liga/desliga o envio e tem o próprio horário; a fila só para de vez se nenhuma quiser
    if not algum_valor(db, "enviar_whatsapp_automatico", "1") or not whatsapp_leads.configurado():
        return feito
    if not mensagens.dentro_do_horario_de_alguma_ar(db):
        return feito
    # a vez é de cada número (8 a 12 min entre um WhatsApp e outro do MESMO número; 23/11/2026): números diferentes
    # mandam ao mesmo tempo. Antes era um WhatsApp por vez para a plataforma toda (uns 75 por dia somando tudo)
    if not whatsapp_leads.status().get("disponivel"):
        return feito  # computador com o WhatsApp Leads desligado: tudo espera, nada se perde
    from . import renovacao

    if renovacao.encerrar_toques(db):  # aviso de renovação de certificado vencido ou renovado não sai
        db.flush()
    from .modelos import Mensagem

    hora = agora().strftime("%H:%M")
    hoje = date.today()
    # Só quem pode receber sozinho (filtro no banco): campo WhatsApp preenchido e contato que já conversou ou autorizou,
    # ou toque de campanha que sai sozinha depois da aprovação (Empresas novas ou com o WhatsApp automático ligado,
    # sem atraso grande).
    # Antes os toques frios (que esperam o clique e continuam pendentes) ocupavam as 200 vagas da consulta e os
    # liberados que viessem depois deles nunca saíam.
    conversou = (select(Mensagem.id).where(Mensagem.lead_id == Lead.id, Mensagem.canal == "whatsapp",
                                           Mensagem.status == "recebida", Mensagem.modo != "robo").exists())
    da_campanha_automatica = and_(or_(Campanha.tipo.in_(TIPOS_QUE_SAEM_SOZINHOS), Campanha.whatsapp_sozinho.is_(True)),
                                  Tarefa.data >= hoje - timedelta(days=DIAS_ATRASO_AUTOMATICO))
    recebeu_ha_pouco = _recebeu_ha_pouco(db, "whatsapp", Lead.id)
    consulta = (select(Tarefa.id, Tarefa.tenant_id).join(Campanha, Tarefa.campanha_id == Campanha.id)
                .join(Lead, Tarefa.lead_id == Lead.id)
                .where(Tarefa.status == "pendente", Tarefa.tipo == "prospeccao", Tarefa.canal == "whatsapp",
                       _ja_na_hora(hoje, hora), Campanha.status == "ativa", Campanha.aprovado_em.is_not(None),
                       func.coalesce(Lead.whatsapp, "") != "",
                       Campanha.envio_oficial.is_not(True),  # essas saem pela API oficial (whatsapp_oficial)
                       or_(Lead.consentimento.is_(True), conversou, da_campanha_automatica),
                       ~_toque_anterior_pendente(),  # o toque anterior da empresa sai primeiro
                       ~recebeu_ha_pouco))  # nunca dois WhatsApps automáticos para a mesma empresa em menos de 20 h
    # no mesmo dia, o aviso de renovação sai antes (tem prazo: o certificado vence) e divide melhor o limite de contatos
    # frios do número com as Empresas novas; depois, a conversa que já começou (o toque seguinte) antes do primeiro
    # toque de uma campanha nova (23/11/2026)
    em_espera = _em_espera(db, "whatsapp")
    ordem = [*_as_em_espera_por_ultimo(em_espera), Tarefa.data, case((Campanha.tipo == "renovacao", 0), else_=1),
             case((_ja_comecou(), 0), else_=1), Tarefa.hora, Tarefa.id]
    # Renovação: só de segunda a sexta, das 10:00 às 18:00 (pedido da Maria em 13/11/2026). O WhatsApp para uns minutos
    # antes do fim: ainda passa pela fila do computador do WhatsApp Leads e precisa chegar dentro do horário.
    # Cada marca com o horário e os feriados dela (24/11/2026).
    fora = renovacao.ars_fora_do_horario(db, margem_minutos=renovacao.MARGEM_WHATSAPP_MINUTOS)
    if fora:
        consulta = consulta.where(~and_(Campanha.tipo == renovacao.TIPO_CAMPANHA,
                                        renovacao.das_marcas(Tarefa.tenant_id, fora)))
    automaticas = campanhas_que_saem_sozinhas(db)
    campanhas_no_limite: set[int] = set()
    ars_paradas: set = set()  # AR no limite dela ou com um erro inesperado nesta rodada: só ela espera (fila justa)
    numeros: dict = {}  # (responsável, quem criou, campanha) -> número por onde sai
    usados: set = set()  # números que já mandaram nesta rodada (um por número por rodada)
    for t in _em_lotes(db, _revezar(db, "whatsapp", _da_vez(db, consulta, ordem, 200))):
        if feito["enviados"] >= maximo:
            break
        if t.tenant_id in ars_paradas or t.campanha_id in campanhas_no_limite:
            continue
        if em_espera.get(str(t.lead_id), "") > agora().isoformat(timespec="seconds"):
            continue  # o WhatsApp desta empresa deu um erro inesperado há pouco: a vez é das outras
        usar_config_da_ar(db, t.tenant_id)  # daqui em diante, as configurações da AR desta tarefa
        try:
            with db.begin_nested():  # um erro aqui desfaz só o que é deste toque, mesmo o que o banco recusar
                houve = _whatsapp_da_fila(db, t, hoje, automaticas, numeros, usados)
        except Exception as inesperado:  # noqa: BLE001 — o erro no toque de uma marca não para a fila das outras
            _nao_saiu_por_erro(db, "whatsapp", t, inesperado, em_espera, feito)
            ars_paradas.add(t.tenant_id)
            continue
        if houve == "enviado":
            feito["enviados"] += 1
            feito["sairam"].add(t.tenant_id)
            continue
        feito["bloqueados"] += bool(houve)
        if houve == "campanha":
            campanhas_no_limite.add(t.campanha_id)
        elif houve == "marca":
            ars_paradas.add(t.tenant_id)
        elif houve == "desligado":
            break
    usar_config_da_ar(db, None)
    return feito


def _numero_do_envio(db, t: Tarefa, guardados: dict) -> str | None:
    """O número por onde o WhatsApp deste toque vai sair (o mesmo que sdr.enviar_whatsapp_conectado escolhe,
    conexoes.do_envio). None = o responsável ainda não conectou nenhum número."""
    from . import conexoes

    lead = t.lead
    chave = (lead.vendedor_id if lead else None, t.usuario_id, t.campanha_id)
    if chave not in guardados:
        try:
            guardados[chave] = conexoes.do_envio(db, lead, None, t)
        except conexoes.SemNumero:
            guardados[chave] = None
    return guardados[chave]


def _vez_do_numero(db, numero: str) -> bool:
    """Já passou o intervalo (8 a 12 min) desde o último WhatsApp automático deste número?"""
    return ler_config(db, f"proximo_envio_automatico:whatsapp:{numero}") <= agora().isoformat(timespec="seconds")


def _anotar_envio_do_numero(db, numero: str) -> None:
    """Depois de um WhatsApp automático: sorteia quando o próximo deste número pode sair (8 a 12 min)."""
    import random

    proximo = agora() + timedelta(seconds=random.uniform(*intervalo_automatico(db, "whatsapp")))
    gravar_config(db, f"proximo_envio_automatico:whatsapp:{numero}", proximo.isoformat(timespec="seconds"))


def _ja_comecou():
    """Condição do banco: a empresa já recebeu algum toque desta campanha (a conversa começou): o toque seguinte sai
    antes do primeiro toque de outra empresa quando a fila aperta (pedido da Maria em 23/11/2026)."""
    feito = aliased(Tarefa)
    return select(feito.id).where(feito.campanha_id == Tarefa.campanha_id, feito.lead_id == Tarefa.lead_id,
                                  feito.status == "feita").exists()


def _avisar_para_conectar(db, lead: Lead, tarefa: Tarefa) -> None:
    """A IA SDR tem mensagem para sair, mas o responsável está sem WhatsApp conectado: avisa uma vez por dia. Número que
    está voltando sozinho ou com problema: manda ver a situação, porque conectar de novo não resolve. O Admin Master
    pode ter o da MS conectado e não ter um da marca da campanha: um aviso por marca, com o que resolve."""
    from . import conexoes
    from .banco import gravar_config
    from .modelos import Notificacao

    quem = conexoes.responsavel(db, lead, None, tarefa)
    if quem is None:
        return
    ar = conexoes.marca_do_envio(db, lead, tarefa)
    de_fora = conexoes.marca_de_fora(db, quem, ar)
    chave = f"aviso_conectar_{quem.id}" + (f":{ar}" if de_fora else "")
    if ler_config(db, chave) == date.today().isoformat():
        return
    gravar_config(db, chave, date.today().isoformat())
    # os que a tela mostra em Meu WhatsApp e servem para este envio: o dele (os do Admin Master) e, do dono, o principal
    numeros = conexoes.numeros_para_disparar(db, quem, ar)
    dele = [c.id for c in numeros if c.dono_id == quem.id]
    if de_fora and not dele:
        falta = ("o número compartilhado com você não está enviando agora. Veja a situação dele" if numeros else
                 f"você ainda não tem um número {de_fora}. Adicione um ou compartilhe um com você")
        db.add(Notificacao(usuario_id=quem.id, link="/whatsapp",
                           texto=f"WhatsApps de campanha {de_fora} esperando: {falta} na tela WhatsApp, ou passe a "
                                 f"campanha para uma pessoa {de_fora}."[:300]))
        return
    so_ver = any(conexoes.situacao(c).get("estado_codigo") in ("conectando", "iniciando", "erro") for c in dele)
    numero = f"o seu número {de_fora}".rstrip()
    fazer = f"{numero} não está conectado agora. Veja a situação dele" if so_ver else f"conecte {numero}"
    db.add(Notificacao(usuario_id=quem.id, link="/whatsapp",
                       texto=f"A IA SDR tem mensagens de WhatsApp esperando: {fazer} em WhatsApp > Meu WhatsApp."))


def _avisar_numero_escolhido(db, camp: Campanha, motivo: str) -> None:
    """O número escolhido para a campanha caiu, e só ela espera: avisa quem dispara, 1 vez por dia."""
    from .banco import gravar_config
    from .modelos import Notificacao

    chave = f"aviso_numero_escolhido:{camp.conexao_id}:{camp.usuario_id}"  # o número pode ser de mais de uma pessoa
    if not camp.usuario_id or ler_config(db, chave) == date.today().isoformat():
        return
    gravar_config(db, chave, date.today().isoformat())
    db.add(Notificacao(usuario_id=camp.usuario_id, link=f"/campanhas/{camp.id}",
                       texto=f"A campanha {camp.nome[:90]} está esperando. {motivo}"[:300]))


def dias_sem_resposta(db) -> int:
    """Quantos dias depois do último toque o lead vira "Sem resposta" (Configurações > Geral, de cada marca). No mínimo
    1: em branco ou 0, o lead não é encerrado logo depois do toque. No máximo 10 anos ("nunca", para quem escreve
    999999: um número desses estoura a conta das datas)."""
    return min(max(ler_config_int(db, "dias_sem_resposta", 3), 1), 3650)


def finalizar_cadencias(db) -> int:
    """Depois do último toque sem resposta: 'Perdido – Sem resposta'. Não continua infinitamente. Cada marca, também a
    suspensa, conta os dias dela (dias_sem_resposta)."""
    # Uma consulta por marca (antes era 1 + 1 por lead, a cada hora, o que fica lento na nuvem com muitos leads): lead
    # sem toque em aberto e cujo último toque feito/pulado foi antes do limite.
    em_aberto = select(Tarefa.lead_id).where(Tarefa.tipo == "prospeccao", Tarefa.status.in_(["pendente", "rascunho"]),
                                             Tarefa.lead_id.is_not(None))  # sem NULL: o NOT IN não pode falhar
    ultimo = (select(Tarefa.lead_id.label("lead_id"), func.max(Tarefa.concluida_em).label("quando"))
              .where(Tarefa.tipo == "prospeccao", Tarefa.status.in_(["feita", "pulada"]),
                     Tarefa.concluida_em.is_not(None), Tarefa.lead_id.is_not(None))
              .group_by(Tarefa.lead_id).subquery())
    total = 0
    for ar in [None, *db.execute(select(Tenant.id).execution_options(sem_filtro_de_ar=True)).scalars()]:
        with config_da_ar(db, ar):  # os dias e, na nota que o mudar_status refaz, os pesos da marca do lead
            limite = agora() - timedelta(days=dias_sem_resposta(db))
            for lead in db.execute(select(Lead).join(ultimo, ultimo.c.lead_id == Lead.id).where(
                    Lead.tenant_id == ar, Lead.status.in_(["Abordagem criada", "Contatado", "Aguardando resposta"]),
                    Lead.respondeu_em.is_(None), ultimo.c.quando < limite, Lead.id.not_in(em_aberto))).scalars().all():
                mudar_status(db, lead, "Perdido", None, "Sem resposta")
                historico(db, lead.id, "sistema", "Cadência concluída sem resposta: lead marcado como SEM RESPOSTA.")
                total += 1
    for camp in db.execute(select(Campanha).where(Campanha.status == "ativa")).scalars():
        pendentes = db.execute(select(func.count(Tarefa.id)).where(Tarefa.campanha_id == camp.id,
                                                                   Tarefa.status == "pendente")).scalar()
        if not pendentes and camp.aprovado_em:
            camp.status = "concluida"
    return total


def conferir_emails(db, camp: Campanha, maximo: int = 400) -> dict:
    """Confere os e-mails dos leads da campanha que ainda têm toque de e-mail pendente (domínio que não recebe
    e-mail ou endereço mal escrito) e tira os inválidos. Devolve {"conferidos", "invalidos", "toques_cancelados"}."""
    ids = list(dict.fromkeys(i for (i,) in db.execute(select(Tarefa.lead_id).where(
        Tarefa.campanha_id == camp.id, Tarefa.canal == "email", Tarefa.status.in_(["pendente", "rascunho"]),
        Tarefa.lead_id.is_not(None)))))[:maximo]
    feito = {"conferidos": 0, "invalidos": 0, "toques_cancelados": 0}
    for lead in db.execute(select(Lead).where(Lead.id.in_(ids))).scalars():
        feito["conferidos"] += 1
        antes = db.execute(select(func.count()).select_from(Tarefa).where(
            Tarefa.lead_id == lead.id, Tarefa.canal == "email", Tarefa.status.in_(["pendente", "rascunho"]))).scalar()
        lead.email_verificado_em = None  # confere de novo agora, mesmo que já tenha sido conferido
        if not email_validacao.utilizavel(db, lead):
            feito["invalidos"] += 1
            if lead.email_invalido:
                for t in db.execute(select(Tarefa).where(Tarefa.lead_id == lead.id, Tarefa.canal == "email",
                                                         Tarefa.status.in_(["pendente", "rascunho"]))).scalars():
                    t.status, t.concluida_em, t.resultado = "cancelada", agora(),                         f"E-mail não existe: {lead.email_motivo}"[:500]
            feito["toques_cancelados"] += antes
    return feito



# ---------------------------------------------------------------- E-mails que não existem: corrigir e reenviar

_CANCELADO_POR_EMAIL = ("E-mail não existe", "E-mail não saiu")


def emails_invalidos(db, camp: Campanha) -> list[dict]:
    """Empresas desta campanha com e-mail marcado como inexistente, para o time pesquisar o endereço certo.
    [{"lead", "toques_parados", "foi_devolvido"}]"""
    ids = {i for (i,) in db.execute(select(Tarefa.lead_id).where(Tarefa.campanha_id == camp.id,
                                                                  Tarefa.lead_id.is_not(None)))}
    if not ids:
        return []
    itens = []
    leads = db.execute(select(Lead).where(Lead.id.in_(ids), Lead.email_invalido.is_(True), Lead.opt_out.is_(False))
                       .order_by(Lead.empresa)).scalars()
    parados = dict(db.execute(select(Tarefa.lead_id, func.count()).where(
        Tarefa.campanha_id == camp.id, Tarefa.canal == "email", Tarefa.status == "cancelada",
        Tarefa.resultado.like("E-mail n%")).group_by(Tarefa.lead_id)).all())
    for lead in leads:
        if (lead.email_conferido or "") != lead.email:
            continue  # já corrigido: a marca antiga não vale
        itens.append({"lead": lead, "toques_parados": parados.get(lead.id, 0), "foi_devolvido": _foi_devolvido(lead)})
    return itens


def _foi_devolvido(lead: Lead) -> bool:
    """O e-mail chegou a sair e voltou (devolução ou recusa do servidor), em vez de ser barrado antes."""
    return bool(re.search(r"devolvido|recusou", lead.email_motivo or ""))


def corrigir_email(db, camp: Campanha, lead: Lead, novo: str, usuario: Usuario) -> dict:
    """Troca o e-mail do lead, tira a marca de inexistente e põe a empresa de volta no cronograma da campanha:
    os toques de e-mail parados voltam (datas empurradas para hoje em diante, mantendo o intervalo entre eles) e,
    se o e-mail tinha voltado, o último toque é reenviado hoje. Lança ValueError com o motivo se o endereço novo
    não serve. Devolve {"reativados", "reenvio"}."""
    from .leads_servico import limpar_campos

    novo = (novo or "").strip().lower()
    if not email_validacao.formato_valido(novo):
        raise ValueError("o e-mail está escrito errado. Confira e tente de novo (ex.: contato@escritorio.com.br)")
    if novo == (lead.email or "").lower():
        raise ValueError("é o mesmo e-mail que não existe. Pesquise o endereço certo da empresa")
    ok, motivo = email_validacao.conferir(novo)
    if ok is False:
        raise ValueError(motivo)
    antigo, devolvido = lead.email, _foi_devolvido(lead)
    lead.email = novo
    limpar_campos(lead)
    lead.email_invalido, lead.email_motivo, lead.email_conferido = False, "", lead.email
    lead.email_verificado_em = agora() if ok else None
    historico(db, lead.id, "contato", f"E-mail corrigido pelo time: {antigo} → {lead.email}. "
                                      "A empresa voltou para o cronograma da campanha.", usuario, "email")

    feito = {"reativados": 0, "reenvio": False}
    if camp.status not in ("aguardando_aprovacao", "ativa", "pausada"):
        return feito  # campanha encerrada/cancelada: só corrige o cadastro
    novo_status = "rascunho" if camp.status == "aguardando_aprovacao" else "pendente"
    parados = db.execute(select(Tarefa).where(
        Tarefa.campanha_id == camp.id, Tarefa.lead_id == lead.id, Tarefa.canal == "email",
        Tarefa.status == "cancelada").order_by(Tarefa.data, Tarefa.id)).scalars().all()
    parados = [t for t in parados if (t.resultado or "").startswith(_CANCELADO_POR_EMAIL)]
    hoje = date.today()
    if parados and novo_status == "pendente" and parados[0].data < hoje:
        atraso = hoje - parados[0].data  # empurra todos juntos: o intervalo entre os toques continua igual
        for t in parados:
            t.data = t.data + atraso
    for t in parados:
        # o dia novo é da correção do time: o toque não fica como "remarcado pelo sistema" (30/11/2026)
        t.status, t.concluida_em, t.resultado, t.atrasado_desde = novo_status, None, "", None
        feito["reativados"] += 1

    if devolvido and novo_status == "pendente":
        ultimo = db.execute(select(Tarefa).where(
            Tarefa.campanha_id == camp.id, Tarefa.lead_id == lead.id, Tarefa.canal == "email",
            Tarefa.status == "feita").order_by(Tarefa.concluida_em.desc(), Tarefa.id.desc())).scalars().first()
        if ultimo:
            db.add(Tarefa(tipo=ultimo.tipo, lead_id=lead.id, campanha_id=camp.id, passo_id=ultimo.passo_id,
                          usuario_id=ultimo.usuario_id, canal="email", data=hoje, hora=ultimo.hora or "09:00",
                          acao=f"Reenvio para o e-mail corrigido ({ultimo.acao})"[:250], assunto=ultimo.assunto,
                          mensagem=ultimo.mensagem, mensagem_whatsapp=ultimo.mensagem_whatsapp,
                          mensagem_email=ultimo.mensagem_email, assunto_email=ultimo.assunto_email,
                          angulo=ultimo.angulo, versao=ultimo.versao, status="pendente"))
            feito["reenvio"] = True
    return feito



# ---------------------------------------------------------------- Responsável diferente de quem criou a campanha

def _livre_para_campanha(lead: Lead) -> bool:
    """Ninguém conversou com a empresa ainda: pode passar para quem criou a campanha."""
    return lead.humano_id is None and lead.contatado_em is None and lead.respondeu_em is None


def responsaveis_diferentes(db, camp: Campanha) -> list[dict]:
    """Empresas da campanha (com envio ainda por fazer) cujo responsável não é quem criou a campanha: as mensagens
    estão assinadas por outra pessoa e sairiam pelo WhatsApp/e-mail dela. [{"lead", "responsavel", "pode_passar"}]"""
    if not camp.usuario_id or camp.status not in ("aguardando_aprovacao", "ativa", "pausada"):
        return []
    ids = {i for (i,) in db.execute(select(Tarefa.lead_id).where(
        Tarefa.campanha_id == camp.id, Tarefa.status.in_(["rascunho", "pendente"]), Tarefa.lead_id.is_not(None)))}
    if not ids:
        return []
    itens = []
    for lead in db.execute(select(Lead).where(Lead.id.in_(ids), Lead.vendedor_id.is_not(None),
                                              Lead.vendedor_id != camp.usuario_id).order_by(Lead.empresa)).scalars():
        itens.append({"lead": lead, "responsavel": db.get(Usuario, lead.vendedor_id),
                      "pode_passar": _livre_para_campanha(lead)})
    return itens


def _nomes_da_empresa(db, antigo: Usuario | None, ar: int | None) -> tuple[str, ...]:
    """Como os textos de `antigo` na marca `ar` chamam a empresa de quem escreve: o nome da marca, por extenso e curto,
    o da empresa que a pessoa representa (Minha conta) e os da MS, dos modelos do sistema."""
    from . import marca

    m = marca.da_ar(db, ar)
    nomes = {marca.MS["nome"], "MS Certificação", "MS Certificados", m["nome"], m["curto"],
             marca.da_pessoa(antigo, ar, db)["nome"]}
    return tuple(sorted(filter(None, nomes), key=len, reverse=True))


_EMOJI = "\u2600-\u27bf\ufe0f\u200d\U0001f000-\U0001faff"
_DE_NOVO = "(?:de novo|novamente|mais uma vez|outra vez)"
_DESPEDIDA = "(?i:abraços?|abs|abçs?|att|atenciosamente|cordialmente|grat[oa])"


def _sinais_de_quem_escreve(empresas: tuple[str, ...], pessoa: bool) -> list[tuple[str, str, str]]:
    """O que mostra, em volta do nome, que ele é o de quem escreve: (o que vem antes, o artigo, o que vem depois), em
    expressões para `_trocar_assinatura`. `empresas`: as de `_nomes_da_empresa`. `pessoa`: False quando quem escrevia
    era "a equipe" ("a equipe da MS" no meio do texto não é a assinatura)."""
    espaco, realce = r"[^\S\r\n]*+", "[*_~]*"  # realce: o negrito e o itálico do WhatsApp
    inicio = rf"(?:(?<![^\n])|[^\w\s*~]{realce}){espaco}"  # o começo da linha ou depois de um sinal
    fim = rf'[.!…;:)"”]|{espaco}(?:[{_EMOJI}]|\r?\n|$)'  # da frase ou da linha
    acaba = r"\s*(?:\([^()\n]*SAIR[^()\n]*\)\s*)?$"  # o texto, com a frase do SAIR ou sem ela

    def nossa(depois: str, sigla: bool = True) -> str:
        """O nome da nossa empresa e o que vem a seguir: com mais nome, é a de um cliente ("da MS Engenharia")."""
        nomes = "|".join(re.escape(n) for n in empresas if sigla or len(n) > 2) or "(?!)"
        return rf"{realce}(?:{nomes})(?={realce}(?:{depois}))"

    embaixo = nossa(rf"{espaco}[·|,()–—-]|\.?{espaco}(?:\r?\n|$)", sigla=False)  # "Ana - MS" pode ser o estado
    ao_lado = rf"{espaco}[·|/,(–—-]{espaco}{embaixo}"
    da_equipe = r"(?:d[ao] (?:equipe|time|área) (?:(?:de )?\w+ )?)?"  # "da equipe de parcerias da MS"
    da_empresa = (rf"(?:,? (?:(?:por )?aqui|{_DE_NOVO}))?,? {da_equipe}(?!do MS\b)d[ao] "  # "do MS": o estado
                  + nossa(rf",|{fim}| [(–—-]| (?:(?:por )?aqui|{_DE_NOVO}|[a-z]+ndo|e(?! [A-ZÀ-Ý]))\b"))
    segue = rf",| d[ao]\b| e\b| {_DE_NOVO}\b|{fim}|{ao_lado}"
    quem_fala = r"(?:(?:[Aa]qui )?[Qq]uem (?:te )?(?:fala|escreve)(?: aqui)?|[Aa]qui) é "
    # ao cliente: "Aqui é a Ana, da Contábil Silva?"; "..., tudo bem?" e "..., queria saber...?" são de quem escreve
    pergunta = rf"(?:(?! (?:tudo|como|quer\w+|gostaria|posso) )[^.:!…\n{_EMOJI}]){{0,120}}\?"
    apresentacao = [
        (rf"\b(?:{quem_fala}|(?:[Mm]eu nome é|[Ss]ou|[Mm]e chamo|Apresente-se:) )", "(?:(?<=[Ss]ou )[oa] )?", segue),
        (inicio + quem_fala, "[oa] ", rf"(?!{pergunta})(?:{segue})")]
    com_a_empresa = [(r"\b(?:[Éé]|[Ss]ou) ", "(?:[oa] )?", da_empresa), (inicio, "", da_empresa)]
    assinatura = [
        (rf"\n{espaco}", "",
         rf"{espaco}(?:\r?\n[^\n]++)?{acaba}|{ao_lado}|{espaco}\r?\n(?:[^\n]*+\n)?{espaco}{embaixo}"),
        (rf"\b{_DESPEDIDA}[.,!]*\s+(?:[–—]{espaco})?", "", rf"\.?{espaco}(?:[(|/·–—-]|\r?\n|$)|{ao_lado}"),
        (rf"(?:[!?…]|\b(?!profa\b)[a-zà-ÿ]{{5,}}\.)(?:[ \t]*[{_EMOJI}]+)?(?:[ \t]+|\s+[–—]{espaco})", "",
         rf"\.?{acaba}|{ao_lado}")]
    return apresentacao + (com_a_empresa if pessoa else []) + assinatura


def _trocar_assinatura(texto: str, velho: str, novo: str, completo: str = "", empresas: tuple[str, ...] = ()) -> str:
    """O nome de quem escreve passa de `velho` para `novo` nos textos do sistema, nos da IA e nos da equipe:
    - quem se apresenta: "Sou Ana, da...", "Aqui é a Ana, da...", "Meu nome é Ana e represento a...", "Me chamo Ana." e,
      no roteiro da ligação, "Apresente-se: Ana, da...". O artigo sai junto: o de quem entra pode ser outro;
    - o nome com a nossa empresa (`empresas`): "É a Ana, da MS...", "Oi, Carla! Ana, do Grupo Certy, por aqui.";
    - a assinatura: o nome sozinho numa das duas últimas linhas, com a empresa ao lado ou embaixo, depois de uma
      despedida ("Um abraço, Ana") ou da última frase ("... é só me avisar. Ana").
    O nome em outro lugar fica, porque pode ser o do cliente: "Olá, Ana!", "Aqui é a Ana, da Contábil Silva?",
    "Obrigado, Sra. Ana.". A quebra de linha pode ser a do navegador (CRLF), do texto salvo numa tela: a mensagem
    editada, o modelo em Templates. `completo`: o nome do cadastro de quem sai, para o texto escrito à mão com mais
    de um nome ("Sou Rosa do Carmo, ..."), que muda também quando quem entra tem o mesmo primeiro nome; vazio quando
    quem escrevia era "a equipe"."""
    primeiro, *outros = completo.split() or [""]
    nomes = [] if velho == novo else [re.escape(n) for n in (velho, util.primeiro_nome(completo)) if n]
    sobrenomes = "|".join(re.escape(n) for n in dict.fromkeys(outros) if not re.fullmatch("(?i:d[aeo]s?|e)", n))
    if sobrenomes:  # antes do primeiro nome sozinho: "Rosa do Carmo", "Rosa Souza"
        nomes.insert(0, rf"(?i:{re.escape(primeiro)}(?:[ \t]+(?:d[aeo]s?|e|{sobrenomes}))*[ \t]+(?:{sobrenomes}))")
    nome = "|".join(nomes)
    for antes, artigo, depois in _sinais_de_quem_escreve(empresas, pessoa=bool(completo)) if velho and nomes else ():
        if not re.search(nome, texto or ""):
            break
        texto = re.sub(rf"({antes}){artigo}([*_~]*)(?:{nome})(?=[*_~]*(?:{depois}))",
                       lambda m: f"{m[1]}{m[2]}{novo}", texto)
    return texto


def _passar_toques(db, toques: list[Tarefa], lead: Lead, antigo: Usuario | None, novo: Usuario) -> int:
    """Os toques do lead que ainda vão sair deixam de ser de `antigo`: `novo` assina e envia. Devolve quantos textos
    mudaram."""
    mudaram = 0
    de_antes, de_agora = (util.primeiro_nome(p.nome) if p and p.perfil != "parceiro" else "a equipe"
                          for p in (antigo, novo))
    completo = antigo.nome if antigo and antigo.perfil != "parceiro" else ""
    empresas = _nomes_da_empresa(db, antigo, lead.tenant_id)
    for t in toques:
        antes = (t.mensagem, t.mensagem_email, t.mensagem_whatsapp)
        de, para = de_antes, de_agora
        if textos_prontos.do_ritmo(t):  # ritmo humanizado: nome e sobrenome ("Meu nome é ..." e a assinatura)
            para = textos_prontos.quem_se_apresenta(db, lead, novo)
            de = textos_prontos.quem_se_apresenta(db, lead, antigo) if antigo and para else ""  # sem nome: fica
        t.mensagem, t.mensagem_email, t.mensagem_whatsapp = (
            _trocar_assinatura(texto, de, para, completo, empresas) for texto in antes)
        if antigo is None or t.usuario_id in (None, antigo.id):
            t.usuario_id = novo.id
        mudaram += (t.mensagem, t.mensagem_email, t.mensagem_whatsapp) != antes
    return mudaram


def passar_empresa(db, lead: Lead, antigo: Usuario | None, novo: Usuario, motivo: str, usuario: Usuario | None,
                   toques: list[Tarefa] | None = None) -> int:
    """A empresa passa de `antigo` para `novo` com os `toques` dela que faltam sair (None = todos os que estavam com
    `antigo`), e a reserva de 60 dias também muda de mãos, com o mesmo prazo. Devolve quantos textos mudaram (a
    assinatura)."""
    if toques is None:
        toques = db.execute(select(Tarefa).where(
            Tarefa.lead_id == lead.id, Tarefa.tipo == "prospeccao", Tarefa.status.in_(["rascunho", "pendente"]),
            Tarefa.usuario_id == (antigo.id if antigo else None))).scalars().all()
    mudaram = _passar_toques(db, toques, lead, antigo, novo)
    lead.vendedor_id = novo.id
    if antigo and lead.reservado_por_id == antigo.id:
        lead.reservado_por_id = novo.id
    historico(db, lead.id, "sistema", f"Responsável passou de {antigo.nome if antigo else 'ninguém'} para {novo.nome}"
                                      f"{motivo}.", usuario)
    return mudaram


def _por_sair(db, camp: Campanha, lead_id: int) -> list[Tarefa]:
    return db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id, Tarefa.lead_id == lead_id,
                                           Tarefa.status.in_(["rascunho", "pendente"]))).scalars().all()


def assumir_empresas(db, camp: Campanha, usuario: Usuario | None) -> dict:
    """Passa para quem criou a campanha as empresas com outro responsável (as que ninguém trabalhou ainda) e troca a
    assinatura das mensagens que ainda vão sair. Devolve {"empresas", "mensagens", "mantidas"}."""
    dono = db.get(Usuario, camp.usuario_id) if camp.usuario_id else None
    feito = {"empresas": 0, "mensagens": 0, "mantidas": 0}
    if dono is None:
        return feito
    for item in responsaveis_diferentes(db, camp):
        lead, antigo = item["lead"], item["responsavel"]
        if not item["pode_passar"]:
            feito["mantidas"] += 1
            continue
        feito["mensagens"] += _passar_toques(db, _por_sair(db, camp, lead.id), lead, antigo, dono)
        historico(db, lead.id, "sistema", f"Responsável passou de {antigo.nome if antigo else '?'} para {dono.nome} "
                                          f"(campanha \"{camp.nome}\"); assinatura das mensagens trocada.", usuario)
        lead.vendedor_id = dono.id
        feito["empresas"] += 1
    return feito


def pedir_dono(db, quem: Usuario, ar: int | None) -> dict | None:
    """A campanha é de uma pessoa da marca dela, que assina e envia pelo próprio WhatsApp e e-mail (23/12/2026). Quem não
    é da marca `ar` (o Admin Master dentro dela) diz de quem é a que está criando: {"da_marca": "do Grupo Certy",
    "pessoas": as de lá que criam campanhas}, para a tela perguntar (_dono_da_campanha.html). None = quem é da marca, que
    cria as próprias."""
    from . import autorizacao, conexoes

    da_marca = conexoes.marca_de_fora(db, quem, ar)
    return {"da_marca": da_marca, "pessoas": autorizacao.quem_tem(db, "campanhas.criar", ar)} if da_marca else None


def dono_escolhido(db, quem: Usuario, ar: int | None, escolhido,
                   assina: Usuario | None = None) -> tuple[Usuario | None, str]:
    """De quem é a campanha que `quem` está criando na marca `ar`: dele mesmo ou, quando a tela pergunta (pedir_dono), da
    pessoa da marca que ele escolheu (`escolhido` = o dono_id do formulário). `assina` = quem a marca já escolheu na
    configuração (Renovação, Empresas novas): a campanha é dessa pessoa, sem perguntar. Devolve (a pessoa, "") ou
    (None, o que falta)."""
    pedido = None if assina else pedir_dono(db, quem, ar)
    if pedido is None:
        return assina or quem, ""
    if not pedido["pessoas"]:
        return None, (f"Falta uma pessoa {pedido['da_marca']} para ser a dona da campanha: cadastre em Configurações > "
                      "Usuários.")
    pessoa = next((p for p in pedido["pessoas"] if p.id == util.para_int(escolhido)), None)
    return pessoa, "" if pessoa else f"Escolha de quem é a campanha: uma pessoa {pedido['da_marca']}."


def passar_para(db, camp: Campanha, novo: Usuario, usuario: Usuario | None) -> dict:
    """A campanha passa a ser de `novo`, uma pessoa da marca dela (23/12/2026): é ela quem assina o que falta sair, e tudo
    sai pelo WhatsApp e pelo e-mail dela. As empresas que estavam com o dono de antes vão junto, também as que já
    receberam um toque; as de outra pessoa da equipe continuam com ela, e quem já está em conversa com alguém fica como
    está. Devolve {"empresas", "mensagens"}."""
    from . import conexoes

    antigo = db.get(Usuario, camp.usuario_id) if camp.usuario_id else None
    camp.usuario_id = novo.id
    fixo = db.get(conexoes.ConexaoWhatsApp, camp.conexao_id) if camp.conexao_id else None
    if camp.conexao_id and (fixo is None or not conexoes.pode_disparar(novo, fixo, camp.tenant_id)):
        camp.conexao_id = ""  # o número escolhido não é da pessoa nova: volta ao automático
    feito = {"empresas": 0, "mensagens": 0}
    for lead in db.execute(select(Lead).where(Lead.id.in_(
            select(Tarefa.lead_id).where(Tarefa.campanha_id == camp.id)))).scalars().all():
        if lead.humano_id or lead.vendedor_id not in (None, antigo.id if antigo else None):
            continue
        feito["mensagens"] += passar_empresa(db, lead, antigo, novo, f", com a campanha \"{camp.nome}\"", usuario,
                                             toques=_por_sair(db, camp, lead.id))
        feito["empresas"] += 1
    return feito
