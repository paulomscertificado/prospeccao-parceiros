"""Dashboard > Quem precisa de mim hoje > Leads esfriando: "Ver conversa" e "Excluir" ao lado do "Abrir e agendar"
(pedido da Maria em 01/12/2026). "Ver conversa" abre a tela em que o cliente conversou, como nas Oportunidades: a API
Oficial para quem falou pelo número oficial (API da Meta), senão a tela Conversas. "Excluir" = marcar o lead como
Perdido, com o motivo (escolha da Maria): o lead sai da lista e nada é apagado; só quem pode editar o lead; fica no
registro de atividades sem o nome nem o contato (LGPD); o motivo "Opt-out" registra o opt-out."""

from datetime import date, timedelta
from urllib.parse import quote

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import hoje
from app.banco import agora, sessao
from app.main import app
from app.modelos import Historico, Lead, LogAuditoria, Mensagem, Tarefa, Usuario
from app.seguranca import resumir_senha
from conftest import csrf_de

ANTIGO = 3000  # dias sem movimento: os leads do teste ficam no alto da lista (ela mostra os 8 mais parados)
SENHA = "senhaEsfriando123"
EMAIL_VENDEDOR = "vendedor.esfriando@teste.com.br"


def _admin(db) -> Usuario:
    return db.execute(select(Usuario).where(Usuario.email == "admin@teste.com.br")).scalars().one()


def _lead_esfriando(db, empresa: str, vendedor_id: int, **campos) -> Lead:
    """Lead em conversa, sem movimento há muito tempo e sem nada agendado: entra nos Leads esfriando."""
    lead = Lead(empresa=empresa, status=campos.pop("status", "Respondeu"), vendedor_id=vendedor_id,
                criado_em=agora() - timedelta(days=ANTIGO), **campos)
    db.add(lead)
    db.flush()
    return lead


def _whatsapp_que_saiu(lead: Lead, conexao: str) -> Mensagem:
    # antiga, para não contar nos envios de hoje do número nos outros testes
    return Mensagem(lead_id=lead.id, canal="whatsapp", direcao="saida", status="enviada", corpo="Olá!", conexao=conexao,
                    criado_em=agora() - timedelta(days=ANTIGO))


def _trecho_esfriando(pagina: str) -> str:
    return pagina[pagina.index("Leads esfriando"):pagina.index('action="/campanhas/nova"')]


def _linha(trecho: str, empresa: str) -> str:
    return next(parte for parte in trecho.split('<div class="linha-hoje">') if empresa in parte)


def _tirar_da_lista(*ids: int) -> None:
    """Não deixa os leads do teste na lista dos outros testes (nem toques pendentes deles)."""
    with sessao() as db:
        for lead in db.execute(select(Lead).where(Lead.id.in_(ids))).scalars():
            lead.status = "Perdido"
        for t in db.execute(select(Tarefa).where(Tarefa.lead_id.in_(ids), Tarefa.status == "pendente")).scalars():
            t.status = "cancelada"


def _entrar_como_vendedor() -> tuple[TestClient, int]:
    with sessao() as db:
        u = db.execute(select(Usuario).where(Usuario.email == EMAIL_VENDEDOR)).scalars().first()
        if not u:
            u = Usuario(nome="Vendedor Esfriando", email=EMAIL_VENDEDOR, perfil="vendedor",
                        senha_hash=resumir_senha(SENHA))
            db.add(u)
            db.flush()
        uid = u.id
    c = TestClient(app)
    c.post("/login", data={"csrf": csrf_de(c.get("/login").text), "email": EMAIL_VENDEDOR, "senha": SENHA})
    return c, uid


