"""Uma marca não mexe no que é de outra, também quando quem age é o Admin Master (pedido de 22/12/2026):

- a campanha que ele faz dentro de uma marca fala por ela e só sai pelo número e pela caixa dela; a resposta e o SAIR
  chegam ao lead que recebeu a mensagem;
- a montagem da campanha e a busca de empresas usam as configurações da marca, não as da plataforma;
- papel, cadência e modelo de mensagem da plataforma só mudam fora das marcas.

O Admin Master é o `cliente` (Maria Admin), dono também do número e da caixa principais, que são da MS. De mentira, só
a pesquisa na internet e o servidor de e-mail."""

import json
import re
from contextlib import contextmanager
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select, update

from app import (autorizacao, banco, campanhas, conexoes, config, contas_email, feriados, isolamento, marca, mensagens,
                 prospeccao, renovacao, rotinas, sdr, trabalhos)
from app.banco import agora, config_propria_da_ar, gravar_config, gravar_config_da_ar, ler_config, sessao
from app.bases_importadas import BaseDados, EmpresaBase
from app.integracoes import email_smtp, whatsapp_leads
from app.leads_servico import criar_lead
from app.modelos import (Busca, Cadencia, Campanha, Configuracao, ConfiguracaoAR, ConexaoWhatsApp, ContaEmail, Lead,
                         Mensagem, Notificacao, Oportunidade, Papel, PassoCadencia, PermissaoPapel, PonteWhatsApp,
                         Tarefa, Template, Tenant, Usuario)
from app.seguranca import resumir_senha
from conftest import SENHA, csrf_de, no_horario_de_envio
from test_marcas_separadas import PONTE, _como_no_servidor, _empresa, _lista
from test_renovacao import _SemLinha, _limpar, _linha
from test_renovacao_ar import _importar, _montar_pelo_trabalho

DA_MS = re.compile(r"\bMS\b|mscertificados")


# ---------------------------------------------------------------- montagem
@pytest.fixture(scope="module")
def marcas(cliente):
    """MS: administradora e vendedora. Grupo Certy: administradora (com número e caixa próprios) e vendedor. No fim,
    nada fica nas filas nem nas telas dos outros testes (o banco é um só para a rodada inteira)."""
    pessoas = {"ms_admin": ("Ana Dentro MS", "admin", "MS Certificação Digital"),
               "ms_vendedora": ("Vera Dentro MS", "vendedor", "MS Certificação Digital"),
               "certy_admin": ("Tais Dentro Certy", "admin", "Grupo Certy"),
               "certy_vendedor": ("Caio Dentro Certy", "vendedor", "Grupo Certy")}
    tabelas = (Campanha, Notificacao, PonteWhatsApp, BaseDados, Oportunidade, Mensagem)
    with sessao() as db:
        ar = dict(db.execute(select(Tenant.slug, Tenant.id)).all())
        gente = {}
        for chave, (nome, perfil, empresa) in pessoas.items():
            u = Usuario(nome=nome, email=f"{chave}.dentro@exemplo.com.br", perfil=perfil, empresa_nome=empresa,
                        senha_hash=resumir_senha(SENHA))
            db.add(u)
            db.flush()
            assert u.tenant_id == ar["grupo-certy" if chave.startswith("certy") else "ms"]
            gente[chave] = SimpleNamespace(id=u.id, email=u.email, nome=u.nome)
        master = db.execute(select(Usuario).where(Usuario.email == "admin@teste.com.br")).scalar_one()
        assert master.master and master.tenant_id is None
        dona = gente["certy_admin"]
        numero = ConexaoWhatsApp(id=f"u{dona.id}", nome="Número do Certy", dono_id=dona.id)
        caixa = ContaEmail(dono_id=dona.id, endereco="tais@certy.exemplo.com.br", nome="E-mail da Tais", ativa=True)
        db.add_all([numero, caixa])
        db.flush()
        assert {numero.tenant_id, caixa.tenant_id} == {ar["grupo-certy"]}
        ultimo_id = ler_config(db, "wl_ultimo_id")
        antes = {t: db.execute(select(func.max(t.id))).scalar() or 0 for t in tabelas}
        ids = SimpleNamespace(ms=ar["ms"], certy=ar["grupo-certy"], master_id=master.id, numero=numero.id,
                              caixa=caixa.id, **gente)
    yield ids
    with sessao() as db:
        novas = select(Campanha.id).where(Campanha.id > antes[Campanha])
        db.execute(update(Tarefa).where(Tarefa.campanha_id.in_(novas)).values(status="cancelada"))
        db.execute(update(Campanha).where(Campanha.id > antes[Campanha]).values(status="cancelada"))
        db.execute(update(PonteWhatsApp).where(PonteWhatsApp.id > antes[PonteWhatsApp]).values(status="na_fila"))
        db.execute(update(Oportunidade).where(Oportunidade.id > antes[Oportunidade]).values(status="Fechada"))
        # os envios e os pedidos de SAIR daqui não contam nos limites do dia dos números
        db.execute(update(Mensagem).where(Mensagem.id > antes[Mensagem]).values(criado_em=agora() - timedelta(days=30)))
        db.execute(delete(EmpresaBase).where(EmpresaBase.base_id > antes[BaseDados]))
        for tabela in (Notificacao, BaseDados):
            db.execute(delete(tabela).where(tabela.id > antes[tabela]))
        pessoas_ids = [p.id for p in gente.values()]
        db.execute(delete(ConexaoWhatsApp).where(ConexaoWhatsApp.dono_id.in_(pessoas_ids)))
        db.execute(delete(ContaEmail).where(ContaEmail.dono_id.in_(pessoas_ids)))
        db.execute(update(Usuario).where(Usuario.id.in_(pessoas_ids)).values(ativo=False))
        gravar_config(db, "wl_ultimo_id", ultimo_id)
    whatsapp_leads._cache["status"] = None


