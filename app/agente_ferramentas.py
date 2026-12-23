"""O que o SDR Core consegue consultar no sistema (app/agente.py; pedido da Maria em 23/12/2026).

Vale para toda consulta daqui, venha da IA ou de uma resposta rápida (app/agente_atalhos.py):
- só lê: nada é criado, mudado, enviado nem agendado. Quem faz isso é a pessoa, nas telas;
- a marca é a da sessão de quem pergunta e nunca vem da IA: nenhuma ferramenta tem parâmetro para escolher outra. Além
  do filtro automático da sessão (isolamento.py), cada consulta diz a marca de novo;
- a pessoa só recebe aqui o que já vê nas telas: a permissão da tela e o alcance dela (autorizacao.py);
- telefone, e-mail e CPF não saem daqui, nem dentro dos textos livres: a resposta vai para a IA (docs/lgpd.md).
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func, or_, select

from . import autorizacao, campanhas, conexoes, config, isolamento, metricas, util
from .banco import agora
from .leads_servico import filtrar_por_usuario
from .modelos import (Cadencia, Campanha, Categoria, Certificado, Historico, Lead, Mensagem, MensagemWhatsApp,
                      Oportunidade, Produto, Tarefa, Usuario)

log = logging.getLogger(__name__)

LISTA = 15             # itens de uma lista (o total vai junto, e a tela mostra o resto)
TOQUES_DA_FILA = 600   # envios contados na fila, os atrasados primeiro (o mesmo da tela Minha fila)
MAXIMO_LETRAS = 12000  # resposta de uma ferramenta: mais que isso só encarece a pergunta

TIPOS_CAMPANHA = {"parceiros": "Parceria", "empresas_novas": "Empresas novas (venda)", "renovacao": "Renovação"}
SITUACOES_CAMPANHA = {"gerando": "sendo montada", "aguardando_aprovacao": "aguardando aprovação",
                      "ativa": "em andamento", "pausada": "pausada", "concluida": "concluída",
                      "cancelada": "cancelada", "erro": "não foi montada (erro)"}
SITUACOES_TOQUE = {"rascunho": "esperando a aprovação da campanha", "pendente": "programado", "feita": "enviado",
                   "pulada": "cancelado", "cancelada": "cancelado"}
SITUACOES_MENSAGEM = {"enviada": "enviada", "entregue": "entregue", "lida": "lida", "falhou": "não saiu (falhou)",
                      "recebida": "recebida", "copiada": "copiada para enviar à mão", "na_fila": "na fila para sair"}
SITUACOES_NA_CONVERSA = {"na_fila": "na fila para sair", "erro": "não saiu (falhou)", "cancelada": "cancelada"}
ANEXOS = {"imagem": "(foto)", "audio": "(áudio)", "documento": "(arquivo)"}
SITUACOES_OPORTUNIDADE = {"novas": "nova", "atendidas": "assumida", "descartadas": "descartada"}

SEM_LEAD = ("Não achei esse lead entre os que esta pessoa pode ver. Use search_leads para achar pelo nome ou peça para "
            "ela abrir a ficha do lead.")
SEM_CAMPANHA = ("Não achei essa campanha entre as que esta pessoa pode ver. Use search_campaigns para achar pelo nome ou "
                "peça para ela abrir a página da campanha.")


class ErroDaConsulta(Exception):
    """O que a ferramenta responde à IA quando não dá: sem acesso, registro que não existe ou pedido inválido."""


def limpo(texto, limite: int = 300) -> str:
    """Texto livre do sistema para a IA: sem telefone, e-mail nem CPF, sem linhas vazias e no tamanho certo."""
    linhas = [" ".join(linha.split()) for linha in util.tirar_contatos(str(texto or "")).splitlines()]
    texto = "\n".join(linha for linha in linhas if linha)
    return texto if len(texto) <= limite else texto[:limite - 1].rstrip() + "…"


def nome_limpo(empresa: str) -> str:
    """O nome da empresa sem os números que a Receita põe no nome do MEI (o último é o CPF do dono)."""
    return limpo(util.nome_para_mensagem(empresa), 160)


def _dia(valor) -> str:
    return util.so_data_br(valor)


def _quando(valor: datetime | None) -> str:
    return valor.strftime("%d/%m/%Y %H:%M") if valor else ""


def sem_vazios(dados: dict) -> dict:
    """Só os campos preenchidos: campo vazio gasta espaço e não diz nada à IA."""
    return {k: v for k, v in dados.items() if v not in (None, "", [], {})}


class Consultas:
    """As consultas de uma pergunta: da pessoa `usuario`, dentro da marca `ar` (a mesma da sessão `db`)."""

    def __init__(self, db, usuario: Usuario, ar: int):
        if not ar or ar < 1 or isolamento.ar_da_sessao(db) != ar:
            raise ValueError("O SDR Core só consulta dentro de uma marca, na sessão dela.")
        self.db, self.usuario, self.ar = db, usuario, ar
        # os leads que entraram na resposta: anonimizar um deles apaga as mensagens que o citam (LGPD)
        self.leads: set[int] = set()

    # ------------------------------------------------------------ o que toda consulta usa
    def pode(self, permissao: str, obj=None) -> bool:
        return autorizacao.pode(self.usuario, permissao, *([obj] if obj is not None else []))

    def _exige(self, *permissoes: str) -> None:
        """Basta ter uma delas. É aqui que a permissão vale: a IA conhece todas as ferramentas (`para_a_ia`)."""
        if not any(self.pode(p) for p in permissoes):
            raise ErroDaConsulta("Esta pessoa não tem acesso a essa tela. Diga isso a ela, com educação, e que quem "
                                 "libera é o administrador da marca, em Configurações > Permissões.")

    def _da_marca(self, consulta, *classes):
        for cls in classes:
            consulta = consulta.where(cls.tenant_id == self.ar)
        return consulta

    def _campanha_daqui(self, cls):
        """Sem campanha ou de uma campanha desta marca. Antes de 22/12/2026 uma campanha podia usar a ficha de outra
        marca, e os envios dela ficaram com a marca da ficha."""
        return or_(cls.campanha_id.is_(None), Campanha.tenant_id == self.ar)

    def _linhas(self, consulta) -> list:
        return list(self.db.execute(consulta).scalars().all())

    def _total(self, consulta) -> int:
        return self.db.execute(select(func.count()).select_from(consulta.order_by(None).subquery())).scalar() or 0

    def _nomes_da_equipe(self, ids) -> dict[int, str]:
        ids = {i for i in ids if i}
        return dict(self.db.execute(select(Usuario.id, Usuario.nome).where(Usuario.id.in_(ids))).all()) if ids else {}

    def _abre_lead(self, lead: Lead | None) -> str:
        """O endereço da ficha, só para quem consegue abrir (senão a tela dá "não encontrada")."""
        return f"/leads/{lead.id}" if lead is not None and self.pode("leads.ver", lead) else ""

    # ------------------------------------------------------------ leads
    def achar_lead(self, lead_id: int) -> Lead | None:
        """O lead, se é desta marca e a pessoa pode abrir a ficha dele."""
        lead = self.db.execute(self._da_marca(select(Lead).where(Lead.id == lead_id), Lead)).scalars().first()
        if lead is None or lead.anonimizado or not self.pode("leads.ver", lead):
            return None
        return lead

    def buscar_leads(self, busca: str = "", situacao: str = "", cidade: str = "") -> dict:
        self._exige("leads.ver")
        consulta = self._da_marca(
            filtrar_por_usuario(select(Lead).where(Lead.anonimizado.is_(False)), self.usuario), Lead)
        for palavra in busca.split()[:5]:
            parte = f"%{palavra}%"
            consulta = consulta.where(or_(Lead.empresa.ilike(parte), Lead.responsavel.ilike(parte),
                                          Lead.cidade.ilike(parte)))
        if situacao == "parados":
            consulta = consulta.where(Lead.id.in_([lead.id for lead in self._parados()]))
        elif situacao == "abertos":
            consulta = consulta.where(Lead.status.not_in(config.STATUS_PERDIDO))
        elif situacao:
            consulta = consulta.where(Lead.status == situacao)
        if cidade:
            consulta = consulta.where(Lead.cidade.ilike(f"%{cidade}%"))
        total = self._total(consulta)
        leads = self._linhas(consulta.order_by(Lead.score.desc(), Lead.id.desc()).limit(LISTA))
        self.leads.update(lead.id for lead in leads)
        equipe = self._nomes_da_equipe(lead.vendedor_id for lead in leads)
        return {"total": total, "mostrados": len(leads), "ordem": "da maior nota para a menor", "tela": "/leads",
                "leads": [sem_vazios({
                    "id": lead.id, "empresa": nome_limpo(lead.empresa), "responsavel": limpo(lead.responsavel, 80),
                    "cidade": limpo(f"{lead.cidade}/{lead.estado}".strip("/"), 90),
                    "segmento": lead.categoria.nome if lead.categoria else "", "situacao": lead.status,
                    "nota": lead.score, "potencial": lead.fit or lead.potencial,
                    "de_quem": equipe.get(lead.vendedor_id, ""), "ultimo_contato": _dia(lead.ultimo_contato),
                    "pediu_para_sair": lead.opt_out or None, "link": f"/leads/{lead.id}"}) for lead in leads]}

    def _parados(self) -> list[Lead]:
        """Em conversa, sem movimento há dias e sem nada agendado: a conta da IA Comercial e do Dashboard."""
        return [lead for lead in metricas.leads_parados(self.db, self.usuario)
                if lead.tenant_id == self.ar and not lead.anonimizado and self.pode("leads.ver", lead)]

    def para_hoje(self) -> dict:
        """O quadro "Quem precisa de mim hoje" do Dashboard: quem respondeu e espera, as tarefas da pessoa e os leads
        dela que estão esfriando."""
        from . import hoje

        self._exige("oportunidades.ver", "leads.ver", "painel.ver")
        itens = hoje.itens(self.db, self.usuario)
        quentes = [q for q in itens["quentes"] if q["o"].tenant_id == self.ar and not q["o"].lead.anonimizado]
        tarefas = [i for i in itens["tarefas"] if i["t"].tenant_id == self.ar]
        esfriando = [e for e in itens["esfriando"] if e["lead"].tenant_id == self.ar]
        self.leads.update(q["o"].lead_id for q in quentes[:LISTA])
        self.leads.update(i["t"].lead_id for i in tarefas[:LISTA] if i["t"].lead_id)
        self.leads.update(e["lead"].id for e in esfriando[:LISTA])
        return {"tela": "/",
                "responderam_e_esperam": {"total": len(quentes), "lista": [sem_vazios({
                    "lead_id": q["o"].lead_id, "empresa": nome_limpo(q["o"].lead.empresa), "espera_ha": q["espera"],
                    "passou_do_prazo": q["atrasada"] or None, "o_que_respondeu": limpo(q["o"].resposta, 200),
                    "link": self._abre_lead(q["o"].lead)}) for q in quentes[:LISTA]]},
                "respostas_mornas_para_decidir": itens["mornas"],
                "tarefas_da_pessoa": {"total": len(tarefas), "lista": [sem_vazios({
                    "quando": f"{_dia(i['t'].data)} {i['t'].hora or ''}".strip(), "atrasada": i["atrasada"] or None,
                    "empresa": nome_limpo(i["t"].lead.empresa) if i["t"].lead else "", "o_que": limpo(i["t"].acao, 150),
                    "link": self._abre_lead(i["t"].lead)}) for i in tarefas[:LISTA]]},
                "leads_da_pessoa_esfriando": {"total": len(esfriando), "lista": [{
                    "lead_id": e["lead"].id, "empresa": nome_limpo(e["lead"].empresa), "situacao": e["lead"].status,
                    "dias_sem_movimento": e["dias"], "link": f"/leads/{e['lead'].id}"} for e in esfriando[:LISTA]]}}

    def lead(self, lead_id: int) -> dict:
        self._exige("leads.ver")
        lead = self.achar_lead(lead_id)
        if lead is None:
            raise ErroDaConsulta(SEM_LEAD)
        self.leads.add(lead.id)
        ficha = sem_vazios({
            "id": lead.id, "empresa": nome_limpo(lead.empresa), "responsavel": limpo(lead.responsavel, 80),
            "cargo": limpo(lead.cargo, 80), "cidade": limpo(f"{lead.cidade}/{lead.estado}".strip("/"), 90),
            "segmento": lead.categoria.nome if lead.categoria else "", "especialidade": limpo(lead.especialidade, 120),
            "porte": limpo(lead.porte, 60), "site": util.dominio_proprio(lead.site), "situacao": lead.status,
            "motivo_da_perda": limpo(lead.motivo_perda, 200), "nota": lead.score,
            "potencial": lead.fit or lead.potencial, "por_que_esse_potencial": limpo(lead.motivo_potencial, 300),
            "origem": limpo(lead.origem, 120),
            "tem_whatsapp": bool(lead.whatsapp), "tem_email": bool(lead.email and not lead.email_invalido),
            "pediu_para_sair": lead.opt_out or None, "automacao_parada": lead.automacao_pausada or None,
            "vendedor": lead.vendedor.nome if lead.vendedor else "",
            "atendido_por": lead.humano.nome if lead.humano else "",
            "observacoes_da_equipe": limpo(lead.observacoes, 600), "ultimo_contato": _quando(lead.ultimo_contato),
            "proximo_contato": _dia(lead.proximo_contato), "link": f"/leads/{lead.id}"})
        op = self.db.execute(self._da_marca(select(Oportunidade).where(Oportunidade.lead_id == lead.id), Oportunidade)
                             .order_by(Oportunidade.criado_em.desc(), Oportunidade.id.desc()).limit(1)).scalars().first()
        mensagens = self._linhas(self._da_marca(  # o texto dos envios é da tela Envios
            select(Mensagem).outerjoin(Campanha, Mensagem.campanha_id == Campanha.id)
            .where(Mensagem.lead_id == lead.id, self._campanha_daqui(Mensagem)), Mensagem)
            .order_by(Mensagem.criado_em.desc(), Mensagem.id.desc()).limit(8)) if self.pode("envios.ver", lead) else []
        historico = self._linhas(self._da_marca(select(Historico).where(Historico.lead_id == lead.id), Historico)
                                 .order_by(Historico.criado_em.desc(), Historico.id.desc()).limit(15))
        proximos = self._linhas(self._da_marca(
            select(Tarefa).outerjoin(Campanha, Tarefa.campanha_id == Campanha.id)
            .where(Tarefa.lead_id == lead.id, Tarefa.status == "pendente", self._campanha_daqui(Tarefa)), Tarefa)
            .order_by(Tarefa.data, Tarefa.hora, Tarefa.id).limit(6))
        conversa = self._conversa_no_whatsapp(lead)
        ja_na_conversa = {m["texto"][:100] for m in conversa if m.get("texto")}  # o mesmo envio não vai duas vezes
        mensagens = [m for m in mensagens if m.canal != "whatsapp" or limpo(m.corpo, 400)[:100] not in ja_na_conversa]
        return sem_vazios({
            "lead": ficha,
            "ultima_resposta_dele": sem_vazios({
                "quando": _quando(op.criado_em), "canal": config.CANAIS.get(op.canal, op.canal),
                "texto": limpo(op.resposta, 600), "resumo": limpo(op.resumo, 400), "objecoes": limpo(op.objecoes, 300),
                "interesse": op.interesse, "proximo_passo_sugerido": limpo(op.proximo_passo, 250),
                "situacao": {"nova": "esperando atendimento", "assumida": "atendida",
                             "descartada": f"descartada ({op.motivo})" if op.motivo else "descartada"}.get(op.status, "")})
            if op is not None else None,
            "conversa_no_whatsapp_da_mais_nova_para_a_mais_velha": conversa,
            "mensagens_da_mais_nova_para_a_mais_velha": [sem_vazios({
                "quando": _quando(m.criado_em), "canal": config.CANAIS.get(m.canal, m.canal),
                "de": "o lead" if m.direcao == "entrada" or m.status == "recebida" else "a nossa equipe",
                "situacao": SITUACOES_MENSAGEM.get(m.status, m.status), "assunto": limpo(m.assunto, 150),
                "texto": limpo(m.corpo, 500)}) for m in mensagens],
            "proximos_envios_e_tarefas": [sem_vazios({
                "quando": f"{_dia(t.data)} {t.hora or ''}".strip(), "canal": config.CANAIS.get(t.canal, t.canal),
                "o_que": limpo(t.acao, 150)}) for t in proximos],
            "historico_do_mais_novo_para_o_mais_velho": [
                f"{_quando(h.criado_em)}: {limpo(h.descricao, 220)}" for h in historico],
            "certificados": self._certificados_do_lead(lead)})

    def _conversa_no_whatsapp(self, lead: Lead) -> list[dict]:
        """O fim da conversa, como na tela Conversas e só pelos números que a pessoa vê lá. A equipe responde quase tudo
        pelo celular, e essas respostas só existem aqui: em `mensagens` fica o que o sistema enviou e o que o lead disse."""
        chaves = {util.com_nono_digito(lead.whatsapp), util.com_nono_digito(lead.telefone)} - {""}
        if not chaves or not self.pode("conversas.ver"):
            return []
        numeros = [c.id for c in conexoes.acessiveis(self.db, self.usuario)]
        conversa = self._linhas(self._da_marca(select(MensagemWhatsApp).where(
            MensagemWhatsApp.telefone.in_(chaves), MensagemWhatsApp.conexao.in_(numeros),
            MensagemWhatsApp.apagada_em.is_(None)), MensagemWhatsApp)
            .order_by(MensagemWhatsApp.criado_em.desc(), MensagemWhatsApp.id.desc()).limit(12))
        return [sem_vazios({
            "quando": _quando(m.criado_em), "de": "o lead" if m.direcao == "entrada" else "a nossa equipe",
            "texto": limpo(m.texto, 400) or ANEXOS.get(m.anexo, ""),
            "situacao": SITUACOES_NA_CONVERSA.get(m.status) or ("lida" if m.visualizada_em else "")}) for m in conversa]

    def _certificados_do_lead(self, lead: Lead) -> list[dict]:
        """Os da planilha da Renovação ligados a este contato (só para quem vê a tela Renovação)."""
        if not self.pode("renovacao.ver"):
            return []
        certificados = self._linhas(self._da_marca(select(Certificado).where(Certificado.lead_id == lead.id), Certificado)
                                    .order_by(Certificado.data_vencimento, Certificado.id).limit(10))
        return [self._certificado(c) for c in certificados]

    # ------------------------------------------------------------ campanhas
    def achar_campanha(self, campaign_id: int) -> Campanha | None:
        """A campanha, se é desta marca e a pessoa pode abrir a página dela."""
        camp = self.db.execute(self._da_marca(select(Campanha).where(Campanha.id == campaign_id), Campanha)).scalars().first()
        return camp if camp is not None and self.pode("campanhas.ver", camp) else None

    def _numeros_das_campanhas(self, ids: list[int]) -> dict[int, dict]:
        """Por campanha: empresas, toques programados, enviados e esperando aprovação, e quantas empresas responderam."""
        numeros = {i: {"empresas": 0, "toques_enviados": 0, "toques_programados": 0, "toques_esperando_aprovacao": 0,
                       "empresas_que_responderam": 0} for i in ids}
        if not ids:
            return numeros
        nome = {"feita": "toques_enviados", "pendente": "toques_programados", "rascunho": "toques_esperando_aprovacao"}
        for cid, status, n in self.db.execute(self._da_marca(
                select(Tarefa.campanha_id, Tarefa.status, func.count(Tarefa.id)).where(Tarefa.campanha_id.in_(ids)), Tarefa)
                .group_by(Tarefa.campanha_id, Tarefa.status)).all():
            if status in nome:
                numeros[cid][nome[status]] += n
        for cid, n in self.db.execute(self._da_marca(
                select(Tarefa.campanha_id, func.count(func.distinct(Tarefa.lead_id))).where(Tarefa.campanha_id.in_(ids)),
                Tarefa).group_by(Tarefa.campanha_id)).all():
            numeros[cid]["empresas"] = n
        for cid, n in self.db.execute(self._da_marca(
                select(Mensagem.campanha_id, func.count(func.distinct(Mensagem.lead_id)))
                .where(Mensagem.campanha_id.in_(ids), Mensagem.respondida.is_(True)), Mensagem)
                .group_by(Mensagem.campanha_id)).all():
            numeros[cid]["empresas_que_responderam"] = n
        return numeros

    def _resumo_da_campanha(self, camp: Campanha, numeros: dict, equipe: dict) -> dict:
        return sem_vazios({
            "id": camp.id, "nome": limpo(camp.nome, 160), "tipo": TIPOS_CAMPANHA.get(camp.tipo, camp.tipo),
            "situacao": SITUACOES_CAMPANHA.get(camp.status, camp.status), "arquivada": camp.arquivada or None,
            "de_quem": equipe.get(camp.usuario_id, ""), "criada_em": _dia(camp.criado_em),
            "erro": limpo(camp.erro, 300) if camp.status == "erro" else "", "link": f"/campanhas/{camp.id}",
            **numeros})

    def campanhas(self, busca: str = "", situacao: str = "", tipo: str = "", so_da_pessoa: bool = False) -> dict:
        self._exige("campanhas.ver")
        consulta = self._da_marca(
            autorizacao.filtrar(select(Campanha), self.usuario, "campanhas.ver", Campanha.usuario_id), Campanha)
        if so_da_pessoa:
            consulta = consulta.where(Campanha.usuario_id == self.usuario.id)
        consulta = consulta.where(Campanha.arquivada.is_(situacao == "arquivadas"))
        em = {"em_andamento": ["ativa", "pausada", "gerando"], "aguardando_aprovacao": ["aguardando_aprovacao"],
              "com_erro": ["erro"]}.get(situacao)
        if em:
            consulta = consulta.where(Campanha.status.in_(em))
        if tipo:
            consulta = consulta.where(Campanha.tipo == tipo)
        for palavra in busca.split()[:5]:
            parte = f"%{palavra}%"
            consulta = consulta.where(or_(Campanha.nome.ilike(parte), Campanha.cidade.ilike(parte)))
        total = self._total(consulta)
        lista = self._linhas(consulta.order_by(Campanha.criado_em.desc(), Campanha.id.desc()).limit(LISTA))
        numeros = self._numeros_das_campanhas([c.id for c in lista])
        equipe = self._nomes_da_equipe(c.usuario_id for c in lista)
        return {"total": total, "mostradas": len(lista), "ordem": "da mais nova para a mais velha", "tela": "/campanhas",
                "campanhas": [self._resumo_da_campanha(c, numeros[c.id], equipe) for c in lista]}

    def campanha(self, campaign_id: int) -> dict:
        from .web import nome_do_angulo

        self._exige("campanhas.ver")
        camp = self.achar_campanha(campaign_id)
        if camp is None:
            raise ErroDaConsulta(SEM_CAMPANHA)
        numeros = self._numeros_das_campanhas([camp.id])[camp.id]
        segmentos = [c for c in (camp.categorias or "").split(",") if c]
        nomes = dict(self.db.execute(select(Categoria.codigo, Categoria.nome).where(Categoria.codigo.in_(segmentos))).all())
        cadencia = self.db.get(Cadencia, camp.cadencia_id) if camp.cadencia_id else None
        # os textos: os toques de uma empresa da campanha (as outras seguem o mesmo ritmo, com o texto de cada uma)
        toque = self.db.execute(self._da_marca(
            select(Tarefa).join(Lead, Tarefa.lead_id == Lead.id)
            .where(Tarefa.campanha_id == camp.id, Lead.anonimizado.is_(False)), Tarefa, Lead)
            .order_by(Tarefa.lead_id, Tarefa.data, Tarefa.id).limit(1)).scalars().first()
        exemplo = None
        if toque is not None:
            toques = self._linhas(self._da_marca(
                select(Tarefa).where(Tarefa.campanha_id == camp.id, Tarefa.lead_id == toque.lead_id), Tarefa)
                .order_by(Tarefa.data, Tarefa.id).limit(8))
            self.leads.add(toque.lead_id)
            exemplo = {"empresa": nome_limpo(toque.lead.empresa if toque.lead else ""), "toques": [sem_vazios({
                "quando": f"{_dia(t.data)} {t.hora or ''}".strip(), "canal": config.CANAIS.get(t.canal, t.canal),
                "etapa": nome_do_angulo(t.angulo, limpo(t.acao, 100)), "situacao": SITUACOES_TOQUE.get(t.status, t.status),
                "assunto": limpo(t.assunto, 150), "texto": limpo(t.mensagem, 900)}) for t in toques]}
        dados = self._resumo_da_campanha(camp, numeros, self._nomes_da_equipe([camp.usuario_id]))
        dados.update(sem_vazios({
            "pedido": limpo(camp.pedido, 400), "objetivo": limpo(camp.objetivo, 200),
            "segmentos": [nomes.get(c, c) for c in segmentos],
            "onde": f"{camp.cidade or 'todas as cidades'}/{camp.estado}".strip("/") if camp.estado else camp.cidade,
            "canais": [config.CANAIS.get(c, c) for c in (camp.canais or "").split(",") if c],
            "tom": config.TONS.get(camp.tom, camp.tom), "pergunta_final": limpo(camp.cta, 600),
            "cadencia": sem_vazios({"nome": cadencia.nome, "toques": [
                f"dia {p.dia}: {limpo(p.acao, 100)}" for p in cadencia.passos]}) if cadencia is not None else None,
            "inicio": _dia(camp.inicio), "aprovada_em": _quando(camp.aprovado_em)}))
        return sem_vazios({"campanha": dados, "exemplo_dos_textos": exemplo})

    # ------------------------------------------------------------ produtos e preços
    def produtos(self) -> dict:
        self._exige("comissoes.ver", "vendas.ver")
        produtos = self._linhas(self._da_marca(select(Produto).where(Produto.ativo.is_(True)), Produto)
                                .order_by(Produto.nome, Produto.id).limit(60))
        if not produtos:
            return {"produtos": [], "aviso": "Esta marca ainda não cadastrou produtos nem preços. Não cite valor nenhum."}
        return {"produtos": [{"nome": limpo(p.nome, 120), "preco": util.moeda(p.preco) if p.preco else "sem preço cadastrado",
                              "validade": f"{p.validade_meses} meses"} for p in produtos],
                "aviso": "Preços de tabela desta marca. Desconto e condição especial são com uma pessoa da equipe.",
                "tela": "/comissoes" if self.pode("comissoes.ver") else "/vendas"}

    # ------------------------------------------------------------ envios, respostas e vencimentos
    def fila(self, equipe: bool = False) -> dict:
        self._exige("fila.ver")
        hoje, momento = date.today(), agora()
        alvos = autorizacao.donos_visiveis(self.usuario, "fila.ver") if equipe else {self.usuario.id}
        consulta = self._da_marca(
            select(Tarefa).join(Campanha, Tarefa.campanha_id == Campanha.id).outerjoin(Lead, Tarefa.lead_id == Lead.id)
            .where(Tarefa.status == "pendente", Campanha.status == "ativa", Tarefa.canal.in_(["email", "whatsapp"]),
                   or_(Tarefa.data <= hoje + timedelta(days=7), Tarefa.atrasado_desde.is_not(None))), Tarefa, Campanha)
        if alvos is not None:
            consulta = consulta.where(or_(Campanha.usuario_id.in_(alvos), Lead.vendedor_id.in_(alvos)))
        toques = self._linhas(consulta.order_by(Tarefa.atrasado_desde.is_(None), Tarefa.data, Tarefa.hora, Tarefa.id)
                              .limit(TOQUES_DA_FILA))
        atrasados = [t for t in toques if campanhas.atrasado_desde(t, momento) is not None]
        no_horario = [t for t in toques if campanhas.atrasado_desde(t, momento) is None]
        mostrar = (atrasados + no_horario)[:LISTA]
        nomes = dict(self.db.execute(self._da_marca(select(Campanha.id, Campanha.nome).where(
            Campanha.id.in_({t.campanha_id for t in mostrar})), Campanha)).all()) if mostrar else {}
        self.leads.update(t.lead_id for t in mostrar if t.lead_id)
        cortada = {"aviso": f"Passam de {TOQUES_DA_FILA}: os números contam só os primeiros, e a fila é maior."}
        return {**(cortada if len(toques) == TOQUES_DA_FILA else {}),
                "de_quem": "de toda a equipe que a pessoa acompanha" if equipe else "só da pessoa",
                "atrasados": len(atrasados), "para_hoje": sum(1 for t in no_horario if t.data <= hoje),
                "para_amanha": sum(1 for t in no_horario if t.data == hoje + timedelta(days=1)),
                "nos_dias_seguintes": sum(1 for t in no_horario if t.data > hoje + timedelta(days=1)),
                "tela": "/fila", "lista": [sem_vazios({
                    "empresa": nome_limpo(t.lead.empresa) if t.lead else "", "canal": config.CANAIS.get(t.canal, t.canal),
                    "marcado_para": f"{_dia(t.data)} {t.hora or ''}".strip(),
                    "atrasado_desde": _quando(campanhas.atrasado_desde(t, momento)),
                    "campanha": limpo(nomes.get(t.campanha_id, ""), 120), "link": self._abre_lead(t.lead)})
                    for t in mostrar]}

    def oportunidades(self, situacao: str = "novas") -> dict:
        self._exige("oportunidades.ver")
        consulta = self._da_marca(
            select(Oportunidade).join(Lead, Oportunidade.lead_id == Lead.id)
            .where(Oportunidade.status == SITUACOES_OPORTUNIDADE.get(situacao, "nova"), Lead.anonimizado.is_(False)),
            Oportunidade, Lead)
        total = self._total(consulta.with_only_columns(Oportunidade.id))
        lista = self._linhas(consulta.order_by(Oportunidade.criado_em.desc(), Oportunidade.id.desc()).limit(10))
        self.leads.update(o.lead_id for o in lista)
        return {"total": total, "mostradas": len(lista), "ordem": "da mais nova para a mais velha",
                "tela": "/oportunidades", "respostas": [sem_vazios({
                    "lead_id": o.lead_id, "empresa": nome_limpo(o.lead.empresa),
                    "responsavel": limpo(o.lead.responsavel, 80), "quando": _quando(o.criado_em),
                    "canal": config.CANAIS.get(o.canal, o.canal), "temperatura": o.temperatura,
                    "o_que_respondeu": limpo(o.resposta, 400), "resumo": limpo(o.resumo, 300),
                    "objecoes": limpo(o.objecoes, 200), "proximo_passo_sugerido": limpo(o.proximo_passo, 200),
                    "motivo_do_descarte": o.motivo, "link": self._abre_lead(o.lead)}) for o in lista]}

    def _certificado(self, c: Certificado, situacao: str = "") -> dict:
        from . import renovacao

        dias = (c.data_vencimento - date.today()).days
        return sem_vazios({
            "cliente": nome_limpo(c.cliente_nome), "certificado": renovacao.tipo_curto(c.tipo),
            "vence_em": _dia(c.data_vencimento),
            "prazo": ("vence hoje" if dias == 0 else f"faltam {dias} dias" if dias > 0 else f"venceu há {-dias} dias"),
            "situacao": situacao or c.status})

    def vencimentos(self, dias: int = 30, busca: str = "") -> dict:
        """Os da planilha da tela Renovação (renovacao.ver) e os das vendas, na tela Vencimentos (vencimentos.ver)."""
        from . import renovacao
        from .vendas_servico import certificados_visiveis

        self._exige("renovacao.ver", "vencimentos.ver")
        hoje = date.today()
        dias = min(max(dias, 1), 365)

        def no_prazo(consulta, situacoes):
            for palavra in busca.split()[:5]:
                parte = f"%{palavra}%"
                consulta = consulta.where(or_(Certificado.cliente_nome.ilike(parte), Certificado.responsavel.ilike(parte)))
            if not busca:
                consulta = consulta.where(Certificado.status.in_(situacoes), Certificado.data_vencimento >= hoje,
                                          Certificado.data_vencimento <= hoje + timedelta(days=dias))
            return self._da_marca(consulta, Certificado)

        def bloco(consulta, situacao, tela):
            lista = self._linhas(consulta.order_by(Certificado.data_vencimento, Certificado.id).limit(LISTA))
            self.leads.update(c.lead_id for c in lista if c.lead_id)
            return {"total": self._total(consulta), "mostrados": len(lista), "tela": tela,
                    "certificados": [self._certificado(c, situacao(c)) for c in lista]}

        resposta: dict = {"procura": f"nome com \"{busca}\"" if busca else f"vencem nos próximos {dias} dias"}
        if self.pode("renovacao.ver"):
            janela, pontos = renovacao.dias_aviso(self.db)[0], renovacao.chaves_dos_pontos_fora(self.db)
            resposta["clientes_da_renovacao"] = bloco(
                no_prazo(select(Certificado).where(Certificado.origem == renovacao.ORIGEM), ["Ativo"]),
                lambda c: renovacao.situacao_na_tela(c, hoje, janela, pontos)[1], "/renovacao")
        if self.pode("vencimentos.ver"):
            resposta["clientes_das_vendas"] = bloco(
                no_prazo(certificados_visiveis(select(Certificado), self.usuario), ["Ativo", "Em renovação"]),
                lambda c: c.status, "/vencimentos")
        return resposta

    # ------------------------------------------------------------ números
    def numeros(self, periodo: str = "30d", equipe: bool = True) -> dict:
        """Os do Dashboard. Vendas em dinheiro só para quem vê a tela Vendas."""
        self._exige("painel.ver")
        p = metricas.periodo(periodo)
        ind = metricas.indicadores(self.db, self.usuario, p, None if equipe else self.usuario.id)
        dados = {
            "periodo": p.nome,
            "de_quem": "de todos que a pessoa acompanha" if equipe else "só da pessoa", "tela": "/",
            "leads": {"encontrados": ind["leads_encontrados"], "contatados": ind["leads_contatados"],
                      "responderam": ind["leads_responderam"], "interessados": ind["leads_interessados"],
                      "reunioes": ind["reunioes_periodo"], "viraram_parceiros": ind["parceiros_convertidos"]},
            "taxas": {"resposta (dos contatados)": util.porcentagem(ind["taxa_resposta"]),
                      "interesse (dos contatados)": util.porcentagem(ind["taxa_interesse"]),
                      "conversao em parceiro (dos encontrados)": util.porcentagem(ind["taxa_conversao"])},
            "parceiros": {"ativos": ind["parceiros_ativos"], "em_ativacao": ind["parceiros_ativacao"],
                          "inativos": ind["parceiros_inativos"]}}
        if self.pode("vendas.ver"):
            dados["vendas"] = {"certificados_vendidos": ind["certificados_vendidos"], "receita": util.moeda(ind["receita"])}
        return dados


# ---------------------------------------------------------------- as ferramentas, como a IA as vê

@dataclass(frozen=True)
class Ferramenta:
    nome: str            # os nomes da especificação do agente (.claude/agents/sdr-core.md, item 9)
    metodo: str          # método de Consultas
    permissoes: tuple    # basta ter uma: a mesma da tela que mostra esses dados
    andamento: str       # o que o balão mostra enquanto ela roda
    descricao: str
    campos: dict = field(default_factory=dict)
    obrigatorios: tuple = ()

    def para_a_ia(self) -> dict:
        return {"name": self.nome, "description": self.descricao,
                "input_schema": {"type": "object", "properties": self.campos, "required": list(self.obrigatorios),
                                 "additionalProperties": False}}


def _texto(descricao: str, opcoes=()) -> dict:
    return {"type": "string", "description": descricao, **({"enum": list(opcoes)} if opcoes else {})}


# A ordem é fixa: as ferramentas vão no começo do pedido, na parte que a IA guarda para cobrar menos (cache)
FERRAMENTAS = (
    Ferramenta(
        "search_leads", "buscar_leads", ("leads.ver",), "Procurando nos leads",
        "Procura leads (empresas) da marca pelo nome, pelo responsável ou pela cidade, ou lista os de uma situação. "
        "Use quando a pessoa citar uma empresa que não está aberta na tela ou pedir uma lista. Devolve o total e os "
        f"{LISTA} de maior nota, cada um com o id para o get_lead.",
        {"busca": _texto("Nome da empresa, do responsável ou da cidade. Deixe de fora para listar sem procurar."),
         "situacao": _texto("Etapa do lead. \"abertos\" = todos, menos os perdidos; \"parados\" = em conversa, sem "
                            "movimento há dias e sem nada agendado.", ("abertos", "parados", *config.STATUS_LEAD)),
         "cidade": _texto("Só os desta cidade.")}),
    Ferramenta(
        "get_lead", "lead", ("leads.ver",), "Lendo a ficha do lead",
        "A ficha de um lead: dados da empresa, a última resposta dele, a conversa de WhatsApp com a equipe, as mensagens "
        "que o sistema enviou, os próximos envios e o histórico. Use antes de escrever para um lead, resumir, qualificar "
        "ou sugerir o próximo passo. Não traz telefone nem e-mail: eles aparecem na ficha, na tela.",
        {"lead_id": {"type": "integer", "description": "O id do lead (do contexto ou do search_leads)."}}, ("lead_id",)),
    Ferramenta(
        "search_campaigns", "campanhas", ("campanhas.ver",), "Olhando as campanhas",
        "Lista as campanhas que a pessoa pode ver, da mais nova para a mais velha, com os números de cada uma: "
        "empresas, toques enviados e programados e quantas responderam.",
        {"busca": _texto("Parte do nome ou da cidade da campanha."),
         "situacao": _texto("Deixe de fora para todas as não arquivadas.",
                            ("em_andamento", "aguardando_aprovacao", "com_erro", "arquivadas")),
         "tipo": _texto("parceiros = parceria; empresas_novas = venda para empresa recém-aberta; renovacao = aviso de "
                        "vencimento.", tuple(TIPOS_CAMPANHA)),
         "so_da_pessoa": {"type": "boolean", "description": "true = só as campanhas que a própria pessoa criou."}}),
    Ferramenta(
        "get_campaign", "campanha", ("campanhas.ver",), "Abrindo a campanha",
        "Uma campanha por dentro: público, canais, tom, cadência, números e os textos que uma das empresas recebe. Use "
        "para analisar, melhorar ou comparar uma campanha.",
        {"campaign_id": {"type": "integer", "description": "O id da campanha (do contexto ou do search_campaigns)."}},
        ("campaign_id",)),
    Ferramenta(
        "get_products", "produtos", ("comissoes.ver", "vendas.ver"), "Conferindo os produtos",
        "Os produtos e os preços de tabela da marca. É a única fonte de preço: sem ela, ou se vier vazia, não cite "
        "valor nenhum."),
    Ferramenta(
        "get_today", "para_hoje", ("oportunidades.ver", "leads.ver", "painel.ver"), "Vendo quem espera você",
        "Com quem a pessoa precisa falar hoje: quem respondeu e espera (com o prazo), as tarefas dela e os leads dela que "
        "estão esfriando. Use para dizer por onde começar."),
    Ferramenta(
        "get_queue", "fila", ("fila.ver",), "Olhando a fila de envios",
        "Os envios de campanha que ainda não saíram: quantos estão atrasados, quantos são de hoje e dos próximos dias, e "
        "os primeiros da lista.",
        {"equipe": {"type": "boolean", "description": "true = os da equipe que a pessoa acompanha; false ou de fora = só "
                                                      "os dela."}}),
    Ferramenta(
        "get_opportunities", "oportunidades", ("oportunidades.ver",), "Lendo as respostas",
        "Quem respondeu às mensagens (a tela Oportunidades): o que a empresa disse, as objeções e o próximo passo "
        "sugerido. É da equipe toda da marca.",
        {"situacao": _texto("novas = esperando atendimento (o padrão).", tuple(SITUACOES_OPORTUNIDADE))}),
    Ferramenta(
        "get_renewals", "vencimentos", ("renovacao.ver", "vencimentos.ver"), "Conferindo os vencimentos",
        "Certificados de clientes que vencem nos próximos dias, com a situação do aviso de cada um, ou os certificados "
        "de um cliente pelo nome.",
        {"dias": {"type": "integer", "description": "Prazo em dias, de 1 a 365. Padrão: 30."},
         "busca": _texto("Nome do cliente. Com ele, o prazo não conta.")}),
    Ferramenta(
        "get_metrics", "numeros", ("painel.ver",), "Somando os números",
        "Os números do Dashboard no período: leads encontrados, contatados, que responderam, interessados e que viraram "
        "parceiros, com as taxas.",
        {"periodo": _texto("Padrão: 30d.", ("7d", "30d", "90d", "12m", "tudo")),
         "equipe": {"type": "boolean", "description": "false = só os números da pessoa; true ou de fora = de todos que "
                                                      "ela acompanha."}}),
)
POR_NOME = {f.nome: f for f in FERRAMENTAS}


def para_a_ia() -> list[dict]:
    """Todas, no formato da IA e iguais para todo mundo: a lista que mudasse com a permissão da pessoa faria a IA cobrar
    de novo pelas instruções inteiras. O que a pessoa não pode ver vai avisado na pergunta (`sem_acesso`) e é barrado em
    `Consultas._exige`."""
    return [f.para_a_ia() for f in FERRAMENTAS]


def sem_acesso(usuario: Usuario) -> list[str]:
    """As ferramentas das telas que esta pessoa não abre."""
    return [f.nome for f in FERRAMENTAS if not any(autorizacao.pode(usuario, p) for p in f.permissoes)]


def _conferir(ferramenta: Ferramenta, entrada) -> dict:
    """Os parâmetros que a IA mandou, conferidos um por um. Nome desconhecido é erro, e não ignorado: a IA que tentasse
    escolher a marca receberia os dados desta achando que são da outra."""
    if not isinstance(entrada, dict):
        raise ErroDaConsulta("Os parâmetros vieram num formato inválido. Mande um objeto com os campos da ferramenta.")
    limpos = {}
    for nome, valor in entrada.items():
        campo = ferramenta.campos.get(nome)
        if campo is None:
            raise ErroDaConsulta(f"O parâmetro \"{str(nome)[:40]}\" não existe nesta ferramenta. A consulta é sempre da marca "
                                 "desta conversa e das permissões da pessoa: não dá para escolher outra.")
        if valor is None:
            continue
        if campo["type"] == "integer":
            if isinstance(valor, bool) or not (isinstance(valor, int) or str(valor).strip().isdigit()):
                raise ErroDaConsulta(f"\"{nome}\" precisa ser um número inteiro.")
            valor = int(valor)
            if not 0 < valor < 2**31:
                raise ErroDaConsulta(f"\"{nome}\" está fora do que existe.")
        elif campo["type"] == "boolean":
            if not isinstance(valor, bool):
                raise ErroDaConsulta(f"\"{nome}\" precisa ser true ou false.")
        else:
            valor = " ".join(str(valor).split())[:120]
            if valor and campo.get("enum") and valor not in campo["enum"]:
                raise ErroDaConsulta(f"\"{nome}\" só aceita: {', '.join(campo['enum'])}.")
            if not valor:
                continue
        limpos[nome] = valor
    faltam = [c for c in ferramenta.obrigatorios if c not in limpos]
    if faltam:
        raise ErroDaConsulta(f"Faltou dizer: {', '.join(faltam)}.")
    return limpos


def executar(consultas: Consultas, nome: str, entrada) -> tuple[str, bool]:
    """Roda a ferramenta que a IA pediu. Devolve (o texto para a IA, deu_errado). Nunca levanta erro: a conversa segue e
    a IA explica à pessoa o que não deu para ver. E nunca grava: a sessão volta atrás no fim, com o que quer que uma
    função do sistema tenha mudado."""
    ferramenta = POR_NOME.get(nome)
    if ferramenta is None:
        return "Essa ferramenta não existe. Use só as que aparecem para você.", True
    try:
        dados = getattr(consultas, ferramenta.metodo)(**_conferir(ferramenta, entrada))
        texto = json.dumps(dados, ensure_ascii=False)
        if len(texto) > MAXIMO_LETRAS:
            texto = texto[:MAXIMO_LETRAS] + " [cortado aqui: a resposta passou do tamanho]"
        return texto, False
    except ErroDaConsulta as erro:
        return str(erro), True
    except Exception:  # noqa: BLE001 - a pergunta continua sem este dado
        log.exception("SDR Core: a ferramenta %s falhou", nome)
        return "Não consegui consultar isso agora. Diga à pessoa que essa informação falhou e siga com o resto.", True
    finally:
        consultas.db.rollback()
