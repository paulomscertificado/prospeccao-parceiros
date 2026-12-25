"""Apoio às telas: modelos HTML (Jinja2), avisos ("flash") e respostas comuns."""

import json
from datetime import date, datetime
from pathlib import Path

from fastapi import Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from . import autorizacao, config, score, util
from .seguranca import token_csrf

PASTA = Path(__file__).resolve().parent
modelos_html = Jinja2Templates(directory=str(PASTA / "templates"))
f = modelos_html.env.filters
f["moeda"] = util.moeda
f["pct"] = util.porcentagem
f["data"] = util.so_data_br
f["datahora"] = util.data_br
f["telefone"] = util.formatar_telefone
f["cnpj"] = util.formatar_cnpj
f["selo"] = score.classe_css
f["insta"] = util.link_instagram
f["whats"] = util.link_whatsapp
f["json"] = lambda v: Markup(json.dumps(v, ensure_ascii=False, default=str).replace("</", "<\\/"))
f["primeiro_nome"] = util.primeiro_nome


def _como_sai_agora(texto, angulo):
    from . import textos_prontos

    return textos_prontos.como_sai_agora(texto, angulo)


f["como_sai_agora"] = _como_sai_agora  # ritmo humanizado: a saudação da hora (Agenda: copiar e abrir no WhatsApp)


def _nome_do_toque(angulo, padrao="") -> str:
    from . import textos_prontos

    return textos_prontos.nome_do_toque(angulo, padrao)


def _acao_na_tela(acao, angulo) -> str:
    from . import textos_prontos

    return textos_prontos.acao_na_tela(acao, angulo)


def _de_textos_prontos(cadencia) -> bool:
    from . import textos_prontos

    return textos_prontos.e_de_textos_prontos(cadencia)


def nome_do_angulo(angulo: str, padrao: str = "") -> str:
    """O nome do ângulo de uma mensagem (Envios): os da IA SDR, do ritmo humanizado, das Empresas novas e da
    Renovação; senão o próprio código."""
    from . import empresas_novas, renovacao, textos_prontos

    return (textos_prontos.nome_do_toque(angulo) or empresas_novas.ANGULOS.get(angulo)
            or renovacao.ANGULOS.get(angulo) or padrao or angulo or "")


def _lista_de_mudancas(texto: str) -> list:
    """O "antes e depois" do registro de atividades (JSON {campo: [antes, depois]}) para a tela."""
    if not texto:
        return []
    try:
        return [(campo, antes, depois) for campo, (antes, depois) in json.loads(texto).items()]
    except (ValueError, TypeError):
        return []


f["mudancas"] = _lista_de_mudancas
modelos_html.env.globals.update(config=config, CANAIS=config.CANAIS, PERFIS=config.PERFIS, nome_do_angulo=nome_do_angulo,
                                 de_textos_prontos=_de_textos_prontos, nome_do_toque=_nome_do_toque,
                                 acao_na_tela=_acao_na_tela)

