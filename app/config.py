"""Configurações gerais do sistema.

Tudo que é chave, senha ou endereço de servidor vem do arquivo .env (ver .env.example).
Nada de chave escrita no código.
"""

import os
import secrets
import time
from pathlib import Path

from dotenv import load_dotenv

PASTA_DO_SISTEMA = Path(__file__).resolve().parent.parent
load_dotenv(PASTA_DO_SISTEMA / ".env")

# Na nuvem (Vercel) não existe "este computador": o disco é apagado a toda hora e só /tmp aceita gravação.
# Lá, tudo que precisa durar fica no banco PostgreSQL e as chaves vêm das variáveis de ambiente.
NA_NUVEM = bool(os.environ.get("VERCEL")) or os.environ.get("MODO_NUVEM", "0") == "1"

if NA_NUVEM:
    # Horário de Brasília (UTC-3, sem horário de verão). Os servidores da nuvem usam UTC.
    os.environ["TZ"] = os.environ.get("FUSO_HORARIO", "<-03>3")
    if hasattr(time, "tzset"):
        time.tzset()

PASTA_DADOS = Path(os.environ.get("PP_PASTA_DADOS", "/tmp/prospeccao" if NA_NUVEM else PASTA_DO_SISTEMA / "dados"))
PASTA_DADOS.mkdir(parents=True, exist_ok=True)
ARQUIVO_LOG = PASTA_DADOS / "sistema.log"

# Banco: SQLite neste computador; em produção use PostgreSQL
# (ex.: postgresql+psycopg://usuario:senha@servidor:5432/prospeccao).
DATABASE_URL = os.environ.get("DATABASE_URL") or f"sqlite:///{(PASTA_DADOS / 'banco.db').as_posix()}"

HOST = os.environ.get("HOST", "127.0.0.1")
PORTA = int(os.environ.get("PORTA", "8001"))
PRODUCAO = os.environ.get("AMBIENTE", "local").lower() == "producao"
URL_PUBLICA = os.environ.get("URL_PUBLICA", f"http://localhost:{PORTA}").rstrip("/")


class FaltaConfiguracao(RuntimeError):
    pass


def _chave_guardada(nome_arquivo: str, gerar) -> str:
    """Gera uma chave no primeiro uso e guarda em dados/ (só quando o .env não informa)."""
    if NA_NUVEM:
        nome = "SECRET_KEY" if "sessao" in nome_arquivo else "CHAVE_CRIPTOGRAFIA"
        raise FaltaConfiguracao(f"Falta a variável {nome} no painel da Vercel (Settings > Environment Variables). "
                                "Veja docs/deploy-vercel.md.")
    arquivo = PASTA_DADOS / nome_arquivo
    if arquivo.exists():
        return arquivo.read_text(encoding="utf-8").strip()
    chave = gerar()
    arquivo.write_text(chave, encoding="utf-8")
    return chave


SECRET_KEY = os.environ.get("SECRET_KEY") or _chave_guardada("chave_sessao.txt", lambda: secrets.token_hex(32))


def _gerar_chave_fernet() -> str:
    from cryptography.fernet import Fernet

    return Fernet.generate_key().decode()


CHAVE_CRIPTOGRAFIA = os.environ.get("CHAVE_CRIPTOGRAFIA") or _chave_guardada("chave_criptografia.txt", _gerar_chave_fernet)

if NA_NUVEM and DATABASE_URL.startswith("sqlite"):
    raise FaltaConfiguracao("Falta a variável DATABASE_URL (banco PostgreSQL) no painel da Vercel. Veja docs/deploy-vercel.md.")
if DATABASE_URL.startswith("postgres://"):  # formato que Neon/Supabase mostram
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len("postgres://"):]
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len("postgresql://"):]

# Senha do agendador (Vercel Cron ou cron-job.org) que chama /api/cron a cada minuto.
CRON_SECRET = os.environ.get("CRON_SECRET", "")
# Avisos por e-mail quando algo para (app/alertas.py): sempre na nuvem; no computador, só com ALERTAS_LIGADOS=1
ALERTAS_LIGADOS = os.environ.get("ALERTAS_LIGADOS", "0") == "1"
# API de licenças do Assinador MS (assinador-ms/api_licencas), no MESMO servidor: os avisos conferem o /ready dela a cada
# 5 minutos (alertas.conferir_licencas). Vazio = não confere (o padrão fora do servidor; os testes simulam a resposta).
LICENCAS_READY_URL = os.environ.get("LICENCAS_READY_URL",
                                    "http://127.0.0.1:8040/api/v1/ready" if NA_NUVEM else "").strip()
# Manutenção programada do servidor (servidor/ms_manutencao.py, 28/11/2026): a situação da última manutenção semanal e
# da última conferência, que os avisos leem (alertas._problemas_da_manutencao). Fora do servidor o arquivo não existe.
MANUTENCAO_SITUACAO = os.environ.get("MANUTENCAO_SITUACAO", "/var/lib/ms-manutencao/ultima.json")
# Segundos que cada chamada do agendador pode trabalhar (a Vercel corta em maxDuration do vercel.json).
SEGUNDOS_POR_RODADA = int(os.environ.get("SEGUNDOS_POR_RODADA", "240"))

