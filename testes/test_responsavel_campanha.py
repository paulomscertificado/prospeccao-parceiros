"""Campanha de uma pessoa com empresas que estavam com outro vendedor: quem criou a campanha assina e envia."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app import campanhas, config, empresas_novas, mensagens, renovacao, sdr
from app.banco import agora, sessao
from app.modelos import Cadencia, Campanha, Certificado, Lead, Tarefa, Usuario
from app.seguranca import resumir_senha


def _usuario(db, nome, email):
    u = db.execute(select(Usuario).where(Usuario.email == email)).scalars().first()
    if not u:
        u = Usuario(nome=nome, email=email, perfil="vendedor", senha_hash=resumir_senha("senhaTeste123"))
        db.add(u)
        db.flush()
    return u


def test_aviso_e_troca_de_assinatura(cliente):
    from conftest import csrf_de

    with sessao() as db:
        paulo = _usuario(db, "Paulo Marinho", "paulo@teste.com.br")
        jefferson = _usuario(db, "Jefferson Lima", "jefferson@teste.com.br")
        camp = Campanha(nome="Campanha Paulo 1", categorias="contabil", cidade="Recife", estado="PE", quantidade=2,
                        canais="whatsapp,email", status="aguardando_aprovacao", usuario_id=paulo.id)
        livre = Lead(empresa="Rhc Servicos", vendedor_id=jefferson.id)
        conversou = Lead(empresa="Genesis Assessoria", vendedor_id=jefferson.id, contatado_em=agora())
        db.add_all([camp, livre, conversou])
        db.flush()
        email = ("Na prática, é uma receita extra.\n\nJefferson\nMS Certificação Digital · mscertificados.com.br")
        zap = "Olá! Sou Jefferson, da MS Certificação Digital, e estamos ampliando a rede."
        for lead in (livre, conversou):
            db.add(Tarefa(lead_id=lead.id, campanha_id=camp.id, canal="whatsapp", data=date.today(), status="rascunho",
                          mensagem=zap, mensagem_whatsapp=zap, mensagem_email=email, usuario_id=jefferson.id))
        db.commit()
        cid, livre_id, conversou_id, paulo_id = camp.id, livre.id, conversou.id, paulo.id

    pagina = cliente.get(f"/campanhas/{cid}").text
    assert "2 empresas desta campanha" in pagina and "Jefferson Lima" in pagina

    cliente.post(f"/campanhas/{cid}/assumir-empresas", data={"csrf": csrf_de(pagina)})
    with sessao() as db:
        assert db.get(Lead, livre_id).vendedor_id == paulo_id
        assert db.get(Lead, conversou_id).vendedor_id != paulo_id  # já conversou com o Jefferson: fica com ele
        t = db.execute(select(Tarefa).where(Tarefa.lead_id == livre_id)).scalars().first()
        assert "\n\nPaulo\nMS Certificação Digital" in t.mensagem_email and "Jefferson" not in t.mensagem_email
        assert t.mensagem.startswith("Olá! Sou Paulo, da MS") and t.usuario_id == paulo_id
        t2 = db.execute(select(Tarefa).where(Tarefa.lead_id == conversou_id)).scalars().first()
        assert "Jefferson" in t2.mensagem_email


def test_trocar_assinatura_nao_mexe_no_resto_do_texto():
    texto = "Falei com o Jefferson ontem.\n\nJefferson\nMS Certificação Digital · mscertificados.com.br"
    novo = campanhas._trocar_assinatura(texto, "Jefferson", "Paulo")
    assert novo.startswith("Falei com o Jefferson ontem.") and novo.endswith("Paulo\nMS Certificação Digital · mscertificados.com.br")


DA_AGENDA = "Prospecção de escritórios (10 dias)"  # a cadência com ligação, LinkedIn e os modelos da tela Templates


def _textos_do_sistema(db, tipo: str, quem: Usuario) -> dict:
    """{toque: textos} de cada jeito de campanha, assinados por `quem`: um tom da IA SDR (com e sem a pergunta final, e
    com cada toque que pode começar a cadência), as Empresas novas, os avisos da Renovação (também o que começa tarde) ou
    a cadência da Agenda, com o roteiro da ligação."""
    lead = Lead(empresa="Contábil Assinatura", cidade="Recife", estado="PE", responsavel="Carla Souza")
    db.add(lead)
    db.flush()
    if tipo == "empresas_novas":
        return empresas_novas.textos_do_lead(db, lead, quem)
    if tipo == DA_AGENDA:
        cadencia = db.execute(select(Cadencia).where(Cadencia.nome == tipo)).scalar_one()
        return {p.acao: dict.fromkeys(("whatsapp", "email"), mensagens.montar(db, p.template, lead, quem)[1])
                for p in cadencia.passos}
    if tipo == "renovacao":
        cert = Certificado(cliente_nome="CLIENTE ASSINATURA", tipo="e-CPF A1", data_vencimento=date.today() + timedelta(days=9))
        contato = renovacao.Contato("c", [cert])
        return {(primeiro, a): t for primeiro in ("", *renovacao.mensagens(db))
                for a, t in renovacao.textos_do_contato(db, contato, quem, primeiro=primeiro).items()}
    return {(primeiro, bool(cta), a): t for primeiro in ("apresentacao", "pergunta", "convite", "dica")
            for cta in ("", "Posso te mostrar como funciona?")
            for a, t in sdr.mensagens_por_regras(db, lead, quem, cta, tipo, primeiro).items()}


@pytest.mark.parametrize("linha", ("\n", "\r\n"), ids=("do-sistema", "salvo-numa-tela"))
@pytest.mark.parametrize("tipo", [*config.TONS, "empresas_novas", "renovacao", DA_AGENDA])
def test_a_troca_alcanca_todos_os_textos_do_sistema(cliente, tipo, linha):
    """Quem assume a campanha assina tudo o que falta sair: nenhum toque fica com o nome de quem saiu. O texto salvo numa
    tela (o modelo em Templates, a mensagem editada) vem do navegador com outra quebra de linha."""
    with sessao() as db:
        quem = Usuario(nome="Zuleica Assina", email="zuleica.assina@teste.com.br", perfil="vendedor")
        textos = _textos_do_sistema(db, tipo, quem)
        db.rollback()
    com_o_nome = [(toque, campo) for toque, t in textos.items() for campo in ("whatsapp", "email") if "Zuleica" in t[campo]]
    assert com_o_nome
    for toque, campo in com_o_nome:
        antes = textos[toque][campo].replace("\n", linha)
        novo = campanhas._trocar_assinatura(antes, "Zuleica", "Beltrana")
        assert "Zuleica" not in novo, (toque, campo, novo)
        assert novo == antes.replace("Zuleica", "Beltrana")
