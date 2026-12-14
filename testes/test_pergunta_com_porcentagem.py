"""Pergunta final escrita com porcentagem (Nova campanha > "Do seu jeito: Escrever a minha"). Pedido da Maria em
14/12/2026: depois de perguntar "por que o sistema tem essa trava de porcentagem?", ela escolheu "Liberar porcentagem".

A pergunta escrita na campanha pode ter porcentagem ("20% de comissão"). Valores em R$, desconto, exclusividade,
contrato, "garantimos" e as frases de propaganda continuam barrados nela. Nas mensagens, a pergunta passa pela regra
dela e o resto do texto pela de sempre: a IA e os modelos continuam sem porcentagem fora da pergunta."""

import json
from datetime import date

import pytest
from sqlalchemy import select

from app import cadencias, campanhas, config, ia, pesquisa, sdr
from app.banco import sessao
from app.modelos import Campanha, Categoria, Lead, Tarefa, Usuario
from app.rotas.sdr import _cadencias_da_ia
from conftest import csrf_de

COM = "Quer ganhar 20% de comissão por cada certificado que indicar?"
SEM = "Quer ganhar uma comissão por cada certificado que indicar?"  # a mesma pergunta, sem a porcentagem


@pytest.fixture(autouse=True)
def sem_internet(monkeypatch):
    """A pesquisa nunca sai para a internet nos testes."""
    monkeypatch.setattr(pesquisa, "descobrir_site", lambda *a, **k: "")
    monkeypatch.setattr(pesquisa, "ler_site", lambda *a, **k: {})
    monkeypatch.setattr(pesquisa, "dados_do_cnpj", lambda *a, **k: {})
    monkeypatch.setattr(pesquisa, "dados_do_site", lambda *a, **k: {})


def _admin(db) -> Usuario:
    return db.execute(select(Usuario).where(Usuario.email == "admin@teste.com.br")).scalars().one()


def _lead(db, nome: str, categoria: str = "contabil") -> Lead:
    cat = db.execute(select(Categoria).where(Categoria.codigo == categoria)).scalars().first()
    lead = Lead(empresa=nome, cidade="Recife", estado="PE", responsavel="Ana Souza", categoria=cat,
                whatsapp="81974441111", email="ana@porcentagem-teste.com.br")
    db.add(lead)
    db.flush()
    return lead


def test_a_pergunta_pode_ter_porcentagem_e_o_resto_da_regra_continua():
    assert sdr.pergunta_segura(COM) and sdr.pergunta_segura("Topa ganhar 15 % a mais por indicação?")
    for proibida in ("Pagamos R$ 50 por indicação, topa?", "Temos 20% de desconto para seus clientes, topa?",
                     "Parceria exclusiva na sua cidade, topa?", "Sem contrato, podemos conversar?",
                     "Garantimos 20% de comissão, topa?", "Não perca: 20% de comissão!", "Promoção de 10%, topa?"):
        assert not sdr.pergunta_segura(proibida), proibida
    # nas mensagens: a pergunta passa pela regra dela e o resto do texto pela de sempre
    texto = f"Olá! Sou a Ana, da MS Certificação Digital.\n\n{COM}\n\n{sdr.RODAPE_OPT_OUT}"
    assert sdr.texto_seguro(texto, COM)
    assert not sdr.texto_seguro(texto)  # sem dizer qual é a pergunta, vale a regra de sempre
    assert not sdr.texto_seguro(texto, "Outra pergunta?")  # pergunta que não está no texto não libera nada
    assert not sdr.texto_seguro(texto.replace("Olá!", "Olá! Pagamos 30% a mais."), COM)  # % fora da pergunta
    assert not sdr.texto_seguro(texto.replace("Olá!", "Olá! Temos desconto."), COM)
    ruim = "Pagamos R$ 50 e 20% por indicação, topa?"
    assert not sdr.texto_seguro(f"Olá!\n\n{ruim}", ruim)  # R$ continua barrado no texto todo, a pergunta junto
    # pergunta que não passa na regra dela não libera a porcentagem, nem colada numa palavra (sem o \b do "desconto")
    assert not sdr.pergunta_segura("descontos de 20%?") and not sdr.texto_seguro("Ganhedescontos de 20%?", "descontos de 20%?")
    # a caixa de texto manda \r\n: a pergunta com várias linhas é achada do mesmo jeito
    longa = "Funciona assim:\n- o escritório indica;\n- e ganha 20% de comissão.\nFaz sentido?"
    assert sdr.texto_seguro(f"Olá!\n\n{longa}\n\nAbraço".replace("\n", "\r\n"), longa)
    # nada que atravesse a borda da pergunta passa: só o "%" inteiro dentro dela
    p = "20% de comissão por certificado indicado. Topa?"
    assert sdr.texto_seguro(f"Oferta:\n\n{p}", p) and not sdr.texto_seguro(f"Oferta: 1{p}", p)  # "120%"
    p = "50 por indicação faz sentido para vocês?"
    assert sdr.pergunta_segura(p) and not sdr.texto_seguro(f"Pagamos R$ {p}", p)  # "R$ 50"
    p = "oportunidade de ganhar 20% por indicação: topa?"
    assert sdr.pergunta_segura(p) and not sdr.texto_seguro(f"Uma excelente {p}", p)  # "excelente oportunidade"
    assert not sdr.texto_seguro("Pagamos 30% por indicação, faz sentido?", "%")  # pergunta sem sentido não libera
    assert not sdr.texto_seguro("Quer ganhar 20% por indicação?", "Quer ganhar 20")
    # mais de um jeito da pergunta (como foi escrita e como a marca deixou): vale qualquer um
    assert sdr.texto_seguro(texto, ("Outra pergunta?", COM)) and not sdr.texto_seguro(texto, ("Outra?", ""))
    # o que já valia continua valendo
    assert not sdr.texto_seguro("Comissão de 20% por certificado") and not sdr.texto_seguro("")
    assert not sdr.texto_seguro("", COM) and not sdr.texto_seguro(None, COM)
    assert sdr.RE_NEGOCIACAO.pattern == r"R\$\s*\d|\d+\s*%|\bdesconto|\bexclusiv|\bcontrato\b|\bgarant[oi]mos\b"


