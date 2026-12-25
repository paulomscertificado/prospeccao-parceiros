"""A leitura da resposta tirava da lista (ou tratava como robô) quem não pediu para sair (achado em 23 e 24/12/2026, corrigido em
25/12/2026): a palavra "sair" em outra conversa, a opção de saída do menu de um robô, o nosso rodapé na resposta por e-mail que
cita a nossa mensagem, e a pessoa que escreve uma frase de robô. As frases são inventadas. A regra: quem pede para sair com
clareza sai na hora, e na dúvida a IA ou uma pessoa lê; ninguém que fala em sair continua recebendo."""

import email
import itertools
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app import config, ia, mensagens, pedido_de_saida, rotinas, sdr
from app.banco import agora, sessao
from app.integracoes import email_imap, email_smtp, whatsapp_cloud, whatsapp_leads
from app.integracoes.email_imap import sem_citacao
from app.leads_servico import criar_lead
from app.modelos import Campanha, Lead, MemoriaLead, Mensagem, Oportunidade, Tarefa, Usuario

_fone = itertools.count(81966200001)

SAEM = [  # as da tarefa primeiro
    "SAIR", "sair por favor", "Quero sair", "quero sair da lista", "Gostaria de sair.", "Como faço para sair?", "me tira da lista",
    "Não quero receber mais",
    "sair", "Sair.", "SAIR!!", "*SAIR*", '"SAIR"', "sair pfv", "SAIR obrigado", "Sair agora", "Sair!!! Já pedi", "sairrr", "Sair ✋", "👎 sair",
    "Sair\n\nAtenciosamente,\nJoão\nContador", "SAIR\nEnviado do meu iPhone", "Sair - não tenho interesse", "SAIR ja renovei",
    "Por favor, sair", "Boa tarde, sair", "Bom dia. SAIR", "Olá, SAIR por favor", "0 - Sair", "1 sair", "Digite SAIR",
    "Já respondi SAIR", "Já mandei sair 3 vezes", "Eu já pedi pra sair", "pedi pra sair da lista", "resposta: SAIR", "a opção é sair",
    "quero sair desse grupo", "quero sair disso", "quero sair daqui", "Quero sair dessas mensagens", "Quero sair do sistema de vocês",
    "quero sair da base de vocês", "quero sair, para de mandar", "Quero sair e não receber mais", "Desejo sair", "Queremos sair",
    "Prefiro sair", "Preciso sair dessa lista", "Vou sair da lista", "me ajuda a sair da lista de vocês", "Tem como sair da lista?",
    "Posso sair?", "Oi, posso sair?", "SAIR e me remover da lista", "Descadastrar o meu número", "Solicito sair da lista",
    "sair desta lista por favor", "exclui meu número, quero sair", "Obrigado. Sair.", "Boa tarde! Sair, encerrar conversa",
    "Boa tarde! Sair e encerrar o atendimento",
    "Por favor, quero\nsair da lista", "me tirem da lista", "me tira dessa lista por favor", "Me remove da lista", "Favor me remover da lista",
    "Favor retirar meu número da lista", "Tira meu número da sua lista", "retire meu contato", "Excluir meu contato por favor",
    "Remover meu número", "Não quero mais receber", "Não me mandem mais mensagens", "não mandem mais nada", "Não entre mais em contato",
    "Não desejo mais receber mensagens", "Gostaria de não receber mais mensagens", "Pare", "PARE!", "Parem de me mandar mensagem",
    "Para de me mandar mensagem", "parem com essas mensagens", "Descadastrar", "me descadastra", "Não autorizo o envio de mensagens",
    "cancelar", "Cancelar inscrição", "STOP", "Já pedi para não mandar mensagem",
    # com uma frase que robô também usa
    "Agradecemos o contato, mas por favor não entre em contato novamente", "Agradecemos o contato. Favor nos remover da lista",
    "Agradecemos o contato, favor retirar nosso número da lista de vocês", "Para de me mandar mensagem automática",
    "Obrigado por entrar em contato. Sair.", "Estou de férias e não quero receber mensagem, sair",
    "Vocês são robô? Não quero mais mensagem de chatbot, me tira daqui",
    # a palavra do robô, mas é ele quem pede
    "Digitei SAIR e continuam mandando, quero sair", "Digite SAIR não funciona, quero sair",
    # outras palavras para o mesmo pedido
    "Não quero mais mensagens", "Não quero mais avisos", "não quero mais contato", "Chega de mensagem", "Sem mais mensagens, por favor",
    "Pode parar", "tá bom, pode parar", "Deixem de mandar mensagem", "Favor não contatar", "Não me contatem mais", "Me exclui", "Me tira",
    "Pode me tirar?", "Quero ser removido da lista", "Gostaria de ser retirado da lista", "Unsubscribe", "opt-out", "desinscrever",
    "Agradecemos o contato. Parem", "Agradecemos o contato. Remover", "Agradecemos o contato. Cancelar",
    "Não quero mais contato com vocês", "Não quero mais e-mails de vocês", "Quantas vezes tenho que pedir pra sair?", "não adianta pedir pra sair",
    "Escrevi sair e vocês continuam mandando", "Tô pedindo pra sair faz tempo", "Me ajudem a sair", "sair do grupo", "sair do cadastro de vocês",
    "Favor não enviar mais", "Nunca mais me mande mensagem", "me tirem daí", "Removam", "removame por favor", "Peço a exclusão do meu contato",
    "Já descadastrado",
    "Solicitamos a remoção do nosso e-mail da base de dados", "Cancelar assinatura", "Não quero mais receber mensagens de certificado digital",
    "Estou ausente por luto na família, por favor não me mandem mensagem", "não mande mais nada pra mim",
]

