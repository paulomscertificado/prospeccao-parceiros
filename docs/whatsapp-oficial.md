# API oficial do WhatsApp (Plataforma do WhatsApp Business, da Meta)

Pedido de `<responsável>` em 16/11/2026: trocar aos poucos o WhatsApp por QR code (WhatsApp Leads, não oficial, risco de
banimento, teto de 20 contatos frios por número por dia) pela API oficial da Meta. Documentação da Meta:
<https://developers.facebook.com/documentation/business-messaging/whatsapp/overview>.

## Situação da MS (16/11/2026)

Portfólio "MS - Certificação Digital" **verificado**; número **+55 81 8343-0717** conectado na plataforma (selo do
app WhatsApp Business: provavelmente coexistência, o app continua no celular), Identificação do número
`1425129957352130`, limite **2.000** conversas iniciadas pela empresa por 24 h (sobe para 10.000 com 1.000 clientes
únicos em 7 dias com alta qualidade). Cobrança da conta em USD. Esse número não está no WhatsApp Leads.

**17/11/2026:** a conta do Facebook de `<dono do sistema>`, única administradora do portfólio da MS, tem restrição definitiva
de publicidade e não liga app nem adiciona pessoas. Decisão de `<responsável>`: a API vai para um **portfólio novo no Facebook de
outra pessoa, com um número novo** (no modelo novo de contas da Meta, número não muda de portfólio). Em 18/11/2026 `<responsável>`
começou a montar o portfólio pela conta dessa pessoa (passo a passo abaixo); nada salvo ainda no sistema.

## Regras da Meta que mudam o jeito de prospectar