def test_ver_conversa_abre_a_tela_em_que_o_cliente_conversou(cliente):
    with sessao() as db:
        admin = _admin(db)
        oficial = _lead_esfriando(db, "Esfriando Oficial Ltda", admin.id, whatsapp="(81) 98866-2001")
        qr = _lead_esfriando(db, "Esfriando QR Ltda", admin.id, whatsapp="(81) 98866-2002")
        sem_whats = _lead_esfriando(db, "Esfriando Sem WhatsApp Ltda", admin.id, email="contato@esfriando.com.br")
        db.add_all([_whatsapp_que_saiu(oficial, "oficial:1"), _whatsapp_que_saiu(qr, "principal")])
        ids = (oficial.id, qr.id, sem_whats.id)
        tel_oficial, tel_qr = oficial.whatsapp, qr.whatsapp
    try:
        trecho = _trecho_esfriando(cliente.get("/").text)
        # pelo número oficial: tela API Oficial (igual ao "Ver conversa" das Oportunidades)
        linha = _linha(trecho, "Esfriando Oficial Ltda")
        assert f'href="/oficial?telefone={quote(tel_oficial)}"' in linha and "Ver conversa" in linha
        assert "/conversas?telefone=" not in linha
        # pelos números QR: tela Conversas
        linha = _linha(trecho, "Esfriando QR Ltda")
        assert f'href="/conversas?telefone={quote(tel_qr)}"' in linha and "/oficial?telefone=" not in linha
        # sem WhatsApp não há conversa para abrir: ficam o "Abrir e agendar" e o "Excluir"
        linha = _linha(trecho, "Esfriando Sem WhatsApp Ltda")
        assert "Ver conversa" not in linha and "Abrir e agendar" in linha and f'data-excluir-lead="{ids[2]}"' in linha
    finally:
        _tirar_da_lista(*ids)