@contextmanager
def _dentro(cliente, ar: int):
    """O Admin Master entra na marca pelo Painel master e sai no fim."""
    csrf = csrf_de(cliente.get("/minha-conta").text)
    cliente.post(f"/master/entrar/{ar}", data={"csrf": csrf, "motivo": "teste do que é de cada marca"})
    try:
        assert "Você está dentro" in cliente.get("/minha-conta").text
        yield csrf
    finally:
        cliente.post("/master/sair", data={"csrf": csrf_de(cliente.get("/minha-conta").text)})


@contextmanager
def _configuracoes(ar: int, **valores):
    """Por um momento, a marca `ar` com estes valores e a plataforma com outros: {chave: (da marca, da plataforma)}."""
    with sessao() as db:
        proprios = {c: config_propria_da_ar(db, ar, c) for c in valores}
        gerais = {c: (db.get(Configuracao, c).valor if db.get(Configuracao, c) else None) for c in valores}
        for chave, (da_marca, da_plataforma) in valores.items():
            gravar_config_da_ar(db, ar, chave, da_marca)
            gravar_config(db, chave, da_plataforma)
    try:
        yield
    finally:
        with sessao() as db:
            for chave in valores:
                if proprios[chave] is None:
                    db.execute(delete(ConfiguracaoAR).where(ConfiguracaoAR.tenant_id == ar, ConfiguracaoAR.chave == chave))
                else:
                    gravar_config_da_ar(db, ar, chave, proprios[chave])
                if gerais[chave] is None:
                    db.execute(delete(Configuracao).where(Configuracao.chave == chave))
                else:
                    gravar_config(db, chave, gerais[chave])


def _ligados(cliente, *numeros: str) -> list[dict]:
    """O WhatsApp Leads dá sinal com estes números conectados e leva o que está esperando para sair."""
    whatsapp_leads._cache["status"] = None
    ligado = {"conectado": True, "tipo": "qr", "estado": "Conectado", "estado_codigo": "conectado",
              "numero": "5581900000000"}
    r = cliente.post("/api/ponte/troca", headers={"x-token": PONTE},
                     json={"status": ligado | {"conexoes": {n: ligado for n in numeros}}})
    assert r.status_code == 200, r.text
    whatsapp_leads._cache["status"] = None
    return r.json()["envios"]


def _chegou(cliente, telefone: str, texto: str, conexao: str) -> dict:
    """O dono do telefone respondeu `texto` pelo número `conexao` (SAIR: o WhatsApp Leads também bloqueia o contato)."""
    with sessao() as db:
        proximo = int(ler_config(db, "wl_ultimo_id") or 0) + 1
    r = cliente.post("/api/ponte/retorno", headers={"x-token": PONTE}, json={"confirmados": [], "novidades": {
        "recebidas": [{"id": proximo, "texto": texto, "telefone": "55" + telefone, "conexao": conexao, "nome": "Dono"}],
        "bloqueados": ["55" + telefone] if mensagens.pede_opt_out(texto) else [], "ultimo_id": proximo}})
    assert r.status_code == 200, r.text
    return r.json()


def _lead(db, dono_id: int, ar: int, n: int, nome: str, telefone: str) -> Lead:
    """A empresa `n` como lead da marca `ar`, com `dono_id` de responsável (pode ser o Admin Master)."""
    lead, motivo = criar_lead(db, _empresa(n, nome) | {"whatsapp": telefone, "vendedor_id": dono_id}, None, ar=ar)
    assert not motivo and (lead.tenant_id, lead.vendedor_id) == (ar, dono_id)
    return lead


def _campanha(marcas, n: int, dono_id: int, cadencia: str = "", **dados) -> int:
    """Uma campanha do Grupo Certy em nome de `dono_id`, com a empresa `n` de uma lista, montada até o fim."""
    with sessao() as db:
        base_id = _lista(db, f"Lista de dentro {n}", {n: f"Contabil Dentro {n}"})
        cad = (db.execute(select(Cadencia).where(Cadencia.nome.like(f"{cadencia}%"))).scalars().first()
               if cadencia else None)
        assert not cadencia or cad is not None
        camp = Campanha(nome=f"Campanha de Dentro {n}", usuario_id=dono_id, tenant_id=marcas.certy, status="gerando",
                        base=f"lista:{base_id}", categorias="contabil", estado="PE", cidade="Recife", quantidade=5,
                        cadencia_id=cad.id if cad else None, **({"canais": "whatsapp,email"} | dados))
        db.add(camp)
        db.flush()
        cid = camp.id
    campanhas.gerar(cid)
    with sessao() as db:
        camp = db.get(Campanha, cid)
        assert (camp.status, camp.tenant_id) == ("aguardando_aprovacao", marcas.certy), (camp.etapa, camp.erro)
    return cid


def _textos(cid: int) -> list[str]:
    with sessao() as db:
        toques = db.execute(select(Tarefa).where(Tarefa.campanha_id == cid)).scalars().all()
        return [x for t in toques for x in (t.assunto, t.mensagem, t.assunto_email, t.mensagem_email,
                                            t.mensagem_whatsapp) if x]


def _avisos(db, usuario_id: int) -> str:
    """Os avisos do sininho desta pessoa (só os de hoje, na ordem em que chegaram)."""
    db.flush()
    return " | ".join(db.execute(select(Notificacao.texto).where(
        Notificacao.usuario_id == usuario_id, Notificacao.criado_em >= agora() - timedelta(minutes=5))
        .order_by(Notificacao.id)).scalars())


