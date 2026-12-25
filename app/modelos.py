"""Tabelas do banco (schema). Ver docs/arquitetura.md para o desenho completo."""

from datetime import date, datetime

from sqlalchemy import (Boolean, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text,
                        UniqueConstraint, func, select, update)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from . import config
from .banco import Base, agora


class DaAR:
    """Fase 1 do white label (docs/white-label.md): a AR (tenants.id) dona da linha. Vazio = da plataforma (modelo,
    papel do sistema, Admin Master) ou ainda sem AR. Preenchida por app/ars.py; até a Fase 2 ninguém lê."""
    tenant_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Tenant(Base):
    """Uma AR (marca) da plataforma white label. Hoje: AR MS Certificados e Grupo Certy (app/ars.py)."""
    __tablename__ = "tenants"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(40), unique=True)  # "ms", "grupo-certy" (vai virar o subdomínio)
    nome: Mapped[str] = mapped_column(String(120))
    cnpj: Mapped[str] = mapped_column(String(20), default="")
    situacao: Mapped[str] = mapped_column(String(20), default="ativa")  # ativa ou suspensa
    plano: Mapped[str] = mapped_column(String(40), default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class Configuracao(DaAR, Base):
    __tablename__ = "configuracoes"
    chave: Mapped[str] = mapped_column(String(80), primary_key=True)
    valor: Mapped[str] = mapped_column(Text, default="")


class AcessoMaster(Base):
    """Quando o Admin Master entrou numa AR, por quê e até quando (white label, Fase 3; painel /master)."""
    __tablename__ = "acessos_master"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(Integer)
    tenant_id: Mapped[int] = mapped_column(Integer)
    motivo: Mapped[str] = mapped_column(Text, default="")
    inicio: Mapped[datetime] = mapped_column(DateTime, default=agora)
    fim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ConfiguracaoAR(Base):
    """Valor próprio de uma AR para uma configuração da AR (white label, Fase 2 parte 2; quais são: banco.CHAVES_DA_AR).
    Sem linha aqui, a AR usa o valor da plataforma (configuracoes), que só o Admin Master muda."""
    __tablename__ = "configuracoes_ar"
    tenant_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chave: Mapped[str] = mapped_column(String(80), primary_key=True)
    valor: Mapped[str] = mapped_column(Text, default="")


class MarcaAR(Base):
    """A marca de uma AR (white label, Fase 5; app/marca.py): o que as telas de quem é dela mostram (logo, cores,
    fonte, nome curto) e em nome de quem as mensagens saem (nome, site, descrição). Vazio = o padrão: o nome da AR e
    as cores do sistema. Quem muda: o administrador da AR (Configurações > Marca) e o Admin Master."""
    __tablename__ = "marcas_ar"
    tenant_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(120), default="")  # nas mensagens: "MS Certificação Digital"
    curto: Mapped[str] = mapped_column(String(60), default="")  # nas telas: "MS", "Grupo Certy"
    artigo: Mapped[str] = mapped_column(String(1), default="")  # "a" (a MS) ou "o" (o Grupo Certy); vazio = adivinha
    site: Mapped[str] = mapped_column(String(120), default="")
    descricao: Mapped[str] = mapped_column(String(160), default="")  # "Autoridade de Registro ICP-Brasil"
    dominio_email: Mapped[str] = mapped_column(String(120), default="")  # e-mails da equipe: @dominio
    cor: Mapped[str] = mapped_column(String(7), default="")  # principal: menu, botões, títulos (#RRGGBB)
    cor_detalhe: Mapped[str] = mapped_column(String(7), default="")  # detalhes e botões de ação
    cor_fundo: Mapped[str] = mapped_column(String(7), default="")  # fundo das telas
    fonte: Mapped[str] = mapped_column(String(40), default="")  # uma de marca.FONTES; vazio = Inter
    # onde a marca fica (pedido da Maria em 19/11/2026: "é para puxar os feriados"): os feriados de quem não informou
    # a própria cidade (feriados.local_da_pessoa)
    uf: Mapped[str] = mapped_column(String(2), default="")
    cidade: Mapped[str] = mapped_column(String(120), default="")  # o nome como o IBGE escreve
    logo: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)  # para fundo colorido
    logo_tipo: Mapped[str] = mapped_column(String(20), default="")  # image/png...; vazio = sem logo
    # largura/altura do logo: largo (marca.LOGO_LARGO) fica sozinho na linha de cima do menu; vazio = ainda não medido
    logo_proporcao: Mapped[float | None] = mapped_column(Float, nullable=True)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, onupdate=agora)


class Trava(Base):
    """Impede que duas cópias do sistema (na nuvem) façam a mesma coisa ao mesmo tempo. Ver app/trabalhos.py."""
    __tablename__ = "travas"
    nome: Mapped[str] = mapped_column(String(80), primary_key=True)
    ate: Mapped[datetime] = mapped_column(DateTime)


class Trabalho(DaAR, Base):
    """Trabalho longo feito em etapas curtas (montar campanha, buscar empresas, personalizar com IA)."""
    __tablename__ = "trabalhos"
    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(30))
    ref_id: Mapped[int] = mapped_column(Integer)
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="na_fila", index=True)  # na_fila, feito, erro
    estado: Mapped[str] = mapped_column(Text, default="{}")  # JSON com o ponto onde parou
    etapas: Mapped[int] = mapped_column(Integer, default=0)
    erro: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class PonteWhatsApp(DaAR, Base):
    """Mensagem esperando o computador com o WhatsApp Leads buscar (sistema na nuvem). Ver whatsapp_leads.py."""
    __tablename__ = "ponte_whatsapp"
    id: Mapped[int] = mapped_column(primary_key=True)
    telefone: Mapped[str] = mapped_column(String(30))
    nome: Mapped[str] = mapped_column(String(200), default="")
    texto: Mapped[str] = mapped_column(Text)
    resposta: Mapped[bool] = mapped_column(Boolean, default=False)
    manual: Mapped[bool] = mapped_column(Boolean, default=False)  # escrita por uma pessoa na tela Conversas
    conexao: Mapped[str] = mapped_column(String(40), default="principal")  # por qual número sai
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="aguardando", index=True)  # aguardando, retirada, na_fila, erro
    id_wl: Mapped[str] = mapped_column(String(40), default="")  # id da mensagem no WhatsApp Leads
    erro: Mapped[str] = mapped_column(Text, default="")
    midia_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # imagem do visual (app/visual.py)
    # aviso de vencimento (Renovação): os dados da arte do site, em JSON; o computador do WhatsApp Leads desenha
    arte: Mapped[str] = mapped_column(Text, default="")
    # arquivo escolhido na tela Conversas (arquivos_envio; 24/11/2026): o computador baixa e manda junto
    arquivo_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    # quando o computador levou (status "retirada"; desde 05/12/2026): sem confirmação depois de um tempo, volta a
    # "aguardando" (rotas/api.py, _sem_confirmacao). Vazia = retirada antes disso: fica como está
    retirada_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ArquivoEnvio(DaAR, Base):
    """Arquivo escolhido na tela Conversas para mandar pelo WhatsApp (pedido da Maria em 24/11/2026: "dê também a
    possibilidade de enviar arquivos"), esperando o computador do WhatsApp Leads buscar (/api/ponte/arquivo/<id>).
    Quando ele confirma a mensagem, o arquivo vira o anexo dela (anexos_whatsapp) e sai daqui; não vai no backup."""
    __tablename__ = "arquivos_envio"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(200), default="")
    tipo: Mapped[str] = mapped_column(String(120), default="")
    dados: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    tamanho: Mapped[int] = mapped_column(Integer, default=0)
    hash: Mapped[str] = mapped_column(String(64), default="")  # sha256: o computador confere o que baixou
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)


class ArteAviso(DaAR, Base):
    """A arte do aviso de vencimento (Renovação) que o computador do WhatsApp Leads desenhou para uma mensagem da ponte
    e mandou de volta: vai no e-mail do mesmo aviso. Guardada por poucos dias (renovacao.DIAS_GUARDANDO_ARTE)."""
    __tablename__ = "artes_aviso"
    id: Mapped[int] = mapped_column(primary_key=True)
    ponte_id: Mapped[int] = mapped_column(Integer, index=True)
    tarefa_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    imagem: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)


class VisualCampanha(DaAR, Base):
    """Visual das campanhas (nov/2026): o HTML do e-mail e a imagem do WhatsApp, cadastrados em Campanhas > Visuais
    e escolhidos na campanha da IA SDR e nas Empresas novas. Ver app/visual.py."""
    __tablename__ = "visuais_campanha"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120))
    descricao: Mapped[str] = mapped_column(Text, default="")
    usar_em: Mapped[str] = mapped_column(String(60), default="sdr,empresas_novas")  # onde pode ser escolhido
    html: Mapped[str] = mapped_column(Text, default="")              # e-mail ({{mensagem}} = texto do toque)
    imagem: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)  # WhatsApp
    imagem_tipo: Mapped[str] = mapped_column(String(40), default="")
    imagem_nome: Mapped[str] = mapped_column(String(160), default="")
    imagem_hash: Mapped[str] = mapped_column(String(64), default="")  # sha256: o WhatsApp Leads guarda uma cópia
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, onupdate=agora)

    arquivos: Mapped[list["ArquivoVisual"]] = relationship(
        back_populates="visual", cascade="all, delete-orphan", order_by="ArquivoVisual.id")


class ArquivoVisual(DaAR, Base):
    """Imagem usada dentro do HTML do e-mail. Fica pública em /visual/arquivo/<id>/<nome> (o programa de e-mail do
    lead precisa conseguir abrir)."""
    __tablename__ = "visuais_arquivos"
    id: Mapped[int] = mapped_column(primary_key=True)
    visual_id: Mapped[int] = mapped_column(ForeignKey("visuais_campanha.id", ondelete="CASCADE"), index=True)
    nome: Mapped[str] = mapped_column(String(160))
    tipo: Mapped[str] = mapped_column(String(40), default="")
    tamanho: Mapped[int] = mapped_column(Integer, default=0)
    dados: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)

    visual: Mapped[VisualCampanha] = relationship(back_populates="arquivos")


class MensagemWhatsApp(DaAR, Base):
    """Cópia das conversas do número conectado (todas, de qualquer contato), trazida do WhatsApp Leads pela ponte
    para a tela Conversas. Chave da conversa: telefone com DDD, sem o 55 (util.normalizar_telefone)."""
    __tablename__ = "mensagens_whatsapp"
    id: Mapped[int] = mapped_column(primary_key=True)
    # id da mensagem no WhatsApp Leads (negativo = não chegou a entrar na fila de lá: rotas/api.py, _nao_saiu)
    id_wl: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    telefone: Mapped[str] = mapped_column(String(20), index=True)
    conexao: Mapped[str] = mapped_column(String(40), default="principal", index=True)  # por qual número passou
    nome: Mapped[str] = mapped_column(String(200), default="")
    direcao: Mapped[str] = mapped_column(String(10))   # entrada (contato -> MS) ou saida
    texto: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="")  # recebida, na_fila, enviada, erro, cancelada
    erro: Mapped[str] = mapped_column(Text, default="")
    origem: Mapped[str] = mapped_column(String(30), default="")  # manual, automacao, sdr, ia, celular
    lida: Mapped[bool] = mapped_column(Boolean, default=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)
    # "Dados da mensagem" como no WhatsApp (23/11/2026): quando o contato recebeu e quando leu a que saiu (as
    # confirmações do WhatsApp, guardadas no WhatsApp Leads). `lida` é outra coisa: a equipe abriu a que chegou.
    entregue_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    visualizada_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # "Apagar para todos", como no WhatsApp (24/11/2026, pedido da Maria): quando a que saiu foi apagada do WhatsApp do
    # contato e quem apagou pela tela Conversas (vazio = pelo celular do número). O texto continua aqui, como registro.
    apagada_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    apagada_por_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # a mensagem tem foto ("imagem", também a figurinha) ou áudio ("audio") guardado em anexos_whatsapp (24/11/2026)
    anexo: Mapped[str] = mapped_column(String(10), default="", server_default="")


