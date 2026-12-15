"""Frase de saída no fim das mensagens de prospecção (pedido de 15/12/2026, com a foto de um WhatsApp: "tire essa fala
no final das menssagens"). Saíram "(Se não fizer sentido para vocês, é só me avisar que não envio mais mensagens.)" e,
no tom formal, "(Caso não seja de interesse, basta responder esta mensagem e não enviaremos novos contatos.)":
- dos textos do código (tons, sdr.mensagens_por_regras, modelos de cada segmento, modelo "Primeiro contato") e do
  pedido à IA;
- do que já estava guardado e ainda vai sair (banco.tirar_frase_de_saida, uma vez por banco na preparação do banco);
- do texto guardado antes que for montado ou enviado de novo (marca.aplicar).
O pedido de saída continua: SAIR e "não quero receber" tiram o contato (testes/test_sdr.py); as frases do SAIR da
Renovação e das Empresas novas, o descadastro do e-mail e o rodapé do modelo da Meta ficam."""

import json
import time
from datetime import date, datetime

import pytest
from sqlalchemy import select

from app import banco, cadencias, campanhas, config, ia, marca, modelos, modelos_segmento, sdr
from app.banco import gravar_config, ler_config, sessao
from app.modelos import Categoria, Historico, Lead, Mensagem, Tarefa, Template, Trabalho, Usuario

# por extenso (e não importadas do sistema): o teste confere o texto que o cliente recebia
FRASE = "(Se não fizer sentido para vocês, é só me avisar que não envio mais mensagens.)"
FORMAL = "(Caso não seja de interesse, basta responder esta mensagem e não enviaremos novos contatos.)"
PEDACOS = ("não envio mais mensagens", "não enviaremos novos contatos")


def _admin(db):
    return db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()


def _lead(db, nome, categoria="contabil", **extra):
    cat = db.execute(select(Categoria).where(Categoria.codigo == categoria)).scalars().first()
    dados = dict(empresa=nome, cidade="Recife", estado="PE", responsavel="Ana Souza", categoria=cat,
                 whatsapp="81974440000", email="ana@exemplo.com.br")
    lead = Lead(**{**dados, **extra})
    db.add(lead)
    db.flush()
    return lead


def _sem_frase(texto):
    return not any(p in (texto or "") for p in PEDACOS)


def test_as_frases_do_teste_sao_as_do_ajuste():
    assert banco.FRASES_DE_SAIDA == (FRASE, FORMAL)


def test_nenhuma_mensagem_das_regras_tem_a_frase(cliente):
    """Todos os tons, com e sem pergunta escolhida, começando pela apresentação, pela pergunta rápida ou pelo convite,
    com o segmento confirmado (modelos do segmento) e sem ele (textos genéricos): nenhum toque tem a frase, e nenhum
    ficou com o parágrafo vazio no lugar dela."""
    with sessao() as db:
        admin = _admin(db)
        for lead in (_lead(db, "Frase Saida Contabil Ltda"), _lead(db, "Frase Saida Generica Ltda", "outros")):
            for tom in config.TONS:
                for cta in ("", "Podemos falar 10 minutos esta semana?", config.CTA_VARIAR):
                    for primeiro in ("apresentacao", "pergunta", "convite"):
                        for angulo, m in sdr.mensagens_por_regras(db, lead, admin, cta, tom, primeiro).items():
                            caso = (lead.empresa, tom, cta, primeiro, angulo)
                            assert _sem_frase(m["whatsapp"]) and _sem_frase(m["email"]), caso
                            assert m["whatsapp"] == m["whatsapp"].strip() and "\n\n\n" not in m["email"], caso
        for codigo in modelos_segmento.SEGMENTOS:
            assert all(_sem_frase(m["corpo"]) for m in modelos_segmento.modelos_do_segmento(codigo)), codigo
        assert all(_sem_frase(corpo) for *_, corpo in modelos.TEMPLATES_PADRAO)
        db.rollback()