# ---------------------------------------------------------------- 1. a campanha dele fala e sai pela marca
@pytest.mark.parametrize("n, tom", [(41, "consultivo"), (42, "formal"), (43, "informal")])
def test_a_campanha_do_admin_master_fala_pela_marca_dela(marcas, monkeypatch, n, tom):
    _como_no_servidor(monkeypatch)
    textos = _textos(_campanha(marcas, n, marcas.master_id, tom=tom))
    assert len(textos) >= 8 and any("Grupo Certy" in t for t in textos)
    assert not [t for t in textos if DA_MS.search(t)]


def test_a_renovacao_montada_por_ele_fala_e_sai_pela_marca(cliente, marcas, monkeypatch):
    """Renovação do Grupo Certy sem ninguém escolhido em "Quem assina": quem monta é o Admin Master dentro da marca."""
    monkeypatch.setattr(trabalhos.threading, "Thread", _SemLinha)
    _como_no_servidor(monkeypatch)
    _ligados(cliente, "principal", marcas.numero)
    with sessao() as db:
        _limpar(db)
        master = db.get(Usuario, marcas.master_id)
        isolamento.ligar(db, master, marcas.certy)
        _importar(db, [_linha(22, "7750058", "e-CPF A1 12 meses", "", "", "CLIENTE DENTRO CERTY", "52998224725",
                              "cliente.dentro@renova.exemplo.com.br", "81967720058")], master)
        camp = renovacao.criar_campanha(db, master, quantidade=10)
        assert (camp.tenant_id, camp.usuario_id) == (marcas.certy, marcas.master_id)
        assert camp.conexao_id == ""  # sem um número da marca para ele: fica no automático, que espera um
        cid = camp.id
    try:
        _montar_pelo_trabalho(cid)
        textos = _textos(cid)
        assert len(textos) >= 8 and any("Grupo Certy" in t for t in textos)
        assert not [t for t in textos if DA_MS.search(t)]
        with sessao() as db:
            aviso = db.execute(select(Tarefa).where(Tarefa.campanha_id == cid, Tarefa.canal == "whatsapp")).scalars().first()
            with pytest.raises(conexoes.SemNumero, match="Grupo Certy"):
                conexoes.do_envio(db, aviso.lead, None, aviso)
    finally:
        with sessao() as db:
            _limpar(db)


@pytest.fixture()
def na_fila(cliente, marcas, monkeypatch):
    """Uma campanha do Grupo Certy em nome do Admin Master, aprovada e na hora de sair, com o número e a caixa das duas
    marcas funcionando. O que ficou parado de outros testes não entra, e no fim nada disto é gravado."""
    no_horario_de_envio(monkeypatch)
    _como_no_servidor(monkeypatch)
    monkeypatch.setattr(feriados, "adiar_se_feriado", lambda db, t: False)
    enviados = []
    monkeypatch.setattr(email_smtp, "configurado", lambda: True)
    monkeypatch.setattr(email_smtp, "enviar", lambda para, assunto, texto, conta=None, **k: enviados.append(
        SimpleNamespace(para=para, texto=f"{assunto}\n{texto}", caixa=contas_email.chave(conta))) or "<id>")
    _ligados(cliente, "principal", marcas.numero)
    with sessao() as db:
        gravar_config(db, "enviar_email_automatico", "1")
        db.execute(update(Tarefa).where(Tarefa.status == "pendente").values(status="pulada"))
        lead = _lead(db, marcas.master_id, marcas.certy, 44, "Contabil Dentro da Fila", "81967720044")
        camp = Campanha(nome="Campanha de Dentro na Fila", usuario_id=marcas.master_id, tenant_id=marcas.certy,
                        status="ativa", canais="whatsapp,email", aprovado_em=agora(), whatsapp_sozinho=True)
        db.add(camp)
        db.flush()
        toques = {}
        for canal in ("whatsapp", "email"):
            toques[canal] = Tarefa(tipo="prospeccao", lead_id=lead.id, campanha_id=camp.id, canal=canal,
                                   usuario_id=marcas.master_id, data=date.today(), hora="00:00", status="pendente",
                                   assunto="Parceria com a MS Certificação Digital", angulo="apresentacao",
                                   mensagem="Olá! Sou Maria, da MS Certificação Digital. Vamos conversar?")
            db.add(toques[canal])
        db.flush()

        def rodar():
            campanhas.processar_fila_whatsapp(db, maximo=5)
            campanhas.processar_fila(db, maximo=5)
            db.flush()

        yield SimpleNamespace(db=db, lead=lead, camp=camp, zap=toques["whatsapp"], email=toques["email"],
                              emails=enviados, rodar=rodar)
        db.rollback()


def test_ela_nao_sai_pelo_numero_nem_pela_caixa_de_outra_marca(na_fila, marcas):
    na_fila.rodar()
    assert (na_fila.zap.status, na_fila.email.status) == ("pendente", "pendente")  # espera, nada se perde
    assert not na_fila.emails
    avisos = _avisos(na_fila.db, marcas.master_id)  # e quem é o dono dela sabe o que falta
    assert "WhatsApp" in avisos and "E-mails de campanha esperando" in avisos
    assert len(re.findall("do Grupo Certy", avisos)) >= 2, avisos


def test_ela_sai_pelo_numero_e_pela_caixa_que_a_marca_compartilhou_com_ele(na_fila, marcas):
    for tabela, qual in ((ConexaoWhatsApp, marcas.numero), (ContaEmail, marcas.caixa)):
        na_fila.db.get(tabela, qual).compartilhada_com = json.dumps([marcas.master_id])
    na_fila.rodar()
    assert (na_fila.zap.status, na_fila.email.status) == ("feita", "feita")
    zap = na_fila.db.execute(select(Mensagem).where(Mensagem.tarefa_id == na_fila.zap.id)).scalar_one()
    assert zap.conexao == marcas.numero
    email, = na_fila.emails
    assert email.caixa == f"email:{marcas.caixa}"
    for texto in (zap.corpo, email.texto):  # montada antes desta regra, com o nome da MS: sai com o da marca
        assert "Grupo Certy" in texto and not DA_MS.search(texto)