def test_tela_aceita_a_pergunta_com_porcentagem_e_barra_o_resto(cliente, monkeypatch):
    monkeypatch.setattr(campanhas, "gerar_em_segundo_plano", lambda *a, **k: None)  # só a gravação interessa aqui
    pagina = cliente.get("/campanhas/nova").text
    # a tela confere com a regra da pergunta (sem a porcentagem) e o aviso não fala mais de porcentagem
    inicio = pagina.index("const REGRAS_CTA = ") + len("const REGRAS_CTA = ")
    regras = json.loads(pagina[inicio:pagina.index("};", inicio) + 1])
    assert regras["regex"] == sdr.RE_PERGUNTA.pattern and "%" not in regras["regex"] and "desconto" in regras["regex"]
    assert "não pode ter valores em R$, desconto" in pagina and "porcentagem, desconto" not in pagina
    dados = {"csrf": csrf_de(pagina), "nome": "Pergunta com porcentagem", "base": "receita", "cidade": "Recife",
             "estado": "PE", "quantidade": "5", "categorias": ["contabil"], "canais": ["whatsapp"], "tom": "consultivo",
             "cta": "__minha__", "cta_livre": COM, "envio_html": "texto", "inicio": date.today().isoformat(),
             "objetivo": "Encontrar parceiros"}
    r = cliente.post("/campanhas/nova", data=dados, follow_redirects=False)
    cid = int(r.headers["location"].rsplit("/", 1)[1])
    try:
        with sessao() as db:
            assert db.get(Campanha, cid).cta == COM
    finally:
        with sessao() as db:
            db.get(Campanha, cid).status = "cancelada"  # sai do caminho dos outros testes
    # desconto (mesmo com a porcentagem) continua barrado: o aviso é o do servidor (o da tela está sempre no script)
    r = cliente.post("/campanhas/nova", data={**dados, "cta_livre": "Temos 20% de desconto para os seus clientes, topa?"})
    assert '<div class="aviso aviso-erro">A pergunta final não pode ter valores em R$, desconto' in r.text