def test_modelos_ja_salvos_com_a_frase_saem_sem_ela(cliente):
    """No servidor, os modelos de apresentação de cada segmento e o "Primeiro contato – WhatsApp" estavam salvos COM a
    frase (o banco dos testes nasce do código, já sem ela). Até o ajuste rodar, a frase sai das mensagens montadas
    (sdr._usar_modelos_do_segmento) e dos toques (marca.aplicar, em cadencias.aplicar); o ajuste deixa os modelos como
    no código (o e-mail continua com a assinatura)."""
    with sessao() as db:
        admin = _admin(db)
        lead = _lead(db, "Frase Saida Modelos Salvos Ltda")
        salvos = db.execute(select(Template).where(Template.categoria == "contabil",
                                                   Template.angulo == "apresentacao")).scalars().all()
        salvos.append(db.execute(select(Template).where(Template.nome == "Primeiro contato – WhatsApp")).scalars().first())
        assert len(salvos) == 6 and salvos[-1] is not None
        originais = {t.id: t.corpo for t in salvos}
        for t in salvos:  # como estavam no servidor
            if t.canal == "email":
                assert modelos_segmento.ASSINATURA in t.corpo
                t.corpo = t.corpo.replace(modelos_segmento.ASSINATURA, f"\n\n{FRASE}{modelos_segmento.ASSINATURA}")
            else:
                t.corpo = f"{t.corpo}\n\n{FRASE}"
        db.flush()
        msgs = sdr.mensagens_por_regras(db, lead, admin)
        assert msgs["apresentacao"]["fonte"] == "modelos do segmento"
        assert _sem_frase(msgs["apresentacao"]["whatsapp"]) and _sem_frase(msgs["apresentacao"]["email"])
        assert msgs["apresentacao"]["email"].rstrip().endswith("mscertificados.com.br")  # a assinatura continua
        # texto com a frase vindo de outro lugar (campanha montada antes): os toques saem sem ela (marca.aplicar)
        msgs["apresentacao"]["whatsapp"] += f"\n\n{FRASE}"
        cadencias.aplicar(db, campanhas.cadencia_sdr(db), [lead], admin, date.today(), None, {lead.id: msgs},
                          ["whatsapp", "email"], "rascunho")
        toques = db.execute(select(Tarefa).where(Tarefa.lead_id == lead.id)).scalars().all()
        assert toques and all(_sem_frase(t.mensagem) and _sem_frase(t.mensagem_whatsapp)
                              and _sem_frase(t.mensagem_email) for t in toques)
        assert any(t.angulo == "apresentacao" and t.mensagem_email.rstrip().endswith("mscertificados.com.br")
                   for t in toques)  # a assinatura do e-mail continua
        assert _sem_frase(ia.abordagem_por_regras(db, lead, admin)["mensagem_whatsapp"])  # ficha do lead, sem IA
        # o ajuste: os modelos voltam a ser como no código
        assert banco.tirar_frase_de_saida(db) >= 6
        db.flush()
        for t in salvos:
            db.refresh(t)
            assert t.corpo == originais[t.id], t.nome
        assert all(_sem_frase(m["whatsapp"]) and _sem_frase(m["email"])
                   for m in sdr.mensagens_por_regras(db, lead, admin).values())
        db.rollback()  # nada fica para os outros testes (test_sdr conta os modelos do segmento)