OUTRO_SAIR = [
    "Quanto vai sair o A1?", "Sairia por quanto?", "Vou sair agora, me liga amanhã",
    "Quando sair o certificado do outro sócio eu falo com vocês",
    "Quanto vai sair?", "Bom dia! Quanto vai sair o e-CNPJ A1?", "qto vai sair", "vai sair por qto?", "Sairia por quanto pra 3 clientes?",
    "Se eu fizer 5 vai sair mais barato?", "tem como sair mais em conta?", "Demora pra sair?", "Quando vai sair o certificado?",
    "quando sair me avisa", "Assim que sair o boleto me manda", "O pagamento vai sair amanhã", "Tem que sair hoje, me liga",
    "precisa sair até sexta", "Vou sair de férias, me chama em fevereiro", "vou sair pra almoçar já te respondo",
    "vou ter que sair agora, amanhã te respondo", "tive que sair, podemos falar amanhã?", "acabei de sair de uma reunião, pode ligar",
    "me liga antes de eu sair", "Quero sair da certificadora atual, como funciona com vocês?", "Quero sair do meu contador atual",
    "O sócio vai sair da empresa, preciso de um certificado novo", "o João vai sair da sociedade", "A nota precisa sair no CNPJ da matriz",
    "Tem como sair ainda hoje?", "Dá pra sair hoje ainda?", "Queremos sair do Simples, vocês ajudam com o certificado?",
    "Quero saber quanto vai\nsair o certificado", "Não quero sair, pode continuar mandando",
    # o que o ensaio com as mensagens de verdade mostrou (frases trocadas)
    "Preciso sair daqui a pouco", "tenho que sair daqui a 10 minutos", "Estou em uma reunião que não posso sair", "É pra sair do grupo?",
    "Sair do MEI vale a pena?", "sair do papel e ir pro digital", "Não quero mais contato com a minha certificadora atual, quero vocês",
    "Não quero mais e-mail da outra certificadora", "Chega de mensagem de erro no certificado", "Quero ser retirado da lista de espera",
    "O cliente pediu para ser removido da lista de sócios", "Prefiro não receber por e-mail, pode ser whatsapp", "me tira uma dúvida",
    "Me tira por favor uma dúvida", "Parar para pensar é importante, me manda a proposta", "Remover o cadastro do sócio que saiu",
    "Cancelar meu contato com a certificadora atual demora?", "Cancelar a inscrição estadual do cliente, vocês fazem?",
    "Quando chega o e-mail do certificado?", "Não chega e-mail pra mim", "Não deixem de enviar a nota fiscal", "Sair e entrar de novo resolve?",
    "Vou ter que sair, mais tarde te chamo", "O valor que sairia o certificado é esse mesmo?",
    # de outro assunto, com palavras de quem pede para sair
    "Favor cancelar este protocolo", "Se puder tirar esse e-mail do certificado", "Preciso cadastrar o cartão e descadastrar o token antigo",
    "Cancelar a reunião de amanhã", "Remover o sócio antigo do certificado", "Pedi para vocês mandarem a proposta",
    "Cancelar?? não, eu quero é renovar", "o CPF do sócio antigo ainda aparece, tem como tirar do cadastro?",
    "Fui descadastrado do portal da prefeitura",
    # não querer uma coisa não é não querer nada
    "não manda mais áudio, escreve por favor", "Não queremos receber token, só o A1 em arquivo", "Não me mande boleto, prefiro pix",
    "Não me chama mais nesse número, meu novo é o final 0001, quero fechar", "Quando vence, o sistema para de enviar as notas?",
    "O emissor para de mandar a nota quando o certificado vence?", "Não quero mais receber por correio, só por aqui",
    "Me avisa quando o certificado do cliente\nsair, por favor", "Aguardo o boleto da renovação dos dois sócios\nsair. Obrigado",
]

ROBOS_COM_SAIDA = [
    "Olá! Digite 1 para Fiscal, 2 para Pessoal ou 0 para sair.", "Escolha uma opção:\n1 - Fiscal\n2 - Pessoal\n3 - Contábil\n0 - Sair",
    "Digite SAIR para encerrar o atendimento.", "Digite *sair* a qualquer momento para encerrar o atendimento.",
    "Para sair do atendimento, digite 0.", "Tecle 0 para sair", "Olá! Recebemos sua mensagem. Digite SAIR para encerrar.",
    "Olá! Seja bem-vindo à Exemplo Contabilidade.\n\n*1* - Financeiro\n*2* - Fiscal\n*3* - Pessoal\n*0* - Sair do atendimento",
    "Atendimento automático. Envie SAIR se não quiser mais receber mensagens.", "1️⃣ Comercial\n2️⃣ Suporte\n3️⃣ Financeiro\n0️⃣ Sair",
    "Selecione uma opção abaixo:\n[1] Vendas\n[2] Suporte\n[0] Sair", "Não entendi. Digite 0 para sair ou # para voltar ao menu.",
    "Olá! Escolha o setor:\n1. Contábil\n2. Fiscal\n3. RH\n9. Sair", "Posso ajudar em algo mais?\n1 - Sim\n2 - Não\n0 - Sair",
    "Digite:\n1 para falar com o Fiscal\n2 para falar com o Pessoal\n0 para sair", "Clique em uma opção: Comercial | Financeiro | Sair",
    "Olá! Para continuar, escolha:\nA - Quero ser cliente\nB - Já sou cliente\nC - Sair",
    "Para se descadastrar da nossa lista, responda SAIR. Agradecemos o contato!", "Se quiser cancelar o atendimento, digite CANCELAR.",
    "Bem-vindo(a) à Exemplo! Se não quiser mais receber nossas mensagens, digite SAIR.",
    "Sua sessão expirou por inatividade. Digite SAIR para encerrar ou MENU para voltar.",
    "Como podemos ajudar?\n[ 1 ] Financeiro\n[ 2 ] Fiscal\n[ SAIR ] Encerrar atendimento", "Não entendi. SAIR - encerrar atendimento",
    "Menu principal\n1 Boletos\n\u200bSAIR encerrar atendimento", "Obrigado pela avaliação! \u200b SAIR encerrar atendimento",
    "Clique aqui para cancelar o recebimento",
]