class AnexoWhatsApp(DaAR, Base):
    """A foto, a figurinha ou o áudio de uma mensagem da tela Conversas (pedido da Maria em 24/11/2026: "faça com que
    whatsapp leads também consiga ler imagens e reproduzir áudios"), baixado pelo WhatsApp Leads e mandado pela ponte
    (/api/ponte/anexo/<id_wl>), ou o arquivo que a equipe mandou pela tela (arquivos_envio, depois de confirmado). Fica
    o mesmo prazo da conversa (guarda_conversas_meses) e não vai no backup."""
    __tablename__ = "anexos_whatsapp"
    id: Mapped[int] = mapped_column(primary_key=True)
    id_wl: Mapped[int] = mapped_column(Integer, unique=True, index=True)  # mensagens_whatsapp.id_wl
    # image/jpeg, audio/ogg... O mesmo tamanho de arquivos_envio: o tipo do Word, do Excel e do PowerPoint passa de 60
    # letras e não cabia em 40 (23/12/2026)
    tipo: Mapped[str] = mapped_column(String(120), default="")
    dados: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    tamanho: Mapped[int] = mapped_column(Integer, default=0)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)
    # nome do arquivo que a equipe mandou pela tela (o PDF, a planilha...); vazio nos que chegam
    nome: Mapped[str] = mapped_column(String(200), default="", server_default="")


class MensagemOficial(DaAR, Base):
    """Conversas do número da API oficial da Meta, para a tela API Oficial (pedido da Maria em 21/11/2026: "preciso ver
    as respostas dos clientes em algum lugar"): tudo o que o número oficial manda (os avisos da Renovação, os testes) e
    tudo o que chega nele, de cliente ou não, com a situação da entrega que a Meta avisa. Esse número não abre em
    celular nenhum (está ligado direto na API): é aqui que a equipe acompanha. Chave da conversa: telefone com DDD e o 9
    (util.com_nono_digito). Guardadas pelo mesmo prazo da cópia das conversas (guarda_conversas_meses)."""
    __tablename__ = "mensagens_oficiais"
    id: Mapped[int] = mapped_column(primary_key=True)
    conta_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # contas_whatsapp_oficial.id
    wamid: Mapped[str] = mapped_column(String(160), default="", index=True)  # id da mensagem na Meta
    telefone: Mapped[str] = mapped_column(String(20), index=True)
    nome: Mapped[str] = mapped_column(String(200), default="")  # nome do perfil do WhatsApp (só nas que chegam)
    direcao: Mapped[str] = mapped_column(String(10))  # entrada (contato -> número oficial) ou saida
    tipo: Mapped[str] = mapped_column(String(20), default="texto")  # texto, botao, modelo ou midia
    texto: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="")  # recebida, enviada, entregue, lida, falhou
    erro: Mapped[str] = mapped_column(Text, default="")
    lead_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    lida: Mapped[bool] = mapped_column(Boolean, default=False)  # a equipe já abriu a conversa (as que chegam)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)  # a situação da entrega mudou
    # quando o contato recebeu e quando leu (a hora que a Meta manda junto com a situação; 23/11/2026)
    entregue_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    visualizada_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # foto ou figurinha que o contato mandou (23/11/2026): o id da mídia na Meta, que vale 7 dias; o relógio baixa
    # (whatsapp_oficial.baixar_imagens_recebidas) e guarda em imagens_oficiais. Tentativas que não deram certo:
    midia_id: Mapped[str] = mapped_column(String(120), default="")
    midia_tentativas: Mapped[int] = mapped_column(Integer, default=0)


class ImagemOficial(DaAR, Base):
    """A imagem que foi numa mensagem do número oficial (a arte do aviso de vencimento, a de exemplo do teste) ou que
    chegou nele (a foto ou a figurinha de um contato, baixada da Meta), para a tela API Oficial mostrar dentro da
    mensagem (pedidos da Maria em 23/11/2026: "não consigo ver a imagem das mensagens para saber se saíram corretas" e
    as fotos dos clientes). A da arte é uma cópia: a de artes_aviso sai em 10 dias. Fica o mesmo prazo da conversa
    (guarda_conversas_meses) e não vai no backup (como as artes)."""
    __tablename__ = "imagens_oficiais"
    id: Mapped[int] = mapped_column(primary_key=True)
    mensagem_id: Mapped[int] = mapped_column(Integer, index=True)  # mensagens_oficiais.id
    # o id da mensagem na Meta, conferido junto: depois de restaurar um backup (que não leva as imagens), um número de
    # mensagem reaproveitado nunca mostra a imagem de outra
    wamid: Mapped[str] = mapped_column(String(160), default="")
    tipo: Mapped[str] = mapped_column(String(40), default="image/png")
    imagem: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)


class ConexaoWhatsApp(DaAR, Base):
    """Um número de WhatsApp ligado no computador da MS: o principal ou o de um usuário. Ver app/conexoes.py."""
    __tablename__ = "conexoes_whatsapp"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # "principal" ou o do dono (conexoes.dono_do_id)
    nome: Mapped[str] = mapped_column(String(120), default="")
    dono_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    compartilhada_todos: Mapped[bool] = mapped_column(Boolean, default=False)
    compartilhada_com: Mapped[str] = mapped_column(Text, default="[]")  # JSON com ids de usuários
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class ContaWhatsAppOficial(DaAR, Base):
    """Número da API oficial do WhatsApp (Plataforma do WhatsApp Business, da Meta) de uma AR (app/whatsapp_oficial.py;
    pedido da Maria em 16/11/2026). O token e a chave secreta do app ficam criptografados e nunca voltam para a tela."""
    __tablename__ = "contas_whatsapp_oficial"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120), default="")
    waba_id: Mapped[str] = mapped_column(String(40), default="")  # ID da conta do WhatsApp Business
    phone_number_id: Mapped[str] = mapped_column(String(40), default="", index=True)  # Identificação do número
    numero: Mapped[str] = mapped_column(String(30), default="")  # como a Meta mostra (+55 81 ...), do último teste
    token_cripto: Mapped[str] = mapped_column(Text, default="")  # token permanente do usuário do sistema
    segredo_cripto: Mapped[str] = mapped_column(Text, default="")  # chave secreta do app (confere o webhook)
    verificacao: Mapped[str] = mapped_column(String(64), default="")  # token de verificação do webhook (gerado aqui)
    situacao: Mapped[str] = mapped_column(Text, default="")  # JSON do último teste de conexão
    testado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    # o calendário da renovação (formulário do WhatsApp, "Flow", publicado na Meta pelo sistema; 23/11/2026)
    flow_agenda_id: Mapped[str] = mapped_column(String(40), default="")


class AgendamentoOficial(DaAR, Base):
    """O calendário da Renovação (pedido da Maria em 23/11/2026: "dar a opção de um calendário e ele informar a data e
    horário que ele quer"): quem toca em "Quero renovar" no aviso recebe, pelo número oficial, o formulário do WhatsApp
    com o calendário e os horários livres de quem atende (renov_agenda_usuario_id); a escolha vira reunião na Agenda
    dessa pessoa e o cliente recebe a confirmação. Ver whatsapp_oficial.processar_agendamentos e tratar_formulario.
    Situação: a_enviar, enviado, marcado, sem_vaga (a equipe combina o horário), erro ou vencido (a janela de 24 h da
    Meta fechou antes de o calendário sair)."""
    __tablename__ = "agendamentos_oficiais"
    id: Mapped[int] = mapped_column(primary_key=True)
    conta_id: Mapped[int] = mapped_column(Integer, index=True)  # contas_whatsapp_oficial.id
    lead_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    tarefa_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # o aviso que tinha o botão
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # de quem é a agenda
    telefone: Mapped[str] = mapped_column(String(20), default="")  # como em mensagens_oficiais (DDD e o 9)
    token: Mapped[str] = mapped_column(String(64), default="", index=True)  # flow_token: volta com a resposta
    situacao: Mapped[str] = mapped_column(String(20), default="a_enviar")
    teste: Mapped[bool] = mapped_column(Boolean, default=False)  # o teste da tela: confirma sem marcar reunião
    tentativas: Mapped[int] = mapped_column(Integer, default=0)
    erro: Mapped[str] = mapped_column(Text, default="")
    pedido: Mapped[str] = mapped_column(String(20), default="")  # o que o cliente escolheu ("AAAA-MM-DD HH:MM")
    dia: Mapped[date | None] = mapped_column(Date, nullable=True)  # o que ficou marcado
    hora: Mapped[str] = mapped_column(String(5), default="")
    reuniao_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # tarefas.id da reunião na Agenda
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)
    enviado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    marcado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confirmado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # a confirmação saiu


class ModeloWhatsAppOficial(DaAR, Base):
    """Modelo de mensagem (template) da Meta de uma conta oficial: o sistema pede a aprovação e acompanha a situação
    (etapa 2, Renovação; app/whatsapp_oficial.py). Primeira mensagem para o cliente só sai com modelo APROVADO."""
    __tablename__ = "modelos_whatsapp_oficial"
    id: Mapped[int] = mapped_column(primary_key=True)
    conta_id: Mapped[int] = mapped_column(Integer, index=True)
    uso: Mapped[str] = mapped_column(String(30), default="")  # renovacao_arte (com imagem) ou renovacao_texto
    nome: Mapped[str] = mapped_column(String(120), default="")  # nome do modelo na Meta (minúsculas e _)
    idioma: Mapped[str] = mapped_column(String(10), default="pt_BR")
    categoria: Mapped[str] = mapped_column(String(20), default="UTILITY")  # a pedida
    categoria_meta: Mapped[str] = mapped_column(String(20), default="")  # a que a Meta deu (pode mudar)
    status: Mapped[str] = mapped_column(String(20), default="")  # PENDING, APPROVED, REJECTED, PAUSED, DISABLED, erro
    motivo: Mapped[str] = mapped_column(Text, default="")  # motivo da recusa ou erro do pedido
    meta_id: Mapped[str] = mapped_column(String(40), default="")
    corpo: Mapped[str] = mapped_column(Text, default="")  # o texto com {{1}}, {{2}}... (como foi para a Meta)
    rodape: Mapped[str] = mapped_column(String(60), default="")
    botoes: Mapped[str] = mapped_column(Text, default="[]")  # JSON: os textos dos botões de resposta rápida
    com_imagem: Mapped[bool] = mapped_column(Boolean, default=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    atualizado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ContaAssertiva(DaAR, Base):
    """Credenciais da API da Assertiva (Localize: consultas de CPF, CNPJ, telefone, e-mail e nome/endereço) de UMA AR
    (pedido da Maria em 18/11/2026: cada marca usa a sua). Client ID e Client Secret criptografados, nunca voltam
    para a tela. A AR vem da tela de quem salva (app/isolamento.py)."""
    __tablename__ = "contas_assertiva"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id_cripto: Mapped[str] = mapped_column(Text, default="")
    segredo_cripto: Mapped[str] = mapped_column(Text, default="")
    # finalidade (LGPD) que vai em cada consulta: 1 identidade, 2 crédito, 5 legítimo interesse (app/assertiva.py)
    finalidade: Mapped[int] = mapped_column(Integer, default=5)
    situacao: Mapped[str] = mapped_column(Text, default="")  # JSON do último teste das credenciais
    testado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    atualizado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ConsultaAssertiva(DaAR, Base):
    """Cada consulta feita na Assertiva (é cobrada por consulta): quem, o quê, quando e o resultado, para ver de novo
    sem pagar. Guardada por 30 dias e depois apagada (LGPD: app/assertiva.apagar_antigas, de hora em hora)."""
    __tablename__ = "consultas_assertiva"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"), nullable=True, index=True)
    tipo: Mapped[str] = mapped_column(String(20))  # cpf, cnpj, telefone, email, nome
    chave: Mapped[str] = mapped_column(String(300), default="", index=True)  # o que foi consultado, normalizado
    finalidade: Mapped[int] = mapped_column(Integer, default=5)
    protocolo: Mapped[str] = mapped_column(String(80), default="")
    resultado: Mapped[str] = mapped_column(Text, default="")  # JSON da "resposta" da Assertiva
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)