def test_o_numero_escolhido_na_campanha_tambem_tem_de_ser_da_marca(na_fila, marcas):
    na_fila.camp.conexao_id = "principal"
    na_fila.rodar()
    assert na_fila.zap.status == "pendente"


def test_a_campanha_da_ms_continua_saindo_pelo_que_e_dele(na_fila, marcas):
    na_fila.camp.tenant_id = na_fila.lead.tenant_id = marcas.ms
    for t in (na_fila.zap, na_fila.email):
        t.tenant_id = marcas.ms
    na_fila.rodar()
    assert (na_fila.zap.status, na_fila.email.status) == ("feita", "feita")
    assert na_fila.emails[0].caixa == "email:principal" and "MS Certificação Digital" in na_fila.emails[0].texto


def test_o_email_que_ele_cadastra_dentro_da_marca_e_dela(cliente, marcas):
    """O Admin Master pode ter um e-mail em cada marca: o domínio pedido, o nome que o lead vê e as campanhas em que ele
    entra são os da marca em que foi cadastrado."""
    with sessao() as db:
        dominio = {ar: marca.da_ar(db, ar)["dominio_email"] or "exemplo.com.br" for ar in (marcas.ms, marcas.certy)}
        antes = db.execute(select(func.max(ContaEmail.id))).scalar()

    def cadastrar(ar: int) -> int:
        pagina = cliente.get("/email").text
        nome = re.search(r'name="nome_remetente"[^>]*value="([^"]*)"', pagina).group(1)
        endereco = f"maria.dentro@{dominio[ar]}"
        r = cliente.post("/email/minha", data={"csrf": csrf_de(pagina), "endereco": endereco, "nome_remetente": "",
                                               "senha": "abcdefghijklmnop"})
        assert f"E-mail salvo: {endereco}" in r.text
        with sessao() as db:
            conta = db.execute(select(ContaEmail).where(ContaEmail.endereco == endereco)).scalar_one()
            assert (conta.tenant_id, conta.nome_remetente) == (ar, nome)
            assert nome == f"Maria Admin | {marca.da_ar(db, ar)['nome']}"
            assert not conta.dominio_livre  # é do domínio da marca: não precisa da permissão de outro domínio
            return conta.id

    try:
        da_ms = cadastrar(marcas.ms)  # fora das marcas ele conta como MS
        with _dentro(cliente, marcas.certy):
            do_certy = cadastrar(marcas.certy)
        assert f'value="maria.dentro@{dominio[marcas.ms]}"' in cliente.get("/email").text  # fora: o e-mail dele da MS
        with sessao() as db:
            master = db.get(Usuario, marcas.master_id)
            for ar, conta in ((marcas.ms, da_ms), (marcas.certy, do_certy)):
                assert contas_email.para_enviar(db, master, ar).id == conta
    finally:
        with sessao() as db:
            db.execute(delete(ContaEmail).where(ContaEmail.id > antes))


def test_o_lead_do_admin_master_fora_de_campanha_segue_a_marca_do_lead(na_fila, marcas):
    """Enviar pela ficha do lead, sem campanha: vale a marca do lead."""
    with pytest.raises(sdr.EnvioRecusado, match="Grupo Certy"):
        sdr.enviar_whatsapp_conectado(na_fila.db, "Olá!", na_fila.db.get(Usuario, marcas.master_id), lead=na_fila.lead)


# ---------------------------------------------------------------- a resposta e o SAIR do que já saiu pela outra marca
def _ja_recebeu(marcas, n: int, telefone: str, nas_duas: bool = False) -> SimpleNamespace:
    """O lead do Grupo Certy que recebeu um WhatsApp pelo número principal, da MS (campanha de antes desta regra)."""
    with sessao() as db:
        da_ms = _lead(db, marcas.ms_vendedora.id, marcas.ms, n, f"Contabil Dentro {n}", telefone).id if nas_duas else None
        lead = _lead(db, marcas.master_id, marcas.certy, n, f"Contabil Dentro {n}", telefone)
        lead.status = "Contatado"
        saiu = mensagens.registrar(db, lead.id, "whatsapp", "Olá! Faz sentido conversarmos?", None,
                                   modo="whatsapp-leads", status="enviada")
        saiu.conexao = "principal"
        return SimpleNamespace(id=lead.id, da_ms=da_ms)


@pytest.mark.parametrize("n, nas_duas", [(45, False), (46, True)])
def test_a_resposta_chega_ao_lead_que_recebeu_a_mensagem(cliente, marcas, monkeypatch, n, nas_duas):
    _como_no_servidor(monkeypatch)
    telefone = f"819677200{n}"
    lead = _ja_recebeu(marcas, n, telefone, nas_duas)
    _ligados(cliente, "principal", marcas.numero)
    assert _chegou(cliente, telefone, "Tenho interesse, como funciona?", "principal")["respostas"] == 1
    with sessao() as db:
        recebidas = db.execute(select(Mensagem.lead_id).where(Mensagem.status == "recebida",
                                                              Mensagem.lead_id.in_([lead.id, lead.da_ms]))).scalars().all()
        assert recebidas == [lead.id]
        op = db.execute(select(Oportunidade).where(Oportunidade.lead_id == lead.id)).scalars().one()
        assert op.tenant_id == marcas.certy
    # a IA não responde em nome do Grupo Certy pelo número da MS: quem continua é a equipe, avisada
    assert not [e for e in _ligados(cliente, "principal", marcas.numero) if e["telefone"].endswith(telefone[2:])]