GENTE = [
    "Você é um chatbot?", "Estou de férias, me chama em janeiro",
    "Isso é mensagem automática?", "Isso é uma resposta automática?", "Quero falar com uma pessoa, não com chatbot",
    "Não quero falar com assistente virtual, tem alguém aí?", "Estou falando com um assistente virtual?",
    "Estou de férias, mas tenho interesse sim. Me liga dia 5", "Estou de férias, volto dia 10, pode me chamar depois disso",
    "Estou ausente hoje, me liga amanhã", "Obrigado por entrar em contato! Tenho interesse, pode me ligar?",
    "Obrigada por entrar em contato! Quero renovar sim, quanto fica?", "Agradecemos o contato! Pode mandar a proposta, sim.",
    "Agradecemos o contato! Temos interesse na parceria.", "Agradecemos o contato, me chama em março",
    "Aguarde um momento que já te mando os documentos", "Aguarde um momento, vou chamar o responsável",
    "Recebi uma mensagem automática de vocês dizendo que vence amanhã, é isso mesmo?",
    "Estamos fora do horário de atendimento, mas pode falar comigo, sou o dono",
    "Oi! Preciso de:\n1 - e-CNPJ da padaria\n2 - e-CPF do sócio\n3 - e-CPF da esposa",
    "Me passa o preço dessas opções:\n1 - A1 de 1 ano\n2 - A3 de 3 anos\n3 - Nuvem",
    "O link expirou por inatividade, manda outro por favor?", "Vou ver com meu sócio e retornaremos em breve. Vocês emitem hoje?",
    "Agradecemos o contato, quanto custa o A1?", "Agradecemos o contato, mas já temos quem faça.",
    "Agradecemos seu contato, mas quem decide é o Dr. Exemplo.",
    "Agradecemos o contato. Qual o diferencial em relação às outras?", "Obrigado por entrar em contato, mas o escritório fechou.",
    "Aguarde um instante por favor, estou com cliente na sala", "Prezada, agradecemos o contato. Favor enviar a apresentação da empresa.",
    "Agradecemos o contato! Vamos analisar e retornamos.", "Agradecemos o contato, nossa parceira atual atende bem.",
    "Estou de férias, volto dia 10 e a gente conversa", "No momento não estamos precisando, obrigada!", "É chatbot ou é gente de verdade?",
    "1) sim\n2) não\n3) só no fim do ano",
]

# pedem para parar de um jeito educado ou fora do comum, com frase de robô: até 25/12/2026 eram tomados por robô e continuavam recebendo
PEDIDOS_EDUCADOS = [
    "Agradecemos o contato, contudo pedimos que interrompam o envio de mensagens.", "Agradecemos o contato e solicitamos a baixa do nosso cadastro.",
    "Recebemos sua mensagem pela quinta vez. Chega!", "Agradecemos o contato. Nosso escritório não autoriza o uso deste número para propaganda.",
    "Obrigado por entrar em contato, agora por favor parem.", "Chega de mensagem automática no meu celular.", "Não respondo chatbot, me esquece",
    "Nosso horário de atendimento é até 18h e vocês mandam mensagem às 21h! Não façam mais isso.", "Já que é chatbot: cancele meu cadastro.",
    "Recebemos sua mensagem e não autorizamos o tratamento dos nossos dados", "Estou de férias e esse número é particular, exclua",
    "Agradecemos a sua mensagem, porém este número deve ser excluído do cadastro de vocês.", "Agradecemos seu contato, dispensamos novos envios.",
]

ROBOS = [  # os mesmos assuntos, na voz do robô: a sequência continua e ninguém responde a ele (queixa de 17/11/2026)
    "Olá! Eu sou o chatbot da Exemplo Contabilidade. Como posso te ajudar?", "Olá, sou a assistente virtual da Exemplo, tudo bem?",
    "Esta é uma mensagem automática, por favor não responda.", "Olá! Estou de férias e retorno no dia 12. Para urgências, ligue para o escritório.",
    "Exemplo Contabilidade agradece seu contato. Como podemos ajudar?", "Recebemos sua mensagem! Em breve retornaremos.",
    "Digite 1 para o Fiscal e 2 para o Pessoal.",
    "Agradecemos seu contato! Estamos em recesso. Entre em contato a partir de janeiro.",
    "Escolha o assunto:\n1 - Impostos\n2 - Folha\n3 - Certificado digital",
    "Olá! No momento não estamos disponíveis, mas assim que possível retornaremos. Não se preocupe!",
    "Seja bem-vindo! Atendimento exclusivo para clientes.",
    "Olá! Selecione uma opção:\n1 - Quero ser cliente\n2 - Já sou cliente\n3 - Preciso de uma 2ª via\n4 - Tenho interesse em abrir empresa",
    "Seja bem-vindo! Me conta: o que você precisa? Em breve um de nossos especialistas vai te atender.",
    "Olá! No momento estamos ausentes. Me envie sua dúvida e respondo assim que possível. Agradecemos o contato.",
    "Agradecemos o contato! Já te respondo.", "Olá! Você foi removido do menu por inatividade.",
    "Agradecemos o contato. Se não enviar mensagem em 5 minutos, o atendimento será encerrado.",
    "Delivery Status Notification (Failure). Sua mensagem não foi entregue para joao@exemplo.com.br porque o endereço não foi encontrado.",
]
TALVEZ_ROBOS = [  # uma pessoa também escreveria: a IA lê, e ela sabe dizer que é robô
    "Estou de férias até 10/01. Em caso de urgência, me ligue.", "Oiee, não estou agora por aqui! Qualquer urgência pode me ligar.",
    "Agradecemos o contato. Para falar com o financeiro, me chame no outro número.", "Agradecemos o contato. Não aceitamos ligações neste número.",
    "Olá! Se preferir, pode ligar para o nosso telefone fixo. Nosso horário de atendimento é das 8h às 18h.",
    "Olá! Precisa de ajuda? Digite 1 para falar com uma pessoa.", "Agradecemos seu contato! Quer conhecer nossos serviços? Acesse o site.",
    "Olá, sou o contador da Exemplo. Agradecemos sua mensagem, já te retorno.", "Agradecemos o contato. Queremos entender melhor a sua necessidade.",
]


