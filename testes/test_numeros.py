"""Usuários com dados separados, perfil Funcionário MS e um número de WhatsApp por pessoa (com compartilhamento)."""

import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import campanhas, config, conexoes, mensagens, sdr
from app.banco import agora, gravar_config, sessao
from app.integracoes import whatsapp_leads
from app.leads_servico import criar_lead
from app.main import app
from app.modelos import (Campanha, ConexaoWhatsApp, Lead, MensagemWhatsApp, Notificacao, PonteWhatsApp, Tarefa,
                         Usuario)
from app.seguranca import resumir_senha
from conftest import csrf_de

SENHA = "senhaFunc123"
TOKEN = "token-ponte-numeros"


def _usuario(email, perfil, nome):
    with sessao() as db:
        u = db.execute(select(Usuario).where(Usuario.email == email)).scalars().first()
        if not u:
            u = Usuario(nome=nome, email=email, perfil=perfil, senha_hash=resumir_senha(SENHA))
            db.add(u)
            db.flush()
        return u.id


def _entrar(email) -> TestClient:
    c = TestClient(app)
    pagina = c.get("/login")
    c.post("/login", data={"csrf": csrf_de(pagina.text), "email": email, "senha": SENHA})
    return c


@pytest.fixture()
def nuvem(monkeypatch):
    monkeypatch.setattr(config, "WHATSAPP_PONTE", True)
    monkeypatch.setattr(config, "WHATSAPP_PONTE_TOKEN", TOKEN)
    whatsapp_leads._cache["status"] = None
    yield
    whatsapp_leads._cache["status"] = None
    from sqlalchemy import delete, update

    from app.modelos import ComandoWhatsApp, Configuracao

    with sessao() as db:  # não deixa pedidos pendentes para os outros testes
        db.execute(update(PonteWhatsApp).where(PonteWhatsApp.status == "aguardando").values(status="erro"))
        db.execute(update(ComandoWhatsApp).where(ComandoWhatsApp.status == "aguardando").values(status="feito"))
        db.execute(delete(Configuracao).where(Configuracao.chave == "wl_status"))


def _status_ponte(cliente, conexoes_status: dict):
    """O computador da MS avisa a situação de cada número."""
    cliente.post("/api/ponte/troca", headers={"x-token": TOKEN},
                 json={"status": {"conectado": True, "tipo": "qr", "estado": "Conectado", "conexoes": conexoes_status}})
    whatsapp_leads._cache["status"] = None


def test_funcionario_ve_so_os_proprios_dados_e_usa_ferramentas(cliente):
    fid = _usuario("func1@teste.com.br", "funcionario", "Fernanda Funcionária")
    with sessao() as db:
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
        dela, _ = criar_lead(db, {"empresa": "Contábil Da Fernanda", "vendedor_id": fid}, admin)
        de_outro, _ = criar_lead(db, {"empresa": "Contábil Do Admin", "vendedor_id": admin.id}, admin)
        dela_id, outro_id = dela.id, de_outro.id
    c = _entrar("func1@teste.com.br")
    assert "Funcionário" in c.get("/").text and "Funcionário MS" not in c.get("/").text
    lista = c.get("/leads").text
    assert "Contábil Da Fernanda" in lista and "Contábil Do Admin" not in lista
    assert c.get(f"/leads/{outro_id}").status_code in (403, 404) and c.get(f"/leads/{dela_id}").status_code == 200
    assert c.get("/cadencias").status_code == 200 and c.get("/categorias").status_code == 200  # ferramentas
    assert c.get("/configuracoes").status_code == 403  # configurações: só administrador
    assert "Funcionário" in config.PERFIS.values()  # Fase 5: sem "MS" (todas as ARs veem)


