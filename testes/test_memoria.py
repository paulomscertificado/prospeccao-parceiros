"""Memória comercial dos leads (app/memoria.py; pedido da Maria em 23/12/2026): o que a IA lê da conversa, o que o código
aceita, o retorno que vira tarefa, a fila com limite por marca, quem vê o quê e a LGPD. A IA aqui é de mentira."""
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select, update

from app import agente_ia, config, leads_servico, memoria, reservas, rotinas, score, sdr
from app.banco import agora, gravar_config, gravar_config_da_ar, sessao, usar_config_da_ar
from app.modelos import (Campanha, Certificado, ConexaoWhatsApp, Configuracao, ConfiguracaoAR, Historico, Lead,
                         MemoriaLead, Mensagem, MensagemOficial, MensagemWhatsApp, Oportunidade, Parceiro, Tarefa, Tenant,
                         Trava, UsoMemoria, Usuario)
from app.rotas import sdr as rotas_sdr
from app.seguranca import resumir_senha
from conftest import SENHA, csrf_de
from test_agente import _logar

NOME = "Memorável"  # todo lead, campanha e pessoa deste arquivo tem este nome: a faxina procura por ele
DE_OUTRO = "lead de outro arquivo de testes"
VAZIO = {"resumo": "Conversa sobre certificados.", "assunto": "certificados", "intencao": "interesse",
         "sentimento": "positivo", "interesse": "medio", "urgencia": "nao_informada", "tom": "informal", "fatos": [],
         "produtos": [], "objecoes": [], "retorno": None, "acao": "responder", "acao_texto": "Responder a pergunta dele.",
         "acao_motivo": "Ele perguntou.", "mensagem": ""}


@pytest.fixture(scope="module")
def marcas(cliente, request):  # também é de test_memoria_telas.py, no mesmo banco: o e-mail leva o nome do arquivo
    with sessao() as db:
        gente = {}
        for chave, perfil, empresa in (("ms_admin", "admin", "MS Certificação Digital"),
                                       ("ms_vendedora", "vendedor", "MS Certificação Digital"),
                                       ("certy_admin", "admin", "Grupo Certy")):
            u = Usuario(nome=f"{NOME} {chave}", email=f"{chave}.{request.module.__name__}@exemplo.com.br", perfil=perfil, empresa_nome=empresa,
                        senha_hash=resumir_senha(SENHA))
            db.add(u)
            db.flush()
            gente[chave] = SimpleNamespace(id=u.id, email=u.email, nome=u.nome, ar=u.tenant_id)
        # as respostas que os outros arquivos deixaram no banco não entram na fila daqui: contam como já lidas
        for lead_id, ar in db.execute(select(Lead.id, Lead.tenant_id).where(
                Lead.id.in_(select(Mensagem.lead_id).where(Mensagem.direcao == "entrada")),
                Lead.id.not_in(select(MemoriaLead.lead_id)))).all():
            db.add(MemoriaLead(lead_id=lead_id, tenant_id=ar, resumo=DE_OUTRO, lida_ate=agora() + timedelta(days=365)))
    assert gente["ms_admin"].ar != gente["certy_admin"].ar
    yield SimpleNamespace(**gente, ms=gente["ms_admin"].ar, certy=gente["certy_admin"].ar)
    with sessao() as db:
        db.execute(update(Usuario).where(Usuario.nome.startswith(NOME)).values(ativo=False))
        db.execute(delete(MemoriaLead).where(MemoriaLead.resumo == DE_OUTRO))


@pytest.fixture(autouse=True)
def _limpo(marcas):
    """O banco é um só para a rodada inteira: cada teste começa e termina sem nada deste arquivo."""
    def limpar():
        with sessao() as db:
            leads = select(Lead.id).where(Lead.empresa.startswith(NOME) | Lead.observacoes.startswith(NOME)
                                          | Lead.empresa.startswith("Lead anonimizado"))
            for tabela in (MemoriaLead, Mensagem, MensagemOficial, Tarefa, Historico, Oportunidade):
                db.execute(delete(tabela).where(tabela.lead_id.in_(leads)).execution_options(synchronize_session=False))
            db.execute(delete(MensagemWhatsApp).where(MensagemWhatsApp.nome == NOME))
            db.execute(delete(Certificado).where(Certificado.cliente_nome == NOME))
            db.execute(update(Lead).where(Lead.id.in_(leads)).values(parceiro_id=None).execution_options(
                synchronize_session=False))
            db.execute(delete(Parceiro).where(Parceiro.escritorio.startswith(NOME)))
            db.execute(delete(Lead).where(Lead.id.in_(leads)).execution_options(synchronize_session=False))
            db.execute(delete(Campanha).where(Campanha.nome.startswith(NOME)))
            db.execute(delete(ConexaoWhatsApp).where(ConexaoWhatsApp.id.like("memoria-%")))
            db.execute(delete(UsoMemoria))
            for tabela in (Configuracao, ConfiguracaoAR):
                db.execute(delete(tabela).where(tabela.chave.in_(
                    ["agente_limite_memoria", "modulo_agente", memoria.PAUSADA, "guarda_conversas_meses"])))
            db.execute(delete(Trava).where(Trava.nome == memoria.TRAVA))
    limpar()
    yield
    limpar()


@pytest.fixture()
def robo(monkeypatch):
    """A IA de mentira: responde com `resposta` (ou o erro) e guarda os pedidos."""
    falsa = SimpleNamespace(resposta=dict(VAZIO), pedidos=[], avisos=[], voltou=[])

    def ler_em_json(instrucoes, pedido, esquema, uso):
        falsa.pedidos.append(json.loads(pedido))
        uso.entrada, uso.saida, uso.custo = uso.entrada + 3000, uso.saida + 800, uso.custo + 28000
        resposta = falsa.resposta(falsa.pedidos[-1]) if callable(falsa.resposta) else falsa.resposta
        if isinstance(resposta, Exception):
            raise resposta
        assert set(resposta) == set(esquema["required"])
        return json.loads(json.dumps(resposta))

    monkeypatch.setattr(config, "AGENTE_API_KEY", "chave-de-teste")
    monkeypatch.setattr(agente_ia, "ler_em_json", ler_em_json)
    monkeypatch.setattr(memoria.alertas, "falhou",
                        lambda rotina, erro: rotina == "memoria_ia" and falsa.avisos.append(str(erro)))
    monkeypatch.setattr(memoria.alertas, "funcionou", lambda rotina: rotina == "memoria_ia" and falsa.voltou.append(1))
    return falsa


def _responde(robo, **campos):
    robo.resposta = {**VAZIO, **campos}


def _lead(ar, dono=None, fone="", **campos) -> int:
    with sessao() as db:
        lead = Lead(empresa=f"{NOME} Contabilidade", responsavel="João Lima", tenant_id=ar, vendedor_id=dono, whatsapp=fone,
                    chave_whatsapp=fone, status="Respondeu", observacoes=NOME,
                    respondeu_em=agora() - timedelta(hours=1), **campos)
        db.add(lead)
        db.flush()
        return lead.id


def _msg(lead_id, texto, dele=True, ha=60, **campos) -> datetime:
    """Uma mensagem do sistema, `ha` minutos atrás."""
    quando = campos.pop("quando", None) or agora() - timedelta(minutes=ha)
    with sessao() as db:
        lead = db.get(Lead, lead_id)
        db.add(Mensagem(lead_id=lead_id, tenant_id=campos.pop("ar", lead.tenant_id), canal=campos.pop("canal", "whatsapp"),
                        corpo=texto, status=campos.pop("status", "recebida" if dele else "enviada"),
                        direcao="entrada" if dele else "saida", criado_em=quando, **campos))
    return quando


_id_wl = iter(range(880_000_000, 880_100_000))


def _wl(ar, fone, texto, dele=False, ha=60, conexao="principal", origem="celular", **campos) -> int:
    """Uma mensagem da cópia das conversas do WhatsApp (o que a equipe escreve no celular só existe nela)."""
    with sessao() as db:
        n = next(_id_wl)
        db.add(MensagemWhatsApp(id_wl=n, telefone=fone, conexao=conexao, nome=NOME, texto=texto, tenant_id=ar,
                                direcao="entrada" if dele else "saida", status="recebida" if dele else "enviada",
                                origem="" if dele else origem, criado_em=agora() - timedelta(minutes=ha), **campos))
        return n


def _campanha(ar, dono, **campos) -> int:
    with sessao() as db:
        camp = Campanha(nome=f"{NOME} campanha", usuario_id=dono, status="ativa", tipo="parceiros", tenant_id=ar, **campos)
        db.add(camp)
        db.flush()
        return camp.id


def _memoria(lead_id) -> MemoriaLead | None:
    with sessao() as db:
        m = db.execute(select(MemoriaLead).where(MemoriaLead.lead_id == lead_id)).scalars().first()
        if m is not None:
            db.expunge(m)
        return m


def _fatos(lead_id) -> dict:
    return {f["campo"]: f["valor"] for f in json.loads(_memoria(lead_id).fatos or "[]")}


def _retornos(lead_id) -> list[Tarefa]:
    with sessao() as db:
        tarefas = db.execute(select(Tarefa).where(Tarefa.lead_id == lead_id, Tarefa.angulo == memoria.RETORNO)
                             .order_by(Tarefa.id)).scalars().all()
        for t in tarefas:
            db.expunge(t)
        return tarefas


