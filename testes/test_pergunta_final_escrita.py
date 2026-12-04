"""Pergunta final escrita à mão (Nova campanha > "Do seu jeito: Escrever a minha"). Pedido da Maria em 04/12/2026: "o
botão me parece que não está funcionando, pois fizeram um teste e não salvaram a mensagem que colocaram para usar na
campanha que foi criada", e "aumente o tamanho da área de texto para caber mais texto".

A pergunta era gravada, mas nas cadências que não começam pela apresentação ela ia para o 2º toque ("Pergunta
primeiro") ou não aparecia em toque nenhum ("Convite por e-mail"), e a página da campanha não mostrava qual pergunta
ficou gravada. Agora ela fecha o 1º toque de qualquer cadência, a página mostra a pergunta e a caixa é grande, com
contador, até 500 caracteres."""

import html as html_lib
from datetime import date

import pytest
from sqlalchemy import Column, Text, select
from sqlalchemy.types import VARCHAR

from app import banco, cadencias, campanhas, config, ia, pesquisa, sdr, util
from app.banco import sessao
from app.base_receita import EmpresaReceita
from app.leads_servico import criar_lead
from app.modelos import Campanha, Lead, Tarefa, Usuario
from app.rotas.sdr import _cadencias_da_ia
from conftest import csrf_de

PERGUNTA = "Vocês atendem empresas que estão abrindo agora?"
# mais de 200 caracteres (o limite antigo), como uma pergunta mais explicada
LONGA = ("Vocês atendem empresas que estão abrindo agora, aqui em Camaragibe e na região? Pergunto porque muitas delas "
         "precisam do certificado digital logo na abertura, para emitir a primeira nota, e a gente quer facilitar isso "
         "para os clientes de vocês. Faz sentido conversarmos?")


@pytest.fixture(autouse=True)
def sem_internet(monkeypatch):
    """A pesquisa nunca sai para a internet nos testes."""
    monkeypatch.setattr(pesquisa, "descobrir_site", lambda *a, **k: "")
    monkeypatch.setattr(pesquisa, "ler_site", lambda *a, **k: {})
    monkeypatch.setattr(pesquisa, "dados_do_cnpj", lambda *a, **k: {})
    monkeypatch.setattr(pesquisa, "dados_do_site", lambda *a, **k: {})


def _admin(db) -> Usuario:
    return db.execute(select(Usuario).where(Usuario.email == "admin@teste.com.br")).scalars().one()


def _lead(db, nome: str) -> Lead:
    lead, _ = criar_lead(db, {"empresa": nome, "cidade": "Recife", "estado": "PE", "responsavel": "Ana Souza",
                              "whatsapp": "81987651111", "email": f"ana@{util.chave_texto(nome).replace(' ', '')}.com.br"},
                         _admin(db), checar_duplicado=False)
    db.flush()
    return lead


def test_caixa_grande_com_contador_e_as_regras_na_tela(cliente):
    pagina = cliente.get("/campanhas/nova").text
    assert len(LONGA) > 200 and len(LONGA) <= config.CTA_MAXIMO == 500
    assert f'<textarea name="cta_livre" id="cta-livre" rows="4" maxlength="{config.CTA_MAXIMO}"' in pagina
    assert 'id="cta-conta"' in pagina and 'name="cta_livre" maxlength="200"' not in pagina  # o campo de uma linha saiu
    # as regras de sdr.texto_seguro vão para a tela, que avisa antes de enviar (sem perder o que foi preenchido)
    assert "const REGRAS_CTA = {" in pagina and "excelente oportunidade" in pagina and "bdesconto" in pagina
    assert "Usar a pergunta que você escreveu?" in pagina  # escreveu e marcou outra opção: a tela pergunta qual vale