def test_ajuste_de_uma_vez_tira_a_frase_do_que_ainda_vai_sair(cliente):
    whats = f"Olá! Tudo bem?\n\nFaz sentido conversarmos?\n\n{FRASE}"
    email = f"Prezados,\n\nPodemos agendar uma breve conversa?\n\n{FORMAL}\n\nAtenciosamente,\nAna\nMS Certificação Digital"
    sem_whats = "Olá! Tudo bem?\n\nFaz sentido conversarmos?"
    sem_email = "Prezados,\n\nPodemos agendar uma breve conversa?\n\nAtenciosamente,\nAna\nMS Certificação Digital"
    with sessao() as db:
        assert ler_config(db, "frase_de_saida_retirada") == "1"  # a preparação do banco já rodou o ajuste, uma vez
        lead = _lead(db, "Frase Saida Ajuste Ltda", qualificacao=json.dumps({"mensagem_whatsapp": whats}))
        lead.atualizado_em = antes = datetime(2026, 12, 1, 8, 0)  # mexido há dias (no mesmo segundo, não daria para ver)

        def toque(status, canal="whatsapp", resultado=""):
            t = Tarefa(lead_id=lead.id, canal=canal, data=date.today(), status=status, resultado=resultado,
                       mensagem=whats if canal == "whatsapp" else email, mensagem_whatsapp=whats, mensagem_email=email)
            db.add(t)
            return t

        rascunho, pendente = toque("rascunho"), toque("pendente", "email")
        parado = toque("cancelada", "email", "E-mail não existe: o domínio não recebe e-mails")  # volta com a correção
        feito, cancelado = toque("feita"), toque("cancelada", resultado="Campanha cancelada")
        modelo = Template(nome="Frase de saída (teste)", canal="whatsapp", corpo=whats.replace("\n", "\r\n"))
        no_meio = Template(nome="Frase no meio (teste)", canal="whatsapp", corpo=f"Oi! {FRASE} Abraço.")
        trabalho = Trabalho(tipo="campanha", ref_id=0, estado=json.dumps(
            {"fase": "mensagens", "textos": {"1": {"apresentacao": {"whatsapp": whats, "email": email}}}}))
        enviada = Mensagem(lead_id=lead.id, canal="whatsapp", corpo=whats)
        nota = Historico(lead_id=lead.id, tipo="contato", descricao=whats)
        db.add_all([modelo, no_meio, trabalho, enviada, nota])
        db.flush()
        assert banco.tirar_frase_de_saida(db) >= 6  # o banco dos testes guarda também o que os outros testes criaram
        db.flush()
        for x in (lead, rascunho, pendente, parado, feito, cancelado, modelo, no_meio, trabalho, enviada, nota):
            db.refresh(x)
        assert rascunho.mensagem == rascunho.mensagem_whatsapp == sem_whats and rascunho.mensagem_email == sem_email
        assert pendente.mensagem == pendente.mensagem_email == sem_email  # a assinatura continua
        assert parado.mensagem == sem_email and parado.mensagem_whatsapp == sem_whats
        assert modelo.corpo == sem_whats.replace("\n", "\r\n")  # texto salvo pela tela (\r\n)
        assert json.loads(trabalho.estado)["textos"]["1"]["apresentacao"] == {"whatsapp": sem_whats, "email": sem_email}
        # a sugestão da ficha do lead perde a frase, sem contar como mexida no lead ("lead parado")
        assert json.loads(lead.qualificacao) == {"mensagem_whatsapp": sem_whats} and lead.atualizado_em == antes
        # o que já saiu (toque feito, mensagem enviada, histórico), o toque cancelado e a frase no meio de uma linha ficam
        assert feito.mensagem == whats and cancelado.mensagem == whats and enviada.corpo == whats
        assert nota.descricao == whats and no_meio.corpo == f"Oi! {FRASE} Abraço."
        assert banco.tirar_frase_de_saida(db) == 0  # pode rodar de novo: nada mais muda
        db.rollback()  # nada fica para os outros testes