def _visao(lead_id, quem) -> dict:
    with sessao() as db:
        return memoria.visao(db, db.get(Usuario, quem), db.get(Lead, lead_id))


def _fato(campo, valor, frase, mensagem=1) -> dict:
    return {"campo": campo, "valor": valor, "frase": frase, "mensagem": mensagem}


# ---------------------------------------------------------------- a conversa
def test_a_conversa_junta_o_sistema_o_celular_e_o_numero_oficial_sem_repetir(marcas):
    fone = "81987001001"
    lead = _lead(marcas.ms, fone=fone)
    camp = _campanha(marcas.ms, marcas.ms_admin.id)
    _msg(lead, "Oi, João! Vocês usam certificado digital?", dele=False, ha=300, campanha_id=camp)
    _wl(marcas.ms, fone, "Oi, João! Vocês usam certificado digital?", ha=299, origem="sdr")  # o mesmo envio, na cópia
    _msg(lead, "Olá! A Exemplo Contabilidade agradece seu contato.", ha=298, modo="robo")
    _msg(lead, "Usamos sim, me liga no (81) 98877-1234", ha=200)
    _wl(marcas.ms, fone, "Usamos sim, me liga no (81) 98877-1234", dele=True, ha=200)
    _wl(marcas.ms, fone, "Combinado! Quantos clientes vocês atendem?", ha=150)                # a equipe, no celular
    _wl(marcas.ms, fone, "apagada", ha=140, apagada_em=agora())
    _msg(lead, "não saiu", dele=False, ha=130, status="falhou")
    _msg(lead, "só copiei", dele=False, ha=120, status="copiada")
    with sessao() as db:
        db.add(MensagemOficial(telefone=fone, direcao="saida", tipo="modelo", texto="Seu certificado vence em 5 dias",
                               status="lida", lead_id=lead, tenant_id=marcas.ms, criado_em=agora() - timedelta(minutes=90)))
        db.flush()
        falas = memoria.conversa(db, db.get(Lead, lead))
        assert [(f.de, f.texto) for f in falas] == [
            ("sistema", "Oi, João! Vocês usam certificado digital?"),
            ("lead", "Usamos sim, me liga no [telefone]") if "[telefone]" in falas[1].texto else ("lead", falas[1].texto),
            ("equipe", "Combinado! Quantos clientes vocês atendem?"),
            ("sistema", "Seu certificado vence em 5 dias")]
        assert "98877" not in falas[1].texto


def test_telefone_que_esta_em_dois_leads_da_marca_nao_traz_a_conversa_do_celular(marcas):
    fone = "81987001002"
    um, outro = _lead(marcas.ms, fone=fone), _lead(marcas.ms, fone=fone)
    _wl(marcas.ms, fone, "Com qual dos dois eu falei?", ha=30)
    with sessao() as db:
        assert memoria.conversa(db, db.get(Lead, um)) == []
        db.get(Lead, outro).anonimizado = True   # os dados dele foram apagados: a conversa ainda pode ser dele
        db.flush()
        assert memoria.conversa(db, db.get(Lead, um)) == []
        db.get(Lead, outro).chave_whatsapp = ""
        db.flush()
        assert len(memoria.conversa(db, db.get(Lead, um))) == 1


def test_a_conversa_e_so_da_marca_do_lead(marcas):
    fone = "81987001003"
    lead = _lead(marcas.ms, fone=fone)
    camp_certy = _campanha(marcas.certy, marcas.certy_admin.id)
    _msg(lead, "resposta para a MS", ha=50)
    _msg(lead, "envio da Certy com a ficha da MS", dele=False, ha=40, campanha_id=camp_certy)
    _wl(marcas.certy, fone, "conversa do celular da Certy", ha=30, conexao="memoria-certy")
    with sessao() as db:
        assert [f.texto for f in memoria.conversa(db, db.get(Lead, lead))] == ["resposta para a MS"]


# ---------------------------------------------------------------- o que entra na memória
def test_os_fatos_do_exemplo_entram_com_a_frase_dele(marcas, robo):
    lead = _lead(marcas.ms)
    frase = "Hoje usamos a empresa X e temos 20 certificados para renovar em março."
    _msg(lead, frase)
    _responde(robo, intencao="renovacao", urgencia="alta", produtos=["e-CNPJ A1", "  "], fatos=[
        _fato("fornecedor_atual", "empresa X", "usamos a Empresa X"),       # maiúscula e acento não contam
        _fato("quantidade_certificados", "20", "temos 20 certificados"),
        _fato("periodo", "março", "renovar em marco", 9),                    # errou o número da mensagem
        _fato("funcionarios", "8", "somos oito pessoas"),                    # ele não disse isso
        _fato("cargo", "sócio", "")])
    assert memoria.ler(lead)
    assert _fatos(lead) == {"fornecedor_atual": "empresa X", "quantidade_certificados": "20", "periodo": "março"}
    m = _memoria(lead)
    assert (m.intencao, m.urgencia, m.produtos, m.erros, m.pedida_em) == ("renovacao", "alta", '["e-CNPJ A1"]', 0, None)
    pedido = robo.pedidos[0]
    assert pedido["marca"] == "MS Certificação Digital" and pedido["mensagens"][0]["texto"] == frase
    assert "memoria" not in pedido and "corrigido_pela_equipe" not in pedido  # nada antes, nada para dizer


def test_a_frase_da_equipe_nao_prova_nada_sobre_o_lead(marcas, robo):
    lead = _lead(marcas.ms)
    _msg(lead, "Vocês têm uns 50 clientes, certo?", dele=False, ha=70, usuario_id=marcas.ms_admin.id)
    _msg(lead, "bom dia", ha=60)
    _responde(robo, fatos=[_fato("clientes", "50", "uns 50 clientes", 1)])
    memoria.ler(lead)
    assert _fatos(lead) == {}


def test_a_leitura_nova_completa_a_antiga_e_vale_o_que_ele_disse_por_ultimo(marcas, robo):
    lead = _lead(marcas.ms)
    _msg(lead, "Somos 8 pessoas aqui e usamos a empresa X", ha=600)
    _responde(robo, fatos=[_fato("funcionarios", "8", "Somos 8 pessoas"), _fato("fornecedor_atual", "empresa X", "empresa X")])
    memoria.ler(lead)
    _msg(lead, "Agora somos 12 pessoas", ha=60)
    _responde(robo, fatos=[_fato("funcionarios", "12", "somos 12 pessoas", 2)])
    memoria.ler(lead)
    assert _fatos(lead) == {"fornecedor_atual": "empresa X", "funcionarios": "12"}  # o que ela não repetiu continua
    assert robo.pedidos[1]["memoria"]["fatos"] == {"funcionarios": "8", "fornecedor_atual": "empresa X"}
    _responde(robo, fatos=[_fato("funcionarios", "8", "Somos 8 pessoas", 1)])  # leu de novo a mensagem velha
    memoria.ler(lead)
    assert _fatos(lead)["funcionarios"] == "12"


def test_a_correcao_da_equipe_vale_ate_o_lead_dizer_outra_coisa(marcas, robo):
    lead = _lead(marcas.ms)
    _msg(lead, "Atendo uns 30 clientes", ha=120)
    _responde(robo, fatos=[_fato("clientes", "30", "uns 30 clientes")])
    memoria.ler(lead)
    with sessao() as db:
        pessoa = db.get(Usuario, marcas.ms_admin.id)
        assert memoria.corrigir(db, db.get(Lead, lead), pessoa, "clientes", " 300 ") == "Clientes que atende"
        memoria.corrigir(db, db.get(Lead, lead), pessoa, "cargo", "Sócio, me ligue no 81988771234")
    memoria.ler(lead)  # a mesma mensagem de novo: a correção fica
    assert _fatos(lead)["clientes"] == "300" and "8771234" not in _fatos(lead)["cargo"]
    assert robo.pedidos[1]["corrigido_pela_equipe"]["clientes"] == "300"
    with sessao() as db:  # apagou: não volta da mesma mensagem
        memoria.corrigir(db, db.get(Lead, lead), db.get(Usuario, marcas.ms_admin.id), "clientes", "")
    memoria.ler(lead)
    assert _fatos(lead)["clientes"] == "" and "clientes" not in robo.pedidos[2].get("corrigido_pela_equipe", {})
    _msg(lead, "Na verdade são 45 clientes hoje", quando=agora() + timedelta(seconds=5))
    _responde(robo, fatos=[_fato("clientes", "45", "são 45 clientes", 2)])
    memoria.ler(lead)
    assert _fatos(lead)["clientes"] == "45"


