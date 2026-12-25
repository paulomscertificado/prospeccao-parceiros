"""Dois textos que saem para o lead e que cobravam ou prometiam o que ele não pediu (25/12/2026): a resposta a "agora não" dizia que
alguém do comercial ia falar com ele, e o modelo do 4º dia perguntava se ele tinha visto a mensagem."""

import pytest
from sqlalchemy import delete, select

from app import banco, modelos, sdr
from app.banco import sessao
from app.modelos import Lead, Template


@pytest.mark.parametrize("texto", ["Agora não", "Agora não, obrigado", "No momento não", "Por enquanto não", "Estou sem tempo", "Não é o momento"])
@pytest.mark.parametrize("classe", ["OBJEÇÃO", "RESPOSTA INDEFINIDA"])
def test_quem_diz_agora_nao_nao_ouve_que_alguem_vai_ligar(cliente, texto, classe):
    with sessao() as db:
        resposta = sdr.resposta_sugerida(db, Lead(empresa="Exemplo"), {"classe": classe}, texto_dele=texto)
    assert resposta.startswith("Sem problema") and "time comercial" not in resposta and sdr.texto_seguro(resposta)


@pytest.mark.parametrize("texto", ["Você é um chatbot?", "Mas já tem contrato até junho", "Agora sim", "Vou sair agora, me liga amanhã"])
def test_nos_outros_casos_uma_pessoa_continua_chamando(cliente, texto):
    with sessao() as db:
        assert "time comercial" in sdr.resposta_sugerida(db, Lead(empresa="Exemplo"), {"classe": "RESPOSTA INDEFINIDA"}, texto_dele=texto)


def test_o_modelo_do_quarto_dia_troca_uma_vez_e_o_de_quem_escreveu_o_seu_fica(cliente):
    novo = next(corpo for nome, _, _, corpo in modelos.TEMPLATES_PADRAO if nome == "Follow-up – WhatsApp")
    assert sdr.texto_seguro(novo) and novo.endswith("?") and novo.count("?") == 1 and "minha mensagem" not in novo
    with sessao() as db:
        db.add_all([Template(nome="Quarto dia teste", corpo=modelos.FOLLOWUP_ANTIGO),
                    Template(nome="Quarto dia teste meu", corpo=modelos.FOLLOWUP_ANTIGO + " Abraço!")])
    with sessao() as db:
        modelos.dados_iniciais(db)
    with sessao() as db:
        corpos = dict(db.execute(select(Template.nome, Template.corpo).where(Template.nome.like("Quarto dia teste%"))).all())
        assert corpos == {"Quarto dia teste": novo, "Quarto dia teste meu": modelos.FOLLOWUP_ANTIGO + " Abraço!"}
        assert modelos.trocar_o_followup_antigo(db) == 0
        db.execute(delete(Template).where(Template.nome.like("Quarto dia teste%")))
    assert "dados:followup-sem-cobranca" in banco.AJUSTES_DE_DADOS