@pytest.mark.parametrize("n, nas_duas", [(47, False), (48, True)])
def test_o_sair_vale_para_o_lead_que_recebeu_a_mensagem(cliente, marcas, monkeypatch, n, nas_duas):
    _como_no_servidor(monkeypatch)
    telefone = f"819677200{n}"
    lead = _ja_recebeu(marcas, n, telefone, nas_duas)
    with sessao() as db:
        db.add(Tarefa(tipo="prospeccao", lead_id=lead.id, canal="email", data=date.today() + timedelta(days=3),
                      hora="10:00", status="pendente", mensagem="Olá"))
    _chegou(cliente, telefone, "SAIR", "principal")
    with sessao() as db:
        assert db.get(Lead, lead.id).opt_out
        assert db.execute(select(Tarefa.status).where(Tarefa.lead_id == lead.id)).scalars().all() == ["cancelada"]
        if nas_duas:  # pediu ao número da MS: para também o que é da MS
            assert db.get(Lead, lead.da_ms).opt_out


def test_o_sair_do_numero_da_marca_nao_mexe_na_outra(cliente, marcas, monkeypatch):
    """Continua valendo: o SAIR é só da marca do número que recebeu o pedido (decisão de 05/12/2026)."""
    _como_no_servidor(monkeypatch)
    with sessao() as db:
        da_ms = _lead(db, marcas.ms_vendedora.id, marcas.ms, 49, "Contabil Dentro 49", "81967720049").id
        do_certy = _lead(db, marcas.certy_admin.id, marcas.certy, 49, "Contabil Dentro 49", "81967720049").id
        for lead_id, conexao in ((da_ms, "principal"), (do_certy, marcas.numero)):
            mensagens.registrar(db, lead_id, "whatsapp", "Olá!", None, modo="whatsapp-leads",
                                status="enviada").conexao = conexao
    _chegou(cliente, "81967720049", "SAIR", marcas.numero)
    with sessao() as db:
        assert db.get(Lead, do_certy).opt_out and not db.get(Lead, da_ms).opt_out


def test_a_resposta_automatica_por_email_so_sai_por_uma_caixa_da_marca(na_fila, marcas):
    db, lead = na_fila.db, na_fila.lead
    analise = {"resposta_sugerida": "Obrigada pelo retorno! Vou passar para o time comercial."}
    lead.email = "dono@dentro.exemplo.com.br"
    db.flush()
    assert not rotinas.responder_automaticamente(db, lead, "email", analise)  # chegou na caixa principal, da MS
    assert not na_fila.emails
    assert rotinas.responder_automaticamente(db, lead, "email", analise, conta_email=db.get(ContaEmail, marcas.caixa))
    email, = na_fila.emails
    assert email.caixa == f"email:{marcas.caixa}" and not DA_MS.search(email.texto)


# ---------------------------------------------------------------- a campanha passa para uma pessoa da marca
def test_a_campanha_do_admin_master_passa_para_uma_pessoa_da_marca(cliente, marcas, monkeypatch):
    """O que falta sair passa a ser assinado por ela e a sair pelo número e pela caixa dela."""
    _como_no_servidor(monkeypatch)
    _ligados(cliente, "principal", marcas.numero)
    ola = "Olá! Sou Maria, do Grupo Certy, e estamos ampliando a rede."
    with sessao() as db:
        camp = Campanha(nome="Campanha de Dentro que Passa", usuario_id=marcas.master_id, tenant_id=marcas.certy,
                        status="pausada", canais="whatsapp", conexao_id="principal", aprovado_em=agora())
        db.add(camp)
        db.flush()
        leads = {}
        for n, (chave, dono) in enumerate({"nova": marcas.master_id, "ja_recebeu": marcas.master_id,
                                           "de_outro": marcas.certy_vendedor.id}.items(), start=55):
            lead = leads[chave] = _lead(db, dono, marcas.certy, n, f"Contabil Dentro {n}", f"819677200{n}")
            lead.reservado_por_id, lead.reservado_ate = dono, agora() + timedelta(days=30)
            db.add(Tarefa(tipo="prospeccao", lead_id=lead.id, campanha_id=camp.id, canal="whatsapp", usuario_id=dono,
                          data=date.today() + timedelta(days=3), hora="10:00", status="pendente", mensagem=ola,
                          mensagem_whatsapp=ola, mensagem_email=f"{ola}\n\nMaria\nGrupo Certy"))
        leads["ja_recebeu"].contatado_em = agora()
        db.flush()
        cid, ids = camp.id, {chave: lead.id for chave, lead in leads.items()}
    caminho = f"/campanhas/{cid}/passar-campanha"

    def situacao() -> dict:
        with sessao() as db:
            camp = db.get(Campanha, cid)
            toques = {t.lead_id: t for t in db.execute(select(Tarefa).where(Tarefa.campanha_id == cid)).scalars()}
            return {"dono": camp.usuario_id, "numero": camp.conexao_id} | {
                chave: (db.get(Lead, i).vendedor_id, db.get(Lead, i).reservado_por_id, toques[i].usuario_id,
                        toques[i].mensagem, toques[i].mensagem_email) for chave, i in ids.items()}

    antes = situacao()
    with _dentro(cliente, marcas.certy) as csrf:
        tela = cliente.get(f"/campanhas/{cid}").text
        opcoes = tela.split(f'action="{caminho}"')[1].split("</form>")[0]
        assert marcas.certy_admin.nome in opcoes and marcas.certy_vendedor.nome in opcoes
        assert marcas.ms_admin.nome not in opcoes
        for de_fora in (marcas.ms_admin.id, marcas.master_id, ""):  # só uma pessoa da marca
            cliente.post(caminho, data={"csrf": csrf, "dono_id": de_fora})
            assert situacao() == antes
        r = cliente.post(caminho, data={"csrf": csrf, "dono_id": marcas.certy_admin.id})
        assert marcas.certy_admin.nome in r.text and f'action="{caminho}"' not in r.text  # passou: não pede mais
    tais = marcas.certy_admin.id
    texto = ola.replace("Maria", "Tais")
    da_tais = (tais, tais, tais, texto, f"{texto}\n\nTais\nGrupo Certy")
    assert situacao() == {"dono": tais, "numero": "", "nova": da_tais, "ja_recebeu": da_tais,
                          "de_outro": antes["de_outro"]}  # a empresa de outra pessoa da equipe continua com ela
    with sessao() as db:
        for chave in ("nova", "ja_recebeu"):
            toque = db.execute(select(Tarefa).where(Tarefa.lead_id == ids[chave])).scalars().one()
            assert conexoes.do_envio(db, db.get(Lead, ids[chave]), None, toque) == marcas.numero