def test_objecao_com_a_frase_dele_e_a_situacao_que_muda(marcas, robo):
    lead = _lead(marcas.ms)
    _msg(lead, "Já temos fornecedor, obrigado", ha=120)
    objecao = {"tipo": "fornecedor_atual", "frase": "Já temos fornecedor", "mensagem": 1, "situacao": "aberta",
               "abordagem": "nenhuma"}
    _responde(robo, intencao="fornecedor_atual", interesse="baixo", objecoes=[
        objecao, {**objecao, "tipo": "preco", "frase": "muito caro"}])  # esta ele não disse
    memoria.ler(lead)
    assert [(o["tipo"], o["situacao"]) for o in json.loads(_memoria(lead).objecoes)] == [("fornecedor_atual", "aberta")]
    assert _visao(lead, marcas.ms_admin.id)["etapa"]["codigo"] == "fornecedor_atual"
    _msg(lead, "Como segunda opção pode ser, me explica", ha=60)
    _responde(robo, interesse="medio", objecoes=[{**objecao, "situacao": "superada", "abordagem": "segunda_opcao"}])
    memoria.ler(lead)
    v = _visao(lead, marcas.ms_admin.id)
    assert [(o["nome"], o["situacao"], o["abordagem"]) for o in v["objecoes"]] == [
        ("Já tem fornecedor", "superada", "ser uma segunda opção")]


def test_mensagem_que_chega_enquanto_a_ia_le_volta_para_a_fila(marcas, robo, monkeypatch):
    lead = _lead(marcas.ms)
    _msg(lead, "Quero saber mais", ha=60)

    def le_e_chega_outra(_pedido):
        _msg(lead, "E quanto tempo leva?", ha=0)
        return dict(VAZIO)

    robo.resposta = le_e_chega_outra
    memoria.ler(lead)
    assert _visao(lead, marcas.ms_admin.id)["acao"]["codigo"] == "responder"
    monkeypatch.setattr(memoria, "agora", lambda: agora() + timedelta(minutes=memoria.PAUSA + 1))
    assert _fila(marcas.ms) == []                    # acabou de ler: uma leitura vale por várias mensagens
    monkeypatch.setattr(memoria, "agora", lambda: agora() + timedelta(hours=memoria.DESCANSO, minutes=1))
    assert _fila(marcas.ms) == [lead]


def test_conversa_apagada_enquanto_a_ia_lia_nao_volta_na_memoria(marcas, robo):
    lead = _lead(marcas.ms)
    _msg(lead, "Tenho 20 certificados")

    def apaga(_pedido):
        with sessao() as db:
            memoria.esquecer_conversa(db, db.get(Lead, lead))
        return {**VAZIO, "fatos": [_fato("quantidade_certificados", "20", "20 certificados")]}

    robo.resposta = apaga
    assert memoria.ler(lead) is False
    assert _fatos(lead) == {} and _memoria(lead).resumo == ""


def test_senha_nao_vai_para_a_ia_nem_o_codigo_mandado_junto(marcas, robo):
    lead = _lead(marcas.ms)
    for ha, dele, texto in ((90, True, "Abc@7788"), (80, True, "essa é a senha do certificado"), (70, True, "pin 4455 ok?"),
                            (65, True, "segue 998877"), (60, False, "Recebido! São 20 certificados, certo?"),
                            (50, True, "Isso, 20 mesmo"), (40, True, "renovar em 2027")):
        _msg(lead, texto, dele=dele, ha=ha)
    memoria.ler(lead)
    textos = [m["texto"] for m in robo.pedidos[0]["mensagens"]]
    assert textos == ["[senha]", "[mensagem com senha]", "[mensagem com senha]", "segue [senha]",
                      "Recebido! São 20 certificados, certo?", "Isso, 20 mesmo", "renovar em 2027"]


def test_o_que_a_equipe_anota_na_ficha_ajuda_a_ia_e_nao_vira_o_que_ele_disse(marcas, robo):
    """Na ligação ele contou que decide em janeiro: a conversa escrita não mostra, e a próxima ação saía errada."""
    lead = _lead(marcas.ms)
    _msg(lead, "Oi, me conta mais", ha=600)
    c, url = _logar(marcas.ms_admin), f"/leads/{lead}"
    csrf = csrf_de(c.get(url).text)
    for texto in ("Liguei: ele decide em janeiro.", "a senha do certificado é 4455"):
        c.post(f"{url}/nota", data={"csrf": csrf, "texto": texto})
    c.post(f"{url}/memoria", data={"csrf": csrf, "campo": "clientes", "valor": "300"})
    with sessao() as db:
        db.get(Lead, lead).observacoes, pessoa = "Indicado pela Paula, fone 81 98877-1234", db.get(Usuario, marcas.ms_admin.id)
        for tipo, texto, quem in (("contato", "Mensagem enviada pelo WhatsApp conectado.", pessoa),
                                  ("nota", "O sistema escreveu isto.", None), ("ia", "Retorno marcado para 10/01/2027.", pessoa),
                                  ("nota", "Isto é de outra época.", pessoa)):
            leads_servico.historico(db, lead, tipo, texto, quem)
        db.flush()
        db.execute(update(Historico).where(Historico.descricao == "Isto é de outra época.").values(
            criado_em=agora() - timedelta(days=200)))
    _responde(robo, fatos=[_fato("periodo", "janeiro", "ele decide em janeiro")])
    memoria.ler(lead)
    anotacoes = robo.pedidos[0]["anotacoes"]
    assert [a.split(": ", 1)[1] for a in anotacoes] == ["Liguei: ele decide em janeiro.", "Indicado pela Paula, fone [telefone]"]
    assert "periodo" not in _fatos(lead)  # foi a equipe que escreveu, e não ele


def test_a_ia_recebe_a_campanha_os_certificados_e_nao_o_robo_da_copia(marcas, robo):
    fone = "81987001004"
    lead = _lead(marcas.ms, fone=fone)
    camp = _campanha(marcas.ms, marcas.ms_admin.id, objetivo="Encontrar parceiros", categorias="contabil,erp")
    _msg(lead, "Oi, João!", dele=False, ha=300, campanha_id=camp, angulo="apresentacao")
    _msg(lead, "Recebido, digite 1", ha=299, modo="robo", id_externo=str(_wl(marcas.ms, fone, "Recebido, digite 1", dele=True,
                                                                           ha=299)))
    _msg(lead, "Quero saber mais", ha=200)
    with sessao() as db:
        db.add(Certificado(cliente_nome=NOME, tipo="e-CNPJ A1 12 meses", data_vencimento=date(2027, 3, 10), lead_id=lead,
                           tenant_id=marcas.ms))
    memoria.ler(lead)
    pedido = robo.pedidos[0]
    assert [m["texto"] for m in pedido["mensagens"]] == ["Oi, João!", "Quero saber mais"]
    assert pedido["certificados"] == [{"tipo": "e-CNPJ A1", "situacao": "Ativo", "vence_em": "10/03/2027"}]
    assert pedido["campanha"]["objetivo"] == "Encontrar parceiros" and pedido["campanha"]["tipo"] == "Parceria"
    assert pedido["campanha"]["publico"] == "ERP / software empresarial, Escritórios contábeis"
    assert pedido["campanha"]["ultimo_toque_que_ele_recebeu"]


def test_a_proxima_mensagem_vem_pronta_e_some_quando_perde_a_vez(marcas, robo):
    lead = _lead(marcas.ms)
    _msg(lead, "Como funciona a parceria?", ha=60)
    boa = "Vocês indicam o cliente e a gente cuida do resto. Quantos clientes de vocês usam certificado hoje?"
    _responde(robo, acao="responder", mensagem=boa)
    memoria.ler(lead)
    v = _visao(lead, marcas.ms_admin.id)
    assert (v["mensagem"], v["acao"]["codigo"]) == (boa, "responder")
    assert memoria.para_a_ia(v)["proxima_mensagem_sugerida"] == boa
    _msg(lead, "Funciona assim...", dele=False, ha=0, usuario_id=marcas.ms_admin.id)
    assert _visao(lead, marcas.ms_admin.id)["mensagem"] == ""  # a equipe já respondeu
    for ruim in ("Fechado com 20% de desconto!", "Custa R$ 99", "Oi, [nome]! Vamos falar?"):
        _responde(robo, mensagem=ruim)
        memoria.ler(lead)
        assert _memoria(lead).mensagem == ""
    _responde(robo, acao="aguardar", mensagem=boa)
    memoria.ler(lead)
    assert _memoria(lead).mensagem == ""


def test_lead_que_pediu_para_sair_enquanto_a_ia_lia_nao_ganha_memoria(marcas, robo):
    lead = _lead(marcas.ms)
    _msg(lead, "Quero saber mais")

    def sai(_pedido):
        with sessao() as db:
            leads_servico.registrar_opt_out(db, db.get(Lead, lead), None, "teste")
        return dict(VAZIO)

    robo.resposta = sai
    assert memoria.ler(lead) is False
    assert _memoria(lead) is None


# ---------------------------------------------------------------- o retorno combinado
def _pede_retorno(dia, texto="Oi, João! Você pediu para retomarmos agora. Conseguiu ver com o seu sócio?", mensagem=1,
                  frase="me chama mês que vem", motivo="vai falar com o sócio", hora=""):
    return {"frase": frase, "mensagem": mensagem, "periodo": "mês que vem", "motivo": motivo, "texto": texto,
            "dia": dia if isinstance(dia, str) else dia.isoformat(), "hora": hora}


