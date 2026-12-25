"""A memória do lead e as pessoas: o que cada uma pode ler dela, o que sai com "Excluir dados" e com o prazo de guarda, e o
que não vai para o registro do servidor."""
import json
from contextlib import nullcontext
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app import agente_ferramentas, aprendizado, conexoes, leads_servico, memoria, score
from app.banco import agora, config_da_ar, gravar_config, gravar_config_da_ar, sessao
from app.integracoes import whatsapp_leads
from app.modelos import Aprendizado, ConexaoWhatsApp, Historico, Lead, MemoriaLead, Tarefa, Usuario
from app.seguranca import resumir_senha
from conftest import SENHA, csrf_de
from test_agente import _logar, _Sessao
from test_aprendizado import _aprovar, _contar
from test_marcas_admin_master import _configuracoes, _dentro
from test_marcas_separadas import _como_no_servidor
from test_memoria import (NOME, _fato, _fatos, _lead, _limpo, _memoria, _msg, _pede_retorno, _responde,  # noqa: F401
                          _retornos, _visao, _wl, marcas, robo)
from test_memoria_telas import _lido, _oportunidade


@pytest.fixture(scope="module")
def equipe(marcas):
    """Mais duas pessoas da MS: a gestora, que vê os leads da equipe, e outra vendedora, que só abre os dela."""
    gente = {"chefe": SimpleNamespace(id=marcas.ms_admin.id, email=marcas.ms_admin.email),
             "vendedora": SimpleNamespace(id=marcas.ms_vendedora.id, email=marcas.ms_vendedora.email)}
    with sessao() as db:
        for chave, perfil in (("gestora", "gestor"), ("colega", "vendedor")):
            u = Usuario(nome=f"{NOME} {chave}", email=f"{chave}.{__name__}@exemplo.com.br", perfil=perfil,
                        empresa_nome="MS Certificação Digital", senha_hash=resumir_senha(SENHA))
            db.add(u)
            db.flush()
            gente[chave] = SimpleNamespace(id=u.id, email=u.email)
    return SimpleNamespace(**gente)  # a fixture `marcas` desativa todos no fim


@pytest.fixture()
def contas_limpas(marcas):
    """As contas do aprendizado guardam o que acharam: a marca volta a ficar sem nenhuma."""
    yield
    with sessao() as db:
        db.execute(delete(Aprendizado).where(Aprendizado.tenant_id.in_([marcas.ms, marcas.certy])))


@pytest.fixture()
def guarda_de_12_meses():
    with sessao() as db:
        gravar_config(db, "guarda_conversas_meses", "12")
    yield
    with sessao() as db:
        gravar_config(db, "guarda_conversas_meses", "0")


def _numero(ar, dono=None, **campos) -> str:
    with sessao() as db:
        db.add(ConexaoWhatsApp(id="memoria-numero", nome="Número do teste", tenant_id=ar, dono_id=dono, **campos))
    return "memoria-numero"


def _pagina(quem, tela) -> str:
    resposta = _logar(quem).get(tela)
    assert resposta.status_code == 200, tela
    return resposta.text


def _postar(quem, tela, **dados) -> str:
    c = _logar(quem)
    return c.post(tela, data={"csrf": csrf_de(c.get("/minha-conta").text), **dados}).text


def _linhas(lead) -> list[str]:
    with sessao() as db:
        return list(db.execute(select(Historico.descricao).where(Historico.lead_id == lead).order_by(Historico.id)).scalars())