@pytest.mark.parametrize("texto", SAEM)
def test_quem_pede_para_sair_com_clareza_sai_sem_depender_da_ia(texto):
    assert mensagens.pede_opt_out(texto)
    assert sdr.classificar_por_regras(texto)["classe"] == "OPT-OUT" and not sdr.e_de_robo(texto)


@pytest.mark.parametrize("texto", OUTRO_SAIR)
def test_sair_em_outra_conversa_nao_e_pedido_nem_robo(texto):
    assert not mensagens.pede_opt_out(texto)
    assert sdr.classificar_por_regras(texto)["classe"] != "OPT-OUT" and not sdr.e_de_robo(texto)


@pytest.mark.parametrize("texto", ROBOS_COM_SAIDA)
def test_a_opcao_de_saida_e_do_robo(texto):
    assert not mensagens.pede_opt_out(texto) and sdr.robo_com_certeza(texto)
    assert not mensagens.pede_opt_out(pedido_de_saida.util.chave_texto(texto))  # nas contas do aprendizado, o texto chega numa linha só


@pytest.mark.parametrize("texto", GENTE)
def test_gente_com_uma_frase_de_robo_nao_e_robo(texto):
    assert sdr.e_resposta_automatica(texto) and not sdr.robo_com_certeza(texto) and not mensagens.pede_opt_out(texto)


@pytest.mark.parametrize("texto", PEDIDOS_EDUCADOS)
def test_quem_pede_com_educacao_nunca_e_robo(texto):
    assert sdr.e_resposta_automatica(texto) and not sdr.robo_com_certeza(texto)


@pytest.mark.parametrize("texto", [
    "1 - Sim\n2 - Não", "Se não abrir, aperte F5", "Se não funcionar, digite a senha de novo", "Pode cancelar, foi um toque errado",
    "Pode cancelar, foi um clique sem querer", "A escolha é de vocês, pode cancelar", "Não quero mais. Sair encerrar conversa"])
def test_gente_com_as_palavras_do_menu_nao_e_robo(texto):
    """Ordem de tela ("aperte", "digite", "toque") só é do robô quando oferece a saída, no formato de um menu."""
    assert not sdr.e_de_robo(texto) and not mensagens.pede_opt_out(texto)


@pytest.mark.parametrize("texto", ROBOS)
def test_o_robo_continua_robo(texto):
    assert sdr.robo_com_certeza(texto)


@pytest.mark.parametrize("texto", [
    "Para continuar, precisamos do seu consentimento.\n1 - Aceito\n2 - Não aceito e quero sair",
    "Você está na fila. Não envie mais mensagens, senão você volta para o fim da fila."])
def test_o_robo_com_palavras_de_quem_pede_fica_para_alguem_ler(texto):
    assert not mensagens.pede_opt_out(texto) and not sdr.robo_com_certeza(texto)


@pytest.mark.parametrize("texto", TALVEZ_ROBOS)
def test_na_duvida_quem_diz_que_e_robo_e_a_ia(texto):
    assert sdr.e_de_robo(texto) and not sdr.robo_com_certeza(texto)


@pytest.mark.parametrize("frase_de_robo", ["", "Agradecemos o contato. "])
@pytest.mark.parametrize("texto", [
    "me bloqueia por favor", "Vou denunciar como spam", "Vou sair", "Estou de férias e vou sair do ar", "Não liguem mais, por favor", "Já deu",
    "Não estou conseguindo sair", "Pare com isso", "Chega!", "Para!", "Sai fora", "Tira", "Encerrar", "Quero cancelar", "Excluir", "Não insistam",
    "Não perturbe", "Não quero ser incomodado", "Não quero mais nada", "Apague meus dados", "Exclusão dos meus dados conforme LGPD",
    "Esquece meu número", "não me envie nada", "Não envie mensagens para este número", "Interromper mensagens", "Não autorizamos o uso dos dados"])
def test_quem_fala_em_sair_sem_clareza_nunca_e_robo(texto, frase_de_robo):
    """Sem pedido claro, a IA ou uma pessoa lê: a sequência para do mesmo jeito."""
    assert not sdr.e_de_robo(frase_de_robo + texto)


@pytest.mark.parametrize("texto, preco", [("Quanto vai sair o A1?", True), ("Sairia por quanto?", True), ("quanto sai pra 3 clientes?", True),
                                          ("sai mais barato se fizer 5?", True), ("Quando sai o certificado?", False)])
def test_sem_a_ia_quanto_sai_e_pergunta_de_preco(texto, preco):
    assert (sdr.classificar_por_regras(texto)["classe"] == "QUER PREÇO") == preco


# ---------------------------------------------------------------- O caminho inteiro, com o lead numa campanha