def test_me_chama_depois_vira_tarefa_de_quem_cuida_com_a_mensagem_pronta(marcas, robo):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(lead, "Me chama mês que vem, vou falar com meu sócio")
    dia = date.today() + timedelta(days=30)
    _responde(robo, intencao="adiamento", acao="aguardar", retorno=_pede_retorno(dia))
    memoria.ler(lead)
    (tarefa,) = _retornos(lead)
    assert (tarefa.tipo, tarefa.status, tarefa.campanha_id, tarefa.usuario_id, tarefa.canal, tarefa.tenant_id) == (
        "followup", "pendente", None, marcas.ms_vendedora.id, "whatsapp", marcas.ms)
    assert tarefa.data >= dia and tarefa.data.weekday() < 5 and tarefa.data == _memoria(lead).retorno_em
    assert tarefa.mensagem.startswith("Oi, João! Você pediu") and "vai falar com o sócio" in tarefa.acao
    v = _visao(lead, marcas.ms_vendedora.id)
    assert (v["etapa"]["codigo"], v["acao"]["codigo"], v["retorno"]["dia"]) == ("follow_up_futuro", "aguardar", tarefa.data)
    assert (v["retorno"]["periodo"], v["retorno"]["da_memoria"]) == ("mês que vem", True) and "(mês que vem)" in tarefa.acao
    with sessao() as db:
        assert db.get(Lead, lead).proximo_contato == tarefa.data
        assert "me chama mês que vem" in db.execute(select(Historico.descricao).where(
            Historico.lead_id == lead, Historico.tipo == "ia")).scalar()

    memoria.ler(lead)  # leu de novo a mesma conversa: não cria outra
    assert len(_retornos(lead)) == 1
    with sessao() as db:  # a pessoa cancelou: o mesmo pedido não volta
        db.get(Tarefa, tarefa.id).status = "cancelada"
    memoria.ler(lead)
    assert [t.status for t in _retornos(lead)] == ["cancelada"]


def test_pedido_mais_novo_troca_so_a_tarefa_em_que_ninguem_mexeu(marcas, robo):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(lead, "me chama mês que vem", ha=3000)
    _responde(robo, retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    _msg(lead, "melhor em 90 dias, me chama mês que vem não dá", ha=60)
    _responde(robo, retorno=_pede_retorno(date.today() + timedelta(days=90), frase="melhor em 90 dias", mensagem=2))
    memoria.ler(lead)
    velha, nova = _retornos(lead)
    assert (velha.status, nova.status) == ("cancelada", "pendente") and nova.data > velha.data

    with sessao() as db:  # a vendedora remarcou à mão: fica como ela deixou
        db.get(Tarefa, nova.id).data = date.today() + timedelta(days=95)
    _msg(lead, "pode ser daqui a 120 dias", ha=20)
    _responde(robo, retorno=_pede_retorno(date.today() + timedelta(days=120), frase="daqui a 120 dias", mensagem=3))
    memoria.ler(lead)
    assert [t.status for t in _retornos(lead)] == ["cancelada", "pendente"]


@pytest.mark.parametrize("dia,frase", [("ontem", "me chama mês que vem"), ("2026-13-45", "me chama mês que vem"),
                                       ((date.today() + timedelta(days=500)).isoformat(), "me chama mês que vem"),
                                       ((date.today() + timedelta(days=30)).isoformat(), "me liga em janeiro")])
def test_retorno_sem_data_valida_ou_sem_a_frase_dele_nao_entra(marcas, robo, dia, frase):
    lead = _lead(marcas.ms)
    _msg(lead, "me chama mês que vem")
    _responde(robo, retorno=_pede_retorno(dia, frase=frase))
    memoria.ler(lead)
    assert _retornos(lead) == [] and _memoria(lead).retorno_em is None


def test_retorno_que_ja_passou_nao_vira_tarefa_e_a_proxima_acao_e_retomar(marcas, robo):
    lead = _lead(marcas.ms)
    _msg(lead, "me chama mês que vem", ha=60 * 24 * 50)
    _msg(lead, "Combinado!", dele=False, ha=60 * 24 * 50 - 10, usuario_id=marcas.ms_admin.id)
    _responde(robo, retorno=_pede_retorno(date.today() - timedelta(days=20)))
    memoria.ler(lead)
    assert _retornos(lead) == []
    assert _visao(lead, marcas.ms_admin.id)["acao"]["codigo"] == "fazer_followup"


def test_retorno_ja_marcado_pela_equipe_nao_ganha_outro(marcas, robo):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(lead, "me chama mês que vem")
    with sessao() as db:
        db.add(Tarefa(tipo="followup", status="pendente", lead_id=lead, usuario_id=marcas.ms_vendedora.id, tenant_id=marcas.ms,
                      data=date.today() + timedelta(days=28), hora="09:00", canal="whatsapp", acao="Ligar para ele"))
    _responde(robo, retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    assert _retornos(lead) == []
    assert _visao(lead, marcas.ms_vendedora.id)["retorno"]["motivo"] == "Ligar para ele"


def test_a_tarefa_velha_da_equipe_nao_segura_o_retorno_que_ele_pediu(marcas, robo):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(lead, "me chama mês que vem")
    with sessao() as db:  # marcada antes do pedido e para antes da data dele
        db.add(Tarefa(tipo="followup", status="pendente", lead_id=lead, usuario_id=marcas.ms_vendedora.id, tenant_id=marcas.ms,
                      data=date.today() + timedelta(days=2), hora="09:00", canal="whatsapp", acao="Ligar para ele",
                      criado_em=agora() - timedelta(days=3)))
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30), hora="14h30"))
    memoria.ler(lead)
    (tarefa,) = _retornos(lead)
    assert tarefa.hora == "14:30"
    v = _visao(lead, marcas.ms_vendedora.id)  # a mais próxima é a da equipe
    assert v["acao"]["texto"].startswith("Ligar para ele, em ") and v["etapa"]["codigo"] != "follow_up_futuro"


def test_me_chama_hoje_mais_tarde(marcas, robo, monkeypatch):
    dez_horas = datetime.combine(date.today(), datetime.min.time()) + timedelta(hours=10)
    monkeypatch.setattr(memoria, "agora", lambda: dez_horas)
    for hora, esperado in (("16:00", ["16:00"]), ("09:00", []), ("", [])):
        lead = _lead(marcas.ms)
        _msg(lead, "me chama mês que vem", quando=dez_horas - timedelta(minutes=20))
        _responde(robo, retorno=_pede_retorno(date.today(), hora=hora))
        memoria.ler(lead)
        assert [(t.data, t.hora) for t in _retornos(lead)] == [(date.today(), h) for h in esperado]


def test_o_mesmo_pedido_com_outra_hora_nao_vira_outro_retorno(marcas, robo):
    fone = "81987001005"
    lead = _lead(marcas.ms, fone=fone)
    _msg(lead, "me chama mês que vem", ha=300)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    with sessao() as db:
        db.execute(update(Tarefa).where(Tarefa.lead_id == lead).values(status="feita"))
        db.execute(update(Mensagem).where(Mensagem.lead_id == lead).values(criado_em=agora() - timedelta(minutes=200)))
    memoria.ler(lead)
    assert [t.status for t in _retornos(lead)] == ["feita"]


@pytest.mark.parametrize("escreveu,acao,volta_nulo,ficou", [
    ("Obrigado!", "aguardar", False, "pendente"),            # agradeceu: o combinado vale
    ("Obrigado!", "aguardar", True, "pendente"),             # a IA esqueceu do retorno, mas manda esperar
    ("Pensei melhor, quero fechar hoje", "transferir_humano", True, "cancelada"),
    ("Vocês fazem e-CPF também?", "responder", False, "pendente")])  # perguntou outra coisa, e o retorno ainda vale
def test_ele_voltou_a_falar_antes_do_dia_combinado(marcas, robo, escreveu, acao, volta_nulo, ficou):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(lead, "me chama mês que vem", ha=3000)
    pedido = _pede_retorno(date.today() + timedelta(days=30))
    _responde(robo, acao="aguardar", retorno=pedido)
    memoria.ler(lead)
    _msg(lead, escreveu, ha=30)
    _responde(robo, acao=acao, acao_texto="Falar com ele.", retorno=None if volta_nulo else pedido)
    memoria.ler(lead)
    (tarefa,) = _retornos(lead)
    assert tarefa.status == ficou
    assert _visao(lead, marcas.ms_vendedora.id)["acao"]["codigo"] == acao  # quem está falando agora vem antes do dia
    with sessao() as db:
        assert (db.get(Lead, lead).proximo_contato is None) == (ficou == "cancelada")


def test_o_retorno_acompanha_quem_cuida_e_fecha_quando_a_equipe_fala(marcas, robo):
    fone = "81987001006"
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=fone)
    _msg(lead, "me chama mês que vem", ha=300)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    assert _retornos(lead)[0].usuario_id == marcas.ms_vendedora.id
    with sessao() as db:
        op = Oportunidade(lead_id=lead, tenant_id=marcas.ms, resposta="me chama mês que vem", status="nova")
        db.add(op)
        db.flush()
        sdr.marcar_atendida(db, db.get(Lead, lead), db.get(Usuario, marcas.ms_admin.id))
        memoria.cuidar(db)
    assert _retornos(lead)[0].usuario_id == marcas.ms_admin.id  # quem atendeu fica com ele
    _wl(marcas.ms, fone, "Combinado!", ha=5)
    with sessao() as db:
        memoria.cuidar(db)
    assert _retornos(lead)[0].status == "pendente"               # falou antes do dia: o retorno continua
    with sessao() as db:
        db.execute(update(Tarefa).where(Tarefa.lead_id == lead).values(data=date.today(), criado_em=agora() - timedelta(days=30)))
        memoria.cuidar(db)
    assert (_retornos(lead)[0].status, _retornos(lead)[0].resultado) == ("feita", "A equipe falou com o lead")


