"""Respostas rápidas do SDR Core (as pílulas do balão), respondidas por regras: sem IA, sem custo e também com a IA
desligada. Usam as mesmas consultas da IA (app/agente_ferramentas.py), com a marca e o alcance da pessoa.

A resposta é escrita no mesmo formato simples que o balão entende da IA (static/agente.js): parágrafo, lista com "- ",
**negrito** e [link](/tela).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import agente_ia, autorizacao
from .agente_ferramentas import Consultas, ErroDaConsulta

MOSTRAR = 8    # itens por resposta: o resto fica no link da tela
NO_BALAO = 6   # pílulas de cada vez
CANAIS = (("whatsapp", "WhatsApp", "WhatsApps"), ("email", "e\u2011mail", "e\u2011mails"))  # hífen que não quebra a linha
_LEAD = re.compile(r"/leads/(\d{1,9})(?:/|$)")
_CAMPANHA = re.compile(r"/campanhas/(\d{1,9})(?:/|$)")


def lead_da_pagina(pagina: str) -> int:
    achado = _LEAD.match(pagina or "")
    return int(achado.group(1)) if achado else 0


def campanha_da_pagina(pagina: str) -> int:
    achado = _CAMPANHA.match(pagina or "")
    return int(achado.group(1)) if achado else 0


# ------------------------------------------------------------ como escrever
def _simples(texto) -> str:
    """Nome ou resposta de um lead dentro do texto: numa linha só e sem os sinais que viram negrito ou link."""
    return re.sub(r"[\[\]*`]", "", " ".join(str(texto or "").split()))


def _empresa(item: dict) -> str:
    nome = _simples(item.get("empresa") or "sem nome")
    return f"[{nome}]({item['link']})" if item.get("link") else f"**{nome}**"


def _quantos(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def _resto(total: int, mostrados: int, tela: str, nome: str) -> str:
    return f"\n\nSão {total} no total: veja todos em [{nome}]({tela})." if total > mostrados else ""


# ------------------------------------------------------------ as respostas
def contatar_hoje(c: Consultas, _pagina: str) -> str:
    d = c.para_hoje()
    partes = []
    esperam, tarefas, esfriando = (d["responderam_e_esperam"], d["tarefas_da_pessoa"], d["leads_da_pessoa_esfriando"])
    if esperam["total"]:
        linhas = [f"- {_empresa(i)}: respondeu há {i['espera_ha']}" + (" e já passou do prazo" if i.get("passou_do_prazo")
                                                                       else "") for i in esperam["lista"][:MOSTRAR]]
        partes.append("**Comece por quem respondeu e espera a equipe:**\n" + "\n".join(linhas)
                      + _resto(esperam["total"], len(linhas), "/oportunidades", "Oportunidades"))
    retornos, de_novo = d["retornos_combinados_ate_hoje"], d["escreveram_de_novo_e_esperam"]
    if retornos["total"]:
        linhas = [f"- {_empresa(i)}: " + ("era para " if i.get("atrasado") else "hoje, ") + i["dia"]
                  + (f". Ele disse \"{_simples(i['como_ele_falou'])}\"" if i.get("como_ele_falou") else "")
                  + (f" ({_simples(i['motivo'])})" if i.get("motivo") else "") for i in retornos["lista"][:MOSTRAR]]
        partes.append("**Retornos combinados, com a mensagem já pronta no Dashboard:**\n" + "\n".join(linhas)
                      + _resto(retornos["total"], len(linhas), "/", "Dashboard"))
    if de_novo["total"]:
        linhas = [f"- {_empresa(i)}: espera há {i['espera_ha']}" for i in de_novo["lista"][:MOSTRAR]]
        partes.append("**Escreveram de novo e ninguém respondeu:**\n" + "\n".join(linhas)
                      + _resto(de_novo["total"], len(linhas), "/", "Dashboard"))
    if tarefas["total"]:
        linhas = [f"- {i['quando']}: {_simples(i.get('o_que') or 'tarefa')}" + (f" ({_empresa(i)})" if i.get("empresa") else "")
                  for i in tarefas["lista"][:MOSTRAR]]
        partes.append("**Suas tarefas até hoje:**\n" + "\n".join(linhas)
                      + _resto(tarefas["total"], len(linhas), "/", "Dashboard"))
    if esfriando["total"]:
        linhas = [f"- {_empresa(i)}: {_quantos(i['dias_sem_movimento'], 'dia', 'dias')} sem movimento ({i['situacao']})"
                  for i in esfriando["lista"][:MOSTRAR]]
        partes.append("**Leads seus que estão esfriando:**\n" + "\n".join(linhas)
                      + _resto(esfriando["total"], len(linhas), "/", "Dashboard"))
    if not partes:
        return "Ninguém espera por você agora: sem resposta nova, retorno combinado, tarefa de hoje nem lead esfriando."
    return "\n\n".join(partes)


def quem_respondeu(c: Consultas, _pagina: str) -> str:
    d = c.oportunidades("novas")
    if not d["total"]:
        return "Nenhuma resposta nova esperando atendimento. As já atendidas ficam em [Oportunidades](/oportunidades)."
    linhas = []
    for i in d["respostas"][:MOSTRAR]:
        fala = _simples(i.get("o_que_respondeu") or i.get("resumo") or "")
        linhas.append(f"- {_empresa(i)} ({i.get('canal') or 'resposta'}, {i['quando']})"
                      + (f": \"{fala[:160]}{'…' if len(fala) > 160 else ''}\"" if fala else ""))
    return (f"**{_quantos(d['total'], 'resposta nova', 'respostas novas')} esperando atendimento:**\n" + "\n".join(linhas)
            + _resto(d["total"], len(linhas), "/oportunidades", "Oportunidades"))


def leads_parados(c: Consultas, _pagina: str) -> str:
    d = c.buscar_leads(situacao="parados")
    if not d["total"]:
        return "Nenhum lead parado: todos os que estão em conversa têm movimento recente ou algo agendado."
    linhas = [f"- {_empresa(i)}: {i['situacao']}" + (f", último contato em {i['ultimo_contato']}" if i.get("ultimo_contato")
                                                    else "") for i in d["leads"][:MOSTRAR]]
    return (f"**{_quantos(d['total'], 'lead parado', 'leads parados')}** (em conversa, sem movimento há dias e sem nada "
            "agendado), da maior nota para a menor:\n" + "\n".join(linhas)
            + (f"\n\nMostrei {len(linhas)} de {d['total']}." if d["total"] > len(linhas) else ""))


def _numeros(i: dict) -> str:
    partes = [_quantos(i["empresas"], "empresa", "empresas"), f"{_quantos(i['toques_enviados'], 'envio feito', 'envios feitos')}"]
    if i["toques_programados"]:
        partes.append(f"{i['toques_programados']} por sair")
    if i["toques_esperando_aprovacao"]:
        partes.append(f"{i['toques_esperando_aprovacao']} esperando a aprovação")
    partes.append(_quantos(i["empresas_que_responderam"], "respondeu", "responderam"))
    return ", ".join(partes)


def minhas_campanhas(c: Consultas, _pagina: str) -> str:
    andando, esperando = (c.campanhas(situacao=s, so_da_pessoa=True) for s in ("em_andamento", "aguardando_aprovacao"))
    partes = []
    for titulo, d in (("Esperando a sua aprovação", esperando), ("Em andamento", andando)):
        if d["total"]:
            linhas = [f"- [{_simples(i['nome'])}]({i['link']}): {_numeros(i)}" for i in d["campanhas"][:MOSTRAR]]
            partes.append(f"**{titulo}:**\n" + "\n".join(linhas) + _resto(d["total"], len(linhas), "/campanhas", "campanhas"))
    return "\n\n".join(partes) or "Você não tem campanha em andamento nem esperando aprovação. Veja as outras em " \
                                  "[campanhas](/campanhas)."


def _canal_hoje(nome: str, canal: dict) -> str:
    if canal.get("falta"):
        return f"- **{nome}:** {canal['falta']}"
    h = canal["hoje"]
    if h["livres"]:
        vagas = f"{_quantos(h['livres'], 'vaga livre', 'vagas livres')} de {h['cabem']}, a partir das {h['a_partir_das']}"
        if h["ja_marcados"]:
            vagas += f" ({_quantos(h['ja_marcados'], 'já está marcada', 'já estão marcadas')})"
    else:
        vagas = f"nenhuma vaga hoje: {h['por_que']}"
    saiu = _quantos(h["ja_sairam"], "já saiu hoje", "já saíram hoje") if h["ja_sairam"] else "Nenhum saiu hoje"
    return f"- **{nome}:** " + " ".join([f"{vagas}.", f"{saiu}.", *canal.get("avisos", [])])


def vagas_hoje(c: Consultas, _pagina: str) -> str:
    """As vagas de envio como nos quadros da Nova campanha: o que falta de hoje e os próximos dias."""
    d = c.vagas_de_envio()
    hoje = {canal: d[canal]["hoje"] for canal, *_ in CANAIS if "hoje" in d[canal]}
    cabem = [_quantos(hoje[canal]["livres"], um, varios) for canal, um, varios in CANAIS
             if canal in hoje and hoje[canal]["livres"]]
    if cabem:
        so_um = sum(h["livres"] for h in hoje.values()) == 1
        topo = f"**Hoje ainda {'cabe' if so_um else 'cabem'} {' e '.join(cabem)}.**"
    else:
        topo = "**Hoje não cabe mais nenhum envio automático.**" if hoje else "**Os seus envios ainda não têm por onde sair:**"
    numero = _simples(d["whatsapp"].get("numero"))
    nome = numero if "whatsapp" in numero.lower() else f"WhatsApp ({numero})" if numero else "WhatsApp"
    email = "E-mail (da marca toda)" if "email" in hoje else "E-mail"
    partes = ["\n".join([topo, _canal_hoje(nome, d["whatsapp"]), _canal_hoje(email, d["email"])])]
    dias = [f"- {dia['dia']}: " + " e ".join(_quantos(dia[canal]["livres"], um, varios)
                                             for canal, um, varios in CANAIS if canal in dia)
            for dia in d.get("proximos_dias_de_envio", [])[:4]]
    if dias:
        partes.append("**Vagas livres nos próximos dias de envio:**\n" + "\n".join(dias))
    partes.append(("A vaga de hoje que passa sem uso não volta. " if cabem else "") + d["onde_ver"])
    return "\n\n".join(partes)


def vencimentos(c: Consultas, _pagina: str) -> str:
    d = c.vencimentos(30)
    partes = []
    for chave, titulo, nome in (("clientes_da_renovacao", "Planilha da Renovação", "Renovação"),
                                ("clientes_das_vendas", "Clientes das vendas", "Vencimentos")):
        bloco = d.get(chave)
        if bloco and bloco["total"]:
            linhas = [f"- **{_simples(i['cliente'])}**: {i.get('certificado') or 'certificado'}, {i['prazo']} "
                      f"({i['vence_em']})" + (f". {i['situacao']}" if i.get("situacao") not in (None, "Ativo") else "")
                      for i in bloco["certificados"][:MOSTRAR]]
            partes.append(f"**{titulo}: {_quantos(bloco['total'], 'certificado vence', 'certificados vencem')} em 30 dias**\n"
                          + "\n".join(linhas) + _resto(bloco["total"], len(linhas), bloco["tela"], nome))
    return "\n\n".join(partes) or "Nenhum certificado vence nos próximos 30 dias."


def resumir_lead(c: Consultas, pagina: str) -> str:
    d = c.lead(lead_da_pagina(pagina))
    lead, op, guardado = d["lead"], d.get("ultima_resposta_dele") or {}, d.get("memoria") or {}
    onde = ", ".join(x for x in (lead.get("segmento"), lead.get("cidade")) if x)
    linhas = [f"**{_simples(lead['empresa'])}**" + (f" ({_simples(onde)})" if onde else ""),
              f"- Situação: {lead['situacao']}, nota {lead.get('nota', 0)}" + (f" ({lead['potencial']})" if lead.get("potencial")
                                                                              else "")]
    if lead.get("responsavel"):
        linhas.append(f"- Responsável: {_simples(lead['responsavel'])}")
    if lead.get("pediu_para_sair"):
        linhas.append("- **Pediu para não receber mensagens.** Não mande mais nada.")
    if guardado:
        linhas.append(f"- Etapa da conversa: {guardado['etapa_da_conversa']}"
                      + (f", interesse {guardado['interesse'].lower()}" if guardado.get("interesse") else ""))
    if guardado.get("resumo"):
        linhas.append(f"- O que já se sabe: {_simples(guardado['resumo'])}")
    if guardado.get("o_que_ele_ja_contou"):
        linhas.append("- Ele já contou: " + "; ".join(f"{nome.lower()}: {_simples(valor)}"
                                                      for nome, valor in guardado["o_que_ele_ja_contou"].items()))
    if op.get("texto"):
        linhas.append(f"- Última resposta ({op['quando']}): \"{_simples(op['texto'])[:220]}\"")
    if guardado.get("objecoes"):
        linhas.append("- Objeções: " + "; ".join(f"{o['objecao'].lower()} ({o['situacao']})" for o in guardado["objecoes"]))
    elif op.get("objecoes"):
        linhas.append(f"- Objeções: {_simples(op['objecoes'])}")
    if guardado.get("proxima_acao"):
        linhas.append(f"- Próxima ação: {_simples(guardado['proxima_acao'])}")
    elif op.get("proximo_passo_sugerido"):
        linhas.append(f"- Próximo passo: {_simples(op['proximo_passo_sugerido'])}")
    if not op:  # não respondeu a campanha nenhuma, mas pode ter conversado com a equipe pelo WhatsApp
        trocadas = [m for chave in ("conversa_no_whatsapp_da_mais_nova_para_a_mais_velha",
                                    "mensagens_da_mais_nova_para_a_mais_velha") for m in d.get(chave, [])]
        dele = next((m for m in trocadas if m["de"] == "o lead" and m.get("texto")), None)
        if dele:
            linhas.append(f"- Última mensagem dele ({dele['quando']}): \"{_simples(dele['texto'])[:220]}\"")
        elif not any(m["de"] == "o lead" for m in trocadas):
            linhas.append("- Ainda não respondeu" + (f": já recebeu {_quantos(len(trocadas), 'mensagem', 'mensagens')}."
                                                     if trocadas else "."))
    proximo = (d.get("proximos_envios_e_tarefas") or [None])[0]
    if proximo:
        linhas.append(f"- Próximo envio ou tarefa: {proximo['quando']}, {_simples(proximo.get('o_que') or proximo.get('canal'))}")
    if lead.get("observacoes_da_equipe"):
        linhas.append(f"- Anotação da equipe: {_simples(lead['observacoes_da_equipe'])[:220]}")
    return "\n".join(linhas)


def mensagem_lead(c: Consultas, pagina: str) -> str | None:
    """Quem escreve é a IA, menos para quem pediu para sair: aí não há mensagem nenhuma."""
    lead = c.lead(lead_da_pagina(pagina))["lead"]
    if not lead.get("pediu_para_sair"):
        return None
    return f"**{_simples(lead['empresa'])}** pediu para não receber mensagens. Não mande mais nada para este lead."


def esta_campanha(c: Consultas, pagina: str) -> str:
    camp = c.campanha(campanha_da_pagina(pagina))["campanha"]
    linhas = [f"**{_simples(camp['nome'])}** está {camp['situacao']}.", f"- {_numeros(camp)[0].upper()}{_numeros(camp)[1:]}"]
    enviadas = camp["toques_enviados"]
    if enviadas and camp["empresas"]:
        linhas.append(f"- Taxa de resposta: {round(100 * camp['empresas_que_responderam'] / camp['empresas'])}% das empresas")
    if camp.get("cadencia"):
        linhas.append(f"- Cadência: {_simples(camp['cadencia']['nome'])}, {_quantos(len(camp['cadencia']['toques']), 'toque', 'toques')}")
    if camp.get("canais"):
        linhas.append(f"- Canais: {' e '.join(camp['canais'])}")
    if camp.get("erro"):
        linhas.append(f"- Não foi montada: {_simples(camp['erro'])}")
    if camp["toques_esperando_aprovacao"]:
        linhas.append("\nEla só sai depois da aprovação, nesta página.")
    return "\n".join(linhas)


def o_que_faz(c: Consultas, _pagina: str) -> str:
    pode = c.pode
    linhas = []
    if pode("leads.ver") or pode("oportunidades.ver"):
        linhas.append("- **Prioridade:** com quem falar hoje, quem respondeu e quem está parado")
    if pode("campanhas.ver"):
        linhas.append("- **Campanhas:** como cada uma está indo e o que dá para melhorar")
    if pode("campanhas.criar") or pode("campanhas.configurar"):
        linhas.append("- **Vagas de envio:** quantos WhatsApps e e-mails ainda cabem hoje e nos próximos dias")
    if pode("renovacao.ver") or pode("vencimentos.ver"):
        linhas.append("- **Renovação:** quais certificados estão para vencer")
    fim = "Use uma das opções abaixo."
    if agente_ia.disponivel():
        linhas.append("- **Mensagens:** WhatsApp, e-mail, follow-up e resposta a um lead, prontos para copiar")
        linhas.append("- **Certificado digital:** dúvidas sobre A1, A3, e-CPF, e-CNPJ, emissão e renovação")
        fim = "Escreva do seu jeito ou use uma das opções abaixo."
    return ("Eu ajudo com:\n" + "\n".join(linhas) + f"\n\n{fim} Eu só leio o que você já vê no sistema e não envio nada: "
            "quem envia é você.")


@dataclass(frozen=True)
class Atalho:
    codigo: str
    texto: str               # o que está escrito na pílula
    permissoes: tuple = ()   # basta ter uma (vazio = todos)
    responder: object = None  # a função acima; sem ela, ou se ela devolver None, o texto vai para a IA
    onde: str = ""           # "lead" ou "campanha": só com um deles aberto na tela
    ia: bool = False         # só aparece com a IA ligada


# A ordem é a da tela: primeiro as do que está aberto
ATALHOS = (
    Atalho("resumir_lead", "Resuma este lead", ("leads.ver",), resumir_lead, "lead"),
    Atalho("mensagem_lead", "Escreva uma mensagem para este lead", ("leads.ver",), mensagem_lead, "lead", ia=True),
    Atalho("passo_lead", "Qual o próximo passo com este lead?", ("leads.ver",), None, "lead", ia=True),
    Atalho("esta_campanha", "Como está esta campanha?", ("campanhas.ver",), esta_campanha, "campanha"),
    Atalho("melhorar_campanha", "O que dá para melhorar nesta campanha?", ("campanhas.ver",), None, "campanha", ia=True),
    Atalho("contatar_hoje", "Quem precisa de mim hoje?", ("oportunidades.ver", "leads.ver"), contatar_hoje),
    Atalho("o_que_faz", "No que você me ajuda?", (), o_que_faz),
    Atalho("quem_respondeu", "Quem respondeu?", ("oportunidades.ver",), quem_respondeu),
    Atalho("vagas", "Quantas vagas de envio tenho hoje?", ("campanhas.criar", "campanhas.configurar"), vagas_hoje),
    Atalho("minhas_campanhas", "Como estão minhas campanhas?", ("campanhas.ver",), minhas_campanhas),
    Atalho("vencimentos", "Quais certificados vencem em 30 dias?", ("renovacao.ver", "vencimentos.ver"), vencimentos),
    Atalho("leads_parados", "Quais leads estão parados?", ("leads.ver",), leads_parados),
)
POR_CODIGO = {a.codigo: a for a in ATALHOS}


def _serve(atalho: Atalho, usuario, pagina: str) -> bool:
    if atalho.onde == "lead" and not lead_da_pagina(pagina) or atalho.onde == "campanha" and not campanha_da_pagina(pagina):
        return False
    if atalho.ia and not agente_ia.disponivel():
        return False
    return not atalho.permissoes or any(autorizacao.pode(usuario, p) for p in atalho.permissoes)


def para_mostrar(usuario, pagina: str, da_marca: list[str]) -> list[dict]:
    """As pílulas desta tela: as do lead ou da campanha aberta, as que a marca escreveu (vão para a IA) e as gerais."""
    servem = [a for a in ATALHOS if _serve(a, usuario, pagina)]
    escritas = [{"codigo": "", "texto": t} for t in da_marca] if agente_ia.disponivel() else []
    pilulas = ([{"codigo": a.codigo, "texto": a.texto} for a in servem if a.onde] + escritas
               + [{"codigo": a.codigo, "texto": a.texto} for a in servem if not a.onde])
    return pilulas[:NO_BALAO]


def responder(consultas: Consultas, codigo: str, pagina: str) -> str | None:
    """A resposta por regras. None = este atalho vai para a IA, com o texto dele."""
    atalho = POR_CODIGO.get(codigo)
    if atalho is None or not _serve(atalho, consultas.usuario, pagina):
        raise ErroDaConsulta("Essa opção não vale nesta tela. Escolha outra ou escreva a pergunta.")
    return atalho.responder(consultas, pagina) if atalho.responder else None