@pytest.fixture()
def na_campanha(cliente):
    """Cria um lead que recebeu o 1º toque de uma campanha e ainda tem dois marcados. O banco é um só para todos os testes: no fim
    saem o envio, que gastaria o limite do número, e a resposta, que entraria na fila da memória dos leads."""
    feitos = []

    def criar(**campos) -> int:
        with sessao() as db:
            admin = db.execute(select(Usuario).where(Usuario.perfil == "admin").order_by(Usuario.id)).scalars().first()
            lead, _ = criar_lead(db, {"empresa": "Leitura Da Resposta Teste Ltda", "cidade": "Recife", "estado": "PE",
                                      "whatsapp": str(next(_fone)), **campos}, admin, checar_duplicado=False)
            camp = Campanha(nome="Leitura da resposta", tipo="parceiros", status="ativa", usuario_id=admin.id, tenant_id=lead.tenant_id,
                            canais="whatsapp", aprovado_em=agora())
            db.add(camp)
            db.flush()
            lead.status = "Aguardando resposta"
            enviada = Mensagem(lead_id=lead.id, campanha_id=camp.id, canal="whatsapp", direcao="saida", angulo="apresentacao",
                               corpo="Vocês já têm uma certificadora parceira?", status="enviada", modo="whatsapp-leads",
                               conexao="principal", tenant_id=lead.tenant_id, criado_em=agora() - timedelta(hours=2))
            toques = [Tarefa(tipo="prospeccao", status="pendente", lead_id=lead.id, tenant_id=lead.tenant_id, canal="whatsapp",
                             campanha_id=camp.id, usuario_id=admin.id, data=date.today() + timedelta(days=400 + n), hora="10:00",
                             angulo="pergunta", mensagem="Hoje, quem cuida disso aí com vocês?") for n in range(2)]
            db.add_all([enviada, *toques])
            db.flush()
            feitos.append((lead.id, camp.id))
            return lead.id
    yield criar
    with sessao() as db:
        for lead_id, camp_id in feitos:
            db.get(Campanha, camp_id).status = "cancelada"
            for tabela in (MemoriaLead, Oportunidade, Mensagem, Tarefa):
                db.execute(delete(tabela).where(tabela.lead_id == lead_id).execution_options(synchronize_session=False))


@pytest.fixture()
def ia_ligada(monkeypatch):
    """A IA que lê as respostas, como em produção: guarda o que perguntaram a ela e responde `classe`."""
    falsa = SimpleNamespace(perguntas=[], classe="QUER PREÇO")

    def perguntar(db, pedido, *_, **__):
        falsa.perguntas.append(pedido)
        if isinstance(falsa.classe, Exception):
            raise falsa.classe
        return {"classe": falsa.classe, "interesse": "alto", "objecoes": [], "resumo": "Resumo.", "proximo_passo": "Responder",
                "pergunta_basica": "", "contato_indicado": ""}
    monkeypatch.setattr(ia, "disponivel", lambda: True)
    monkeypatch.setattr(ia, "perguntar", perguntar)
    return falsa


def _chega(lead_id: int, texto: str, canal: str = "whatsapp") -> dict:
    """A mensagem do lead chega; devolve a situação dele depois."""
    with sessao() as db:
        sdr.processar_resposta(db, db.get(Lead, lead_id), texto, canal, conexao="principal" if canal == "whatsapp" else "")
    with sessao() as db:
        lead = db.get(Lead, lead_id)
        toques = db.execute(select(Tarefa.status).where(Tarefa.lead_id == lead_id, Tarefa.tipo == "prospeccao")).scalars().all()
        cartoes = db.execute(select(Oportunidade.id).where(Oportunidade.lead_id == lead_id)).scalars().all()
        return {"saiu": bool(lead.opt_out), "perdido": lead.status == "Perdido", "continua": "pendente" in toques, "alguem_le": bool(cartoes)}


SAIU = {"saiu": True, "perdido": True, "continua": False, "alguem_le": False}
ALGUEM_LE = {"saiu": False, "perdido": False, "continua": False, "alguem_le": True}
E_ROBO = {"saiu": False, "perdido": False, "continua": True, "alguem_le": False}


@pytest.mark.parametrize("texto", SAEM[:8] + ["Agradecemos o contato. Favor nos remover da lista", "Me tirem da lista"])
def test_na_campanha_o_pedido_claro_tira_da_lista(na_campanha, ia_ligada, texto):
    assert _chega(na_campanha(), texto) == SAIU and not ia_ligada.perguntas


@pytest.mark.parametrize("texto", OUTRO_SAIR[:4] + GENTE[:2])
@pytest.mark.parametrize("ligada", [True, False])
def test_na_campanha_quem_nao_pediu_para_sair_fica_para_alguem_ler(na_campanha, monkeypatch, ia_ligada, texto, ligada):
    """Com a IA, é ela quem lê; com a IA desligada, uma pessoa. Nos dois a sequência para."""
    monkeypatch.setattr(ia, "disponivel", lambda: ligada)
    assert _chega(na_campanha(), texto) == ALGUEM_LE and len(ia_ligada.perguntas) == ligada


def test_se_a_ia_falhar_uma_pessoa_le(na_campanha, ia_ligada):
    ia_ligada.classe = ia.ErroDaIA("sem crédito")
    assert _chega(na_campanha(), "Estou de férias, me chama em janeiro") == ALGUEM_LE


@pytest.mark.parametrize("texto", ROBOS_COM_SAIDA[:3] + ROBOS[:1])
def test_na_campanha_o_menu_do_robo_nao_tira_a_empresa_da_lista(na_campanha, ia_ligada, texto):
    assert _chega(na_campanha(), texto) == E_ROBO and not ia_ligada.perguntas


@pytest.mark.parametrize("ligada", [True, False])
def test_na_campanha_o_robo_em_duvida(na_campanha, monkeypatch, ia_ligada, ligada):
    """A IA diz que é robô e a sequência continua; sem a IA, uma pessoa lê."""
    monkeypatch.setattr(ia, "disponivel", lambda: ligada)
    ia_ligada.classe = config.CLASSE_AUTOMATICA
    assert _chega(na_campanha(), TALVEZ_ROBOS[0]) == (E_ROBO if ligada else ALGUEM_LE) and len(ia_ligada.perguntas) == ligada