def _dita_em_numero_fechado(marcas, robo, dono, fone, **campos) -> int:
    """`dono` fala com o lead da vendedora por um número que só ele abre, e o lead pede um retorno."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=fone, **campos)
    _wl(marcas.ms, fone, "Fica entre nós: consigo a condição especial", ha=90, conexao=_numero(marcas.ms, dono))
    _msg(lead, "me chama mês que vem", ha=60)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(
        date.today() + timedelta(days=30), mensagem=None, motivo="vai pensar na condição especial",
        texto="Oi, João! Pensou na condição especial?"))
    memoria.ler(lead)
    return lead


# ---------------------------------------------------------------- quem vê o quê
@pytest.mark.parametrize("dono, curiosa, fone", [("chefe", "vendedora", "81987003001"), ("vendedora", "gestora", "81987003002")])
def test_o_porque_do_retorno_e_so_de_quem_abre_o_numero(marcas, robo, equipe, dono, curiosa, fone):
    dono, curiosa = getattr(equipe, dono), getattr(equipe, curiosa)
    lead = _dita_em_numero_fechado(marcas, robo, dono.id, fone, humano_id=dono.id)
    (tarefa,) = _retornos(lead)
    assert tarefa.usuario_id == dono.id and tarefa.mensagem == "Oi, João! Pensou na condição especial?"
    with sessao() as db:
        db.get(Tarefa, tarefa.id).data = date.today()  # chegou o dia: aparece em todas as listas
    assert "condição especial" in _visao(lead, dono.id)["retorno"]["motivo"] and "condição especial" in _pagina(dono, "/agenda")

    for tela in (f"/leads/{lead}", "/agenda?responsavel=todos", "/ia?pergunta=contatar_hoje", "/"):
        assert "condição especial" not in _pagina(curiosa, tela), tela
    with _Sessao(curiosa.id) as consultas:
        dito, erro = agente_ferramentas.executar(consultas, "get_lead", {"lead_id": lead})
    assert not erro and "Retorno combinado" in dito and "condição especial" not in dito

    _postar(dono, f"/agenda/{tarefa.id}/feita", voltar_para="/")
    assert _retornos(lead)[0].status == "feita" and "Retorno combinado" in _linhas(lead)
    assert not any("condição especial" in linha for linha in _linhas(lead))


def test_o_preco_do_numero_fechado_nao_vira_dado_do_lead_para_todos(marcas, robo):
    """"Fechado" vale pela pergunta da equipe, e o número é da conversa dela. O que o lead escreveu continua à vista, mesmo
    que a IA o anote com outras palavras."""
    fone = "81987003003"
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=fone)
    _msg(lead, "Temos 20 certificados para renovar em março", ha=90)
    _wl(marcas.ms, fone, "Se fechar comigo, faço 130 em cada um. Fechado?", ha=70, conexao=_numero(marcas.ms, marcas.ms_admin.id))
    _msg(lead, "Fechado", ha=60)
    _responde(robo, fatos=[_fato("necessidade", "renovação de 20 certificados", "20 certificados para renovar", 1),
                           _fato("orcamento", "130 por certificado", "Fechado", 3)])
    memoria.ler(lead)
    assert {f["campo"] for f in _visao(lead, marcas.ms_admin.id)["fatos"]} == {"necessidade", "orcamento"}
    assert [f["campo"] for f in _visao(lead, marcas.ms_vendedora.id)["fatos"]] == ["necessidade"]


def test_o_que_a_equipe_escreve_depois_nao_esconde_o_que_ele_disse(marcas, robo):
    """O lead contou à vendedora; mais tarde outra pessoa repetiu o número numa conversa que a vendedora não abre."""
    fone = "81987003044"
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=fone)
    _msg(lead, "Atendemos uns vinte clientes", ha=90)
    _wl(marcas.ms, fone, "Para esses 20 eu consigo uma condição", ha=80, conexao=_numero(marcas.ms, marcas.ms_admin.id))
    _responde(robo, fatos=[_fato("clientes", "20", "uns vinte clientes")])
    memoria.ler(lead)
    assert [f["valor"] for f in _visao(lead, marcas.ms_vendedora.id)["fatos"]] == ["20"]


def test_a_tarefa_escrita_por_uma_pessoa_so_aparece_para_quem_abre_o_lead(marcas, robo, equipe):
    fone, texto = "81987003004", "Oferecer a comissão combinada com a diretoria"
    lead = _lido(marcas, robo, fone=fone)
    _oportunidade(lead)
    _msg(lead, "Certo!", dele=False, ha=5)  # a vez é dele: a próxima ação é a do dia marcado
    _numero(marcas.ms, marcas.ms_admin.id, compartilhada_todos=True)
    dia = date.today() + timedelta(days=2)
    _postar(equipe.vendedora, f"/leads/{lead}/tarefa", tipo="followup", canal="whatsapp", data=dia.isoformat(), hora="10:00",
            acao=texto)
    telas = ("/oportunidades", f"/conversas/api/memoria/{fone}?numero=memoria-numero")
    assert _logar(equipe.colega).get(f"/leads/{lead}").status_code == 404
    for tela in telas:
        pagina = _pagina(equipe.colega, tela)
        assert texto not in pagina and f"Follow-up, em {dia:%d/%m/%Y}." in pagina, tela  # sabe do dia, e não do assunto
        assert texto in _pagina(equipe.vendedora, tela), tela
    with sessao() as db:  # e a tarefa continua inteira no banco
        assert db.execute(select(Tarefa.acao).where(Tarefa.lead_id == lead)).scalar() == texto


def test_produto_que_um_lead_so_citou_nao_vai_para_a_inteligencia(marcas, robo, equipe, contas_limpas):
    """O nome do produto é texto livre da IA: pode ter vindo de um número fechado, com o nome de alguém."""
    fone = "81987003005"
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=fone)
    _wl(marcas.ms, fone, "e o certificado do Dr. Osvaldo?", dele=True, ha=20, conexao=_numero(marcas.ms, marcas.ms_admin.id))
    _responde(robo, produtos=["e-CNPJ do Dr. Osvaldo", "e-CNPJ de teste"])
    memoria.ler(lead)
    assert _visao(lead, marcas.ms_vendedora.id)["produtos"] == []
    _lido(marcas, robo, produtos=["e-CNPJ de teste"])
    with sessao() as db:
        aprendizado.recalcular(db, marcas.ms)
    pagina = _pagina(equipe.colega, "/inteligencia")
    assert "e-CNPJ de teste" in pagina and "Osvaldo" not in pagina


def test_a_mensagem_pronta_nao_leva_link_nem_preco():
    for texto in ("Olha em https://exemplo.com.br/promo", "Está em www.exemplo.com.br", "Sai por 150 reais cada um", "Fica em 150,00",
                  "O primeiro é grátis", "A primeira emissão é de graça", "Cada um por R$ 150", "Consigo 10%",
                  "Olha em exemplo.com.br", "Me chama no wa.me/5581", "Sai por cento e cinquenta reais", "A visita é gratuita",
                  "Mando gratuitamente", "A emissão fica sem custo", "Veja em exemplo.net", "Assina em exemplo.app/x",
                  "Veja em bit.ly/abc123", "Dezenove reais por mês", "São duzentos e dez reais", "Fica por 99 (noventa e nove) reais"):
        assert memoria._para_mandar(texto, 700) == "", texto
    for texto in ("E hoje sai por quanto cada um?", "Posso te ligar às 14:30 de amanhã?", "São 1.200 clientes, certo?",
                  "Você renova em março de 2027. Te chamo em fevereiro?", "Na NF-e 4.0 muda algo para vocês?",
                  "Entendi.Ainda usa o mesmo?", "O custo pesa para vocês hoje?", "Posso te mostrar casos reais de parceiros?",
                  "Quais são as necessidades reais de vocês?", "Os ganhos reais aparecem quando?"):
        assert memoria._para_mandar(texto, 700) == texto


# ---------------------------------------------------------------- LGPD
@pytest.mark.parametrize("quem", ["fora-das-marcas", "dentro-do-certy", "da-certy"])
def test_apagar_a_conversa_de_uma_marca_nao_apaga_a_memoria_do_lead_de_outra(cliente, marcas, robo, monkeypatch, quem):
    """O telefone é lead só da MS e também conversou com um número do Grupo Certy, que apaga a conversa dele."""
    _como_no_servidor(monkeypatch)
    fone, texto = "81987610001", "Oi, João! Ainda usam a empresa X?"
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=fone)
    _msg(lead, "Hoje usamos a empresa X. Me chama mês que vem", ha=60)
    _responde(robo, resumo="Usa a empresa X.", fatos=[_fato("fornecedor_atual", "empresa X", "usamos a empresa X")],
              retorno=_pede_retorno(date.today() + timedelta(days=30), mensagem=None, texto=texto))
    memoria.ler(lead)
    numero = _numero(marcas.certy, marcas.certy_admin.id)
    _wl(marcas.certy, fone, "Oi! Aqui é do Grupo Certy", ha=30, conexao=numero)
    c = _logar(marcas.certy_admin) if quem == "da-certy" else cliente
    with _dentro(c, marcas.certy) if quem == "dentro-do-certy" else nullcontext():
        r = c.post("/conversas/api/apagar-conversa", headers={"x-csrf-token": csrf_de(c.get("/minha-conta").text)},
                   json={"telefone": fone, "numero": numero})
    assert r.json()["apagadas"] == 1
    assert _memoria(lead).resumo == "Usa a empresa X." and _fatos(lead) == {"fornecedor_atual": "empresa X"}
    assert _retornos(lead)[0].mensagem == texto


@pytest.mark.parametrize("vendedor_tambem", [False, True])
def test_o_retorno_do_lead_que_o_admin_master_assumiu_vai_para_um_chefe_da_marca(cliente, marcas, robo, vendedor_tambem):
    """Ele entrou no Grupo Certy e clicou em "Assumir lead", mas não é da marca: a tarefa não pode ficar sem ninguém."""
    lead = _lead(marcas.certy, fone="81987610002")
    _msg(lead, "Oi, tudo bem?", ha=120)
    with _dentro(cliente, marcas.certy) as csrf:
        cliente.post(f"/leads/{lead}/assumir", data={"csrf": csrf})
    with sessao() as db:
        assumido = db.get(Lead, lead)
        assert assumido.humano_id and assumido.humano_id != marcas.certy_admin.id
        if vendedor_tambem:
            assumido.vendedor_id = assumido.humano_id
    _msg(lead, "Me chama mês que vem", ha=60)
    _responde(robo, retorno=_pede_retorno(date.today() + timedelta(days=30), mensagem=None))
    memoria.ler(lead)
    (retorno,) = _retornos(lead)
    with sessao() as db:
        quem = db.get(Usuario, retorno.usuario_id)
        assert (quem.tenant_id, quem.perfil) == (marcas.certy, "admin")


def test_a_correcao_feita_fora_das_marcas_usa_os_pesos_da_marca_do_lead(cliente, marcas, robo):
    lead = _lead(marcas.certy, dono=marcas.certy_admin.id, fone="81987610003")
    _msg(lead, "Preciso de 20 certificados", ha=60)
    _responde(robo)
    with _configuracoes(marcas.certy, score_pesos=(json.dumps({"conversa": 60}), json.dumps({"conversa": 0}))):
        memoria.ler(lead)
        cliente.post(f"/leads/{lead}/memoria", data={"csrf": csrf_de(cliente.get("/minha-conta").text), "campo": "necessidade",
                                                     "valor": "20 certificados"})
        with sessao() as db:
            notas = []
            for ar in (marcas.certy, None):
                with config_da_ar(db, ar):
                    notas.append(score.calcular(db, db.get(Lead, lead))[0])
            assert db.get(Lead, lead).score == notas[0] != notas[1]


@pytest.mark.parametrize("ligado", ["1", "0"])
def test_a_memoria_do_lead_segue_o_modulo_da_marca_dele(cliente, marcas, robo, monkeypatch, ligado):
    """Fora das marcas, o Admin Master abre a ficha de um lead do Grupo Certy: ou a IA lê a conversa, ou a tela diz que a
    memória está desligada nesta marca. Antes, ficava "lendo" para sempre."""
    monkeypatch.setattr(memoria, "em_segundo_plano", lambda funcao: funcao())
    lead = _lead(marcas.certy, dono=marcas.certy_admin.id, fone="81987610045")
    _msg(lead, "Quero saber mais", ha=60)
    with sessao() as db:
        gravar_config_da_ar(db, marcas.certy, "modulo_agente", ligado)
    pagina = cliente.get(f"/leads/{lead}").text
    assert ("Memória do lead" in pagina) == (ligado == "1")
    depois = cliente.post(f"/leads/{lead}/memoria/ler", data={"csrf": csrf_de(pagina)}).text
    assert "A IA está lendo a conversa" not in depois
    assert len(robo.pedidos) == int(ligado) and ("A memória está desligada nesta marca" in depois) == (ligado == "0")


def test_excluir_dados_limpa_o_que_a_memoria_escreveu_na_linha_do_tempo(marcas, robo):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _msg(lead, "me chama mês que vem que a Rita volta de viagem")
    _responde(robo, retorno=_pede_retorno(date.today() + timedelta(days=30), motivo="espera a sócia Rita",
                                          frase="me chama mês que vem que a Rita volta"))
    memoria.ler(lead)
    _postar(marcas.ms_vendedora, f"/leads/{lead}/memoria", campo="decisor", valor="a sócia, dona Rita")
    _postar(marcas.ms_vendedora, f"/agenda/{_retornos(lead)[0].id}/feita", voltar_para="/")
    with sessao() as db:
        leads_servico.historico(db, lead, "nota", "Pediu o contrato")
    assert sum("Rita" in linha for linha in _linhas(lead)) == 3
    assert "Dados do lead excluídos" in _postar(marcas.ms_admin, f"/leads/{lead}/excluir")
    assert not any("Rita" in linha for linha in _linhas(lead)) and "Pediu o contrato" in _linhas(lead)


def test_excluir_dados_limpa_a_linha_do_envio_do_retorno(marcas, robo, monkeypatch):
    """O envio anota na linha do tempo a ação da tarefa, com o motivo que ele deu."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone="81987003007")
    _msg(lead, "me chama mês que vem que a Rita volta de viagem")
    _responde(robo, retorno=_pede_retorno(date.today() + timedelta(days=30), motivo="espera a sócia Rita"))
    memoria.ler(lead)
    monkeypatch.setattr(conexoes, "do_envio", lambda *a, **k: "memoria-envio")
    monkeypatch.setattr(whatsapp_leads, "enviar", lambda *a, **k: "envio-de-teste")
    _postar(marcas.ms_vendedora, f"/agenda/{_retornos(lead)[0].id}/enviar-whatsapp", voltar_para="/agenda")
    assert any("Rita" in linha and "WhatsApp" in linha for linha in _linhas(lead))
    _postar(marcas.ms_admin, f"/leads/{lead}/excluir")
    assert not any("Rita" in linha for linha in _linhas(lead))