def test_quem_nao_abre_o_numero_recebe_o_retorno_sem_contar_a_conversa(marcas, robo):
    fone = "81987001007"
    with sessao() as db:
        db.add(ConexaoWhatsApp(id="memoria-admin", nome="Número do administrador", tenant_id=marcas.ms,
                               dono_id=marcas.ms_admin.id))
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=fone)
    _msg(lead, "me chama mês que vem", ha=60)
    _wl(marcas.ms, fone, "Mandei a condição especial", ha=90, conexao="memoria-admin")
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30), motivo="viu a condição especial",
                                                           texto="Oi, João! Pensou na condição especial?"))
    memoria.ler(lead)
    (tarefa,) = _retornos(lead)
    assert tarefa.usuario_id == marcas.ms_vendedora.id
    assert tarefa.acao == "Retorno combinado" and tarefa.mensagem.startswith("Oi, João! Tudo bem? Você me pediu")


def test_o_retorno_cai_quando_a_equipe_encerra_ou_ele_vira_parceiro(marcas, robo):
    encerrado, parceiro, some = _lead(marcas.ms), _lead(marcas.ms), _lead(marcas.ms)
    for lead in (encerrado, parceiro, some):
        _msg(lead, "me chama mês que vem")
        _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
        memoria.ler(lead)
    with sessao() as db:
        pessoa = db.get(Usuario, marcas.ms_admin.id)
        leads_servico.mudar_status(db, db.get(Lead, encerrado), "Perdido", pessoa, "Sem fit")
        leads_servico.mudar_status(db, db.get(Lead, parceiro), "Parceiro", pessoa)
        leads_servico.mudar_status(db, db.get(Lead, some), "Perdido", None, "Sem resposta")  # a rotina: não é decisão
    assert [_retornos(lead)[0].status for lead in (encerrado, parceiro, some)] == ["cancelada", "cancelada", "pendente"]


