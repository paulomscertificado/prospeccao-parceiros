"""A memória do lead nas telas (pedido da Maria em 23/12/2026): o cartão da ficha, com os 13 campos do resumo para quem
vai atender, as Oportunidades, as Conversas, o Dashboard e o agente do balão. O que ela guarda é testado em
test_memoria.py."""
import re
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app import agente_ferramentas, agente_ia, hoje, memoria, sdr
from app.banco import agora, gravar_config_da_ar, sessao
from app.modelos import ConexaoWhatsApp, Historico, Lead, Oportunidade, Tarefa, UsoMemoria, Usuario
from conftest import csrf_de
from test_agente import _logar, _master_dentro, _perguntar, _Sessao
from test_memoria import (_campanha, _fato, _fatos, _lead, _limpo, _memoria, _msg, _pede_retorno, _responde,  # noqa: F401
                          _retornos, _wl, marcas, robo)

FONE = "81987002001"


def _lido(marcas, robo, **campos) -> int:
    """Um lead da vendedora da MS que respondeu à campanha e que a IA já leu."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=campos.pop("fone", FONE), cidade="Santos", estado="SP")
    camp = _campanha(marcas.ms, marcas.ms_admin.id)
    _msg(lead, "Oi! Vocês já têm certificadora parceira?", dele=False, ha=90, campanha_id=camp, angulo="apresentacao")
    _msg(lead, "Hoje usamos a Empresa X e temos 20 certificados para renovar em março. Está caro lá.", ha=60)
    _responde(robo, **{**dict(
        resumo="Usa a Empresa X e acha caro.", assunto="renovação", intencao="comparacao", interesse="alto", urgencia="alta",
        fatos=[_fato("fornecedor_atual", "Empresa X", "usamos a Empresa X", 2),
               _fato("necessidade", "renovação de 20 certificados", "temos 20 certificados para renovar em março", 2)],
        objecoes=[{"tipo": "preco", "frase": "Está caro lá", "mensagem": 2, "situacao": "aberta", "abordagem": "nenhuma"}],
        produtos=["e-CNPJ A1"], acao="responder", acao_texto="Perguntar quanto ele paga hoje.",
        acao_motivo="Ele comparou o preço.", mensagem="Entendi, João. E hoje sai por quanto cada um?"), **campos})
    memoria.ler(lead)
    return lead


def _oportunidade(lead_id, resumo="Resumo da resposta") -> int:
    with sessao() as db:
        op = Oportunidade(lead_id=lead_id, tenant_id=db.get(Lead, lead_id).tenant_id, temperatura="quente", status="nova",
                          classificacao="INTERESSADO", canal="whatsapp", resposta="Está caro lá", resumo=resumo,
                          interesse="alto", proximo_passo="Responder",
                          criado_em=agora() - timedelta(minutes=50))  # antes da leitura, que é de agora
        db.add(op)
        db.flush()
        return op.id


def _cartao(pagina: str) -> str:
    achado = re.search(r'<div class="cartao op-card[^"]*mem.*?(?=<div class="cartao)', pagina, re.S)
    return achado.group(0) if achado else ""


def _texto(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


# ---------------------------------------------------------------- a ficha
def test_a_ficha_mostra_os_treze_campos_a_proxima_acao_e_a_mensagem(marcas, robo):
    lead = _lido(marcas, robo)
    pagina = _logar(marcas.ms_vendedora).get(f"/leads/{lead}").text
    cartao, texto = _cartao(pagina), _texto(_cartao(pagina))
    for trecho in ("Lead João Lima", "Empresa Memorável Contabilidade", "Santos/SP", "Segmento", "Campanha Memorável campanha",
                   "Estágio Qualificando", "Interesse Alto", "Score", "Próxima ação Responder",
                   "Recomendação Perguntar quanto ele paga hoje. Ele comparou o preço.",
                   "Necessidade renovação de 20 certificados", "Resumo da conversa Usa a Empresa X e acha caro.",
                   "Última mensagem Hoje usamos a Empresa X", 'Objeções Preço : "Está caro lá" · em aberto',
                   "Fornecedor atual: Empresa X", "intenção: comparação", "produtos: e-CNPJ A1", "Urgente",
                   "Mudar status para Interessado"):
        assert trecho in texto, (trecho, texto)
    assert "Entendi, João. E hoje sai por quanto cada um?" in cartao and "Qual é o próximo melhor passo?" not in pagina
    resumo = re.search(r'id="mem-passagem" hidden>(.*?)</div>', cartao, re.S).group(1)
    assert [linha.split(":")[0] for linha in resumo.splitlines()] == [
        "LEAD", "EMPRESA", "SEGMENTO", "CAMPANHA", "NECESSIDADE", "INTERESSE", "OBJEÇÕES", "HISTÓRICO", "SCORE", "ESTÁGIO",
        "ÚLTIMA MENSAGEM", "RECOMENDAÇÃO", "PRÓXIMA AÇÃO"]
    assert "SEGMENTO: não informado" in resumo  # o que não se sabe não é deduzido


@pytest.mark.parametrize("disse, aparece, chama", [
    ({"nome": "Ana Souza", "cargo": "secretária"}, "Ana Souza, secretária (no cadastro: João Lima)", "Ana"),
    ({"cargo": "secretária"}, "secretária (no cadastro: João Lima)", "João"),
    ({"nome": "João", "cargo": "sócio"}, "João Lima, sócio", "João"), ({}, "João Lima", "João"),
    ({"nome": "Joao"}, "João Lima", "Joao")],
    ids=["outra pessoa", "só o cargo", "a do cadastro", "não disse", "sem acento"])
def test_quem_responde_pode_nao_ser_quem_esta_no_cadastro(marcas, robo, disse, aparece, chama):
    """A secretária respondia e a mensagem pronta saía "Oi, João!", o nome do sócio. O cadastro não muda sozinho."""
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    frase = "Aqui é a Ana Souza, secretária do João, que é sócio. Me chama mês que vem"
    _msg(lead, frase, ha=60)
    _responde(robo, acao="aguardar", fatos=[_fato(campo, valor, valor) for campo, valor in disse.items()],
              retorno={**_pede_retorno(date.today() + timedelta(days=30), frase="Me chama mês que vem"), "texto": ""})
    memoria.ler(lead)
    pagina = _logar(marcas.ms_vendedora).get(f"/leads/{lead}").text
    assert f"Lead {aparece} " in _texto(_cartao(pagina)) and f"LEAD: {aparece}\n" in pagina
    (retorno,) = _retornos(lead)
    assert retorno.mensagem.startswith(f"Oi, {chama}! Tudo bem?") and retorno.mensagem in _cartao(pagina)
    with sessao() as db:
        assert (db.get(Lead, lead).responsavel, db.get(Lead, lead).cargo or "") == ("João Lima", "")


def test_o_que_o_lead_e_a_ia_escrevem_nao_vira_html(marcas, robo):
    ataque = "<script>alert(1)</script>"
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    _msg(lead, f"Uso a {ataque} hoje")
    _responde(robo, resumo=ataque, acao_texto=ataque, mensagem=ataque, fatos=[_fato("fornecedor_atual", ataque, f"Uso a {ataque}")])
    memoria.ler(lead)
    _oportunidade(lead)
    c = _logar(marcas.ms_admin)
    _wl(marcas.ms, FONE, "oi", dele=True)
    for tela in (f"/leads/{lead}", f"/leads/{lead}/memoria", "/oportunidades",
                 f"/conversas/api/memoria/{FONE}?numero=principal"):
        assert ataque not in c.get(tela).text, tela
    assert "&lt;script&gt;" in c.get(f"/leads/{lead}/memoria").text


def test_lead_sem_conversa_tem_o_cartao_curto(marcas):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id)
    with sessao() as db:
        db.get(Lead, lead).status, db.get(Lead, lead).respondeu_em = "Novo", None
    pagina = _logar(marcas.ms_vendedora).get(f"/leads/{lead}").text
    cartao = _cartao(pagina)
    assert "Ainda sem conversa" in cartao and "Última mensagem" not in cartao and "Corrigir ou anotar" in cartao
    assert "Qualificar lead" in pagina and "Gerar abordagem com IA" in pagina
    _msg(lead, "Quero saber mais", ha=60)  # quem já respondeu não recebe de novo um primeiro contato
    pagina = _logar(marcas.ms_vendedora).get(f"/leads/{lead}").text
    assert "Qualificar lead" not in pagina and "Gerar abordagem com IA" not in pagina and "Agendar reunião" in pagina


def test_com_o_modulo_desligado_a_ficha_e_a_de_antes(marcas, robo):
    lead = _lido(marcas, robo)
    with sessao() as db:
        gravar_config_da_ar(db, marcas.ms, "modulo_agente", "0")
        sdr.assumir_lead(db, db.get(Lead, lead), db.get(Usuario, marcas.ms_vendedora.id))
    c = _logar(marcas.ms_vendedora)
    pagina = c.get(f"/leads/{lead}").text
    assert "Resumo para o time humano" in pagina and "Qual é o próximo melhor passo?" in pagina
    assert "Qualificar lead" in pagina and "Gerar abordagem com IA" in pagina
    assert "Memória do lead" not in pagina and "Entendi, João" not in pagina
    assert c.get(f"/leads/{lead}/memoria").status_code == 404
    assert c.post(f"/leads/{lead}/memoria", data={"csrf": csrf_de(pagina), "campo": "decisor", "valor": "x"}).status_code == 404


def test_a_equipe_corrige_anota_e_apaga_um_dado(marcas, robo):
    lead = _lido(marcas, robo)
    c = _logar(marcas.ms_vendedora)
    csrf = csrf_de(c.get(f"/leads/{lead}").text)
    pagina = c.post(f"/leads/{lead}/memoria", data={"csrf": csrf, "campo": "decisor", "valor": "  a sócia, dona Rita "}).text
    assert "Quem decide: guardado." in pagina and "(anotado pela equipe)" in _cartao(pagina)
    pagina = c.post(f"/leads/{lead}/memoria", data={"csrf": csrf, "campo": "fornecedor_atual", "valor": ""}).text
    assert "Fornecedor atual: apagado." in pagina and "Fornecedor atual: <b>" not in _cartao(pagina)
    assert _fatos(lead)["decisor"] == "a sócia, dona Rita" and _fatos(lead)["fornecedor_atual"] == ""
    assert c.post(f"/leads/{lead}/memoria", data={"csrf": csrf, "campo": "senha", "valor": "x"}).status_code == 404
    assert c.post(f"/leads/{lead}/memoria", data={"campo": "decisor", "valor": "x"}).status_code in (403, 422)


def test_quem_nao_mexe_no_lead_nao_corrige_nem_pede_a_leitura(marcas, robo):
    lead = _lido(marcas, robo)
    for quem in (marcas.certy_admin,):  # outra marca: nem vê
        c = _logar(quem)
        csrf = csrf_de(c.get("/minha-conta").text)
        assert c.get(f"/leads/{lead}/memoria").status_code == 404
        assert c.post(f"/leads/{lead}/memoria", data={"csrf": csrf, "campo": "decisor", "valor": "x"}).status_code == 404
        assert c.post(f"/leads/{lead}/memoria/ler", data={"csrf": csrf}).status_code == 404
    assert "decisor" not in _fatos(lead) and _memoria(lead).pedida_em is None


def test_ler_agora_passa_na_frente_e_o_cartao_se_atualiza(marcas, robo, monkeypatch):
    lead = _lido(marcas, robo)
    depois = []
    monkeypatch.setattr(memoria, "em_segundo_plano", depois.append)
    c = _logar(marcas.ms_vendedora)
    csrf = csrf_de(c.get(f"/leads/{lead}").text)
    assert "Não há mensagem nova desde a última leitura." in c.post(f"/leads/{lead}/memoria/ler", data={"csrf": csrf}).text
    assert not depois
    _msg(lead, "Pago 200 em cada um", ha=0)
    pagina = c.post(f"/leads/{lead}/memoria/ler", data={"csrf": csrf}).text
    assert f'data-lendo="/leads/{lead}/memoria"' in pagina and "A IA está lendo a conversa" in pagina
    assert "Ler a conversa agora" not in pagina and depois == [memoria.rodada]
    _responde(robo, resumo="Paga 200 em cada certificado.", acao="qualificar", acao_texto="Perguntar quem decide.")
    depois[0]()
    cartao = c.get(f"/leads/{lead}/memoria").text
    assert "Paga 200 em cada certificado." in cartao and "data-lendo" not in cartao and "<nav" not in cartao


def test_a_ia_que_nao_conseguiu_ler_avisa_no_cartao(marcas, robo):
    lead = _lido(marcas, robo)
    memoria._nao_leu(lead)
    assert "A IA não conseguiu ler a conversa. Ela tenta de novo às" in _logar(marcas.ms_admin).get(f"/leads/{lead}").text


def test_o_que_passou_num_numero_fechado_nao_aparece_para_quem_nao_o_abre(marcas, robo):
    with sessao() as db:
        db.add(ConexaoWhatsApp(id="memoria-admin", nome="Número do administrador", tenant_id=marcas.ms,
                               dono_id=marcas.ms_admin.id))
    fone = "81987002002"
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=fone)
    _msg(lead, "Quero saber mais", ha=90)
    _wl(marcas.ms, fone, "Fechado o desconto secreto", ha=60, conexao="memoria-admin")
    _responde(robo, resumo="Combinou o desconto secreto.", mensagem="Sobre o desconto secreto, posso mandar?")
    memoria.ler(lead)
    _oportunidade(lead, "Quer saber mais.")
    for quem, ve in ((marcas.ms_admin, True), (marcas.ms_vendedora, False)):
        c = _logar(quem)
        for tela in (f"/leads/{lead}", "/oportunidades"):
            pagina = c.get(tela).text
            assert ("desconto secreto" in pagina) is ve, (quem.nome, tela)
            assert ("por um número de WhatsApp que você não abre" in pagina) is not ve, (quem.nome, tela)


# ---------------------------------------------------------------- Oportunidades
def test_oportunidades_usam_a_conversa_inteira_quando_a_ia_ja_leu(marcas, robo):
    lido, sem_leitura = _lido(marcas, robo), _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone="81987002003")
    _msg(sem_leitura, "Está caro lá")
    pela_memoria, pela_resposta = _oportunidade(lido, "Resumo antigo"), _oportunidade(sem_leitura, "Resumo da resposta")
    pagina = _logar(marcas.ms_admin).get("/oportunidades").text
    cartoes = {i: re.search(rf'id="op-{i}".*?(?=<div class="cartao op-card|$)', pagina, re.S).group(0)
               for i in (pela_memoria, pela_resposta)}
    lida, crua = cartoes[pela_memoria], cartoes[pela_resposta]
    assert "Usa a Empresa X e acha caro." in lida and "Resumo antigo" not in lida
    assert "Necessidade:</b> renovação de 20 certificados" in lida and "RESPONDER" in lida and "Qualificando" in lida
    assert "?text=Entendi%2C%20Jo%C3%A3o" in lida and f'data-so-copiar="sugestao-{pela_memoria}"' in lida
    assert "Resumo da resposta" in crua and "?text=" not in crua
    assert all("2. O que o lead respondeu" in c and "3. O que a IA entendeu" in c for c in cartoes.values())


# ---------------------------------------------------------------- Conversas
def _faixa(c, fone=FONE, numero="principal") -> str:
    r = c.get(f"/conversas/api/memoria/{fone}?numero={numero}")
    assert r.status_code == 200
    return r.text


def test_a_faixa_das_conversas_sugere_e_nunca_envia(marcas, robo):
    lead = _lido(marcas, robo)
    _wl(marcas.ms, FONE, "Está caro lá", dele=True)
    faixa = _faixa(_logar(marcas.ms_admin))
    assert "Qualificando" in faixa and "Perguntar quanto ele paga hoje." in faixa and f"/leads/{lead}#handoff" in faixa
    assert 'data-usar="mem-sugestao"' in faixa and "Entendi, João. E hoje sai por quanto cada um?" in faixa
    assert "<form" not in faixa and "<html" not in faixa  # nada aqui envia: o texto vai para a caixa de escrever
    tela = _logar(marcas.ms_admin).get("/conversas").text
    assert 'id="c-memoria"' in tela and "/conversas/api/memoria/" in tela


def test_a_faixa_e_so_do_lead_da_marca_do_numero_e_de_quem_abre_o_numero(marcas, robo):
    with sessao() as db:
        db.add_all([ConexaoWhatsApp(id="memoria-certy", nome="Número da Certy", tenant_id=marcas.certy,
                                    dono_id=marcas.certy_admin.id),
                    ConexaoWhatsApp(id="memoria-admin", nome="Número do administrador", tenant_id=marcas.ms,
                                    dono_id=marcas.ms_admin.id)])
    _lido(marcas, robo)
    _wl(marcas.certy, FONE, "Oi, Certy", dele=True, conexao="memoria-certy")
    _wl(marcas.ms, FONE, "Oi, MS", dele=True, conexao="memoria-admin")
    certy, admin, vendedora = (_logar(q) for q in (marcas.certy_admin, marcas.ms_admin, marcas.ms_vendedora))
    assert _faixa(certy, numero="memoria-certy") == "" and _faixa(certy, numero="memoria-admin") == ""
    assert "Qualificando" in _faixa(admin, numero="memoria-admin")
    assert _faixa(vendedora, numero="memoria-admin") == "" and _faixa(admin, fone="81987009999") == ""


def test_o_numero_que_saiu_do_sistema_continua_da_marca_dele(marcas, robo):
    """O mesmo contato é lead das duas marcas e falou com a Certy por um número já removido. O Admin Master, fora das marcas,
    vê o lead e a memória da Certy, não os da MS."""
    fone, numero = "81987002044", f"u{marcas.certy_admin.id}-0a1b2c3d"
    da_certy = _lead(marcas.certy, dono=marcas.certy_admin.id, fone=fone)
    _msg(da_certy, "Pode explicar como funciona?", ha=60)
    _responde(robo, resumo="Quer saber como funciona.", acao="responder", acao_texto="Explicar a parceria.")
    memoria.ler(da_certy)
    da_ms = _lido(marcas, robo, fone=fone)
    _wl(marcas.certy, fone, "Pode explicar como funciona?", dele=True, conexao=numero)
    c = _logar(SimpleNamespace(email="admin@teste.com.br"))
    faixa, aberta = _faixa(c, fone, numero), c.get(f"/conversas/api/conversa/{fone}?numero={numero}").json()
    assert aberta["removido"] and aberta["lead"]["id"] == da_certy
    assert "Explicar a parceria." in faixa and f"/leads/{da_ms}" not in faixa and "Empresa X" not in faixa


# ---------------------------------------------------------------- o retorno combinado
def test_ja_falei_e_adiar_na_ficha(marcas, robo):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    _msg(lead, "me chama mês que vem", ha=60)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    (tarefa,) = _retornos(lead)
    c = _logar(marcas.ms_vendedora)
    pagina = c.get(f"/leads/{lead}").text
    cartao = _texto(_cartao(pagina))
    assert f"Retorno combinado em {tarefa.data:%d/%m/%Y}" in cartao and 'ele disse "mês que vem"' in cartao
    assert "Estágio Retorno combinado" in cartao and "Próxima ação Aguardar" in cartao
    novo = date.today() + timedelta(days=45)
    dados = {"csrf": csrf_de(pagina), "voltar_para": f"/leads/{lead}#handoff"}
    c.post(f"/agenda/{tarefa.id}/remarcar", data={**dados, "data": novo.isoformat()})
    assert _retornos(lead)[0].data == novo
    pagina = c.post(f"/agenda/{tarefa.id}/feita", data=dados).text
    assert _retornos(lead)[0].status == "feita" and "Retorno combinado em" not in _texto(_cartao(pagina))


def test_quem_marca_como_atendido_fica_com_o_retorno(marcas, robo):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    _msg(lead, "me chama mês que vem", ha=60)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    assert _retornos(lead)[0].usuario_id == marcas.ms_vendedora.id
    op = _oportunidade(lead)
    c = _logar(marcas.ms_admin)
    c.post(f"/oportunidades/{op}/atendida", data={"csrf": csrf_de(c.get("/oportunidades").text)})
    assert _retornos(lead)[0].usuario_id == marcas.ms_admin.id


# ---------------------------------------------------------------- a resposta automática a "me chama depois"
def test_me_chama_mes_que_vem_ganha_resposta_sem_pergunta_e_vai_para_a_equipe(marcas, monkeypatch):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    monkeypatch.setattr(sdr.ia, "disponivel", lambda: True)
    monkeypatch.setattr(sdr.ia, "perguntar", lambda *a, **k: {
        "classe": "PEDIU PARA CHAMAR DEPOIS", "interesse": "médio", "objecoes": [], "resumo": "Quer falar mês que vem.",
        "proximo_passo": "Chamar no mês que vem", "pergunta_basica": "", "contato_indicado": ""})
    with sessao() as db:
        analise = sdr.processar_resposta(db, db.get(Lead, lead), "Agora não dá. Me chama mês que vem", "whatsapp")
    assert analise["classe"] == "PEDIU PARA CHAMAR DEPOIS" and "?" not in analise["resposta_sugerida"]
    assert analise["resposta_sugerida"].startswith("Combinado!")
    with sessao() as db:
        op = db.execute(select(Oportunidade).where(Oportunidade.lead_id == lead)).scalars().one()
        assert op.temperatura == "morna" and op.proximo_passo == "Chamar no mês que vem"
        assert db.get(Lead, lead).automacao_pausada and db.get(Lead, lead).status != "Perdido"


# ---------------------------------------------------------------- no que deu o atendimento
def test_o_resultado_do_atendimento_com_um_clique(marcas, robo):
    lead = _lido(marcas, robo)
    op = _oportunidade(lead)
    c = _logar(marcas.ms_vendedora)
    csrf = csrf_de(c.get("/oportunidades").text)
    c.post(f"/oportunidades/{op}/resultado", data={"csrf": csrf, "resultado": "Vendeu"})  # ainda não foi atendida
    with sessao() as db:
        assert (db.get(Oportunidade, op).status, db.get(Oportunidade, op).motivo) == ("nova", "")
    c.post(f"/oportunidades/{op}/atendida", data={"csrf": csrf})
    pagina = c.get("/oportunidades?ver=atendidas").text
    assert "No que deu?" in pagina and "Resultado:</b>" not in pagina
    pagina = c.post(f"/oportunidades/{op}/resultado", data={"csrf": csrf, "resultado": "Vendeu"}).text
    assert "Resultado:</b> Vendeu" in pagina and "Mudar o resultado" in pagina
    with sessao() as db:
        assert db.execute(select(Historico.descricao).where(
            Historico.lead_id == lead, Historico.descricao.like("Resultado do atendimento: Vendeu%"))).scalar()
    assert c.post(f"/oportunidades/{op}/resultado", data={"csrf": csrf, "resultado": "Comprou tudo"}).status_code == 404
    cartao = _texto(_cartao(c.get(f"/leads/{lead}").text))
    assert "Estágio Conversão" in cartao and "Resultado até aqui Vendeu" in cartao and "Próxima ação" not in cartao
    c.post(f"/oportunidades/{op}/resultado", data={"csrf": csrf, "resultado": ""})
    with sessao() as db:
        assert db.get(Oportunidade, op).motivo == ""


def test_o_filtro_acha_quem_ninguem_anotou_no_que_deu(marcas, robo):
    """"144 responderam e ninguém anotou no que deu": o aviso levava para a lista inteira, uma por uma."""
    ops = {}
    for n, resultado in enumerate(("", "Vendeu", "Não quis")):
        lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=f"8198700205{n}")
        ops[resultado] = _oportunidade(lead)
        with sessao() as db:
            op = db.get(Oportunidade, ops[resultado])
            op.status, op.motivo, op.assumida_em = "assumida", resultado, agora()
    c = _logar(marcas.ms_vendedora)

    def mostra(filtro) -> set[str]:
        pagina = c.get(f"/oportunidades?ver=atendidas&{filtro}").text
        return {r for r, op in ops.items() if f'id="op-{op}"' in pagina}

    assert mostra("") == set(ops) and mostra("resultado=falta") == {""} and mostra("resultado=Vendeu") == {"Vendeu"}
    assert mostra("resultado=inventado") == set(ops)
    pagina = c.get("/oportunidades?ver=atendidas&resultado=falta").text
    assert 'name="voltar_para" value="/oportunidades?ver=atendidas&amp;resultado=falta"' in pagina  # continua na lista ao anotar
    assert "No que deu" in pagina and re.search(rf"Falta anotar\W+<[^>]+>{len(re.findall(r'id="op-', pagina))}<", pagina)
    assert "Falta anotar" not in c.get("/oportunidades?resultado=falta").text  # nas Novas não há o que anotar


def test_atender_ja_com_o_resultado_que_a_conversa_mostra(marcas, robo):
    lead = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=FONE)
    _msg(lead, "me chama mês que vem", ha=60)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    op = _oportunidade(lead)
    c = _logar(marcas.ms_admin)
    pagina = c.get("/oportunidades").text
    assert "<option selected>Combinou retorno</option>" in pagina
    resposta = c.post(f"/oportunidades/{op}/atendida", data={"csrf": csrf_de(pagina), "resultado": "Combinou retorno"}).text
    assert "O dia que ele pediu já está marcado." in resposta
    with sessao() as db:
        assert (db.get(Oportunidade, op).status, db.get(Oportunidade, op).motivo) == ("assumida", "Combinou retorno")


def test_nao_quis_encerra_ate_ele_voltar_a_falar(marcas, robo):
    lead = _lido(marcas, robo, retorno=_pede_retorno(date.today() + timedelta(days=30), mensagem=2, frase="Está caro lá"))
    assert [t.status for t in _retornos(lead)] == ["pendente"]
    op = _oportunidade(lead)
    c = _logar(marcas.ms_admin)
    c.post(f"/oportunidades/{op}/atendida", data={"csrf": csrf_de(c.get("/oportunidades").text), "resultado": "Não quis"})
    with sessao() as db:
        v = memoria.visao(db, db.get(Usuario, marcas.ms_admin.id), db.get(Lead, lead))
        assert (v["etapa"]["codigo"], v["acao"]["codigo"], v["resultado"]) == ("sem_interesse", "encerrar", "Não quis")
        assert not v["espera"] and v["mensagem"] == "" and v["retorno"] is None
    assert [t.status for t in _retornos(lead)] == ["cancelada"]
    _msg(lead, "Pensei melhor, me manda o preço", quando=agora() + timedelta(seconds=2))
    with sessao() as db:
        v = memoria.visao(db, db.get(Usuario, marcas.ms_admin.id), db.get(Lead, lead))
        assert (v["etapa"]["codigo"], v["acao"]["codigo"], v["espera"]) == ("qualificando", "responder", True)


# ---------------------------------------------------------------- Dashboard: quem precisa de mim hoje
def _hoje(quem) -> dict:
    with _Sessao(quem) as consultas:
        itens = hoje.itens(consultas.db, consultas.usuario)
        return {grupo: [i["lead"].id for i in itens[grupo]] for grupo in ("retomar", "retomar_depois", "escreveram")} | {
            "tarefas": [i["t"].lead_id for i in itens["tarefas"]], "total": itens["total"], "atrasadas": itens["atrasadas"]}


def _retorno_em(marcas, robo, dias, fone, dono=None) -> int:
    """Um lead que pediu para falar depois; a tarefa fica para daqui a `dias` (negativo = atrasada)."""
    lead = _lead(marcas.ms, dono=dono or marcas.ms_vendedora.id, fone=fone)
    _msg(lead, "me chama mês que vem", ha=60)
    _responde(robo, acao="aguardar", retorno=_pede_retorno(date.today() + timedelta(days=30)))
    memoria.ler(lead)
    with sessao() as db:
        db.execute(select(Tarefa).where(Tarefa.lead_id == lead)).scalars().one().data = date.today() + timedelta(days=dias)
    return lead


def test_o_dashboard_mostra_os_retornos_combinados(marcas, robo):
    atrasado, de_hoje, logo, longe = (_retorno_em(marcas, robo, dias, f"8198700301{i}")
                                      for i, dias in enumerate((-2, 0, 5, 20)))
    do_admin = _retorno_em(marcas, robo, 0, "81987003019", dono=marcas.ms_admin.id)
    dela, dele, certy = (_hoje(q.id) for q in (marcas.ms_vendedora, marcas.ms_admin, marcas.certy_admin))
    assert dela["retomar"] == [atrasado, de_hoje] and dela["retomar_depois"] == [logo]
    assert set(dele["retomar"]) == {atrasado, de_hoje, do_admin}  # o administrador acompanha a equipe
    assert longe not in dela["retomar_depois"] and not (dela["tarefas"] or certy["retomar"])
    assert dela["atrasadas"] == 1
    c = _logar(marcas.ms_vendedora)
    pagina = c.get("/").text
    quadro = pagina[pagina.index('id="hoje"'):pagina.index("Retornos combinados") + 6000]
    assert "Retornos combinados" in quadro and "vai falar com o sócio" in quadro and "Nos próximos 7 dias: 1" in quadro
    assert "?text=Oi%2C%20Jo%C3%A3o%21" in quadro and "Já falei" in quadro and "Adiar" in quadro
    (tarefa,) = _retornos(de_hoje)
    r = c.post(f"/agenda/{tarefa.id}/feita", data={"csrf": csrf_de(pagina), "voltar_para": "/#hoje"}, follow_redirects=False)
    assert r.headers["location"] == "/#hoje" and _hoje(marcas.ms_vendedora.id)["retomar"] == [atrasado]


def test_com_o_modulo_desligado_o_retorno_fica_nas_tarefas(marcas, robo):
    lead = _retorno_em(marcas, robo, 0, "81987003020")
    with sessao() as db:
        gravar_config_da_ar(db, marcas.ms, "modulo_agente", "0")
    c = _logar(marcas.ms_vendedora)
    pagina = c.get("/").text
    assert "Retornos combinados" not in pagina and "Suas tarefas de hoje e atrasadas" in pagina
    assert f"/leads/{lead}" in pagina


def test_o_dashboard_do_admin_master_abre_com_uma_marca_sem_o_modulo(marcas, robo):
    """Ele vê os leads de todas as marcas: os da que está com o módulo desligado saem do quadro, e a tela abre."""
    _retorno_em(marcas, robo, 0, "81987003021")
    _msg(_lead(marcas.ms, dono=marcas.ms_vendedora.id, fone="81987003022"), "E aí, conseguiram ver?", ha=120)
    master = _logar(SimpleNamespace(email="admin@teste.com.br"))
    for ligado in ("1", "0"):
        with sessao() as db:
            gravar_config_da_ar(db, marcas.ms, "modulo_agente", ligado)
        pagina = master.get("/")
        assert pagina.status_code == 200
        assert [quadro in pagina.text for quadro in ("Retornos combinados", "Escreveram de novo")] == [ligado == "1"] * 2


def test_quem_escreveu_de_novo_aparece_ate_alguem_responder(marcas, robo):
    respondido, espera, velho, com_resposta_nova = (
        _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone=f"8198700303{i}") for i in range(4))
    for lead in (respondido, espera, com_resposta_nova):
        _msg(lead, "E aí, conseguiram ver?", ha=120)
    _msg(velho, "E aí, conseguiram ver?", ha=60 * 24 * 20)
    _msg(respondido, "Conseguimos sim!", dele=False, ha=30)
    _oportunidade(com_resposta_nova)  # já está nas respostas da equipe
    c = _logar(marcas.ms_vendedora)
    assert _hoje(marcas.ms_vendedora.id)["escreveram"] == [espera] == _hoje(marcas.ms_admin.id)["escreveram"]
    assert _hoje(marcas.certy_admin.id)["escreveram"] == []
    pagina = c.get("/").text
    assert "Escreveram de novo" in pagina and "espera há 2 h" in pagina
    r = c.post(f"/leads/{espera}/contato", follow_redirects=False, data={
        "csrf": csrf_de(pagina), "canal": "whatsapp", "descricao": "Lead respondido (anotado no Dashboard).",
        "voltar_para": "/#hoje"})
    assert r.headers["location"] == "/#hoje" and _hoje(marcas.ms_vendedora.id)["escreveram"] == []
    r = c.post(f"/leads/{espera}/contato", follow_redirects=False, data={
        "csrf": csrf_de(pagina), "canal": "whatsapp", "voltar_para": "https://exemplo.com.br"})
    assert r.headers["location"] == f"/leads/{espera}"


# ---------------------------------------------------------------- o agente do balão
def test_o_agente_recebe_a_memoria_e_a_campanha_do_lead(marcas, robo):
    lead = _lido(marcas, robo)
    with _Sessao(marcas.ms_vendedora.id) as consultas:
        dados = consultas.lead(lead)
        guardado = dados["memoria"]
        assert guardado["etapa_da_conversa"] == "Qualificando" and guardado["resumo"] == "Usa a Empresa X e acha caro."
        assert guardado["o_que_ele_ja_contou"]["Fornecedor atual"] == "Empresa X"
        assert guardado["proxima_acao"].startswith("Responder · Perguntar quanto ele paga hoje.")
        assert "campanha_que_falou_com_ele" not in dados  # a campanha é do administrador: ela não abre
        assert FONE not in agente_ferramentas.executar(consultas, "get_lead", {"lead_id": lead})[0]
    with _Sessao(marcas.ms_admin.id) as consultas:
        assert consultas.lead(lead)["campanha_que_falou_com_ele"]["nome"] == "Memorável campanha"
    resumo = _perguntar(_logar(marcas.ms_vendedora), atalho="resumir_lead",
                        pagina=f"/leads/{lead}").json()["mensagens"][1]["texto"]
    for trecho in ("Etapa da conversa: Qualificando, interesse alto", "O que já se sabe: Usa a Empresa X e acha caro.",
                   "fornecedor atual: Empresa X", "Objeções: preço (em aberto)", "Próxima ação: Responder"):
        assert trecho in resumo, (trecho, resumo)


def test_o_agente_conta_quem_pediu_retorno_e_quem_escreveu_de_novo(marcas, robo):
    retorno = _retorno_em(marcas, robo, 0, "81987003040")
    de_novo = _lead(marcas.ms, dono=marcas.ms_vendedora.id, fone="81987003041")
    _msg(de_novo, "Conseguiram ver?", ha=180)
    with _Sessao(marcas.ms_vendedora.id) as consultas:
        d = consultas.para_hoje()
        assert [i["lead_id"] for i in d["retornos_combinados_ate_hoje"]["lista"]] == [retorno]
        assert d["retornos_combinados_ate_hoje"]["lista"][0]["mensagem_pronta"].startswith("Oi, João!")
        assert [i["lead_id"] for i in d["escreveram_de_novo_e_esperam"]["lista"]] == [de_novo]
        assert {retorno, de_novo} <= consultas.leads  # anonimizar um deles apaga a resposta que o cita
    texto = _perguntar(_logar(marcas.ms_vendedora), atalho="contatar_hoje", pagina="/").json()["mensagens"][1]["texto"]
    assert "Retornos combinados" in texto and "Escreveram de novo" in texto and "espera há 3 h" in texto


# ---------------------------------------------------------------- o limite de leituras
def test_so_o_admin_master_muda_quantas_conversas_a_ia_le(marcas, robo):
    _lido(marcas, robo)
    c = _logar(marcas.ms_admin)
    pagina = c.get("/agente").text
    assert "Hoje: 1 de 40 conversas lidas" in pagina and 'name="limite_memoria"' not in pagina
    c.post("/agente/configurar", data={"csrf": csrf_de(pagina), "marca": str(marcas.ms), "limite_memoria": "0"})
    with sessao() as db:
        assert memoria.limite_do_dia(db, marcas.ms) == 40
        assert db.execute(select(UsoMemoria.leituras).where(UsoMemoria.tenant_id == marcas.ms)).scalar() == 1
    master = _master_dentro(marcas.ms)
    pagina = master.get("/agente").text
    assert 'name="limite_memoria"' in pagina and "US$ 0,03" in pagina  # a leitura entra no custo do mês
    master.post("/agente/configurar", data={"csrf": csrf_de(pagina), "marca": str(marcas.ms), "limite_memoria": "0"})
    with sessao() as db:
        assert memoria.limite_do_dia(db, marcas.ms) == 0 and memoria.limite_do_dia(db, marcas.certy) == 40


def test_ficha_com_a_ia_desligada_nao_oferece_a_leitura(marcas, robo, monkeypatch):
    lead = _lido(marcas, robo)
    c = _logar(marcas.ms_vendedora)
    _msg(lead, "Oi?", ha=1)
    assert "Ler a conversa agora" in c.get(f"/leads/{lead}").text
    monkeypatch.setattr(agente_ia, "disponivel", lambda: False)
    pagina = c.get(f"/leads/{lead}").text
    assert "Ler a conversa agora" not in pagina and "Memória do lead" in pagina and "Fornecedor atual" in pagina