class ContaEmail(DaAR, Base):
    """Uma conta de e-mail para as campanhas: a principal da MS (dados em Configurações > E-mail) ou a de um
    usuário (dados aqui, senha criptografada). Ver app/contas_email.py."""
    __tablename__ = "contas_email"
    id: Mapped[int] = mapped_column(primary_key=True)
    principal: Mapped[bool] = mapped_column(Boolean, default=False)
    nome: Mapped[str] = mapped_column(String(120), default="")
    dono_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    endereco: Mapped[str] = mapped_column(String(160), default="")
    nome_remetente: Mapped[str] = mapped_column(String(120), default="")
    login: Mapped[str] = mapped_column(String(160), default="")  # conta que faz o login (quando o endereço é um apelido)
    senha_cripto: Mapped[str] = mapped_column(Text, default="")
    smtp_host: Mapped[str] = mapped_column(String(120), default="smtp.gmail.com")
    smtp_porta: Mapped[int] = mapped_column(Integer, default=587)
    imap_host: Mapped[str] = mapped_column(String(120), default="imap.gmail.com")
    imap_porta: Mapped[int] = mapped_column(Integer, default=993)
    ler_respostas: Mapped[bool] = mapped_column(Boolean, default=True)
    ativa: Mapped[bool] = mapped_column(Boolean, default=True)
    dominio_livre: Mapped[bool] = mapped_column(Boolean, default=False)  # outro domínio/servidor (email.outro_dominio)
    compartilhada_todos: Mapped[bool] = mapped_column(Boolean, default=False)
    compartilhada_com: Mapped[str] = mapped_column(Text, default="[]")  # JSON com ids de usuários
    ultimo_erro: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class ContatoWhatsApp(DaAR, Base):
    """Nome do contato escolhido na tela Conversas (vale mais que o nome que veio do WhatsApp)."""
    __tablename__ = "contatos_whatsapp"
    telefone: Mapped[str] = mapped_column(String(20), primary_key=True)  # DDD + número, sem o 55
    nome: Mapped[str] = mapped_column(String(200), default="")
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class ComandoWhatsApp(DaAR, Base):
    """Botão da tela WhatsApp (nuvem) esperando o computador do WhatsApp Leads executar. Ver rotas/whatsapp.py."""
    __tablename__ = "comandos_whatsapp"
    id: Mapped[int] = mapped_column(primary_key=True)
    acao: Mapped[str] = mapped_column(String(30))       # conectar, pausar, desligar, salvar_regras, desenhar_arte
    dados: Mapped[str] = mapped_column(Text, default="{}")
    # desenhar_arte: o aviso da Renovação que vai pela API oficial (whatsapp_oficial.pedir_arte)
    tarefa_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="aguardando", index=True)  # aguardando, retirado, feito, erro
    erro: Mapped[str] = mapped_column(Text, default="")
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    # quando o computador levou (status "retirado"; desde 05/12/2026): sem resultado depois de um tempo, vira "erro"
    # (rotas/api.py, _sem_confirmacao). Vazia = levado antes disso: fica como está
    retirada_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Usuario(DaAR, Base):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    senha_hash: Mapped[str] = mapped_column(String(200))
    perfil: Mapped[str] = mapped_column(String(20), default="vendedor")
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    # Admin master (dono da plataforma, hoje o Paulo Marinho): só ele cria/promove administradores e ninguém mexe no
    # cadastro dele (pedido da Maria em 13/11/2026; ver autorizacao.motivo_para_nao_alterar)
    master: Mapped[bool] = mapped_column(Boolean, default=False)
    parceiro_id: Mapped[int | None] = mapped_column(ForeignKey("parceiros.id"), nullable=True)
    versao_sessao: Mapped[int] = mapped_column(Integer, default=1)  # muda ao trocar a senha: derruba sessões antigas
    # Senha provisória (pedido da Maria em 26/11/2026): a senha foi escolhida por outra pessoa (o administrador em
    # Configurações > Usuários ou o redefinir_senha.bat). No próximo login a pessoa só abre a tela "Troque a sua senha"
    # (seguranca.usuario_logado → /trocar-senha) até escolher uma senha dela. Quem já usava o sistema ficou com False.
    senha_provisoria: Mapped[bool] = mapped_column(Boolean, default=False)
    # Agenda para reuniões marcadas pela IA SDR (ex.: "seg-sex 09:00-12:00,14:00-18:00")
    expediente: Mapped[str] = mapped_column(String(120), default="seg-sex 09:00-12:00,14:00-18:00")
    duracao_reuniao: Mapped[int] = mapped_column(Integer, default=30)
    # onde a pessoa trabalha: os feriados do estado e da cidade dela valem para os envios e as reuniões (feriados.py)
    cidade: Mapped[str] = mapped_column(String(120), default="")
    uf: Mapped[str] = mapped_column(String(2), default="")
    # Empresa que o usuário representa nas mensagens (vazio = a padrão do sistema; ver app/marca.py)
    empresa_nome: Mapped[str] = mapped_column(String(160), default="")
    empresa_site: Mapped[str] = mapped_column(String(160), default="")
    empresa_descricao: Mapped[str] = mapped_column(String(200), default="")
    empresa_validacao: Mapped[str] = mapped_column(String(200), default="")
    empresa_preco_a1: Mapped[str] = mapped_column(String(40), default="")
    empresa_preco_a3: Mapped[str] = mapped_column(String(40), default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    ultimo_login: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Verificação em 2 etapas (app/dois_fatores.py): segredo criptografado, último código usado e os resumos dos
    # códigos de recuperação. versao_2fa muda ao ativar/zerar e invalida os "computadores confiáveis".
    totp_segredo: Mapped[str] = mapped_column(String(300), default="")
    totp_ativo: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_ultimo_passo: Mapped[int] = mapped_column(Integer, default=0)
    totp_recuperacao: Mapped[str] = mapped_column(Text, default="")
    versao_2fa: Mapped[int] = mapped_column(Integer, default=1)
    # Permissões (app/autorizacao.py): "perfil" é o tipo base (admin, gestor, funcionario, vendedor, parceiro).
    # papel_id só é usado em papéis criados pelo administrador; sem ele vale o papel do sistema com o código do perfil.
    papel_id: Mapped[int | None] = mapped_column(ForeignKey("papeis.id"), nullable=True)
    equipe_id: Mapped[int | None] = mapped_column(ForeignKey("equipes.id"), nullable=True)
    papel = relationship("Papel", foreign_keys=[papel_id], lazy="joined")
    equipe = relationship("Equipe", foreign_keys=[equipe_id])

    @property
    def perfil_nome(self) -> str:
        if self.papel is not None:
            return self.papel.nome
        return config.PERFIS.get(self.perfil, self.perfil)


class Equipe(DaAR, Base):
    """Equipe (unidade) da empresa. Serve para o alcance "só a equipe" das permissões."""
    __tablename__ = "equipes"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120), unique=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class Papel(DaAR, Base):
    """Papel (conjunto de permissões). Os 5 do sistema têm o código do perfil; os outros são criados na tela."""
    __tablename__ = "papeis"
    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(40), unique=True)
    nome: Mapped[str] = mapped_column(String(120))
    base: Mapped[str] = mapped_column(String(20), default="vendedor")    # perfil base (tipo de usuário)
    sistema: Mapped[bool] = mapped_column(Boolean, default=False)
    descricao: Mapped[str] = mapped_column(Text, default="")
    # Permissões do catálogo já consideradas: as que entram em versões novas recebem o padrão do perfil base.
    permissoes_conhecidas: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class PermissaoPapel(DaAR, Base):
    __tablename__ = "permissoes_papel"
    id: Mapped[int] = mapped_column(primary_key=True)
    papel_id: Mapped[int] = mapped_column(ForeignKey("papeis.id"), index=True)
    permissao: Mapped[str] = mapped_column(String(60))
    escopo: Mapped[str] = mapped_column(String(10), default="tudo")      # tudo | equipe | proprios


class ExcecaoPermissao(DaAR, Base):
    """Exceção de um usuário: PERMITIR ou NEGAR uma permissão (o NEGAR sempre vence)."""
    __tablename__ = "excecoes_permissao"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)
    permissao: Mapped[str] = mapped_column(String(60))
    efeito: Mapped[str] = mapped_column(String(10))                       # permitir | negar
    escopo: Mapped[str] = mapped_column(String(10), default="")           # vazio = o do papel
    ate: Mapped[date | None] = mapped_column(Date, nullable=True)         # vazio = sem prazo
    motivo: Mapped[str] = mapped_column(String(300), default="")
    criado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class Categoria(Base):
    """Categoria de parceiro (contábeis, administradoras, ERPs...). Define como achar e como abordar."""
    __tablename__ = "categorias"
    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(40), unique=True)
    nome: Mapped[str] = mapped_column(String(120))
    prioridade: Mapped[int] = mapped_column(Integer, default=50)
    aderencia: Mapped[int] = mapped_column(Integer, default=10)        # pontos de aderência ao certificado (score)
    recorrente: Mapped[bool] = mapped_column(Boolean, default=False)   # relacionamento recorrente com clientes
    cnaes: Mapped[str] = mapped_column(Text, default="")
    cnaes_com_palavra: Mapped[str] = mapped_column(Text, default="")
    palavras_chave: Mapped[str] = mapped_column(Text, default="")
    motivo: Mapped[str] = mapped_column(Text, default="")
    estrategia: Mapped[str] = mapped_column(Text, default="")
    abertura: Mapped[str] = mapped_column(Text, default="")
    gancho: Mapped[str] = mapped_column(Text, default="")
    ativa: Mapped[bool] = mapped_column(Boolean, default=True)
    sugerida_pela_ia: Mapped[bool] = mapped_column(Boolean, default=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)

    def lista(self, campo: str) -> list[str]:
        return [x.strip() for x in (getattr(self, campo) or "").split(",") if x.strip()]