def test_texto_antigo_enviado_de_novo_sai_sem_a_frase(cliente, monkeypatch):
    """Toque feito enviado de novo (Minha fila), cópia do e-mail corrigido, modelo que uma marca salvou: o texto
    guardado antes ainda pode ter a frase, e ela sai na hora de enviar (marca.aplicar)."""
    from app.integracoes import whatsapp_leads

    assert marca.aplicar(f"Olá! Faz sentido conversarmos?\n\n{FRASE}", None) == "Olá! Faz sentido conversarmos?"
    assert marca.aplicar(f"Prezados,\n\nPodemos conversar?\n\n{FORMAL}\n\nAtenciosamente,\nAna", None) == \
        "Prezados,\n\nPodemos conversar?\n\nAtenciosamente,\nAna"
    assert marca.aplicar(f"Olá!\r\n\r\nPodemos conversar?\r\n\r\n{FRASE}", None) == "Olá!\r\n\r\nPodemos conversar?"
    assert marca.aplicar(f"Oi! {FRASE} Abraço.", None) == f"Oi! {FRASE} Abraço."  # no meio de uma linha, fica
    assert marca.aplicar(FRASE, None) == FRASE  # a mensagem não fica vazia
    # no meio do texto, fica a maior das duas separações: o texto de depois não gruda no de antes
    assert marca.aplicar(f"Podemos conversar?\n\n{FRASE}\nAbraço, Ana", None) == "Podemos conversar?\n\nAbraço, Ana"
    assert marca.aplicar(f"Podemos conversar?\r\n\r\n{FRASE}\r\nAbraço", None) == "Podemos conversar?\r\n\r\nAbraço"
    assert marca.aplicar(f"Podemos conversar?\n{FRASE}\n\nAbraço", None) == "Podemos conversar?\n\nAbraço"
    assert marca.aplicar(f"Olá!\n\n{FRASE}\n\n{FORMAL}\n\nAbraço", None) == "Olá!\n\nAbraço"  # as duas
    assert marca.aplicar(f"{FRASE}\n\nOlá! Podemos conversar?", None) == "Olá! Podemos conversar?"  # no começo
    enviados = []
    monkeypatch.setattr(whatsapp_leads, "configurado", lambda: True)
    monkeypatch.setattr(whatsapp_leads, "enviar", lambda telefone, nome, texto, *a, **k: enviados.append(texto) or 915121501)
    monkeypatch.setattr(whatsapp_leads, "status", lambda usar_cache=True: {"disponivel": True, "conectado": True})
    with sessao() as db:
        for chave in ("limite_diario_whatsapp", "limite_hora_whatsapp", "limite_frios_whatsapp", "pausa_frios_sair"):
            gravar_config(db, chave, "0")  # o banco dos testes guarda os envios dos outros testes de hoje
        lead = _lead(db, "Frase Saida Reenvio Ltda", whatsapp="(81) 98765-1515")
        tarefa = Tarefa(tipo="prospeccao", lead_id=lead.id, canal="whatsapp", data=date.today(), angulo="apresentacao",
                        mensagem=f"Olá, Ana! Faz sentido conversarmos?\n\n{FRASE}")
        db.add(tarefa)
        db.flush()
        msg = sdr.enviar_whatsapp_conectado(db, tarefa.mensagem, _admin(db), lead=lead, tarefa=tarefa)
        assert enviados == ["Olá, Ana! Faz sentido conversarmos?"] and msg.corpo == enviados[0]
        db.rollback()  # os limites voltam como estavam


def test_regras_do_corte_da_frase():
    """banco.sem_frase_de_saida: linha = o que fica entre dois \\n; os brancos em volta da frase contam como espaço;
    rodar de novo não muda nada; e é rápido mesmo num texto enorme (achados da revisão de 15/12/2026)."""
    tirar = banco.sem_frase_de_saida
    assert tirar(f"A?\n\n{FRASE}\n{FORMAL}\n\nB") == "A?\n\nB"  # frases seguidas: não sobra quebra de linha
    assert tirar(f"A?\r\n\r\n{FRASE}\r\n{FORMAL}\r\nB") == "A?\r\n\r\nB"  # texto em \r\n não ganha \n solto
    assert tirar(f"A?\n\n\xa0{FRASE}\xa0\n\nB") == "A?\n\nB"  # espaço sem quebra em volta conta como espaço
    for texto in (f"\xa0{FRASE}\nA\n{FRASE}", f"{FRASE}\nA\n{FRASE}\xa0", f"A\n{FRASE}\nB\n{FRASE}\r"):
        assert tirar(texto) in ("A", "A\nB") and tirar(tirar(texto)) == tirar(texto), repr(texto)
    for enorme in ("A" + "\n" * 20000 + "B\n" + FRASE, FRASE + "\n" * 20000 + "B",
                   "A" + "\n" * 20000 + "B " + FRASE + " C", "A" + " \n" * 10000 + "B\n" + FRASE):
        inicio = time.perf_counter()
        tirar(enorme)
        assert time.perf_counter() - inicio < 2  # antes da revisão: 40 s, com o processo inteiro parado