# ---------------------------------------------------------------- 2. a montagem usa as configurações da marca
SO_O_CONTATO = json.dumps({"contato": 77} | {c: 0 for c in (
    "aderencia", "recorrente", "atende_empresas", "clientes", "tamanho", "presenca_digital", "indicacao",
    "programa_parceiros", "volume", "capacidade_comercial", "interesse")})


def test_a_montagem_usa_as_configuracoes_da_marca(marcas, monkeypatch):
    _como_no_servidor(monkeypatch)
    with _configuracoes(marcas.certy, whatsapp_convite=("31988887777", "81900000001"), score_pesos=(SO_O_CONTATO, "{}")):
        cid = _campanha(marcas, 51, marcas.certy_admin.id, cadencia="Convite por e-mail", canais="email")
        with sessao() as db:
            toques = db.execute(select(Tarefa).where(Tarefa.campanha_id == cid).order_by(Tarefa.data)).scalars().all()
            convite = next(t for t in toques if t.angulo == "convite")
            assert "5531988887777" in convite.mensagem and "81900000001" not in convite.mensagem
            assert toques[0].lead.score == 77


def test_a_marca_sem_numero_para_o_convite_nao_leva_o_da_plataforma(marcas, monkeypatch):
    _como_no_servidor(monkeypatch)
    with _configuracoes(marcas.certy, whatsapp_convite=("", "81900000001")):
        textos = _textos(_campanha(marcas, 52, marcas.certy_admin.id, cadencia="Convite por e-mail", canais="email"))
    assert textos and not [t for t in textos if "wa.me" in t or "81900000001" in t]


def test_a_busca_de_empresas_usa_as_configuracoes_da_marca(marcas, monkeypatch):
    with sessao() as db:
        busca = Busca(cidade="Recife", estado="PE", quantidade=10, fontes="receita", enriquecer=False,
                      usuario_id=marcas.certy_admin.id)
        db.add(busca)
        db.flush()
        assert busca.tenant_id == marcas.certy
        bid = busca.id
    monkeypatch.setattr("app.bases_importadas.buscar", lambda *a, **k: [
        _empresa(53, "Contabil Dentro 53") | {"origem": "Lista de teste"}])
    monkeypatch.setattr(prospeccao, "_etapa_sem_site", lambda *a: True)
    with _configuracoes(marcas.certy, score_pesos=(SO_O_CONTATO, "{}")):
        prospeccao.executar_busca(bid)
    with sessao() as db:
        lead = db.execute(select(Lead).where(Lead.busca_id == bid)).scalar_one()
        assert (lead.tenant_id, lead.score) == (marcas.certy, 77)


# ---------------------------------------------------------------- 3. o que é da plataforma só muda fora das marcas
def _do_papel(quem) -> dict[str, str]:
    """O que o papel de `quem` libera para ela, como o sistema calcula na tela."""
    with sessao() as db:
        u = db.get(Usuario, quem.id)
        isolamento.ligar(db, u)
        return dict(autorizacao._calcular(db, u)[0])


def _campos(tela: str, formulario: str) -> list[tuple[str, str]]:
    """Os campos do formulário como o navegador manda (marcados e escolhidos), para salvar sem mudar nada."""
    dentro = tela.split(f'action="{formulario}"')[1].split("</form>")[0]
    campos = re.findall(r'<input type="(?:hidden|text)" name="([\w.]+)" value="([^"]*)"', dentro)
    campos += re.findall(r'<input type="checkbox" name="([\w.]+)" value="([^"]*)" checked', dentro)
    for nome, opcoes in re.findall(r'<select name="([\w.]+)"[^>]*>(.*?)</select>', dentro, flags=re.S):
        campos += [(nome, v) for v in re.findall(r'<option value="([^"]*)" selected', opcoes)]
    return campos


def _mandar(c, caminho: str, campos: list[tuple[str, str]]):
    dados: dict = {}
    for nome, valor in campos:
        dados.setdefault(nome, []).append(valor)
    return c.post(caminho, data=dados)