def test_com_porcentagem_as_mensagens_sao_as_mesmas_da_pergunta_sem_ela(cliente):
    """Em todos os tons e nos três jeitos de começar a cadência, a pergunta com porcentagem dá as mesmas mensagens da
    pergunta sem ela: nenhum toque troca de versão por causa da porcentagem."""
    with sessao() as db:
        admin = _admin(db)
        leads = [_lead(db, "Porcentagem Contabilidade Ltda"), _lead(db, "Porcentagem Generica Ltda", "outros")]
        assert sdr.ramo_confirmado(leads[0]) and not sdr.ramo_confirmado(leads[1])  # modelos do segmento e genérico
        for lead in leads:
            for tom in config.TONS:
                for primeiro in ("apresentacao", "pergunta", "convite"):
                    com = sdr.mensagens_por_regras(db, lead, admin, COM, tom, primeiro)
                    sem = sdr.mensagens_por_regras(db, lead, admin, SEM, tom, primeiro)
                    alvo = sdr.toque_da_pergunta(primeiro)
                    caso = (lead.empresa, tom, primeiro)
                    assert all(COM in com[alvo][canal] for canal in ("whatsapp", "email")), caso
                    assert com.keys() == sem.keys(), caso
                    for angulo, m in sem.items():
                        for campo in ("whatsapp", "email", "assunto", "fonte"):
                            assert com[angulo][campo] == m[campo].replace(SEM, COM), (*caso, angulo, campo)
                        # a exceção só no toque que a pergunta fecha: nos outros, nada de porcentagem
                        for canal in ("whatsapp", "email"):
                            assert sdr.texto_seguro(com[angulo][canal], COM if angulo == alvo else ""), (*caso, angulo)
        db.rollback()


def test_a_pergunta_com_porcentagem_fecha_o_primeiro_toque_de_qualquer_cadencia(cliente):
    with sessao() as db:
        admin = _admin(db)
        lead = _lead(db, "Porcentagem Cadencias Contabilidade")
        for cad in _cadencias_da_ia(db):
            primeiro = cadencias.angulo_do_primeiro_toque(cad)
            camp = Campanha(nome=f"Porcentagem {cad.nome}", usuario_id=admin.id, cta=COM, canais="whatsapp,email",
                            status="gerando", cadencia_id=cad.id)
            db.add(camp)
            db.flush()
            msgs = sdr.mensagens_por_regras(db, lead, admin, COM, "consultivo", primeiro)
            cadencias.aplicar(db, cad, [lead], admin, date.today(), camp.id, {lead.id: msgs}, ["whatsapp", "email"],
                              "rascunho", COM, "consultivo", permitir_em_andamento=True)
            db.flush()
            tarefas = db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id)).scalars().all()
            no_primeiro = [t for t in tarefas if t.passo_id == cad.passos[0].id]
            assert no_primeiro and all(COM in t.mensagem for t in no_primeiro), cad.nome
            assert not [t for t in tarefas if t.passo_id != cad.passos[0].id and "%" in (t.mensagem or "")], cad.nome
            assert all(sdr.texto_seguro(t.mensagem, COM) and "{" not in t.mensagem for t in tarefas), cad.nome
        db.rollback()