def test_pergunta_longa_e_gravada_fecha_o_primeiro_contato_e_aparece_na_campanha(cliente, monkeypatch):
    monkeypatch.setattr(campanhas, "gerar_em_segundo_plano", campanhas.gerar)  # monta na hora no teste
    with sessao() as db:
        for i in range(2):
            db.add(EmpresaReceita(cnpj=f"7420000{i}000100", cnpj_basico=f"7420000{i}", razao_social=f"CONTABIL PERGUNTA {i} LTDA",
                                  cnae="6920601", categoria="contabil", uf="PE", municipio="CAMARAGIBE",
                                  municipio_chave=util.chave_texto("Camaragibe"), telefone=f"8198764000{i}",
                                  email=f"contato@pergunta{i}-escrita.com.br"))
        cadencia_id = campanhas.cadencia_sdr(db).id
    pagina = cliente.get("/campanhas/nova").text
    r = cliente.post("/campanhas/nova", data={
        "csrf": csrf_de(pagina), "nome": "Pergunta escrita", "base": "receita", "cidade": "Camaragibe", "estado": "PE",
        "quantidade": "5", "categorias": ["contabil"], "canais": ["whatsapp", "email"], "tom": "consultivo",
        "cadencia_id": str(cadencia_id), "cta": "__minha__", "cta_livre": LONGA, "envio_html": "texto",
        "inicio": date.today().isoformat(), "objetivo": "Encontrar parceiros"}, follow_redirects=False)
    cid = int(r.headers["location"].rsplit("/", 1)[1])
    try:
        with sessao() as db:
            camp = db.get(Campanha, cid)
            assert camp.status == "aguardando_aprovacao", camp.erro
            assert camp.cta == LONGA  # inteira: antes parava em 200 caracteres
            tarefas = db.execute(select(Tarefa).where(Tarefa.campanha_id == cid)).scalars().all()
            primeiros = [t for t in tarefas if t.angulo == "apresentacao"]
            assert primeiros and {t.canal for t in primeiros} == {"whatsapp", "email"}
            assert all(LONGA in t.mensagem for t in primeiros)
            assert not [t for t in tarefas if t.angulo != "apresentacao" and LONGA in (t.mensagem or "")]
        # a página da campanha mostra a pergunta gravada
        assert f"Pergunta final do 1º contato: <b>“{LONGA}”</b>" in html_lib.unescape(cliente.get(f"/campanhas/{cid}").text)
    finally:
        with sessao() as db:
            db.get(Campanha, cid).status = "cancelada"  # sai do caminho dos outros testes


def test_a_pergunta_fecha_o_primeiro_toque_de_qualquer_cadencia(cliente):
    with sessao() as db:
        admin = _admin(db)
        lead = _lead(db, "Pergunta Cadencias Contabil")
        vistas = set()
        for cad in _cadencias_da_ia(db):
            primeiro = cadencias.angulo_do_primeiro_toque(cad)
            vistas.add(primeiro)
            camp = Campanha(nome=f"Pergunta {cad.nome}", usuario_id=admin.id, cta=PERGUNTA, canais="whatsapp,email",
                            status="gerando", cadencia_id=cad.id)
            db.add(camp)
            db.flush()
            msgs = sdr.mensagens_por_regras(db, lead, admin, PERGUNTA, "consultivo", primeiro)
            cadencias.aplicar(db, cad, [lead], admin, date.today(), camp.id, {lead.id: msgs}, ["whatsapp", "email"],
                              "rascunho", PERGUNTA, "consultivo", permitir_em_andamento=True)
            db.flush()
            tarefas = db.execute(select(Tarefa).where(Tarefa.campanha_id == camp.id)).scalars().all()
            no_primeiro = [t for t in tarefas if t.passo_id == cad.passos[0].id]
            assert no_primeiro and all(PERGUNTA in t.mensagem for t in no_primeiro), cad.nome
            # só no 1º toque: a apresentação que vem depois (Pergunta primeiro) não repete a pergunta
            assert not [t for t in tarefas if t.passo_id != cad.passos[0].id and PERGUNTA in (t.mensagem or "")], cad.nome
            assert all(sdr.texto_seguro(t.mensagem) and "{" not in t.mensagem for t in tarefas), cad.nome
        assert {"apresentacao", "pergunta", "convite"} <= vistas  # as cadências que antes perdiam a pergunta
        db.rollback()