def test_cada_um_conecta_o_seu_numero_e_pode_compartilhar(cliente, nuvem):
    fid = _usuario("func2@teste.com.br", "funcionario", "Felipe Funcionário")
    vid = _usuario("vend2@teste.com.br", "vendedor", "Vera Vendedora")
    c = _entrar("func2@teste.com.br")
    pagina = c.get("/whatsapp")
    assert "Você ainda não conectou o seu número" in pagina.text
    c.post("/whatsapp/comando", data={"csrf": csrf_de(pagina.text), "acao": "conectar", "numero": "meu", "tipo": "qr"})
    comandos = cliente.post("/api/ponte/troca", headers={"x-token": TOKEN}, json={"status": {}}).json()["comandos"]
    assert {"acao": "conectar", "dados": {"conexao": f"u{fid}", "tipo": "qr"}} in [
        {"acao": x["acao"], "dados": x["dados"]} for x in comandos]
    _status_ponte(cliente, {f"u{fid}": {"conectado": True, "estado": "Conectado", "estado_codigo": "conectado",
                                        "numero": "(81) 98888-0002"}})
    estado = c.get("/whatsapp/estado").json()
    meu = next(n for n in estado["numeros"] if n["id"] == f"u{fid}")
    assert meu["minha"] and meu["situacao"]["conectado"] and meu["gerenciar"]
    assert not any(n["id"] == "principal" for n in estado["numeros"])  # o número da MS não foi compartilhado com ele
    # o dono não pode mexer no número dos outros
    r = c.post("/whatsapp/comando", data={"csrf": csrf_de(pagina.text), "acao": "desligar", "numero": "principal"})
    assert r.status_code == 200 and "Só o dono" in r.text
    # compartilha com a vendedora
    c.post("/whatsapp/compartilhar", data={"csrf": csrf_de(pagina.text), "numero": f"u{fid}", "usuarios": [str(vid)]})
    v = _entrar("vend2@teste.com.br")
    assert any(n["id"] == f"u{fid}" and not n["gerenciar"] for n in v.get("/whatsapp/estado").json()["numeros"])


def test_ia_sdr_envia_pelo_numero_do_responsavel(cliente, nuvem, monkeypatch):
    monkeypatch.setattr(mensagens, "dentro_do_horario", lambda db, momento=None: True)
    fid = _usuario("func3@teste.com.br", "funcionario", "Flávia Funcionária")
    _status_ponte(cliente, {"principal": {"conectado": True, "estado_codigo": "conectado"}})
    with sessao() as db:
        gravar_config(db, "horas_entre_contatos", "0")
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
        lead, _ = criar_lead(db, {"empresa": "Contábil Da Flávia", "whatsapp": "(81) 97777-3003",
                                  "vendedor_id": fid, "consentimento": True}, admin)
        lead_id = lead.id
        # sem número conectado: recusa com a orientação para conectar
        with pytest.raises(sdr.EnvioRecusado, match="ainda não conectou o WhatsApp"):
            sdr.enviar_whatsapp_conectado(db, "Olá!", None, lead=db.get(Lead, lead_id))
        # fila da IA SDR: espera e avisa a pessoa para conectar
        camp = Campanha(nome="Campanha Flávia", status="ativa", aprovado_em=agora(), usuario_id=fid)
        db.add(camp)
        db.flush()
        db.add(Tarefa(tipo="prospeccao", lead_id=lead_id, canal="whatsapp", data=date.today(), hora="00:00",
                      campanha_id=camp.id, mensagem="Olá, Flávia!"))
        db.flush()
        assert campanhas.processar_fila_whatsapp(db)["enviados"] == 0
        assert db.execute(select(Notificacao).where(Notificacao.usuario_id == fid, Notificacao.link == "/whatsapp")).first()
    # conectou o próprio número: sai por ele
    _status_ponte(cliente, {"principal": {"conectado": True, "estado_codigo": "conectado"},
                            f"u{fid}": {"conectado": True, "estado_codigo": "conectado"}})
    with sessao() as db:
        conexoes.minha(db, db.get(Usuario, fid), criar=True)
        assert campanhas.processar_fila_whatsapp(db)["enviados"] == 1
        item = db.execute(select(PonteWhatsApp).order_by(PonteWhatsApp.id.desc())).scalars().first()
        assert item.conexao == f"u{fid}" and item.texto == "Olá, Flávia!"


@pytest.mark.parametrize("numero, estado, resolve", [
    ("proprio", "conectando", False), ("proprio", "iniciando", False), ("proprio", "erro", False),
    ("proprio", "desconectado", True), ("principal", "erro", False), ("principal", "desconectado", True),
    ("nenhum", "", True),
])
def test_sininho_da_fila_so_manda_conectar_quando_resolve(cliente, nuvem, numero, estado, resolve):
    """Número voltando sozinho ou com problema (em 21/12/2026, a versão recusada): conectar de novo não resolve. Vale
    para o que a tela mostra em Meu WhatsApp: o número próprio ou, para o dono dele, o principal."""
    vid = _usuario(f"sino.{numero}.{estado}@teste.com.br", "vendedor", "Sônia do Sininho")
    situacoes = {"principal": {"conectado": True, "estado_codigo": "conectado"}}
    if numero != "nenhum":
        situacoes["principal" if numero == "principal" else f"u{vid}"] = {"conectado": False, "estado_codigo": estado}
    _status_ponte(cliente, situacoes)
    with sessao() as db:
        principal = conexoes.garantir_principal(db)
        dono_de_antes = principal.dono_id
        if numero == "proprio":
            conexoes.minha(db, db.get(Usuario, vid), criar=True)
        elif numero == "principal":
            principal.dono_id = vid
        db.flush()
        campanhas._avisar_para_conectar(db, None, Tarefa(usuario_id=vid))
        principal.dono_id = dono_de_antes
        db.flush()
        avisos = db.execute(select(Notificacao.texto).where(Notificacao.usuario_id == vid)).scalars().all()
    assert len(avisos) == 1
    assert ("conecte o seu número" in avisos[0], "Veja a situação dele" in avisos[0]) == (resolve, not resolve)


