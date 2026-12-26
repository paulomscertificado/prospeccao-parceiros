# Histórico da operação do SDR MS

O que mudou na operação e quando. Saiu da ficha (`CLAUDE.md`) em 16/12/2026: a ficha diz só como as coisas são hoje.

- 18/11/2026: o sistema passou a rodar no VPS da Hostinger, com o WhatsApp Leads e o Assinador MS no mesmo servidor.
  O Supabase antigo ficou de reserva.
- 22/11/2026: o vigia do GitHub (`.github/workflows/vigia.yml`) passou a rodar de 1 a 5 vezes por dia, quando o GitHub
  consegue, e não mais a cada 30 min.
- 02/12/2026: o computador da MS quebrou. A publicação e as cópias fora do servidor passaram para o computador novo
  (com a sua própria chave SSH cadastrada no servidor). As pastas `whatsapp-leads` e `assinador-ms` foram copiadas do
  servidor, iguais byte a byte, sem dados, sessões do WhatsApp, senhas nem chaves. O `enviar_codigo.sh` de antes desse
  dia mandava a versão da pasta (não a do GitHub) e, sem a pasta `whatsapp-leads` ao lado, parava sozinho; o de hoje
  manda a `main` do GitHub.
- 04/12/2026: `fazer_backup`, `restaurar_backup`, `importar_lista` e os da LGPD deixaram de usar o `dados/supabase.txt`.
- 05/12/2026:
  - a conferência diária passou a conferir também o relógio e as cópias fora do servidor;
  - o `restaurar_backup.sh` passou a parar a cópia automática e a deixar o relógio desligado depois de começar a
    apagar o banco;
  - a cópia da Prospecção passou a levar as chaves do servidor (`chaves_AAAA-MM-DD.cripto`);
  - mensagens "retiradas" pelo WhatsApp Leads sem confirmação passaram a voltar a "aguardando" depois de 3 h. Isso
    precisava do WhatsApp Leads que não põe o mesmo envio duas vezes na fila (a antiga branch
    `revisao-0412/whatsapp-leads`). Os dois estão na `main` de cada repositório e no servidor; em 15/12/2026 a pasta
    `whatsapp-leads` deste computador era igual ao que roda.
- 16/12/2026: neste computador, a pasta foi para `Claude code\sistema-ms\prospeccao-parceiros`, ao lado da
  `whatsapp-leads` (a tarefa do Windows das cópias foi ajustada). As worktrees antigas sem nada fora da `main` foram
  guardadas fora do repositório.
- 18/12/2026: o vigia do GitHub mandava o e-mail de falha com o sistema no ar. Desde 13/12/2026, nas máquinas da Amazon
  (AWS) em que o GitHub roda parte das rodadas, a conexão com o servidor da Hostinger não abre (o servidor nem recebe
  a tentativa). Nessas máquinas, sem nenhuma resposta, a rodada passou a terminar com um aviso, sem e-mail.
- 22/12/2026, por causa da noite de 21/12, em que o WhatsApp recusou a versão do WhatsApp Leads e dois números pararam:
  - o aviso de número desconectado passou a dizer o motivo e a mandar ler o QR code só quando é isso mesmo. Naquela
    noite ele mandou ler o QR code dos dois números, e eles voltaram sem isso, só com o programa atualizado;
  - o sistema passou a avisar a MS umas 3 semanas antes de a versão do WhatsApp Leads vencer, para atualizar sem os
    números pararem;
  - o sininho da fila ("A IA SDR tem mensagens de WhatsApp esperando") deixou de mandar conectar um número que está
    voltando sozinho ou com problema: manda ver a situação dele na tela WhatsApp;
  - o `instalar_sistema.sh` passou a usar o próprio `umask` e a conferir o Caddyfile novo com o usuário do Caddy. Chamado
    com `umask 077`, ele tinha deixado o arquivo fechado para o Caddy, e o site ficou uns 35 s fora do ar.