def test_a_reserva_espera_o_retorno_combinado(marcas, robo):
    com_retorno, sem = _lead(marcas.ms, dono=marcas.ms_vendedora.id), _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(com_retorno, "me chama mês que vem")
    _responde(robo, retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(com_retorno)
    with sessao() as db:
        db.execute(update(Lead).where(Lead.id.in_([com_retorno, sem])).values(
            reservado_por_id=marcas.ms_vendedora.id, reservado_ate=agora() - timedelta(minutes=1)))
        reservas.liberar_vencidas(db)
    with sessao() as db:
        assert [db.get(Lead, i).vendedor_id for i in (com_retorno, sem)] == [marcas.ms_vendedora.id, None]


def test_texto_do_retorno_com_preco_ou_promessa_e_trocado_por_um_simples(marcas, robo):
    lead = _lead(marcas.certy)
    _msg(lead, "me chama mês que vem")
    _responde(robo, retorno=_pede_retorno(date.today() + timedelta(days=30), "Oi! Temos 20% de desconto por R$ 99,90."))
    memoria.ler(lead)
    (tarefa,) = _retornos(lead)
    assert "20%" not in tarefa.mensagem and tarefa.mensagem.startswith("Oi, João!")
    with sessao() as db:  # sem vendedor nem campanha: um chefe da marca do lead
        assert (db.get(Usuario, tarefa.usuario_id).tenant_id, tarefa.tenant_id) == (marcas.certy, marcas.certy)


def test_quem_saiu_ou_recusou_nao_e_chamado_de_novo(marcas, robo):
    sai, recusa = _lead(marcas.ms), _lead(marcas.ms)
    for lead in (sai, recusa):
        _msg(lead, "me chama mês que vem")
        _responde(robo, retorno=_pede_retorno(date.today() + timedelta(days=30)))
        memoria.ler(lead)
    with sessao() as db:
        leads_servico.registrar_opt_out(db, db.get(Lead, sai), None, "teste")
        leads_servico.mudar_status(db, db.get(Lead, recusa), "Perdido", None, "Sem interesse")
    assert [t.status for lead in (sai, recusa) for t in _retornos(lead)] == ["cancelada", "cancelada"]


# ---------------------------------------------------------------- a fila
def _fila(ar) -> list[int]:
    with sessao() as db:
        return memoria.para_ler(db, ar)


def test_entra_na_fila_a_resposta_que_parou(marcas, robo):
    parou, agora_mesmo, de_robo, so_foto, nunca, saiu, da_certy = (
        _lead(marcas.ms), _lead(marcas.ms), _lead(marcas.ms), _lead(marcas.ms), _lead(marcas.ms),
        _lead(marcas.ms, opt_out=True), _lead(marcas.certy))
    for lead, ha in ((parou, memoria.PAUSA + 1), (agora_mesmo, memoria.PAUSA - 1), (saiu, 30), (da_certy, 30)):
        _msg(lead, "Quero saber mais", ha=ha)
    _msg(de_robo, "Resposta automática", ha=30, modo="robo")
    _msg(so_foto, "[imagem]", ha=30)
    _msg(nunca, "Oi!", dele=False, ha=30)
    assert _fila(marcas.ms) == [parou] and _fila(marcas.certy) == [da_certy]
    memoria.ler(parou)
    assert _fila(marcas.ms) == []


def test_toque_no_botao_nao_paga_leitura_e_parceiro_so_a_pedido(marcas, robo):
    botao, parceiro = _lead(marcas.ms), _lead(marcas.ms)
    _msg(botao, "[botão] Já renovei", ha=30)
    _msg(parceiro, "Quero indicar um cliente", ha=30)
    with sessao() as db:
        leads_servico.mudar_status(db, db.get(Lead, parceiro), "Parceiro", db.get(Usuario, marcas.ms_admin.id))
    assert _fila(marcas.ms) == []
    with sessao() as db:
        assert "ainda não escreveu" in memoria.pedir(db, db.get(Lead, botao))
        assert memoria.pedir(db, db.get(Lead, parceiro)) == ""
    assert _fila(marcas.ms) == [parceiro]


def test_quem_nunca_foi_lido_vem_antes(marcas, robo):
    lido, nunca, velho = _lead(marcas.ms), _lead(marcas.ms), _lead(marcas.ms)
    _msg(lido, "Quero saber mais", ha=300)
    memoria.ler(lido)
    _msg(lido, "E o prazo?", ha=20)
    _msg(nunca, "Quero saber mais", ha=200)
    _msg(velho, "Quero saber mais", ha=60 * 24 * 5)
    with sessao() as db:
        db.execute(update(MemoriaLead).values(espera_ate=None, lida_ate=agora() - timedelta(hours=3)))
    assert _fila(marcas.ms) == [nunca, lido]


def test_a_conversa_que_parou_depois_da_nossa_resposta_volta_uma_vez(marcas, robo):
    fone = "81987001008"
    parou, respondeu, com_dia = _lead(marcas.ms, fone=fone), _lead(marcas.ms), _lead(marcas.ms)
    for lead in (parou, respondeu, com_dia):
        _msg(lead, "Quanto tempo leva?", ha=60 * 24 * 6)
        memoria.ler(lead)
    with sessao() as db:
        db.execute(update(MemoriaLead).values(lida_ate=agora() - timedelta(days=6), espera_ate=None))
        db.add(Tarefa(tipo="followup", angulo=memoria.RETORNO, status="pendente", lead_id=com_dia, tenant_id=marcas.ms,
                      data=date.today() + timedelta(days=20), hora="09:00", canal="whatsapp", usuario_id=marcas.ms_admin.id))
    _wl(marcas.ms, fone, "Fica pronto no mesmo dia", ha=60 * 24 * 5)
    _msg(respondeu, "Fica pronto no mesmo dia", dele=False, ha=60 * 24 * 5, usuario_id=marcas.ms_admin.id)
    _msg(respondeu, "[áudio]", ha=60 * 24 * 4)  # ele respondeu depois (só um áudio)
    _msg(com_dia, "Fica pronto no mesmo dia", dele=False, ha=60 * 24 * 5, usuario_id=marcas.ms_admin.id)
    with sessao() as db:
        memoria.cuidar(db)
    assert _fila(marcas.ms) == [parou]
    _responde(robo, acao="fazer_followup", mensagem="João, deu para ver o prazo com o pessoal aí?")
    memoria.ler(parou)
    assert robo.pedidos[-1]["mensagens"][-1]["texto"] == "Fica pronto no mesmo dia"
    v = _visao(parou, marcas.ms_admin.id)
    assert (v["acao"]["codigo"], v["mensagem"]) == ("fazer_followup", "João, deu para ver o prazo com o pessoal aí?")
    with sessao() as db:
        memoria.cuidar(db)
    assert _fila(marcas.ms) == []  # uma vez só


def test_o_limite_do_dia_e_de_cada_marca_e_as_conversas_velhas_nao_tomam_o_lugar_das_novas(marcas, robo):
    with sessao() as db:
        gravar_config_da_ar(db, marcas.ms, "agente_limite_memoria", "4")
        db.add(UsoMemoria(tenant_id=marcas.ms, dia=agora().date(), leituras=1))
    velhas = [_lead(marcas.ms) for _ in range(3)]
    for lead in velhas:
        _msg(lead, "Quero saber mais", ha=60 * 24 * 5)
    novas = [_lead(marcas.ms) for _ in range(2)]
    assert len(_fila(marcas.ms)) == 2                       # uma lida de 4: cabe velha
    for lead in novas:
        _msg(lead, "Quero saber mais", ha=30)
    assert sorted(_fila(marcas.ms)) == sorted(novas)        # as de agora vêm primeiro
    with sessao() as db:
        db.execute(update(UsoMemoria).values(leituras=2))
        db.execute(delete(Mensagem).where(Mensagem.lead_id.in_(novas)))
    assert _fila(marcas.ms) == []                           # metade do limite: as velhas ficam para amanhã
    _msg(novas[0], "Oi de novo", ha=30)
    assert _fila(marcas.ms) == [novas[0]]
    with sessao() as db:
        db.execute(update(UsoMemoria).values(leituras=4))
    assert _fila(marcas.ms) == []
    _msg(da_certy := _lead(marcas.certy), "Oi", ha=30)
    assert _fila(marcas.certy) == [da_certy]                # o limite da MS não é o da Certy
    with sessao() as db:
        gravar_config_da_ar(db, marcas.certy, "agente_limite_memoria", "0")
    assert _fila(marcas.certy) == []


def test_o_pedido_da_equipe_passa_na_frente(marcas, robo):
    pedido, nova, sem_resposta = _lead(marcas.ms), _lead(marcas.ms), _lead(marcas.ms)
    _msg(pedido, "Quero saber mais", ha=60 * 24 * 200)      # velha demais para entrar sozinha
    _msg(nova, "Quero saber mais", ha=20)
    with sessao() as db:
        assert memoria.pedir(db, db.get(Lead, pedido)) == ""
        assert "ainda não escreveu" in memoria.pedir(db, db.get(Lead, sem_resposta))
    assert _fila(marcas.ms) == [pedido, nova]
    memoria.ler(pedido)
    with sessao() as db:
        assert "Não há mensagem nova" in memoria.pedir(db, db.get(Lead, pedido))
        gravar_config_da_ar(db, marcas.ms, "agente_limite_memoria", "1")
        db.flush()
        assert "já leu as 1" in memoria.pedir(db, db.get(Lead, nova))
        gravar_config_da_ar(db, marcas.ms, "agente_limite_memoria", "0")
        db.flush()
        assert "desligada" in memoria.pedir(db, db.get(Lead, nova))


def test_a_rodada_le_todas_as_marcas_com_o_modulo_e_soma_o_custo(marcas, robo):
    da_ms, da_certy = _lead(marcas.ms), _lead(marcas.certy)
    for lead in (da_ms, da_certy):
        _msg(lead, "Quero saber mais", ha=30)
    with sessao() as db:
        gravar_config_da_ar(db, marcas.certy, "modulo_agente", "0")
    assert memoria.rodada() == 1 and _memoria(da_ms) is not None and _memoria(da_certy) is None
    with sessao() as db:
        gravar_config_da_ar(db, marcas.certy, "modulo_agente", "1")
    assert memoria.rodada() == 1 and _memoria(da_certy).tenant_id == marcas.certy
    with sessao() as db:
        usos = {u.tenant_id: (u.leituras, u.entrada, u.saida, u.custo) for u in db.execute(select(UsoMemoria)).scalars()}
        assert usos == {marcas.ms: (1, 3000, 800, 28000), marcas.certy: (1, 3000, 800, 28000)}
        assert memoria.custo_do_mes(db, marcas.ms) == 0.028
        assert not db.execute(select(Trava).where(Trava.nome == memoria.TRAVA, Trava.ate > agora())).first()


def test_marca_suspensa_nao_gasta(marcas, robo):
    _msg(_lead(marcas.certy), "Quero saber mais", ha=30)
    with sessao() as db:
        antes = db.get(Tenant, marcas.certy).situacao
        db.get(Tenant, marcas.certy).situacao = "suspensa"
    try:
        assert memoria.rodada() == 0 and robo.pedidos == []
    finally:
        with sessao() as db:
            db.get(Tenant, marcas.certy).situacao = antes


def test_uma_copia_do_sistema_le_por_vez(marcas, robo):
    _msg(_lead(marcas.ms), "Quero saber mais", ha=30)
    dono = memoria.pegar_trava(memoria.TRAVA, 60)
    try:
        assert memoria.rodada() == 0 and robo.pedidos == []
    finally:
        memoria.soltar_trava(memoria.TRAVA, dono)
    assert memoria.rodada() == 1


def test_ia_fora_do_ar_para_a_rodada_por_meia_hora_e_nao_conta_erro_no_lead(marcas, robo):
    leads = [_lead(marcas.ms), _lead(marcas.ms)]
    for lead in leads:
        _msg(lead, "Quero saber mais", ha=30)
    robo.resposta = agente_ia.SemResposta("Sem crédito.", "credit balance is too low")
    assert memoria.rodada() == 0
    assert len(robo.pedidos) == 1 and robo.avisos == ["credit balance is too low"]
    assert [m.erros for m in (_memoria(lead) for lead in leads) if m] == [0]
    assert memoria.rodada() == 0 and len(robo.pedidos) == 1  # em pausa: ninguém tenta
    robo.resposta = dict(VAZIO)
    with sessao() as db:
        gravar_config(db, memoria.PAUSADA, memoria._hora(agora() - timedelta(minutes=1)))
        db.execute(update(MemoriaLead).values(espera_ate=agora() - timedelta(minutes=1)))
    assert memoria.rodada() == 2 and robo.voltou


@pytest.mark.parametrize("erro", [agente_ia.SemResposta("A IA respondeu fora do formato."),
                                  agente_ia.SemResposta(agente_ia.DEMOROU, "a IA não respondeu a tempo"),
                                  RuntimeError("defeito")])
def test_a_conversa_que_a_ia_nao_le_espera_cada_vez_mais_e_desiste(marcas, robo, erro):
    lead = _lead(marcas.ms)
    _msg(lead, "Quero saber mais", ha=30)
    robo.resposta = erro
    for vezes, horas in enumerate(memoria.ESPERAS, 1):
        assert memoria.rodada() == 1
        m = _memoria(lead)
        assert m.erros == vezes and timedelta(0) < m.espera_ate - agora() <= timedelta(hours=horas)
        assert _fila(marcas.ms) == []
        with sessao() as db:
            db.execute(update(MemoriaLead).values(espera_ate=agora() - timedelta(minutes=1)))
        assert _fila(marcas.ms) == [lead]
    memoria.rodada()
    assert _fila(marcas.ms) == [] and _memoria(lead).espera_ate is None  # desistiu até ele escrever de novo
    _msg(lead, "Oi?", quando=agora() + timedelta(minutes=1))
    with sessao() as db:
        db.execute(update(MemoriaLead).values(lida_ate=agora() - timedelta(hours=1)))
        db.execute(update(Mensagem).where(Mensagem.lead_id == lead).values(criado_em=agora() - timedelta(minutes=20)))
    assert _fila(marcas.ms) == [lead]


def test_sem_a_ia_ligada_o_relogio_nao_faz_nada(marcas, robo, monkeypatch):
    rodou = []
    monkeypatch.setattr(memoria, "em_segundo_plano", lambda funcao: rodou.append(funcao))
    monkeypatch.setattr(memoria.arquivo_env, "carregar_do_banco", lambda **k: None)
    rotinas._memoria_dos_leads()
    assert rodou == [memoria.rodada]
    monkeypatch.setattr(config, "AGENTE_API_KEY", "")
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    rotinas._memoria_dos_leads()
    assert len(rodou) == 1


# ---------------------------------------------------------------- etapa e próxima ação
def _situacao(m=None, retorno=None, dele=None, nossa=None, **campos):
    lead = Lead(empresa="x", **{"status": "Contatado", "opt_out": False, "anonimizado": False, "motivo_perda": "",
                                "classificacao_resposta": "", "demonstrou_interesse": False, **campos})
    mem = MemoriaLead(**{"interesse": "", "intencao": "", "fatos": "", "acao": "", "acao_texto": "", "acao_motivo": "",
                         **m}) if m is not None else None
    tarefa = Tarefa(tipo="followup", angulo=memoria.RETORNO, data=retorno, hora="09:00", acao="") if retorno else None
    return memoria.etapa(lead, mem, tarefa, dele, nossa), memoria.proxima_acao(lead, mem, tarefa, dele, nossa)[0]


HOJE, AGORA = date.today(), datetime.now()
ONTEM, ANTES, FAZ_TEMPO = (AGORA - timedelta(days=n) for n in (1, 2, 9))


@pytest.mark.parametrize("situacao,esperado", [
    (dict(status="Novo"), ("novo", "")),
    (dict(nossa=ONTEM), ("abordado", "")),
    (dict(dele=ONTEM, nossa=ANTES, status="Respondeu"), ("respondeu", "responder")),
    (dict(dele=ANTES, nossa=ONTEM, status="Respondeu"), ("aguardando", "aguardar")),
    (dict(dele=FAZ_TEMPO, nossa=FAZ_TEMPO + timedelta(hours=1), status="Respondeu"), ("aguardando", "fazer_followup")),
    (dict(m={"interesse": "medio", "lida_ate": ONTEM, "acao": "qualificar"}, dele=ONTEM, nossa=ANTES),
     ("interessado", "qualificar")),
    (dict(m={"interesse": "medio", "lida_ate": ONTEM, "acao": "qualificar",
             "fatos": '[{"campo": "clientes", "valor": "20"}]'}, dele=ONTEM), ("qualificando", "qualificar")),
    (dict(m={"interesse": "alto", "lida_ate": ONTEM, "acao": "transferir_humano", "fatos": json.dumps(
        [{"campo": c, "valor": "x"} for c in ("clientes", "decisor", "periodo")])}, dele=ONTEM),
     ("qualificado", "transferir_humano")),
    (dict(m={"interesse": "nenhum", "intencao": "sem_interesse", "lida_ate": ONTEM, "acao": "encerrar"}, dele=ONTEM),
     ("sem_interesse", "encerrar")),
    # escreveu depois da leitura: primeiro responder
    (dict(m={"interesse": "medio", "lida_ate": ANTES, "acao": "nutrir"}, dele=ONTEM), ("interessado", "responder")),
    # a equipe já respondeu: a sugestão feita antes disso não vale mais
    (dict(m={"interesse": "medio", "lida_ate": ANTES, "acao": "responder"}, dele=ANTES, nossa=ONTEM),
     ("interessado", "aguardar")),
    (dict(retorno=HOJE + timedelta(days=20), dele=ANTES, nossa=ONTEM), ("follow_up_futuro", "aguardar")),
    (dict(retorno=HOJE, dele=ANTES, nossa=ONTEM, status="Respondeu"), ("aguardando", "fazer_followup")),
    # está falando agora: a conversa vem antes do dia combinado
    (dict(retorno=HOJE + timedelta(days=20), dele=ONTEM, nossa=ANTES), ("follow_up_futuro", "responder")),
    (dict(status="Negociação", dele=ANTES, nossa=ONTEM), ("negociacao", "aguardar")),
    (dict(status="Negociação", retorno=HOJE + timedelta(days=20), dele=ANTES, nossa=ONTEM), ("negociacao", "aguardar")),
    (dict(classificacao_resposta="OPT-OUT", dele=ONTEM, nossa=ANTES), ("respondeu", "encerrar")),  # SAIR do aviso
    (dict(status="Humano assumiu", humano_id=1, dele=ANTES, nossa=ONTEM), ("transferido_humano", "aguardar")),
    (dict(status="Parceiro", parceiro_id=1), ("conversao", "")),
    (dict(status="Perdido", motivo_perda="Sem interesse", dele=ANTES, nossa=ONTEM), ("sem_interesse", "encerrar")),
    (dict(status="Perdido", motivo_perda="Sem interesse", dele=ONTEM, nossa=ANTES), ("sem_interesse", "responder")),
    (dict(status="Perdido", motivo_perda="Já possui parceiro"), ("fornecedor_atual", "encerrar")),
    (dict(status="Perdido", motivo_perda="Sem resposta"), ("perdido", "encerrar")),
    (dict(status="Perdido", motivo_perda="Opt-out", opt_out=True, dele=ONTEM), ("descadastrado", "encerrar"))])
def test_etapa_e_proxima_acao(situacao, esperado):
    assert _situacao(**situacao) == esperado


def test_a_resposta_da_equipe_no_celular_conta_e_a_automatica_nao(marcas, robo):
    fone = "81987001010"
    lead = _lead(marcas.ms, fone=fone)
    _msg(lead, "Quero saber mais", ha=100)
    _msg(lead, "Obrigado! Vou passar para o nosso time.", dele=False, ha=99, angulo="resposta")
    assert _visao(lead, marcas.ms_admin.id)["acao"]["codigo"] == "responder"
    _wl(marcas.ms, fone, "Claro, vou te explicar", ha=20)
    v = _visao(lead, marcas.ms_admin.id)
    assert (v["etapa"]["codigo"], v["acao"]["codigo"], v["lida"]) == ("aguardando", "aguardar", False)
    outro = _lead(marcas.certy, fone=fone)  # o mesmo telefone em outra marca: a conversa de lá é outra
    _msg(outro, "Quero saber mais", ha=100)
    assert _visao(outro, marcas.certy_admin.id)["acao"]["codigo"] == "responder"


def test_vale_a_hora_do_whatsapp_e_nao_a_de_quando_a_mensagem_chegou_ao_sistema(marcas, robo):
    fone = "81987001011"
    lead = _lead(marcas.ms, fone=fone)
    id_wl = _wl(marcas.ms, fone, "Quero saber mais", dele=True, ha=30)
    _wl(marcas.ms, fone, "Claro! É assim", ha=28)               # a equipe respondeu no celular
    _msg(lead, "Quero saber mais", ha=26, id_externo=str(id_wl))  # e só depois a mensagem dele chegou aqui
    v = _visao(lead, marcas.ms_admin.id)
    assert (v["etapa"]["codigo"], v["acao"]["codigo"]) == ("aguardando", "aguardar")


def test_a_resposta_do_whatsapp_leads_guarda_o_numero_da_mensagem(marcas):
    fone = "81987001012"
    lead = _lead(marcas.ms, fone=fone, humano_id=marcas.ms_admin.id)
    with sessao() as db:
        sdr.aplicar_novidades_whatsapp(db, {"recebidas": [{"id": 880_999_001, "telefone": fone, "texto": "Pode mandar",
                                                           "conexao": "principal"}]})
    with sessao() as db:
        assert db.execute(select(Mensagem.id_externo).where(Mensagem.lead_id == lead)).scalars().all() == ["880999001"]


def test_so_conta_como_resposta_nossa_o_que_foi_mesmo(marcas):
    copiou, assumiu, atendeu, registrou, descartou, encerrou = (_lead(marcas.ms) for _ in range(6))
    for lead in (copiou, assumiu, atendeu, registrou, descartou, encerrou):
        _msg(lead, "Quero saber mais", ha=100)
        with sessao() as db:
            db.add(Oportunidade(lead_id=lead, tenant_id=marcas.ms, resposta="Quero saber mais", status="nova"))
    _msg(copiou, "Oi, João!", dele=False, ha=90, status="copiada")
    with sessao() as db:
        pessoa = db.get(Usuario, marcas.ms_admin.id)
        leads_servico.historico(db, copiou, "contato", "Mensagem de WhatsApp copiada para envio manual.", pessoa)
        sdr.assumir_lead(db, db.get(Lead, assumiu), pessoa)
        sdr.marcar_atendida(db, db.get(Lead, atendeu), pessoa)
        leads_servico.registrar_contato(db, db.get(Lead, registrou), "ligacao", "Liguei e expliquei", pessoa)
        rotas_sdr._descartar(db, db.execute(select(Oportunidade).where(Oportunidade.lead_id == descartou)).scalar_one(), pessoa,
                             "Fora do perfil")
        leads_servico.mudar_status(db, db.get(Lead, encerrou), "Perdido", pessoa, "Sem fit")
    acoes = {nome: _visao(lead, marcas.ms_admin.id)["acao"] for nome, lead in {
        "copiou": copiou, "assumiu": assumiu, "atendeu": atendeu, "registrou": registrou, "descartou": descartou,
        "encerrou": encerrou}.items()}
    assert {nome: a["codigo"] for nome, a in acoes.items()} == {
        "copiou": "responder", "assumiu": "responder", "atendeu": "aguardar", "registrou": "aguardar",
        "descartou": "encerrar", "encerrou": "encerrar"}
    assert "Fora do perfil" in acoes["descartou"]["motivo"] and "Sem fit" in acoes["encerrou"]["motivo"]
    _msg(descartou, "Ainda estou esperando", ha=-1)
    assert _visao(descartou, marcas.ms_admin.id)["acao"]["codigo"] == "responder"


# ---------------------------------------------------------------- quem vê o quê
def test_quem_nao_abre_o_numero_ve_so_o_que_o_lead_disse(marcas, robo):
    fone = "81987001020"
    with sessao() as db:
        db.add(ConexaoWhatsApp(id="memoria-admin", nome="Número do administrador", tenant_id=marcas.ms,
                               dono_id=marcas.ms_admin.id))
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=fone)
    _msg(lead, "Atendo 30 clientes", ha=60)
    _wl(marcas.ms, fone, "Consigo uma condição especial", ha=40, conexao="memoria-admin")
    _responde(robo, resumo="A equipe ofereceu condição especial.", assunto="condição especial", acao="aguardar",
              acao_texto="Esperar ele ver a condição especial.", fatos=[_fato("clientes", "30", "30 clientes")])
    memoria.ler(lead)
    inteira, parte = _visao(lead, marcas.ms_admin.id), _visao(lead, marcas.ms_vendedora.id)
    assert inteira["inteira"] and "condição especial" in inteira["resumo"]
    assert not parte["inteira"] and "condição" not in json.dumps(parte, default=str)
    assert parte["fatos"][0]["valor"] == "30" and parte["intencao"] == "Interesse"
    para_a_ia = memoria.para_a_ia(parte)
    assert "resumo" not in para_a_ia and para_a_ia["o_que_ele_ja_contou"] == {"Clientes que atende": "30"}