def test_numero_compartilhado_serve_para_quem_nao_tem_numero(cliente, nuvem):
    vid = _usuario("vend4@teste.com.br", "vendedor", "Valter Vendedor")
    _status_ponte(cliente, {"principal": {"conectado": True, "estado_codigo": "conectado"}})
    with sessao() as db:
        valter = db.get(Usuario, vid)
        with pytest.raises(conexoes.SemNumero):
            conexoes.para_enviar(db, valter)
        principal = conexoes.garantir_principal(db)
        principal.compartilhada_todos = True
        db.flush()
        assert conexoes.para_enviar(db, valter) == "principal"
        principal.compartilhada_todos = False


def test_conversas_separadas_por_numero(cliente, nuvem):
    fid = _usuario("func5@teste.com.br", "funcionario", "Fábio Funcionário")
    cab = {"x-token": TOKEN}
    inicio = cliente.post("/api/ponte/troca", headers=cab, json={"status": {}}).json()["desde_conversas"]
    msgs = [{"id": inicio + 1, "direcao": "entrada", "texto": "Mensagem no número do Fábio", "status": "recebida",
             "erro": "", "origem": "", "criado_em": "2026-10-23 12:00:00", "telefone": "+5581966665005",
             "nome": "Cliente do Fábio", "conexao": f"u{fid}"},
            {"id": inicio + 2, "direcao": "entrada", "texto": "Mensagem no número da MS", "status": "recebida",
             "erro": "", "origem": "", "criado_em": "2026-10-23 12:01:00", "telefone": "+5581966665006",
             "nome": "Cliente da MS", "conexao": "principal"}]
    cliente.post("/api/ponte/retorno", headers=cab, json={"confirmados": [], "novidades": {},
                                                          "conversas": {"mensagens": msgs, "status": [], "ultimo_id": inicio + 2}})
    _status_ponte(cliente, {f"u{fid}": {"conectado": True, "estado_codigo": "conectado"}})
    with sessao() as db:
        conexoes.minha(db, db.get(Usuario, fid), criar=True)
    f = _entrar("func5@teste.com.br")
    textos = [x["ultima"] for x in f.get("/conversas/api/lista").json()["conversas"]]
    assert "Mensagem no número do Fábio" in textos and "Mensagem no número da MS" not in textos
    assert "Mensagem no número da MS" in [x["ultima"] for x in cliente.get("/conversas/api/lista").json()["conversas"]]
    assert f.get("/conversas/api/conversa/81966665006?numero=principal").json().get("numero") != "principal"
    pagina = f.get("/conversas")
    r = f.post("/conversas/api/enviar", headers={"x-csrf-token": csrf_de(pagina.text)},
               json={"telefone": "81966665005", "texto": "Respondendo pelo meu número"})
    assert r.status_code == 200 and r.json()["numero"] == f"u{fid}"
    with sessao() as db:
        item = db.execute(select(PonteWhatsApp).order_by(PonteWhatsApp.id.desc())).scalars().first()
        assert item.conexao == f"u{fid}" and item.manual


