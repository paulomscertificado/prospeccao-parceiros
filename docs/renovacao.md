# Renovação (avisos de vencimento do certificado)

Pedido de `<responsável>` em 12/11/2026: "um espaço para renovação, com as mesmas funcionalidades das Empresas novas, só que a
base vem da planilha". Código em `app/renovacao.py` (regras), `app/rotas/renovacao.py` + `app/templates/renovacao.html`
(tela `/renovacao`, menu "Renovação"). Testes em `testes/test_renovacao.py`. Manual: LEIAME, seção "Renovação".

## Fluxo

1. **Importar** (`ler_planilha` → `importar`): o "Relatório de renovação" da certificadora (.xlsx ou CSV, todas as
   abas; o cabeçalho é achado nas 15 primeiras linhas pela coluna Vencimento). Colunas reconhecidas por nome, sem
   acento (`_campo`): Vencimento, Protocolo, Certificado, Razão Social (o relatório sai com o acento estragado, e o
   caractere estragado é ignorado), CNPJ, Cliente, CPF, Email, Telefone, Parceiro. **Email e Telefone vêm duas
   vezes**: os de antes da coluna Cliente são da empresa, os de depois, da pessoa. **Data Nascimento nunca é lida**
   (LGPD: não precisa). Cada linha vira um `Certificado` com `origem="planilha"` (chave = `protocolo`; sem protocolo,
   documento + tipo + vencimento). Importar de novo atualiza os campos e não mexe na situação. Número na célula do
   Excel perde o zero da frente: `_documento` devolve (CPF com 11, CNPJ com 14).
   **Ponto e Unidade** (26/11/2026): as colunas Ponto e Unidade do relatório vão para `Certificado.ponto`/`unidade`.
   Na planilha da MS de 26/11, 173 dos 746 certificados eram do ponto GILBERTO CONTABIL, cujos clientes não devem
   receber os avisos (pedido de `<responsável>`). No quadro 4, **Pontos de atendimento que não recebem avisos**
   (`renov_pontos_fora`, por marca, `normalizar_pontos`). Vale o nome do ponto ou o da unidade, sem diferença de
   acento e maiúscula (`no_ponto_fora`). Esses certificados ficam na lista ("Ponto fora dos avisos", em
   `situacao_na_tela`), mas `a_avisar` os tira de tudo que monta campanha ("Montar campanha", "todos da planilha" e a
   campanha automática). `contatos_para_campanha` conta os que ficaram de fora ("de ponto de atendimento fora dos
   avisos"). Certificado importado antes disso fica sem ponto até a planilha ser importada de novo. Testes:
   `testes/test_renovacao_pontos.py`.
2. **Contato** (`dados_do_registro`): WhatsApp = primeiro celular (11 dígitos com o 9) entre o telefone da pessoa e o
   da empresa; e-mail = o da pessoa, senão o da empresa. Só da planilha (pedido de `<responsável>`): nada é buscado em outro
   lugar.
3. **Campanha** (`criar_campanha`, "Montar campanha agora" com 10/20/30/40/50/100 contatos, "Montar com todos da
   planilha" = `criar_campanha(ate=ATE_TODOS, desde=inicio_da_ultima_planilha(db))`: os ativos fora de campanha da
   ÚLTIMA planilha importada da marca (`importar` grava `renov_ultima_importacao_em`, por marca; `a_avisar(desde=)`
   filtra `importado_em`), de qualquer mês; a tela mostra o período (1º e último vencimento) e conta na marca em que a
   campanha vai ser montada (`ar_de_quem_monta`); pedido de `<responsável>` em 26/11/2026, ou `rodada_diaria`):
   certificados `Ativo`, sem campanha, sem `fora_motivo`, vencendo de amanhã até 30 dias (`a_avisar`), **agrupados por
   contato** (`agrupar`: chave = WhatsApp, senão e-mail). Na planilha de 12/11/2026 um número aparece em 57
   certificados: um aviso por certificado seria spam. Fica de fora (`motivo_de_fora`, as mesmas regras de
   `cadencias.aplicar`) só quem pediu SAIR ou foi anonimizado (grava `fora_motivo`). Desde 26/11/2026 (pedido de `<responsável>`:
   "se eu mandei 746, é para você criar campanha para os 746 certificados, tanto de CPF quanto de CNPJ") o cliente
   atendido por alguém da equipe, que já respondeu, marcado como Perdido ou que já recebe os avisos de outro
   certificado (ex.: na piloto) também recebe os avisos dos certificados novos: na planilha de jan-mar/2027 da MS eram
   30 contatos (57 certificados), todos com outro certificado na piloto. `cadencias.aplicar` não pula esses leads na
   campanha de renovação, e na hora do envio vale `sdr.recebe_automatico(lead, tarefa)` (aviso de renovação: só SAIR
   para; os outros toques: `automacao_ativa`) nas filas do WhatsApp, da API oficial e do e-mail, no Disparar e na Minha
   fila. Quem responde, é assumido ou é encerrado tem os avisos pendentes cancelados na hora
   (`leads_servico.cancelar_tarefas_de_prospeccao`). A tela (quadro 3, opção A) mostra certificados, contatos e quem
   fica de fora. Teste: `test_todos_da_planilha_leva_todos_os_certificados_menos_quem_pediu_sair`. O trabalho
   em etapas (`campanhas.etapa_gerar`, fase `"renovacao"` → `etapa_preparar`) cria ou reaproveita o lead do contato
   (origem `"Renovação (planilha)"`; lead que já existe com o mesmo WhatsApp é reaproveitado, para as respostas não
   embaralharem), prende os certificados (`campanha_id`, `lead_id`) e calcula datas e textos.
   **Cada AR só com o que é dela** (18/11/2026, `testes/test_renovacao_ar.py`): a campanha fica na AR de quem monta
   (`ar_de_quem_monta`: a da tela, inclusive a do Admin Master dentro de uma AR; na `rodada_diaria`, a do dono da
   Renovação), e `a_avisar`/`contatos_para_campanha`/`lead_do_contato` só pegam certificados e leads dessa AR (a rodada
   diária roda sem tela e enxergava todas: a campanha automática da MS levaria os clientes da planilha do Grupo Certy;
   o cliente do Grupo Certy com o mesmo celular de um lead da MS ganha um lead próprio). O lead e os avisos criados em
   segundo plano ficam na AR da campanha (`isolamento.no_trabalho_da_ar`). O número gravado na campanha só é o da
   configuração (`renov_conexao`) se quem monta puder disparar por ele e ele for da marca da campanha; senão fica no
   automático. Os avisos falam em nome da marca da campanha e só saem por um número e uma conta dela, também quando quem
   assina é o Admin Master (`docs/white-label.md`, "O que é de uma marca sai por ela").
4. **Avisos** (`datas_dos_avisos`): 30, 15, 5 e 1 dia antes do vencimento do PRIMEIRO certificado do contato. Fim de
   semana vem para a sexta antes. Quem entra tarde começa pelo aviso da **etapa dos dias que faltam** (pedido de
   `<responsável>` em 19/11/2026: "se o certificado vence dia 20/11, não envie a primeira mensagem, mas a de acordo com os dias
   que faltam"), hoje (ou no próximo dia útil), e recebe só os seguintes que cabem com pelo menos 2 dias entre eles
   (`INTERVALO_MINIMO_DIAS`). A etapa (`etapa_do_dia`) é a mais adiantada entre o último aviso cujo dia já chegou (como
   para quem está desde o começo) e a dos dias que faltam (12, 6, 3 e 1: faltam 7 a 12 = 1º aviso, 4 a 6 = lembrete, 2
   ou 3 = "Faltam poucos dias", 1 ou vence hoje = "Último aviso"); quem recebe cada aviso no dia certo fica sempre com
   o próprio aviso. Começando por outro aviso, o primeiro contato se apresenta como o 1º aviso: a frase que diz quem
   escreve ("Aqui é {vendedor}, da {minha_empresa}.", tirada do 1º aviso por `_frase_de_apresentacao` e posta depois
   da saudação por `_com_apresentacao`), com a marca da campanha e o artigo dela ("do Grupo Certy"), no WhatsApp e no
   e-mail, e no WhatsApp a frase do SAIR (`linha_do_sair`); é o `primeiro=` de `textos_do_contato`. As datas vão prontas
   para `cadencias.aplicar` (`datas_por_lead`); o "dia" dos passos da cadência só ordena. Cada tarefa guarda em
   `certificado_id` o certificado que define as datas (`depois_de_montar`).
   **Teto por dia** (`agenda`, `datas_da_campanha`): com a planilha de 12/11/2026, 100 contatos teriam o 1º aviso no
   mesmo dia e o número só faz `limite_frios_whatsapp` (20) contatos frios por dia (o excesso atrasaria mais de 2 dias
   e ficaria esperando clique). A agenda põe no máximo `teto_por_dia` WhatsApps de renovação por dia, contando os já
   marcados nas outras campanhas de renovação da mesma marca (`carga_marcada(ar=)`: na montagem, na aprovação e na
   remarcação dos feriados, que rodam sem tela e enxergavam as campanhas de todas as marcas; revisão de 04/12/2026,
   `test_teto_de_whatsapps_por_dia_conta_so_os_avisos_da_marca`): 1ª passada, o primeiro aviso de cada contato (o da
   etapa dele, e o da etapa do dia em que coube) no primeiro dia com vaga (quem vence antes escolhe antes); 2ª passada,
   os seguintes nas vagas que sobram, no dia certo ou alguns dias antes (sem vaga, aquele não vai). Sem vaga nenhuma
   até o vencimento, o primeiro aviso vai no dia menos cheio.
   **Na hora do envio** (`ajustar_a_etapa`, chamado pelas filas de WhatsApp e de e-mail, Minha fila, Disparar, Agenda e
   API oficial): aviso que atrasou (número desconectado, fila parada, e-mail esperando a conta) e cuja etapa já passou
   sai com o texto, o assunto e o tipo (`angulo`, `acao`, `passo_id`) do aviso de agora; os avisos do mesmo canal que
   ele substitui são cancelados ("o aviso anterior atrasou e saiu já com o texto desta etapa"), e o seguinte também, se
   ficaria a menos de 2 dias. Se o aviso desta etapa (ou um depois dela) já saiu por aquele canal, o atrasado é
   cancelado e não sai. O primeiro aviso do contato na campanha por um canal se apresenta (quem escreve; no WhatsApp,
   o SAIR); o WhatsApp que não é o 1º aviso e chega sem o SAIR, sem nenhum WhatsApp antes (ex.: o 1º foi cancelado
   num feriado), também. Campanha aprovada depois (`reajustar_na_aprovacao`): os avisos de etapas que passaram são
   cancelados ("a etapa deste aviso já passou") e o primeiro que fica se apresenta.
   **Todas as marcas:** os dias dos avisos, os textos e os "Outros feriados" da Renovação são os da marca da campanha, e
   a marca do texto também (`textos_do_contato(ar=)`); os feriados do estado e da cidade são os do dono da campanha
   (`feriados.da_pessoa`, com as listas da AR dele). `ajustar_a_etapa` liga sozinha a configuração da marca da campanha
   (`banco.config_da_ar`), seja qual for a da sessão. Assim a etapa e o texto saem iguais seja quem for que dispare: a
   fila (sem tela), a pessoa da AR ou o Admin Master de fora (a cadência é buscada pelo id, sem o filtro da AR). Testes:
   `testes/test_renovacao_ar.py::test_etapa_e_apresentacao_valem_igual_para_todas_as_marcas` e
   `testes/test_marcas_prazos_e_filas.py` (o "Enviar" da Agenda).
   Começa em `primeiro_dia` (hoje, se o horário de envio de hoje não acabou). Quem só tem e-mail não ocupa vaga.
5. **Textos** (`textos_do_contato`, editáveis na tela, `renov_mensagens`): `{vencimentos}` vira a frase do certificado
   ("O certificado digital e-CNPJ A1 em nome de X vence no dia dd/mm/aaaa." / "O seu certificado..." no e-CPF do
   próprio), a lista (até 5) ou um resumo (mais de 5). Também `{responsavel}`, `{data}`, `{vendedor}` e
   `{minha_empresa}` ("da {minha_empresa}" sai "do Grupo Certy" na marca que pede "do": `marca.aplicar`). Sem preço
   (regra `sdr.texto_sem_spam` ao editar).
6. **Envio**: `renovacao` está em `campanhas.TIPOS_QUE_SAEM_SOZINHOS` e `TIPOS_WHATSAPP_PRIMEIRO` (igual às Empresas
   novas: WhatsApp sozinho depois da aprovação, e-mail ~2 h depois). Na fila do WhatsApp, no mesmo dia, a renovação vem
   antes (`order_by` com `case`): ela e as Empresas novas dividem o limite de contatos frios do número, e nos dias
   cheios de renovação as Empresas novas esperam. Contato sem celular: só e-mail (não fica WhatsApp esperando número).
7. **Aprovação atrasada** (`reajustar_na_aprovacao`): as datas são contadas de novo do vencimento, com o mesmo teto
   por dia; o que não cabe é cancelado (as outras campanhas empurram tudo para frente).
8. **Parar** (`encerrar_toques`, chamado pelas filas e pela rotina de hora em hora): aviso de certificado que venceu
   ou foi marcado Renovado / Não renovará / Avisos cancelados é cancelado. `mudar_situacao` (botões da tela):
   Renovado/Não renovará/"Cancelar avisos" (status `Avisos cancelados`, em `ENCERRADOS`, aba "Avisos cancelados";
   pedido de `<responsável>` em 13/11/2026) cancela os avisos pendentes do contato (se ele tiver outro certificado ativo na mesma campanha, os avisos passam a
   seguir esse outro); Reabrir: se nenhum aviso em andamento do contato o inclui (`certificados_do_aviso`), ele volta a
   guiar os avisos da onda dele (os guiados por um certificado que vence até `janela` dias depois dele); sem nenhum, ou
   com a campanha acabada, volta para a fila (revisão de 04/12/2026: antes, com outros avisos do contato na campanha,
   ficava preso a ela sem aviso nenhum; `test_reabrir_devolve_os_avisos_ao_certificado`). Certificado vencido (status `Vencido` ou `Ativo` com a data
   passada; aba Vencidos) também mostra Renovado e Não vai renovar (sem Cancelar avisos: vencido não recebe aviso;
   pedido de `<responsável>` em 17/11/2026, `test_certificado_vencido_tambem_pode_ser_marcado_renovado`). Cancelar a campanha devolve à fila quem não
   recebeu nenhum aviso (`liberar_da_campanha`); excluir marca `fora_motivo` em quem já recebeu (`antes_de_excluir`).
   **Pesquisa na lista** (pedido de `<responsável>` em 16/11/2026): `GET /renovacao?q=` filtra os certificados já carregados para
   a tela (nenhuma consulta a mais no banco), em todas as abas (`rotas/renovacao._na_busca`): só números (3 ou mais,
   com ou sem pontos/traços) procuram no CNPJ/CPF, WhatsApp, telefone e protocolo; com letras, cada palavra (sem
   acento e sem maiúscula) em cliente, responsável, e-mail, certificado, parceiro, protocolo ou CNPJ. Os botões da linha
   mandam `q` junto e voltam para a mesma pesquisa (`_endereco_da_lista`). Teste:
   `test_campo_de_pesquisa_acha_o_certificado_em_todas_as_abas`.
9. **Arte do aviso** (pedido de `<responsável>` em 12/11/2026: "pegue o HTML e vá atualizando para cada cliente"): a arte
   é a do site, `https://mscertificados.com.br/interno/aviso-vencimento` (canvas 1080 x 1350). Com `renov_arte` = 1
   (padrão), `arte_do_toque` monta os dados do toque (`tarefa`, `modelo` cnpj/cpf, `tipo` A1/A3, `nome`, `doc`, `data`)
   só para contato com UM certificado ativo na campanha (com vários, a lista vai no texto). A escolha, a página e os dias
   são os da marca do aviso, seja qual for a configuração em uso (`email_com_arte`, igual). `sdr.enviar_whatsapp_conectado`
   manda em `whatsapp_leads.enviar(arte=...)` → `PonteWhatsApp.arte` (JSON) → a troca da ponte leva `envio["arte"]`. O
   WhatsApp Leads (`app/arte_aviso.py` lá, no servidor) baixa a página do site (de novo a cada 6 h; última cópia boa
   se o site cair), injeta os dados, escreve "FALTAM N DIAS" ao lado de "AVISO DE VENCIMENTO" e exporta o próprio
   canvas pelo Google Chrome sem janela (`--dump-dom`; o Edge não serve). A imagem sai com o texto de legenda, PARA
   TODOS (também contato frio: risco aceito por `<responsável>`; nas outras campanhas a imagem continua só para quem já
   conversou). Uma cópia volta em `POST /api/ponte/arte/<id da ponte>` (senha da ponte) → `ArteAviso` (guardada
   `DIAS_GUARDANDO_ARTE` dias, `limpar_artes` na rotina de hora em hora; fora do backup) e vai no e-mail do mesmo
   aviso, dentro do HTML (`email_com_arte`, `cid:arte-aviso`, multipart/related em `email_smtp.enviar(imagens=)`).
   Sem Chrome ou com erro, sai só o texto; a tela avisa quando nenhuma arte voltou em 7 dias (`situacao_das_artes`).
   **Arte de cada marca** (pedido de `<responsável>` em 23/11/2026: "coloque um campo editável"): campo **Endereço da arte do
   aviso** no quadro 4 (`#arte-url`), um por AR (`renov_arte_url` em `banco.CHAVES_DA_AR`, gravado por
   `banco.gravar_config_da_ar` na AR da tela, `_ar_da_renovacao`). Só o Admin Master troca (quem abre a página, com os
   dados do cliente, é o servidor); os outros veem o endereço. `url_da_arte(db, ar)` lê só o valor próprio da AR
   (`banco.config_propria_da_ar`, nunca o da plataforma); sem ele, a AR MS usa `URL_DA_ARTE` e as outras mandam só o
   texto. Ao salvar, `conferir_endereco_da_arte` (devolve o endereço a gravar e o problema) confere: https de um site
   da internet (`endereco_publico`: pelo nome, nunca IP, localhost ou rede interna), a página abre (`_pagina_da_arte`,
   segue até 3 desvios, todos públicos) e tem o desenho (`MARCAS_DA_ARTE`: `id="cv"` e `function update`, uma cópia
   da ferramenta do site da MS); o endereço da MS numa outra AR é recusado. Página sem o desenho que traz a ferramenta
   numa moldura (`_ferramenta_na_moldura`): `<iframe src>` ou, no Wix, o "HTML incorporado"
   (`www-<site>.filesusr.com/html/...`, achado nos dados da página, módulo `thunderbolt-features` em
   `siteassets.parastorage.com`): grava o endereço da ferramenta (o site do Grupo Certy é Wix, 23/11/2026; se eles
   mudarem o HTML incorporado, o endereço pode mudar: colar a página de novo).
   **Dono e número de cada AR** (23/11/2026): salvar o quadro 4 dentro do Grupo Certy apagou o dono (um administrador da AR MS) e o
   número dos disparos da MS, porque a tela dentro de uma AR só lista as pessoas e os números dela e os dois eram da
   plataforma. `renov_dono_id` e `renov_conexao` entraram em `banco.CHAVES_DA_AR`; as rotas da Renovação trabalham na
   AR da tela (`_na_ar_da_renovacao`: o Admin Master fora das ARs mexe nos da AR MS) e a `rodada_diaria` lê os da AR
   MS. **Desde 24/11/2026 (pedido de `<responsável>`: "só separe a parte de renovação, que cada uma tem a sua base de dados
   interna") todo o resto também é de cada marca**: `renov_ativo`, `renov_hora`, `renov_maximo_dia`, `renov_canais`,
   `renov_arte`, `renov_email_html`, `renov_dias`, `renov_hora_inicio`, `renov_hora_fim`, `renov_feriados`,
   `renov_ativo_desde`, `renov_mensagens`, `renov_ultima_rodada`, `renov_ultimo_resultado` e `renov_ultima_importacao`
   em `banco.CHAVES_DA_AR` (sem valor próprio, a marca usa o da plataforma). As filas de e-mail e de WhatsApp tiram da
   rodada só os avisos das marcas fora do horário (`renovacao.ars_fora_do_horario` + `das_marcas`); a fila oficial já
   lia por tarefa; `remarcar_feriados` roda marca por marca; Disparar, Minha fila e o planejamento da campanha usam a
   marca dela (`banco.config_da_ar`); importar e os textos gravam na marca da tela. O quadro 4 muda só as campanhas em
   andamento da marca da tela (fora das marcas, as da MS): ligar ou desligar a API oficial e o e-mail em HTML e mudar os
   feriados (`aplicar_envio_oficial`, `aplicar_email_html` e `remarcar_feriados`, com `ar`). A campanha automática do dia
   continua só da AR MS (`rodada_diaria`). A tela das outras marcas diz que tudo ali é delas (para o Admin Master, a da
   MS também), e cada formulário leva a marca em que ela foi aberta: se mudou, nada é feito
   (`web.aberta_em_outra_marca`). Testes: `testes/test_renovacao_por_marca.py` e, para o quadro 4 e a tela que ficou
   aberta, `testes/test_marcas_prazos_e_filas.py`. **Quem assina é uma pessoa da marca** (23/12/2026): o quadro 4 só lista e só
   grava gente dela (`conexoes.equipe_da_marca`), e `renovacao.dono` trata quem é de outra marca como ninguém escolhido.
   Sem ninguém no quadro 4, assina quem monta; o Admin Master dentro da marca escolhe a pessoa no quadro 3
   (`campanhas.dono_escolhido`; `docs/white-label.md`, "A campanha já nasce no nome de uma pessoa da marca"). Testes:
   `testes/test_marcas_admin_master.py`. **Montagem e aprovação com a marca da campanha** (26/11/2026, o Grupo Certy
   escolheu avisos 25, 15, 5 e 1 dia antes, e a plataforma tem os 12, 6, 3 e 1 do piloto da MS): a montagem roda em
   segundo plano, sem a marca da tela, e lia a plataforma. Os textos dos avisos (`etapa_preparar`) e o horário e os
   feriados da 2ª onda (`montar_ondas`, em `campanhas._montar`) agora vêm da marca da campanha (`usar_config_da_ar`
   com `camp.tenant_id`). A aprovação dias depois (`reajustar_na_aprovacao`, em `campanhas.aprovar` com
   `config_da_ar`) conta as datas com os dias da marca, mesmo aprovada pelo Admin Master fora das marcas.
   Testes: `testes/test_renovacao_montagem_da_marca.py`. **Área de montar** (26/11/2026, pedido de `<responsável>`: "ajuste
   melhor essa área de criar as campanhas de renovação"; o Grupo Certy tinha ligado a campanha automática às 08:45, e
   ela não roda lá): `renovacao.automatica_na_ar(db, ar)` diz se a `rodada_diaria` roda para a marca (hoje só a AR
   principal, `marca.ar_padrao`). Nas outras, o quadro 4 não mostra o liga/desliga, o horário, o "Começar em" nem o
   máximo, e salvar grava `renov_ativo` = 0 sem mexer em `renov_hora`/`renov_ativo_desde`/`renov_maximo_dia`.
   **Quadro 4 em blocos** (26/11/2026, pedido de `<responsável>`: "melhore essa área de configuração pois está muito confuso"):
   título "4. Como os avisos saem", resumo **Como está hoje** (dias, horário, canais, quem assina, campanha do dia, só
   com o que está salvo) e os blocos `#quando` (dias, horário, outros feriados), `#por-onde` (canais, quem assina, API
   oficial, número QR: com o oficial ligado, "de reserva"), `#junto` (arte, e-mail com a marca, endereço da arte num
   `<details>` para o master), `#quero-renovar` (calendário; só para quem escolhe o número), `#quem-nao-recebe`
   (pontos de atendimento) e `#automatica` (campanha do dia, ou o aviso de que ela ainda não roda na marca). Os nomes
   dos campos do formulário não mudaram (`/renovacao/configurar`). O quadro
   3 separa **A. Todos da última planilha** (`ATE_TODOS` + `inicio_da_ultima_planilha`) e **B. Só quem vence nos
   próximos N dias**, cada um com o seu botão e a sua contagem, na marca em que a campanha vai ser montada
   (`ar_de_quem_monta`: o Admin Master fora das marcas via os prontos de todas). Sem ninguém em B, a tela diz quando
   entra o próximo (`proximo_entra` = vencimento − dias do 1º aviso). Testes: `testes/test_renovacao_tela_montar.py`.
   O teste do quadro 1 sai com a marca da
   AR da tela (`textos_do_contato(ar=)`: o Admin Master dentro do Grupo Certy recebia "da MS"). Testes:
   `testes/test_renovacao_dono_por_ar.py`. `arte_do_toque` e o teste (`enviar_teste(ar=)`, o cliente fictício usa a AR
   da tela) mandam `"url"` junto; o WhatsApp Leads confere de novo (`arte_aviso.endereco_da_arte`) e guarda uma cópia
   por página. Sem a arte na tela, o "Arte do aviso junto" vai escondido no formulário: salvar o quadro 4 numa marca sem
   arte guarda a escolha que já valia (`renov_arte` é de cada marca). Testes: `testes/test_arte_por_marca.py`.
10. **Área de teste** (`POST /renovacao/testar`, `enviar_teste`; pedido de `<responsável>` em 12/11/2026, "igual à da IA SDR",
    com a opção de mandar a arte): manda os avisos (o 1º, um deles ou os 4) para o WhatsApp ou o e-mail de quem testa,
    com "[TESTE · cliente · aviso]" no começo, pelo número/conta de quem assina as campanhas (`dono`, senão quem
    testa); o número automático é sempre um da marca da tela (`ar`). O contato vem de `contato_do_teste`: o cliente
    escolhido (com os outros certificados do mesmo contato que entrariam na mesma campanha: com mais de um, vai a lista
    e sem a arte, como no envio de verdade) ou o cliente fictício (`EXEMPLO_TESTE`, vence em 30 dias). Com "Mandar a
    arte junto", o WhatsApp vai pela ponte com
    `arte = {"teste": id do certificado, ...}` (sem `tarefa`), `manual=True`. O teste de e-mail leva a arte que voltou do
    teste de WhatsApp do mesmo cliente na última hora (`arte_do_teste_no_email`). Não mexe em campanha nem certificado.
11. **Número do WhatsApp** (pedido de `<responsável>` em 12/11/2026, depois que o teste dela saiu pelo "principal" em MODO
    TESTE, que só simula): `renov_conexao` (tela, só com `campanhas.escolher_numero`) é gravado em cada campanha nova
    (`Campanha.conexao_id`, troca na página da campanha). Vazio = `numero_automatico`: o número de quem assina ou um
    compartilhado, preferindo SEMPRE um conectado por QR a um em modo teste. No teste, o número escolhido no quadro
    (`conexao_teste`) vale como foi escolhido e a tela avisa quando ele está em modo teste (`numero_em_modo_teste`).
    `numeros_para_escolher` lista todos com conectado/modo teste. A área de teste é o 1º quadro da tela.
12. **Dias, horário e início configuráveis** (piloto de `<responsável>` de 13/11/2026 a 01/01/2027): `renov_dias` (4 dias,
    `dias_aviso`, padrão 30,15,5,1; piloto 12,6,3,1) — `janela` = o 1º dia (quem entra na campanha), `nomes_dos_avisos`
    nas telas; `renov_hora_inicio` (`hora_inicio`, ex.: 10:00) vai como `hora_minima` para `cadencias.aplicar` →
    `dia_e_hora_futuros`/`hora_natural`/`depois_de(minimo=)` e na aprovação (`campanhas._hora_minima`,
    `_sem_horario_no_passado(minimo)`); `renov_ativo_desde` faz a `rodada_diaria` esperar a data. `criar_campanha(ate=,
    nome=)` monta com todos até uma data (o piloto, até 31/12) e divide o contato em **ondas** (`ondas`: certificados a
    mais de `janela` dias do primeiro da onda): a 1ª onda vai pelo `cadencias.aplicar` normal; as seguintes, em
    `montar_ondas` (aplicar com `permitir_em_andamento`), cada aviso com o `certificado_id` da onda (arte e "Renovado"
    por onda: `arte_do_toque` e `mudar_situacao` olham só a onda do aviso). Os textos terminam com "Se você já renovou,
    pode desconsiderar esta mensagem."
13. **Onde aparece** (pedido de `<responsável>` em 13/11/2026: "preciso dela como renovação"): a campanha de renovação é uma
    `Campanha` com `tipo="renovacao"`, aberta na página comum `/campanhas/<id>`, mas a página marca o menu Renovação, mostra
    "Campanha de Renovação" no topo (sem cidade/tom da IA SDR) e o "Voltar" leva à tela Renovação
    (`rotas/sdr.AREAS_DAS_CAMPANHAS`; Empresas novas: igual, para a tela delas). A lista da IA SDR (`/campanhas`) não
    mostra campanhas de renovação: elas ficam no quadro "Campanhas de renovação" da tela Renovação.
14. **Só em dia comercial** (pedido de `<responsável>` em 13/11/2026: "segunda a sexta das 10:00 - 18:00"):
    `fora_do_horario(db, momento, margem_minutos)` devolve o motivo no sábado/domingo, antes de `hora_inicio`
    (`renov_hora_inicio`) ou a partir de `hora_fim` (`renov_hora_fim`, padrão 18:00) menos a margem. As filas
    (`campanhas.processar_fila` e `processar_fila_whatsapp`, este com `MARGEM_WHATSAPP_MINUTOS`=10, porque o WhatsApp
    ainda passa pela fila do WhatsApp Leads) tiram as campanhas `tipo="renovacao"` da consulta fora do horário (as
    outras seguem); `disparar` e `_enviar_toque` (Minha fila) param com o motivo. As datas também: `hora_maxima`/`maximo`
    em `cadencias.aplicar`/`hora_natural`/`dia_e_hora_futuros`/`depois_de`, `campanhas._hora_maxima` e
    `primeiro_dia`; a Renovação sempre pula o fim de semana (`pular_fds=True`, mesmo com a opção geral desligada).
    Vence no sábado ou no domingo ("os de sábados e domingos avisar na sexta"): o último aviso fica na sexta
    (`_limites_para_a_sexta`: os avisos de antes ficam pelo menos `INTERVALO_MINIMO_DIAS` antes dela; ex.: vence no
    domingo com 12, 6, 3 e 1: o de 3 dias vai da quinta para a quarta). Nenhum aviso depois do vencimento.
    **Feriados** ("Sim, pular feriados", mesmo dia): `util.feriados_nacionais(ano)` (fixos + Carnaval, Sexta-feira Santa
    e Corpus Christi a partir de `util.pascoa`) + `renov_feriados` ("Outros feriados" da tela, `feriados_extras`:
    "DD/MM" todo ano, "DD/MM/AAAA" só nele) → `feriados_da_renovacao(db, anos)` / `dias_sem_envio(db)` (este ano e o
    próximo). Feriado conta como fim de semana em tudo: `fora_do_horario`, `datas_dos_avisos`/`agenda`/
    `_limites_para_a_sexta` (parâmetro `feriados`; vence num feriado ou a sexta é feriado: o último aviso vai para o
    dia útil antes), `cadencias.dia_e_hora_futuros`/`depois_de`/`aplicar(feriados=)` e `campanhas._feriados` (montagem
    e `_sem_horario_no_passado` na aprovação). Avisos já marcados num feriado (a piloto, montada antes; ou feriado novo
    salvo na tela): `remarcar_feriados(db, aplicar=True)` leva cada um ao dia útil mais perto (antes, se der) com 2 dias
    dos vizinhos, até o vencimento e com vaga no teto de WhatsApps; sem vaga de WhatsApp, só o e-mail; sem dia, cancela.
    O e-mail vai de novo para ~2 h depois do WhatsApp, no mesmo dia. A tela chama ao salvar um feriado novo.
    Desde 18/11/2026 valem também os feriados do estado e da cidade de quem é a campanha (`dias_sem_envio(db, pessoa)`,
    `app/feriados.py`, Configurações > Feriados): na montagem (`criar_campanha` → `datas_da_campanha(pessoa=)`), na
    aprovação (`reajustar_na_aprovacao`) e em `remarcar_feriados` (cada campanha com os feriados do dono dela).
    **E-mail no dia do WhatsApp** (pedido de `<responsável>` em 26/11/2026; antes, desde 13/11, só o e-mail que passaria do
    vencimento voltava): `emails_no_dia_do_whatsapp(db, camp)` (no fim da montagem e na aprovação, com o horário e os
    feriados da marca da campanha) põe o e-mail de cada aviso no dia do WhatsApp do mesmo aviso, umas 2 h depois dele
    ou, se isso passar do horário, logo depois dele (`cadencias.depois_de(..., mesmo_dia=True)`: 3 a 8 minutos depois,
    no máximo 5 minutos antes do fim do horário; a fila de e-mail espera o WhatsApp do aviso sair). Antes, o e-mail do
    WhatsApp do fim da tarde ia para o dia útil seguinte: na campanha 127 do Grupo Certy (avisos até as 17:30), o do
    último aviso caía no dia do vencimento. `reajustar_na_aprovacao` e `remarcar_feriados` usam a mesma regra. Teste:
    `test_email_do_aviso_sai_no_dia_do_whatsapp`. As Empresas novas continuam com o dia útil seguinte.
    **Aprovar na tela** (pedido de `<responsável>` em 13/11/2026): a tela Renovação mostra no topo a campanha
    `aguardando_aprovacao` com o botão (e a lista de campanhas também); o formulário manda `voltar=/renovacao` e
    `rotas/sdr.acao_campanha` volta para lá (só endereços de `AREAS_DAS_CAMPANHAS`). A página da campanha de renovação
    tem o botão na faixa "APROVAÇÃO NECESSÁRIA".
15. **Respostas**: o fluxo normal (cancela os próximos toques, Oportunidade). A IA SDR não responde
   (`empresas_novas.e_lead_de_venda` inclui a origem "Renovação"). No WhatsApp Leads o contato ganha a etiqueta da IA
   SDR (a Atendente IA de lá não responde). Cliente que diz que já renovou: descartar a oportunidade com o motivo
   **Já renovou** marca o certificado como Renovado (`rotas/sdr._ja_renovou` + `ativos_do_lead`; só com um certificado
   ativo no contato, senão avisa para marcar na tela; pedido de `<responsável>` em 16/11/2026).
   **Resposta para só os avisos daquele certificado** (26/11/2026): `leads_servico.cancelar_tarefas_de_prospeccao`
   cancela os avisos de renovação só das ondas (campanha + certificado guia) de que o cliente já recebeu algum aviso
   (`ondas_ja_avisadas`; o botão tocado informa a onda dele em `ondas=`); os de um certificado de que ele ainda não foi
   avisado continuam (`aviso_de_certificado_novo`; também nos rascunhos de `sdr._equipe_cuida`). `tudo=True` (opt-out
   de verdade, exclusão de dados) cancela todos.
   **SAIR só daquela renovação** (pedido de `<responsável>` em 26/11/2026, "SAIR só do certificado": "você para de mandar os
   avisos referente àquela determinada empresa, mas não deixe de avisar das novas que vem para frente"; ela foi avisada
   do risco: regra do WhatsApp, LGPD e denúncias contra o número oficial). `renovacao.aviso_respondido(db, leads,
   canal, conexao=, pelo_qr=)` = a última mensagem enviada ao número pelo canal e pelo caminho da resposta (sem as
   respostas da equipe) era um aviso de renovação: o SAIR escrito para o número oficial olha só o que saiu por ele
   (`conexao="oficial:<phone_number_id>"`), o bloqueio do WhatsApp Leads só o que saiu pelos números QR (`pelo_qr`) e
   o SAIR classificado em `processar_resposta`, os envios do canal e da conversa da resposta (`sair_dos_avisos(...,
   canal=, conexao=)`: a resposta por e-mail olha os e-mails; a de WhatsApp, o número oficial ou os números QR por
   onde chegou, conferência de 05/12/2026). Revisão de 04/12/2026: antes valia a última mensagem de qualquer canal e
   número; o e-mail do aviso (umas 2 h depois do WhatsApp) virava a "última mensagem" e o SAIR dado a outra mensagem
   (ex.: as Empresas novas de outro cliente do mesmo contador) parava só aquela renovação, sem opt-out. Sendo aviso →
   `sair_dos_avisos(db, lead, origem, tarefa)`: os certificados daquele aviso (`certificados_do_aviso`) ficam "Avisos cancelados" (com
   `fora_motivo`), os avisos pendentes da onda são cancelados, uma anotação no histórico (só quando muda algo) e NADA
   de opt-out. Vale no SAIR escrito (`sdr.processar_resposta`, classe OPT-OUT), no bloqueio do WhatsApp Leads
   (`sdr.aplicar_novidades_whatsapp`, lista `bloqueados`, só nos leads da marca do número QR que recebeu o SAIR,
   `sdr.leads_do_sair_no_qr`, desde 05/12/2026: lá o SAIR bloqueia tudo na hora; a Prospecção pede
   `pedir_desbloqueio` → comando `desbloquear_contato`, um por número a cada 24 h, `whatsapp-leads/app/integracao.py`),
   no SAIR escrito para o número oficial (`rotas/api.py`) e no botão **Parar avisos** (`whatsapp_oficial.tratar_botao`).
   Quem já tinha opt-out (SAIR de antes, com a frase "Se não quiser receber estes avisos") continua fora: nesses
   números nada é desbloqueado. O SAIR que não responde a um aviso de renovação e o descadastro do e-mail continuam
   parando tudo (o SAIR no WhatsApp, só na marca do número que recebeu, desde 05/12/2026; `docs/white-label.md`).
   A frase do 1º aviso: `FRASE_DO_SAIR` ("Se não quiser mais avisos sobre esta renovação, é só responder
   SAIR. Avisaremos de novo só quando outro certificado estiver para vencer."); a antiga (`FRASE_DO_SAIR_ANTIGA`), que
   ficou nos textos salvos das marcas, é trocada na leitura (`mensagens`). Testes: `testes/test_renovacao_sair.py`,
   `test_sair_escrito_no_numero_oficial_para_so_aquela_renovacao` e `testes/test_revisao_sdr_b2.py`.
   **Celular com vários leads** (revisão de 04/12/2026): o mesmo celular pode estar em vários leads da marca (as
   Empresas novas não juntam o celular do contador). `sdr.leads_pelo_telefone`/`lead_pelo_telefone` (respostas do
   WhatsApp Leads e do número oficial, tela Conversas) vêm do que recebeu o último WhatsApp ao que nunca recebeu
   (empate: o lead mais novo); antes era o que o banco devolvesse primeiro, e a resposta cancelava os toques e abria a
   oportunidade na empresa errada. Teste: `test_resposta_de_celular_com_varias_empresas_vai_para_a_que_recebeu`.
   Conferência de 05/12/2026: no celular, o número oficial e os números QR são conversas separadas, então vem antes o
   lead que recebeu o último WhatsApp pela conversa da resposta (`conexao=`: a resposta ao número oficial olha o que
   saiu por ele; a do WhatsApp Leads, o que saiu pelos números QR), como `aviso_respondido`. Sem isso, a resposta às
   Empresas novas de X pelo número QR ia para o cliente Y da Renovação, que recebeu depois o aviso pelo número
   oficial, e cancelava o lembrete de Y (`testes/test_revisao_revisor_sdr_b.py`).
16. **API oficial da Meta** (etapa 2, `docs/whatsapp-oficial.md`): com `renov_envio_oficial` ligado no quadro 4
   (`Campanha.envio_oficial`), o WhatsApp dos avisos sai pelo número oficial com o modelo aprovado
   (`whatsapp_oficial.processar_fila`), a arte desenhada pelo WhatsApp Leads a pedido do sistema e os botões
   Quero renovar / Já renovei / Parar avisos (`whatsapp_oficial.tratar_botao`). O e-mail do aviso continua igual. Ligar
   ou desligar muda também as campanhas em andamento, só as da marca da tela (`aplicar_envio_oficial`).
17. **E-mail em HTML com a marca** (17/11/2026): com o módulo "email_html" liberado para a AR, o quadro 4 mostra o botão
   (`renov_email_html`, padrão "1"; gravado em `Campanha.email_html` por `criar_campanha` e, ao mudar, nas campanhas em
   andamento da marca da tela por `aplicar_email_html`). Em `campanhas._enviar_email_da_tarefa`, o e-mail que ficou sem a
   arte do aviso (`email_com_arte` vazio) sai com `visual.html_da_marca` quando `visual.usa_html_da_marca_na_renovacao`:
   em todos os avisos (cliente, não contato frio). O teste da tela (quadro 1) faz igual.

## Banco

Tabela nova `artes_aviso` (cópia da arte para o e-mail) e coluna `ponte_whatsapp.arte`. Colunas novas em
`certificados` (migração automática): `origem`, `protocolo`, `responsavel`, `whatsapp`, `telefone`,
`email`, `parceiro_nome`, `lead_id`, `campanha_id`, `fora_motivo`, `importado_em`. O controle antigo de vencimentos
(`vendas_servico.processar_vencimentos`, menu Vencimentos, escondido na MS) só marca "Vencido" nos certificados da
planilha e não cria tarefa manual para eles.

Configurações (`renov_*`): `renov_ativo`, `renov_hora`, `renov_maximo_dia`, `renov_canais`, `renov_dono_id`,
`renov_mensagens`, `renov_ultima_rodada`, `renov_ultimo_resultado`, `renov_ultima_importacao`, `renov_arte`.

## Permissões

Grupo **Renovação** nas permissões (desde 26/11/2026, pedido de `<responsável>`: ele não aparecia nas Exceções por pessoa):
`renovacao.ver` abre a tela Renovação (e o item do menu); `renovacao.gerenciar` importa a planilha, monta, testa,
muda textos e configurações e a situação de cada certificado. Administrador e gestor por padrão; para liberar a outra
pessoa: Configurações > Exceções por pessoa > PERMITIR. Antes vinha dentro de `campanhas.configurar`, que ficou só
com as Empresas novas. As campanhas de renovação seguem a hierarquia de `campanhas.ver`/`campanhas.gerenciar` (o
APROVAR) e quem não abre a tela Renovação as vê na lista de Campanhas.

Os certificados da planilha ficam fora das telas do módulo Vendas: Vencimentos (e a mudança de situação), exportação,
quadro "Certificados vencendo" do Dashboard e renovação pela venda não os mostram nem mexem neles
(`vendas_servico.sem_os_da_renovacao`). Na IA Comercial, "Quais clientes precisam renovar?" (também na pergunta livre)
mostra os da planilha só para quem tem `renovacao.ver`. Até a revisão de 04/12/2026, com o módulo Vendas ligado,
qualquer vendedor os via e exportava, e marcá-los como Renovado em Vencimentos fechava os avisos. Teste:
`testes/test_revisao_sdr_c1.py`.