# Cada item aparece só para quem tem a permissão (e com o módulo ligado). A proteção de verdade é a da rota.
PERMISSAO_DO_MENU = {
    "/": "painel.ver", "/campanhas": "campanhas.ver", "/envios": "envios.ver", "/fila": "fila.ver",
    "/oportunidades": "oportunidades.ver", "/empresas-novas": "campanhas.configurar", "/renovacao": "renovacao.ver", "/prospeccao": "prospeccao.buscar", "/assertiva": "assertiva.consultar", "/leads": "leads.ver",
    "/agenda": "agenda.ver", "/cadencias": "cadencias.ver", "/parceiros": "parceiros.ver", "/clientes": "clientes.ver",
    "/vencimentos": "vencimentos.ver", "/vendas": "vendas.ver", "/comissoes": "comissoes.ver",
    "/relatorios": "relatorios.ver", "/inteligencia": "inteligencia.ver", "/ia": "ia.usar", "/agente": "agente.usar", "/conversas": "conversas.ver", "/oficial": "oficial.ver",
    "/whatsapp": "whatsapp.ver", "/email": "email.ver", "/permissoes": "permissoes.gerenciar",
    "/configuracoes": "configuracoes.ver",
    "/portal": "portal.usar", "/portal/indicar": "portal.usar", "/portal/clientes": "portal.usar",
    "/portal/vencimentos": "portal.usar",
}
DENTRO_DAS_CONFIGURACOES = {"/permissoes", "/whatsapp", "/email"}  # no menu de cima só para quem não vê as Configurações
MENU_EQUIPE = [
    ("/", "Dashboard", "grafico"),
    ("/campanhas", "IA SDR (campanhas)", "megafone"),
    ("/empresas-novas", "Empresas novas", "predio"),
    ("/renovacao", "Renovação", "agenda"),
    ("/envios", "Envios", "enviar"),
    ("/fila", "Minha fila", "relogio"),
    ("/oportunidades", "Oportunidades", "fogo"),
    ("/prospeccao", "Prospecção", "lupa"),
    ("/assertiva", "Consulta Assertiva", "lupa"),
    ("/leads", "Leads", "pessoas"),
    ("/agenda", "Agenda", "agenda"),
    ("/cadencias", "Cadências", "fluxo"),
    ("/parceiros", "Parceiros", "aperto"),
    ("/clientes", "Clientes", "predio"),
    ("/vencimentos", "Vencimentos", "relogio"),
    ("/vendas", "Vendas", "carrinho"),
    ("/comissoes", "Comissões", "moeda"),
    ("/relatorios", "Relatórios", "documento"),
    ("/inteligencia", "Inteligência", "alvo"),
    ("/ia", "IA Comercial", "brilho"),
    ("/agente", "SDR Core", "brilho"),  # o nome que a marca der ao agente entra no lugar (tela)
    ("/conversas", "Conversas", "conversa"),
    ("/oficial", "API Oficial", "selo"),
    ("/whatsapp", "WhatsApp", "celular"),
    ("/email", "E-mail", "carta"),
    ("/permissoes", "Permissões", "cadeado"),
    ("/configuracoes", "Configurações", "engrenagem"),
]
MENU_PARCEIRO = [
    ("/portal", "Meu painel", "grafico"),
    ("/portal/indicar", "Indicar cliente", "pessoas"),
    ("/portal/clientes", "Minha carteira", "predio"),
    ("/portal/vencimentos", "Vencimentos", "relogio"),
]
# Menu na barra de cima (novo visual, 27/11/2026, pedido da Maria; templates/_menu_cima.html): os grupos de cima e as
# telas de cada um. Dentro do grupo, as telas seguem a ordem do menu acima; tela fora dos grupos vai para "Outros".
GRUPOS_DO_MENU = [
    ("Visão geral", "grafico", ("/",)),
    ("Prospecção", "megafone", ("/campanhas", "/empresas-novas", "/renovacao", "/prospeccao", "/assertiva", "/leads",
                                "/cadencias")),
    ("Operação", "enviar", ("/envios", "/fila", "/agenda", "/conversas", "/oficial", "/whatsapp", "/email")),
    ("Relacionamento", "aperto", ("/oportunidades", "/parceiros", "/clientes", "/vencimentos", "/vendas", "/comissoes")),
    ("Análise", "documento", ("/relatorios", "/inteligencia", "/ia", "/agente")),
    ("Portal", "grafico", ("/portal", "/portal/indicar", "/portal/clientes", "/portal/vencimentos")),
    ("Configurações", "engrenagem", ("/permissoes", "/configuracoes")),
]
# telas sem item próprio no menu: qual item fica marcado (se a pessoa tiver esse item)
TELA_DE_OUTRO_ITEM = {"/permissoes": "/configuracoes", "/whatsapp": "/configuracoes", "/email": "/configuracoes",
                      "/categorias": "/configuracoes", "/conhecimento": "/configuracoes", "/visuais": "/campanhas",
                      "/templates": "/cadencias"}
# os números vermelhos do menu: o id que o static/notificacoes.js atualiza e a variável da tela
CONTADORES_DO_MENU = {"/oportunidades": ("contador-oportunidades", "oportunidades_novas"),
                      "/oficial": ("contador-oficial", "oficial_nao_lidas"),
                      "/conversas": ("contador-conversas", "conversas_nao_lidas")}


def item_marcado(menu: list, caminho: str) -> str:
    """O item do menu da tela aberta: o mesmo endereço, o começo mais longo ("/leads/12" é Leads) ou, para telas sem
    item próprio, o item onde ficam (WhatsApp de quem vê as Configurações é Configurações)."""
    links = [m[0] for m in menu]
    if caminho in links:
        return caminho
    comecos = [link for link in links if link not in ("/", "/portal") and caminho.startswith(link)]
    if comecos:
        return max(comecos, key=len)
    for comeco, link in TELA_DE_OUTRO_ITEM.items():
        if caminho.startswith(comeco) and link in links:
            return link
    return ""