def test_campanhas_de_cada_usuario_arquivar_e_excluir(cliente):
    fid = _usuario("func6@teste.com.br", "funcionario", "Fabiana Funcionária")
    with sessao() as db:
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
        dela = Campanha(nome="Campanha da Fabiana", categorias="contabil", cidade="Recife", estado="PE",
                        status="aguardando_aprovacao", usuario_id=fid)
        do_admin = Campanha(nome="Campanha do Admin", categorias="contabil", cidade="Recife", estado="PE",
                            status="aguardando_aprovacao", usuario_id=admin.id)
        db.add_all([dela, do_admin])
        db.flush()
        lead, _ = criar_lead(db, {"empresa": "Contábil Na Campanha Excluída"}, admin)
        db.add(Tarefa(tipo="prospeccao", lead_id=lead.id, canal="whatsapp", data=date.today(), campanha_id=dela.id,
                      status="rascunho", mensagem="Oi"))
        dela_id, admin_id, lead_id = dela.id, do_admin.id, lead.id
    f = _entrar("func6@teste.com.br")
    lista = f.get("/campanhas").text
    assert "Campanha da Fabiana" in lista and "Campanha do Admin" not in lista  # cada um com as suas
    assert f.get(f"/campanhas/{admin_id}").status_code == 404
    assert "Campanha da Fabiana" not in cliente.get("/campanhas").text  # padrão: só as de quem está na conta
    assert "Campanha da Fabiana" in cliente.get("/campanhas?de=todos").text and "Campanha do Admin" in cliente.get("/campanhas").text
    csrf = csrf_de(f.get(f"/campanhas/{dela_id}").text)
    # não pode mexer na campanha dos outros
    assert f.post(f"/campanhas/{admin_id}/excluir", data={"csrf": csrf}).status_code == 404
    f.post(f"/campanhas/{dela_id}/arquivar", data={"csrf": csrf})
    assert "Campanha da Fabiana" not in f.get("/campanhas").text and "Campanha da Fabiana" in f.get("/campanhas?ver=arquivadas").text
    f.post(f"/campanhas/{dela_id}/excluir", data={"csrf": csrf})
    with sessao() as db:
        assert db.get(Campanha, dela_id) is None
        assert db.get(Lead, lead_id) is not None  # a empresa continua em Leads
        assert not db.execute(select(Tarefa).where(Tarefa.lead_id == lead_id, Tarefa.status == "rascunho")).first()


def test_campanha_ativa_mostra_whatsapp_de_hoje(cliente):
    with sessao() as db:
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin")).scalars().first()
        camp = Campanha(nome="Campanha WhatsApp Hoje", categorias="contabil", cidade="Recife", estado="PE",
                        status="ativa", aprovado_em=agora(), usuario_id=admin.id)
        db.add(camp)
        db.flush()
        lead, _ = criar_lead(db, {"empresa": "Contábil Zap Hoje", "whatsapp": "(81) 94444-7007"}, admin)
        db.add(Tarefa(tipo="prospeccao", lead_id=lead.id, canal="whatsapp", data=date.today(), campanha_id=camp.id,
                      status="pendente", mensagem="Olá! Mensagem de hoje."))
        cid = camp.id
    pagina = cliente.get(f"/campanhas/{cid}").text
    assert "WhatsApp de hoje" in pagina and "Contábil Zap Hoje" in pagina and "Olá! Mensagem de hoje." in pagina
    assert 'value="whatsapp" checked' in cliente.get("/campanhas/nova").text  # WhatsApp é o canal padrão



def test_numero_em_modo_teste_nunca_e_escolhido_se_houver_um_de_verdade(cliente, nuvem):
    """Em 11 e 12/11/2026, 14 mensagens de campanha saíram pelo principal em MODO TESTE (o WhatsApp Leads só simula: não
    chegam), havendo um número de verdade conectado. O automático prefere sempre o de verdade; o escolhido para a
    campanha vale, mas a página da campanha avisa."""
    # o id não pode ser "u" + o id de alguém: esse é o número próprio da pessoa (antes era "u77", e o 77º usuário dos
    # testes ficava com ele; 25/11/2026)
    de_verdade = "u990077"
    _status_ponte(cliente, {"principal": {"conectado": True, "tipo": "teste", "estado_codigo": "conectado"},
                            de_verdade: {"conectado": True, "tipo": "qr", "estado_codigo": "conectado"}})
    with sessao() as db:
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin").order_by(Usuario.id)).scalars().first()
        if db.get(ConexaoWhatsApp, de_verdade) is None:
            db.add(ConexaoWhatsApp(id=de_verdade, nome="WhatsApp de verdade (teste)", compartilhada_todos=True))
        db.flush()
        assert conexoes.em_modo_teste("principal") and not conexoes.em_modo_teste(de_verdade)
        assert conexoes.para_enviar(db, admin) == de_verdade  # antes: o principal, em modo teste
        camp = Campanha(nome="Campanha com número simulado", status="ativa", usuario_id=admin.id, canais="whatsapp",
                        conexao_id="principal", aprovado_em=agora())
        db.add(camp)
        db.commit()
        cid = camp.id
    pagina = cliente.get(f"/campanhas/{cid}").text
    assert "está em" in pagina and "MODO TESTE</b> no WhatsApp Leads" in pagina
    assert "MODO TESTE (não chega de verdade)" in pagina  # na lista de números da campanha
    # só números em modo teste (sistema em teste/demonstração): continua saindo por ele
    _status_ponte(cliente, {"principal": {"conectado": True, "tipo": "teste", "estado_codigo": "conectado"}})
    with sessao() as db:
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin").order_by(Usuario.id)).scalars().first()
        assert conexoes.para_enviar(db, admin) == "principal"
        db.get(Campanha, cid).status = "cancelada"
        db.delete(db.get(ConexaoWhatsApp, de_verdade))