def test_tela_do_modelo_nao_pede_mais_a_frase(cliente):
    pagina = cliente.get("/templates/0").text
    assert "Boas práticas" in pagina and "sem frase de saída" in pagina and "saída educada" not in pagina


def test_as_outras_frases_de_saida_continuam(cliente):
    """Só a frase da prospecção saiu: o SAIR da Renovação e das Empresas novas, o descadastro do e-mail e o rodapé do
    modelo aprovado na Meta (botão "Parar avisos") continuam, também depois de marca.aplicar."""
    from app import empresas_novas, renovacao, whatsapp_oficial
    from app.integracoes import email_smtp

    aviso = renovacao.MENSAGENS_PADRAO["renov_aviso"]["whatsapp"]
    boas_vindas = empresas_novas.MENSAGENS_PADRAO["venda_boas_vindas"]["whatsapp"]
    assert renovacao.FRASE_DO_SAIR in aviso and renovacao.FRASE_DO_SAIR in marca.aplicar(aviso, None)
    assert "é só responder SAIR" in boas_vindas and "é só responder SAIR" in marca.aplicar(boas_vindas, None)
    assert "SAIR" in email_smtp.rodape(None)
    assert whatsapp_oficial.RODAPE_RENOVACAO == "Para não receber estes avisos, toque em Parar avisos."


def test_ajuste_que_falhou_tenta_de_novo_na_rotina_de_hora(cliente, monkeypatch):
    """Na nuvem, a preparação do banco só roda na publicação que muda a versão do banco. Se o ajuste falhar lá
    (tirar_frase_de_saida_uma_vez só registra o erro, para o site subir), a rotina de hora tenta de novo; com erro, ele
    conta para o aviso "Erro repetido na rotina de hora em hora"; depois de feito, a rotina só lê a configuração."""
    from app import (ars, assertiva, feriados, leads_servico, renovacao, reservas, rotinas, vagas, vagas_email,
                     vendas_servico, whatsapp_oficial)

    def falha(db):
        raise RuntimeError("a conexão caiu")

    monkeypatch.setattr(banco, "tirar_frase_de_saida", falha)
    with sessao() as db:
        gravar_config(db, "frase_de_saida_retirada", "")  # o ajuste da publicação não terminou
    banco.tirar_frase_de_saida_uma_vez()  # o erro vai só para o registro: a preparação do banco segue
    with sessao() as db:
        assert ler_config(db, "frase_de_saida_retirada") == ""
    for modulo, funcao in ((vendas_servico, "processar_vencimentos"), (renovacao, "encerrar_toques"),
                           (renovacao, "limpar_artes"), (campanhas, "finalizar_cadencias"),
                           (whatsapp_oficial, "atualizar_modelos_pendentes"), (reservas, "preencher_reservas_antigas"),
                           (reservas, "liberar_vencidas"), (ars, "preencher_novos"),
                           (leads_servico, "apagar_conversas_antigas"), (feriados, "remarcar"), (vagas, "replanejar"),
                           (vagas_email, "replanejar"), (assertiva, "apagar_antigas")):
        monkeypatch.setattr(modulo, funcao, lambda *a, **k: 0)  # as outras partes da rotina ficam de fora do teste
    with pytest.raises(RuntimeError, match="frase de saída dos textos guardados: RuntimeError: a conexão caiu"):
        rotinas._rotina_hora()
    chamadas = []
    monkeypatch.setattr(banco, "tirar_frase_de_saida", lambda db: chamadas.append(db) or 0)
    rotinas._rotina_hora()
    with sessao() as db:
        assert ler_config(db, "frase_de_saida_retirada") == "1" and len(chamadas) == 1
    rotinas._rotina_hora()
    assert len(chamadas) == 1 and banco.tirar_frase_de_saida_se_faltar() is None