class Busca(DaAR, Base):
    """Uma busca de "Encontrar novos parceiros"."""
    __tablename__ = "buscas"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    cidade: Mapped[str] = mapped_column(String(120), default="")
    estado: Mapped[str] = mapped_column(String(2), default="")
    raio_km: Mapped[int] = mapped_column(Integer, default=10)
    quantidade: Mapped[int] = mapped_column(Integer, default=100)
    tipo_empresa: Mapped[str] = mapped_column(String(80), default="")
    categoria: Mapped[str] = mapped_column(String(40), default="contabil")   # código da categoria de parceiro
    cnaes: Mapped[str] = mapped_column(String(300), default="")  # filtro por CNAE na base da Receita (vazio = categoria)
    tamanho_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tamanho_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fontes: Mapped[str] = mapped_column(String(120), default="")
    enriquecer: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(20), default="na fila")  # na fila, buscando, enriquecendo, concluida, erro
    etapa: Mapped[str] = mapped_column(String(200), default="")
    encontrados: Mapped[int] = mapped_column(Integer, default=0)
    novos: Mapped[int] = mapped_column(Integer, default=0)
    duplicados: Mapped[int] = mapped_column(Integer, default=0)
    fora_do_tamanho: Mapped[int] = mapped_column(Integer, default=0)
    erro: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Lead(DaAR, Base):
    __tablename__ = "leads"
    id: Mapped[int] = mapped_column(primary_key=True)
    empresa: Mapped[str] = mapped_column(String(200), index=True)
    cnpj: Mapped[str] = mapped_column(String(20), default="")
    responsavel: Mapped[str] = mapped_column(String(120), default="")
    cargo: Mapped[str] = mapped_column(String(80), default="")
    telefone: Mapped[str] = mapped_column(String(30), default="")
    whatsapp: Mapped[str] = mapped_column(String(30), default="")
    email: Mapped[str] = mapped_column(String(160), default="")
    # E-mail que não existe (domínio sem e-mail ou devolução "Endereço não encontrado"): ver app/email_validacao.py
    email_invalido: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    email_motivo: Mapped[str] = mapped_column(String(200), default="")
    email_verificado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    email_conferido: Mapped[str] = mapped_column(String(160), default="")  # endereço a que a marca se refere
    site: Mapped[str] = mapped_column(String(200), default="")
    instagram: Mapped[str] = mapped_column(String(120), default="")
    linkedin: Mapped[str] = mapped_column(String(200), default="")
    cidade: Mapped[str] = mapped_column(String(120), default="", index=True)
    estado: Mapped[str] = mapped_column(String(2), default="", index=True)
    endereco: Mapped[str] = mapped_column(String(250), default="")
    qtd_clientes_estimada: Mapped[int | None] = mapped_column(Integer, nullable=True)
    funcionarios: Mapped[int | None] = mapped_column(Integer, nullable=True)
    especialidade: Mapped[str] = mapped_column(String(120), default="")
    tipo_empresa: Mapped[str] = mapped_column(String(80), default="")
    socios: Mapped[str] = mapped_column(Text, default="")  # um por linha (dados públicos da Receita)
    porte: Mapped[str] = mapped_column(String(60), default="")
    regime: Mapped[str] = mapped_column(String(30), default="")  # MEI, Simples Nacional, Fora do Simples (Receita)
    categoria_id: Mapped[int | None] = mapped_column(ForeignKey("categorias.id"), nullable=True, index=True)
    # Pesquisa da IA SDR (perfil do parceiro, só com informações encontradas)
    perfil: Mapped[str] = mapped_column(Text, default="")              # JSON
    pesquisado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fit: Mapped[str] = mapped_column(String(30), default="")
    motivo_potencial: Mapped[str] = mapped_column(Text, default="")
    programa_parceiros: Mapped[bool] = mapped_column(Boolean, default=False)
    possibilidade_indicacao: Mapped[bool] = mapped_column(Boolean, default=False)
    canal_preferido: Mapped[str] = mapped_column(String(20), default="")
    classificacao_resposta: Mapped[str] = mapped_column(String(40), default="")
    automacao_pausada: Mapped[bool] = mapped_column(Boolean, default=False)
    humano_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    # Reserva: empresa travada com quem fez a campanha por 60 dias (ver app/reservas.py)
    reservado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True, index=True)
    reservado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reservado_ate: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    assumido_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Critérios marcados pelo vendedor (entram no score)
    equipe_comercial: Mapped[bool] = mapped_column(Boolean, default=False)
    multiplos_socios: Mapped[bool] = mapped_column(Boolean, default=False)
    atende_empresas: Mapped[bool] = mapped_column(Boolean, default=False)
    presenca_digital_forte: Mapped[bool] = mapped_column(Boolean, default=False)
    demonstrou_interesse: Mapped[bool] = mapped_column(Boolean, default=False)
    # Origem e LGPD
    origem: Mapped[str] = mapped_column(String(120), default="Cadastro manual")
    fonte_url: Mapped[str] = mapped_column(String(300), default="")
    busca_id: Mapped[int | None] = mapped_column(ForeignKey("buscas.id"), nullable=True, index=True)
    base_legal: Mapped[str] = mapped_column(String(120), default="Legítimo interesse (contato B2B)")
    consentimento: Mapped[bool] = mapped_column(Boolean, default=False)
    consentimento_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    opt_out: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    opt_out_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    anonimizado: Mapped[bool] = mapped_column(Boolean, default=False)
    # Funil
    status: Mapped[str] = mapped_column(String(40), default="Novo", index=True)
    score: Mapped[int] = mapped_column(Integer, default=0, index=True)
    potencial: Mapped[str] = mapped_column(String(30), default="Baixo potencial")
    motivo_perda: Mapped[str] = mapped_column(String(200), default="")
    observacoes: Mapped[str] = mapped_column(Text, default="")
    qualificacao: Mapped[str] = mapped_column(Text, default="")  # JSON da última qualificação
    sinais: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON: o que ele fez na conversa (score.SINAIS)
    vendedor_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True, index=True)
    parceiro_id: Mapped[int | None] = mapped_column(ForeignKey("parceiros.id"), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, onupdate=agora)
    ultimo_contato: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    proximo_contato: Mapped[date | None] = mapped_column(Date, nullable=True)
    enriquecido_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    contatado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    respondeu_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    interessado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reuniao_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    proposta_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    convertido_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Chaves de deduplicação (preenchidas automaticamente)
    chave_cnpj: Mapped[str] = mapped_column(String(14), default="", index=True)
    chave_dominio: Mapped[str] = mapped_column(String(160), default="", index=True)
    chave_telefone: Mapped[str] = mapped_column(String(13), default="", index=True)
    chave_whatsapp: Mapped[str] = mapped_column(String(13), default="", index=True)
    chave_email: Mapped[str] = mapped_column(String(160), default="", index=True)

    vendedor: Mapped["Usuario | None"] = relationship(foreign_keys=[vendedor_id])
    humano: Mapped["Usuario | None"] = relationship(foreign_keys=[humano_id])
    reservado_por: Mapped["Usuario | None"] = relationship(foreign_keys=[reservado_por_id])
    categoria: Mapped["Categoria | None"] = relationship()

    @property
    def etapa(self) -> int:
        return config.ETAPA_DO_STATUS.get(self.status, -1)

    @property
    def perdido(self) -> bool:
        return self.status in config.STATUS_PERDIDO


class Historico(DaAR, Base):
    """Tudo que aconteceu com um lead (também serve de registro de tratamento para a LGPD)."""
    __tablename__ = "historico"
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    tipo: Mapped[str] = mapped_column(String(30))  # status, contato, resposta, nota, ia, sistema, reuniao, lgpd
    canal: Mapped[str] = mapped_column(String(20), default="")
    descricao: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)

    usuario: Mapped["Usuario | None"] = relationship()


class Template(DaAR, Base):
    __tablename__ = "templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120))
    canal: Mapped[str] = mapped_column(String(20), default="whatsapp")
    assunto: Mapped[str] = mapped_column(String(200), default="")
    corpo: Mapped[str] = mapped_column(Text, default="")
    # Nome do template aprovado na Meta (só para envio pela API oficial do WhatsApp)
    nome_meta: Mapped[str] = mapped_column(String(120), default="")
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    # Modelos por segmento (app/modelos_segmento.py): código da categoria e toque da IA SDR; vazio = geral
    categoria: Mapped[str] = mapped_column(String(40), default="", index=True)
    angulo: Mapped[str] = mapped_column(String(20), default="")


class Cadencia(DaAR, Base):
    __tablename__ = "cadencias"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120))
    descricao: Mapped[str] = mapped_column(Text, default="")
    ativa: Mapped[bool] = mapped_column(Boolean, default=True)
    passos: Mapped[list["PassoCadencia"]] = relationship(
        back_populates="cadencia", order_by="PassoCadencia.dia", cascade="all, delete-orphan")


class PassoCadencia(DaAR, Base):
    __tablename__ = "passos_cadencia"
    id: Mapped[int] = mapped_column(primary_key=True)
    cadencia_id: Mapped[int] = mapped_column(ForeignKey("cadencias.id", ondelete="CASCADE"))
    dia: Mapped[int] = mapped_column(Integer, default=1)
    canal: Mapped[str] = mapped_column(String(20), default="whatsapp")
    acao: Mapped[str] = mapped_column(String(200), default="")
    template_id: Mapped[int | None] = mapped_column(ForeignKey("templates.id"), nullable=True)
    hora: Mapped[str] = mapped_column(String(5), default="09:00")
    angulo: Mapped[str] = mapped_column(String(20), default="")   # ângulo da mensagem na cadência SDR

    cadencia: Mapped[Cadencia] = relationship(back_populates="passos")
    template: Mapped["Template | None"] = relationship()


class BuscaCnpja(DaAR, Base):
    """Uma consulta à API da CNPJá (Empresas novas): quando, o quê, quanto achou e a campanha que saiu dela."""
    __tablename__ = "buscas_cnpja"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    desde: Mapped[date | None] = mapped_column(Date, nullable=True)
    ate: Mapped[date | None] = mapped_column(Date, nullable=True)
    ufs: Mapped[str] = mapped_column(String(120), default="")
    cnaes: Mapped[str] = mapped_column(String(200), default="")
    teste: Mapped[bool] = mapped_column(Boolean, default=False)       # consulta de teste (10 empresas, 1 crédito)
    automatica: Mapped[bool] = mapped_column(Boolean, default=False)  # feita pela rotina diária
    encontradas: Mapped[int] = mapped_column(Integer, default=0)
    fora: Mapped[int] = mapped_column(Integer, default=0)              # excluídas (listas, repetidas, MEI...)
    creditos: Mapped[int] = mapped_column(Integer, default=0)          # estimativa: 1 a cada 10 empresas
    campanha_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)


