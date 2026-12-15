"""Nova campanha (nov/2026): tons que mudam as mensagens também sem IA, toques novos (pergunta rápida, dica útil,
convite por e-mail) e cadências novas da IA SDR."""

from datetime import date

from sqlalchemy import select

from app import cadencias, config, modelos_segmento, sdr
from app.banco import gravar_config, sessao
from app.modelos import CADENCIAS_SDR_EXTRAS, Cadencia, Categoria, Lead, Tarefa, Usuario


def _admin(db):
    return db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()


def _lead(db, nome, categoria="contabil", **extra):
    cat = db.execute(select(Categoria).where(Categoria.codigo == categoria)).scalars().first()
    lead = Lead(empresa=nome, cidade="Recife", estado="PE", responsavel="Ana Souza", categoria=cat,
                whatsapp="81974440000", email="ana@tom-teste.com.br", **extra)
    db.add(lead)
    db.flush()
    return lead


def test_cada_tom_tem_o_proprio_texto_e_segue_as_regras(cliente):
    with sessao() as db:
        lead = _lead(db, "Tom Contabilidade Ltda")
        primeiras = {}
        for tom in config.TONS:
            msgs = sdr.mensagens_por_regras(db, lead, _admin(db), tom=tom)
            assert {"apresentacao", "pergunta", "praticidade", "conteudo", "receita", "convite", "encerramento"} <= set(msgs)
            for angulo, m in msgs.items():
                juntos = m["whatsapp"] + m["email"] + m["assunto"]
                assert sdr.texto_seguro(m["whatsapp"]) and sdr.texto_seguro(m["email"]), (tom, angulo)
                assert "{" not in juntos and "viu minha mensagem" not in juntos.lower(), (tom, angulo)
                # sem frase de saída (15/12/2026), em nenhum toque nem canal
                assert "não envio mais" not in juntos and "não enviaremos" not in juntos, (tom, angulo)
            primeiras[tom] = msgs["apresentacao"]["whatsapp"]
        assert len(set(primeiras.values())) == len(config.TONS)  # cada tom começa de um jeito
        assert primeiras["pergunta"].startswith("Oi, Ana!") and "vocês indicam alguém?" in primeiras["pergunta"]
        assert primeiras["formal"].startswith("Prezado(a) Ana,")
        assert "Atenciosamente" in sdr.mensagens_por_regras(db, lead, _admin(db), tom="formal")["receita"]["email"]
        assert "escritórios contábeis" in primeiras["parceiro"]  # vocabulário do segmento
        db.rollback()


def test_tons_valem_para_todos_os_segmentos_e_para_o_generico(cliente):
    with sessao() as db:
        codigos = [c for c in modelos_segmento.SEGMENTOS if db.execute(
            select(Categoria.id).where(Categoria.codigo == c)).first()]
        for codigo in codigos + ["outros"]:
            lead = _lead(db, f"Segmento {codigo} Teste", categoria=codigo)
            for tom in config.TONS:
                for angulo, m in sdr.mensagens_por_regras(db, lead, _admin(db), tom=tom).items():
                    assert sdr.texto_seguro(m["whatsapp"]) and sdr.texto_seguro(m["email"]), (codigo, tom, angulo)
                    # sem frase de saída (15/12/2026) e sem parágrafo vazio no lugar dela (antes da assinatura)
                    juntos = m["whatsapp"] + m["email"]
                    assert "não envio mais" not in juntos and "não enviaremos" not in juntos, (codigo, tom, angulo)
                    assert m["whatsapp"] == m["whatsapp"].strip() and "\n\n\n" not in m["email"], (codigo, tom, angulo)
        db.rollback()


def test_convite_leva_o_link_do_whatsapp_quando_configurado(cliente):
    with sessao() as db:
        lead = _lead(db, "Convite Link Ltda")
        assert "é só responder" in sdr.mensagens_por_regras(db, lead, _admin(db))["convite"]["email"]
        gravar_config(db, "whatsapp_convite", "(81) 99999-8888")
        assert "https://wa.me/5581999998888" in sdr.mensagens_por_regras(db, lead, _admin(db))["convite"]["email"]
        gravar_config(db, "whatsapp_convite", "")
        db.rollback()


def test_cadencias_novas_e_campanha_com_pergunta_primeiro(cliente):
    with sessao() as db:
        nomes = {c.nome: c for c in db.execute(select(Cadencia)).scalars()}
        for nome, _, passos in CADENCIAS_SDR_EXTRAS:
            assert nome in nomes and [(p.dia, p.angulo) for p in nomes[nome].passos] == [(d, a) for d, _, a, _ in passos]
        cad = nomes["Pergunta primeiro – 3 toques (D1, D4, D10)"]
        lead = _lead(db, "Pergunta Primeiro Ltda")
        textos = {lead.id: sdr.mensagens_por_regras(db, lead, _admin(db), tom="direto")}
        r = cadencias.aplicar(db, cad, [lead], _admin(db), date.today(), None, textos, ["whatsapp"], "rascunho",
                              tom="direto")
        assert r["leads"] == 1
        toques = db.execute(select(Tarefa).where(Tarefa.lead_id == lead.id).order_by(Tarefa.data, Tarefa.id)).scalars().all()
        assert [t.angulo for t in toques] == ["pergunta", "apresentacao", "encerramento"]
        assert toques[0].mensagem == textos[lead.id]["pergunta"]["whatsapp"] and "10 minutos" in toques[0].mensagem
        # toque que a IA não escreveu: sai das regras do tom (não fica vazio)
        outro = _lead(db, "Sem Pergunta Da IA Ltda")
        so_ia = {outro.id: {a: m for a, m in sdr.mensagens_por_regras(db, outro, _admin(db)).items()
                            if a in config.ANGULOS}}
        cadencias.aplicar(db, cad, [outro], _admin(db), date.today(), None, so_ia, ["whatsapp"], "rascunho")
        primeira = db.execute(select(Tarefa).where(Tarefa.lead_id == outro.id).order_by(Tarefa.data, Tarefa.id)).scalars().first()
        assert primeira.angulo == "pergunta" and primeira.mensagem.strip()
        db.rollback()