# Sessão: expira depois deste tempo sem uso.
MINUTOS_SESSAO_OCIOSA = int(os.environ.get("MINUTOS_SESSAO_OCIOSA", "120"))
# Verificação em 2 etapas (código do celular) para administrador e gestor. "0" desliga (só para testes).
EXIGIR_2FA = os.environ.get("EXIGIR_2FA", "1") != "0"
# Envios AUTOMÁTICOS das campanhas (e-mail e WhatsApp): um de cada vez, com 3 a 4 minutos sorteados entre eles
# (regra da Maria). Os testes desligam com ESPACAR_ENVIOS=0 para mandar vários de uma vez.
ESPACAR_ENVIOS = os.environ.get("ESPACAR_ENVIOS", "1") != "0"
# Lista de exclusão na CNPJá (Empresas novas): quem já veio não volta nem é cobrado. Testes desligam (sem internet).
LISTA_EXCLUSAO_CNPJA = os.environ.get("LISTA_EXCLUSAO_CNPJA", "1") != "0"

# ---------------------------------------------------------------- Integrações (todas opcionais)

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
IA_MODELO = os.environ.get("IA_MODELO", "claude-opus-5-5")
# SDR Core, o agente do balão (app/agente_ia.py). Esta chave liga a IA só para ele e também pode ser salva na tela
# (Configurações > Integrações); vazia = usa a de cima, que liga a IA do sistema inteiro (mensagens das campanhas e
# leitura das respostas dos leads também)
AGENTE_API_KEY = os.environ.get("AGENTE_API_KEY", "")
AGENTE_MODELO = os.environ.get("AGENTE_MODELO", "") or "claude-opus-5-6"

GOOGLE_PLACES_API_KEY = os.environ.get("GOOGLE_PLACES_API_KEY", "")
CNPJA_API_KEY = os.environ.get("CNPJA_API_KEY", "")  # API paga da CNPJá (área Empresas novas)
# Contato exigido pela política de uso do OpenStreetMap (Nominatim/Overpass).
OSM_CONTATO = os.environ.get("OSM_CONTATO", "contato@mscertificados.com.br")

WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
WHATSAPP_APP_SECRET = os.environ.get("WHATSAPP_APP_SECRET", "")
WHATSAPP_API_VERSAO = os.environ.get("WHATSAPP_API_VERSAO", "v27.0")  # a da documentação da Meta em nov/2026

SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORTA = int(os.environ.get("SMTP_PORTA", "587"))
SMTP_USUARIO = os.environ.get("SMTP_USUARIO", "")
SMTP_SENHA = os.environ.get("SMTP_SENHA", "")
SMTP_REMETENTE = os.environ.get("SMTP_REMETENTE", "")
SMTP_TLS = os.environ.get("SMTP_TLS", "1") == "1"
SMTP_RESPONDER_PARA = os.environ.get("SMTP_RESPONDER_PARA", "")
# Só envia com remetente deste domínio (vazio = qualquer domínio)
EMAIL_DOMINIO = os.environ.get("EMAIL_DOMINIO", "mscertificados.com.br").strip().lower()
# WhatsApp conectado pelo sistema WhatsApp Leads (pasta vizinha "whatsapp-leads", porta 8000)
WHATSAPP_LEADS_URL = os.environ.get("WHATSAPP_LEADS_URL", "http://127.0.0.1:8000").rstrip("/")
WHATSAPP_LEADS_TOKEN = os.environ.get("WHATSAPP_LEADS_TOKEN", "")
WHATSAPP_LEADS_PASTA = Path(os.environ.get("WHATSAPP_LEADS_PASTA", PASTA_DO_SISTEMA.parent / "whatsapp-leads"))
# Sistema na nuvem: o computador com o WhatsApp Leads é quem busca as mensagens aqui ("ponte"),
# usando esta senha (a mesma vai no .env do WhatsApp Leads como PROSPECCAO_TOKEN).
WHATSAPP_PONTE_TOKEN = os.environ.get("WHATSAPP_PONTE_TOKEN", "")
WHATSAPP_PONTE = NA_NUVEM or os.environ.get("WHATSAPP_PONTE", "0") == "1"

# Leitura das respostas por e-mail (IMAP, opcional)
IMAP_HOST = os.environ.get("IMAP_HOST", "")
IMAP_PORTA = int(os.environ.get("IMAP_PORTA", "993"))
IMAP_USUARIO = os.environ.get("IMAP_USUARIO", "")
IMAP_SENHA = os.environ.get("IMAP_SENHA", "")

# ---------------------------------------------------------------- Regras do negócio

PERFIS = {
    "admin": "Administrador",
    "gestor": "Gestor",
    "funcionario": "Funcionário",
    "vendedor": "Vendedor",
    "parceiro": "Parceiro",
}
# O que cada perfil (papel) pode fazer e com que alcance (tudo / equipe / só os próprios) fica em app/autorizacao.py
# e na tela Permissões. Os perfis acima são os 5 papéis do sistema e o "tipo" de cada usuário.