def _passar_o_tempo(lead, dias) -> None:
    """A memória fica com `dias` de idade e a rotina da hora passa."""
    with sessao() as db:
        quando = agora() - timedelta(days=dias)
        db.execute(update(MemoriaLead).where(MemoriaLead.lead_id == lead).values(atualizado_em=quando))
        db.execute(update(MemoriaLead).where(MemoriaLead.lead_id == lead, MemoriaLead.lida_ate.is_not(None)).values(
            lida_ate=quando))


def _rotina_da_guarda() -> None:
    with sessao() as db:
        leads_servico.apagar_conversas_antigas(db)


@pytest.mark.parametrize("lida", [True, False])
def test_o_prazo_de_guarda_deixa_o_que_a_equipe_anotou_dentro_dele(marcas, robo, guarda_de_12_meses, lida):
    lead = _lido(marcas, robo) if lida else _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    _postar(marcas.ms_vendedora, f"/leads/{lead}/memoria", campo="clientes", valor="80")
    with sessao() as db:  # esta anotação é de antes do prazo
        m = memoria.da(db, db.get(Lead, lead))
        m.fatos = json.dumps([{**f, "quando": memoria._hora(agora() - timedelta(days=400))} for f in json.loads(m.fatos)])
    _passar_o_tempo(lead, 400)
    _postar(marcas.ms_vendedora, f"/leads/{lead}/memoria", campo="decisor", valor="a sócia")
    for _ in range(2):  # a rotina é de hora em hora: a segunda vez não leva o que a primeira deixou
        _rotina_da_guarda()
        assert _fatos(lead) == {"decisor": "a sócia"} and _memoria(lead).resumo == ""