@pytest.mark.parametrize("texto", PEDIDOS_EDUCADOS)
def test_na_campanha_quem_pede_com_educacao_nao_continua_recebendo(na_campanha, monkeypatch, texto):
    """Sem a IA, que é o pior caso: sai, ou a sequência para e uma pessoa lê."""
    monkeypatch.setattr(ia, "disponivel", lambda: False)
    assert _chega(na_campanha(), texto) in (SAIU, ALGUEM_LE)


@pytest.mark.parametrize("texto, situacao", [("me bloqueia por favor", ALGUEM_LE), ("Oi, tudo certo por aqui", E_ROBO)])
def test_a_ia_nao_chama_de_robo_quem_fala_em_sair(na_campanha, ia_ligada, texto, situacao):
    """Para um robô a sequência continua: na dúvida, uma pessoa lê. No resto, a leitura da IA vale."""
    ia_ligada.classe = config.CLASSE_AUTOMATICA
    assert _chega(na_campanha(), texto) == situacao


def test_a_ia_sabe_o_que_e_e_o_que_nao_e_pedido_para_sair(na_campanha, ia_ligada):
    _chega(na_campanha(), "Vou sair agora, me liga amanhã")
    assert "OPT-OUT só quando" in ia_ligada.perguntas[0]


def test_quem_pergunta_quanto_vai_sair_nao_ouve_que_as_mensagens_pararam(na_campanha, ia_ligada, monkeypatch):
    """Pela ponte, como em produção: a resposta automática saía "Combinado, não enviaremos mais mensagens"."""
    mandadas = []
    monkeypatch.setattr(whatsapp_cloud, "configurado", lambda: False)
    monkeypatch.setattr(whatsapp_leads, "configurado", lambda: True)
    monkeypatch.setattr(whatsapp_leads, "enviar", lambda fone, nome, texto, **_: mandadas.append(texto) or len(mandadas))
    lead_id = na_campanha()
    with sessao() as db:
        fone = db.get(Lead, lead_id).whatsapp
        sdr.aplicar_novidades_whatsapp(db, {"recebidas": [{"telefone": "55" + mensagens.util.so_digitos(fone), "conexao": "principal",
                                                           "texto": "Quanto vai sair o A1 pros meus clientes?"}]})
    assert mandadas == [sdr.TEXTO_HANDOFF]


def test_com_a_equipe_o_aviso_de_que_pediu_para_parar_so_quando_pediu(cliente):
    """Quem já conversa com alguém: nada sai sozinho, e o aviso "parece pedir para parar" não pode mentir."""
    assert mensagens.pede_opt_out("SAIR.") and mensagens.pede_opt_out("Quero sair da lista")
    assert not mensagens.pede_opt_out("Quero sair da certificadora atual") and not mensagens.pede_opt_out("Cancelar a indicação do João")


# ---------------------------------------------------------------- A resposta por e-mail

RODAPE = email_smtp.rodape(None)
COM_LINK = "\n\n--\nNão quer mais receber nossos e-mails? Descadastre-se em 1 clique: https://exemplo.com.br/descadastrar/1/abc"
NOSSA = "Olá, João! Vocês já têm uma certificadora parceira?" + COM_LINK
CITADA = "\n".join("> " + linha for linha in NOSSA.splitlines())
CITACOES = {
    "gmail": "Em qua., 23 de dez. de 2026 às 10:05, Exemplo <\ncontato@exemplo.com.br> escreveu:\n\n" + CITADA,
    "outlook": "________________________________\nDe: Exemplo <contato@exemplo.com.br>\nEnviado: quarta-feira, 23 de dezembro de 2026 "
               "10:05\nPara: joao@exemplo.com.br\nAssunto: Parceria\n\n" + NOSSA,
    "outlook em inglês": "________________________________\nFrom: Exemplo <contato@exemplo.com.br>\nSent: Wednesday, December 23, 2026 "
                         "10:05 AM\nTo: joao@exemplo.com.br\nSubject: Parceria\n\n" + NOSSA,
    "outlook clássico": "-----Mensagem original-----\nDe: Exemplo [mailto:contato@exemplo.com.br]\nEnviada em: quarta-feira\n\n" + NOSSA,
    "outlook em negrito": "*De:* Exemplo <contato@exemplo.com.br>\n*Enviada em:* quarta-feira, 23 de dezembro de 2026 10:05\n"
                          "*Para:* joao@exemplo.com.br\n\n" + NOSSA,
    "from em negrito": "*From:* Exemplo <contato@exemplo.com.br>\n*Sent:* Wednesday\n\n" + NOSSA,
    "samsung": "-------- Mensagem original --------\nDe : Exemplo <contato@exemplo.com.br>\nData : 23/12/2026 10:05\n\n" + NOSSA,
    "zoho": "---- Em qua, 23 dez 2026 10:05:00 -0300 Exemplo <contato@exemplo.com.br> escreveu ----\n\n" + NOSSA,
    "yahoo": "    Em quarta-feira, 23 de dezembro de 2026 às 10:05:11 BRT, Exemplo <contato@exemplo.com.br> escreveu:  \n \n " + NOSSA,
    "iphone": "Enviado do meu iPhone\n\nEm 23 de dez. de 2026, à(s) 10:05, Exemplo <contato@exemplo.com.br> escreveu:\n\n\ufeff" + NOSSA,
    "horde": "Citando Exemplo <contato@exemplo.com.br>:\n\n" + CITADA,
    "só o nosso rodapé": NOSSA,
    "só o rodapé sem link": "Olá, João!" + RODAPE,
    "rodapé dobrado em duas linhas": NOSSA.replace("Descadastre-se em 1 clique", "Descadastre-se\nem 1 clique"),
}