def test_tela_nova_campanha_com_tons_e_cadencias(cliente):
    pagina = cliente.get("/campanhas/nova").text
    assert pagina.index("Onde?") < pagina.index("Que tipo de empresa?")  # a cidade vem antes (as quantidades dependem dela)
    assert pagina.count('name="tom"') == len(config.TONS) and "Pergunta curta" in pagina and "Formal e institucional" in pagina
    for nome, _, _ in CADENCIAS_SDR_EXTRAS:
        assert nome.split(" (")[0] in pagina
    assert "Prospecção de escritórios (10 dias)" not in pagina  # cadência da Agenda (ligação/LinkedIn) não serve aqui
    assert "⭐ Mais indicado" in pagina and 'id="mostrar-vazias"' in pagina and 'data-so-email="1"' in pagina


def test_cadencia_repetida_some_da_tela_e_e_removida(cliente):
    from app import empresas_novas
    from app.modelos import Campanha, PassoCadencia, _remover_cadencias_repetidas

    nome = CADENCIAS_SDR_EXTRAS[0][0]
    with sessao() as db:
        empresas_novas.garantir_cadencia(db)  # a de venda existe, mas não é para campanha de parceiros
        for _ in range(2):  # como na nuvem: duas cópias criaram a mesma cadência
            cad = Cadencia(nome=nome, descricao="repetida")
            cad.passos.append(PassoCadencia(dia=1, canal="auto", acao="Primeiro contato", angulo="apresentacao"))
            db.add(cad)
        db.flush()
        usada = db.execute(select(Cadencia).where(Cadencia.nome == nome).order_by(Cadencia.id.desc())).scalars().first()
        db.add(Campanha(nome="Usa a repetida", cadencia_id=usada.id, usuario_id=_admin(db).id))
        db.commit()
    pagina = cliente.get("/campanhas/nova").text
    assert pagina.count(nome.split(" (")[0] + "</b>") == 1  # na tela, uma vez só
    assert empresas_novas.CADENCIA_NOME.split(" (")[0] not in pagina
    with sessao() as db:
        assert _remover_cadencias_repetidas(db) == 1  # a repetida sem uso sai; a usada por campanha fica
        assert db.execute(select(Cadencia.id).where(Cadencia.nome == nome)).all().__len__() == 2
        assert db.get(Cadencia, usada.id) is not None


def test_pergunta_final_escolhida_vale_em_todos_os_tons(cliente):
    pergunta = "Podemos falar 10 minutos esta semana?"
    with sessao() as db:
        lead = _lead(db, "Pergunta Final Contabil Ltda")
        assert all(sdr.texto_seguro(p) for p in config.CTAS) and len(config.CTAS) >= 14
        for tom in config.TONS:
            msgs = sdr.mensagens_por_regras(db, lead, _admin(db), cta=pergunta, tom=tom)
            assert pergunta in msgs["apresentacao"]["whatsapp"], tom  # antes o modelo do segmento ignorava a escolha
            assert sdr.texto_seguro(msgs["apresentacao"]["whatsapp"]), tom
            if tom != "pergunta":  # nesse tom a pergunta abre a mensagem; nos outros, nada vem depois dela (15/12/2026)
                assert msgs["apresentacao"]["whatsapp"].endswith(pergunta), tom
        # sem escolha, o consultivo continua com os modelos do segmento (variedade)
        assert sdr.mensagens_por_regras(db, lead, _admin(db))["apresentacao"]["fonte"] == "modelos do segmento"
        # escolhida: os toques seguintes continuam com os modelos do segmento
        assert sdr.mensagens_por_regras(db, lead, _admin(db), cta=pergunta)["praticidade"]["fonte"] == "modelos do segmento"
        db.rollback()


def test_variar_a_pergunta_entre_as_empresas(cliente):
    with sessao() as db:
        leads = [_lead(db, f"Variar Pergunta {i} Ltda") for i in range(len(config.CTAS_VARIAR))]
        usadas = set()
        for lead in leads:
            texto = sdr.mensagens_por_regras(db, lead, _admin(db), cta=config.CTA_VARIAR)["apresentacao"]["whatsapp"]
            achada = [p for p in config.CTAS_VARIAR if p in texto]
            assert len(achada) == 1 and sdr.cta_do_lead(config.CTA_VARIAR, lead) == achada[0]
            usadas.add(achada[0])
        assert usadas == set(config.CTAS_VARIAR)  # cada empresa uma diferente, todas usadas
        db.rollback()


def test_tela_e_pergunta_escrita_a_mao(cliente):
    from conftest import csrf_de

    pagina = cliente.get("/campanhas/nova").text
    for titulo, perguntas in config.CTAS_GRUPOS:
        assert titulo in pagina
    assert 'value="__variar__"' in pagina and 'value="__minha__"' in pagina and 'name="cta_livre"' in pagina
    r = cliente.post("/campanhas/nova", data={
        "csrf": csrf_de(pagina), "nome": "CTA proibido", "cidade": "Recife", "estado": "PE", "quantidade": "5",
        "categorias": ["contabil"], "canais": ["email"], "tom": "consultivo", "objetivo": "Encontrar parceiros",
        "cta": "__minha__", "cta_livre": "Pagamos R$ 50 por indicação, topa?"})
    assert "A pergunta final não pode ter valores" in r.text