def test_ia_copia_a_pergunta_com_porcentagem_e_nao_poe_outras(cliente, monkeypatch):
    pedidos = []
    simples = "Olá! Vi o trabalho de vocês com empresas da região. Faz sentido conversarmos?"
    resposta = {a: {"whatsapp": simples, "assunto": "Assunto", "email": simples} for a in config.ANGULOS}
    com = f"Olá! Vi o trabalho de vocês com empresas da região.\n\n{COM}"
    resposta["apresentacao"] = {"whatsapp": com, "assunto": "Assunto", "email": com}
    resposta["fatos_usados"] = []
    monkeypatch.setattr(ia, "disponivel", lambda: True)
    monkeypatch.setattr(ia, "perguntar", lambda db, pedido, *a, **k: pedidos.append(pedido) or resposta)
    with sessao() as db:
        admin = _admin(db)
        lead = _lead(db, "Porcentagem IA Contabilidade")
        msgs = sdr.gerar_mensagens(db, lead, admin, COM)
        assert f'palavra por palavra: "{COM}"' in pedidos[-1] and "copie como está" in pedidos[-1]
        assert msgs["apresentacao"]["fonte"] == "ia" and COM in msgs["apresentacao"]["whatsapp"]  # fica o texto da IA
        assert msgs["praticidade"]["fonte"] == "ia"
        # a IA pôs porcentagem fora da pergunta: aquele toque volta para a versão das regras
        resposta["apresentacao"] = {k: v.replace("Olá!", "Olá! Pagamos 30% por indicação.") if k != "assunto" else v
                                    for k, v in resposta["apresentacao"].items()}
        resposta["praticidade"] = {"whatsapp": "Nossos parceiros ganham 20% a mais. Faz sentido?", "assunto": "Assunto",
                                   "email": "Nossos parceiros ganham 20% a mais. Faz sentido?"}
        msgs = sdr.gerar_mensagens(db, lead, admin, COM)
        assert msgs["apresentacao"]["fonte"] != "ia" and COM in msgs["apresentacao"]["whatsapp"]
        assert msgs["praticidade"]["fonte"] != "ia" and "%" not in msgs["praticidade"]["whatsapp"]
        assert msgs["receita"]["fonte"] == "ia"  # os toques que seguiram a regra ficam com o texto da IA
        # a pergunta com porcentagem repetida num toque seguinte: só o toque que ela fecha tem a exceção
        repetida = f"Olá! Cada certificado indicado gera remuneração.\n\n{COM}"
        resposta["receita"] = {"whatsapp": repetida, "assunto": "Assunto", "email": repetida}
        msgs = sdr.gerar_mensagens(db, lead, admin, COM)
        assert msgs["receita"]["fonte"] != "ia" and "%" not in msgs["receita"]["whatsapp"]
        # o assunto escrito pela IA segue a regra, sem a exceção: com porcentagem, fica o das regras
        resposta["apresentacao"] = {"whatsapp": com, "assunto": "Comissão de 20% para vocês", "email": com}
        resposta["receita"] = {"whatsapp": simples, "assunto": "Ganhe 20% em cada certificado", "email": simples}
        msgs, regras = sdr.gerar_mensagens(db, lead, admin, COM), sdr.mensagens_por_regras(db, lead, admin, COM)
        assert msgs["apresentacao"]["fonte"] == msgs["receita"]["fonte"] == "ia"
        assert msgs["apresentacao"]["assunto"] == regras["apresentacao"]["assunto"]
        assert msgs["receita"]["assunto"] == regras["receita"]["assunto"] and "%" not in msgs["receita"]["assunto"]
        assert msgs["encerramento"]["assunto"] == "Assunto"  # assunto dentro da regra fica o da IA
        # pergunta sem porcentagem: o pedido à IA fica como antes
        sdr.gerar_mensagens(db, lead, admin, SEM)
        assert "copie como está" not in pedidos[-1]
        db.rollback()


def test_editar_a_mensagem_com_a_pergunta_com_porcentagem(cliente):
    texto = f"Olá! Sou a Ana, da MS Certificação Digital.\n\n{COM}"
    seguinte = "Olá! Retomando meu contato sobre a parceria. Faz sentido conversarmos?"
    with sessao() as db:
        admin = _admin(db)
        lead = _lead(db, "Porcentagem Editar Contabilidade")
        camp = Campanha(nome="Porcentagem editar", usuario_id=admin.id, cta=COM, canais="whatsapp",
                        status="aguardando_aprovacao")
        db.add(camp)
        db.flush()
        t = Tarefa(lead_id=lead.id, campanha_id=camp.id, canal="whatsapp", data=date.today(), status="rascunho",
                   angulo="apresentacao", mensagem=texto, mensagem_whatsapp=texto)
        depois = Tarefa(lead_id=lead.id, campanha_id=camp.id, canal="whatsapp", data=date.today(), status="rascunho",
                        angulo="praticidade", mensagem=seguinte, mensagem_whatsapp=seguinte)
        db.add_all([t, depois])
        db.flush()
        cid, tid, did = camp.id, t.id, depois.id
    try:
        pagina = cliente.get(f"/campanhas/{cid}").text
        novo = texto.replace("Olá!", "Olá, tudo bem?")
        r = cliente.post(f"/campanhas/{cid}/editar-mensagem", data={
            "csrf": csrf_de(pagina), "tarefa_id": str(tid), "mensagem": novo.replace("\n", "\r\n")})  # a caixa manda \r\n
        assert "Mensagens atualizadas." in r.text
        with sessao() as db:
            assert db.get(Tarefa, tid).mensagem.replace("\r\n", "\n") == novo
        # porcentagem fora da pergunta continua barrada, com o aviso dizendo onde ela pode
        r = cliente.post(f"/campanhas/{cid}/editar-mensagem", data={
            "csrf": csrf_de(pagina), "tarefa_id": str(tid), "mensagem": novo.replace("tudo bem?", "tudo bem? Pagamos 30%.")})
        assert "termos que a SDR não pode usar (valores, % fora da pergunta final da campanha" in r.text
        with sessao() as db:
            assert db.get(Tarefa, tid).mensagem.replace("\r\n", "\n") == novo  # ficou como estava
        # a pergunta colada num toque seguinte (que não leva a pergunta) não tem a exceção
        r = cliente.post(f"/campanhas/{cid}/editar-mensagem", data={
            "csrf": csrf_de(pagina), "tarefa_id": str(did), "mensagem": f"{seguinte}\n\n{COM}"})
        assert "termos que a SDR não pode usar" in r.text
        with sessao() as db:
            assert db.get(Tarefa, did).mensagem == seguinte
    finally:
        with sessao() as db:
            db.get(Campanha, cid).status = "cancelada"