- **Aceitação (opt-in)**: só pode receber mensagem da empresa quem deu o número e aceitou receber mensagens dela
  (<https://developers.facebook.com/documentation/business-messaging/whatsapp/getting-opt-in>). Renovação (clientes)
  encaixa; Empresas novas e parceiros frios não têm aceite (decisão pendente de `<responsável>`).
- **Primeira mensagem só com modelo aprovado** (`type: template`); texto livre só na janela de 24 h depois da
  última mensagem do contato.
- **Limite por portfólio** (todas as contas e números dele juntos): 250 → 2.000 (empresa verificada) → 10.000 →
  100.000 → ilimitado, automático com boa qualidade.
- **Preço por mensagem entregue** (desde 01/07/2025), por categoria: marketing, utilidade, autenticação, serviço.
  Respostas da empresa dentro da janela: 1.000 grátis por mês por número. Mensagens do cliente: grátis.

## Etapas

| Etapa | O quê | Situação |
|---|---|---|
| 1 | Conta oficial por AR (chaves protegidas), teste de conexão, mensagem de teste, webhook (respostas, SAIR, situação) | **no ar (16/11/2026)** |
| 2 | Modelos do WhatsApp (criar, mandar para aprovação, acompanhar) e ligação dos toques da **Renovação** aos modelos (utilidade) | **no ar (16/11/2026)**, desligado até a Meta aprovar e o admin ligar |
| 3 | Cópia das conversas oficiais (tela **API Oficial**) | **no ar (21/11/2026)** |
| 3b | Responder dentro da janela de 24 h pela API (IA SDR, envio manual pela tela API Oficial) | a fazer |
| 4 | Campanhas de parceiros/Empresas novas pela API (depende da decisão sobre o opt-in) | decisão de `<responsável>` |
| 5 | White label: a plataforma como Provedor de Tecnologia da Meta e Cadastro Incorporado (cada AR liga o próprio número) | depois da validação |

## Etapa 1 (no ar)

- **Tabela** `contas_whatsapp_oficial` (`modelos.ContaWhatsAppOficial`, por AR, `DaAR`): `nome`, `waba_id`,
  `phone_number_id` (Identificação do número), `numero` (do último teste), `token_cripto` e `segredo_cripto`
  (`seguranca.criptografar`; nunca voltam para a tela), `verificacao` (token de verificação do webhook, gerado
  aqui), `situacao` (JSON do último teste), `testado_em`. Um número não entra em duas contas.
- **Tela**: Configurações > WhatsApp, quadro "API oficial da Meta" (`#oficial`), permissão
  `whatsapp.gerenciar_todos`; o Admin Master configura dentro da AR ("Entrar na AR"). Rotas:
  `POST /whatsapp/oficial` (salvar e testar), `/whatsapp/oficial/testar`, `/whatsapp/oficial/teste` (um modelo
  aprovado para um número da equipe; sem modelo, texto simples), `/whatsapp/oficial/remover`
  e `/whatsapp/oficial/ativar` (abaixo). Teste recusado pela Meta: o motivo aparece no aviso (preso no alto da
  tela, `.avisos-da-acao` do `base.html`, 19/11/2026) e fica no registro de atividades (`teste_whatsapp_oficial_recusado`,
  `teste_aviso_whatsapp_oficial_recusado`). Desde 19/11/2026 o teste sem modelo vai como **texto simples**
  (`TEXTO_DE_TESTE`, de graça; a Meta só entrega para quem escreveu ao número nas últimas 24 h, erro 131047): o
  `hello_world` só sai dos números de teste da Meta (erro 131058, visto no número da MS). Falha de entrega avisada
  pelo webhook de uma mensagem que não é de um lead (ex.: o teste) fica no registro (`whatsapp_oficial_nao_entregue`).
  Token/chave em branco ao salvar = continuam os de antes. O ID da conta do WhatsApp Business pode ficar em branco:
  ao testar, o sistema descobre pelo token (`whatsapp_cloud.contas_do_token`: permissões granulares do
  `debug_token`) e **liga o app à conta** (`whatsapp_cloud.inscrever_app`, `POST /{waba}/subscribed_apps`; sem isso o
  webhook não recebe as respostas da conta). No modelo novo da Meta essa conta é a
  **conta de mensagens** (Configurações do negócio > Contas > Contas de mensagens). O token de um usuário do sistema
  **administrador** vale para todos os ativos e vem sem contas nas permissões granulares: aí o sistema procura nas
  contas atribuídas a ele (`whatsapp_cloud.contas_atribuidas`, `GET /{usuário}/assigned_whatsapp_business_accounts`) e,
  com mais de uma, fica com a que tem o número (`numeros_da_conta`; a de teste sai) — `whatsapp_oficial.conta_do_numero`
  (caso real da MS em 19/11/2026). O ID preenchido na tela de uma conta sem o número é avisado (`numero_fora_da_conta`)
  e o webhook completa a conta que estiver sem ID (`contas_por_numero`: o `entry.id` de cada evento). É o que o "Início rápido" do app faria; ele cria um número de teste e,
  para a MS, foi travado pela Meta em 16/11/2026 ("impedido temporariamente"): não é preciso usá-lo. A situação
  guarda `app_ligado` e os `avisos` (mostrados na tela).
- **Ativar o número** (pedido de `<responsável>` em 18/11/2026): número novo precisa ser **registrado** na Cloud API
  (`POST /{phone_number_id}/register` com `messaging_product` e `pin` de 6 números, a verificação em duas etapas do
  número). A Meta só aceita pela API, não pelo Gerenciador do WhatsApp nem pelo painel do app, e conta 10 pedidos por
  número a cada 72 h (erro 133016). Tela: quadro "Ativar o número na Meta" (`#ativar`, senha e repetição) →
  `POST /whatsapp/oficial/ativar` → `whatsapp_oficial.ativar_numero` (erros da Meta explicados em `ERROS_DA_ATIVACAO`).
  A senha não é guardada, some das mensagens de erro e não vai para o registro de atividades (que guarda as tentativas
  que chegaram à Meta). O teste de conexão pergunta à parte `status,platform_type,code_verification_status`
  (`whatsapp_cloud.registro_do_numero`; se a Meta recusar, o teste não cai) e guarda `ativado` (`numero_ativado`:
  `CLOUD_API`) e `status_numero`. Sem ativar: a tela avisa ("Achado na Meta, mas ainda não ativado") e a Renovação não
  liga o envio pela API (`falta_para_renovacao`). Testes: `testes/test_whatsapp_oficial.py`.
- **Foto do perfil** (25/11/2026, pedido de `<responsável>`: o logo da MS com "Canal oficial" no número da API): o número não
  abre em celular nenhum e o Gerenciador do WhatsApp só abre para a dona do portfólio na Meta, então a foto muda pela
  tela. Quadro "Foto do perfil no WhatsApp" (`#foto`, dentro da API oficial) → `POST /whatsapp/oficial/foto` →
  `whatsapp_oficial.trocar_foto`: `preparar_foto` (Pillow; o quadrado do meio, no máximo 640 x 640, JPEG; transparente
  vira branco; recusa o que não é imagem, menor que 192 x 192, maior que 5 MB ou que 40 megapixels, antes de falar com
  a Meta), o envio em partes pelo app do token (`app_do_token` + `whatsapp_cloud.subir_arquivo`, o mesmo da imagem de
  exemplo dos modelos) e `POST /{phone_number_id}/whatsapp_business_profile` com o `profile_picture_handle`
  (`trocar_foto_do_perfil`). A tela mostra a foto que está na Meta: `GET /whatsapp/oficial/foto` →
  `whatsapp_oficial.foto_atual` (`whatsapp_cloud.perfil` dá o `profile_picture_url`; `baixar_foto_do_perfil` baixa
  SEM o token, só de `whatsapp.net`/`fbcdn.net`/`fbsbx.com`, sem guardar cópia; 404 = sem foto). Registro de
  atividades: `trocou_foto_whatsapp_oficial` e `foto_whatsapp_oficial_recusada`. Testes:
  `testes/test_foto_perfil_oficial.py`.
- **Cliente da Meta**: `integracoes/whatsapp_cloud.py` — `consultar_numero` (campos `display_phone_number`,
  `verified_name`, `quality_rating`, `whatsapp_business_manager_messaging_limit`, `name_status`),
  `registro_do_numero`, `registrar_numero`, `perfil`, `subir_arquivo`, `trocar_foto_do_perfil`,
  `baixar_foto_do_perfil`, `enviar_modelo`,
  `enviar_texto_por`, `numeros_do_webhook`, `ler_webhook` (com o `phone_number_id` de cada item), `assinatura_confere`.
  Versão da API: `WHATSAPP_API_VERSAO` (padrão `v27.0`). Telefone de destino: 55 + DDD + celular com o 9
  (`util.com_nono_digito`). A forma antiga (variáveis `WHATSAPP_TOKEN`/`WHATSAPP_PHONE_NUMBER_ID`, botão "Enviar pela
  API" da ficha) continua funcionando.
- **Webhook** `/api/webhooks/whatsapp` (4 por vez em cada processo, na fila das telas: `docs/arquitetura.md`, "Conexões com o
  banco"): a verificação aceita o token de qualquer conta (ou `WHATSAPP_VERIFY_TOKEN`);
  o POST confere `X-Hub-Signature-256` **por número** (revisão de 04/12/2026): a chave secreta de uma conta libera só
  os eventos do `phone_number_id` dela, e `WHATSAPP_APP_SECRET` os de número sem conta (forma antiga) e, desde
  05/12/2026 (decisão do dono), os das contas cadastradas sem chave secreta própria (antes da revisão de 04/12/2026 era
  assim, e o número dessas contas tinha parado de receber); conta com chave aceita só a dela, e a chave de uma conta
  nunca libera o número de outra. O resto do corpo é ignorado, e sem nenhuma chave que confira volta 403. Antes qualquer chave das contas citadas no corpo valia
  para o corpo inteiro: uma marca assinava com a chave dela um evento do número de outra. A chave que não dá mais para
  ler (a `CHAVE_CRIPTOGRAFIA` mudou) não vale: `segredo()` e `token()` devolvem vazio (e a conta continua contando
  como "com chave": a geral não vale para ela). Status
  `sent/delivered/read/failed` → `Mensagem.status` (`enviada/entregue/lida/falhou`, com o erro), só na mensagem da
  marca do número, e `atualizar_entrega` só na da conta. O mesmo evento mandado de novo pela Meta (mesmo `wamid`, já
  em `mensagens_oficiais`) não é tratado outra vez, e a resposta entra com o `wamid` em `Mensagem.id_externo`.
  Mensagem recebida: "SAIR" e os outros pedidos claros (`mensagens.pede_opt_out`, a mesma decisão das campanhas:
  `docs/ia-sdr.md`, "Pedido para sair") dão opt-out só nos leads do telefone na AR da conta do número
  (decisão do dono em 05/12/2026; antes valia para todas as ARs, e uma marca tirava das listas os contatos das outras
  com um SAIR para o número dela), menos quando responde a um aviso
  de renovação: se o último WhatsApp que saiu por ESTE número para o telefone foi um aviso de renovação
  (`renovacao.aviso_respondido(..., conexao="oficial:<phone_number_id>")`, a conexão que `enviar_toque` grava), param
  só os avisos daquela renovação, sem opt-out (`renovacao.sair_dos_avisos`, desde 26/11/2026; quem já tinha opt-out
  continua fora). Até a revisão de 04/12/2026 valia o último envio de qualquer canal, número e marca (ex.: o e-mail do
  aviso, que sai umas 2 h depois do WhatsApp, ou o aviso de outra marca no mesmo celular). O resto vai para o lead da
  AR do número (`sdr.lead_pelo_telefone(..., conta.tenant_id, conexao="oficial:<phone_number_id>")`; com vários leads
  no número, o que recebeu o último WhatsApp por ESTE número, já que os números QR são outra conversa no celular) e
  entra em `sdr.processar_resposta` (classifica, para os toques, avisa a equipe). Nesta etapa nada é
  respondido sozinho pelo número oficial: a equipe responde pelo app WhatsApp Business do celular.
- **Testes**: `testes/test_whatsapp_oficial.py` (Meta imitada; nada sai de verdade).

## Etapa 2 (no ar): Renovação pelo número oficial

Pedido de `<responsável>` em 16/11/2026: "que continue fazendo essa campanha mas que seja enviada pela API da Meta".

- **Modelos** (tabela `modelos_whatsapp_oficial`, `modelos.ModeloWhatsAppOficial`, por conta/AR): dois, categoria
  **utilidade** (`UTILITY`; a Meta pode mudar para marketing: `categoria_meta`), idioma `pt_BR`:
  `aviso_vencimento_certificado_arte` (cabeçalho IMAGEM) e `aviso_vencimento_certificado` (só texto; vale para todos e é
  o que precisa estar aprovado para ligar). Corpo (`whatsapp_oficial.corpo_renovacao`, com o nome da marca da AR e a
  preposição dela: "Aqui é da MS Certificação Digital", "Aqui é do Grupo Certy"; `marca.frase`):
  `{{1}}` primeiro nome do contato, `{{2}}` o certificado ("e-CNPJ A1 em nome de ...") ou a lista numa linha, `{{3}}` o
  vencimento ("21/11/2026 (faltam 5 dias)"); valores sem quebra de linha (`renovacao.valores_do_modelo`, os
  certificados da onda do aviso: `certificados_do_aviso`). Rodapé "Para não receber estes avisos, toque em Parar
  avisos." e 3 botões de resposta rápida: **Quero renovar**, **Já renovei**, **Parar avisos**.
  `whatsapp_oficial.pedir_modelos_renovacao` (tela: Configurações > WhatsApp > API oficial > "Enviar os modelos para a
  Meta aprovar", `POST /whatsapp/oficial/modelos`): primeiro adota o que já existe na Meta com esses nomes; aprovado ou
  em análise fica; recusado/pausado vai de novo (`whatsapp_cloud.editar_modelo`); novo: `criar_modelo`
  (`POST /{waba}/message_templates`). A imagem de exemplo do modelo com a arte (`app/static/renovacao/aviso_exemplo.png`,
  dados fictícios, desenhada pelo `arte_aviso.gerar`) sobe pelo envio em partes da Meta (`app_do_token` +
  `subir_exemplo`: `POST /{app}/uploads` e o `header_handle`). Situação: `atualizar_modelos` (botão "Atualizar a
  situação", `POST /whatsapp/oficial/modelos/atualizar`, e a rotina de hora em hora `atualizar_modelos_pendentes`).
  "Enviar um aviso de exemplo" (`POST /whatsapp/oficial/modelos/teste`, `enviar_teste_renovacao`): EMPRESA EXEMPLO LTDA
  com a arte de exemplo; os botões do exemplo não fazem nada.
- **Ligar** (tela Renovação, quadro 4, só quem escolhe o número: `campanhas.escolher_numero`): "Enviar o WhatsApp dos
  avisos pela API oficial da Meta" grava `renov_envio_oficial` e marca `Campanha.envio_oficial` nas campanhas de
  renovação em andamento da marca da tela (`renovacao.aplicar_envio_oficial`; fora das marcas, nas da MS; campanha nova já
  nasce com ele em `criar_campanha`). Só
  liga com `whatsapp_oficial.falta_para_renovacao(ar) == ""` (conta com token, testada, com a chave secreta do app,
  sem a qual o webhook recusa as respostas e os botões, e o modelo só de texto aprovado; o token e a chave que não dá
  mais para ler contam como faltando, e a tela pede de novo). Desligar volta para o QR code.
- **Fila** (`whatsapp_oficial.processar_fila`, passo `fila_whatsapp_oficial` do relógio, até `POR_RODADA` = 5 avisos por
  minuto): toques pendentes de WhatsApp das campanhas com `envio_oficial`, no horário da AR e da Renovação (segunda a
  sexta, sem feriados), até `DIAS_ATRASO_AUTOMATICO` de atraso, um aviso por vez para cada empresa
  (`_toque_anterior_pendente`) e nunca dois WhatsApps automáticos em menos de 20 h. A vez reveza entre as marcas, e cada
  uma tem a sua parte da lista da rodada, como nas outras filas (`revezamento:whatsapp_oficial`; `docs/white-label.md`,
  "Fila justa"). Valem opt-out, controle de
  frequência e o limite da campanha (`mensagens.bloqueio_de_envio` sem número); o teto de contatos frios e os limites
  por número são do QR code e não valem (o limite é o da Meta: 2.000 conversas por dia no número da MS). A fila do QR
  code (`campanhas.processar_fila_whatsapp`) pula essas campanhas (`Campanha.envio_oficial.is_not(True)`); o clique
  ("Enviar" da Minha fila, "Disparar campanha") também sai pela API (`campanhas._enviar_toque`, `disparar`). A Meta
  recusou um aviso: tenta de novo depois de `NOVA_TENTATIVA_MIN` (30 min), também o de um dia anterior (antes só o de
  hoje era remarcado, e o de ontem voltava a cada minuto); o que perdeu a hora há mais de `DIAS_ATRASO_AUTOMATICO`
  volta para essa hora e espera o clique, como os outros atrasados (revisão de 04/12/2026). Problema da conta
  (`problema_da_conta`: não está pronta, ou um erro da Meta que vale para a conta toda, em `CODIGOS_DA_CONTA`: token,
  bloqueio, número, pagamento, limite de envio): os avisos daquela marca esperam com a mesma hora marcada e tentam na
  rodada seguinte; os das outras saem. Sem conexão com a Meta, um aviso de cada marca tenta por rodada, e o que tentou
  volta depois de 30 min. Erro inesperado num aviso: a marca dele para nesta rodada e ele tenta de novo depois de 30 min.
  Com 3 seguidos na mesma marca, sem nenhum aviso dela ter saído, o Admin Master e os administradores dela recebem o
  "Erro repetido" (`alertas.da_marca`; a rodada em que nenhum aviso tentou sair não conta), até um sair. Se ela passa 3
  dias sem nenhum tentar, o problema some da lista sem o "Resolvido". Cada aviso tratado é gravado na hora: o erro no
  seguinte não desfaz o que já saiu.
  Registro: `Mensagem` com `modo="oficial"`, `status="enviada"`, `id_externo` = wamid (a situação entregue/lida/falhou
  chega pelo webhook), `conexao="oficial:<phone_number_id>"` (Oportunidades mostra "WhatsApp oficial (API da Meta)") e o
  texto preenchido com os botões.
- **Arte** (`whatsapp_oficial.arte_do_envio`): com o modelo com a arte aprovado e a arte do aviso cabendo
  (`renovacao.arte_do_toque`: AR MS, um certificado), o sistema pede ao WhatsApp Leads um comando
  `desenhar_arte` (`comandos_whatsapp`, coluna nova `tarefa_id`; até `ARTES_POR_RODADA` de cada marca por rodada). O WhatsApp Leads
  desenha (`ponte_nuvem._arte_pedida`) e devolve em `POST /api/ponte/arte-pedido/{id}` (senha da ponte; vira
  `artes_aviso` com `ponte_id=0`, que o e-mail do mesmo aviso também usa). A rodada seguinte sobe a arte para a Meta
  (`subir_midia`, `POST /{phone_number_id}/media`) e manda o modelo com ela. Sem a arte em `ESPERA_DA_ARTE_MIN` (15 min)
  ou com erro (WhatsApp Leads parado, sem Chrome, versão antiga do WhatsApp Leads: "pedido desconhecido"), sai o modelo
  só de texto. Quem tem vários certificados recebe sempre o só de texto, com a lista.
- **Botões** (payload `renov:<ação>:<tarefa>`, `whatsapp_cloud.ler_webhook` → `botao`; `whatsapp_oficial.tratar_botao`,
  chamado pelo webhook antes do SAIR): confere se a tarefa é da AR do número e do mesmo telefone (senão segue como
  resposta comum, e o texto "Parar avisos" vale como SAIR só na AR do número). **Quero renovar**: oportunidade quente
  "QUER RENOVAR" (`config.CLASSES_QUENTES`), lead Interessado,
  aviso para a equipe toda. **Já renovei**: com um certificado ativo e ele é do aviso tocado
  (`renovacao.certificados_do_aviso`), ele vira Renovado e os avisos param, sem trabalho para a equipe; com vários, ou
  com o do aviso já encerrado e outro ativo, oportunidade morna "JÁ RENOVOU" para conferir qual (revisão de 04/12/2026:
  antes o outro certificado que sobrava virava Renovado sem ninguém conferir). **Parar avisos** (desde 26/11/2026):
  SAIR só daquela renovação, SEM opt-out (`renovacao.sair_dos_avisos` com a tarefa do botão): os certificados do aviso
  (`certificados_do_aviso`) ficam "Avisos cancelados" e os avisos da onda param; os certificados que vencerem depois
  continuam recebendo aviso, e as outras mensagens também. Os três param os próximos avisos daquela renovação.
- **Calendário do "Quero renovar"** (23/11/2026, pedido de `<responsável>`: "dar a opção de um calendário e ele informar a data e
  horário que ele quer"). O modelo aprovado não muda: o toque abre a janela de 24 h e o sistema responde com um
  formulário do WhatsApp (Flow). Escolhas de `<responsável>`: próximos 15 dias, a agenda de uma pessoa fixa (um administrador da AR MS) e a
  confirmação "Combinado! Nossa equipe vai falar com você na quarta, 25/11, às 10:00 para fazer a sua renovação." Liga na
  tela Renovação, quadro 4 (`renov_agenda` e `renov_agenda_usuario_id`, por marca em `banco.CHAVES_DA_AR`; sem pessoa,
  quem cuida do cliente). Ao ligar, ou no 1º teste, `whatsapp_oficial.garantir_flow_agenda` cria o formulário, sobe o
  JSON (`flow_agenda()`, versão 7.3: a 5.0 a Meta já recusa) e publica (`contas_whatsapp_oficial.flow_agenda_id`;
  publicado não muda: mudança = formulário novo). O que a Meta recusar é apagado e o problema aparece. Conferido na Meta
  de verdade em 23/11/2026 com rascunhos apagados depois: `CalendarPicker` (mês inteiro na tela) + `Dropdown` dos
  horários + `Footer` complete, sem erros. Fluxo: `tratar_botao` ("renovar") → `pedir_agendamento` (tabela
  `agendamentos_oficiais`, um por cliente na janela, `token` = flow_token `agenda:...`) → o relógio
  (`rotinas._agenda_whatsapp_oficial` → `processar_agendamentos`, a cada minuto) manda o formulário
  (`whatsapp_cloud.enviar_flow`, mensagem livre na janela) com os dados do dia: `dados_do_calendario` (dias de
  `agenda_horarios.horarios_livres`: expediente da pessoa, feriados dela, reuniões já marcadas, 2 h de antecedência;
  dias sem horário em `datas_bloqueadas`; os horários do expediente na lista). A resposta volta no webhook (interactive
  `nfm_reply`, `ler_webhook` → `formulario` e texto "Escolheu 25/11/2026 às 10:00", tipo `formulario`) →
  `tratar_formulario`: o horário escolhido ou o livre mais perto no mesmo dia (`_mais_perto`; a confirmação avisa "O
  horário das 10:00 não estava livre ...") → `agenda_horarios.agendar` (reunião na Agenda da pessoa, lead em
  "Reunião", histórico) + aviso para a equipe; escolher de novo troca a reunião. A confirmação sai pelo relógio
  (`enviar_texto_por`). Sem horário livre: "Recebemos o seu pedido! Nossa equipe vai falar com você ..." e aviso para a
  equipe (situação `sem_vaga`). Janela de 24 h fechada antes de sair: `vencido`. Erro da Meta: até 3 tentativas. Erro
  inesperado num pedido: para só os da marca dele, nesta rodada, e conta como uma tentativa se a mensagem ainda não tinha
  saído. O que a Meta aceitou é gravado na hora, para o calendário e a confirmação não irem duas vezes. Os pedidos entram
  na rodada um de cada marca por vez, e 3 erros inesperados seguidos viram o "Erro repetido" dela, como na fila. A tela
  API Oficial mostra o calendário, a escolha e a confirmação. Teste: Configurações > WhatsApp > "Testar o calendário"
  (`/whatsapp/oficial/calendario/teste`; a Meta só entrega para quem escreveu ao número nas últimas 24 h, erro 131047),
  que confirma com "[TESTE]" e não marca reunião. Testes: `testes/test_agenda_renovacao.py` e, para o erro numa marca,
  `testes/test_marcas_prazos_e_filas.py`.
- **Testes**: `testes/test_whatsapp_oficial_renovacao.py` (Meta imitada), `testes/test_marcas_prazos_e_filas.py` (as
  campanhas, a vez e o problema da conta de cada marca) e, no WhatsApp Leads, `testes/teste_ponta_a_ponta.py` (pedido
  `desenhar_arte`).
- **Mensagem de teste da tela** (22/11/2026): escrito o nome de um modelo do aviso de vencimento (sem ligar para
  maiúsculas), vai preenchido com os dados de exemplo (`whatsapp_oficial.modelo_do_aviso_pelo_nome` →
  `enviar_teste_renovacao(nome=)`): antes ia sem os 3 campos e a Meta recusava (erro 132000; com maiúscula, 132001, "o
  nome não existe"). Recusas 132000/132001 explicadas na tela (`ERROS_DO_TESTE`). Texto simples: a Meta aceita e só
  depois avisa que não entregou fora das 24 h (131047, "Re-engagement message"): o aviso da tela lembra disso e o motivo
  aparece na tela API Oficial.
- **A chave é de cada marca** (22/11/2026): `renov_envio_oficial` está em `banco.CHAVES_DA_AR` (cada marca liga a dela
  na tela Renovação) e só vale para a marca com a API oficial pronta (`renovacao.envio_oficial_da_ar`, na criação da
  campanha). Ligar ou desligar muda só as campanhas em andamento da marca da tela (`aplicar_envio_oficial`; fora das
  marcas, as da MS): as das outras ficam como estão.
- **Uso decidido por `<responsável>` (22/11/2026):** o número oficial fica só para os avisos de renovação (nada de prospecção
  fria por ele, que é o que mais derruba uma conta oficial; as campanhas de parceiros e Empresas novas continuam no QR code).
- **Falta (etapa 3b)**: responder o cliente pelo sistema dentro da janela de 24 h (oferecido; `<responsável>` preferiu deixar o
  número só para os avisos). Até lá a equipe responde pelo
  próprio WhatsApp ou por telefone (o número oficial foi ligado direto na API: não abre em celular nenhum, e um número
  que já está na API não passa para a "coexistência" app + API da Meta).

## Tela API Oficial (no ar desde 21/11/2026)

Pedido de `<responsável>`: "preciso ver as respostas dos clientes em algum lugar ... separado das conversas ... como API
Oficial". Item **API Oficial** no menu (`rotas/oficial.py`, `templates/oficial.html`), separado da tela Conversas (que
é a dos números por QR code do WhatsApp Leads).

- **O que guarda** (tabela `mensagens_oficiais`, modelo `MensagemOficial`, na AR da conta): tudo o que o número oficial
  manda (os avisos da Renovação como o cliente viu, com o corpo do modelo preenchido, o rodapé e os botões, e
  "[com a arte do aviso]" quando foi com a arte; o aviso de exemplo; o teste de conexão) e tudo o que chega nele, de
  cliente ou não (texto, toque nos botões, mídia como "[image]"), com o nome do perfil do WhatsApp e o lead quando o
  telefone é de um lead da AR. `whatsapp_oficial.guardar_conversa` (no webhook e nos envios; a mesma mensagem da Meta
  não entra duas vezes, pelo `wamid`) e `atualizar_entrega` (enviada → entregue → lida, nunca volta; falhou guarda o
  motivo). Antes disso, mensagem de quem não era lead era descartada.
- **A tela**: lista das conversas (a mais recente primeiro, com as não lidas) e a conversa aberta, no visual da tela
  Conversas; busca por nome, empresa ou telefone; link para a ficha do lead (quem pode vê-lo); abrir a conversa marca
  as que chegaram como lidas. Com a aba à vista, confere a cada 20 s (`/oficial/marca`) e recarrega se algo mudou.
- **Dados da mensagem** (23/11/2026, pedido de `<responsável>` com o print do WhatsApp): a Meta manda a hora (`timestamp`) junto
  com cada situação; `ler_webhook` passa como `quando` e `atualizar_entrega(..., quando)` guarda `entregue_em` e
  `visualizada_em` em `mensagens_oficiais` (só a primeira; a Meta avisa fora de ordem: a leitura que chega antes da
  entrega vale para as duas). Clicando numa mensagem que saiu, o painel `templates/_dados_mensagem.html` (o mesmo da
  tela Conversas) mostra "Lida" e "Entregue" como no WhatsApp ("Hoje às 13:50", `util.quando_extenso`); a mensagem
  leva os dados em `data-dados` (`rotas/oficial._dados_da_mensagem`; as de antes, só com a situação, dizem "a hora não
  foi registrada"). Nas Conversas (QR code), as horas vêm das confirmações do WhatsApp guardadas no WhatsApp Leads
  (`whatsapp.registrar_recibo`, evento `ReceiptEv` do neonize: entregue = 1, lida = 4, ouvida = 6; colunas
  `entregue_em`/`visualizada_em`/`recibo_em` lá) e mandadas no `status` de `integracao.conversas_desde` (as das
  últimas 6 h e as com confirmação nos últimos 30 min); `rotas/api._guardar_conversas` guarda em `mensagens_whatsapp`
  (nunca apaga uma hora que já chegou) e a marca da conversa aberta inclui as confirmações. Testes:
  `testes/test_dados_da_mensagem.py` e, no WhatsApp Leads, o passo 17 do `teste_ponta_a_ponta.py`.
- **Quem vê**: permissão `oficial.ver` (equipe toda, como as Oportunidades), módulo `api_oficial` (por AR, só o Admin
  Master liga e desliga; ligado por padrão) e o item só aparece na AR que tem a API oficial configurada, com o número
  vermelho das mensagens novas (`web.tela`: `tem_api_oficial`, `oficial_nao_lidas`; some quando alguém abre a
  conversa). Cada AR só vê as do número dela.
- **Na tela WhatsApp** (23/11/2026, pedido de `<responsável>`: "a API não aparece aqui por quê? pois preciso compartilhar as
  conversas com a equipe"): quadro "Número oficial (API da Meta)" junto dos números do QR code
  (`templates/_numero_oficial.html`, `rotas/whatsapp._numeros_oficiais`), para quem tem `oficial.ver` ou
  `whatsapp.gerenciar_todos`: o número de cada AR que a pessoa enxerga (o Admin Master fora de uma AR vê o de todas),
  a situação do último teste e **quem vê as conversas** (`autorizacao.quem_tem(db, "oficial.ver", ar)`: a equipe
  ativa da AR com a permissão, com os módulos da AR; sem o Admin Master). Não tem "Compartilhar": é da empresa, e quem
  vê é quem tem a permissão (para tirar alguém, exceção NEGAR em Configurações > Exceções por pessoa). Botões "Abrir
  as conversas" (`/oficial`) e "Configurar" (`#oficial`, só dentro da AR). Teste: `testes/test_numero_oficial_na_tela.py`.
- **A imagem do aviso** (23/11/2026, pedido de `<responsável>`: "não consigo ver a imagem das mensagens para saber se saíram
  corretas"): a mensagem que foi com a arte guarda uma cópia da imagem que subiu para a Meta (tabela
  `imagens_oficiais`, modelo `ImagemOficial`; `guardar_conversa(..., imagem=)` em `enviar_toque` e no aviso de exemplo,
  que guarda a arte de exemplo). A de `artes_aviso` sai em 10 dias (`renovacao.DIAS_GUARDANDO_ARTE`); a cópia fica o
  prazo da conversa e sai junto (`apagar_conversas_antigas`). A tela mostra a imagem em cima do texto, 300 px (espaço
  reservado pelo formato 1080 x 1350 da arte, a conversa não pula ao carregar), e o clique abre inteira numa aba nova
  (`/oficial/imagem/<id da mensagem>`, `oficial.ver`, AR conferida pelo isolamento). A imagem é achada pelo número da
  mensagem E pelo `wamid` (`whatsapp_oficial.imagens_das_mensagens`): `imagens_oficiais` fica fora do backup (~200 KB
  por aviso), e depois de restaurar um backup um número de mensagem reaproveitado nunca mostra a imagem de outra.
  Aviso com a arte sem a imagem guardada: "A imagem deste aviso não está guardada aqui." Os avisos que saíram antes
  ganharam a imagem na publicação (`guardar_imagens_que_faltam`, no `criar_tabelas`; acha a arte pela mensagem do
  sistema com o mesmo `wamid` → tarefa → `artes_aviso`). Teste: `testes/test_imagem_api_oficial.py`.
- **As fotos dos contatos** (23/11/2026, pedido de `<responsável>`, "Sim, fazer"): `whatsapp_cloud.ler_webhook` passa o id da
  mídia das mensagens `image` e `sticker` (e a legenda da foto vira o texto; sem legenda, "[image]"/"[sticker]");
  `guardar_conversa(..., midia_id=)` guarda em `mensagens_oficiais.midia_id`. O relógio, a cada minuto
  (`rotinas._fotos_whatsapp_oficial` → `whatsapp_oficial.baixar_imagens_recebidas`, até 5 por rodada), baixa da Meta
  (`whatsapp_cloud.baixar_midia`: GET `/<id da mídia>` dá o endereço, que vale 5 minutos, e o arquivo vem desse
  endereço com o token; o id do webhook vale só 7 dias) e guarda em `imagens_oficiais` com o `wamid` da mensagem;
  `atualizado_em` muda e a tela aberta recarrega. O token só vai para servidores da Meta (`SERVIDORES_DA_MIDIA`:
  fbsbx.com, fbcdn.net, facebook.com, whatsapp.net; sem seguir redirecionamento); até 6 MB. Erro = uma tentativa
  (`midia_tentativas`, até `TENTATIVAS_DA_FOTO` = 5); grande demais ou que não é imagem para na hora. Conferido na
  Meta de verdade em 23/11/2026 (mídia de teste subida, baixada igual pelo id e apagada): servidor lookaside.fbsbx.com,
  200 com o arquivo, sem redirecionar, 401 sem o token. Na tela: a foto em cima da legenda (formato livre, até 300 x
  360 px), "Imagem: aparece aqui em instantes" enquanto não baixou e "a Meta não entregou" depois das tentativas ou
  dos 7 dias (`whatsapp_oficial.foto_perdida`); a lista mostra "📷", e o aviso na tela do computador também
  (`novidades`). Áudio, vídeo e documento continuam "(não aparece aqui)". Teste: `testes/test_fotos_api_oficial.py`.
- **Guarda**: o mesmo prazo da cópia das conversas (`guarda_conversas_meses`, 12 meses; `leads_servico.apagar_conversas_antigas`).
- Testes: `testes/test_tela_api_oficial.py`, `testes/test_imagem_api_oficial.py` e a conferência no
  `test_whatsapp_oficial_renovacao.py`.

## Passo a passo na Meta (o que a AR faz)

Revisto em 18/11/2026. No modelo novo de contas da Meta (set-out/2026) a "conta do WhatsApp Business" aparece também
como "conta de mensagens" (modelos, cobrança e webhooks) e os nomes dos botões mudam com o tempo.

1. **Portfólio**: business.facebook.com > Criar portfólio empresarial. Quem cria precisa de uma conta do Facebook sem
   restrição (Qualidade da conta) e com autenticação de dois fatores; ponha um segundo administrador. A verificação da
   empresa (Central de segurança) corre junto: sem ela, até 250 contatos por dia e 2 números no portfólio.
2. **App**: Meta for Developers (<https://developers.facebook.com/apps>) > Criar app > caso de uso "Conectar-se com
   clientes pelo WhatsApp" > o portfólio > Começar a usar a API > Criar uma conta do WhatsApp Business. Não precisa do
   número de teste. (O app antigo da MS, "MS API off", ID 1838539180819325, ficou no portfólio travado.)
3. **Número**: Configuração da API > Adicionar número de telefone (ou Gerenciador do WhatsApp > Números de telefone):
   nome de exibição, número que não esteja em nenhum WhatsApp, código por SMS ou ligação.
4. **Pagamento**: Gerenciador do WhatsApp > Faturamento: cartão da empresa (sem ele nenhum modelo sai, nem o teste).
5. **App ao vivo**: Configurações do app > Básico (ícone, Política de Privacidade
   <https://mscertificados.com.br/politica-de-privacidade/>, categoria) > Publicar. Em modo de desenvolvimento o
   webhook não recebe as mensagens de números reais.
6. **Token**: Configurações do negócio > Usuários > Usuários do sistema > adicionar (Admin) > atribuir o app e a conta
   de mensagens do número (controle total; Contas > Contas de mensagens) > Gerar token: o app, validade "Nunca", permissões `whatsapp_business_messaging`,
   `whatsapp_business_management` e `business_management`.
7. **No sistema**: Configurações > WhatsApp > API oficial da Meta: Identificação do número de telefone, token e chave
   secreta do app (Meta for Developers > app > Configurações do app > Básico); o ID da conta é opcional > **Salvar e
   testar** (liga o app à conta).
8. **Ativar o número** (número novo): senha de 6 números no quadro "Ativar o número na Meta".
9. **Webhook**: Meta for Developers > app > WhatsApp > Configuração: URL de retorno e token de verificação mostrados na
   tela do sistema; assinar o campo `messages`.
10. **Enviar teste**: mande antes um "oi" do seu celular para o número oficial; o teste vai como texto simples.
11. Etapa 2: **Enviar os modelos para a Meta aprovar**; aprovado, **Enviar um aviso de exemplo** e ligar o envio pela
    API na tela Renovação (quadro 4).