- 22/12/2026: o projeto ganhou o SDR Core (`.claude/agents/sdr-core.md`), agente comercial do Claude Code para todas as
  marcas, feito a partir da especificação de `<responsável>` (16 seções). A última seção, do administrador da
  plataforma, chegou cortada e foi completada com o que o Painel master faz hoje. Foi testado em 20 conversas de marcas
  diferentes: pedido sem marca, preço sem tabela, lead de outra marca, troca de marca no meio e pedido para parar.
- 22/12/2026, a pedido de `<responsável>`: as marcas ficaram separadas também em segundo plano, onde o filtro automático
  das telas não vale (`docs/white-label.md`):
  - a campanha, a busca e o cadastro de uma marca só olham os leads dela: a mesma empresa pode ser lead de duas marcas.
    A tela Conversas usa o lead da marca do número, e o e-mail recusado por causa de quem enviou só conta para a marca
    da caixa. A empresa que a marca já abordou pela ficha de outra, em campanha de antes, não recebe o 1º contato outra
    vez;
  - o aviso "APROVAÇÃO NECESSÁRIA" vai para os administradores e gestores da marca da campanha;
  - a resposta automática só usa a base de conhecimento da marca, e a tela da base diz de que marca é cada resposta;
  - os textos de venda das Empresas novas são de cada marca, assinados em nome dela. Todas começam com o texto que valia
    para todas, e cada uma se separa quando salva o dela. Tela aberta em uma marca não grava em outra.
- 23/12/2026, a pedido de `<responsável>`: o que é de uma marca sai por ela também quando quem age é o Admin Master
  (`docs/white-label.md`):
  - a campanha e a renovação falam em nome da marca em que foram feitas e só saem por um número e um e-mail dela. Sem um
    deles para o dono da campanha, os envios esperam e a pessoa é avisada; a página da campanha do Admin Master ganhou o
    quadro "Passar esta campanha para uma pessoa ..." da marca;
  - quem responde a um número fala com o lead que recebeu a mensagem por ele, e o SAIR vale para esse lead;
  - a montagem da campanha, a busca de empresas e a nota do lead usam as configurações da marca;
  - papel, cadência e modelo da plataforma só mudam fora das marcas. A preparação do banco na publicação confere se as
    linhas deles são mesmo da plataforma.
- 23/12/2026, duas decisões de `<responsável>` sobre as marcas (`docs/white-label.md`):
  - a campanha que o Admin Master cria dentro de uma marca já nasce no nome de uma pessoa de lá. A tela pergunta de quem
    ela é na Nova campanha, no Corrigir, na Renovação, nas Empresas novas, em Leads, na ficha do lead e na Prospecção; na
    Renovação e nas Empresas novas, quem assina é escolhido só entre as pessoas da marca;
  - as Empresas novas têm uma configuração por marca, como a Renovação: busca automática, horário, estados, quem fica de
    fora, dono, canais e arte. A que valia para todas fica com a MS (copiada na publicação), e as outras marcas começam
    com a busca automática desligada. A conta da CNPJá continua uma só para todas.
- 23/12/2026, a pedido de `<responsável>`: cada marca separada também nas ações em lote, nos prazos e nas filas
  (`docs/white-label.md`):
  - ligar ou desligar a API oficial ou o e-mail em HTML da Renovação e mudar os feriados do quadro 4 muda só as campanhas
    em andamento da marca da tela;
  - "Aplicar retenção agora" vale só para os leads da marca da tela, com o prazo dela, e o quadro diz a marca;
  - os dias para marcar "Sem resposta" e os dos alertas de vencimento são os da marca também nas rotinas automáticas;
  - nas filas, cada marca tem a sua parte da lista da rodada; a da API oficial também reveza entre as marcas, e o problema
    na conta de uma marca para só os avisos dela. Um erro inesperado num e-mail ou num aviso para só a conta dele;
  - o certificado que vai vencer e o cliente indicado no Portal, sem vendedor, vão para um administrador da marca, e a
    ficha do parceiro só oferece um vendedor da marca dele;
  - a Renovação, Configurações > Geral e a retenção não fazem nada se a tela tinha sido aberta em outra marca, como já era
    nas Empresas novas, e as telas dizem de qual marca são os valores;
  - os textos e as telas dizem o nome da marca com a preposição certa ("da MS", "do Grupo Certy"), e os modelos da
    parceria dizem "dos clientes".