# Funil do CRM da IA SDR (a IA trabalha até "Interessado"; daí em diante é o time humano).
STATUS_LEAD = [
    "Novo", "Pesquisando", "Abordagem criada", "Contatado", "Aguardando resposta", "Respondeu",
    "Interessado", "Humano assumiu", "Reunião", "Negociação", "Parceiro", "Parceiro ativo", "Perdido",
]
STATUS_PERDIDO = ["Perdido"]
MOTIVOS_PERDA = ["Sem interesse", "Sem resposta", "Já possui parceiro", "Contato inválido", "Sem fit",
                 "CNPJ inativo", "Opt-out", "Outro"]
# Por que uma resposta (oportunidade) foi descartada: obrigatório (auditoria de 11/11/2026: sem motivo não se aprende)
MOTIVO_JA_RENOVOU = "Já renovou"  # pedido da Maria em 16/11/2026: o certificado do cliente vira Renovado
MOTIVO_ROBO = "Resposta automática (robô)"
MOTIVOS_DESCARTE = ["Sem interesse", MOTIVO_JA_RENOVOU, "Já tem parceiro ou fornecedor", MOTIVO_ROBO,
                    "Não é a pessoa certa / contato errado", "Pediu para não receber", "Fora do perfil", "Outro"]
# No que deu uma resposta atendida (aba Atendidas das Oportunidades, 23/12/2026): opcional, um clique. Sem nenhum, a
# conversa continua. Só anota: o parceiro, a venda e o certificado renovado continuam nas telas deles
RESULTADOS_FECHADOS = ["Vendeu", "Virou parceiro", "Renovou"]
RESULTADO_NAO_QUIS = "Não quis"
RESULTADOS_ATENDIMENTO = [*RESULTADOS_FECHADOS, "Combinou retorno", RESULTADO_NAO_QUIS]

# Status antigos (versão 1) → novos. Aplicado sozinho ao abrir o sistema.
MIGRACAO_STATUS = {
    "Em pesquisa": ("Pesquisando", ""), "Contato realizado": ("Contatado", ""),
    "Reunião agendada": ("Reunião", ""), "Proposta enviada": ("Negociação", ""),
    "Sem interesse": ("Perdido", "Sem interesse"), "Não respondeu": ("Perdido", "Sem resposta"),
    "Número inválido": ("Perdido", "Contato inválido"), "Não qualificado": ("Perdido", "Sem fit"),
}

# Etapa do funil de cada status (usada no funil, nas taxas e no pipeline).
ETAPA_DO_STATUS = {
    "Novo": 0, "Pesquisando": 0, "Abordagem criada": 0, "Contatado": 1, "Aguardando resposta": 1,
    "Respondeu": 2, "Interessado": 3, "Humano assumiu": 4, "Reunião": 5, "Negociação": 6,
    "Parceiro": 7, "Parceiro ativo": 8,
}
# Data gravada no lead quando ele chega pela primeira vez em cada etapa.
DATA_DA_ETAPA = {1: "contatado_em", 2: "respondeu_em", 3: "interessado_em", 4: "assumido_em",
                 5: "reuniao_em", 6: "proposta_em", 7: "convertido_em"}

COLUNAS_PIPELINE = [(s.lower().replace(" ", "-"), s, [s]) for s in STATUS_LEAD]

# Classificação das respostas dos leads (IA SDR).
CLASSES_RESPOSTA = [
    "INTERESSADO", "MUITO INTERESSADO", "QUER SABER MAIS", "QUER REUNIÃO", "QUER LIGAÇÃO", "QUER PROPOSTA",
    "QUER PREÇO", "JÁ POSSUI PARCEIRO", "SEM INTERESSE", "NÃO É RESPONSÁVEL", "PEDIU PARA ENVIAR E-MAIL",
    "PEDIU PARA ENVIAR WHATSAPP", "PEDIU PARA CHAMAR DEPOIS", "OBJEÇÃO", "OPT-OUT", "RESPOSTA INDEFINIDA",
    "RESPOSTA AUTOMÁTICA",
]
CLASSE_CHAMAR_DEPOIS = "PEDIU PARA CHAMAR DEPOIS"  # "me chama mês que vem": não é recusa; o retorno sai da app/memoria.py
# Mensagem de robô/chatbot/ausência do lado do lead: não é resposta de gente. A SDR não responde (evita conversa
# de robô com robô), não vira oportunidade e a sequência continua.
CLASSE_AUTOMATICA = "RESPOSTA AUTOMÁTICA"
# Estas classes param a automação e viram oportunidade para o time humano.
CLASSES_QUENTES = ["INTERESSADO", "MUITO INTERESSADO", "QUER SABER MAIS", "QUER REUNIÃO", "QUER LIGAÇÃO",
                   "QUER PROPOSTA", "QUER PREÇO",
                   "QUER RENOVAR"]  # botão "Quero renovar" do aviso pela API oficial (whatsapp_oficial.tratar_botao)
# Estas também vão para o humano, mas como oportunidade "morna" (decidir se insiste).
CLASSES_MORNAS = ["JÁ POSSUI PARCEIRO", CLASSE_CHAMAR_DEPOIS, "OBJEÇÃO", "NÃO É RESPONSÁVEL", "RESPOSTA INDEFINIDA",
                  "JÁ RENOVOU"]  # botão "Já renovei" de quem tem vários certificados (a equipe confere qual)