@pytest.mark.parametrize("programa", CITACOES)
def test_a_nossa_mensagem_embaixo_nao_e_pedido_para_sair(na_campanha, ia_ligada, programa):
    texto = sem_citacao("Tenho interesse sim, pode me ligar.\n\n" + CITACOES[programa])
    assert texto.startswith("Tenho interesse sim, pode me ligar.") and "escadastr" not in texto and "palavra SAIR" not in texto
    assert _chega(na_campanha(email="joao@exemplo.com.br"), texto, "email") == ALGUEM_LE


@pytest.mark.parametrize("programa", CITACOES)
def test_o_pedido_para_sair_em_cima_da_citacao_continua_valendo(programa):
    assert mensagens.pede_opt_out(sem_citacao("Quero sair da lista\n\n" + CITACOES[programa]))


@pytest.mark.parametrize("texto", [
    CITACOES["gmail"] + "\n\nQuero sair da lista", CITACOES["outlook"] + "\n\nQuero sair da lista",
    "> Olá, João! Vocês já têm uma certificadora parceira?\nQuero sair da lista\n> --\n> Não quer mais receber nossos e-mails? Descadastre-se"])
def test_o_que_ele_escreve_embaixo_da_citacao_tambem_e_lido(texto):
    """Ficava como "e-mail sem texto", e a sequência continuava."""
    assert sem_citacao(texto) == "Quero sair da lista"


@pytest.mark.parametrize("em_cima", ["Oi, Camila! Respondi abaixo.", "Enviado do meu iPhone"])
def test_a_resposta_no_meio_da_citacao_com_um_aviso_em_cima(em_cima):
    texto = sem_citacao(f"{em_cima}\n\n{CITACOES['gmail']}\n\nQuero sair da lista")
    assert texto.splitlines() == [em_cima, "", "Quero sair da lista"] and mensagens.pede_opt_out(texto)


@pytest.mark.parametrize("texto", [
    "Em 23/12 às 10:05 recebi mais um e-mail de vocês. Quero sair da lista.", "Em resposta ao que você escreveu: não quero mais receber e-mails.",
    "Em 20/12/2026 às 14:35 já solicitei a exclusão do meu e-mail. Retirem meu contato da lista.",
    "Bom dia,\n\nEm 20/12/2026 às 14:35 já pedi para sair da lista.\n\nMarta"])
def test_a_frase_que_comeca_como_a_citacao_e_dele(texto):
    """"Em 23/12 às 10:05..." era tomado pelo começo da nossa mensagem citada, e o pedido sumia."""
    assert sem_citacao(texto) == texto and sem_citacao(f"{texto}\n\n{CITACOES['gmail']}") == texto
    assert mensagens.pede_opt_out(texto)


@pytest.mark.parametrize("texto", ["👍", "👎", "?", "..."])
def test_a_resposta_que_e_so_um_simbolo_nao_se_perde(texto):
    assert sem_citacao(texto) == texto and sem_citacao(f"{texto}\n\n{CITACOES['gmail']}") == texto


def test_quem_responde_com_a_marca_de_citacao_em_tudo():
    assert sem_citacao("> Quero sair da lista\n> João") == "Quero sair da lista\nJoão"
    assert sem_citacao(CITADA) == "" and sem_citacao(CITACOES["gmail"]) == ""  # só a nossa mensagem: ele não escreveu nada


@pytest.mark.parametrize("aviso", [
    "Se você recebeu esta mensagem por engano, por favor apague este e-mail.",
    "Caso não seja o destinatário, exclua este e-mail e avise o remetente.",
    "AVISO LEGAL: esta mensagem é confidencial. Se a recebeu indevidamente, favor excluir este e-mail.",
    "Caso tenha recebido por engano, remova esta mensagem do seu sistema e avise o\nremetente.",
    "Não autorizo a divulgação do conteúdo desta mensagem.",
    "Para cancelar o recebimento dos nossos informativos, clique aqui.",
    "Caso não deseje mais receber nossos informativos, acesse o link para se descadastrar."])
def test_o_aviso_no_rodape_do_email_dele_nao_e_pedido(aviso):
    texto = f"Bom dia! Tenho interesse sim, pode me ligar amanhã.\n\nMarta\n\n{aviso}"
    assert not mensagens.pede_opt_out(texto) and sdr.classificar_por_regras(texto)["classe"] == "QUER LIGAÇÃO" and not sdr.robo_com_certeza(texto)
    assert mensagens.pede_opt_out(f"SAIR\n\nMarta\n\n{aviso}")


def test_o_que_vem_depois_do_nosso_rodape_nao_se_perde():
    """Sem nada que marque a citação, não dá para saber o que é nosso em cima: vai tudo, menos o rodapé."""
    texto = sem_citacao(NOSSA + "\nQuero sair da lista")
    assert texto.endswith("Quero sair da lista") and "escadastr" not in texto and mensagens.pede_opt_out(texto)


def _email(*partes: tuple[str, str], assunto: str = "Re: Parceria") -> email.message.Message:
    msg = email.message.EmailMessage()
    msg["From"], msg["Subject"], msg["Message-ID"] = "joao@exemplo.com.br", assunto, "<1@exemplo.com.br>"
    for n, (tipo, corpo) in enumerate(partes):
        (msg.add_alternative if n else msg.set_content)(corpo, subtype=tipo)
    return email.message_from_bytes(msg.as_bytes())


HTML = ('<html><head><style>p {{margin:0}}</style></head><body><div>Tenho interesse sim, pode me ligar.</div><div>Jo&atilde;o</div>{citada}'
        '<p>Ol&aacute;! Voc&ecirc;s j&aacute; t&ecirc;m uma certificadora parceira?</p><p>N&atilde;o quer mais receber nossos e-mails? '
        '<a href="https://exemplo.com.br/descadastrar/1/abc">Clique aqui</a>.</p>{fim}</body></html>')