- 23/12/2026, a pedido de `<responsável>` ("um balãozinho [...] flutuante [...] para os usuários utilizarem esse agente
  [...] com a identidade visual de cada marca, além disso, faça um módulo"): o SDR Core entrou no sistema
  (`docs/ia-sdr.md`):
  - balão em toda tela da equipe, com o logo, as cores e o nome de cada marca, e a tela Análise > SDR Core;
  - módulo "SDR Core (o agente do balão)" em cada marca (já vem ligado), permissões próprias e o jeito dele por marca;
  - opções prontas sem IA; perguntas escritas com a chave da Anthropic que já estava no servidor, ou com uma só dele
    (opcional), limites por marca e por pessoa e o gasto estimado na tela. A IA do resto do sistema não mudou: está ligada
    em produção desde 28/11/2026 e, por decisão de `<responsável>` em 23/12/2026, continua;
  - no celular, tabela larga passou a rolar dentro do cartão: a página ficava mais larga que a tela.
- 23/12/2026, 20:13: publicada a versão 5002cd3, com as mudanças de 22 e 23/12 acima (as marcas separadas e o SDR Core).
  Antes, um ensaio no próprio servidor, numa cópia do banco e sem rede: a preparação do banco, as filas, as telas e o
  balão com uma pessoa de cada marca, os dois processos do site ligando juntos e a volta para a versão anterior. Nos
  2.600 envios seguintes, a versão nova mandaria pelo mesmo número ou e-mail e com o mesmo texto da anterior. Os testes,
  que usam SQLite, rodaram também em PostgreSQL: os 5 que falham lá falham igual na versão anterior.
- 23/12/2026, a pedido de `<responsável>` ("Corrigir os dois"): dois defeitos antigos que o ensaio desse dia mostrou:
  - Word, Excel e PowerPoint mandados pela tela Conversas: o cliente recebia, mas o tipo do arquivo não cabia na coluna
    `anexos_whatsapp.tipo` (40 letras; o maior tem 73) e o retorno do WhatsApp Leads dava erro. Como ele repete o mesmo
    retorno até dar certo, nenhuma resposta de cliente entrava mais, por até 3 dias. Não chegou a acontecer: até esse
    dia só tinham saído PDFs. A coluna foi para 120, e um anexo que o banco recusar não segura mais o retorno;
  - muitas telas abertas no mesmo instante: a partir de 16 juntas, parte ficava 30 segundos parada e dava erro, e a ponte
    do WhatsApp parava junto. O site passou a ter dois grupos de conexões com o banco e uma fila na entrada dos pedidos
    (`docs/arquitetura.md`, "Conexões com o banco"). No ensaio, no próprio servidor, 128 telas juntas abriram sem erro em
    até 10 segundos, e 300 em até 22, com a ponte respondendo em menos de 1 segundo o tempo todo. O maior movimento de
    verdade até esse dia foi de 11 telas no mesmo segundo;
  - os testes passaram a recusar o texto maior que a coluna, como o PostgreSQL: foi por aceitarem que o primeiro defeito
    não aparecia neles.
- 23/12/2026, a pedido de `<responsável>` ("coloque a opção para mim também, para adicionar os números que eu quiser"):
  o Admin Master adiciona quantos números de WhatsApp quiser, no quadro "Adicionar número" de Meu WhatsApp (nome, marca
  e QR code). Dono do número principal, ele não via nem o botão de conectar um:
  - os envios dele saem pelo primeiro número adicionado que estiver conectado, da marca do envio; o principal só entra
    se nenhum estiver, e os compartilhados com ele vêm depois. A bolinha do menu, a tela Conversas ao abrir e a Minha
    fila seguem o que está enviando. Quando a campanha dele espera um número, o aviso diz se falta adicionar ou só
    conectar;
  - a conversa nova dele abre por um número da marca do lead ou, sem lead, da marca da tela (fora das marcas, da MS), e
    não pelo de outra marca;
  - fora das marcas, cada cartão da tela WhatsApp diz de qual marca é o número;
  - o id de um número removido não volta em outro: a conversa e a campanha que o escolheu não passam para o próximo, e
    as vagas dela contam no número por onde ela passa a sair;
  - as outras pessoas continuam com um número cada;
  - junto, porque agora há mais números: em Conversas, "+ Nova mensagem" diz por qual número a mensagem sai, e a tela
    avisa quando ele está em modo teste; o teste de uma campanha e o automático da Renovação saem por um número da marca
    dela (de fora das marcas, saíam pelo primeiro de quem testa); o número escolhido numa campanha, desconectado, segura
    só essa campanha (com "WhatsApp Leads" ou "desligado" no nome, parava a fila de todas) e avisa quem dispara; o número
    só é compartilhado com quem é da marca dele; e "Quanto cabe por dia" não conta o número por onde ninguém dispara.
- 24/12/2026, 11:24: publicada a versão 832912d, com os dois defeitos e o "Adicionar número" logo acima. Junto foi um
  conserto do WhatsApp Leads (no repositório dele): com o QR code vencido e Conectar de novo, o número ligava e podia
  parar minutos depois, com a tela ainda em "Conectado". O site ficou uns 3 segundos parado, e os números ligados
  voltaram sem QR code novo.
  Antes, cópia de segurança na hora, e o PostgreSQL do servidor analisou, só lendo (`EXPLAIN`), as 1.711 consultas
  diferentes que os testes fizeram: não recusou nenhuma.
- 24/12/2026, a pedido de `<responsável>` em 23/12/2026: mais cinco acertos entre as marcas (`docs/white-label.md`):
  - o aviso da Renovação que atrasou sai com os dias, os textos e a arte da marca da campanha também pelo "Enviar" da
    Agenda;
  - Configurações > Marca, Score, Feriados e quadro da Assertiva, e Permissões > Módulos, não fazem nada se a tela tinha
    sido aberta em outra marca, como já era na Renovação e em Configurações > Geral. "Salvar e recalcular" do Score refaz a
    nota de cada lead com os pesos da marca dele;
  - nas filas de e-mail, de WhatsApp e do calendário da Renovação, um erro inesperado para só os envios da marca em que
    aconteceu, também quando é antes do envio. O aviso "Erro repetido" dessas filas diz de qual marca é;
  - o nome do cliente que começa por "MS" fica como ele é nas mensagens das outras marcas. Nos textos escritos pela
    equipe que servem a todas (modelos, Categorias, comissão, Empresas novas e Renovação), a marca entra antes dele;
  - a campanha que muda de dono troca quem assina também nas mensagens editadas na tela, nas dos modelos salvos em
    Templates e no roteiro das ligações.
- 24/12/2026, 20:35: publicada a versão 83fbaf9, com os cinco acertos entre as marcas logo acima. O site ficou uns 5
  segundos parado, depois do horário de envio, e os números ligados voltaram sem QR code novo. O código do WhatsApp
  Leads não mudou: ele só reiniciou.
  Antes, cópia de segurança na hora e ensaio no próprio servidor, com uma cópia do banco e sem internet: as mensagens
  que esperavam a vez ficaram com o mesmo texto, número e conta de e-mail da versão de antes; um erro provocado em uma
  marca não parou os envios da outra; e a volta para a versão de antes funcionou.
- 24/12/2026, a pedido de `<responsável>`: o SDR Core, o agente do balão, responde quantas vagas de envio há hoje e nos
  próximos dias, com os números dos quadros da Nova campanha e sem passar do limite por dia do número de WhatsApp: pela
  pergunta escrita ou pela opção pronta "Quantas vagas de envio tenho hoje?", sem IA. Quando não cabe mais nada, diz por
  quê, e avisa o que segura os envios (número desconectado, envio automático desligado). A fila da equipe, no balão, conta
  todos os atrasados e os dos próximos 7 dias. O balão mostra até 6 opções prontas (eram 5). O manual passou a dizer o
  limite por dia do WhatsApp que vale desde 17/11/2026: 100 por número.
- 24/12/2026, 21:31: publicada a versão 9a21201, com as vagas de envio no balão, logo acima. O site ficou uns 2 segundos
  parado, depois do horário de envio, e os números ligados voltaram sem QR code novo. O código do WhatsApp Leads não
  mudou: ele só reiniciou.
  Antes, cópia de segurança na hora e ensaio no próprio servidor, com uma cópia do banco e sem internet: em horários e
  limites por dia diferentes, os números do balão bateram com os dos quadros de vagas de cada marca.
- 24/12/2026, a pedido de `<responsável>` ("Pode corrigir"): quando a campanha ou a empresa passa para outra pessoa, o
  nome de quem se apresenta e assina muda também nas mensagens escritas pela IA e nos jeitos de escrever da equipe. O do
  cliente fica como está e, na dúvida, o nome não muda (`docs/ia-sdr.md`, "Quem assina e envia a campanha"). Conferido,
  sem internet e numa cópia do banco, com as 8.068 mensagens que esperavam a vez nas campanhas em andamento.
- 24/12/2026, a pedido de `<responsável>`: os números da Minha fila e de Envios (filtros, abas, topo e título de cada
  dia) contam todos os envios: a fila inteira do que ainda vai sair, os 7 dias da Minha fila e os 90 dias de Envios. As
  listas continuam mostrando uma parte de cada vez (200 próximos, 300 já feitos). O Histórico da Minha fila ganhou os
  botões de Situação, e o número "Não saíram" abre só o que não saiu. Os números do topo de Envios abrem a lista
  inteira do que contam, e o filtro de campanha de lá traz todas as não arquivadas (eram as 100 mais novas). Com mais
  de 10.000 envios na fila, a tela avisa que conta só os primeiros. O que sai e quando não mudou.
- 25/12/2026, 01:08: publicada a versão ec0141b, com as duas mudanças logo acima (quem assina as mensagens da campanha
  que passa para outra pessoa e os números da fila inteira). O site ficou uns 2 segundos parado, num feriado e sem envios
  até 28/12, e os números ligados voltaram sem QR code novo. O código do WhatsApp Leads não mudou: ele só reiniciou.
  Antes, cópia de segurança na hora e ensaio no próprio servidor, com uma cópia do banco e sem internet: os números das
  duas telas bateram com o banco e com a lista que cada um abre, e as páginas abriram no mesmo tempo da versão de antes.
- 23 a 25/12/2026, a pedido de `<responsável>` (as especificações "Módulo de inteligência avançada" e "Learning Engine", esta
  recebida até o segundo dos quatro níveis de memória e completada com o que a primeira já dizia):
  - memória dos leads (`app/memoria.py`): a IA do SDR Core lê a conversa depois que ela para, com as últimas anotações da
    ficha, e guarda o que o lead contou, as objeções, o retorno pedido, a próxima ação e uma sugestão de mensagem. Aparece na
    ficha, nas Conversas, nas Oportunidades, no Dashboard e no balão; nada é enviado sozinho. Limite de 40 leituras por dia e
    por marca (0 desliga);
  - aprendizado (`app/aprendizado.py`, `app/aprendizado_contas.py`): uma vez por dia, contas sem IA comparam o que saiu com o
    que voltou e mostram na Inteligência o que deu mais resultado, com a confiança. Só vale depois de aprovado por uma
    pessoa, e aí aparece também na tela de cada campanha. No lugar das "Sugestões" de antes, que comparavam porcentagens sem
    dizer se era sorte;
  - teste A/B da pergunta final na Nova campanha, "No que deu?" nas Oportunidades (com o filtro "Falta anotar"), retornos
    combinados e quem escreveu de novo no Dashboard, notas da equipe às respostas do SDR Core e o critério "Comportamento na
    conversa" na nota do lead;
  - o que uma marca aprende é dela. O Admin Master só pode recomendar às outras uma frase pronta do sistema, de quem ligou a
    divisão, sem números nem origem;
  - nas Conversas, o texto e o arquivo de um contato são só dele: antes, ao abrir outro com a mensagem começada, ela podia sair
    para o contato errado. Voltam quando a pessoa volta, e dois Enter seguidos não mandam a mensagem duas vezes. Sair da tela
    com algo escrito pergunta antes, e o clique no aviso do canto abre a conversa sem recarregar;
  - "Marcar como atendido" e "Descartar" numa tela aberta desde cedo não engolem a mensagem que chegou depois: a tela mostra a
    nova, e nada muda até clicar de novo;
  - os botões que mandam WhatsApp na Agenda, na campanha, na ficha do lead e na Minha fila, e o "Registrar resposta", travam no
    primeiro clique: o segundo mandava ou anotava de novo;
  - do lead que já conversa com a equipe, a frase automática que se repete igual fica anotada como de robô (`sdr.so_robo`) e
    não conta como ele escrevendo de novo;
  - nas regras que leem a resposta sem a IA, "não estamos interessados" e "não me interessa" contavam como interesse e agora
    ficam para uma pessoa ler; "não tenho interesse, não me liga mais" contava como pedido de ligação e agora é recusa;
  - o SDR Core lê as 40 respostas mais novas da Base de conhecimento (lia as 40 mais antigas);
  - a Nova campanha aberta dentro de uma marca e enviada depois que o Admin Master saiu dela não cria nada (nascia na outra);
  - no ensaio, numa cópia do banco de verdade e sem rede, só um padrão era firme; os outros eram indícios ou nem apareceram,
    por falta de volume. O que mais falta para o sistema aprender é a equipe anotar no que deu cada atendimento.
- 24/12/2026, achado nesse ensaio: depois de uma publicação que muda o banco, os dois processos do site preparavam as tabelas
  ao mesmo tempo e podiam travar um ao outro. Em 2 de 14 partidas ensaiadas o site ficou sem responder até ser ligado de
  novo, e na maioria as primeiras telas deram erro. Valia também para a versão que já estava no ar. Agora um prepara e o outro
  espera a vez (`banco._um_processo_por_vez`; `docs/arquitetura.md`, "Conexões com o banco"). A volta para uma versão de antes
  desse dia prepara o banco com o site parado (`docs/migracao-hostinger.md`, "Voltar").
- 25/12/2026, 11:19: publicada a versão dbbdbca, com as duas mudanças logo acima (o módulo de inteligência e os dois
  processos que preparavam o banco ao mesmo tempo). O site ficou uns 2 segundos parado, num feriado e sem envios até 28/12,
  e os três números de WhatsApp voltaram sem QR code novo. O código do WhatsApp Leads não mudou: ele só reiniciou. Antes,
  cópia de segurança na hora e, na madrugada, ensaio no próprio servidor com uma cópia do banco e sem internet. Nos primeiros
  7 minutos a IA leu 15 conversas, sem erro, a uns 4 centavos de dólar cada. As antigas, dos últimos 90 dias, são lidas aos
  poucos: até 20 por dia em cada marca, porque a outra metade do limite do dia fica para as conversas novas.
- 25/12/2026, depois da publicação: teste com a IA de verdade, no servidor, com um banco inventado e sem acesso ao do sistema:
  12 conversas lidas e 10 perguntas ao balão (menos de 1 dólar). Ela não inventou preço, não obedeceu à mensagem que tentava
  dar ordens a ela, acertou os retornos ("em março", "segunda às 10h", "depois do carnaval") e não guardou senha nem CPF. O
  balão não passou telefone nem e-mail e não falou de outra marca nem de lead que a pessoa não pode ver.
- 25/12/2026, seis defeitos antigos, achados em 23 e 24/12 nos ensaios com uma cópia do banco:
  - uma mensagem de WhatsApp com o caractere nulo (um símbolo invisível que o PostgreSQL recusa) parava, sem aviso, a cópia
    das conversas de todos os números, e a resposta do lead com ele não chegava à IA SDR. O símbolo agora sai do texto, e o
    resto entra;
  - a mensagem ou o arquivo mandado pela tela Conversas e recusado depois pelo WhatsApp Leads sumia da conversa. Agora fica
    lá como "não saiu", com o motivo, e quem escreveu recebe um aviso. Vale também para a que passa de 6 dias sem confirmação;
  - com 8 ou mais clientes respondendo no mesmo instante ao número oficial da Meta, uma das respostas dava erro depois de 30
    segundos, e as telas esperavam junto. Elas agora são tratadas até 4 por vez em cada processo do site;
  - o arquivo mandado pela tela Conversas com a internet caindo no meio segurava um dos 10 lugares da fila das telas. Agora
    ele só entra na fila quando chega inteiro;
  - o botão da Agenda aceitava um endereço de volta que levava para outro site;
  - a página de uma campanha de 400 empresas levava 2,4 segundos e leva 1 (num banco de teste). O que ela mostra é igual.
- 25/12/2026, teste A/B do 1º contato (pedido de `<responsável>` em 24/12/2026, na lista do módulo de inteligência: testar
  mensagens novas). O módulo tinha entregado o teste da pergunta final, que não vale onde o texto é da equipe:
  - nas Empresas novas e no ritmo humanizado, uma pessoa escreve duas versões da 1ª mensagem, e metade das empresas recebe cada
    uma. Cada empresa recebe uma só, no WhatsApp e no e-mail;
  - o resultado aparece na página da campanha e na Inteligência, com os mínimos de sempre (30 empresas de cada lado, 7 dias para
    responder), e soma as campanhas com as mesmas duas versões. A que ganha espera a aprovação de alguém;
  - quem tem o texto mudado à mão antes do envio sai da conta. A fila, as vagas e os limites de envio não mudaram;
  - simulado antes, com duas versões iguais: de 4% a 12% dos testes apontam uma vencedora à toa (o da pergunta final, de 4% a 10%).
    Para isso, a conta refeita todo dia, nas campanhas diárias, pede uma diferença maior.
- 25/12/2026, 21:52: publicada a versão d2a5b04, com a correção dos seis defeitos antigos (acima) e um acerto no manual. O
  teste A/B do 1º contato já estava na `main`, mas ficou de fora, porque ainda esperava o ok para ir ao ar: o
  `enviar_codigo.sh` aceita a versão exata no fim do comando (`docs/migracao-hostinger.md`). O site ficou uns 2 segundos
  parado, à noite, num feriado e sem envios até 28/12, e os três números de WhatsApp voltaram sem QR code novo. O código do
  WhatsApp Leads não mudou: ele só reiniciou. Antes, cópia de segurança na hora e ensaio no próprio servidor, com uma cópia do
  banco e sem internet: as páginas das campanhas de verdade saíram iguais às da versão que estava no ar, e a maior passou de
  mais de 2 segundos para menos de 1.
- 25/12/2026, os mesmos defeitos em outros lugares, achados ao corrigir os seis (acima):
  - os botões da Minha fila, de Envios, dos leads marcados e do cadastro do cliente também aceitavam um endereço de volta que
    levava para outro site;
  - a resposta com o caractere nulo que chegava pelo número oficial da Meta ou por e-mail não entrava, sem aviso. A do e-mail
    era tentada de novo a cada 5 minutos, por até 3 dias, com a IA a cada vez. Agora o símbolo sai, e a resposta entra;
  - o histórico do lead dizia só "Mensagem enviada pela tela Conversas", mesmo quando ela não saía. Agora outra linha diz que
    não saiu, e por quê, também quando o número não tem WhatsApp. A linha do envio fica.
- 25/12/2026, a pedido de `<responsável>`: a leitura da resposta não tira mais da lista, nem trata como robô, quem não pediu para
  sair (`app/pedido_de_saida.py`; `docs/ia-sdr.md`, "Pedido para sair"):
  - "sair" em outra conversa ("quanto vai sair o A1?", "vou sair agora, me liga amanhã") mandava o lead para Perdido. Agora a
    sequência para, e a IA ou uma pessoa lê;
  - a opção de saída do menu de um robô ("0 - Sair", "digite SAIR") tirava a empresa da lista: aconteceu com 3. Agora conta como
    resposta automática;
  - na resposta por e-mail, o nosso "Descadastre-se" citado num formato que o corte não conhecia ("*De:*", "From:", só o rodapé)
    virava pedido para sair. Agora vale só o que a pessoa escreveu, em cima ou embaixo da nossa mensagem;
  - nas campanhas, a pessoa com uma frase de robô ("Você é um chatbot?", "Estou de férias, me chama em janeiro", "Agradecemos o
    contato, quanto custa o A1?") era tomada por robô e continuava recebendo a sequência. Agora só conta como robô o que
    nenhuma pessoa escreveria (`sdr.robo_com_certeza`): na dúvida a IA lê e, sem ela, uma pessoa;
  - pedidos claros que esperavam a IA saem na hora: "me tirem da lista", "favor retirar meu contato", "para de me mandar
    mensagem", também com uma frase de robô junto (que fazia a sequência continuar). O e-mail vazio com o assunto SAIR, que
    alguns programas mandam pelo botão de cancelar inscrição, só virava um aviso para a equipe e agora conta;
  - quem fala em sair nunca é robô, nem quando a IA diz que é: na dúvida, alguém lê;
  - achado junto: um e-mail com milhares de linhas em branco deixava a leitura da caixa parada por quase um minuto;
  - conferido no servidor, numa cópia isolada, sem internet e só com contagens: das 888 respostas guardadas, 17 contavam como
    pedido para sair. 13 continuam contando, e as outras 4 eram menus de robô. Dos 32 leads que já tinham saído da lista, os 14
    que escreveram pedindo continuariam saindo; só os 3 dos menus, não. Das 214 que contavam como robô, 185 continuam, e 29 a IA
    passa a ler antes.
- 25/12/2026, a pedido de `<responsável>`: dois textos que a IA SDR manda sozinha para o lead:
  - quem responde "agora não", "no momento não" ou "estou sem tempo" recebia "Vou pedir para alguém do nosso time comercial falar
    com você". Agora recebe "Sem problema, obrigado pelo retorno! Fico à disposição por aqui quando fizer sentido para vocês.";
  - o follow-up padrão de WhatsApp do 4º dia perguntava se a pessoa "conseguiu ver minha mensagem". Agora traz uma informação nova
    (os vencimentos dos clientes do escritório) e termina com uma pergunta. O modelo que alguém já tinha mudado fica como está
    (`modelos.trocar_o_followup_antigo`).
- 26/12/2026, 05:49: publicada a versão 95f8cad, com o que está acima desde a publicação de 25/12, 21:52: o teste A/B do 1º
  contato, a leitura da resposta, os dois textos que a IA SDR manda e os mesmos defeitos antigos em outros lugares. O teste A/B
  nasce desligado em cada marca. O site ficou uns 2 segundos parado, num sábado e sem envios até 28/12, e os três números de
  WhatsApp voltaram sem QR code novo. O código do WhatsApp Leads não mudou: ele só reiniciou. Os 7.400 toques que esperam na fila
  ficaram iguais, com os mesmos textos, dias e horas. Antes, cópia de segurança na hora e ensaio no próprio servidor, com uma cópia
  do banco e sem internet:
  - a segunda-feira, 28/12, simulada nas duas versões manda as mesmas 82 mensagens, nos mesmos horários e com os mesmos textos;
  - o teste A/B, ligado pelas telas com empresas inventadas (100 na MS e 40 no Grupo Certy), deu metade para cada versão, e cada
    empresa recebeu só a dela;
  - das 99 telas abertas com os dados de verdade, só mudaram as que tinham de mudar (Empresas novas, Nova campanha e Inteligência);
  - a versão que estava no ar abre o banco depois do teste, se for preciso voltar;
  - à parte, com a internet e um banco vazio, a IA de verdade leu 76 frases inventadas com a instrução nova (menos de 1 dólar).
    Ninguém saiu da lista sem pedir, e nenhum pedido para sair foi tomado por robô. Em 4 frases de robô ela preferiu que uma pessoa
    lesse, e "1 - Sim / 2 - Não", que uma pessoa também pode escrever, ela tomou por robô: essa a versão de antes também deixava
    para ela.