def test_pergunta_rapida_e_convite_com_a_pergunta_em_todos_os_tons(cliente):
    with sessao() as db:
        admin = _admin(db)
        lead = _lead(db, "Pergunta Tons Contabil")
        for tom in config.TONS:
            sem = sdr.mensagens_por_regras(db, lead, admin, "", tom)
            for primeiro in ("pergunta", "convite"):
                msgs = sdr.mensagens_por_regras(db, lead, admin, PERGUNTA, tom, primeiro)
                m = msgs[primeiro]
                for canal in ("whatsapp", "email"):
                    assert PERGUNTA in m[canal] and sdr.texto_seguro(m[canal]) and "{" not in m[canal], (tom, primeiro)
                assert "MS Certificação Digital" in m["whatsapp"] and ("não envio mais" in m["whatsapp"]
                                                                    or "não enviaremos" in m["whatsapp"]), (tom, primeiro)
                assert m["email"].startswith(m["whatsapp"]) and m["assunto"], (tom, primeiro)
                # a apresentação e os outros toques ficam como sem pergunta escolhida
                assert PERGUNTA not in msgs["apresentacao"]["whatsapp"], (tom, primeiro)
                assert msgs["encerramento"] == sem["encerramento"], (tom, primeiro)
        # no convite, a pergunta vem antes do "Se quiser conversar"
        convite = sdr.mensagens_por_regras(db, lead, admin, PERGUNTA, "consultivo", "convite")["convite"]["whatsapp"]
        assert convite.index(PERGUNTA) < convite.index("Se quiser conversar")
        # sem pergunta escolhida, o 1º toque fica como sempre foi
        assert sdr.mensagens_por_regras(db, lead, admin, "", "consultivo", "pergunta")["pergunta"] == \
            sdr.mensagens_por_regras(db, lead, admin)["pergunta"]
        # "Variar": a pergunta desta empresa fecha o 1º toque
        variada = sdr.cta_do_lead(config.CTA_VARIAR, lead)
        assert variada in sdr.mensagens_por_regras(db, lead, admin, config.CTA_VARIAR, "direto", "pergunta")["pergunta"]["whatsapp"]
        db.rollback()


def test_ia_que_muda_a_pergunta_escolhida_volta_para_a_versao_das_regras(cliente, monkeypatch):
    pedidos = []
    texto_ia = "Olá! Vi o trabalho de vocês com empresas da região. Faz sentido conversarmos?"
    resposta = {a: {"whatsapp": texto_ia, "assunto": "Assunto", "email": texto_ia} for a in config.ANGULOS}
    resposta["fatos_usados"] = []
    monkeypatch.setattr(ia, "disponivel", lambda: True)
    monkeypatch.setattr(ia, "perguntar", lambda db, pedido, *a, **k: pedidos.append(pedido) or resposta)
    with sessao() as db:
        admin = _admin(db)
        lead = _lead(db, "Pergunta IA Contabil")
        msgs = sdr.gerar_mensagens(db, lead, admin, PERGUNTA)
        assert f'palavra por palavra: "{PERGUNTA}"' in pedidos[-1]  # a IA recebe a pergunta como está
        assert PERGUNTA in msgs["apresentacao"]["whatsapp"] and msgs["apresentacao"]["fonte"] != "ia"
        assert msgs["praticidade"]["fonte"] == "ia"  # nos outros toques fica o texto da IA
        # a IA usou a pergunta escolhida: fica o texto dela
        com = f"Olá! Vi o trabalho de vocês com empresas da região.\n\n{PERGUNTA}"
        resposta["apresentacao"] = {"whatsapp": com, "assunto": "Assunto", "email": com}
        assert sdr.gerar_mensagens(db, lead, admin, PERGUNTA)["apresentacao"]["fonte"] == "ia"
        # cadência que começa pela pergunta rápida: a IA escolhe a pergunta dela e o 1º toque termina na escolhida
        msgs = sdr.gerar_mensagens(db, lead, admin, PERGUNTA, primeiro="pergunta")
        assert "CTA preferido: escolha o mais natural." in pedidos[-1]
        assert PERGUNTA in msgs["pergunta"]["whatsapp"]
        db.rollback()


def test_coluna_de_texto_que_cresceu_cresce_no_banco():
    coluna = Campanha.__table__.c.cta
    assert coluna.type.length == config.CTA_MAXIMO
    assert banco.maior_no_codigo(coluna, {"type": VARCHAR(200)})  # o PostgreSQL de antes: aumenta
    assert not banco.maior_no_codigo(coluna, {"type": VARCHAR(500)}) and not banco.maior_no_codigo(coluna, {"type": VARCHAR(800)})
    assert not banco.maior_no_codigo(coluna, {"type": Text()}) and not banco.maior_no_codigo(Column("x", Text()), {"type": VARCHAR(200)})
    # o tamanho entra na versão do esquema: a nuvem prepara o banco de novo na publicação
    antes = banco._versao_do_esquema()
    coluna.type.length = 200
    try:
        assert banco._versao_do_esquema() != antes
    finally:
        coluna.type.length = config.CTA_MAXIMO
    assert banco._versao_do_esquema() == antes