class EmpresaCnpja(DaAR, Base):
    """Empresa que a API da CNPJá devolveu numa busca (a lista que o usuário confere antes/depois da campanha)."""
    __tablename__ = "buscas_cnpja_empresas"
    id: Mapped[int] = mapped_column(primary_key=True)
    busca_id: Mapped[int] = mapped_column(ForeignKey("buscas_cnpja.id", ondelete="CASCADE"), index=True)
    cnpj: Mapped[str] = mapped_column(String(14), default="", index=True)
    razao_social: Mapped[str] = mapped_column(String(200), default="")
    nome_fantasia: Mapped[str] = mapped_column(String(200), default="")
    cnae: Mapped[str] = mapped_column(String(7), default="")
    cnae_texto: Mapped[str] = mapped_column(String(200), default="")
    uf: Mapped[str] = mapped_column(String(2), default="")
    cidade: Mapped[str] = mapped_column(String(120), default="")
    endereco: Mapped[str] = mapped_column(String(250), default="")
    aberta_em: Mapped[date | None] = mapped_column(Date, nullable=True)
    situacao: Mapped[str] = mapped_column(String(40), default="")
    porte: Mapped[str] = mapped_column(String(60), default="")
    natureza: Mapped[str] = mapped_column(String(120), default="")
    natureza_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # capital social que a CNPJá informa (company.equity, em reais): a busca e a campanha preferem o maior (23/11/2026)
    capital: Mapped[float | None] = mapped_column(Float, nullable=True)
    telefones_fixos: Mapped[str] = mapped_column(String(120), default="")  # separados por vírgula (DDD + número)
    celulares: Mapped[str] = mapped_column(String(120), default="")
    emails: Mapped[str] = mapped_column(Text, default="")                  # separados por vírgula
    motivo_fora: Mapped[str] = mapped_column(String(200), default="")      # vazio = pode entrar na campanha
    lead_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Campanha(DaAR, Base):
    __tablename__ = "campanhas"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(160))
    pedido: Mapped[str] = mapped_column(Text, default="")              # texto livre da MS ("quero parceiros...")
    categorias: Mapped[str] = mapped_column(String(300), default="")   # códigos separados por vírgula
    cidade: Mapped[str] = mapped_column(String(120), default="")
    estado: Mapped[str] = mapped_column(String(2), default="")
    quantidade: Mapped[int] = mapped_column(Integer, default=0)
    canais: Mapped[str] = mapped_column(String(60), default="whatsapp,email")
    objetivo: Mapped[str] = mapped_column(String(200), default="Encontrar parceiros")
    tom: Mapped[str] = mapped_column(String(30), default="consultivo")
    cta: Mapped[str] = mapped_column(String(config.CTA_MAXIMO), default="")  # pergunta final (200 até 04/12, 500 até 07/12/2026)
    # teste A/B (23/12/2026): a pergunta que a outra metade das empresas recebe no lugar da `cta` (sdr.metade_do_teste)
    cta_b: Mapped[str | None] = mapped_column(String(config.CTA_MAXIMO), nullable=True)
    # o texto do 1º contato escrito por uma pessoa (Empresas novas e ritmo humanizado), como estava na montagem, e a
    # segunda versão, se houver teste A/B (25/12/2026): {"angulo", "a", "b"}, em app/versoes.py
    versoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # gerando → aguardando_aprovacao → ativa → concluida | cancelada | erro
    status: Mapped[str] = mapped_column(String(30), default="ativa", index=True)
    etapa: Mapped[str] = mapped_column(String(200), default="")
    erro: Mapped[str] = mapped_column(Text, default="")
    inicio: Mapped[date | None] = mapped_column(Date, nullable=True)
    aprovado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    aprovado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cadencia_id: Mapped[int | None] = mapped_column(ForeignKey("cadencias.id"), nullable=True)
    busca_id: Mapped[int | None] = mapped_column(ForeignKey("buscas.id"), nullable=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    personalizar_ia: Mapped[bool] = mapped_column(Boolean, default=False)
    status_ia: Mapped[str] = mapped_column(String(120), default="")
    arquivada: Mapped[bool] = mapped_column(Boolean, default=False)  # some da lista (Ver arquivadas)
    conexao_id: Mapped[str] = mapped_column(String(40), default="")  # número escolhido pelo admin (vazio = automático)
    # WhatsApp sai sozinho depois da aprovação, também para contato frio: o admin liga por campanha (as de Empresas
    # novas já saem sozinhas). Mesmas travas da fila automática (campanhas.campanhas_que_saem_sozinhas)
    whatsapp_sozinho: Mapped[bool] = mapped_column(Boolean, default=False)
    # WhatsApp pela API oficial da Meta (número oficial da AR, modelos aprovados) em vez do WhatsApp Leads (QR code):
    # etapa 2, Renovação (pedido da Maria em 16/11/2026). Fila própria: whatsapp_oficial.processar_fila
    envio_oficial: Mapped[bool] = mapped_column(Boolean, default=False)
    # E-mail em HTML com a marca (módulo "email_html" da AR): o botão da Nova campanha e da configuração das Empresas
    # novas, que só aparece com o módulo liberado (pedido de 17/11/2026). Padrão sim (visual.usa_html_da_marca)
    email_html: Mapped[bool] = mapped_column(Boolean, default=True)
    # Visual (HTML no e-mail, imagem no WhatsApp) — app/visual.py. toques: "seguintes" (do 2º em diante) ou "todos"
    visual_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    visual_canais: Mapped[str] = mapped_column(String(40), default="")
    visual_toques: Mapped[str] = mapped_column(String(20), default="seguintes")
    so_fixo: Mapped[str] = mapped_column(Text, default="")  # ids dos leads só com telefone fixo (o usuário liga)
    tipo: Mapped[str] = mapped_column(String(30), default="parceiros", index=True)  # parceiros | empresas_novas
    # De onde vêm as empresas: "receita" ou "lista:<id>" (lista importada, ver app/bases_importadas.py)
    base: Mapped[str] = mapped_column(String(30), default="receita")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)

    cadencia: Mapped["Cadencia | None"] = relationship()


class Tarefa(DaAR, Base):
    """Item da agenda: passo de cadência, follow-up, reunião ou renovação."""
    __tablename__ = "tarefas"
    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(20), default="prospeccao")  # prospeccao, followup, reuniao, renovacao, indicacao
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), nullable=True, index=True)
    cliente_id: Mapped[int | None] = mapped_column(ForeignKey("clientes.id", ondelete="CASCADE"), nullable=True)
    certificado_id: Mapped[int | None] = mapped_column(ForeignKey("certificados.id", ondelete="CASCADE"), nullable=True)
    parceiro_id: Mapped[int | None] = mapped_column(ForeignKey("parceiros.id"), nullable=True)
    campanha_id: Mapped[int | None] = mapped_column(ForeignKey("campanhas.id"), nullable=True)
    passo_id: Mapped[int | None] = mapped_column(ForeignKey("passos_cadencia.id", ondelete="SET NULL"), nullable=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True, index=True)
    canal: Mapped[str] = mapped_column(String(20), default="whatsapp")
    data: Mapped[date] = mapped_column(Date, index=True)
    hora: Mapped[str] = mapped_column(String(5), default="09:00")
    # Toque que já estava atrasado e o sistema remarcou sozinho (vagas.replanejar, vagas_email.replanejar, feriados,
    # feriados da Renovação, nova tentativa da API oficial): o dia e a hora que ele perdeu (a primeira vez); a Agenda
    # (remarcar) e a correção de e-mail (campanhas.corrigir_email) limpam. Só para as telas
    # Envios e Minha fila continuarem mostrando o atraso (pedido da Maria em 30/11/2026: "você está misturando os
    # programados com os atrasados"). As filas e as vagas seguem data/hora, como antes.
    atrasado_desde: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    acao: Mapped[str] = mapped_column(String(250), default="")
    assunto: Mapped[str] = mapped_column(String(200), default="")
    mensagem: Mapped[str] = mapped_column(Text, default="")
    # Campanha da IA: os dois modelos do mesmo toque (o time pode trocar de canal se achar outro contato)
    mensagem_whatsapp: Mapped[str] = mapped_column(Text, default="")
    mensagem_email: Mapped[str] = mapped_column(Text, default="")
    assunto_email: Mapped[str] = mapped_column(String(200), default="")
    com_visual: Mapped[bool] = mapped_column(Boolean, default=False)  # este toque usa o visual da campanha
    angulo: Mapped[str] = mapped_column(String(20), default="")
    # qual versão do 1º contato a empresa recebe ("a" ou "b", em Campanha.versoes): a mesma em todos os toques dela.
    # Vazio: campanha sem versões ou texto mudado à mão (fora da conta do teste A/B)
    versao: Mapped[str | None] = mapped_column(String(1), nullable=True)
    # rascunho (campanha aguardando aprovação), pendente, feita, pulada, cancelada
    status: Mapped[str] = mapped_column(String(20), default="pendente", index=True)
    resultado: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    concluida_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    lead: Mapped["Lead | None"] = relationship()
    cliente: Mapped["Cliente | None"] = relationship()
    certificado: Mapped["Certificado | None"] = relationship()
    parceiro: Mapped["Parceiro | None"] = relationship()
    usuario: Mapped["Usuario | None"] = relationship()


class Mensagem(DaAR, Base):
    """Histórico de mensagens (geradas, copiadas, enviadas). Base do limite diário e do controle de frequência."""
    __tablename__ = "mensagens"
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), nullable=True, index=True)
    tarefa_id: Mapped[int | None] = mapped_column(ForeignKey("tarefas.id", ondelete="SET NULL"), nullable=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    canal: Mapped[str] = mapped_column(String(20))
    campanha_id: Mapped[int | None] = mapped_column(ForeignKey("campanhas.id"), nullable=True, index=True)
    categoria_id: Mapped[int | None] = mapped_column(ForeignKey("categorias.id"), nullable=True)
    angulo: Mapped[str] = mapped_column(String(20), default="")
    respondida: Mapped[bool] = mapped_column(Boolean, default=False)   # o lead respondeu depois desta mensagem
    modo: Mapped[str] = mapped_column(String(20), default="manual")  # manual (copiar/abrir) ou api
    direcao: Mapped[str] = mapped_column(String(10), default="saida")
    assunto: Mapped[str] = mapped_column(String(200), default="")
    corpo: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="enviada")  # copiada, enviada, entregue, lida, falhou, recebida
    id_externo: Mapped[str] = mapped_column(String(120), default="", index=True)
    conexao: Mapped[str] = mapped_column(String(40), default="")  # WhatsApp: por qual número saiu
    erro: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)


class Parceiro(DaAR, Base):
    __tablename__ = "parceiros"
    id: Mapped[int] = mapped_column(primary_key=True)
    escritorio: Mapped[str] = mapped_column(String(200))
    responsavel: Mapped[str] = mapped_column(String(120), default="")
    cnpj: Mapped[str] = mapped_column(String(20), default="")
    telefone: Mapped[str] = mapped_column(String(30), default="")
    email: Mapped[str] = mapped_column(String(160), default="")
    cidade: Mapped[str] = mapped_column(String(120), default="")
    estado: Mapped[str] = mapped_column(String(2), default="")
    data_entrada: Mapped[date] = mapped_column(Date, default=date.today)
    status: Mapped[str] = mapped_column(String(20), default="EM ATIVAÇÃO", index=True)
    # Regra de comissão própria (vazio = usa a regra do produto)
    comissao_tipo: Mapped[str] = mapped_column(String(12), default="")  # "", percentual, fixo
    comissao_valor: Mapped[float] = mapped_column(Float, default=0)
    chave_pix_cripto: Mapped[str] = mapped_column(Text, default="")  # guardada criptografada
    vendedor_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"), nullable=True)
    ultimo_contato: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    observacoes: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)

    vendedor: Mapped["Usuario | None"] = relationship(foreign_keys=[vendedor_id])