@pytest.mark.parametrize("html", [
    HTML.format(citada="<hr><div><b>De:</b> Exemplo<br><b>Enviado:</b> quarta-feira</div>", fim=""),
    HTML.format(citada='<div class="gmail_quote"><div>Em qua., 23 de dez. de 2026 às 10:05, Exemplo escreveu:</div><blockquote>',
                fim="</blockquote></div>"),
    HTML.format(citada="<blockquote>", fim="</blockquote>")])
def test_o_email_que_vem_so_em_html(html):
    """Vinha numa linha só, sem corte: a pessoa interessada levava o nosso "Não quer mais receber" junto."""
    assert email_imap._resposta(_email(("html", html))).splitlines() == ["Tenho interesse sim, pode me ligar.", "João"]
    assert email_imap._resposta(_email(("plain", " \n"), ("html", html))).startswith("Tenho interesse sim")


def test_o_nosso_link_de_sair_no_html_nao_e_dele():
    """O e-mail com a nossa arte termina com o link "Não quero mais receber e-mails", e há programa que não marca a citação."""
    html = ('<div>Tenho interesse sim, pode me ligar.</div><hr><p>Olá! Vocês já têm uma certificadora parceira?</p>'
            '<a href="https://exemplo.com.br/descadastrar/1/abc">Não quero mais receber e-mails</a>')
    texto = email_imap._resposta(_email(("html", html)))
    assert texto.startswith("Tenho interesse sim") and "receber" not in texto and not mensagens.pede_opt_out(texto)


@pytest.mark.parametrize("html", ["<html><head><title>Parceria<p>Quero sair da lista</p>", "<style>p{margin:0}<div>Quero sair da lista</div>",
                                  "<html><head><style>p{margin:0}</style><body><div>Quero sair da lista</div>", "Quero <b>sair</b> da lista",
                                  "<html><head><meta charset=utf-8><div>Quero sair da lista</div></html>",
                                  "<table><tr><td>Sair</td><td>João Exemplo</td></tr></table>",
                                  '<blockquote style="margin:0 0 0 40px;border:none;padding:0"><div>Quero sair da lista</div></blockquote>'
                                  "<hr><div><b>De:</b> Exemplo<br><b>Enviado:</b> quarta-feira</div><p>Tem interesse na parceria?</p>"])
def test_o_html_mal_escrito_ou_recuado_nao_engole_a_resposta(html):
    texto = email_imap._resposta(_email(("html", html)))
    assert mensagens.pede_opt_out(texto) and "parceria?" not in texto
    assert email_imap._resposta(_email(("plain", "\u200b\n"), ("html", html))) == texto  # a parte em texto só com uma marca invisível


def test_a_nossa_mensagem_anexada_inteira_nao_e_a_resposta():
    msg = email.message.EmailMessage()
    msg["From"], msg["Subject"] = "joao@exemplo.com.br", "Re: Parceria"
    msg.set_content("\n")
    msg.add_attachment(_email(("plain", NOSSA)))
    assert email_imap._resposta(email.message_from_bytes(msg.as_bytes())) == ""


@pytest.mark.parametrize("corpo", ["\n", "This message was automatically generated by Gmail.", "Enviado do meu iPhone", "Obrigado"])
def test_o_assunto_sair_e_pedido(corpo):
    """É o que o botão "cancelar inscrição" de alguns programas manda, pelo nosso cabeçalho List-Unsubscribe."""
    assert mensagens.pede_opt_out(email_imap._resposta(_email(("plain", corpo), assunto="SAIR")))


def test_na_conversa_vale_o_que_ele_escreveu_e_nao_o_assunto():
    assert email_imap._resposta(_email(("plain", "\n"), assunto="Re: Parceria")) == ""
    assert email_imap._resposta(_email(("plain", "\n"), assunto="Re: SAIR")) == "Re: SAIR"
    assert email_imap._resposta(_email(("plain", "Mudei de ideia, tenho interesse"), assunto="Re: SAIR")) == "Mudei de ideia, tenho interesse"


def test_as_paginas_da_caixa_passam_pela_mesma_leitura(na_campanha, monkeypatch, ia_ligada):
    """Da caixa de e-mail até o lead: a resposta com o nosso rodapé embaixo não tira ninguém da lista."""
    lead_id = na_campanha(email="joao.leitura@exemplo.com.br")
    item = {"de": "joao.leitura@exemplo.com.br", "assunto": "Re: Parceria", "message_id": "<leitura-1@exemplo.com.br>", "responde_a": [],
            "texto": email_imap._resposta(_email(("plain", "Tenho interesse, me liga.\n\n" + CITACOES["outlook em negrito"])))}
    monkeypatch.setattr(email_imap, "ler_respostas", lambda *a, **k: [item])
    monkeypatch.setattr(rotinas, "responder_automaticamente", lambda *a, **k: True)
    rotinas._ler_caixa(None, set(), {}, set(), None)
    with sessao() as db:
        assert not db.get(Lead, lead_id).opt_out
        assert db.execute(select(Oportunidade.id).where(Oportunidade.lead_id == lead_id)).first()


def test_o_que_conta_como_conversa_no_motor_de_envio_nao_mudou():
    """Os limites de contatos frios usam `e_resposta_automatica`, que continua igual: só a leitura da resposta mudou."""
    assert all(sdr.e_resposta_automatica(t) for t in GENTE) and config.CLASSE_AUTOMATICA == "RESPOSTA AUTOMÁTICA"
    assert not sdr.e_resposta_automatica("Digite SAIR para encerrar o atendimento.")