def test_editar_o_toque_montado_com_a_marca_do_responsavel_pelo_lead(cliente, monkeypatch):
    """A montagem passa marca.aplicar com o responsável pelo lead (o vendedor dele, gravado no toque), que pode ser de
    outra empresa: a pergunta gravada no toque fica do jeito dessa marca, e a edição acha a pergunta assim também."""
    from app import marca
    from app.seguranca import resumir_senha
    from conftest import SENHA

    pergunta = "Vocês atendem empresas em Recife? Pagamos 20% por certificado indicado."
    texto = f"Olá!\n\n{pergunta.replace(' em Recife', '')}"
    with sessao() as db:
        admin = _admin(db)
        vendedor = Usuario(nome="Vendedor Outra Marca", email="vendedor.porcentagem@exemplo.com.br", perfil="vendedor",
                           senha_hash=resumir_senha(SENHA), tenant_id=admin.tenant_id)
        db.add(vendedor)
        lead = _lead(db, "Porcentagem Marca Contabilidade")
        camp = Campanha(nome="Porcentagem marca", usuario_id=admin.id, cta=pergunta, canais="whatsapp",
                        status="aguardando_aprovacao")
        db.add(camp)
        db.flush()
        t = Tarefa(lead_id=lead.id, campanha_id=camp.id, usuario_id=vendedor.id, canal="whatsapp", data=date.today(),
                   status="rascunho", angulo="apresentacao", mensagem=texto, mensagem_whatsapp=texto)
        db.add(t)
        db.flush()
        cid, tid, vid = camp.id, t.id, vendedor.id
    # só a marca do vendedor tira o " em Recife" (como a de quem representa outra empresa)
    monkeypatch.setattr(marca, "aplicar", lambda txt, usuario=None, ar=None: (txt or "").replace(" em Recife", "")
                        if usuario is not None and usuario.id == vid else (txt or ""))
    try:
        pagina = cliente.get(f"/campanhas/{cid}").text
        novo = texto.replace("Olá!", "Olá, tudo bem?")
        r = cliente.post(f"/campanhas/{cid}/editar-mensagem",
                         data={"csrf": csrf_de(pagina), "tarefa_id": str(tid), "mensagem": novo})
        assert "Mensagens atualizadas." in r.text
        with sessao() as db:
            assert db.get(Tarefa, tid).mensagem == novo
    finally:
        with sessao() as db:
            db.get(Campanha, cid).status = "cancelada"


def test_perguntas_do_toque_acha_a_pergunta_como_a_marca_deixou(monkeypatch):
    """Na montagem, marca.aplicar passa nos textos (marca branca: tira o " em Recife", troca o nome da MS...). A
    pergunta gravada no toque pode não ser igual à da campanha: os dois jeitos valem, só no toque que leva a pergunta."""
    from app import marca

    pergunta = "Vocês atendem empresas em Recife? Pagamos 20% por certificado indicado."
    monkeypatch.setattr(marca, "aplicar", lambda texto, usuario=None, ar=None: (texto or "").replace(" em Recife", ""))
    na_marca = "Vocês atendem empresas? Pagamos 20% por certificado indicado."
    toque = f"Olá!\n\n{na_marca}"
    assert sdr.perguntas_do_toque(pergunta, [None], toque) == (na_marca,)
    assert sdr.texto_seguro(toque.replace("Olá!", "Olá, tudo bem?"), sdr.perguntas_do_toque(pergunta, [None], toque))
    assert sdr.perguntas_do_toque(pergunta, [], toque) == ()  # sem a marca de quem montou, só o jeito escrito
    assert sdr.perguntas_do_toque(pergunta, [None], "Olá! Faz sentido conversarmos?") == ()  # toque sem a pergunta
    assert sdr.perguntas_do_toque(config.CTA_VARIAR, [None], toque) == () and sdr.perguntas_do_toque("", [None], toque) == ()
    # \r\n da caixa de texto não atrapalha
    assert sdr.perguntas_do_toque(COM, [None], "", f"Olá!\r\n\r\n{COM}") == (COM,)