def test_o_que_ele_disse_so_naquele_numero_tambem_some(marcas, robo):
    fone = "81987001021"
    with sessao() as db:
        db.add(ConexaoWhatsApp(id="memoria-admin", nome="Número do administrador", tenant_id=marcas.ms,
                               dono_id=marcas.ms_admin.id))
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=fone)
    _wl(marcas.ms, fone, "Meu orçamento é curto", dele=True, ha=70, conexao="memoria-admin")  # só na cópia
    _msg(lead, "Atendo 30 clientes", ha=60)                                                    # no sistema e na cópia
    _wl(marcas.ms, fone, "Atendo 30 clientes", dele=True, ha=61, conexao="memoria-admin")
    objecao = {"tipo": "preco", "frase": "orçamento é curto", "mensagem": 1, "situacao": "aberta", "abordagem": "nenhuma"}
    _responde(robo, objecoes=[objecao], fatos=[_fato("orcamento", "curto", "Meu orçamento é curto"),
                                               _fato("clientes", "30", "30 clientes", 2)])
    memoria.ler(lead)
    inteira, parte = _visao(lead, marcas.ms_admin.id), _visao(lead, marcas.ms_vendedora.id)
    assert {f["campo"] for f in inteira["fatos"]} == {"orcamento", "clientes"} and inteira["tags"] == ["Preço"]
    assert [f["campo"] for f in parte["fatos"]] == ["clientes"] and parte["objecoes"] == [] and parte["tags"] == []
    assert not parte["inteira"] and memoria.para_a_ia(parte)["aviso"] == memoria.ESCONDIDA