def menu_em_grupos(menu: list, caminho: str, numeros: dict) -> list:
    """Os grupos da barra de cima com as telas que a pessoa vê. Cada grupo diz se está aberto (a tela aberta é dele),
    se mostra a segunda barra (só com 2 telas ou mais: Visão geral e Configurações têm uma) e o número vermelho dele
    (a soma dos números das telas dele, para ver a mensagem nova estando em outro grupo; sugestão aceita em 27/11)."""
    marcado = item_marcado(menu, caminho)
    todos = {link for _titulo, _icone, links in GRUPOS_DO_MENU for link in links}
    grupos = []
    for titulo, icone, links in GRUPOS_DO_MENU + [("Outros", "grafico", None)]:
        itens = [m for m in menu if (m[0] in links if links is not None else m[0] not in todos)]
        if not itens:
            continue
        contadores = [CONTADORES_DO_MENU[m[0]][0] for m in itens if m[0] in CONTADORES_DO_MENU]
        aberto = any(m[0] == marcado for m in itens)
        grupos.append({"titulo": titulo, "icone": icone, "link": itens[0][0], "itens": itens, "aberto": aberto,
                       "segunda_barra": aberto and len(itens) > 1, "contadores": contadores,
                       "soma": sum(int(numeros.get(CONTADORES_DO_MENU[m[0]][1]) or 0)
                                   for m in itens if m[0] in CONTADORES_DO_MENU)})
    return grupos


def avisar(request: Request, texto: str, tipo: str = "ok") -> None:
    avisos = request.session.get("avisos", [])
    avisos.append([tipo, texto])
    request.session["avisos"] = avisos[-5:]


def telas_da_equipe(usuario: Usuario) -> list[str]:
    """Os endereços do menu que esta pessoa abre (o SDR Core só leva a pessoa a uma tela destas)."""
    permissoes = autorizacao.efetivas(usuario)
    return [link for link, _nome, _icone in MENU_EQUIPE if PERMISSAO_DO_MENU[link] in permissoes]