FITS = ["Muito alto potencial", "Alto potencial", "Médio potencial", "Baixo potencial", "Sem fit"]

# Ângulos da cadência SDR: cada toque tem um foco diferente (nunca "viu minha mensagem?").
ANGULOS = {
    "apresentacao": "Apresentação da parceria",
    "praticidade": "Foco em praticidade para o parceiro e os clientes dele",
    "receita": "Foco em geração de receita recorrente",
    "encerramento": "Encerramento educado",
}
# Pergunta final do 1º contato (CTA), por tipo. Pedido pequeno = mais resposta (pesquisa de nov/2026).
CTAS_GRUPOS = [
    ("Descobrir como fazem hoje (fácil de responder)", [
        "Hoje vocês já trabalham com algum parceiro de certificação digital?",
        "Quando um cliente precisa de certificado digital, para quem vocês indicam hoje?",
        "Os clientes de vocês costumam pedir ajuda com certificado digital?",
        "Vocês já possuem algo parecido?",
    ]),
    ("Convidar para conversar (sem compromisso)", [
        "Faz sentido conversarmos sobre isso?",
        "Posso te explicar rapidamente como funciona?",
        "Podemos falar 10 minutos esta semana?",
        "Prefere que eu explique por aqui mesmo ou numa ligação rápida?",
    ]),
    ("Achar a pessoa certa", [
        "Quem seria a pessoa responsável por parcerias aí?",
        "Você é a melhor pessoa para falar sobre isso, ou há outra pessoa que cuida de parcerias?",
    ]),
    ("Mandar informação (o mínimo de esforço para eles)", [
        "Posso te mandar um resumo de como funciona, em poucas linhas?",
        "Quer que eu envie o passo a passo da parceria por aqui?",
    ]),
    ("Resposta de uma palavra", [
        "Faz sentido para vocês? Pode responder só com sim ou não.",
        "Tem interesse em saber mais? Um \"sim\" já basta.",
    ]),
]
CTAS = [p for _, perguntas in CTAS_GRUPOS for p in perguntas]
CTA_VARIAR = "__variar__"  # cada empresa recebe uma pergunta diferente (a 1ª de cada tipo)
CTAS_VARIAR = [perguntas[0] for _, perguntas in CTAS_GRUPOS]
# Tamanho máximo da pergunta final escrita à mão ("Escrever a minha"): 200 até 04/12/2026, 500 até 07/12/2026 e agora
# 5.000 (pedido de 07/12/2026: caber um texto de explicação com lista). O limite protege de um texto colado por engano ir
# para a 1ª mensagem de todas as empresas. A coluna campanhas.cta cresce sozinha no PostgreSQL (banco.migrar_colunas).
CTA_MAXIMO = 5000
TONS = {"consultivo": "Consultivo e cordial", "pergunta": "Pergunta curta", "parceiro": "Conversa de parceiro",
        "cliente": "Foco nos clientes deles", "local": "Empresa da região", "direto": "Direto e objetivo",
        "informal": "Leve e informal", "formal": "Formal e institucional"}
# Para a tela Nova campanha: quando usar cada tom e como começa a 1ª mensagem (app/tons.py tem os textos)
TONS_INFO = {
    "consultivo": ("O padrão: apresenta a MS, explica a parceria e faz uma pergunta.",
                   "Olá, Ana! Tudo bem? Conheci o escritório... Sou Paulo, da MS Certificação Digital, e..."),
    "pergunta": ("Começa só com uma pergunta fácil de responder. Pede pouco de quem lê.",
                 "Oi, Ana! Uma pergunta rápida: quando os clientes precisam de certificado, vocês indicam alguém?"),
    "parceiro": ("Fala como colega de mercado: os dois lados ganham. Bom para contadores e consultorias.",
                 "Olá, Ana! Trabalhamos lado a lado com escritórios contábeis: vocês... e nós cuidamos do certificado."),
    "cliente": ("Começa pelo problema do cliente deles (certificado vencido travando tudo).",
                "Olá, Ana! Uma situação que vemos muito: um certificado vencido travando uma entrega do cliente."),
    "local": ("Mostra que a MS é Autoridade de Registro, com validação presencial ou por vídeo.",
              "Olá, Ana! Aqui é Paulo, da MS Certificação Digital, Autoridade de Registro ICP-Brasil..."),
    "direto": ("Mensagens curtas, a proposta em uma frase. Para quem não gosta de texto longo.",
               "Olá, Ana! Em uma frase: vocês indicam, a MS faz todo o atendimento e vocês são remunerados."),
    "informal": ("Próximo e descontraído. Bom para coworkings, restaurantes e negócios menores.",
                 "Oi, Ana! Tudo certo? Vi o escritório e pensei numa parceria..."),
    "formal": ("Linguagem de carta. Para associações, franqueadoras e administradoras grandes.",
               "Prezado(a) Ana, meu nome é Paulo e represento a MS Certificação Digital..."),
}

STATUS_PARCEIRO = ["ATIVO", "INATIVO", "EM ATIVAÇÃO", "BLOQUEADO"]
STATUS_CLIENTE = ["Indicado", "Em contato", "Emitido", "Perdido"]
STATUS_CERTIFICADO = ["Ativo", "Em renovação", "Renovado", "Vencido", "Não renovará"]
CANAIS = {"whatsapp": "WhatsApp", "ligacao": "Ligação", "email": "E-mail", "linkedin": "LinkedIn",
          "reuniao": "Reunião", "manual": "Contato manual", "auto": "Automático (IA escolhe)", "outro": "Outro"}
