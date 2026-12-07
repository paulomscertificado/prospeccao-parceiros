"""Conversas: o histórico de um número removido do sistema (WhatsApp > Remover o número) abre só para ler (pedido da
Maria em 07/12/2026: o "Ver conversa" dos Leads esfriando abria em branco, porque a conversa tinha sido pelo número de
uma pessoa que depois foi removido; as mensagens continuavam guardadas, mas a tela só abria os números que existem).
Veem o histórico o dono do número e o administrador, só na marca deles; por ele nada sai. Dados inventados."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app import config, conexoes
from app.banco import sessao
from app.main import app
from app.modelos import AnexoWhatsApp, ComandoWhatsApp, ConexaoWhatsApp, MensagemWhatsApp, Usuario
from app.rotas import conversas
from app.seguranca import limite_pedidos, resumir_senha
from conftest import csrf_de

TOKEN = "token-ponte-numero-removido"
SENHA = "senhaRemovido123"
TELEFONE = "81955517077"  # só deste arquivo: o banco dos testes guarda as conversas dos outros
ROSA, OLGA, CERTY = "rosa.removida@teste.com.br", "olga.outra@teste.com.br", "admin.removido@grupocerty.com.br"
FOTO = b"\x89PNG\r\n\x1a\nfoto-de-teste"
TEXTOS = ["Olá! Aqui é a Rosa, da MS.", "Tenho interesse, me manda o valor", "[imagem] Foto do documento"]


def _usuario(email: str, nome: str, perfil: str = "funcionario", empresa: str = "MS Certificação Digital") -> int:
    with sessao() as db:
        u = db.execute(select(Usuario).where(Usuario.email == email)).scalars().first()
        if not u:
            u = Usuario(nome=nome, email=email, perfil=perfil, senha_hash=resumir_senha(SENHA), empresa_nome=empresa)
            db.add(u)
            db.flush()
        return u.id


def _entrar(email: str) -> TestClient:
    for chave in list(limite_pedidos._eventos):
        limite_pedidos.zerar(chave)
    c = TestClient(app)
    c.post("/login", data={"csrf": csrf_de(c.get("/login").text), "email": email, "senha": SENHA})
    return c


@pytest.fixture(scope="module")
def removido(cliente):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(config, "WHATSAPP_PONTE", True)
        mp.setattr(config, "WHATSAPP_PONTE_TOKEN", TOKEN)
        rosa, olga = _usuario(ROSA, "Rosa Removida"), _usuario(OLGA, "Olga Outra")
        _usuario(CERTY, "Admin Removido Certy", perfil="admin", empresa="Grupo Certy")
        numero_rosa, numero_olga = conexoes.id_do_usuario(rosa), conexoes.id_do_usuario(olga)
        with sessao() as db:
            conexoes.minha(db, db.get(Usuario, rosa), criar=True)
            conexoes.minha(db, db.get(Usuario, olga), criar=True)
            admin = db.execute(select(Usuario).where(Usuario.email == "admin@teste.com.br")).scalars().first()
            padrao = conversas._numero_padrao(db, admin)
        assert padrao and padrao != numero_rosa
        # a conversa da Rosa com o contato, pelo número dela (a cópia que vem do WhatsApp Leads pela ponte)
        cab = {"x-token": TOKEN}
        inicio = cliente.post("/api/ponte/troca", headers=cab, json={"status": {}}).json()["desde_conversas"]
        mensagens = [{"id": inicio + i, "direcao": direcao, "texto": texto, "status": status, "origem": origem,
                      "erro": "", "criado_em": f"2026-11-1{i} 10:00:00", "telefone": "+55" + TELEFONE,
                      "nome": "Contato Removido", "conexao": numero_rosa}
                     for i, (direcao, texto, status, origem) in enumerate([
                         ("saida", TEXTOS[0], "enviada", "sdr"), ("entrada", TEXTOS[1], "recebida", ""),
                         ("entrada", TEXTOS[2], "recebida", "")], start=1)]
        cliente.post("/api/ponte/retorno", headers=cab, json={
            "confirmados": [], "novidades": {},
            "conversas": {"mensagens": mensagens, "status": [], "ultimo_id": inicio + len(mensagens)}})
        with sessao() as db:  # a foto que o contato mandou
            foto = db.execute(select(MensagemWhatsApp).where(MensagemWhatsApp.telefone == TELEFONE,
                                                             MensagemWhatsApp.texto == TEXTOS[2])).scalars().one()
            db.add(AnexoWhatsApp(id_wl=foto.id_wl, tipo="image/png", dados=FOTO, tamanho=len(FOTO)))
            foto.anexo = "imagem"
            id_foto = foto.id
        # o administrador remove o número da Rosa (WhatsApp > Remover o número)
        r = cliente.post("/whatsapp/comando", data={"csrf": csrf_de(cliente.get("/minha-conta").text),
                                                    "acao": "remover", "numero": numero_rosa})
        assert r.status_code == 200
        with sessao() as db:
            assert db.get(ConexaoWhatsApp, numero_rosa) is None
            # o pedido para o WhatsApp Leads não fica na fila dos outros testes
            db.execute(delete(ComandoWhatsApp).where(ComandoWhatsApp.acao == "remover",
                                                     ComandoWhatsApp.dados.contains(f'"{numero_rosa}"')))
        yield {"numero": numero_rosa, "padrao": padrao, "olga": numero_olga, "foto": id_foto}
    with sessao() as db:
        ids_wl = list(db.execute(select(MensagemWhatsApp.id_wl).where(MensagemWhatsApp.telefone == TELEFONE)).scalars())
        db.execute(delete(AnexoWhatsApp).where(AnexoWhatsApp.id_wl.in_(ids_wl)))
        db.execute(delete(MensagemWhatsApp).where(MensagemWhatsApp.telefone == TELEFONE))
        db.execute(delete(ConexaoWhatsApp).where(ConexaoWhatsApp.id == numero_olga))
        for u in db.execute(select(Usuario).where(Usuario.email.in_([ROSA, OLGA, CERTY]))).scalars():
            u.ativo = False


def test_ver_conversa_abre_o_historico_do_numero_removido_so_para_ler(cliente, removido):
    numero, padrao = removido["numero"], removido["padrao"]
    # o "Ver conversa" (sem o número) abria pelo número padrão, em branco: agora abre pelo número removido
    pagina = cliente.get(f"/conversas?telefone={TELEFONE}").text
    assert f'let numeroAtual = "{numero}"' in pagina
    assert "Este número foi removido do sistema" in pagina  # o aviso no alto da conversa
    d = cliente.get(f"/conversas/api/conversa/{TELEFONE}").json()
    assert d["numero"] == numero and d["removido"] is True and d["situacao"]["removido"] is True
    assert [m["texto"] for m in d["mensagens"]] == TEXTOS
    assert not any(m["pode_apagar"] for m in d["mensagens"])  # por ele nada sai, nem o "apagar para todos"
    assert d["nomes_removidos"] == {numero: "WhatsApp de Rosa Removida (removido)"}
    assert d["responder_pelo"] == padrao  # o aviso leva ao número por onde o administrador responde
    foto = next(m for m in d["mensagens"] if m["anexo"])  # a foto do histórico também abre
    r = cliente.get(foto["anexo_url"])
    assert r.status_code == 200 and r.content == FOTO
    # aberta pelo número padrão: vazia, e o aviso leva ao histórico do número removido
    d = cliente.get(f"/conversas/api/conversa/{TELEFONE}?numero={padrao}").json()
    assert d["numero"] == padrao and d["mensagens"] == [] and d["removido"] is False
    assert d["outros_numeros"] == [numero] and d["nomes_removidos"][numero].endswith("(removido)")
    # responder pelo número removido: recusado, com o motivo
    r = cliente.post("/conversas/api/enviar", headers={"x-csrf-token": csrf_de(pagina)},
                     json={"telefone": TELEFONE, "texto": "Oi de novo", "numero": numero})
    assert r.status_code == 403 and "removido do sistema" in r.json()["erro"]


def test_historico_do_numero_removido_so_para_o_dono_e_o_administrador_da_marca(removido):
    numero = removido["numero"]
    # a dona do número removido vê o histórico dela
    d = _entrar(ROSA).get(f"/conversas/api/conversa/{TELEFONE}").json()
    assert d["numero"] == numero and [m["texto"] for m in d["mensagens"]] == TEXTOS
    # outra pessoa da equipe (nem a dona, nem administradora) não vê: a tela abre pelo número dela, vazia
    olga = _entrar(OLGA)
    assert f'let numeroAtual = "{removido["olga"]}"' in olga.get(f"/conversas?telefone={TELEFONE}").text
    r = olga.get(f"/conversas/api/conversa/{TELEFONE}?numero={numero}")
    d = r.json()
    assert d["numero"] == removido["olga"] and d["mensagens"] == [] and d["outros_numeros"] == []
    assert d["nomes_removidos"] == {} and not any(t in r.text for t in TEXTOS)
    assert olga.get(f"/conversas/anexo/{removido['foto']}").status_code == 404
    # o administrador de outra marca também não: as mensagens são da MS
    certy = _entrar(CERTY)
    r = certy.get(f"/conversas/api/conversa/{TELEFONE}?numero={numero}")
    assert not any(t in r.text for t in TEXTOS)
    d = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    assert d.get("numero") != numero and not d.get("removido") and numero not in d.get("nomes_removidos", {})
    assert certy.get(f"/conversas/anexo/{removido['foto']}").status_code == 404