class Cliente(DaAR, Base):
    """Cliente final (quem compra o certificado), normalmente indicado por um parceiro."""
    __tablename__ = "clientes"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(200))
    cnpj: Mapped[str] = mapped_column(String(20), default="")  # CNPJ ou CPF
    contato: Mapped[str] = mapped_column(String(120), default="")
    telefone: Mapped[str] = mapped_column(String(30), default="")
    email: Mapped[str] = mapped_column(String(160), default="")
    parceiro_id: Mapped[int | None] = mapped_column(ForeignKey("parceiros.id"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="Indicado")
    produto_interesse: Mapped[str] = mapped_column(String(120), default="")
    origem: Mapped[str] = mapped_column(String(40), default="Indicação")
    observacoes: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)

    parceiro: Mapped["Parceiro | None"] = relationship()


class Produto(DaAR, Base):
    __tablename__ = "produtos"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120))
    preco: Mapped[float] = mapped_column(Float, default=0)
    custo: Mapped[float] = mapped_column(Float, default=0)
    comissao_tipo: Mapped[str] = mapped_column(String(12), default="percentual")  # percentual ou fixo
    comissao_valor: Mapped[float] = mapped_column(Float, default=config.COMISSAO_PADRAO_PERCENTUAL)
    validade_meses: Mapped[int] = mapped_column(Integer, default=12)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)


class Venda(DaAR, Base):
    __tablename__ = "vendas"
    id: Mapped[int] = mapped_column(primary_key=True)
    cliente_id: Mapped[int] = mapped_column(ForeignKey("clientes.id"), index=True)
    parceiro_id: Mapped[int | None] = mapped_column(ForeignKey("parceiros.id"), nullable=True, index=True)
    produto_id: Mapped[int | None] = mapped_column(ForeignKey("produtos.id"), nullable=True)
    vendedor_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    data: Mapped[date] = mapped_column(Date, default=date.today, index=True)
    tipo: Mapped[str] = mapped_column(String(12), default="nova")  # nova ou renovacao
    valor: Mapped[float] = mapped_column(Float, default=0)
    custo: Mapped[float] = mapped_column(Float, default=0)
    comissao: Mapped[float] = mapped_column(Float, default=0)
    comissao_paga: Mapped[bool] = mapped_column(Boolean, default=False)
    comissao_paga_em: Mapped[date | None] = mapped_column(Date, nullable=True)
    observacoes: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    # venda de renovação (04/12/2026): o certificado que ela renovou, para voltá-lo a Ativo se a venda for excluída. Sem
    # chave estrangeira: certificados.venda_id já aponta para cá, e o ciclo mudaria a ordem das tabelas (sorted_tables)
    # nas cópias e no apagar de uma AR (ars.py)
    certificado_anterior_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    cliente: Mapped[Cliente] = relationship()
    parceiro: Mapped["Parceiro | None"] = relationship()
    produto: Mapped["Produto | None"] = relationship()
    vendedor: Mapped["Usuario | None"] = relationship()


class Certificado(DaAR, Base):
    """Certificado emitido: base do controle de vencimentos e renovações."""
    __tablename__ = "certificados"
    id: Mapped[int] = mapped_column(primary_key=True)
    cliente_id: Mapped[int | None] = mapped_column(ForeignKey("clientes.id"), nullable=True)
    cliente_nome: Mapped[str] = mapped_column(String(200))
    cnpj: Mapped[str] = mapped_column(String(20), default="")
    tipo: Mapped[str] = mapped_column(String(120), default="")
    data_emissao: Mapped[date | None] = mapped_column(Date, nullable=True)
    data_vencimento: Mapped[date] = mapped_column(Date, index=True)
    parceiro_id: Mapped[int | None] = mapped_column(ForeignKey("parceiros.id"), nullable=True, index=True)
    venda_id: Mapped[int | None] = mapped_column(ForeignKey("vendas.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="Ativo", index=True)
    ultimo_alerta: Mapped[int | None] = mapped_column(Integer, nullable=True)  # menor alerta já gerado (dias)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    # Renovação (app/renovacao.py, pedido da Maria em 12/11/2026): certificados do "Relatório de renovação" importado
    # na tela Renovação (origem "planilha"; chave = protocolo). O contato vem só da planilha. A data de nascimento da
    # planilha nunca é guardada.
    origem: Mapped[str] = mapped_column(String(20), default="")
    protocolo: Mapped[str] = mapped_column(String(30), default="", index=True)
    responsavel: Mapped[str] = mapped_column(String(200), default="")
    whatsapp: Mapped[str] = mapped_column(String(30), default="")
    telefone: Mapped[str] = mapped_column(String(30), default="")
    email: Mapped[str] = mapped_column(String(160), default="")
    parceiro_nome: Mapped[str] = mapped_column(String(200), default="")
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"), nullable=True, index=True)
    campanha_id: Mapped[int | None] = mapped_column(ForeignKey("campanhas.id", ondelete="SET NULL"), nullable=True,
                                                    index=True)  # campanha de renovação que avisou (ou vai avisar)
    fora_motivo: Mapped[str] = mapped_column(String(160), default="")  # não entra em campanha (ex.: pediu SAIR)
    importado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # colunas Ponto e Unidade da planilha (26/11/2026): o ponto de atendimento pode ficar fora dos avisos (quadro 4)
    ponto: Mapped[str] = mapped_column(String(120), default="")
    unidade: Mapped[str] = mapped_column(String(160), default="")

    parceiro: Mapped["Parceiro | None"] = relationship()
    cliente: Mapped["Cliente | None"] = relationship()
    lead: Mapped["Lead | None"] = relationship()


class Oportunidade(DaAR, Base):
    """Lead que respondeu: a IA para e entrega ao time humano (handoff)."""
    __tablename__ = "oportunidades"
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    temperatura: Mapped[str] = mapped_column(String(10), default="quente")   # quente ou morna
    classificacao: Mapped[str] = mapped_column(String(40), default="")
    canal: Mapped[str] = mapped_column(String(20), default="")
    mensagem_enviada: Mapped[str] = mapped_column(Text, default="")
    resposta: Mapped[str] = mapped_column(Text, default="")
    resumo: Mapped[str] = mapped_column(Text, default="")
    objecoes: Mapped[str] = mapped_column(Text, default="")
    interesse: Mapped[str] = mapped_column(String(60), default="")
    proximo_passo: Mapped[str] = mapped_column(String(250), default="")
    status: Mapped[str] = mapped_column(String(20), default="nova", index=True)  # nova, assumida, descartada
    motivo: Mapped[str] = mapped_column(String(80), default="")  # da descartada, o porquê (config.MOTIVOS_DESCARTE);
    # da atendida, no que deu, se alguém anotou (config.RESULTADOS_ATENDIMENTO)
    motivo_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # até quando vale o que anotaram na atendida
    responsavel_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    assumida_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)

    lead: Mapped["Lead"] = relationship()
    responsavel: Mapped["Usuario | None"] = relationship()


class Notificacao(DaAR, Base):
    __tablename__ = "notificacoes"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True)
    texto: Mapped[str] = mapped_column(String(300))
    link: Mapped[str] = mapped_column(String(200), default="")
    lida: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class Conhecimento(DaAR, Base):
    """Base de conhecimento: o que a IA SDR pode responder sozinha (sem negociar)."""
    __tablename__ = "base_conhecimento"
    id: Mapped[int] = mapped_column(primary_key=True)
    pergunta: Mapped[str] = mapped_column(String(250))
    resposta: Mapped[str] = mapped_column(Text)
    ativa: Mapped[bool] = mapped_column(Boolean, default=True)


class ConversaAgente(DaAR, Base):
    """SDR Core, o agente do balão (app/agente.py, pedido da Maria em 23/12/2026): uma conversa de uma pessoa da equipe
    com ele. Só quem começou vê, e só dentro da marca em que começou (o Admin Master tem uma lista em cada marca)."""
    __tablename__ = "agente_conversas"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True)
    titulo: Mapped[str] = mapped_column(String(120), default="")  # o começo da primeira pergunta
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)  # guarda: agente.DIAS_GUARDA


class MensagemAgente(DaAR, Base):
    """Uma pergunta da pessoa ou uma resposta do SDR Core (tabela agente_conversas)."""
    __tablename__ = "agente_mensagens"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversa_id: Mapped[int] = mapped_column(ForeignKey("agente_conversas.id", ondelete="CASCADE"), index=True)
    papel: Mapped[str] = mapped_column(String(10))  # pessoa ou agente
    texto: Mapped[str] = mapped_column(Text, default="")
    situacao: Mapped[str] = mapped_column(String(12), default="pronta")  # pensando, pronta ou erro
    # os leads que a resposta consultou, no formato |12|45|: anonimizar um lead (LGPD) apaga as mensagens que o citam
    leads: Mapped[str] = mapped_column(Text, default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)