def test_em_producao_so_modo_teste_conectado_o_envio_espera(cliente, nuvem, monkeypatch):
    """17/11/2026: o número do Paulo Lucas (compartilhado) caiu às 13:19 e 45 WhatsApps de campanha "saíram" pelo
    principal em MODO TESTE até as 19:50, sem chegar. No sistema de verdade, sem número de verdade conectado, o envio
    espera e avisa (como quem ainda não conectou o WhatsApp); nunca sai simulado."""
    monkeypatch.setattr(config, "PRODUCAO", True)
    _status_ponte(cliente, {"principal": {"conectado": True, "tipo": "teste", "estado_codigo": "conectado"}})
    with sessao() as db:
        admin = db.execute(select(Usuario).where(Usuario.perfil == "admin").order_by(Usuario.id)).scalars().first()
        with pytest.raises(conexoes.SemNumero) as erro:
            conexoes.para_enviar(db, admin)
        assert "MODO TESTE" in str(erro.value) and "ainda não conectou" in str(erro.value)
        # com um número de verdade conectado, sai por ele normalmente. O id não pode ser "u" + o id de alguém: esse é o
        # número próprio da pessoa (antes era "u78", e o 78º usuário dos testes ficava com ele; 25/11/2026)
        de_verdade = "u990078"
        _status_ponte(cliente, {"principal": {"conectado": True, "tipo": "teste", "estado_codigo": "conectado"},
                                de_verdade: {"conectado": True, "tipo": "qr", "estado_codigo": "conectado"}})
        if db.get(ConexaoWhatsApp, de_verdade) is None:
            db.add(ConexaoWhatsApp(id=de_verdade, nome="WhatsApp de verdade (produção)", compartilhada_todos=True))
            db.flush()
        assert conexoes.para_enviar(db, admin) == de_verdade
        db.delete(db.get(ConexaoWhatsApp, de_verdade))


def test_regra_cada_usuario_dispara_pelo_proprio_numero(cliente, nuvem):
    """Regra da Maria (13/11/2026): "cada usuário tem seu disparo, nunca misture os disparos de um usuário com outro
    usuário". O WhatsApp de cada disparo é o da pessoa ou um compartilhado com ela: a administradora vê e cuida de todos
    os números, mas não dispara pelo de outra pessoa sem que ela compartilhe; o número fixado na campanha que não é do
    responsável (nem compartilhado com ele) não vale."""
    rid = _usuario("regra1@teste.com.br", "funcionario", "Rui Regra")
    sid = _usuario("regra2@teste.com.br", "admin", "Sara Admin Regra")
    _status_ponte(cliente, {f"u{rid}": {"conectado": True, "estado_codigo": "conectado"}})
    with sessao() as db:
        rui, sara = db.get(Usuario, rid), db.get(Usuario, sid)
        numero_rui = conexoes.minha(db, rui, criar=True)
        principal = conexoes.garantir_principal(db)
        antes = (principal.compartilhada_todos, principal.compartilhada_com)
        principal.compartilhada_todos, principal.compartilhada_com = False, "[]"
        assert conexoes.para_enviar(db, rui) == numero_rui.id
        assert conexoes.pode_usar(sara, numero_rui)  # a administradora vê e cuida do número...
        with pytest.raises(conexoes.SemNumero):      # ...mas não dispara por ele
            conexoes.para_enviar(db, sara)
        camp = Campanha(nome="Regra do número", status="ativa", usuario_id=sid, conexao_id=numero_rui.id)
        db.add(camp)
        db.flush()
        assert conexoes.da_campanha(db, camp, sara) == ""            # fixado com o número do Rui: não vale para ela
        assert conexoes.da_campanha(db, camp, rui) == numero_rui.id
        numero_rui.compartilhada_com = json.dumps([sid])             # o Rui compartilhou com ela: agora pode
        assert conexoes.para_enviar(db, sara) == numero_rui.id
        assert conexoes.da_campanha(db, camp, sara) == numero_rui.id
        principal.compartilhada_todos, principal.compartilhada_com = antes
        camp.status = "cancelada"