def test_o_papel_do_sistema_salvo_dentro_de_uma_marca_nao_muda_o_das_outras(cliente, marcas):
    with sessao() as db:
        papel = db.execute(select(Papel).where(Papel.codigo == "vendedor")).scalar_one()
        assert papel.tenant_id is None
        caminho, linhas = f"/permissoes/papel/{papel.id}", select(
            PermissaoPapel.permissao, PermissaoPapel.escopo, PermissaoPapel.tenant_id).where(
            PermissaoPapel.papel_id == papel.id)
        antes = sorted(db.execute(linhas).all(), key=str)
    da_ms, do_certy = _do_papel(marcas.ms_vendedora), _do_papel(marcas.certy_vendedor)
    assert da_ms.get("leads.ver") and do_certy.get("leads.ver")
    with _dentro(cliente, marcas.certy):
        r = _mandar(cliente, caminho, _campos(cliente.get("/permissoes?papel=vendedor").text, caminho))
        assert r.status_code == 200
    try:
        assert _do_papel(marcas.ms_vendedora) == da_ms and _do_papel(marcas.certy_vendedor) == do_certy
        with sessao() as db:
            assert sorted(db.execute(linhas).all(), key=str) == antes
        assert "saia da marca" in r.text  # e a tela diz o que fazer
        # fora das marcas ele continua mudando
        r = _mandar(cliente, caminho, _campos(cliente.get("/permissoes?papel=vendedor").text, caminho))
        assert "saia da marca" not in r.text
        assert _do_papel(marcas.ms_vendedora) == da_ms and _do_papel(marcas.certy_vendedor) == do_certy
    finally:  # se o papel ficou mexido, os outros testes não herdam o estrago
        with sessao() as db:
            db.execute(update(PermissaoPapel).values(tenant_id=None).where(PermissaoPapel.papel_id.in_(
                select(Papel.id).where(Papel.tenant_id.is_(None)))))


def _foto_da_cadencia(cid: int) -> list:
    with sessao() as db:
        return [(p.dia, p.canal, p.angulo, p.tenant_id) for p in db.execute(
            select(PassoCadencia).where(PassoCadencia.cadencia_id == cid).order_by(PassoCadencia.id)).scalars()]


def test_a_cadencia_da_plataforma_salva_dentro_de_uma_marca_nao_muda_a_das_outras(cliente, marcas):
    with sessao() as db:
        cad = Cadencia(nome="Cadência de Dentro", descricao="Da plataforma", ativa=True, passos=[
            PassoCadencia(dia=1, canal="email", acao="Primeiro contato", angulo="apresentacao", hora="09:00"),
            PassoCadencia(dia=4, canal="whatsapp", acao="Retomada", angulo="praticidade", hora="10:00")])
        db.add(cad)
        db.flush()
        assert cad.tenant_id is None
        cid = cad.id
    antes = _foto_da_cadencia(cid)
    assert len(antes) == 2 and {ar for *_x, ar in antes} == {None}
    passos = {"nome": "Cadência de Dentro", "descricao": "Da plataforma", "ativa": "on", "dia": ["1", "4"],
              "canal": ["email", "whatsapp"], "acao": ["Primeiro contato", "Retomada"], "template_id": ["", ""],
              "hora": ["09:00", "10:00"], "angulo": ["apresentacao", "praticidade"]}
    try:
        with _dentro(cliente, marcas.certy) as csrf:
            r = cliente.post(f"/cadencias/{cid}", data=passos | {"csrf": csrf})
        assert _foto_da_cadencia(cid) == antes and "saia da marca" in r.text
        with sessao() as db:  # a equipe da MS continua vendo os dois toques
            isolamento.ligar(db, db.get(Usuario, marcas.ms_admin.id))
            assert len(db.get(Cadencia, cid).passos) == 2
        # fora das marcas ele muda, e os passos novos continuam da plataforma
        r = cliente.post(f"/cadencias/{cid}", data=passos | {
            "csrf": csrf_de(cliente.get("/minha-conta").text), "dia": ["1", "6"]})
        assert [(dia, ar) for dia, _c, _a, ar in _foto_da_cadencia(cid)] == [(1, None), (6, None)]
    finally:
        with sessao() as db:
            db.delete(db.get(Cadencia, cid))


def test_os_filhos_do_que_e_da_marca_nascem_nela_mesmo_fora_das_marcas(cliente, marcas):
    """O papel e a cadência de uma marca, mexidos pelo Admin Master fora das marcas: as linhas continuam dela."""
    with sessao() as db:
        papel = Papel(codigo="dentro-certy", nome="Papel de Dentro do Certy", tenant_id=marcas.certy)
        cad = Cadencia(nome="Cadência de Dentro do Certy", ativa=True, tenant_id=marcas.certy)
        db.add_all([papel, cad])
        db.flush()
        pid, cid = papel.id, cad.id
    csrf = csrf_de(cliente.get("/minha-conta").text)
    try:
        cliente.post(f"/permissoes/papel/{pid}", data={"csrf": csrf, "nome": "Papel de Dentro do Certy",
                                                       "p__leads.ver": "tudo"})
        cliente.post(f"/cadencias/{cid}", data={
            "csrf": csrf, "nome": "Cadência de Dentro do Certy", "descricao": "", "ativa": "on", "dia": ["1"],
            "canal": ["email"], "acao": ["Contato"], "template_id": [""], "hora": ["09:00"], "angulo": [""]})
        with sessao() as db:
            do_papel = db.execute(select(PermissaoPapel).where(PermissaoPapel.papel_id == pid)).scalars().all()
            assert [(p.permissao, p.tenant_id) for p in do_papel] == [("leads.ver", marcas.certy)]
        assert [ar for *_x, ar in _foto_da_cadencia(cid)] == [marcas.certy]
    finally:
        with sessao() as db:
            db.execute(delete(PermissaoPapel).where(PermissaoPapel.papel_id == pid))
            db.delete(db.get(Papel, pid))
            db.delete(db.get(Cadencia, cid))