def test_a_memoria_que_sai_no_prazo_nao_abre_o_texto_do_retorno(marcas, robo, guarda_de_12_meses):
    """Sem ela, ninguém sabe mais que a conversa foi num número fechado."""
    lead = _dita_em_numero_fechado(marcas, robo, marcas.ms_admin.id, "81987003006", humano_id=marcas.ms_admin.id)
    _passar_o_tempo(lead, 400)
    _rotina_da_guarda()
    assert _memoria(lead) is None and _retornos(lead)[0].status == "pendente"
    v = _visao(lead, marcas.ms_vendedora.id)
    assert v["retorno"]["da_memoria"] and "condição especial" not in json.dumps(v, default=str, ensure_ascii=False)


def test_o_erro_do_banco_nao_leva_a_conversa_para_o_registro(marcas):
    lead = _lead(marcas.ms)
    with pytest.raises(IntegrityError) as erro, sessao() as db:
        for _ in range(2):  # é uma memória por lead: o banco recusa a segunda
            db.add(MemoriaLead(lead_id=lead, tenant_id=marcas.ms, resumo="Quem decide é a sócia, dona Rita."))
            db.flush()
    assert "memorias_lead" in str(erro.value) and "Rita" not in str(erro.value)


# ---------------------------------------------------------------- a data da objeção
def test_objecao_de_antes_da_aprovacao_nao_conta_como_resultado_dela(marcas, contas_limpas):
    """A IA lê de novo as conversas velhas quando o lead escreve: vale o dia em que ele disse, e não o da leitura."""
    quem = SimpleNamespace(id=marcas.certy_admin.id, ar=marcas.certy)
    with sessao() as db:
        for i in range(80):
            boa, jeito = i % 40 < (30 if i < 40 else 6), "segunda_opcao" if i < 40 else "explicacao"
            lead = Lead(empresa=f"{NOME} objeção", tenant_id=quem.ar)
            db.add(lead)
            db.flush()
            db.add(MemoriaLead(lead_id=lead.id, tenant_id=quem.ar, resumo="x", intencao="objecao", objecoes=json.dumps([{
                "tipo": "fornecedor_atual", "frase": "já tenho", "conexao": "", "abordagem": jeito,
                "situacao": "superada" if boa else "aberta", "quando": memoria._hora(agora() - timedelta(days=60))}])))

    def achado():
        return next(a for a in _contar(quem.ar) if a.chave == "objecao|fornecedor_atual|segunda_opcao")
    _aprovar(quem, achado().id, ha_dias=30)
    assert not json.loads(achado().numeros).get("depois")