def tela(request: Request, nome: str, contexto: dict | None = None, status_code: int = 200):
    usuario = getattr(request.state, "usuario", None)
    # antes das sessões do topo: na página de erro ainda não foram calculadas, e abrem a delas (banco.motor_das_telas)
    permissoes = autorizacao.efetivas(usuario) if usuario else {}
    avisos_novos = oportunidades_novas = oficial_nao_lidas = conversas_nao_lidas = 0
    tem_api_oficial = False
    mostrar_vendas = mostrar_agenda = False
    wl = {"disponivel": False, "conectado": False}
    agente_da_tela = None
    if usuario and usuario.perfil != "parceiro":
        from .banco import FabricaSessao, ler_config

        with FabricaSessao() as db:
            from .banco import usar_config_da_ar

            usar_config_da_ar(db, request.session.get("ar_entrada") if usuario.master else usuario.tenant_id)
            mostrar_vendas = ler_config(db, "mostrar_vendas") == "1"
            mostrar_agenda = ler_config(db, "mostrar_agenda") == "1"
            from . import agente, isolamento, novidades

            isolamento.ligar(db, usuario, request.session.get("ar_entrada") if usuario.master else None)  # a AR de quem vê
            # Os números vermelhos do menu (o navegador os atualiza depois sozinho, static/notificacoes.js):
            # Oportunidades = as novas da AR de quem vê, a mesma conta da aba "Novas" (19/11/2026); API Oficial = as
            # mensagens novas, só na AR que tem a API oficial (21/11/2026); Conversas = as recebidas não lidas nos
            # números que a pessoa vê (23/11/2026); Avisos = o sininho
            conta = novidades.contadores(db, usuario)
            avisos_novos = conta["avisos"]
            oportunidades_novas = conta.get("oportunidades", 0)
            tem_api_oficial = "oficial" in conta
            oficial_nao_lidas = conta.get("oficial", 0)
            conversas_nao_lidas = conta.get("conversas", 0)
            agente_da_tela = agente.para_o_balao(db, usuario, isolamento.ar_da_sessao(db), request.url.path)
        from . import conexoes

        with FabricaSessao() as db:
            wl = conexoes.para_o_menu(db, usuario, request.session.get("ar_entrada") if usuario.master else None)
            db.commit()
    from . import marca
    from .banco import FabricaSessao as _Fabrica

    with _Fabrica() as db:  # white label, Fase 5: a marca da AR de quem vê (antes de entrar: a plataforma, neutra)
        marca_tela = marca.da_tela(request, usuario, db)
    menu = MENU_PARCEIRO if usuario and usuario.perfil == "parceiro" else MENU_EQUIPE
    if agente_da_tela:  # com o nome que a marca deu ao agente
        menu = [(link, agente_da_tela["nome"] if link == "/agente" else nome_, icone) for link, nome_, icone in menu]
    dados = {
        "request": request,
        "usuario": usuario,
        "ar_entrada_nome": request.session.get("ar_entrada_nome", "") if usuario and usuario.master else "",
        "ar_entrada_ate": request.session.get("ar_entrada_ate") if usuario and usuario.master else None,
        "hora_de": lambda segundos: datetime.fromtimestamp(segundos).strftime("%H:%M"),
        "avisos_novos": avisos_novos,
        "oportunidades_novas": oportunidades_novas,
        "oficial_nao_lidas": oficial_nao_lidas,
        "conversas_nao_lidas": conversas_nao_lidas,
        "wl": wl,
        "csrf": token_csrf(request),
        "avisos": request.session.pop("avisos", []),
        # Permissões, WhatsApp e E-mail ficam dentro de Configurações; no menu de cima só para quem não vê as Configurações
        "menu": [m for m in menu if PERMISSAO_DO_MENU[m[0]] in permissoes
                 and not (m[0] in DENTRO_DAS_CONFIGURACOES and "configuracoes.ver" in permissoes)
                 and (m[0] != "/oficial" or tem_api_oficial)] if usuario else [],
        # nas telas: {% if pode('leads.atribuir') %} (só esconde o botão; a rota confere de novo)
        "pode": lambda codigo: codigo in permissoes,
        "ve_tudo_em": lambda codigo: permissoes.get(codigo) == autorizacao.TUDO,
        # filtro "de quem": quem alcança registros de outras pessoas (tudo, quem está abaixo ou a equipe)
        "escolhe_de_quem": lambda codigo: autorizacao.escolhe_de_quem(usuario, codigo),
        "mostrar_vendas": mostrar_vendas,
        "mostrar_agenda": mostrar_agenda,
        "caminho": request.url.path,
        "agente": agente_da_tela,  # o balão do SDR Core (templates/_agente.html); None = sem balão
        "hoje": date.today(),
        # {{ marca.curto }}, {{ marca.frase('com') }} ("com a MS", "com o Grupo Certy"), {{ marca.logo_url }}...
        "marca": marca_tela,
        # textos do sistema escritos com o nome da MS (exemplos dos tons, modelos): com a empresa de quem vê
        "com_marca": lambda texto: (marca.aplicar(texto, usuario, marca_tela["ar"], modelo=True)
                                    if marca_tela["ar"] else texto),
    }
    dados.update(contexto or {})
    # a barra de cima (templates/_menu_cima.html): depois do contexto, que pode trocar o "caminho" (a campanha de
    # renovação marca Renovação, rotas/sdr.py)
    dados["menu_marcado"] = item_marcado(dados["menu"], dados["caminho"])
    dados["menu_grupos"] = menu_em_grupos(dados["menu"], dados["caminho"], dados)
    return modelos_html.TemplateResponse(request, nome, dados, status_code=status_code)


def pedaco(request: Request, nome: str, contexto: dict) -> Response:
    """Um pedaço de tela que o navegador põe numa página já aberta: sem o menu, os avisos e as contas do topo."""
    permissoes = autorizacao.efetivas(request.state.usuario)
    resposta = modelos_html.TemplateResponse(request, nome, {
        "csrf": token_csrf(request), "hoje": date.today(), "pode": lambda codigo: codigo in permissoes, **contexto})
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


def voltar(destino: str) -> RedirectResponse:
    return RedirectResponse(destino, status_code=303)


def aberta_em_outra_marca(request: Request, db, da_tela, ar: int | None, nada: str = "Nada foi mudado") -> bool:
    """A tela ficou aberta e a marca mudou: a entrada do Admin Master nela venceu (2 h) ou foi trocada em outra aba.
    Avisa, e quem chama volta sem fazer nada: o clique dado na tela de uma marca não vale para a outra. `da_tela` é o
    campo escondido "marca" do formulário (0 = a plataforma): só é comparado, nunca escolhe a marca. Sem ele, a página é
    de antes de o campo existir e passa."""
    if not da_tela or str(da_tela) == str(ar or 0):
        return False
    from . import marca

    de_quem = marca.frase(marca.da_ar(db, ar), "de") if ar else "da plataforma"
    avisar(request, f"{nada}: esta tela tinha sido aberta em outra marca. Agora ela mostra o que é {de_quem}: confira e "
                    "faça de novo.", "erro")
    return True


def arquivo(conteudo: bytes, nome: str, tipo: str) -> Response:
    return Response(conteudo, media_type=tipo, headers={"Content-Disposition": f'attachment; filename="{nome}"'})


TIPOS_ARQUIVO = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}