ESPECIALIDADES = ["Contabilidade empresarial", "Abertura de empresas", "Departamento pessoal",
                  "Fiscal/tributário", "MEI e pequenas empresas", "Terceiro setor", "Rural/agro",
                  "Médicos e profissionais liberais", "Consultoria contábil", "Outra"]
TIPOS_EMPRESA = ["Escritório de contabilidade", "Consultoria contábil", "Empresa de serviços contábeis",
                 "Contador autônomo"]
UFS = ["AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR",
       "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"]
NOMES_UF = {
    "AC": "Acre", "AL": "Alagoas", "AP": "Amapá", "AM": "Amazonas", "BA": "Bahia", "CE": "Ceará",
    "DF": "Distrito Federal", "ES": "Espírito Santo", "GO": "Goiás", "MA": "Maranhão", "MT": "Mato Grosso",
    "MS": "Mato Grosso do Sul", "MG": "Minas Gerais", "PA": "Pará", "PB": "Paraíba", "PR": "Paraná",
    "PE": "Pernambuco", "PI": "Piauí", "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte",
    "RS": "Rio Grande do Sul", "RO": "Rondônia", "RR": "Roraima", "SC": "Santa Catarina", "SP": "São Paulo",
    "SE": "Sergipe", "TO": "Tocantins",
}

# Configurações que o administrador altera na tela (guardadas no banco).
CONFIG_PADRAO = {
    "enviar_whatsapp_automatico": "1",  # fila automática: quem já conversou/autorizou e campanhas com WhatsApp automático
    # Campanha nova da IA SDR já vem com o WhatsApp automático ligado (Campanha.whatsapp_sozinho): depois da aprovação
    # sai sozinho também para contato frio, com as travas da fila (pedido da Maria em 12/11/2026)
    "whatsapp_sozinho_padrao": "1",
    "mostrar_vendas": "0",
    "mostrar_agenda": "0",  # Agenda (follow-ups) oculta no menu e no Dashboard (pedido da MS)  # Vendas, Vencimentos e Comissões ocultos no menu e no Dashboard (pedido da MS)
    # Fase 5 (white label): o que fala da empresa é de cada AR (marca.config_da_marca); a plataforma fica neutra
    "empresa_nome": "",
    "link_parceria": "",
    "texto_comissao": "comissão por cada certificado emitido",
    "programa_parceria": (
        "Programa de parceria da Autoridade de Registro: o escritório contábil indica os clientes que precisam "
        "de certificado digital; a equipe da AR entra em contato e cuida de todo o processo (emissão e validação); "
        "o escritório recebe comissão por certificado emitido; a AR controla os vencimentos e cuida das "
        "renovações, mantendo o escritório como parceiro."
    ),
    "plataforma_nome": "Prospecção de Parceiros",  # nome neutro da tela de entrada (só o Admin Master muda)
    "plataforma_suporte": "",  # contato do suporte na tela de entrada e na trava de senha errada (só o Admin Master)
    "limite_diario_whatsapp": "40",
    "limite_diario_email": "80",
    "horas_entre_contatos": "20",
    "pular_fim_de_semana": "1",
    "alertas_vencimento": "90,60,30,15,7",
    "dias_parceiro_parado": "30",
    "dias_lead_parado": "7",
    "dias_retencao_perdidos": "365",
    # LGPD (decisão de 14/11/2026): meses que a CÓPIA das conversas do WhatsApp fica na nuvem; 0 = sem prazo. As
    # originais ficam nos celulares e no WhatsApp Leads. Só o Admin Master muda (vale para todas as ARs).
    "guarda_conversas_meses": "0",
    "custo_mensal_prospeccao": "0",
    # IA SDR
    "prioridade_canais": "whatsapp,email,linkedin",
    "limite_hora_email": "20",
    "limite_hora_whatsapp": "15",
    "intervalo_whatsapp_min": "8",   # minutos entre dois WhatsApps automáticos (a fila sorteia entre o mínimo e o máximo)
    "intervalo_whatsapp_max": "12",
    "limite_frios_whatsapp": "20",         # contatos frios (quem nunca conversou) por número por dia
    "pausa_frios_sair": "3",               # pedidos de SAIR no dia que pausam os frios do número até amanhã
    # Limite do banco (aviso por e-mail em 80%). Até 05/12/2026 era 500, o plano grátis do Supabase; no servidor (desde
    # 18/11/2026) o banco divide o disco com os outros sistemas e as cópias, e a conferência diária avisa com o disco
    # 85% cheio. 10 GB fica muito acima do banco de hoje (140 MB na migração) e avisa de um crescimento fora do normal.
    "limite_banco_mb": "10000",
    "whatsapp_convite": "",                # número da MS que recebe quem clica no convite por e-mail (wa.me)
    "alertas_emails": "",                  # quem recebe os avisos de problema (vazio = os administradores)
    "limite_diario_campanha": "60",
    "limite_diario_dominio": "3",
    "horario_envio_inicio": "08:30",
    "horario_envio_fim": "18:00",
    "enviar_email_automatico": "1",        # depois da aprovação, a fila envia os e-mails sozinha
    "sdr_resposta_automatica": "1",        # responde "vou passar para o time" quando o canal permite
    "dias_sem_resposta": "3",              # dias após o último toque para marcar "Sem resposta"
    "aprovacao_obrigatoria": "1",
    "notificar_por_email": "1",
    # SDR Core, o agente do balão (app/agente.py; pedido da Maria em 23/12/2026): quantas perguntas livres, que usam a IA
    # paga, cabem na marca por mês e em cada pessoa por dia. As respostas rápidas não contam. Só o Admin Master muda
    "agente_limite_mes": "300",
    "agente_limite_dia": "30",
    # Quantas conversas de leads a IA lê por dia em cada marca para a memória deles (app/memoria.py). Também é paga e só o
    # Admin Master muda; 0 = não lê
    "agente_limite_memoria": "40",
    # Cada marca escolhe se o que ela aprendeu pode virar recomendação para as outras (app/aprendizado.py): começa desligado
    "aprendizado_compartilhar": "0",
    # Módulo "E-mail em HTML com a marca" (autorizacao.MODULOS): o 2º e-mail em diante da IA SDR e das Empresas novas em
    # HTML leve com a marca da AR (o 1º continua só em texto). Desligado até o Admin Master liberar para a marca
    # (Painel master > Módulos de cada AR; pedidos de 16 e 17/11/2026)
    "modulo_email_html": "0",
}