def test_com_o_modulo_desligado_nao_ha_memoria_na_tela(marcas, robo):
    lead = _lead(marcas.ms)
    _msg(lead, "Quero saber mais")
    memoria.ler(lead)
    with sessao() as db:
        gravar_config_da_ar(db, marcas.ms, "modulo_agente", "0")
        usar_config_da_ar(db, marcas.ms)
        assert memoria.visao(db, db.get(Usuario, marcas.ms_admin.id), db.get(Lead, lead)) is None


# ---------------------------------------------------------------- a nota
def test_a_nota_sobe_e_desce_com_a_conversa_sem_mudar_a_data_do_lead(marcas, robo):
    lead = _lead(marcas.ms)
    parado = agora() - timedelta(days=12)
    with sessao() as db:
        score.atualizar(db, db.get(Lead, lead))
        db.flush()
        db.execute(update(Lead).where(Lead.id == lead).values(atualizado_em=parado))
        antes = db.get(Lead, lead).score
    _msg(lead, "Quanto custa? Preciso de 20 para esta semana", ha=60)
    _responde(robo, intencao="preco", interesse="alto", urgencia="alta",
              fatos=[_fato("quantidade_certificados", "20", "Preciso de 20")])
    memoria.ler(lead)
    with sessao() as db:
        lead_ = db.get(Lead, lead)
        subiu = lead_.score
        assert subiu > antes and lead_.atualizado_em == parado
        assert {"pediu_preco", "quantidade", "urgencia"} <= set(json.loads(lead_.sinais))
    _msg(lead, "Não tenho interesse, obrigado", ha=20)
    _responde(robo, intencao="sem_interesse", interesse="nenhum", sentimento="neutro")
    memoria.ler(lead)
    with sessao() as db:
        assert db.get(Lead, lead).score < antes


def test_o_resultado_do_atendimento_muda_a_nota_e_a_leitura_nao_desfaz(marcas, robo):
    """Vendeu, e a nota continuava a mesma de quem só perguntou."""
    lead, nota = _lead(marcas.ms, dono=marcas.ms_vendedora.id), {}
    _msg(lead, "Quero saber mais", ha=120)
    with sessao() as db:
        op = Oportunidade(lead_id=lead, tenant_id=marcas.ms, status="assumida", assumida_em=agora() - timedelta(minutes=90))
        db.add(op)
        score.atualizar(db, db.get(Lead, lead))
        db.flush()
        nota["sem"], op = db.get(Lead, lead).score, op.id

    def anota(resultado) -> int:
        with sessao() as db:
            sdr.anotar_resultado(db, db.get(Oportunidade, op), resultado, db.get(Usuario, marcas.ms_vendedora.id))
            return db.get(Lead, lead).score

    nota["vendeu"], nota["nao_quis"], nota["conversando"] = anota("Vendeu"), anota("Não quis"), anota("")
    assert nota["nao_quis"] < nota["sem"] == nota["conversando"] < nota["vendeu"]
    anota("Vendeu")
    memoria.ler(lead)  # a leitura refaz os sinais, e a venda continua contando
    with sessao() as db:
        assert db.get(Lead, lead).score == nota["vendeu"] and "comprou" in json.loads(db.get(Lead, lead).sinais)
    anota("Não quis")
    _msg(lead, "Pensei melhor, me manda o preço", quando=agora() + timedelta(seconds=5))
    _responde(robo, intencao="preco")
    memoria.ler(lead)  # ele voltou a falar: a recusa não pesa mais
    with sessao() as db:
        assert db.get(Lead, lead).score > nota["sem"] and "recusou" not in json.loads(db.get(Lead, lead).sinais)


def test_quem_nunca_respondeu_continua_com_a_mesma_nota():
    lead = Lead(empresa="x", whatsapp="81987000000", status="Contatado", opt_out=False, demonstrou_interesse=False,
                classificacao_resposta="", motivo_perda="")
    assert score.criterios_atendidos(lead)["conversa"] == 0


# ---------------------------------------------------------------- LGPD
def test_anonimizar_apaga_a_memoria_e_o_que_o_retorno_dizia(marcas, robo):
    lead = _lead(marcas.ms)
    _msg(lead, "me chama mês que vem, tenho 20 certificados")
    _responde(robo, fatos=[_fato("quantidade_certificados", "20", "20 certificados")],
              retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    with sessao() as db:
        leads_servico.anonimizar(db.get(Lead, lead))
    assert _memoria(lead) is None
    (tarefa,) = _retornos(lead)
    assert (tarefa.status, tarefa.mensagem, tarefa.acao) == ("cancelada", "", "Retorno combinado")
    with sessao() as db:
        assert not db.get(Lead, lead).sinais


def test_conversa_apagada_leva_as_anotacoes_da_ia_e_deixa_as_da_equipe(marcas, robo):
    lead = _lead(marcas.ms)
    _msg(lead, "Tenho 20 certificados")
    _responde(robo, fatos=[_fato("quantidade_certificados", "20", "20 certificados")])
    memoria.ler(lead)
    with sessao() as db:
        memoria.corrigir(db, db.get(Lead, lead), db.get(Usuario, marcas.ms_admin.id), "cargo", "Sócio")
        memoria.esquecer_conversa(db, db.get(Lead, lead))
    m = _memoria(lead)
    assert _fatos(lead) == {"cargo": "Sócio"} and (m.resumo, m.objecoes, m.acao_texto, m.lida_ate) == ("", "", "", None)
    assert _fila(marcas.ms) == [lead]  # a IA lê de novo o que sobrou


def test_a_memoria_sai_com_a_conversa_no_prazo_de_guarda(marcas, robo):
    velho, novo = _lead(marcas.ms), _lead(marcas.ms)
    for lead in (velho, novo):
        _msg(lead, "Tenho 20 certificados")
        memoria.ler(lead)
    with sessao() as db:
        gravar_config(db, "guarda_conversas_meses", "12")
        db.execute(update(MemoriaLead).where(MemoriaLead.lead_id == velho).values(lida_ate=agora() - timedelta(days=800)))
        leads_servico.apagar_conversas_antigas(db)
    assert _memoria(velho) is None and _memoria(novo) is not None


def test_quem_tem_retorno_marcado_nao_e_anonimizado_pelo_prazo(marcas, robo, monkeypatch):
    lead = _lead(marcas.ms)
    monkeypatch.setattr(leads_servico, "dias_de_retencao", lambda db, ar: 365)
    with sessao() as db:
        db.add(Tarefa(tipo="followup", angulo="retorno", status="pendente", lead_id=lead, usuario_id=marcas.ms_admin.id,
                      tenant_id=marcas.ms, data=date.today() + timedelta(days=5), hora="09:00", canal="whatsapp", acao="x"))
        db.execute(update(Lead).where(Lead.id == lead).values(status="Perdido", atualizado_em=agora() - timedelta(days=500)))
        db.flush()
        leads_servico.aplicar_retencao(db, marcas.ms)
        assert not db.get(Lead, lead).anonimizado
        db.execute(update(Tarefa).where(Tarefa.lead_id == lead).values(status="feita"))
        leads_servico.aplicar_retencao(db, marcas.ms)
        db.flush()
        assert db.get(Lead, lead).anonimizado