def test_o_modelo_da_plataforma_salvo_dentro_de_uma_marca_nao_muda_o_texto_das_outras(cliente, marcas):
    corpo = "Olá, {{nome}}! Sou {{vendedor}}, da MS Certificação Digital. Vamos conversar?"
    with sessao() as db:
        modelo = Template(nome="Modelo de Dentro", canal="email", assunto="Parceria com a MS", corpo=corpo, ativo=True)
        db.add(modelo)
        db.flush()
        assert modelo.tenant_id is None
        tid = modelo.id
    caminho = f"/templates/{tid}"

    def salvar():
        tela = cliente.get(caminho).text
        texto = re.search(r'<textarea name="corpo"[^>]*>(.*?)</textarea>', tela, flags=re.S).group(1)
        assunto = re.search(r'name="assunto" value="([^"]*)"', tela).group(1)
        return texto, cliente.post(caminho, data={"csrf": csrf_de(tela), "nome": "Modelo de Dentro", "canal": "email",
                                                  "assunto": assunto, "corpo": texto, "nome_meta": "", "ativo": "on"})

    try:
        with _dentro(cliente, marcas.certy):
            texto, r = salvar()
            assert "Grupo Certy" in texto  # a tela mostra como ele sai na marca, só para ver
            previa = r.text.split("Prévia (lead de exemplo)")[1].split("</div>")[0]
            assert "Sou Maria, do Grupo Certy" in previa and not DA_MS.search(previa)
        with sessao() as db:
            modelo = db.get(Template, tid)
            assert (modelo.assunto, modelo.corpo) == ("Parceria com a MS", corpo)
            assert "Sou Ana, da MS Certificação Digital" in mensagens.montar(
                db, modelo, None, db.get(Usuario, marcas.ms_admin.id))[1]
        assert "saia da marca" in r.text
        texto, r = salvar()  # fora das marcas ele muda (e vê o texto como foi escrito)
        assert texto == corpo and "saia da marca" not in r.text
    finally:
        with sessao() as db:
            db.delete(db.get(Template, tid))


def test_o_que_ja_estava_separado_volta_a_ser_da_plataforma_na_publicacao(marcas):
    """O papel e a cadência da plataforma que foram salvos dentro de uma marca antes desta regra: as linhas voltam a
    valer para todas, sem repetir nenhuma e sem tirar o acesso de ninguém. Pode rodar de novo."""
    assert "dados:linhas-da-plataforma" in banco.AJUSTES_DE_DADOS
    with sessao() as db:
        papel = Papel(codigo="dentro-plataforma", nome="Papel de Dentro da Plataforma")
        cad = Cadencia(nome="Cadência de Dentro da Plataforma", ativa=True)
        db.add_all([papel, cad])
        db.flush()
        assert papel.tenant_id is None and cad.tenant_id is None
        db.add_all([PermissaoPapel(papel_id=papel.id, permissao="leads.ver", escopo="proprios"),
                    PermissaoPapel(papel_id=papel.id, permissao="agenda.ver", escopo="tudo")])
        antigo = PassoCadencia(cadencia_id=cad.id, dia=1, canal="email", acao="Antigo")
        db.add(antigo)
        db.flush()
        # salvos dentro do Grupo Certy: as linhas gravadas por último ficaram com a marca
        for permissao, escopo in (("leads.ver", "tudo"), ("campanhas.ver", "tudo")):
            db.add(PermissaoPapel(papel_id=papel.id, permissao=permissao, escopo=escopo))
        db.add_all([PassoCadencia(cadencia_id=cad.id, dia=1, canal="email", acao="Novo 1"),
                    PassoCadencia(cadencia_id=cad.id, dia=5, canal="whatsapp", acao="Novo 2")])
        db.flush()
        db.execute(update(PermissaoPapel).where(PermissaoPapel.papel_id == papel.id, PermissaoPapel.id > (
            select(func.min(PermissaoPapel.id)).where(PermissaoPapel.papel_id == papel.id).scalar_subquery()) + 1)
            .values(tenant_id=marcas.certy))
        db.execute(update(PassoCadencia).where(PassoCadencia.cadencia_id == cad.id, PassoCadencia.id > antigo.id)
                   .values(tenant_id=marcas.certy))
        toque = Tarefa(tipo="prospeccao", canal="email", data=date.today(), status="feita", passo_id=antigo.id,
                       lead_id=_lead(db, marcas.certy_admin.id, marcas.certy, 54, "Contabil Dentro 54",
                                     "81967720054").id)
        db.add(toque)
        db.flush()
        db.expire_all()
        for _ in range(2):
            banco.devolver_linhas_da_plataforma(db)
            db.flush()
            db.expire_all()
            linhas = db.execute(select(PermissaoPapel).where(PermissaoPapel.papel_id == papel.id)).scalars().all()
            assert sorted((p.permissao, p.escopo, p.tenant_id) for p in linhas) == [
                ("agenda.ver", "tudo", None), ("campanhas.ver", "tudo", None), ("leads.ver", "tudo", None)]
            passos = db.execute(select(PassoCadencia).where(PassoCadencia.cadencia_id == cad.id)
                                .order_by(PassoCadencia.id)).scalars().all()
            assert [(p.dia, p.acao, p.tenant_id) for p in passos] == [(1, "Novo 1", None), (5, "Novo 2", None)]
            assert toque.passo_id is None
        db.rollback()


def test_a_cadencia_da_marca_com_o_nome_de_uma_da_plataforma_fica(marcas):
    """A limpeza das cadências repetidas (roda na publicação) só junta as da mesma marca: a cópia que uma marca fez de
    uma cadência da plataforma, com o mesmo nome, é dela."""
    from app.modelos import _remover_cadencias_repetidas

    with sessao() as db:
        _remover_cadencias_repetidas(db)
        da_plataforma, da_marca, repetida = (Cadencia(nome="Cadência Copiada", tenant_id=ar)
                                             for ar in (None, marcas.certy, marcas.certy))
        for cad in (da_plataforma, da_marca, repetida):
            db.add(cad)
            db.flush()
        assert _remover_cadencias_repetidas(db) == 1
        ficaram = db.execute(select(Cadencia.id).where(Cadencia.nome == "Cadência Copiada")).scalars().all()
        assert sorted(ficaram) == [da_plataforma.id, da_marca.id]
        db.rollback()