# Categorias de parceiros (o administrador cria outras na tela Categorias).
# Motivos para tirar uma empresa de uma campanha (obrigatório escolher um; fica guardado no toque e no histórico do lead)
MOTIVOS_RETIRADA = ["Já fiz campanha", "Já entramos em contato", "Não condiz com os nossos objetivos"]

# CNAEs que dá para escolher na Prospecção (filtro direto na base da Receita), em grupos de atividades parecidas
CNAES_BUSCA = {
    "Internet, dados e software": [
        ("6319400", "Portais, provedores de conteúdo e outros serviços de informação na internet"),
        ("6311900", "Tratamento de dados, provedores de aplicação e hospedagem na internet"),
        ("6201501", "Desenvolvimento de software sob encomenda"),
        ("6202300", "Desenvolvimento e licenciamento de software customizável"),
        ("6203100", "Desenvolvimento e licenciamento de software não customizável"),
        ("6204000", "Consultoria em tecnologia da informação"),
        ("6209100", "Suporte técnico, manutenção e outros serviços em TI"),
    ],
}

# cnaes: entram todas as empresas ativas com essa atividade principal.
# cnaes_com_palavra: só entram se o NOME tiver uma das palavras_chave (atividades genéricas demais).
# prioridade: a empresa fica na primeira categoria que combinar (menor número primeiro).
CATEGORIAS_PADRAO = [
    {"codigo": "contabil", "nome": "Escritórios contábeis", "prioridade": 50, "aderencia": 25, "recorrente": True,
     "cnaes": "6920601,6920602", "cnaes_com_palavra": "", "palavras_chave": "",
     "motivo": "Atendem empresas o ano todo e são consultados quando o cliente precisa emitir ou renovar o certificado (e-CNPJ, e-CPF para eSocial, NF-e, SPED).",
     "estrategia": "Mensagem curta pelo WhatsApp ao sócio, citando o atendimento a empresas na cidade; perguntar se já têm parceiro de certificação.",
     "abertura": "Vi que a {{empresa}} trabalha com contabilidade para empresas aqui em {{cidade}}.",
     "gancho": "estamos ampliando nossa rede de parceiros justamente com escritórios contábeis. A ideia é simples: o escritório indica os clientes que precisam de certificado e nossa equipe cuida da emissão e do atendimento."},
    {"codigo": "condominio", "nome": "Administradoras de condomínios", "prioridade": 40, "aderencia": 20, "recorrente": True,
     "cnaes": "6822600", "cnaes_com_palavra": "8211300,8219999", "palavras_chave": "condom",
     "motivo": "Têm relacionamento recorrente com síndicos e condomínios, que precisam de certificado digital (e-CNPJ do condomínio) para folha, eSocial e obrigações fiscais.",
     "estrategia": "Abordar o gestor da administradora citando a carteira de condomínios; perguntar como o certificado é tratado hoje.",
     "abertura": "Vi que a {{empresa}} administra condomínios e trabalha diretamente com síndicos.",
     "gancho": "estamos estudando parcerias com empresas que têm relacionamento recorrente com esse público."},
    {"codigo": "nf", "nome": "Sistemas de emissão de nota fiscal", "prioridade": 10, "aderencia": 25, "recorrente": True,
     "cnaes": "", "cnaes_com_palavra": "6201501,6202300,6203100,6311900,6204000,6209100",
     "palavras_chave": "nota fiscal,nfe,nf-e,nfse,emissor,fiscal",
     "motivo": "Todo cliente de emissor de NF-e precisa de certificado digital válido para emitir notas: demanda recorrente e integrada ao produto.",
     "estrategia": "Parceria de tecnologia: perguntar se já possuem integração ou parceria com certificadora.",
     "abertura": "Vi que a {{empresa}} oferece uma plataforma de emissão de notas para empresas.",
     "gancho": "estamos buscando parceiros de tecnologia que atendam empresas com demanda recorrente por certificados digitais."},
    {"codigo": "software_contabil", "nome": "Software contábil", "prioridade": 11, "aderencia": 22, "recorrente": True,
     "cnaes": "", "cnaes_com_palavra": "6201501,6202300,6203100,6311900", "palavras_chave": "contab,contabil",
     "motivo": "Os clientes (escritórios contábeis) usam certificado no dia a dia para obrigações acessórias.",
     "estrategia": "Parceria de tecnologia e indicação para a base de escritórios usuários.",
     "abertura": "Vi que a {{empresa}} desenvolve software para a área contábil.",
     "gancho": "estamos ampliando nossa rede de parceiros de tecnologia e achei que poderia existir uma sinergia com a base de clientes de vocês."},
    {"codigo": "erp", "nome": "ERP / software empresarial", "prioridade": 60, "aderencia": 18, "recorrente": True,
     "cnaes": "6202300,6203100,6311900", "cnaes_com_palavra": "6201501", "palavras_chave": "erp,gestao,sistema",
     "motivo": "Software de gestão para PMEs: parte da base precisa de certificado para NF-e, folha e integrações fiscais.",
     "estrategia": "Abordar como parceria de tecnologia; perguntar se já trabalham com alguma certificadora.",
     "abertura": "Vi que a {{empresa}} oferece software de gestão para empresas.",
     "gancho": "estamos ampliando nossa rede de parceiros de tecnologia e achei que poderia existir uma sinergia com a base de clientes de vocês."},
    {"codigo": "bpo", "nome": "BPO financeiro", "prioridade": 12, "aderencia": 20, "recorrente": True,
     "cnaes": "", "cnaes_com_palavra": "8211300,8219999,7020400,6920602", "palavras_chave": "bpo,financ,terceiriz",
     "motivo": "Cuidam da rotina financeira de PMEs (notas, impostos, bancos), que depende de certificado digital.",
     "estrategia": "Mostrar praticidade: o cliente do BPO resolve o certificado sem sair da rotina.",
     "abertura": "Vi que a {{empresa}} cuida da rotina financeira de empresas.",
     "gancho": "estamos buscando parceiros que acompanham empresas de perto e conseguem indicar quem precisa de certificado digital."},
    {"codigo": "rh", "nome": "Empresas de RH / folha", "prioridade": 55, "aderencia": 15, "recorrente": True,
     "cnaes": "7810800,7820500,7830200", "cnaes_com_palavra": "", "palavras_chave": "",
     "motivo": "Folha e eSocial exigem certificado digital das empresas clientes.",
     "estrategia": "Citar eSocial/folha e perguntar como os clientes resolvem o certificado hoje.",
     "abertura": "Vi que a {{empresa}} trabalha com RH e gestão de pessoas para empresas.",
     "gancho": "estamos ampliando nossa rede de parceiros com empresas que atendem outras empresas de forma recorrente."},
    {"codigo": "consultoria", "nome": "Consultorias empresariais", "prioridade": 70, "aderencia": 10, "recorrente": False,
     "cnaes": "7020400", "cnaes_com_palavra": "", "palavras_chave": "",
     "motivo": "Atendem empresas em projetos de gestão; potencial de indicação pontual.",
     "estrategia": "Abordagem consultiva perguntando quem cuida de parcerias.",
     "abertura": "Vi que a {{empresa}} presta consultoria para empresas.",
     "gancho": "estamos ampliando nossa rede de parceiros B2B."},
    {"codigo": "despachante", "nome": "Despachantes", "prioridade": 13, "aderencia": 15, "recorrente": True,
     "cnaes": "5250802", "cnaes_com_palavra": "8299799,8219999,8211300", "palavras_chave": "despach",
     "motivo": "Lidam com documentação de empresas e pessoas; o certificado aparece em vários desses processos.",
     "estrategia": "Mensagem direta perguntando se os clientes pedem certificado e como resolvem.",
     "abertura": "Vi que a {{empresa}} cuida de documentação e processos para clientes.",
     "gancho": "estamos buscando parceiros que atendem clientes com demanda por certificado digital."},
    {"codigo": "tecnologia", "nome": "Empresas de tecnologia", "prioridade": 65, "aderencia": 10, "recorrente": False,
     "cnaes": "6204000,6209100", "cnaes_com_palavra": "", "palavras_chave": "",
     "motivo": "Atendem empresas com serviços de TI; podem indicar ou integrar certificado digital.",
     "estrategia": "Descobrir o responsável por parcerias antes de explicar a proposta.",
     "abertura": "Vi que a {{empresa}} oferece soluções de tecnologia para empresas.",
     "gancho": "estamos ampliando nossa rede de parceiros de tecnologia."},
    {"codigo": "internet", "nome": "Portais e serviços de internet", "prioridade": 66, "aderencia": 10,
     "recorrente": False, "cnaes": "6319400", "cnaes_com_palavra": "", "palavras_chave": "",
     "motivo": "Portais, provedores de conteúdo e serviços de informação na internet (CNAE 6319-4/00): têm audiência "
               "e base de empresas que usam certificado digital.",
     "estrategia": "Descobrir quem cuida de parcerias e se o portal atende empresas (B2B) antes de explicar a proposta.",
     "abertura": "Vi que a {{empresa}} atua com serviços e conteúdo na internet.",
     "gancho": "estamos ampliando nossa rede de parceiros digitais."},
    {"codigo": "associacao", "nome": "Associações empresariais", "prioridade": 30, "aderencia": 18, "recorrente": True,
     "cnaes": "9411100", "cnaes_com_palavra": "", "palavras_chave": "",
     "motivo": "Reúnem muitas empresas associadas; uma parceria pode virar benefício para todos os associados.",
     "estrategia": "Propor condição para associados; perguntar quem cuida de convênios e benefícios.",
     "abertura": "Vi que a {{empresa}} reúne empresas associadas aqui em {{cidade}}.",
     "gancho": "estamos buscando entidades que queiram oferecer certificado digital como benefício para os associados."},
    {"codigo": "coworking", "nome": "Coworkings", "prioridade": 14, "aderencia": 12, "recorrente": True,
     "cnaes": "", "cnaes_com_palavra": "8211300,6810202,7490104,8219999", "palavras_chave": "cowork",
     "motivo": "Concentram pequenas empresas e profissionais que abrem CNPJ e precisam de certificado.",
     "estrategia": "Propor benefício para os membros; perguntar quem cuida de parcerias.",
     "abertura": "Vi que a {{empresa}} reúne empresas e profissionais no coworking de vocês.",
     "gancho": "estamos buscando parceiros que queiram oferecer certificado digital como benefício para os membros."},
    {"codigo": "franquia", "nome": "Franquias (franqueadoras)", "prioridade": 35, "aderencia": 12, "recorrente": True,
     "cnaes": "7740300", "cnaes_com_palavra": "", "palavras_chave": "",
     "motivo": "Cada unidade franqueada é uma empresa que precisa de certificado; acordo com a franqueadora alcança toda a rede.",
     "estrategia": "Falar com expansão/suprimentos da franqueadora; propor atendimento para a rede.",
     "abertura": "Vi que a {{empresa}} tem uma rede de unidades franqueadas.",
     "gancho": "estamos buscando parceiros com redes de empresas que possam ter demanda por certificados digitais."},
    {"codigo": "servicos_pme", "nome": "Empresas de serviços para PMEs", "prioridade": 75, "aderencia": 8, "recorrente": False,
     "cnaes": "8291100,7490104", "cnaes_com_palavra": "", "palavras_chave": "",
     "motivo": "Prestam serviços a pequenas empresas; indicação ocasional.",
     "estrategia": "Abordagem genérica pedindo o responsável por parcerias.",
     "abertura": "Vi que a {{empresa}} trabalha diretamente com empresas.",
     "gancho": "estamos ampliando nossa rede de parceiros B2B."},
    {"codigo": "restaurante", "nome": "Restaurantes e lanchonetes", "prioridade": 80, "aderencia": 6,
     "recorrente": False, "cnaes": "5611201,5611203", "cnaes_com_palavra": "", "palavras_chave": "",
     "motivo": "Restaurantes e lanchonetes (CNAE 5611-2/01 e 5611-2/03) emitem NFC-e e precisam de e-CNPJ; conhecem "
               "fornecedores e outros donos de restaurante que também precisam.",
     "estrategia": "Falar com o dono ou o gerente; foco na NFC-e e no certificado que não pode vencer no meio do mês.",
     "abertura": "Vi que a {{empresa}} trabalha com alimentação aqui na região.",
     "gancho": "estamos ampliando nossa rede de parceiros no setor de alimentação."},
    {"codigo": "outros", "nome": "Outros", "prioridade": 99, "aderencia": 0, "recorrente": False,
     "cnaes": "", "cnaes_com_palavra": "", "palavras_chave": "",
     "motivo": "Sem motivo específico identificado.",
     "estrategia": "Abordagem genérica pedindo o responsável por parcerias.",
     "abertura": "Conheci a {{empresa}} e vi que vocês trabalham diretamente com empresas.",
     "gancho": "estamos ampliando nossa rede de parceiros B2B."},
]

# Produtos iniciais: preços da tabela MS (MS_Tabela_de_Precos_editavel.pdf, out/2026).
# O custo fica 0 até o administrador informar (não inventamos custo).
PRODUTOS_PADRAO = [
    ("e-CPF A1 (1 ano)", 150, 12), ("e-CNPJ A1 (1 ano)", 200, 12), ("NF-e A1 (1 ano)", 200, 12),
    ("e-CPF A3 token (1 ano)", 355, 12), ("e-CNPJ A3 token (1 ano)", 435, 12),
    ("e-CPF A3 sem mídia (3 anos)", 250, 36), ("e-CNPJ A3 sem mídia (3 anos)", 340, 36),
    ("e-CNPJ A3 token (3 anos)", 540, 36), ("e-CPF A1 (6 meses)", 100, 6), ("e-CNPJ A1 (6 meses)", 150, 6),
]
COMISSAO_PADRAO_PERCENTUAL = 20  # ajuste na tela Comissões