class UsoAgente(DaAR, Base):
    """Quanto cada pessoa usou a IA do SDR Core em cada dia (cada pergunta livre é paga): os limites da marca e o gasto
    do mês saem daqui, e apagar uma conversa não muda a conta. As respostas rápidas (sem IA) não contam."""
    __tablename__ = "agente_uso"
    __table_args__ = (UniqueConstraint("tenant_id", "usuario_id", "dia", name="uq_agente_uso_dia"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True)
    dia: Mapped[date] = mapped_column(Date, index=True)
    perguntas: Mapped[int] = mapped_column(Integer, default=0)
    # tokens cobrados: entrada nova, entrada guardada (cache: gravar e reler têm outro preço) e saída
    entrada: Mapped[int] = mapped_column(Integer, default=0)
    cache_gravada: Mapped[int] = mapped_column(Integer, default=0)
    cache_lida: Mapped[int] = mapped_column(Integer, default=0)
    saida: Mapped[int] = mapped_column(Integer, default=0)
    custo: Mapped[int] = mapped_column(Integer, default=0)  # estimativa em milionésimos de dólar (agente_ia.PRECOS)


class NotaAgente(DaAR, Base):
    """O que a pessoa achou de uma resposta do SDR Core (os polegares do balão; pedido da Maria em 23/12/2026, "feedback
    humano"). Só códigos, sem texto da conversa: a nota fica quando a conversa é apagada e serve para o aprendizado da
    marca (app/aprendizado.py)."""
    __tablename__ = "agente_notas"
    id: Mapped[int] = mapped_column(primary_key=True)
    mensagem_id: Mapped[int | None] = mapped_column(ForeignKey("agente_mensagens.id", ondelete="SET NULL"),
                                                    nullable=True, unique=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True)
    boa: Mapped[bool] = mapped_column(Boolean, default=True)
    motivos: Mapped[str] = mapped_column(String(200), default="")  # códigos de agente.MOTIVOS_DA_NOTA: "|longa|contexto|"
    pedido: Mapped[str] = mapped_column(String(30), default="")  # a opção pronta que gerou a resposta (vazio = pergunta escrita)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)


class MemoriaLead(DaAR, Base):
    """O que as conversas com um lead já mostraram (app/memoria.py; pedido da Maria em 23/12/2026, "cada lead deve possuir
    uma memória comercial persistente"): os fatos que ele contou, as objeções, o resumo e o próximo passo. Uma por lead, da
    marca dele. Quem escreve é a IA, em segundo plano, depois que a conversa para; a equipe corrige na ficha. Sem telefone,
    e-mail nem CPF. Sai com o lead, na anonimização e em "Apagar conversa" (LGPD)."""
    __tablename__ = "memorias_lead"
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), unique=True)
    resumo: Mapped[str] = mapped_column(Text, default="")
    assunto: Mapped[str] = mapped_column(String(120), default="")
    # códigos das listas de memoria.py
    intencao: Mapped[str] = mapped_column(String(30), default="")
    sentimento: Mapped[str] = mapped_column(String(20), default="")
    interesse: Mapped[str] = mapped_column(String(20), default="")
    urgencia: Mapped[str] = mapped_column(String(20), default="")
    tom: Mapped[str] = mapped_column(String(20), default="")
    # JSON [{campo, valor, frase, quando, de, conexao}]: de = lead ou equipe; conexao = o número de WhatsApp, quando a
    # mensagem só existe na cópia das conversas dele (quem não abre o número não vê o fato)
    fatos: Mapped[str] = mapped_column(Text, default="")
    objecoes: Mapped[str] = mapped_column(Text, default="")  # JSON [{tipo, frase, quando, situacao, abordagem, conexao}]
    produtos: Mapped[str] = mapped_column(Text, default="")  # JSON [nome]
    acao: Mapped[str] = mapped_column(String(20), default="")  # a próxima ação que a IA sugeriu
    acao_texto: Mapped[str] = mapped_column(Text, default="")
    acao_motivo: Mapped[str] = mapped_column(Text, default="")
    mensagem: Mapped[str] = mapped_column(Text, default="")  # a próxima mensagem para o lead: uma pessoa confere e manda
    # JSON [{quando, usou}]: a primeira mensagem da equipe depois de cada sugestão era a da IA (com ou sem retoques)?
    sugestoes: Mapped[str] = mapped_column(Text, default="")
    # retorno que o lead pediu ("me chama em março"): o dia, a tarefa criada (sem chave: ela pode sair) e o pedido dele
    # (a hora, o começo da mensagem, que diz se é o mesmo pedido, o prazo como ele falou e o porquê)
    retorno_em: Mapped[date | None] = mapped_column(Date, nullable=True)
    retorno_tarefa_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retorno_pedido_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    retorno_chave: Mapped[str] = mapped_column(String(100), default="")
    retorno_hora: Mapped[str] = mapped_column(String(5), default="")  # a da tarefa, para saber se alguém mexeu nela
    retorno_hora_dele: Mapped[str] = mapped_column(String(5), default="")  # a que ele pediu; vazia se não disse
    retorno_periodo: Mapped[str] = mapped_column(String(80), default="")
    retorno_motivo: Mapped[str] = mapped_column(Text, default="")
    # JSON [id]: os números de WhatsApp com mensagens que só existem na cópia das conversas e que a IA leu (quem não abre
    # um deles não vê o resumo)
    numeros: Mapped[str] = mapped_column(Text, default="")
    lida_ate: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # a conversa já lida vai até aqui
    reler: Mapped[bool] = mapped_column(Boolean, default=False)  # escrevemos depois da leitura e ele não respondeu
    pedida_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # alguém pediu a leitura agora
    erros: Mapped[int] = mapped_column(Integer, default=0)  # leituras seguidas sem resposta que preste
    espera_ate: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class UsoMemoria(DaAR, Base):
    """Quantas conversas a IA leu para a memória dos leads em cada dia e quanto custou, por marca: o limite do dia e o
    gasto do mês da tela do agente saem daqui."""
    __tablename__ = "memoria_uso"
    __table_args__ = (UniqueConstraint("tenant_id", "dia", name="uq_memoria_uso_dia"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    dia: Mapped[date] = mapped_column(Date, index=True)
    leituras: Mapped[int] = mapped_column(Integer, default=0)
    entrada: Mapped[int] = mapped_column(Integer, default=0)  # tokens
    saida: Mapped[int] = mapped_column(Integer, default=0)
    custo: Mapped[int] = mapped_column(Integer, default=0)  # estimativa em milionésimos de dólar (agente_ia.PRECOS)


class Aprendizado(DaAR, Base):
    """Um padrão que os resultados de uma marca mostraram (app/aprendizado.py; pedido da Maria em 23/12/2026, "aprendizado
    não é alteração automática"): só vale para o agente depois que alguém aprova na tela Inteligência. Só contas e códigos:
    nada do que os leads escreveram. Uma linha por marca (chave "resumo") guarda as contas do dia."""
    __tablename__ = "aprendizados"
    __table_args__ = (UniqueConstraint("tenant_id", "chave", name="uq_aprendizado_chave"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    chave: Mapped[str] = mapped_column(String(160))  # o que foi comparado: o mesmo padrão não aparece duas vezes
    tipo: Mapped[str] = mapped_column(String(20), default="")
    campanha_id: Mapped[int | None] = mapped_column(ForeignKey("campanhas.id", ondelete="SET NULL"), nullable=True)
    titulo: Mapped[str] = mapped_column(String(200), default="")
    texto: Mapped[str] = mapped_column(Text, default="")
    sugestao: Mapped[str] = mapped_column(Text, default="")
    numeros: Mapped[str] = mapped_column(Text, default="")  # JSON com as contas
    confianca: Mapped[int] = mapped_column(Integer, default=0)  # em %
    firme: Mapped[bool] = mapped_column(Boolean, default=False)  # falso = indício: entre tantas comparações, pode ser sorte
    status: Mapped[str] = mapped_column(String(12), default="novo", index=True)  # novo, aprovado, recusado
    vale: Mapped[bool] = mapped_column(Boolean, default=True)  # falso = os números mostram o contrário: saiu de uso
    # veio de uma recomendação do sistema para todas as marcas, e os números desta ainda não confirmaram
    do_sistema: Mapped[bool] = mapped_column(Boolean, default=False)
    decidido_por_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decidido_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)  # a última vez que os números confirmaram


class TentativaErrada(Base):
    """Uma tentativa errada de entrar (senha, ou o código do celular), para a trava de 15 minutos (seguranca.py). Fica
    no banco para valer igual em todos os processos do servidor: na memória de cada um, com 2 processos, eram até 10
    erros antes de travar (26/11/2026). Só o resumo (SHA-256) de "IP|e-mail" ou "2fa|pessoa": sem e-mail nem IP."""
    __tablename__ = "tentativas_erradas"
    id: Mapped[int] = mapped_column(primary_key=True)
    chave: Mapped[str] = mapped_column(String(64), index=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)


class LogAuditoria(DaAR, Base):
    __tablename__ = "logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    usuario_nome: Mapped[str] = mapped_column(String(120), default="")
    acao: Mapped[str] = mapped_column(String(80))
    entidade: Mapped[str] = mapped_column(String(40), default="")
    entidade_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detalhes: Mapped[str] = mapped_column(Text, default="")
    # plano de segurança: o módulo (Configurações, Usuários, Campanhas...) e o "antes e depois" das mudanças,
    # JSON {campo: [antes, depois]} com e-mails e telefones mascarados (seguranca.registrar_log)
    modulo: Mapped[str] = mapped_column(String(30), default="")
    mudancas: Mapped[str] = mapped_column(Text, default="")
    ip: Mapped[str] = mapped_column(String(60), default="")
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)


# ---------------------------------------------------------------- Dados iniciais (não são dados de demonstração)

# O texto do "Follow-up – WhatsApp" até 25/12/2026: cobrava a leitura da mensagem (trocar_o_followup_antigo)
FOLLOWUP_ANTIGO = ("Olá, {{nome}}! Passando para saber se conseguiu ver minha mensagem sobre a parceria da MS "
                   "Certificação Digital com a {{empresa}}.\n\nSe fizer sentido, posso explicar em 10 minutos como "
                   "funciona a comissão e o controle de renovações dos seus clientes. Qual o melhor horário?")

TEMPLATES_PADRAO = [
    ("Primeiro contato – WhatsApp", "whatsapp", "",
     "Olá, {{nome}}! Tudo bem?\n\n"
     "Vi que a {{empresa}} atende empresas aqui em {{cidade}}. Sou {{vendedor}}, da MS Certificação Digital, "
     "e estamos ampliando nosso programa de parceria com escritórios contábeis.\n\n"
     "A ideia é simples: vocês indicam os clientes que precisam de certificado digital, nossa equipe cuida de "
     "todo o processo e o escritório recebe {{comissao}}.\n\n"
     "Hoje vocês já trabalham com algum parceiro de certificação digital?"),
    ("Follow-up – WhatsApp", "whatsapp", "",
     "Olá, {{nome}}! Muitos escritórios só lembram do certificado digital do cliente quando ele já venceu.\n\n"
     "Na parceria com a MS Certificação Digital, a gente acompanha os vencimentos dos clientes da {{empresa}}, "
     "avisa antes e cuida da renovação, e o escritório recebe {{comissao}}.\n\n"
     "Hoje, quem cuida disso aí com vocês?"),
    ("Apresentação – E-mail", "email", "Parceria em certificado digital para a {{empresa}}",
     "Olá, {{nome}}, tudo bem?\n\n"
     "Sou {{vendedor}}, da MS Certificação Digital (Autoridade de Registro ICP-Brasil). Estamos ampliando "
     "nosso programa de parceria com escritórios contábeis de {{cidade}}.\n\n"
     "Como funciona:\n"
     "1. O escritório indica os clientes que precisam emitir ou renovar o certificado digital;\n"
     "2. Nossa equipe faz todo o atendimento, emissão e validação;\n"
     "3. O escritório recebe {{comissao}};\n"
     "4. Nós controlamos o vencimento e cuidamos da renovação, sempre mantendo vocês como parceiros.\n\n"
     "Posso apresentar a proposta em uma conversa rápida? Mais detalhes: {{link_parceria}}\n\n"
     "Abraço,\n{{vendedor}}\nMS Certificação Digital"),
    ("Última tentativa – E-mail", "email", "Encerrando meu contato, {{nome}}",
     "Olá, {{nome}}!\n\nTentei falar com você algumas vezes sobre a parceria da MS Certificação Digital "
     "com a {{empresa}}. Para não incomodar, este é meu último contato.\n\n"
     "Se no futuro quiser oferecer certificado digital aos seus clientes com comissão para o escritório, "
     "é só responder este e-mail.\n\nAbraço,\n{{vendedor}}"),
    ("Conexão – LinkedIn", "linkedin", "",
     "Olá, {{nome}}! Trabalho com parcerias entre escritórios contábeis e a MS Certificação Digital em "
     "{{cidade}}. Gostaria de me conectar para trocarmos ideias."),
    ("Roteiro de ligação", "ligacao", "",
     "1. Apresente-se: {{vendedor}}, da MS Certificação Digital.\n"
     "2. Pergunte se a {{empresa}} emite ou indica certificados digitais para os clientes.\n"
     "3. Explique a parceria: indicação + MS cuida de tudo + {{comissao}} + controle de renovação.\n"
     "4. Pergunte: 'Hoje vocês já têm um parceiro de certificação digital?'\n"
     "5. Proponha uma reunião de 15 minutos."),
]

CADENCIA_PADRAO = [
    (1, "whatsapp", "Primeiro contato pelo WhatsApp", "Primeiro contato – WhatsApp"),
    (2, "ligacao", "Ligar para apresentar a parceria", "Roteiro de ligação"),
    (4, "whatsapp", "Follow-up pelo WhatsApp", "Follow-up – WhatsApp"),
    (6, "email", "Enviar apresentação por e-mail", "Apresentação – E-mail"),
    (8, "linkedin", "Conectar no LinkedIn", "Conexão – LinkedIn"),
    (10, "email", "Última tentativa", "Última tentativa – E-mail"),
]


CONHECIMENTO_PADRAO = [
    ("O que é a MS Certificação Digital?",
     "A MS Certificação Digital é Autoridade de Registro ICP-Brasil e emite certificados digitais (e-CPF, e-CNPJ, "
     "NF-e e outros). Site: mscertificados.com.br."),
    ("Como funciona a parceria?",
     "O parceiro indica os clientes que precisam de certificado digital; a equipe da MS faz o atendimento, a emissão "
     "e a validação, e controla o vencimento para a renovação. O parceiro é remunerado pelas indicações; as "
     "condições comerciais são apresentadas pelo time comercial."),
    ("Como é feita a validação?", "Validação presencial em Recife ou por videoconferência."),
    ("Quais formas de pagamento?", "Pix, cartão ou boleto."),
    ("Quais certificados vocês emitem?",
     "e-CPF, e-CNPJ, NF-e, e-CPF com CEI, e-Jurídico e e-Médico, nos modelos A1 (arquivo) e A3 (sem mídia, cartão, "
     "cartão + leitora ou token)."),
]

NOME_CADENCIA_SDR = "IA SDR – 4 toques (D1, D3, D7, D12)"
CADENCIA_SDR = [
    (1, "apresentacao", "Primeiro contato (apresentação da parceria)"),
    (3, "praticidade", "Follow-up com foco em praticidade"),
    (7, "receita", "Segundo follow-up com foco em receita"),
    (12, "encerramento", "Último contato (encerramento educado)"),
]


# Cadências da IA SDR além da padrão (nov/2026): (nome, descrição, [(dia, canal, ângulo, ação)]).
# canal "auto" = WhatsApp ou e-mail conforme a campanha e a empresa; "email" = só e-mail.
CADENCIAS_SDR_EXTRAS = [
    ("Curta e segura – 2 toques (D1, D6)",
     "Primeiro contato e um último lembrete. A mais segura para WhatsApp frio: menos chance de bloqueio do número.",
     [(1, "auto", "apresentacao", "Primeiro contato"), (6, "auto", "encerramento", "Último contato (encerramento educado)")]),
    ("Leve – 3 toques em 12 dias (D1, D5, D12)",
     "Primeiro contato, um lembrete mostrando a praticidade e o encerramento. Bom equilíbrio entre insistir e respeitar.",
     [(1, "auto", "apresentacao", "Primeiro contato"), (5, "auto", "praticidade", "Lembrete com foco em praticidade"),
      (12, "auto", "encerramento", "Último contato (encerramento educado)")]),
    ("Pergunta primeiro – 3 toques (D1, D4, D10)",
     "Começa só com uma pergunta curta; explica a parceria no 2º toque e encerra no 3º.",
     [(1, "auto", "pergunta", "Pergunta rápida"), (4, "auto", "apresentacao", "Explicação da parceria"),
      (10, "auto", "encerramento", "Último contato (encerramento educado)")]),
    ("Relacionamento – 5 toques em 30 dias (D1, D4, D10, D18, D30)",
     "Mais espaçada, com uma dica útil no meio. Para quem decide devagar: administradoras, associações, franqueadoras.",
     [(1, "auto", "apresentacao", "Primeiro contato"), (4, "auto", "praticidade", "Foco em praticidade"),
      (10, "auto", "conteudo", "Dica útil para os clientes deles"), (18, "auto", "receita", "Foco em receita recorrente"),
      (30, "auto", "encerramento", "Último contato (encerramento educado)")]),
    ("Convite por e-mail – 3 e-mails (D1, D5, D11)",
     "Só e-mail, sem WhatsApp frio: convida para conversar (responder ou chamar no WhatsApp da empresa). Quem chamar vira "
     "conversa e pode receber WhatsApp depois.",
     [(1, "email", "convite", "Convite para conversar"), (5, "email", "pergunta", "Pergunta rápida"),
      (11, "email", "encerramento", "Último contato (encerramento educado)")]),
]


def _categorias_novas(db) -> None:
    """Cria as categorias padrão que ainda não existem. Os CNAEs da nova passam a ser dela: saem da categoria
    antiga e as empresas da base da Receita com esses CNAEs são reclassificadas (ex.: 6319400 saiu de Tecnologia)."""
    from sqlalchemy import update

    from .base_receita import EmpresaReceita

    existentes = {c for (c,) in db.execute(select(Categoria.codigo))}
    for c in config.CATEGORIAS_PADRAO:
        if c["codigo"] in existentes:
            continue
        db.add(Categoria(codigo=c["codigo"], nome=c["nome"], prioridade=c["prioridade"], aderencia=c["aderencia"],
                         recorrente=c["recorrente"], cnaes=c["cnaes"], cnaes_com_palavra=c["cnaes_com_palavra"],
                         palavras_chave=c["palavras_chave"], motivo=c["motivo"], estrategia=c["estrategia"],
                         abertura=c["abertura"], gancho=c["gancho"]))
        cnaes = [x for x in c["cnaes"].split(",") if x]
        for antiga in db.execute(select(Categoria).where(Categoria.codigo != c["codigo"])).scalars():
            lista = [x for x in antiga.cnaes.split(",") if x and x not in cnaes]
            if lista != [x for x in antiga.cnaes.split(",") if x]:
                antiga.cnaes = ",".join(lista)
        if cnaes:
            db.execute(update(EmpresaReceita).where(EmpresaReceita.cnae.in_(cnaes))
                       .values(categoria=c["codigo"]))
        db.flush()


def _remover_cadencias_repetidas(db) -> int:
    """Duas cópias da nuvem subindo juntas criaram as cadências novas em dobro (12/11/2026). Fica a mais antiga de
    cada nome; a repetida só sai se nenhuma campanha ou toque usa ela. Só conta como repetida a da mesma marca: a que
    uma marca criou com o nome de uma da plataforma, ou de outra marca, é dela (23/12/2026)."""
    vistas, removidas = set(), 0
    for cad in db.execute(select(Cadencia).order_by(Cadencia.id)).scalars().all():
        if (cad.tenant_id, cad.nome) not in vistas:
            vistas.add((cad.tenant_id, cad.nome))
            continue
        passos = [p.id for p in cad.passos]
        usada = db.execute(select(Campanha.id).where(Campanha.cadencia_id == cad.id).limit(1)).first() or (
            passos and db.execute(select(Tarefa.id).where(Tarefa.passo_id.in_(passos)).limit(1)).first())
        if not usada:
            db.delete(cad)
            removidas += 1
    if removidas:
        db.flush()
    return removidas


def trocar_o_followup_antigo(db) -> int:
    """O modelo do 4º dia que ainda tem o texto antigo passa para o novo (25/12/2026). Quem escreveu o seu fica com o seu."""
    novo = next(corpo for nome, _, _, corpo in TEMPLATES_PADRAO if nome == "Follow-up – WhatsApp")
    return db.execute(update(Template).where(Template.corpo == FOLLOWUP_ANTIGO).values(corpo=novo)
                      .execution_options(synchronize_session=False)).rowcount


def dados_iniciais(db) -> None:
    """Cria templates, cadências, produtos, categorias e base de conhecimento na primeira vez."""
    if not db.execute(select(func.count(Categoria.id))).scalar():
        for c in config.CATEGORIAS_PADRAO:
            db.add(Categoria(codigo=c["codigo"], nome=c["nome"], prioridade=c["prioridade"], aderencia=c["aderencia"],
                             recorrente=c["recorrente"], cnaes=c["cnaes"], cnaes_com_palavra=c["cnaes_com_palavra"],
                             palavras_chave=c["palavras_chave"], motivo=c["motivo"], estrategia=c["estrategia"],
                             abertura=c["abertura"], gancho=c["gancho"]))
    else:
        _categorias_novas(db)
    if not db.execute(select(func.count(Conhecimento.id))).scalar():
        for pergunta, resposta in CONHECIMENTO_PADRAO:
            db.add(Conhecimento(pergunta=pergunta, resposta=resposta))
    if not db.execute(select(func.count(Template.id))).scalar():
        for nome, canal, assunto, corpo in TEMPLATES_PADRAO:
            db.add(Template(nome=nome, canal=canal, assunto=assunto, corpo=corpo))
        db.flush()
    trocar_o_followup_antigo(db)
    if not db.execute(select(func.count(Cadencia.id))).scalar():
        por_nome = {t.nome: t.id for t in db.execute(select(Template)).scalars()}
        cad = Cadencia(nome="Prospecção de escritórios (10 dias)",
                       descricao="Sequência padrão: WhatsApp, ligação, follow-up, e-mail, LinkedIn e última tentativa.")
        for dia, canal, acao, template in CADENCIA_PADRAO:
            cad.passos.append(PassoCadencia(dia=dia, canal=canal, acao=acao, template_id=por_nome.get(template)))
        db.add(cad)
    db.flush()
    if not db.execute(select(Cadencia.id).where(Cadencia.nome == NOME_CADENCIA_SDR)).first():
        cad = Cadencia(nome=NOME_CADENCIA_SDR,
                       descricao="Cadência da IA SDR: cada toque tem um ângulo diferente; depois do último, "
                                 "o lead vira 'Sem resposta'.")
        for dia, angulo, acao in CADENCIA_SDR:
            cad.passos.append(PassoCadencia(dia=dia, canal="auto", acao=acao, angulo=angulo))
        db.add(cad)
    _remover_cadencias_repetidas(db)
    existentes = {n for (n,) in db.execute(select(Cadencia.nome))}
    for nome, descricao, passos in CADENCIAS_SDR_EXTRAS:  # cadências novas da IA SDR (só cria as que faltam)
        if nome in existentes:
            continue
        cad = Cadencia(nome=nome, descricao=descricao)
        for dia, canal, angulo, acao in passos:
            cad.passos.append(PassoCadencia(dia=dia, canal=canal, acao=acao, angulo=angulo))
        db.add(cad)
    from . import textos_prontos

    textos_prontos.garantir_cadencia(db)  # ritmo humanizado, só na marca Grupo Certy (15/12/2026)
    from . import modelos_segmento

    modelos_segmento.garantir(db)  # 15 modelos por segmento (só cria os que faltam)
    if not db.execute(select(func.count(Produto.id))).scalar():
        for nome, preco, meses in config.PRODUTOS_PADRAO:
            db.add(Produto(nome=nome, preco=preco, custo=0, validade_meses=meses))