def test_excluir_marca_como_perdido_com_o_motivo(cliente):
    with sessao() as db:
        admin = _admin(db)
        lead = _lead_esfriando(db, "Esfriando Excluir Ltda", admin.id, status="Interessado",
                               whatsapp="(81) 98866-2003")
        toque = Tarefa(tipo="prospeccao", lead_id=lead.id, usuario_id=admin.id, canal="whatsapp", status="pendente",
                       data=date.today() - timedelta(days=3), hora="10:00")
        db.add(toque)
        db.flush()
        lid, tid = lead.id, toque.id
    try:
        pagina = cliente.get("/").text
        trecho = _trecho_esfriando(pagina)
        assert f'data-excluir-lead="{lid}"' in _linha(trecho, "Esfriando Excluir Ltda")
        # a janelinha pede o motivo (obrigatório) antes de marcar como Perdido
        assert 'id="excluir-lead"' in trecho and 'name="motivo" id="excluir-lead-motivo" required' in trecho
        assert "Marcar como perdido" in trecho and "Nada é apagado" in trecho
        csrf = csrf_de(pagina)

        # sem motivo, ou com um que não é da lista: nada muda; e só volta para uma tela do próprio sistema
        r = cliente.post(f"/leads/{lid}/perdido", data={"csrf": csrf, "motivo": "", "voltar_para": "//exemplo.com"},
                         follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/"
        assert "Escolha o motivo da perda" in cliente.get("/").text
        r = cliente.post(f"/leads/{lid}/perdido", data={"csrf": csrf, "motivo": "Qualquer coisa"})
        assert "Escolha o motivo da perda" in r.text
        with sessao() as db:
            assert db.get(Lead, lid).status == "Interessado"
            assert db.get(Tarefa, tid).status == "pendente"

        r = cliente.post(f"/leads/{lid}/perdido", data={"csrf": csrf, "motivo": "Sem interesse", "voltar_para": "/#hoje"},
                         follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/#hoje"
        with sessao() as db:
            lead = db.get(Lead, lid)
            assert (lead.status, lead.motivo_perda, lead.opt_out) == ("Perdido", "Sem interesse", False)
            assert lead.empresa == "Esfriando Excluir Ltda" and lead.whatsapp  # nada foi apagado
            assert db.get(Tarefa, tid).status == "cancelada"  # os toques automáticos que faltavam param
            assert db.execute(select(Historico).where(
                Historico.lead_id == lid, Historico.descricao == "Status: Interessado → Perdido (Sem interesse)")).first()
            log = db.execute(select(LogAuditoria).where(LogAuditoria.acao == "marcou_perdido",
                                                        LogAuditoria.entidade_id == lid)).scalars().one()
            assert (log.entidade, log.modulo, log.usuario_nome) == ("lead", "Leads", "Maria Admin")
            assert "Sem interesse" in log.detalhes and "Perdido" in log.mudancas
            assert "Esfriando Excluir" not in log.detalhes + log.mudancas  # sem o nome do lead no registro (LGPD)
            assert lid not in {e["lead"].id for e in hoje.itens(db, _admin(db))["esfriando"]}
        pagina = cliente.get("/").text
        assert "Esfriando Excluir Ltda: marcado como Perdido (Sem interesse) e fora da lista" in pagina
        assert f'data-excluir-lead="{lid}"' not in pagina

        # de novo (ex.: outra aba aberta): avisa e não muda o motivo
        r = cliente.post(f"/leads/{lid}/perdido", data={"csrf": csrf, "motivo": "Sem fit"})
        assert "já estava como Perdido" in r.text
        with sessao() as db:
            assert db.get(Lead, lid).motivo_perda == "Sem interesse"
            assert len(db.execute(select(LogAuditoria.id).where(LogAuditoria.acao == "marcou_perdido",
                                                                LogAuditoria.entidade_id == lid)).all()) == 1
    finally:
        _tirar_da_lista(lid)


def test_excluir_com_o_motivo_opt_out_registra_o_opt_out(cliente):
    with sessao() as db:
        lid = _lead_esfriando(db, "Esfriando Opt Out Ltda", _admin(db).id, whatsapp="(81) 98866-2004").id
    try:
        cliente.post(f"/leads/{lid}/perdido", data={"csrf": csrf_de(cliente.get("/").text), "motivo": "Opt-out"})
        with sessao() as db:
            lead = db.get(Lead, lid)
            assert (lead.status, lead.motivo_perda, lead.opt_out) == ("Perdido", "Opt-out", True)
    finally:
        _tirar_da_lista(lid)


def test_excluir_so_para_quem_pode_editar_o_lead(cliente):
    c, vid = _entrar_como_vendedor()
    with sessao() as db:
        do_vendedor = _lead_esfriando(db, "Esfriando Do Vendedor Ltda", vid)
        # o vendedor atende (humano_id) um lead que é de outra pessoa: aparece na lista dele, mas ele não edita o lead
        de_outro = _lead_esfriando(db, "Esfriando De Outro Ltda", _admin(db).id, humano_id=vid)
        meu, outro = do_vendedor.id, de_outro.id
    try:
        pagina = c.get("/").text
        trecho = _trecho_esfriando(pagina)
        assert f'data-excluir-lead="{meu}"' in _linha(trecho, "Esfriando Do Vendedor Ltda")
        assert "data-excluir-lead" not in _linha(trecho, "Esfriando De Outro Ltda")
        csrf = csrf_de(pagina)
        r = c.post(f"/leads/{outro}/perdido", data={"csrf": csrf, "motivo": "Sem interesse"}, follow_redirects=False)
        assert r.status_code == 404  # a rota confere de novo: igual a "não existe", para não revelar dados
        r = c.post(f"/leads/{meu}/perdido", data={"csrf": csrf, "motivo": "Sem resposta"}, follow_redirects=False)
        assert r.status_code == 303
        with sessao() as db:
            assert db.get(Lead, outro).status == "Respondeu"
            assert (db.get(Lead, meu).status, db.get(Lead, meu).motivo_perda) == ("Perdido", "Sem resposta")
            assert not db.execute(select(LogAuditoria.id).where(LogAuditoria.acao == "marcou_perdido",
                                                                LogAuditoria.entidade_id == outro)).first()
    finally:
        _tirar_da_lista(meu, outro)
