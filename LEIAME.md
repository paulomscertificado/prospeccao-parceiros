# Prospecção de Parceiros – MS Certificação Digital

Sistema para encontrar escritórios de contabilidade, transformá-los em **parceiros** que indicam
clientes e acompanhar vendas, comissões e renovações de certificados.

```
ENCONTRAR → QUALIFICAR → PERSONALIZAR → CONTATAR → ACOMPANHAR → CONVERTER → MANTER → RENOVAR
```

## 1. Instalar (uma vez só)

1. Tenha o Python instalado (com a opção **"Add Python to PATH"** marcada).
2. Dê dois cliques em **`instalar.bat`** e espere aparecer "Tudo pronto!".

## 2. Abrir o sistema

1. Dê dois cliques em **`iniciar.bat`**. O navegador abre em `http://localhost:8001`.
2. **Deixe a janela preta aberta** enquanto usa o sistema. Para desligar, feche essa janela.
3. No primeiro acesso, crie a conta de **administrador** (seu nome, e-mail e senha).

### O menu (em cima da tela)
- **Primeira barra:** o logo da marca, os grupos (**Visão geral, Prospecção, Operação, Relacionamento, Análise e
  Configurações**) e, à direita, **Avisos (N)** e o seu nome. O grupo da tela aberta fica numa pílula branca. Clicar
  num grupo abre a primeira tela dele. O **número vermelho** num grupo soma as novidades das telas dele (por exemplo,
  "Operação 2" quando chegam 2 mensagens em Conversas). Ele aparece mesmo quando você está em outro grupo.
- **Segunda barra:** as telas do grupo aberto, com um traço embaixo da tela atual. Ela não aparece quando o grupo tem
  uma tela só (Visão geral e Configurações) nem em Minha conta e Avisos.
- **O seu nome:** clique nele para abrir **Minha conta**, **Sair** e os botões de som e avisos na tela. O Admin Master
  vê também o link **Painel master** ao lado de Avisos.
- Cada marca vê o menu com as **cores, a fonte e o logo dela** (Configurações > Marca). O Admin Master, fora das
  marcas, vê o **logo da plataforma** (o símbolo MS), que ele troca em Configurações > Marca.
- Em tela menor, o texto ao lado do logo, os ícones dos grupos e o seu nome somem para tudo caber numa linha.
- **No celular e no tablet**, o botão **☰** abre todos os grupos e telas, um embaixo do outro. O número vermelho ao lado
  do ☰ soma todas as novidades.

Quer conhecer o sistema com dados de exemplo? Depois de criar o administrador, dê dois cliques em
**`popular_demo.bat`**. Ele cria leads, parceiros e vendas **fictícios**. Para apagar tudo depois:
Configurações > LGPD e dados > **Apagar dados de demonstração**.

### Sistema na internet
O sistema está em **https://sistema.mscertificados.com.br** (desde 18/11/2026, no servidor próprio, na Hostinger). É
só abrir esse endereço no navegador, de qualquer lugar: não precisa do `iniciar.bat`. Como o servidor funciona e como
publicar uma versão nova: [`docs/migracao-hostinger.md`](docs/migracao-hostinger.md).
- **WhatsApp:** o **WhatsApp Leads** roda no mesmo servidor, sempre ligado: não precisa de computador ligado nem do
  `ligar_nuvem.bat` (era assim até 17/11/2026).
- Campanhas e buscas começam em **até 1 minuto** depois do clique (a tela mostra "Na fila").
- Menu **Conversas**: todas as conversas do número conectado (lista à esquerda, conversa à direita), com
  busca por nome ou telefone. Escreva e aperte **Enter** para responder. **+ Nova mensagem** manda para qualquer
  celular (digite com DDD). Sai na hora pelo número que a tela mostra (para trocar, escolha outro em cima da lista);
  quem pediu SAIR não recebe. O que você começou a escrever para um contato, com o arquivo escolhido, espera na conversa
  dele: dá para abrir outra e voltar (também com o celular e o nome da **+ Nova mensagem**). Se uma mensagem não sair, a
  tela avisa de quem era. A que for recusada depois (ex.: o contato pediu para não receber mensagens, ou o arquivo não
  chegou inteiro) fica na conversa com **⚠️ não saiu** (o motivo aparece com o mouse em cima), e quem escreveu recebe um
  aviso com o motivo, em **Avisos**, que abre a conversa (desde 25/12/2026; antes ela sumia da conversa). O **Histórico** da
  ficha do lead também diz que ela não saiu, e por quê, inclusive quando o número não tem WhatsApp. Sair da tela com algo
  escrito e não enviado perde o texto: o navegador pergunta antes.
  O celular aparece sempre com o 9 na frente, mesmo quando o WhatsApp entrega o número antigo sem ele; a busca
  acha o contato digitando o número com ou sem o 9.
  A tela se atualiza sozinha enquanto está aberta: mensagem nova aparece em até uns 15 segundos. Para gastar pouco
  do banco da nuvem, ela só baixa a conversa de novo quando algo mudou (mensagem nova, status, mensagem lida).
  Para trocar o nome de um contato, abra a conversa e clique em **✏️ Editar nome** (o nome muda também no
  WhatsApp Leads).
  O **número vermelho** ao lado de **Conversas** no menu é quantas mensagens recebidas ainda não foram lidas nos
  números que você vê. Elas ficam lidas quando alguém abre a conversa nessa tela ou responde pelo celular do número
  (ou pela tela Conversas). Resposta automática (da IA ou da campanha) não conta como lida.
  Acima da lista, **Não lidas** mostra só as conversas com mensagem nova (**Tudo** volta a mostrar todas).
  O mesmo contato pode ter uma conversa em cada número (por exemplo, a 1ª mensagem saiu pelo número principal e a
  resposta chegou pelo WhatsApp de um vendedor). O **Ver conversa** das Oportunidades abre pelo número em que a
  conversa está (o da mensagem mais recente), e a conversa avisa no alto quando o contato também tem conversa por
  outro número que você vê: clique no nome do número para abrir a conversa de lá. Quando o cliente conversou pelo
  **número oficial (API da Meta)**, como nos avisos da Renovação, o **Ver conversa** abre a tela **API Oficial**, onde
  essa conversa fica, e a tela Conversas também avisa no alto, com o link para lá (desde 27/11/2026).
  Quando o número por onde o contato conversou foi **removido** do sistema (WhatsApp > Remover o número), a conversa
  continua guardada: o **Ver conversa** abre esse histórico, só para ler, com o aviso no alto e o link para responder
  por um dos seus números (desde 07/12/2026). Veem esse histórico quem era o dono do número e o administrador, só na
  marca deles; a conversa aberta por outro número também avisa e leva a ele. A lista da esquerda mostra só os números
  que estão no sistema.
  Nas mensagens que saíram, como no WhatsApp: **✓** saiu, **✓✓** o contato recebeu, **✓✓ azul** o contato leu.
  Clique numa mensagem que saiu para ver os **Dados da mensagem**: a hora em que foi **Entregue** e em que foi
  **Lida** ("-" enquanto não aconteceu; quem desligou a confirmação de leitura no WhatsApp nunca aparece como lida). O
  mesmo vale na tela **API Oficial**. As mensagens de antes de 23/11/2026 não têm essas horas.
  **Apagar para todos**, como no WhatsApp: clique na mensagem que saiu e, nos **Dados da mensagem**, em
  **🗑️ Apagar para todos** (confirme). Ela some do WhatsApp do contato (lá aparece "Esta mensagem foi apagada"), mas
  **para nós ela continua aparecendo**: o aviso **🚫 Você apagou esta mensagem** em vermelho em cima e o texto em
  itálico embaixo; nos Dados da mensagem aparecem quando e quem apagou. Quando o **contato** apaga uma mensagem que ele
  mandou, ela também fica, com o aviso **🚫 Essa mensagem foi apagada pelo contato** (desde 24/11/2026). No celular do
  número, o próprio WhatsApp mostra só "Você apagou esta mensagem" (lá não dá para mudar). Leva alguns segundos (o
  pedido vai ao WhatsApp Leads, no servidor). Como no WhatsApp, só dá para apagar **até 2 dias depois do envio** e só as mensagens que saíram (não as que o contato mandou). O número precisa
  estar conectado pelo QR code: em modo teste a mensagem não sai de verdade, então não há o que apagar. A tela
  **API Oficial** (número oficial) não tem esse botão.
  **Mensagem que se perdeu no caminho** (desde 05/12/2026): se o WhatsApp Leads levou uma mensagem e não confirmou
  em 3 horas (o sistema reiniciou ou a internet caiu bem na hora), ela vai de novo sozinha, sem sair duas vezes. Se
  passar de 6 dias sem confirmação, ela fica com erro e quem escreveu recebe o aviso "pode ter saído ou não": confira na
  conversa e mande de novo se precisar. Um pedido da tela WhatsApp (por exemplo, **Apagar para todos**) sem resposta em 3 horas vira
  erro com aviso, em vez de ficar esperando: confira e peça de novo.
  **Fotos e áudios:** a foto (e a figurinha) aparece dentro da mensagem, como no WhatsApp; clique nela para abrir
  inteira numa aba nova. O áudio aparece com o botão ▶ para ouvir ali mesmo (também os que a equipe manda pelo
  celular do número). Vale para as mensagens que chegaram depois de 24/11/2026: as de antes continuam só com o
  "📷 Imagem" / "🎤 Áudio". A foto ou o áudio pode levar alguns segundos a mais que o texto para aparecer. Vídeo e
  documento continuam só com o nome (abra no celular do número), e a foto ou o áudio de **visualização única** também:
  como no WhatsApp Web, ela só abre no celular.
  **Enviar arquivo (📎):** clique no clipe ao lado da caixa de texto e escolha o arquivo (PDF, foto JPG/PNG, Word,
  Excel, PowerPoint, texto, XML, ZIP, áudio ou vídeo MP4; até 15 MB). O que você escrever vai como legenda (pode
  ficar em branco). A foto chega ao cliente como foto; o resto, como documento, com o nome do arquivo. Para desistir,
  clique no ✕ ao lado do nome. Na conversa, o arquivo enviado aparece com o 📄 e o nome: clique para abrir (PDF) ou
  baixar (Word, planilha...). Vale também na **+ Nova mensagem** e segue as regras do envio de texto (o número que você
  usa, quem pediu SAIR não recebe). Sair da tela com o arquivo ainda subindo corta o envio: o navegador pergunta antes.
  **Apagar conversa** (desde 25/11/2026; toda a equipe, em todas as marcas, cada pessoa nas conversas dos números que
  vê; para tirar de alguém: Configurações > Papéis e permissões, "Apagar conversas inteiras"): abra a conversa e clique
  em **🗑️ Apagar conversa**, no alto (confirme). As
  mensagens daquele contato **por aquele número**, com as fotos, os áudios e os arquivos, saem do sistema para toda a
  equipe. **No WhatsApp do contato e no celular do número nada muda.** O contato, o nome que você deu a ele, a ficha do
  lead e o pedido de SAIR continuam, e a ficha do lead ganha a anotação de que a conversa foi apagada. A mensagem que
  ainda está saindo continua na conversa, e uma mensagem nova do contato abre a conversa de novo. A conversa do mesmo
  contato por outro número não muda. **Não dá para desfazer.** A tela **API Oficial** não tem esse botão.
- **Avisos como no WhatsApp:** com o sistema aberto no navegador (pode estar em outra aba), quando chega mensagem nas
  Conversas, no número oficial (API Oficial) ou uma resposta de campanha:
  - toca um **som**;
  - os **números vermelhos do menu** mudam sozinhos, sem recarregar a página;
  - o **título da aba** mostra quantas novidades há, por exemplo "(3) Leads";
  - com os avisos na tela ligados, aparece um **aviso no canto da tela do computador** quando o sistema está em outra
    aba ou minimizado. Clicar no aviso abre a conversa ou a oportunidade (na tela Conversas, sem perder o que você
    escrevia).

  No menu que abre ao clicar no seu nome (canto de cima, à direita) ficam dois botões: **🔊 Som ligado** (clique para desligar ou ligar de novo; ao ligar, ele toca o
  som) e **🔔 Ativar avisos na tela** (clique e escolha **Permitir** na pergunta do navegador). Se aparecer "Avisos
  bloqueados no navegador", libere no cadeado ao lado do endereço do site > Notificações > Permitir. O navegador só
  deixa tocar som depois de um clique na página. A conversa que está aberta na tela não avisa, como no WhatsApp.
  As conversas antigas (até 1 ano) chegam quando o celular é conectado pelo QR code. Para puxar de novo: menu
  WhatsApp > Desligar este número > Conectar com QR code.
- **WhatsApp** (em **Configurações > Comunicação**; quem não vê as Configurações, como os vendedores, acha no menu
  lateral): a mesma tela do WhatsApp Leads, dentro do site. Mostra se o celular está conectado e
  tem os botões **Conectar com QR code**, **Usar modo teste**, **Pausar**, **Desligar** e as **regras de envio**.
  As regras de envio (pausas, limite por dia, horário e palavras de SAIR) valem para os números de todas as empresas:
  só o Admin Master muda; os administradores das marcas (também os da AR MS) só veem (revisão de 04/12/2026).
  O QR code aparece ali mesmo, para ler com o celular. Os botões levam alguns segundos, porque quem faz a
  conexão é o WhatsApp Leads, que roda no servidor do sistema.

## 3. O dia a dia

| Quero... | Onde |
|---|---|
| Encontrar escritórios numa cidade | **Prospecção**: escreva "Quero encontrar 100 escritórios contábeis em Recife" e clique em Buscar |
| Ver e filtrar meus leads | **Leads** (lista) ou **Leads > Pipeline** (Kanban: arraste os cards) |
| Saber com quem falar hoje | **Dashboard**, quadro **Quem precisa de mim hoje** (respostas quentes com prazo, retornos combinados, quem escreveu de novo, tarefas e leads esfriando) |
| Mandar a mensagem | Na Agenda ou na ficha do lead: **Copiar mensagem** ou **Abrir no WhatsApp** |
| Registrar que o lead respondeu | Botão **Respondeu** na Agenda (cole a resposta: o sistema sugere o que responder) |
| Qualificar e gerar abordagem | Ficha do lead: **Qualificar lead** e **Gerar abordagem com IA** (com o SDR Core ligado, só até ele responder: daí em diante, o próximo passo vem no cartão **Memória do lead**). Enquanto o cartão não diz, há o botão **Qual é o próximo melhor passo?** |
| Saber o que o lead já contou e o que fazer agora | O cartão **Memória do lead**, na ficha, e a faixa em cima da conversa, em **Conversas** ("Memória dos leads", abaixo) |
| Dizer no que deu um atendimento | **Oportunidades > Atendidas**, botão **No que deu?** |
| Ver o que dá resultado na sua marca | **Análise > Inteligência** ("O que o sistema aprende", abaixo) |
| Transformar em parceiro | Ficha do lead: **Converter em parceiro** (ou arraste para a coluna "Parceiro") |
| Achar um cliente pelo nome da empresa ou do responsável | **Clientes**: digite no campo de busca uma parte do nome da empresa, do responsável (pessoa de contato), o CNPJ/CPF, o telefone ou o e-mail e clique em **Filtrar** (não liga para acento nem para maiúsculas). Abaixo da lista aparece também o que a busca achou nos certificados da **Renovação** (com o link para abrir lá) e nos **Leads** (procurando também nos sócios): cada parte só para quem pode ver aquela tela, só com os leads que a pessoa alcança e só da sua marca. O filtro de parceiro e de status vale só para a lista de clientes |
| Registrar uma venda | **Vendas** (a comissão e o vencimento são calculados sozinhos). Valor com ponto de milhar ("1.500") vale mil e quinhentos. Os quadros do alto somam todas as vendas da seleção (a tabela mostra as 500 mais recentes e avisa). Excluir uma venda de renovação volta o certificado renovado por ela a Ativo e os lembretes dele voltam |
| Ver quem vai vencer | **Vencimentos** (alertas 90, 60, 30, 15 e 7 dias antes, ou nos dias que a sua marca escolher em Configurações > Geral > Acompanhamento, viram tarefas na Agenda: do vendedor do parceiro ou, sem vendedor, de um administrador da marca). Quem importa a planilha vê no quadro dela quais são os dias. Os certificados da planilha da Renovação ficam só na tela **Renovação** (não aparecem em Vencimentos, na exportação nem no quadro do Dashboard). Ao importar a planilha em Vencimentos, o certificado que já está na Renovação (mesmo documento e vencimento) não entra, e o aviso diz quantos já estavam lá |
| Pagar comissões | **Comissões**: marque e clique em "Marcar como pagas". O total soma todas as comissões da seleção (a tabela mostra as 1000 mais recentes e avisa). Produto com texto no preço, no custo ou na comissão não é salvo: use números (ex.: 150,00 ou 1.500,00) |
| Pedir ajuda com uma campanha, uma mensagem ou um lead | **O balão** do SDR Core, no canto de baixo de todas as telas ("SDR Core, o agente do balão", abaixo) |
| Relatórios e exportação | **Relatórios** (PDF, Excel, CSV). Texto que começa com =, +, - ou @ sai como texto, nunca como fórmula (no CSV aparece com um apóstrofo na frente) |
| Perguntar sobre o negócio | **IA Comercial** (perguntas prontas funcionam mesmo sem IA). "Quais clientes precisam renovar?" mostra os da Renovação só para quem abre a tela Renovação, e os do módulo Vendas como na tela Vencimentos |

**Vendas, Vencimentos, Comissões e a Agenda ficam ocultos** no menu e no Dashboard. Quem mostra é o admin master, marca
por marca, em **Painel master > Módulos de cada AR**: marque "Vendas, Vencimentos e Comissões" ou "Agenda de
prospecção" e salve. O administrador de uma marca não vê essas opções nas Configurações.

### Como criar uma campanha
1. **Prospecção** → busque a cidade (ou **Leads** → filtre os leads).
2. Marque os escritórios (os melhores já vêm primeiro e marcados).
3. Escolha a **cadência** (ex.: Dia 1 WhatsApp, Dia 2 ligação, Dia 4 WhatsApp, Dia 6 e-mail, Dia 8 LinkedIn,
   Dia 10 última tentativa) e a data de início → **Iniciar campanha**.
4. Todo dia, abra a **Agenda** e faça as tarefas. Quando o lead responde, as próximas tentativas param sozinhas.

### SDR Core, o agente do balão

O **balão** no canto de baixo de todas as telas é o SDR Core, o agente comercial da equipe (pedido de 23/12/2026). Ele
ajuda com campanhas, mensagens, leads e prioridades do dia, e aparece com o logo, as cores e o nome da marca de quem
está usando. O mesmo agente tem uma tela inteira em **Análise > SDR Core**, com as suas conversas ao lado.

- **Opções prontas:** um clique, sem custo e também com a IA desligada. "Quem precisa de mim hoje?", "Quem respondeu?",
  "Quantas vagas de envio tenho hoje?", "Como estão minhas campanhas?", "Quais certificados vencem em 30 dias?" e "Quais
  leads estão parados?". Com um lead ou uma campanha aberta na tela, aparecem também "Resuma este lead" e "Como está esta
  campanha?". O balão mostra até 6 de cada vez.
- **Vagas de envio:** ele diz quantos WhatsApps e e-mails ainda cabem hoje e nos próximos dias, com os mesmos números do
  quadro de vagas da Nova campanha. A diferença só aparece quando o número de WhatsApp chega perto do limite por dia: o
  balão desconta esse limite e avisa, e o quadro conta só o ritmo. Se não cabe mais nada, diz por quê (horário, feriado,
  fim de semana, dia cheio ou limite do dia), e avisa quando algo segura os envios, como o número desconectado. Aparece
  para quem pode criar campanhas.
- **Em Conversas**, ele sabe qual lead está aberto e lê o fim da conversa, também o que a equipe respondeu pelo celular:
  dá para perguntar "O que eu respondo para ele?".
- **Ele já sabe o que a marca aprendeu:** segue o que foi aprovado em **Inteligência** e usa a memória do lead. Pergunte
  "O que está dando resultado nas nossas campanhas?".
- **👍 e 👎 em cada resposta** (24/12/2026): diga se ajudou e, no 👎, por quê (longa, curta, errada, perdeu o contexto,
  devia passar para uma pessoa). Ele leva a nota em conta nas próximas respostas da conversa. Quando a equipe marca muito
  a mesma coisa, isso vira uma sugestão em Inteligência. **Errada** é diferente: para ele não repetir o erro, escreva o
  certo em **Configurações > Base de conhecimento**, que ele lê. De quem foi cada nota não aparece.
- **Perguntas escritas** (com a IA ligada): escreva do seu jeito. Exemplos: "Escreva um follow-up para este lead", "O
  lead disse que está caro: o que eu respondo?", "Monte uma campanha para 30 contadores em Recife", "Qual a diferença
  entre A1 e A3?". A mensagem pronta vem num quadro com o botão **Copiar**. A resposta leva alguns segundos e chega
  mesmo se você trocar de tela: um número vermelho no balão avisa.
- **Ele só lê e nunca envia.** Não cria campanha, não muda cadastro e não manda mensagem: entrega o texto e diz em que
  tela você faz. Confira antes de usar.
- **Cada um vê o que é seu.** Ele mostra só o que você já vê nas telas, e só da sua marca. O admin master entra numa
  marca (Painel master) para conversar, uma por vez.
- **As conversas** ficam guardadas por 90 dias e só você vê as suas. No **≡** do balão: **Nova conversa**, **Abrir em
  página inteira** e **Apagar esta conversa**. A seta **‹** mostra as anteriores.

**A chave da IA (só o admin master):** a IA já está ligada no sistema da MS, e o balão responde com a mesma chave das
campanhas, guardada no servidor. Não é preciso colar chave na tela nem criar um agente no site da Anthropic. Para separar
o gasto do balão, ou pôr um limite só para ele, abra **Configurações > Integrações**, quadro **SDR Core (o agente do
balão)**, cole outra chave da API da Anthropic e clique em **Salvar e testar**. O quadro ensina a criar a chave e a pôr
um limite de gasto por mês. Essa chave vale **só para o agente**: as mensagens das campanhas e a leitura das respostas
dos leads continuam como estão.

**Quanto custa:** cada pergunta escrita é paga à Anthropic (em geral, de 6 a 13 centavos de dólar; as mais longas, até
uns 50). Cada marca começa com **300 perguntas por mês** e cada pessoa com **30 por dia**. Só o admin master muda esses
limites, dentro da marca, em **Análise > SDR Core > Configurar o agente**, onde aparece também o gasto estimado do mês,
já com a leitura das conversas ("Memória dos leads", abaixo). As opções prontas não contam.

**O jeito de cada marca (administrador da marca):** em **Análise > SDR Core > Configurar o agente** dá para trocar o
nome dele e a saudação, pôr até 2 perguntas prontas da marca e escrever o que ele precisa saber (jeito de falar,
diferenciais, o que pode e o que não pode prometer). Os preços ele busca nos produtos cadastrados (Comissões), e as
respostas prontas, na Base de conhecimento.

**Ligar ou desligar:** é um módulo de cada marca, em **Painel master > Módulos de cada AR > SDR Core (o agente do
balão)**; já vem ligado. Para tirar só de um papel ou de uma pessoa, use a permissão **IA · Usar o SDR Core** em Papéis
e permissões ou em Exceções por pessoa.

**O que vai para a IA:** a pergunta, as últimas da mesma conversa e o que ele consultou para responder (nome da empresa
e do responsável, situação, mensagens dos envios e o fim da conversa de WhatsApp com o lead, números das campanhas,
clientes com certificado vencendo). A conversa de WhatsApp é só a dos números que você vê em Conversas. **Telefone,
e-mail e CPF do cadastro não vão**, mas o que você escrever na pergunta vai como está: não ponha senha nem documento de
cliente.

### Memória dos leads

A IA lê a conversa de cada lead e guarda o que importa, para ninguém perguntar de novo o que ele já contou (pedido de
`<responsável>` em 23/12/2026). Funciona nas marcas com o SDR Core ligado.

**O que fica guardado:** o resumo da conversa, o que o lead contou (o nome de quem responde, fornecedor de hoje, quantos
certificados usa, do que precisa, para quando, quem decide...), as objeções e como respondemos, a intenção, o interesse, a
urgência, o jeito de falar dele e a **próxima ação** (responder, aguardar, fazer follow-up, qualificar, agendar, passar
para uma pessoa, encerrar...), com o motivo e a mensagem pronta. O que ele contou, as objeções e o retorno só entram com a
frase que ele escreveu: no que ele contou, passe o mouse em cima para ver.

**Onde aparece:**
- na **ficha do lead**, no cartão **Memória do lead**. **Copiar resumo** leva tudo para quem vai atender;
- em **Conversas**, numa faixa em cima das mensagens. **Usar** põe a mensagem sugerida na caixa de escrever: confira,
  mude e envie;
- em **Oportunidades**, no cartão de cada resposta nova;
- no **balão** do SDR Core, quando você pergunta sobre o lead.

**Quando a IA lê:** uns 5 minutos depois da última mensagem do lead, e mais uma vez se ele passar 3 dias sem responder à
nossa, para sugerir como retomar. A conversa que ela acabou de ler só é lida de novo 2 horas depois. Para não esperar, clique
em **Ler a conversa agora** na ficha. Ela lê também o que a equipe escreveu para ele, inclusive pelo celular, e as últimas
anotações da ficha. **Telefone, e-mail, CPF e senhas não vão.** Quem pediu para sair não é lido.

**Está errado ou faltou?** Na ficha, o **×** apaga um dado e **Corrigir ou anotar** guarda o certo. O que a equipe escreve
vale até o lead dizer outra coisa.

**"Me chama em março":** o lead pediu para falar depois? O sistema marca o **retorno combinado** nesse dia (ou no próximo
dia útil), com quem cuida dele e com a mensagem pronta. Vale também para uma hora do mesmo dia ("me liga às 15h"). No dia,
ele aparece em **Quem precisa de mim hoje**. **Nada sai sozinho:** uma pessoa confere e manda. O retorno sai da lista quando
a equipe fala com ele no dia, e é cancelado se ele voltar ao assunto antes, recusar (ou você anotar **Não quis** nessa
conversa), pedir para sair ou virar parceiro.

**A nota do lead** (score) agora sobe e desce com a conversa: sobe quando ele responde, pergunta o preço, conta do que
precisa ou marca reunião; desce quando tem uma objeção em aberto, recusa ou pede para sair. O que você anota em **No que
deu?** também conta: venda sobe, **Não quis** desce. Os pesos ficam em Configurações > Score dos leads.

**Quem vê:** quem abre a ficha do lead ou a conversa. Se parte da conversa passou por um número de WhatsApp que você não
abre, o resumo dela não aparece para você, e a tela avisa.

**Quanto custa:** cada conversa lida é paga à Anthropic (uns 4 centavos de dólar). Cada marca lê até **40 conversas por
dia**; as paradas há mais de 2 dias usam no máximo metade, para não atrasar as novas. Só o admin master muda o limite, dentro
da marca, em **Análise > SDR Core > Configurar o agente**; **0** desliga a leitura, e o que já foi guardado continua.

### O que o sistema aprende

Em **Análise > Inteligência**, o quadro **O que os resultados mostram** compara, todo dia, o que saiu com o que voltou nos
últimos 180 dias: canal, segmento, abordagem, tom, horário, dia da semana, pergunta final, cadência, intervalo entre o 1º e
o 2º contato, cada toque, objeções e as respostas da equipe, inclusive se rende mais mandar a mensagem que a IA sugeriu ou
escrever outra (pedido de `<responsável>` em 24/12/2026). O e-mail que voltou fica fora da conta. Quem só mandou resposta de
robô ou foi descartado por estar fora do perfil conta como quem não respondeu. Não usa IA e não tem custo.

**Nada muda sozinho.** O que aparece em **Para decidir** só vale depois que um administrador ou gestor clica em **Aprovar**.
Aprovado, o agente do balão passa a seguir. Além disso:
- o que é de **campanha** aparece como lembrete na tela dela (Nova campanha, Empresas novas ou Renovação). Na Nova campanha, a
  pergunta final aprovada já vem marcada (dá para trocar) e, no ritmo humanizado, o 1º contato vem com o texto aprovado;
- o que é de **conversa** (objeções, respostas da equipe) aparece em Oportunidades e vale para as mensagens que a IA sugere.

**Recusar** guarda em Recusados, e dá para mudar de ideia. O texto das campanhas e os horários de envio não mudam sozinhos.

**Como ler cada cartão:**
- **Provável · confiança 92%:** a diferença dificilmente é sorte. Das comparações, só estas vão para **Para decidir** (ali
  entram também o que a equipe mais marca nas notas do balão e as recomendações do sistema);
- **Pode ser sorte:** fica em **Indícios**. Espere mais dados. Para a pergunta final e para o texto do 1º contato, dá para fazer
  um teste A/B;
- o cartão mostra quantas empresas foram comparadas, em quantas a opção deu certo e quando foi conferido. São 30 empresas ou
  mais de cada lado, de 2 campanhas ou mais (nas objeções, 8 conversas), e em cada comparação a empresa conta uma vez;
- nas conversas (objeções e respostas da equipe), diz também quantos leads de cada lado foram qualificados e quantos
  fecharam;
- entre campanhas diferentes, só se comparam empresas que receberam o 1º contato pelos mesmos canais (só WhatsApp, só e-mail
  ou os dois), e os números do cartão são só delas. Senão, o tom das campanhas que saem só por e-mail pareceria pior por causa
  do e-mail;
- **São épocas diferentes:** uma opção foi usada num período e a outra em outro. De um mês para o outro muda muito mais do
  que a escolha, e por isso o cartão fica em Indícios. Para saber, use as duas no mesmo período;
- **Desde a aprovação** compara a escolha com as outras no mesmo período. Se a marca parou de usar as outras, não há com o
  que comparar: deixe uma parte das campanhas com outra opção.

**Só usou uma opção até hoje?** Em **O que ainda não dá para saber**, o sistema sugere experimentar outra pergunta final, outro
tom ou outra cadência nas campanhas de parceria. Sem usar as duas, ele não tem o que comparar.

**E se os números mudarem?** Se passarem a mostrar o contrário, o agente para de seguir e o cartão fica **fora de uso**.
**Usar mesmo assim** mantém, e daí em diante só sai se alguém clicar em **Parar de usar**. Se a diferença só sumir, o cartão
avisa e a escolha continua valendo até alguém parar. Aprovar outra opção da mesma escolha (outro horário, outra pergunta, outro
texto do 1º contato) troca a que valia.

**O que mais ajuda o sistema a aprender:** dizer no que deu cada atendimento, em **Oportunidades > Atendidas** (**No que
deu?**: Vendeu, Virou parceiro, Renovou, Combinou retorno ou Não quis). Sem isso, ele sabe quem respondeu, mas não quem
comprou.

**Teste A/B da pergunta final:** na Nova campanha, marque **Testar duas perguntas** e escolha a segunda. Metade das
empresas recebe cada uma, por sorteio. A página da campanha diz qual trouxe mais resposta depois que todas receberam a 1ª
mensagem e tiveram 7 dias para responder, com 30 empresas ou mais de cada lado. Não vale com as perguntas Automática e Variar
nem com a cadência de textos prontos, que tem o teste do 1º contato, logo abaixo.

**Teste A/B do 1º contato** (desde 25/12/2026, pedido de `<responsável>`: testar mensagens novas): compara dois textos inteiros da
1ª mensagem, nas **Empresas novas** e no **ritmo humanizado** do Grupo Certy. Quem escreve a segunda versão é uma pessoa: a IA não
escreve nem muda nenhuma das duas.
- **Como ligar:** em **Empresas novas > Mensagens de venda**, no 1º toque, ou na **Nova campanha**, depois de escolher o ritmo
  humanizado, ligue **Testar duas versões do 1º contato**. A versão B começa como uma cópia da A: mude **uma coisa só** (a
  pergunta, a primeira frase...), para saber o que fez a diferença. Nas Empresas novas, clique em **Salvar mensagens**: o teste
  vale para todas as próximas campanhas, também as automáticas, até alguém desligar.
- **Quem recebe o quê:** metade das empresas recebe cada versão, por sorteio. Cada empresa recebe uma só, a mesma no WhatsApp e no
  e-mail, e os outros toques são iguais para todas. Ao lado de cada empresa, a página da campanha diz qual é a dela. No **Testar
  antes de aprovar**, com **2** empresas, chega uma de cada versão no seu celular ou e-mail.
- **A campanha guarda os textos de quando foi montada:** mudar as mensagens depois não muda as campanhas que já existem.
- **Mudou à mão o 1º contato de uma empresa, antes de ele sair?** Ela sai da conta do teste (a tela avisa e a empresa fica com o
  selo **fora do teste A/B**), porque já não recebe nenhuma das duas. Mudar os outros toques não tira.
- **O resultado** aparece na página da campanha e na **Inteligência**, com 30 empresas ou mais de cada lado que já tiveram 7 dias
  para responder. As campanhas com as mesmas duas versões somam; trocar uma palavra começa outro teste, do zero. Com mais empresas
  ele enxerga melhor: se uma versão traz o triplo de respostas da outra (15% contra 5%), com 50 empresas de cada lado ele percebe
  em menos da metade das vezes, e com 100, em 7 de cada 10.
- **Ganhou uma?** Aprove na Inteligência. O texto das Empresas novas não muda sozinho: em **Mensagens de venda**, clique em **Ficar
  só com a versão B** (ou desligue o teste, se quem ganhou foi a A) e em **Salvar mensagens**. No ritmo humanizado, a Nova campanha
  passa a usar a que ganhou (**Ver os 3 textos** mostra, com o selo **aprovado na Inteligência**). Para voltar ao texto da equipe,
  clique em **Parar de usar** na Inteligência.

Os testes A/B são as únicas comparações que provam o que funciona, porque as empresas são sorteadas: as outras mostram o que andou
junto. Mesmo assim, não são certeza: de cada 100 testes com duas mensagens que dão no mesmo, de 4 a 12 apontam uma vencedora.

**Cada campanha tem a sua memória:** na página dela, **O que esta campanha já mostrou** traz de quantas empresas abordadas
até quantas fecharam. Com 15 empresas ou mais em cada linha, mostra também quantas responderam bem por horário, por segmento
e, na campanha com **Variar**, por pergunta final. Vale só para ela.

**Uma marca não vê o que a outra aprendeu.** Se o administrador ligar **Dividir com as outras marcas** (no fim do quadro;
começa desligado), o admin master pode transformar um aprendizado aprovado em recomendação para todas, em **Painel master >
O que recomendar a todas as ARs**. Vai só uma frase pronta ("Nas campanhas de parceria por WhatsApp: dar preferência ao 1º
contato das 9h às 11h"), sem os números e sem dizer de quem veio, e cada marca decide se usa.

### Regras importantes (anti-spam e LGPD)
- **Nenhuma campanha sai sem alguém aprovar** (a não ser que o administrador desligue a aprovação em Configurações > Campanhas e
  IA SDR). Aprovada, os e-mails e os WhatsApps dela saem sozinhos, cada um no seu horário. Fora das campanhas, quem envia é uma
  pessoa; só a resposta "vou pedir para alguém do nosso time falar com você" pode sair sozinha, e se desliga no mesmo lugar.
- Há **limites** de mensagens (por hora e, se ligado, por dia) e um **intervalo mínimo** entre mensagens para o mesmo
  lead (Configurações). No WhatsApp, os limites valem para **cada número** conectado. **Desde 17/11/2026 (decisão de
  `<responsável>`, que aceitou o risco de bloqueio) o limite do WhatsApp é de 100 por dia por número** (era 40), além do
  limite por hora e das pausas entre uma mensagem e outra; no WhatsApp Leads o limite diário ficou em 300 (Regras de envio).
- **Proteção dos números de WhatsApp contra bloqueio:** o teto de **contatos frios por número por dia** (era 20;
  mensagem para quem nunca conversou com a MS) está **desligado desde 17/11/2026** (Configurações > Geral, 0 = sem
  teto; para religar, ponha o número de volta). Quem já conversou ou autorizou não entra nessa conta. Continua valendo:
  se **3 pessoas pedirem para sair no mesmo dia**, os contatos frios
  daquele número param até o dia seguinte (e chega um aviso por e-mail). **Resposta automática de robô** ("recebemos
  sua mensagem...") **não conta** como conversa: não libera envio automático. Os dois números se ajustam em
  Configurações > Geral.
- **Sem frase de saída nas mensagens de prospecção desde 15/12/2026** (decisão de `<responsável>`; veja "Pergunta
  final"): sem ela, quem não quer receber tende a bloquear ou denunciar o número em vez de pedir para sair, e o
  sistema só vê o pedido de SAIR (bloqueio e denúncia, não). Se os números começarem a ser restringidos, religar o teto
  de contatos frios (acima) ajuda.
- Áudio, foto ou documento sem texto não recebem resposta automática: viram uma oportunidade para alguém ouvir/ver.
- Depois que alguém da equipe assume o lead, e nas mensagens de parceiros, a IA não responde nem muda a etapa:
  só avisa quem cuida.
- Se a pessoa pedir para sair, clique em **Pediu para sair / Registrar opt-out**: ela nunca mais entra em campanha.
  Quem responde **SAIR no WhatsApp** sai das campanhas só da **marca do número que recebeu** (desde 05/12/2026; antes
  saía de todas). As outras marcas continuam com o contato, mas o WhatsApp Leads bloqueia esse celular em todos os
  números QR: os WhatsApps QR delas para ele não saem até alguém desbloquear lá (o e-mail e o número oficial seguem).
  Se não der para saber qual número recebeu (ex.: bloqueio feito à mão no WhatsApp Leads), vale a marca da última
  conversa pelo QR ou, sem ela, todas. O descadastro pelo link do e-mail vale para a marca que mandou. **Exceção, a
  Renovação** (desde 26/11/2026): o SAIR em resposta a um aviso de renovação para só os avisos **daquela renovação**
  (veja Renovação).
- **O que conta como pedido para sair** (desde 25/12/2026): "SAIR", "quero sair da lista", "como faço para sair?", "me tirem
  da lista", "não quero receber mais", "parem de mandar mensagem" e parecidos saem na hora, sem depender da IA. A mesma
  palavra em outro assunto ("quanto vai sair o A1?", "vou sair agora, me liga amanhã", "cancelar a reunião") não tira
  ninguém da lista: a sequência para, e a IA ou uma pessoa lê. O menu do robô da empresa ("0 - Sair", "digite SAIR para
  encerrar") conta como resposta de robô. No e-mail vale só o que a pessoa escreveu, não a nossa mensagem que vem embaixo.
  Quem fala em sair nunca é tratado como robô: na dúvida, alguém lê.
- **Mesmo celular em várias empresas** (ex.: o do contador): a resposta vai para a empresa que recebeu o último
  WhatsApp pela mesma conversa. A resposta ao número oficial é de quem recebeu o último aviso por ele; a dos números
  QR, de quem recebeu o último WhatsApp por eles. O pedido para sair, escrito com qualquer palavra, olha o aviso dessa
  mesma conversa (revisão de 04/12/2026).
- Cada lead guarda **de onde veio** (fonte) e a **base legal**. Pedido de exclusão: ficha do lead → **Excluir dados (LGPD)**.
- **Prazo de guarda dos leads:** em **Configurações > LGPD e dados**, o botão **Aplicar retenção agora** apaga os dados
  pessoais dos leads encerrados (ou que pediram para sair) e sem movimento há mais dias que o prazo. Vale só para os
  leads da marca escrita no quadro, com o prazo que aparece nele: cada marca tem o seu, em Configurações > Geral >
  Avisos e LGPD (0 = sem prazo). Fora das marcas, o admin master mexe nos da MS. Não roda sozinho e não tem volta; quem
  pediu para sair fica só com o mínimo para não ser contatado de novo.
- O sistema **não inventa dados**: se a fonte não traz telefone ou e-mail, o lead fica sem.
- **Cópia das conversas do WhatsApp (tela Conversas):** guarda todas as conversas dos números conectados, por um
  **prazo de guarda** (Configurações > Geral > Avisos e LGPD > "Guardar a cópia das conversas do WhatsApp por"; só o
  admin master muda). As mais antigas saem da cópia sozinhas, de hora em hora; as originais continuam nos celulares e no
  WhatsApp Leads.
- O **registro de atividades** (Configurações > Logs) mostra o **módulo** e, nas mudanças de configurações, score,
  cadastro de pessoas, marca e módulos, o **antes e depois** (ex.: limite_diario_whatsapp: 40 → 35). E-mails e telefones
  aparecem mascarados (ex.: ma***@empresa.com.br, (81) *****-8888) e ninguém apaga o que está nele.

## 4. IA SDR (prospecção de parceiros)

**Tela Nova campanha (4 passos):** 1) **Onde?** (base, estado e cidade); 2) **Que tipo de empresa?** Cada tipo mostra
quantas empresas há na cidade e por que pode ser um bom parceiro ("⭐ Mais indicado" = quem mais precisa de certificado
para os próprios clientes). Os tipos sem nenhuma empresa na cidade ficam escondidos (botão **Mostrar**), e o quadro do
topo soma as empresas dos tipos escolhidos. 3) **Quantas empresas?** 4) **Como a IA vai abordar?**, com o tom e o
ritmo dos contatos:

| Tom | Quando usar |
|---|---|
| Consultivo e cordial | O padrão: apresenta a MS, explica a parceria e faz uma pergunta |
| Pergunta curta | Começa só com uma pergunta fácil de responder. Pede pouco de quem lê |
| Conversa de parceiro | Fala como colega de mercado, os dois lados ganham (contadores, consultorias) |
| Foco nos clientes deles | Começa pelo problema do cliente deles (certificado vencido travando tudo) |
| Empresa da região | Mostra que a MS é Autoridade de Registro, com validação presencial ou por vídeo |
| Direto e objetivo | Mensagens curtas, a proposta em uma frase |
| Leve e informal | Próximo e descontraído (coworkings, restaurantes, negócios menores) |
| Formal e institucional | Linguagem de carta (associações, franqueadoras, administradoras grandes) |

| Ritmo (cadência) | Toques |
|---|---|
| IA SDR – 4 toques (padrão) | Dia 1 apresentação, dia 3 praticidade, dia 7 receita, dia 12 encerramento |
| Curta e segura – 2 toques | Dia 1 e dia 6. A mais segura para WhatsApp frio (menos chance de bloqueio) |
| Leve – 3 toques | Dia 1, dia 5 (praticidade) e dia 12 (encerramento) |
| Pergunta primeiro – 3 toques | Dia 1 só uma pergunta, dia 4 explica a parceria, dia 10 encerra |
| Relacionamento – 5 toques em 30 dias | Dia 1, 4, 10 (dica útil), 18 e 30. Para quem decide devagar |
| Convite por e-mail – 3 e-mails | Só e-mail, sem WhatsApp frio: convida para conversar. Quem chamar no WhatsApp vira conversa |
| Humanizada – 3 toques em 15 dias (só no Grupo Certy) | Dia 1 abordagem inicial, dia 8 convite para explicar a parceria, dia 15 validação sem videoconferência. Textos prontos da equipe, sem a IA |

**Visual das campanhas (e-mail em HTML e imagem no WhatsApp):** em **Campanhas > 🎨 Visuais** você cadastra cada
visual: o **HTML do e-mail** (cole o código; escreva `{{mensagem}}` onde entra o texto do toque, e use `{{nome}}`,
`{{empresa}}`, `{{cidade}}`, `{{vendedor}}` e `{{descadastro}}` se quiser), a **imagem do WhatsApp** (PNG ou JPG, até
1 MB) e as **imagens que o HTML usa** (cada uma ganha um endereço para colar no HTML). A tela mostra a prévia do e-mail
e do WhatsApp e manda um e-mail de teste para você.
- Na **Nova campanha (IA SDR)** (passo 4) e na configuração das **Empresas novas** (passo 5), **Como enviar a
  campanha** tem 4 botões: **WhatsApp e e-mail com HTML**, **WhatsApp apenas com HTML**, **E-mail apenas com HTML** e
  **Apenas mensagens de texto**. Com HTML, escolha o **Modelo de HTML deste envio** (uma das suas artes ou, só para o
  e-mail, o **E-mail com a marca**, feito pelo sistema com o logo e a cor) e os toques: **do 2º toque em diante**
  (recomendado: o 1º contato frio responde melhor só com texto) ou **em todos**. A tela avisa se o modelo ainda não tem a
  imagem do WhatsApp ou o HTML do e-mail. A Nova campanha vem com a escolha da sua última campanha.
- Empresa sem o nome do responsável: o "Olá, {{nome}}!" da arte vira "Olá!".
- **Regra do HTML:** o 1º toque vai em texto e, do 2º em diante, vai **só o HTML**. Com uma arte que é o e-mail
  inteiro (sem `{{mensagem}}`, como a "Escritorios contabeis"), o texto do toque não vai: a cópia em texto que segue
  escondida dentro do e-mail (para o filtro de spam e para quem não abre HTML) é a da própria arte.
- Na campanha, a área **Mensagens** mostra em cada e-mail se ele vai **só texto** ou **🎨 HTML**; abra **Ver o e-mail em
  HTML** para ver como ele chega para a empresa (com os dados dela).
- O **e-mail** sai com o HTML e também com a versão em texto (exigência dos filtros de spam).
- No **WhatsApp** vai a imagem com o texto do toque embaixo, **só para quem já conversou com a MS**. Para contato frio
  sai só o texto, para proteger o número contra bloqueio.
- O botão **Testar** da campanha manda o e-mail com o visual e o WhatsApp com a imagem para você mesmo. Com o
  visual **do 2º toque em diante**, o 1º contato chega **só em texto**: para ver a arte no teste, escolha **Todos os 4
  toques** em "Quais toques" (a tela avisa e tem um botão para isso; depois do envio ela diz quantos foram com o HTML).

**E-mail com a marca (padrão):** sem um visual escolhido, a IA SDR e as Empresas novas podem mandar **do 2º e-mail em
diante** um e-mail em HTML leve, feito sozinho com o **logo e a cor da marca** (Configurações > Marca): uma faixa com o
logo em cima, o texto de sempre com a assinatura de quem envia e o "Não quer mais receber?" discreto embaixo. O **1º
e-mail** para cada empresa continua **só em texto** (no primeiro contato, e-mail "desenhado" cai mais no spam ou na aba
Promoções). Veja a prévia em **Campanhas > 🎨 Visuais**. É um **módulo**: o admin master libera **por marca** em
**Painel master > Módulos de cada AR** ("E-mail em HTML com a marca"); marca nova começa desligada. Vale também para as
campanhas em andamento (os e-mails que ainda não saíram). A Renovação continua com a arte do aviso.
Com o módulo liberado para a marca, a **Nova campanha** (parte Visual) e a configuração das **Empresas novas** (passo 5)
mostram o botão **✉️ E-mail em HTML com a marca**, que já vem marcado: desmarque para aquela campanha (ou para as
campanhas diárias das Empresas novas) mandar todos os e-mails só em texto. A página da campanha mostra "visual: e-mail
com a marca" quando ela usa.

**Pergunta final (vai no fim do 1º contato):** 14 perguntas prontas em 5 tipos (descobrir como fazem hoje,
convidar para conversar, achar a pessoa certa, mandar informação, resposta de uma palavra), **Automática** (a mais
natural para cada empresa), **Variar** (cada empresa recebe uma pergunta de um tipo diferente, e a página da campanha
mostra quantas responderam bem a cada uma) ou **Escrever a minha**: uma caixa grande, que cresce com o texto, de até
5.000 caracteres, com o contador embaixo; as quebras de linha ficam como foram escritas, e clicar na caixa ou digitar já
marca a opção. O texto entra no fim da 1ª mensagem, depois da apresentação: no WhatsApp, mensagem muito longa para quem ainda não conhece a
empresa parece propaganda e faz o número ser mais bloqueado. A pergunta escolhida vale em todos os tons e fecha o **1º toque de qualquer
cadência** (menos no ritmo humanizado, que tem os textos prontos): na "Pergunta primeiro" ela é a pergunta do 1º toque e no "Convite por e-mail" ela vem antes do "Se quiser
conversar" (até 04/12/2026, nessas duas ela ia para o 2º toque ou não aparecia). A página da campanha mostra, em
**Canais e cadência**, a pergunta que ficou gravada. A pergunta escrita à mão pode ter porcentagem (por exemplo,
"20% de comissão", desde 14/12/2026), mas não pode ter valores em R$, desconto, exclusividade, contrato nem frase de
propaganda: a tela avisa antes de enviar, sem perder o que foi preenchido. A porcentagem vale só dentro da pergunta,
no toque que ela fecha: no resto das mensagens (e nos assuntos dos e-mails), a IA continua sem citar números de
comissão. Ao editar esse toque na página da campanha, a porcentagem passa só dentro da pergunta do jeito que ela foi
escrita. Escreveu a sua e marcou outra opção? Ao clicar em **Pesquisar empresas**, a tela pergunta qual vale.
Em dúvida entre duas? **Testar duas perguntas** manda cada uma para metade das empresas e mostra qual trouxe mais resposta
("O que o sistema aprende", acima).

**Sem a frase de saída no fim (desde 15/12/2026, pedido de `<responsável>`):** as mensagens de prospecção não terminam
mais com "(Se não fizer sentido para vocês, é só me avisar que não envio mais mensagens.)" nem, no tom formal, com
"(Caso não seja de interesse, basta responder esta mensagem e não enviaremos novos contatos.)": cada mensagem termina
no próprio texto (na maioria dos tons, na pergunta final). A frase saiu também dos modelos de **Cadências > Templates**,
das mensagens que já estavam prontas e ainda não tinham saído (campanhas esperando aprovação ou em andamento) e do
pedido à IA. Se um texto antigo com ela for enviado de novo (por exemplo, pelo **Tentar de novo** da Minha fila), ela
sai na hora do envio. O que já foi enviado fica como foi, e também o que já estava na aba **Na fila do WhatsApp** da
Minha fila na hora da mudança (já entregue ao WhatsApp Leads): essas mensagens saem com a frase. Quem não quiser mais
receber continua podendo responder **SAIR** (ou escrever que não quer mais
mensagens): o sistema tira o contato das campanhas sozinho. Os e-mails continuam com o descadastro embaixo, e as
frases do SAIR da Renovação e das Empresas novas não mudaram.

**Ritmo humanizado, com os textos prontos da equipe (desde 15/12/2026, pedido de `<responsável>`, só no Grupo
Certy):** na **Nova campanha** do Grupo Certy, o ritmo **Humanizada – 3 toques em 15 dias** (selo **Textos prontos**)
manda os 3 textos da equipe, sempre na mesma ordem e sem a IA: no dia 1, a abordagem inicial (Grupo Certy, Autoridade
Certificadora credenciada junto ao SERPRO, como funciona a parceria e a comissão de 30%); no dia 8, "Posso te explicar
rapidinho como funciona a parceria conosco?"; no dia 15, a validação de certificado sem videoconferência. A MS não vê
esse ritmo (a Nova campanha, as telas de Leads e o resultado da busca só o oferecem no Grupo Certy, e ele não é
aplicado em empresas de outra marca; o Admin Master usa o ritmo entrando no Grupo Certy, ou na ficha e na busca de uma
empresa dele, e a tela pergunta de qual pessoa de lá é a campanha: veja "Quem assina e envia a campanha"). Ao
escolhê-lo, o **tom** e a **pergunta final**
ficam apagados (não mudam nada: o 1º texto já termina na pergunta dele) e **Ver os 3 textos** mostra como eles saem,
com os dias gravados no ritmo.
- **"Meu nome é ..."**: o nome de quem envia, com o nome e o sobrenome do cadastro (por exemplo, "Ana Clara" de "Ana
  Clara Souza"; "Ana de Souza" de "Ana de Souza Lima"; a inicial fica de fora: "Bruno Lima" de "Bruno A. Lima"). O
  nome escrito todo em minúsculas ou todo em maiúsculas é arrumado ("Ana Clara"); o que já mistura as duas fica como
  foi escrito ("Dall'Agnol"). Sem o nome, sai "Sou do Grupo Certy, ...". O **Assumir as empresas** da campanha troca o
  nome pelo de quem assumiu.
- **"Olá, boa tarde!"**: fica guardado assim e, na hora do envio, vira **bom dia** (até 11h59), **boa tarde** (das 12h
  às 17h59) ou **boa noite** (a partir das 18h), no WhatsApp e no e-mail, no **Testar** da campanha e no **Copiar** e
  **Abrir no WhatsApp** da Agenda. No WhatsApp vale a hora em que o WhatsApp Leads manda: ele só manda as mensagens de
  campanha no horário dele (08:00 às 20:00, se ninguém mudou), e o que for posto na fila fora dele (por exemplo, o
  **Enviar pelo WhatsApp conectado** da Agenda às 21h30) espera a manhã e sai com **bom dia**. Nos últimos 10 minutos
  do horário dele (das 19h50 às 20h), esses toques não vão para a fila, porque poderiam chegar lá depois das 20h e
  sair de manhã com "boa noite": o **Enviar pelo WhatsApp conectado** e o **Enviar agora** da Minha fila avisam, e o
  toque fica pendente para sair depois. Só muda a saudação do começo da mensagem, também com o nome ou um emoji antes
  ("Olá, Carla! Boa tarde!", "Olá! 👋 Boa tarde!"); um "Tenha um bom dia!" escrito no meio do texto fica como está. As outras telas (a campanha, a Minha fila,
  as **Concluídas** da Agenda) podem mostrar o texto guardado, com "boa tarde"; o que a empresa recebeu fica em
  **Envios**. A página da campanha avisa isso em **Canais e cadência**.
- **E-mail**: com o e-mail marcado na campanha, os mesmos textos vão também por e-mail, com o assunto "Parceria em
  certificados digitais" (no 3º, "Validação de certificado sem videoconferência") e a assinatura com o nome de quem
  envia e o **Grupo Certy** (com o site de Configurações > Marca), também quando quem envia é o Admin Master ou
  representa outra empresa (Minha conta): o texto diz "sou do Grupo Certy". Nas telas, no histórico da empresa e no
  **Testar**, cada e-mail aparece com o nome do toque (Abordagem inicial, Como funciona a parceria, Validação sem
  videoconferência), e não como "Contato por email".
- **Editar um toque** na página da campanha aceita a comissão de 30% (só as frases de spam são barradas). O
  **Personalizar a 1ª mensagem com IA** (Leads) não troca esses textos.
- **Outro texto no 1º contato** (desde 25/12/2026): ligue **Testar duas versões do 1º contato** e escreva as duas. A A começa com
  o texto da equipe, e dá para mudar também. {nome} vira o nome de quem envia, e {empresa}, o da empresa (veja "Teste A/B do 1º
  contato", em "O que o sistema aprende").
- Os textos da equipe ficam no sistema: para mudar uma frase de vez, peça a mudança. Em **Cadências** dá para mudar os dias, o nome
  ou desligar o ritmo, e ele fica como a equipe deixou (a publicação seguinte não cria outro); desde 15/12/2026, salvar
  uma cadência ali guarda o tipo de cada toque (antes, salvar uma cadência da IA SDR a tirava da Nova campanha).
- **Corrigir e montar de novo** uma campanha do Grupo Certy mostra os ritmos da marca dela, também quando o Admin
  Master corrige pela plataforma.
- **Cuidado com o número**: o 1º texto é longo (cerca de 740 caracteres, com lista e comissão) e vai igual para todas as
  empresas. No WhatsApp frio, isso aumenta a chance de bloqueio: comece com campanhas pequenas e acompanhe os pedidos
  de SAIR.

O tom muda as mensagens de verdade, mesmo sem a IA ligada: cada tom tem os próprios textos. Para o convite por e-mail
levar o botão do WhatsApp, cadastre o número da empresa em **Configurações > Geral > WhatsApp > "WhatsApp dos convites
por e-mail"** (cada marca tem o seu; sem ele, o convite pede para responder o e-mail).

A IA **encontra, pesquisa, qualifica, faz o primeiro contato e entrega o interessado para você**. Ela não negocia
preço nem comissão e não fecha parceria.

1. **Campanhas > Criar campanha**: escreva o que procura (ex.: "Quero parceiros entre contadores, administradoras e
   empresas de software em São Paulo"). Se faltar a região ou o segmento, a tela pergunta.
2. A IA monta a campanha: acha as empresas, pesquisa o site de cada uma, calcula o potencial, escolhe as melhores e
   escreve uma mensagem **diferente para cada empresa**, nos toques da cadência escolhida (padrão: dia 1, 3, 7 e 12).
   A pesquisa (e o enriquecimento do lead) só lê sites da internet: site que leva para dentro do servidor ou para a
   rede interna é ignorado, como um site fora do ar (revisão de 04/12/2026).
   **Deu erro ao montar?** (por exemplo, a cidade não tem empresas na base ou na lista escolhida.) A campanha mostra o
   motivo e o botão **Corrigir e montar de novo** (na lista de campanhas, **Corrigir**). A tela abre com tudo o que
   foi escolhido: troque a cidade, o estado, a base ou os tipos de empresa e clique em **Montar a campanha de novo**.
   É a mesma campanha, não cria outra (desde 24/11/2026). Dica: no passo 1 a tela mostra quantas empresas a base tem
   na cidade; uma lista importada só tem as empresas dos estados dela.
3. Você confere e clica em **APROVAR CAMPANHA** (ou edita/cancela). Nada sai antes disso.
4. **Aprovou, entrou na fila.** Os e-mails e os WhatsApps saem sozinhos, cada um no seu horário, também para quem
   nunca conversou com a MS (desde 12/11/2026). O WhatsApp sai pelo celular conectado, uma mensagem a cada 8 a 12 minutos
   em cada número (Configurações > Geral; desde 17/11/2026; números diferentes mandam ao mesmo tempo desde 23/11/2026),
   só no horário de envio, com os limites por hora e por dia do número (sem teto de contatos frios desde 17/11/2026) e
   pausa com 3 pedidos de SAIR. Ao aprovar, cada WhatsApp entra numa **vaga do número** (veja abaixo) e o que fica de
   um dia para o outro vai sozinho para a próxima vaga, sem acumular atrasados. O toque seguinte
   da mesma empresa espera o anterior sair (o "último contato" nunca chega antes da apresentação). A fila nunca manda
   dois WhatsApps, nem dois e-mails, para a mesma empresa em menos de 20 horas, mesmo com o intervalo mínimo em 0 nas
   Configurações (o e-mail desde 17/11/2026): o segundo fica para o dia seguinte. O envio manual segue as Configurações.
   LinkedIn: sempre com um clique.
   **Desligar numa campanha (só o administrador):** na tela da campanha, o cartão **WhatsApp sai sozinho depois da
   aprovação** tem o botão **Desligar**. Desligado, o WhatsApp só sai sozinho para quem já conversou com a MS
   (respondeu pelo WhatsApp ou tem marcado na ficha "Autorizou receber mensagens da MS pelo WhatsApp"); para os
   demais, a campanha e a Minha fila mostram o botão para enviar com um clique. Para as campanhas novas voltarem ao
   clique, desligue em **Configurações > Geral > WhatsApp** a chave "Campanha nova já vem com o WhatsApp automático
   ligado".
   Toda empresa da campanha ganha a mensagem de WhatsApp. Se o campo **WhatsApp** da empresa estiver em branco, a
   mensagem fica pronta e **não sai**: cadastre o número na ficha da empresa e ela fica liberada.
   **Vagas de WhatsApp de cada número (desde 23/11/2026):** cada número manda uns **6 WhatsApps por hora** (um a cada
   8 a 12 minutos), no horário de envio da marca e fora do almoço: uns 64 num dia inteiro das 07:30 às 20:00. Várias
   campanhas no mesmo número dividem essas vagas. Por isso:
   - na **Nova campanha** (passo 3), no **Buscar agora** das Empresas novas e na **aprovação** aparece o quadro
     **Vagas de WhatsApp no número**, com quantas vagas livres há hoje e nos próximos dias (vermelho = dia cheio) e,
     na aprovação, até quando cabem os primeiros toques da campanha. O cartão **Hoje** conta só o resto do dia e diz
     de que hora em diante ("a partir das 13:30"): às 12:18, por exemplo, das 64 vagas do dia sobram 37 (da volta do
     almoço às 19:40). As vagas que passam sem uso não voltam: campanha aprovada cedo aproveita mais o dia;
   - ao **aprovar**, o WhatsApp fica no horário marcado se aquela hora ainda tem vaga no número; se não tem, vai para
     a hora mais vazia do dia ou para o próximo dia com vaga, e os toques seguintes da empresa (e o e-mail do mesmo
     toque) andam junto, mantendo o espaço da cadência. O aviso da aprovação diz de que dia a que dia saem os
     primeiros WhatsApps;
   - **de hora em hora**, o WhatsApp que ficou de um dia anterior (o número caiu, o computador ficou desligado) e o
     que está numa hora já lotada do número vão para a próxima vaga. Quem já começou a conversa fica com a vaga; anda
     o primeiro toque de quem ainda não recebeu nada. Ficam como estão a Renovação (tem prazo), os avisos pela API
     oficial e as campanhas com o WhatsApp automático desligado (essas esperam o seu clique);
   - na fila, **cada número tem a sua vez**: o intervalo de 8 a 12 minutos vale para o mesmo número, e números
     diferentes mandam ao mesmo tempo. Quando a fila aperta, a conversa que já começou (o toque seguinte) sai antes do
     primeiro toque de uma empresa nova.
   **Vagas de e-mail (desde 25/11/2026):** o mesmo para os e-mails. A fila manda um e-mail por vez, a cada 3 a 4
   minutos: cabem uns **17 por hora** e, pelo limite de Configurações > Geral > E-mail, **80 por dia**. Esses limites
   são da **marca**: as campanhas de todas as contas de e-mail da marca dividem as vagas (todas usam o mesmo domínio e
   dividem a mesma reputação). Só de segunda a sexta, no horário de envio, fora do almoço e dos feriados de quem envia.
   - ao lado do quadro de WhatsApp aparece o quadro **Vagas de e-mail**, com a conta por onde os seus e-mails saem e
     quantas vagas livres há hoje e nos próximos dias. Hoje já descontando os e-mails que saíram (o limite é do dia);
     como no WhatsApp, o cartão **Hoje** conta só o resto do dia e diz de que hora em diante.
     Sem conta de e-mail, o quadro avisa: os e-mails esperam até você cadastrar a sua em **Contas de e-mail** (ou
     alguém compartilhar uma com você);
   - ao **aprovar**, cada e-mail fica no horário marcado se a hora e o dia ainda têm vaga; se não, vai para a hora mais
     vazia ou para o próximo dia com vaga. Ele nunca passa na frente do WhatsApp do mesmo toque, e dois e-mails para a
     mesma empresa ficam a pelo menos 20 horas um do outro. O aviso da aprovação diz de que dia a que dia saem os
     primeiros e-mails;
   - **de hora em hora**, o e-mail que ficou de um dia anterior e o que está numa hora ou num dia já lotado vão para a
     próxima vaga. Ficam como estão a Renovação (tem prazo), os e-mails de quem ainda não tem conta de e-mail e o
     e-mail atrasado das Empresas novas cuja empresa ainda tem WhatsApp para sair: esse sai logo, sem esperar o
     WhatsApp.
   **Quanto cabe por dia (desde 25/11/2026):** no alto da tela **Campanhas** aparece quantas empresas novas cabem por
   dia no envio automático, somando todas as campanhas da marca. Com a cadência padrão de 4 toques, cada empresa recebe
   4 WhatsApps e 4 e-mails, então cabem por dia as vagas do dia divididas por 4. Exemplo: um número de verdade
   (64 WhatsApps por dia) e o e-mail da marca (80 por dia) dão 64 ÷ 4 = 16 e 80 ÷ 4 = 20; vale o menor: **16 empresas
   novas por dia**, 80 por semana. Clique em **Ver a conta** para ver:
   - os números e as contas de e-mail que contam e quem dispara por cada um (número em modo teste, desconectado ou por
     onde ninguém dispara não conta; cada número que conta soma mais empresas por dia). O segundo número do Admin Master
     passa a contar quando ele o escolhe numa campanha dele ou o compartilha com quem não tem número;
   - a mesma conta com cadências de 2, 3 e 5 toques;
   - quantas campanhas precisam estar em andamento para usar tudo: não há limite de campanhas, mas cada uma manda até
     60 mensagens por dia (WhatsApp e e-mail somados);
   - quanto já está marcado nos próximos 10 dias de envio;
   - num aviso amarelo, quem ainda não tem número de WhatsApp de verdade ou conta de e-mail (os envios dessas pessoas
     esperam).
   O quadro só aparece nas marcas com conta de e-mail cadastrada, para quem cria campanhas. O Admin Master vê o de
   cada marca.
   Empresa com WhatsApp **e** e-mail recebe os dois em cada toque (nas Empresas novas, só o WhatsApp).
5. Quando alguém responde com interesse, a automação para e a resposta aparece em **Oportunidades** (🔥), com o
   resumo, para a equipe toda. Quem estiver livre responde o cliente, clica em **Marcar como atendido** e segue com a
   negociação (veja **Oportunidades** abaixo).
6. Veja em **Inteligência** o que está dando resultado ("O que o sistema aprende", na parte 3).

**E-mail:** as campanhas saem do e-mail @mscertificados.com.br configurado em **Configurações > E-mail**
(e-mail + senha de app do Google + "Enviar e-mail de teste").

**Resposta de robô:** quando quem responde é um robô da empresa (ex.: "Recebemos sua mensagem, aguarde um
momento", menu "digite 1", aviso de ausência), a IA SDR **não responde**, **não cria oportunidade** e a sequência
continua normalmente. Desde 17/11/2026 o sistema reconhece também "X agradece sua mensagem. Não estamos disponíveis
no momento", menus de departamento ("1 - Fiscal, 2 - Pessoal..."), "em breve você será atendido", "você foi removido
do menu por inatividade", pesquisa de satisfação e "este canal é exclusivo para documentos". Uma recusa educada ("Agradecemos
o contato, mas não temos interesse", "...mas não estamos interessados") continua valendo como recusa, e várias mensagens
curtas seguidas de uma pessoa ("Sim", "Bom dia", "Vamos agendar") não viram robô. O nome do atendente em negrito no
começo ("*Gabi:* Boa tarde!") e um "Em que posso ajudar?" sozinho também não contam como robô: na dúvida, a resposta aparece
como oportunidade. Desde 25/12/2026, a pessoa que escreve uma frase de robô ("Você é um chatbot?", "Estou de férias, me
chama em janeiro", "Agradecemos o contato, quanto custa o A1?") também não conta como robô. Quando não dá para ter
certeza, a IA lê a mensagem antes: se for mesmo de um robô, a sequência continua; com a IA desligada, uma pessoa lê. Além
disso, a SDR responde no máximo 1 vez por dia para o mesmo contato, para nunca entrar numa conversa sem fim. Se o mesmo
lead mandar várias mensagens, tudo fica na mesma oportunidade.
De quem **já conversa com a equipe**, a mensagem aparece para quem cuida dele mesmo com uma frase de robô ("Agradecemos o
contato! Pode mandar a proposta"). Só deixa de contar como ele escrevendo de novo a frase automática que se repete igual.

**Minha fila (menu):** mostra os seus disparos num lugar só, em 4 abas. Clicar no **nome da empresa** (ou no nome da
campanha logo abaixo) abre a **campanha** daquele envio, já nas mensagens daquela empresa (em destaque); o mesmo vale
na tela **Envios** e na **Agenda**. Quem não pode abrir aquela campanha vai para a ficha do lead. As abas:
- **Próximos envios:** o que ainda vai sair, separado por dia (Atrasados, Hoje, Amanhã, os próximos dias), pela hora
  marcada. Cada envio mostra a situação em destaque (ex.: "Aguardando seu clique", "WhatsApp em branco",
  "Programado") e o botão certo: **Enviar** ou **Cadastrar WhatsApp**/**Cadastrar e-mail**, quando falta o contato.
  **Atrasado** (desde 30/11/2026) é o envio que passou **mais de 30 minutos da hora marcada** e ainda não saiu, de hoje
  ou de outro dia: ele fica só em **Atrasados**, em vermelho, com a hora que perdeu e há quanto tempo ("atrasado há
  2 h", "atrasado há 3 dias"). O atrasado que o sistema **remarcou** sozinho para a próxima vaga (de hora em hora, por
  feriado de quem envia, ou porque a API oficial recusou e ele tenta de novo mais tarde) continua em Atrasados, com a
  situação **Remarcado**, a hora que perdeu e quando sai agora (ex.: "Era para 27/11 às 10:41 e não saiu: o sistema
  remarcou para hoje às 16:21"). Se ele depende de você (um clique, um WhatsApp ou e-mail em branco), a situação mostra
  o que falta. **Programado** é o que ainda não chegou na hora marcada (ao lado, quando ele sai). Quem remarca um envio
  na **Agenda** escolhe o novo dia: ele deixa de aparecer como atrasado. Os envios remarcados antes de 30/11/2026 não
  guardaram a hora que perderam: aparecem pela hora nova.
  Ao lado de **Programado** e de **Fora do horário** aparece **quando o envio sai sozinho** (ex.: "sai amanhã às
  08:41"): o horário marcado, ou quando completam 20 horas do último WhatsApp (ou e-mail) para a empresa, sempre dentro
  do horário de envio, em dia útil (a Renovação também respeita o horário e os feriados dela). A fila manda um por vez
  em cada número, com alguns minutos entre um e outro: quando muitos ficam livres na mesma hora, alguns saem depois. Envio que espera o
  seu clique não mostra horário.
  **Quantos saem por hora:** logo acima da lista, um quadro por dia (Hoje, Amanhã e os próximos) mostra, hora a hora,
  quantos WhatsApps e quantos e-mails vão sair, pelo horário previsto de cada envio, e o total do dia. Ele segue os
  filtros da tela (pessoa, canal, campanha, período). O que não tem hora para sair (espera o seu clique ou um ajuste,
  como o WhatsApp em branco) aparece embaixo, separado. A fila manda um por vez em cada número, com pausas: numa hora
  cheia, parte sai na hora seguinte (as campanhas aprovadas desde 23/11/2026 já entram nas vagas do número).
  Para achar um envio, use os filtros: **Quando** (todos, atrasados, hoje, amanhã, próximos dias: depois de amanhã),
  **Situação**, a **campanha** e a **busca pelo nome da empresa**. Cada filtro mostra quantos envios há nele, contando
  a fila inteira; a lista mostra até 200 de uma vez, os atrasados primeiro. No **Quando**, cada envio fica em um só
  período: atrasados + hoje + amanhã + próximos dias = todos. **Limpar filtros** volta a mostrar tudo. Se a fila passar
  de 10.000 envios, a tela avisa que está contando só os primeiros.
  **Cancelar:** o botão vermelho **Cancelar** de cada envio tira só aquele envio da fila (ele não sai mais; os outros
  toques da empresa continuam). Com um filtro escolhido aparece também **Cancelar os N envios mostrados**, para
  cancelar de uma vez, por exemplo, todos os atrasados de uma campanha. O sistema pede confirmação antes.
- **Na fila do WhatsApp:** o que está saindo agora, um por vez (mensagens dos últimos 7 dias);
- **Histórico (7 dias):** o que saiu ou falhou, com o erro de quem não saiu. Os botões de **Situação** (Enviada, Lida,
  Não saiu...) contam todos os envios dos 7 dias; a lista mostra os 300 mais novos;
- **Registro dos disparos:** disparos e testes dos últimos 30 dias (a lista mostra os 50 mais novos).

Os números do topo também são atalhos: clique em **Atrasados** para ver só os atrasados, em **Para sair hoje** para
ver os de hoje que ainda estão no horário e em **Não saíram** para ver só o que falhou nos últimos 7 dias. Admin e
gestor podem ver a fila de outra pessoa ou da equipe toda.

**Oportunidades (menu 🔥):** os leads que responderam. O número vermelho ao lado de **Oportunidades** no menu é
quantas oportunidades **novas** esperam atendimento na sua marca (as mesmas da aba **Novas**); os avisos do sininho
ficam em **Avisos (N)**, no canto de cima, à direita. **A equipe toda vê todas as respostas**: ninguém precisa
"assumir" o lead, quem estiver livre atende o cliente na hora. Quando chega uma resposta nova, **todos da equipe
recebem o aviso no sininho** (o aviso por e-mail continua indo só para o responsável pelo lead). Quando alguém atende
ou descarta, o aviso some do sininho de todos. São 4 abas:
- **Novas:** esperam alguém da equipe responder. Ficam separadas por dia (Hoje, Ontem, o dia da semana) e, em cada
  dia, as **quentes vêm primeiro**. Cada cartão mostra há quanto tempo o lead está **esperando** e até quando
  responder: o **prazo é de 2 horas úteis** (horário de envio, de segunda a sexta; uma resposta das 17h30 tem prazo até
  10h do dia útil seguinte). Passou do prazo, fica vermelho. Mostra também a campanha e quem é o dono dela, o canal
  (e por qual número a mensagem saiu), o contato do cliente, o que enviamos, o que o lead respondeu e o que a IA
  entendeu. Se a IA já leu a conversa inteira, o cartão mostra o resumo, as objeções, a próxima ação e uma mensagem
  sugerida. No alto da aba, **O que funciona nas conversas desta marca** traz o que foi aprovado na Inteligência. Botões:
  **Marcar como atendido** (depois de responder o cliente: a resposta sai da lista e a automação do
  lead para; o responsável pelo lead continua o mesmo. Se ele escreveu depois que você abriu a tela, ela mostra a mensagem
  nova antes de tirar da lista; o mesmo vale para o **Descartar**), **Iniciar WhatsApp**, **Ver conversa** (abre a conversa em
  Conversas, pelo número em que ela está; se o cliente conversou pelo número oficial, abre a tela API Oficial) e **Descartar**: para descartar é preciso **escolher o motivo** (sem interesse, já renovou, já tem
  parceiro, resposta de robô, pessoa errada...). O motivo aparece na aba Descartadas e ensina o que ajustar nas
  campanhas.
  **Já renovou:** quando o cliente da Renovação diz que já renovou, descarte com esse motivo: o certificado dele vira
  **Renovado** na tela Renovação e os avisos que faltavam não saem mais. Se o contato tiver mais de um certificado
  ativo, o sistema avisa para marcar na tela Renovação qual foi renovado.
- **Atendidas:** quem atendeu, quando e quanto tempo depois da resposta. **No que deu?** guarda o resultado com um clique
  (Vendeu, Virou parceiro, Renovou, Combinou retorno ou Não quis) e pode ser mudado depois. Também dá para escolher na hora
  de **Marcar como atendido**. Só anota: o parceiro, a venda e o certificado renovado continuam nas telas deles.
  O filtro **No que deu > Falta anotar** mostra as que estão sem resultado.
  **Não quis** encerra essa conversa e cancela o dia que ele tinha pedido para ser chamado; mudar o resultado traz o dia de
  volta (o que já passou, só nos primeiros 7 dias). Se ele escreveu depois da última resposta da equipe, a tela mostra isso e
  pergunta antes.
- **Descartadas:** o que foi descartado. Descartou sem querer? O botão **Voltar para Novas** desfaz.
- **Todas as respostas** (só administrador e gestor): tudo o que os leads responderam, inclusive "sem interesse",
  "pediu para sair" e respostas de robô.

Para achar uma oportunidade, use os filtros: **Quando** (tudo, hoje, ontem, últimos 7 ou 30 dias, mais de 30 dias),
**Tipo** (quentes ou para analisar), **Resposta** (na aba Todas as respostas), **Canal** e a **busca pelo nome da
empresa**. Cada filtro mostra quantas há nele. Com um filtro escolhido aparece **Descartar as N mostradas**, para
descartar de uma vez, por exemplo, todas as "para analisar" de ontem (o sistema pede confirmação; dá para voltar com
elas pela aba Descartadas). Os números do topo mostram quantas esperam, quantas são quentes, quantas passaram do
prazo de 2 horas úteis e o tempo típico até alguém atender. Todos da equipe veem todas as oportunidades; o nome da
empresa só abre a ficha do lead para quem pode ver aquele lead.

**Quem precisa de mim hoje (topo do Dashboard):** a lista de trabalho de cada pessoa, para nenhum interessado ser
esquecido:
- **Respostas quentes** esperando atendimento (de toda a equipe), com o prazo de 2 horas úteis ("responder até
  10:30" ou "fora do prazo há 3 h") e o botão **Marcar como atendido** ali mesmo;
- **Respostas para analisar** (mornas): decidir se insiste ou descarta, com o motivo;
- **Retornos combinados:** o lead pediu para falar nesse dia. A mensagem já vem pronta: **Abrir no WhatsApp** abre a
  conversa com ela escrita, **Já falei** tira da lista e **Adiar** muda o dia. Os dos próximos 7 dias ficam logo abaixo;
- **Escreveram de novo:** leads que a equipe já atende e que mandaram a última mensagem, sem resposta, nos últimos 14 dias.
  **Já respondi** tira da lista;
- **Suas tarefas** de hoje e as atrasadas (reuniões, ligações, follow-ups; os toques das campanhas ficam na Minha fila);
- **Leads esfriando:** os seus, em conversa (respondeu, interessado, assumido, reunião, negociação), sem nada
  acontecer há 7 dias ou mais e sem nada agendado. Cada um tem três botões:
  - **Ver conversa** (só quem tem WhatsApp): abre a conversa. Como nas Oportunidades, se o cliente conversou pelo
    número oficial (API da Meta), abre a tela **API Oficial**; senão, a tela **Conversas**;
  - **Abrir e agendar**: abre a ficha para agendar o próximo passo;
  - **Excluir**: tira o lead da lista marcando como **Perdido**. Abre uma janelinha que explica o que vai acontecer e
    pede o **motivo da perda** (obrigatório); só muda ao clicar em **Marcar como perdido**. O lead sai da lista e do
    funil e os envios automáticos que faltavam param (como em qualquer lead Perdido, só continua um aviso de renovação
    de outro certificado, de que o cliente ainda não foi avisado). **Nada é apagado:** a conversa e o histórico ficam guardados, e
    para desfazer basta mudar o status na ficha do lead. Com o motivo **Opt-out** (pediu para não ser mais
    contatado), o sistema também registra o opt-out e não contata mais. O botão só aparece para quem pode editar
    aquele lead, e cada exclusão fica no **Registro de atividades** (quem, quando e o motivo, sem o nome nem o
    contato do cliente). Para apagar os dados pessoais de vez (pedido LGPD), use **Excluir dados (LGPD)** na ficha
    do lead (administrador e gestor);
- **Parceiros sem venda** há muito tempo.
Quando está tudo em dia, o quadro diz "Tudo em dia".

**Lead perdido precisa de motivo:** para marcar um lead como **Perdido** (na ficha, na mudança em lote, arrastando no
Pipeline ou no **Excluir** dos Leads esfriando) é obrigatório escolher o motivo da perda.

**Disparar campanha (qualquer pessoa da equipe):** na página da campanha ativa, **🚀 Disparar campanha** tem os
botões **Disparar campanha WhatsApp** e **Disparar campanha e-mail**. Eles mandam na hora o toque de hoje de cada
empresa pelo canal escolhido, um por vez, com horário, limites, controle de frequência e opt-out. Quando alguma
não sai, o aviso diz o motivo de cada uma (ex.: "recebeu mensagem há pouco (controle de frequência) (2)"), e o mesmo
fica registrado em **Fila de envios**.

**Número que dispara (só administrador):** no passo 4 da campanha (ou depois, na página da campanha), o
administrador escolhe **"WhatsApp que vai disparar"**. Em "Automático", cada mensagem sai pelo número do responsável
pelo lead. Escolhendo um número, todas as mensagens de WhatsApp da campanha saem por ele (se ele estiver
desconectado, as mensagens esperam e o sininho avisa o responsável pela campanha).

**WhatsApp:** o seu número precisa estar conectado na tela **WhatsApp** (o WhatsApp Leads roda no servidor, sempre
ligado). Na Agenda e na ficha do lead aparece o botão **Enviar pelo WhatsApp conectado** (sai pelo seu número, com
as pausas e o limite das **Regras de envio**), e as respostas dos parceiros chegam sozinhas na IA SDR. O pontinho
colorido ao lado de **WhatsApp** (em Configurações > Comunicação, ou no grupo Operação do menu para quem não vê as
Configurações) mostra se o WhatsApp está conectado.

Configure as categorias em Configurações > **Categorias de parceiros** e o que a IA pode responder em
**Base de conhecimento**. Cada marca cadastra as respostas dela, e a IA só usa as da marca do lead: na marca sem resposta
cadastrada, ela só avisa que a equipe continua o atendimento. Detalhes técnicos: [`docs/ia-sdr.md`](docs/ia-sdr.md).

### Escolher a base de dados (Receita ou lista da CNPJá)

Além da base da Receita, o sistema guarda **listas de empresas** exportadas da CNPJá (arquivo .xlsx), cada uma
separada da Receita. Exemplo: "contabilidades e adm cond PE & MG".

- **Escolher:** em **Nova campanha**, passo 2 ("Onde?"), escolha a **Base de dados**. Com uma lista, dá para pegar
  **Todas as cidades do estado**. Em **Encontrar novos parceiros**, marque a lista em "Fontes de dados".
- **Segmentos:** o sistema separa as empresas da lista pela atividade (contabilidade, administradora de condomínio...).
  As que não se encaixam em nenhum segmento aparecem em **"Da lista, sem segmento definido"**.
- **Importar ou atualizar uma lista:** Configurações > Integrações > **Listas de empresas**: dê o nome e escolha o
  arquivo. Mesmo nome = a lista é atualizada. Só entram empresas **ativas**. Arquivo de até **50 MB** (desde
  04/12/2026; antes eram 4 MB): a lista de 24 MB também entra por aqui e pode levar alguns minutos. O
  `importar_lista.bat` do computador não mexe no sistema na internet (só na cópia deste computador, com `--local`).
- **Esconder a base da Receita:** no mesmo lugar, botão "Esconder a base da Receita". Os usuários passam a ver só as
  listas. Nada é apagado e dá para mostrar de novo.
- **Celular:** a Receita e a CNPJá guardam o celular sem o 9 da frente (ex.: (81) 9888-7777). O sistema coloca o 9
  ((81) 99888-7777) e, na campanha com WhatsApp, usa esse número como o WhatsApp da empresa. Na campanha com
  WhatsApp, as empresas com celular vêm primeiro: as que só têm telefone fixo só entram se faltar empresa com celular.
  Celular informado à Receita nem sempre tem WhatsApp: se a mensagem não chegar, confira o número.
- **Empresa que já estava cadastrada:** a campanha usa o mesmo cadastro (não duplica). Se a empresa veio de outra
  busca (ex.: a base da Receita), ela passa a mostrar a lista em **Origem do lead** e ganha da lista o que faltava
  (celular, e-mail, endereço...). O que já estava preenchido não muda, e o histórico da empresa conta o que mudou.
  Empresa cadastrada à mão ou por indicação continua com a origem dela.

### Empresa que cada usuário representa

Cada usuário pode trabalhar por uma empresa diferente (ex.: MS Certificação Digital, Grupo Certy Certificados).
Em **Minha conta > Empresa que eu represento**, cada pessoa preenche: nome da empresa, site e apresentação curta.
A partir daí, as campanhas, mensagens de WhatsApp, e-mails e a assinatura dessa pessoa falam em nome da empresa
dela (nas campanhas de parceria e na área Empresas novas). Para outra empresa, as mensagens não falam de onde é a
validação (o "presencial em Recife" é da MS).
Quem deixa em branco fala pela **marca da sua empresa** no sistema (Configurações > Marca). Mensagens já enviadas
não mudam; as que ainda vão sair são corrigidas na hora do envio.

### Feriados da cidade de cada pessoa

Nos feriados de quem envia, as campanhas dessa pessoa **não enviam nada** (WhatsApp, e-mail e avisos da Renovação) e a
agenda dela **não oferece horários de reunião**. Valem:
- os **feriados nacionais**, automáticos (com Carnaval, Sexta-feira Santa e Corpus Christi);
- os do **estado** e da **cidade** onde a pessoa trabalha. Os de **todo o Brasil já vêm prontos**: todos os estados e
  os 5.570 municípios (3.838 têm feriado próprio na base, montada com dados públicos de 2024 a 2026).

Como deixar pronto:
1. Cada pessoa informa a **cidade e a UF** em **Minha conta > Onde eu trabalho** (ou o administrador, em
   Configurações > Usuários > Editar). O sistema confere o nome na lista do IBGE e avisa se não achar ("Você quis
   dizer...?").
2. Pronto: os feriados da cidade e do estado dela já valem. Em **Configurações > Feriados** dá para consultar os
   feriados de qualquer cidade e ver, em cada quadro, os que vêm da base.
3. Se faltar ou sobrar algum, acerte no quadro da cidade (uma data por linha): `16/07 Nossa Senhora do Carmo`
   acrescenta (todo ano), `20/11/2026 Ponto facultativo` acrescenta só naquele ano e `-16/07` tira um feriado da base.
   Um feriado nacional não sai. Ao salvar, os toques já marcados para um feriado **mudam sozinhos para o próximo dia de
   envio** de quem envia (e o sistema confere de novo de hora em hora e na hora de enviar).

Cada marca tem os seus acertos. Quem está sem cidade no cadastro segue os feriados do **estado e da cidade da marca**
(Configurações > Marca > "Estado (UF) da marca" e "Cidade da marca"); se a marca também não tiver, só os nacionais (e os
do estado, se a pessoa tiver a UF). A base tem os anos 2024 a 2026: o feriado que caiu no mesmo dia nesses anos vale todo ano; o que mudou de
dia (decreto de um ano só) vale só em 2026. Feriado municipal novo ou mudado por decreto: acrescente no quadro.

### Empresas novas (venda de certificado para empresas recém-abertas)

Menu **Empresas novas**. Todo dia o sistema busca as empresas que acabaram de abrir e monta uma campanha de
**venda** do certificado digital para elas.

**Cada marca tem as suas Empresas novas** (desde 23/12/2026): a busca automática, o horário, os estados, quem fica de
fora, o dono, os canais, a arte, os textos e as empresas encontradas são só da marca. O que uma marca muda não muda nas
outras. A configuração que já existia ficou com a MS; a marca que ainda não configurou começa com a busca automática
**desligada** e sem dono. Fora das marcas, o admin master mexe na da MS. **A conta da CNPJá é uma só:** a chave é a mesma,
todas as marcas gastam os mesmos créditos, e a empresa que já veio para uma marca não vem (nem é cobrada) de novo para
outra.

**Configurar (uma vez):**
1. Crie uma conta em **cnpja.com**, assine um plano (ex.: R$ 39,99/mês, 2.500 créditos) e copie a **Chave de API**.
2. Em **Configurações > Integrações > CNPJá** (só o admin master, uma vez para todas as marcas): cole a chave, clique em
   **Salvar chave** e depois em **Testar a chave** (mostra o saldo e não gasta crédito).
3. Em **Empresas novas**, em cada marca, siga os passos do painel: **1.** ligue a busca automática e escolha o horário;
   **2.** marque os **estados**; **3.** escolha quem fica de fora (listas importadas, MEI); **4.** escolha o **dono**
   das campanhas diárias (uma pessoa da marca: ela assina e envia pelo e-mail/WhatsApp dela) e os **canais**; **5.**
   escolha como enviar (só texto ou com a arte). Clique em **Salvar configuração**.

**Todo dia:** no horário escolhido, o sistema busca as empresas **ativas** abertas desde a última busca (continua
do dia seguinte ao último já buscado, até 2 dias atrás, porque a Receita publica as empresas novas com alguns dias de
atraso; nenhum dia é buscado duas vezes e empresa que já entrou em campanha nunca entra de novo), cadastra
como leads (origem "Empresas novas (CNPJá)") e monta a campanha **"Empresas novas dd/mm – PE"**, que fica
**aguardando aprovação**. Depois de aprovada, **tudo sai sozinho, sem clique**: o e-mail e o WhatsApp entram na fila
e saem cada um no seu horário, um por vez, com as pausas e os limites do número (WhatsApp: 1 a cada 8 a 12 minutos,
6 por hora e 100 por dia por número, só no horário de envio; quem pede SAIR não recebe mais). Ao aprovar,
cada WhatsApp entra numa vaga do número de quem envia, e o que fica de um dia para o outro vai sozinho para a próxima
vaga (veja "Vagas de WhatsApp de cada número"). São 3 toques: dia 1 (boas-vindas + oferta do e-CNPJ), dia 3 (lembrete)
e dia 7 (último contato). As mensagens podem ser editadas na própria tela, e **cada marca tem as suas**: mudar as de uma
não muda as das outras. A IA não responde sozinha esses leads: as respostas vão para **Oportunidades** e o time conversa.

- **Buscar agora:** escolha as datas de abertura (até 7 dias), escolha **quantas empresas buscar** (10, 20, 30, 40,
  50 ou 100; cada 10 gastam 1 crédito) e clique em **Buscar e montar campanha**. A campanha leva **todas** as
  empresas que vierem e puderem entrar: nada pago fica sem uso. O **Máximo de empresas por campanha diária**
  (passo 2) vale só para a busca automática, que pede à CNPJá o dobro desse número e usa esse número.
  Depois do clique, o botão fica desligado, com **Buscando na CNPJá...**, até a busca terminar (um 2º clique não faz
  outra busca paga); o **Testar** também (**Testando...**). Enquanto isso, as outras telas do sistema funcionam
  normalmente (revisão de 04/12/2026). A campanha fica no nome do dono escolhido no passo 4 ou, sem ninguém lá, de quem
  buscou. O admin master, dentro de uma marca sem dono, escolhe ao lado do botão **de quem é a campanha** (uma pessoa da
  marca), antes de gastar os créditos.
- **Testar duas versões da 1ª mensagem** (desde 25/12/2026): em **Mensagens de venda**, no 1º toque. Metade das empresas de cada
  campanha recebe cada versão, e o resultado soma as campanhas (veja "Teste A/B do 1º contato", em "O que o sistema aprende").
- **Muitas empresas de uma vez:** o WhatsApp sai no ritmo do número (uns 6 por hora; o teto de contatos frios por
  dia está desligado desde 17/11/2026). Com 50 ou 100 empresas, leva algumas horas ou dias. O quadro **Vagas de
  WhatsApp no número de quem envia**, embaixo do Buscar agora, mostra quantas vagas livres há hoje e nos próximos dias;
  ao aprovar, o que não cabe vai para o próximo dia com vaga, sem ficar atrasado.
- **Custo:** cada 10 empresas encontradas gastam 1 crédito (a busca por faixas de capital pode gastar alguns a
  mais). Em PE abrem cerca de 380 empresas por dia
  (≈ 1.100 créditos por mês).
- Os celulares que a Receita guarda sem o 9 ganham o 9 na frente (é um palpite: confira antes de enviar).
- Empresas com o mesmo telefone/e-mail (do contador) **não** são juntadas: só o CNPJ conta como repetido.
- Opção para deixar de fora **empresário individual** (inclui os MEIs, que muitas vezes não precisam de e-CNPJ).
- **WhatsApp primeiro, e-mail depois:** empresa com celular recebe os 3 toques **por WhatsApp**, que saem sozinhos
  depois da aprovação (o botão **Enviar** da **Minha fila** ou da campanha só adianta). Se ela também tem e-mail,
  cada toque ganha a versão por **e-mail**, marcada para umas 2 horas depois do WhatsApp (ou o dia seguinte, se não
  couber no horário). O e-mail só sai **depois** que o WhatsApp da empresa saiu; se ela responder no WhatsApp antes,
  o e-mail não sai. Se o WhatsApp travar (atrasado mais de 2 dias, esperando clique, ou sem número), o e-mail sai
  assim mesmo. E o e-mail que ficou **atrasado** (era de um dia que já passou) sai sem esperar o WhatsApp: assim a
  fila de e-mail não fica presa quando o WhatsApp está no limite do dia. Quem não tem celular recebe só por e-mail. Para não mandar e-mail nenhum, desmarque o canal
  **E-mail** no passo 4. As campanhas de **parceiros** da IA SDR também saem sozinhas desde 12/11/2026 (o
  administrador pode desligar em cada campanha).
- **Buscar de novo não gasta à toa:** toda empresa que já veio entra numa lista de exclusão guardada na própria
  CNPJá. Buscando o mesmo dia de novo, a CNPJá só traz (e só cobra) as empresas que ainda não vieram.
- **Atividade:** a busca pega empresas novas de **qualquer atividade** (toda empresa nova pode precisar do e-CNPJ).
- **Maior capital social primeiro:** a busca (no **Buscar agora** e na automática) traz primeiro as empresas de
  **maior capital social**: pede à CNPJá as de R$ 1 milhão ou mais, depois as de R$ 500 mil a R$ 1 milhão, e assim
  por diante, até completar a quantidade. A campanha também começa por elas (entre as que têm celular ou e-mail), e o
  capital aparece na lista das empresas encontradas e nas observações do lead. O botão **Testar** continua pegando
  10 empresas quaisquer daquele dia (1 crédito).
- **Lista de exclusão:** com a opção marcada, quem já está em alguma **lista importada** (Configurações >
  Integrações > Listas) fica de fora. Também ficam de fora: repetidas, leads já em atendimento e quem pediu para sair.
- **Ver as empresas encontradas:** no quadro **"Empresas encontradas na CNPJá"**, clique na busca. A lista mostra
  razão social, CNPJ, **capital social** (do maior para o menor), cidade, data de abertura, **telefone fixo**, **celular**, **e-mails**, atividade e quem ficou
  de fora (e por quê), com o link da campanha.
- **Testar a API:** o botão **Testar (10 empresas · 1 crédito)** busca até 10 empresas abertas **num dia** e só
  mostra a lista. Cada teste olha um dia diferente (ontem, anteontem...), para não vir sempre a mesma lista. Se estiver certa, clique em **Montar a campanha com estas empresas** (não gasta crédito).

### Renovação (aviso de vencimento do certificado para os clientes)

Menu **Renovação**. O sistema avisa os clientes da MS antes de o certificado digital vencer: **30, 15, 5 e 1 dia
antes**, pelo WhatsApp e pelo e-mail. Os clientes vêm do **Relatório de renovação** que vocês exportam do sistema da
certificadora.

**Cada marca tem a sua Renovação** (desde 24/11/2026): a planilha, os clientes, as campanhas e todas as configurações
(dono, número, dias dos avisos, horários, feriados, canais, arte e textos) são só da marca. O que uma marca muda não
muda nas outras, e quem assina os avisos é uma pessoa dela. A campanha automática do dia, por enquanto, roda só para a
MS: nas outras marcas o quadro 4 nem mostra o botão dela, e as campanhas são montadas no quadro 3 (de preferência com
**Montar com todos da planilha**, logo depois de importar).

**Passo a passo:**
1. **Teste primeiro** (quadro **1. Testar os avisos**, ver abaixo): mande os avisos para o seu WhatsApp e confira.
2. Exporte o **Relatório de renovação** (Excel) no sistema da certificadora. Em **Renovação**, no quadro
   **2. Importar a planilha de renovação**, escolha o arquivo e clique em **Importar planilha**. Pode importar de novo sempre que sair um relatório novo: quem já estava é atualizado, sem
   duplicar.
3. No quadro **3. Montar campanha agora** há duas opções, cada uma com o seu botão:
   - **A. Todos da última planilha** (ex.: a planilha de janeiro e fevereiro): importe a planilha e clique em **Montar
     com todos da planilha (N)**. Entram todos os clientes da **última planilha importada** que ainda não estão em
     campanha (a tela mostra de que dia a que dia eles vencem), cada um com os avisos marcados desde já e contados do
     próprio vencimento. Sobras de planilhas antigas ficam para a campanha automática do dia (na MS) ou para a opção B.
   - **B. Só quem vence nos próximos dias** (os dias do 1º aviso, no quadro 4): escolha quantos contatos (10 a 100; vão
     os que vencem primeiro) e clique em **Montar campanha**. Se ninguém estiver nesse prazo, o botão fica apagado e a
     tela diz em que dia entra o próximo cliente.
   Em alguns minutos a campanha fica **aguardando aprovação**. Sem ninguém escolhido no quadro 4 para assinar os avisos,
   quem assina é quem monta. O admin master, dentro de uma marca, escolhe no alto deste quadro **de quem é a campanha**
   (uma pessoa da marca).
4. A campanha que espera aprovação aparece no **topo da tela Renovação**, com o botão verde **APROVAR CAMPANHA**
   (também no quadro **Campanhas de renovação** e na página da campanha). Para conferir as mensagens antes, clique em
   **Ver os avisos**. Depois de aprovar, você volta para a tela Renovação.
   Depois de aprovada, tudo sai sozinho. As campanhas de renovação não aparecem na lista da IA SDR.
5. No quadro **4. Como os avisos saem** (desde 26/11/2026 em blocos: um resumo **Como está hoje** no alto e os blocos
   **Quando os avisos saem**, **Por onde saem e quem assina**, **O que vai junto**, **Quando o cliente toca em "Quero
   renovar"**, **Quem não recebe avisos** e **Campanha automática do dia**), escolha em **Por onde saem e quem assina**
   **quem assina os avisos** (ele assina e os e-mails saem pela conta dele) e o **número de WhatsApp (QR code)** (só o
   administrador escolhe; fica gravado em cada campanha e dá para trocar na página da campanha; com o número oficial
   ligado, o QR fica só de reserva).
   **Número em "MODO TESTE" só simula o envio: a mensagem não chega.** No automático, o sistema usa o número de quem
   assina e nunca um em modo teste quando há um de verdade conectado. Na MS, se quiser, ligue a **campanha
   automática**: todo dia, no horário escolhido, o sistema monta a campanha com quem chegou a 30 dias do vencimento
   (ela também espera a aprovação). Clique em **Salvar configuração**.

**Dias, horário e início (quadro 4, bloco "Quando os avisos saem"):** em **Dias antes do vencimento (os 4 avisos)**
você escreve os 4 dias dos avisos (padrão 30, 15, 5, 1; no piloto de 13/11/2026: **12, 6, 3, 1**); embaixo aparece o
nome de cada aviso com os dias. **Das** e **até as** limitam o horário (hoje: das 10:00 às 18:00). **Começar em** (bloco
"Campanha automática do dia") é o dia em que a campanha automática começa a montar sozinha (no piloto: 01/01/2027).
Valem para as campanhas montadas depois de salvar. Desde 03/12/2026, os dias, o horário e os outros feriados que
estiverem escritos nesse bloco também valem quando você clica em **Montar campanha** (quadro 3) sem clicar antes em
**Salvar configuração**: a campanha usa o que está na tela e eles ficam gravados (antes, a mudança se perdia).

**Só em dia comercial:** os avisos da Renovação só saem **de segunda a sexta, das 10:00 às 18:00** (o horário do quadro
4). Fora disso eles esperam e saem no próximo horário permitido; o WhatsApp para às 17:50, para chegar ao cliente antes
das 18:00. O botão **Disparar** e o **Enviar** da Minha fila também só funcionam nesse horário. Quem vence no
**sábado ou no domingo** recebe o **último aviso na sexta** antes (nunca no fim de semana nem depois do vencimento).

**Feriados:** nos feriados também não sai aviso. Os nacionais já estão incluídos (e também Carnaval, Sexta-feira Santa
e Corpus Christi). Os da cidade ou do estado você escreve em **Outros feriados** (quadro 4): `08/12` vale todo ano e
`08/12/2026` só naquele ano. O aviso que cairia num feriado sai no dia útil antes. Ao salvar um feriado novo, os avisos
já marcados para ele mudam de dia sozinhos (se não couber em outro dia antes do vencimento, aquele aviso é cancelado).

**Pontos de atendimento sem avisos:** a planilha traz o **Ponto** de cada certificado (ex.: MATRIZ, CEASA, GILBERTO
CONTABIL). Para um ponto cujos clientes não devem receber os avisos, escreva o nome dele no quadro 4, bloco **Quem não
recebe avisos**, em **Pontos de atendimento sem avisos** (separados por vírgula; embaixo do campo aparecem os pontos
que vieram nas planilhas), e clique em **Salvar configuração**. Os clientes desse ponto continuam na lista de certificados, com a
situação "Ponto fora dos avisos", mas não entram em nenhuma campanha, nem no "Montar com todos da planilha". Na MS, o
ponto **GILBERTO CONTABIL** está fora dos avisos desde 26/11/2026.

**Piloto de 13/11/2026 a 01/01/2027:** a campanha **"Renovação – piloto"** leva todos os clientes da planilha que vencem
até 31/12, com os avisos já marcados (12, 6, 3 e 1 dia antes, a partir das 10h, WhatsApp com a arte pelo número de
quem assina a Renovação, e-mail ~2 h depois). A partir de 01/01/2027 a campanha automática do dia assume (importe o relatório de
renovação novo antes, para entrarem os clientes de janeiro).

**Como funciona:**
- Entra quem vence até o dia do 1º aviso (ex.: **próximos 12 dias**). Quem já venceu **não recebe aviso**.
- **Dois vencimentos distantes no mesmo contato** (ex.: um certificado vence em 20/11 e outro em 18/12): cada um ganha
  os próprios avisos, na mesma campanha.
- Todas as mensagens terminam com **"Se você já renovou, pode desconsiderar esta mensagem."** (a equipe também avisa
  e o sistema só sabe quem renovou se alguém marcar **Renovado** na lista).
- **Uma mensagem por contato:** se o mesmo WhatsApp aparece em vários certificados (ex.: um grupo de empresas com o
  mesmo telefone), ele recebe **uma** mensagem em cada aviso, com a lista dos certificados (até 5; com mais, um
  resumo: "57 certificados digitais que você acompanha vencem entre..."). Nunca uma mensagem por certificado. Por isso
  o quadro 3 mostra os **certificados** e os **contatos** (ex.: 746 certificados de 593 contatos).
- **Todos os certificados da planilha entram, de CPF e de CNPJ** (desde 26/11/2026): também o cliente que alguém da
  equipe está atendendo, que já respondeu, que está como Perdido ou que já recebe os avisos de outro certificado (por
  exemplo, na campanha piloto). Só fica de fora quem pediu para não receber mensagens (**SAIR**) e quem não tem
  WhatsApp nem e-mail na planilha. O quadro 3 diz quantos ficam de fora e por quê.
- **Datas:** 30, 15, 5 e 1 dia antes do vencimento. Quem entra mais tarde começa pelo aviso que combina com os
  **dias que faltam** (ex.: com 12, 6, 3 e 1 dia, quem vence amanhã recebe só o **Último aviso**, nunca o 1º; faltando
  2 ou 3 dias, o **Faltam poucos dias**). Esse primeiro aviso se apresenta como o 1º ("Olá, Paula! Aqui é Carla,
  do Grupo Certy. Último aviso: ...", com a marca da campanha) e traz a frase do SAIR; depois vêm só os
  seguintes que ainda cabem (nunca em dias seguidos). Aviso que atrasou (número desconectado, fila parada) também sai com o texto dos dias que faltam no
  dia em que sai, com os dias e os textos da marca da campanha, seja quem for que clique em **Enviar**. Os avisos
  repetidos são cancelados sozinhos. Aviso que cairia no sábado ou no domingo vem para a sexta antes;
  quem vence no fim de semana tem o último aviso na sexta (se preciso, o aviso anterior vem um dia antes para caber).
- **WhatsApp primeiro, e-mail depois:** o e-mail de cada aviso sai **no mesmo dia** do WhatsApp, umas 2 horas depois
  dele. Quando o WhatsApp está marcado no fim da tarde e as 2 horas passariam do horário dos avisos, o e-mail sai logo
  depois do WhatsApp, nunca no dia seguinte (desde 26/11/2026; antes ele ia para o dia útil seguinte e, no último aviso,
  às vezes caía no dia do vencimento). Quem não tem celular na planilha recebe só por e-mail. Sem WhatsApp e sem e-mail na planilha, não recebe
  aviso (aparece no filtro **Sem WhatsApp e e-mail**): o contato vem só da planilha.
- **Teto por dia (quando ligado):** com o teto de contatos frios ligado em Configurações > Geral (era 20; desligado
  desde 17/11/2026, e aí os avisos ficam nos dias certos e saem no ritmo de 15 por hora), a campanha espalha os avisos: no máximo 20 WhatsApps de renovação por dia, quem vence antes recebe antes, todo mundo recebe o
  1º aviso e os lembretes entram nas vagas que sobram. Com 100 clientes, os primeiros avisos levam uma semana. Esse
  máximo é **por marca**: cada marca conta só os avisos dela (revisão de 04/12/2026).
- **Renovação antes das Empresas novas:** as duas usam o mesmo número e o mesmo limite. No mesmo dia, a renovação sai
  primeiro (tem prazo). Nos dias cheios de renovação, as Empresas novas esperam.
- **Os mesmos cuidados com o WhatsApp:** uma mensagem a cada 8 a 12 minutos, limite por hora, só no horário de
  envio.
- **SAIR só daquela renovação** (desde 26/11/2026): o 1º aviso termina com *"Se não quiser mais avisos sobre esta
  renovação, é só responder SAIR. Avisaremos de novo só quando outro certificado estiver para vencer."* Quem responde
  SAIR (ou toca em **Parar avisos** no número oficial) deixa de receber os avisos **dos certificados daquele aviso**
  (eles ficam como "Avisos cancelados" na lista), mas continua recebendo os avisos dos certificados que vencerem depois.
  No número QR, o WhatsApp Leads bloqueia o contato na hora do SAIR e o sistema tira o bloqueio em seguida. Quem pediu
  SAIR antes de 26/11/2026 (com a frase antiga, que falava em parar os avisos) continua sem receber nada. O descadastro
  pelo link do e-mail e o SAIR em resposta a outras mensagens (não a um aviso de renovação) continuam parando tudo
  naquela marca (o SAIR no WhatsApp, na marca do número que recebeu).
  O SAIR só conta como resposta ao aviso quando o aviso foi a **última mensagem que saiu pelo mesmo caminho** da
  resposta (revisão de 04/12/2026): SAIR escrito para o número oficial, o último WhatsApp que saiu por ele; SAIR no
  número QR, o último WhatsApp pelos números QR; resposta por e-mail, o último e-mail. O e-mail do aviso não conta para
  o SAIR do WhatsApp, e o SAIR dado a outra mensagem (ex.: Empresas novas) para tudo.
- **Quando o cliente responde:** os avisos seguintes **daquele certificado** param (os dos certificados de que ele
  ainda não foi avisado continuam) e a resposta vai para **Oportunidades** e **Quem precisa de mim hoje**. A IA não responde esses clientes: quem conversa é a equipe. Se ele disser que já renovou, descarte a
  resposta com o motivo **Já renovou**: o certificado vira Renovado sozinho.
- **Pelo número oficial (API da Meta):** dá para mandar os avisos pelo número oficial da empresa, com os botões Quero
  renovar, Já renovei e Parar avisos (veja **API oficial do WhatsApp (Meta)**). Ligue no quadro 4.
- **E-mail em HTML com a marca:** com o módulo liberado para a marca, o quadro 4 mostra o botão **✉️ E-mail em HTML com
  a marca** (vem marcado). Os e-mails dos avisos que vão **sem a arte** (quem tem vários certificados, ou quando a arte
  não fica pronta) saem com o logo e a cor da marca, em **todos** os avisos (quem recebe é cliente, não contato frio).
  Com a arte, continua indo a arte. Marcar ou desmarcar vale também para as campanhas em andamento da sua marca; as das
  outras marcas não mudam.
- **Arte do aviso:** cada aviso vai com a **arte do site** (mscertificados.com.br/interno/aviso-vencimento)
  preenchida com os dados do cliente: e-CNPJ ou e-CPF, A1 ou A3, razão social ou nome, CNPJ ou CPF, a data de
  vencimento e quantos dias faltam. No WhatsApp a arte vai como imagem e o texto como legenda, **para todos os
  clientes**, também quem nunca conversou com a MS (decisão de `<responsável>` em 12/11/2026, ciente do risco maior de bloqueio
  do número). O e-mail do mesmo aviso leva a mesma arte. Quem tem vários certificados recebe a lista no texto, sem a
  arte. Quem desenha a arte é o **WhatsApp Leads**, no servidor, com o **Google Chrome** (instalado pelo
  `instalar_servidor.sh`). Se a arte falhar, o aviso sai só com o texto e a tela Renovação avisa. Mudou a arte no site? Em até 6
  horas os avisos já saem com a arte nova. Para desligar: quadro 4, opção **Arte do aviso junto**.
- **Arte de cada marca (campo "Endereço da arte do aviso", quadro 4):** cada marca tem a sua página da arte, com o
  logo e as cores dela (uma cópia da ferramenta de aviso do site da MS, com os mesmos campos). Quem coloca ou troca o
  endereço é o **administrador master**: entre na marca (Painel master > **Entrar na AR**), abra a Renovação e escreva
  o endereço (começando com https://) no quadro 4; ao salvar, o sistema abre a página e confere se ela tem o desenho da
  arte. Pode ser o endereço da página do site onde a ferramenta aparece, também em site feito no **Wix**: o sistema
  acha a ferramenta dentro da página e guarda o endereço dela. Nas artes das outras marcas, o "FALTAM N DIAS" vai
  numa etiqueta branca no alto, ao lado de "AVISO DE VENCIMENTO".
- **Cada marca com a sua Renovação:** o **dono das campanhas de renovação**, o **número dos disparos** e o resto do
  quadro 4 (dias dos avisos, horários, feriados, canais e arte) são de cada marca, e os textos do quadro 5 também.
  Salvar dentro de uma marca não muda o das outras. O que você liga, desliga ou muda no quadro 4 (a API oficial, o e-mail
  em HTML, os feriados) mexe também nas campanhas que já estão andando, só nas da marca da tela. Fora das marcas, o
  administrador master mexe na Renovação e nas campanhas da MS; o quadro 4 diz de qual marca é a tela. Endereço da arte
  em branco: a MS volta para a arte do site da MS, e as outras marcas mandam os avisos só com o texto. O teste do quadro 1
  já usa a arte da marca em que você está. Nos textos do quadro 5, "da {minha_empresa}" sai com o jeito de cada marca: "da MS Certificação Digital", "do
  Grupo Certy".
- **Testar antes (quadro 1, "Testar os avisos"):** como o teste da IA SDR. Escolha também **por qual número** o teste
  sai (número em modo teste: a tela avisa que não chega de verdade). Escolha um cliente da planilha (ou o
  cliente fictício), o canal (WhatsApp ou e-mail), digite o **seu** WhatsApp ou e-mail, escolha os avisos (só o 1º, um
  deles ou os 4) e deixe marcado **Mandar a arte junto** para receber a arte do site com os dados do cliente. Chega
  com "[TESTE]" no começo, assinado por quem assina as campanhas de renovação e pelo WhatsApp/e-mail dele. Nenhum
  cliente recebe nada e nenhuma campanha muda. A arte do teste de e-mail vem da arte que o WhatsApp Leads (no servidor)
  desenhou no teste de WhatsApp do mesmo cliente: mande primeiro o teste no WhatsApp e, 1 minuto depois, o de e-mail.
- **Achar um cliente:** no quadro **Certificados da planilha**, digite no campo de pesquisa (ao lado do título) uma
  parte do nome do cliente ou do responsável, o CNPJ/CPF, o telefone ou o e-mail e clique em **Buscar**. A busca olha
  **todas as abas** (inclusive renovados, cancelados e vencidos), não liga para acento nem para maiúsculas e aceita o
  número com ou sem pontos e traços. Os botões da linha funcionam ali mesmo, e **Limpar a busca** volta para a aba.
- **Renovou?** Na lista de certificados, clique em **Renovado** (ou **Não vai renovar**): os avisos que ainda não
  saíram param (WhatsApp e e-mail). **Reabrir** desfaz: volta a mandar os avisos que faltam para aquele certificado
  (ou para outro do mesmo cliente que vence perto); sem aviso nenhum para ele, o certificado volta para a fila e entra
  na próxima campanha (revisão de 04/12/2026). Vale também para o certificado que **já venceu** (o cliente
  que renova depois do vencimento): na aba **Vencidos**, os botões **Renovado** e **Não vai renovar** aparecem na
  linha e ele passa para a aba **Renovados e não vão renovar**.
- **Parar os avisos de um cliente** sem dizer se renovou: botão vermelho **Cancelar avisos** na linha dele. Os avisos
  que ainda não saíram param e ele vai para a aba **Avisos cancelados** (**Reabrir** desfaz, como acima).
- **Cancelar a campanha inteira:** botão **Cancelar campanha**, no aviso do topo (campanha esperando aprovação) ou no
  quadro **Campanhas de renovação**. Nenhum aviso dela que ainda não saiu vai sair.
- A data de nascimento que vem no relatório **não é guardada**.

### Intervalo entre os envios automáticos

Nas campanhas automáticas (depois da aprovação), os **e-mails** e as **mensagens de WhatsApp** que saem sozinhos
saem **um de cada vez**, sorteando o tempo a cada envio (nunca todos no mesmo horário): **e-mail, 3 a 4 minutos**
entre um e outro; **WhatsApp, 8 a 12 minutos em cada número** (desde 17/11/2026, quando o WhatsApp restringiu um número
por "envio de spam" depois de 66 mensagens no dia; muda em **Configurações > Geral**). Desde 23/11/2026 o intervalo do
WhatsApp é de cada número: dois números diferentes mandam ao mesmo tempo, e o mesmo número nunca manda dois em menos
de 8 minutos. E-mail e WhatsApp têm cada um o seu intervalo. Os envios feitos por clique de uma pessoa não esperam a fila da Prospecção, mas o WhatsApp Leads também
espera de 3 a 6 minutos entre uma mensagem e outra de cada número (Regras de envio, na tela WhatsApp).
Com mais de uma marca, a vez **reveza**: o próximo envio é da marca que mandou há mais tempo, também nos avisos da
Renovação pelo número oficial. A marca com muitos envios esperando não tira a vez das outras, e a que chegou ao limite
dela, ou está com problema na conta do número oficial, espera sozinha.

### Empresa reservada (travada) com quem fez a campanha

- Quando uma empresa entra na campanha de alguém, ela fica **reservada** para essa pessoa: a campanha de **outro
  usuário da mesma marca não pega essa empresa**. A ficha do lead mostra o selo **"🔒 Reservada para Fulano até
  dd/mm/aaaa"**.
- A reserva vale **60 dias** e **recomeça a contar a cada mudança de status** do lead (Contatado, Respondeu,
  Interessado, Reunião...).
- **Passados 60 dias sem nenhuma mudança de status**, a empresa volta **sozinha** para a base (a conferência roda
  de hora em hora). Se ainda houver campanha mandando mensagens para ela, espera a campanha acabar.
- **Liberar antes:** na ficha do lead, botão **"Liberar para a base"** (quem está com a empresa, ou o
  administrador/gestor). Os envios de campanha pendentes para ela são cancelados.
- Ao voltar para a base, a empresa sai do nome da pessoa. Se ela **nunca respondeu** (Contatado, Aguardando
  resposta ou Perdido por "Sem resposta"), o status volta para **Novo** e outra pessoa pode fazer campanha. Quem
  respondeu, pediu para sair (opt-out) ou disse que não tem interesse **não** volta a ser procurado.
- As empresas que já estavam em campanhas antes desta regra ficaram reservadas para quem criou a campanha mais
  recente delas, contando os 60 dias a partir da criação da campanha.

### Quem assina e envia a campanha

Quem **cria a campanha** assina as mensagens ("Sou Carla, da MS..." e a assinatura do e-mail) e é por **o WhatsApp
e o e-mail dessa pessoa** que elas saem. Uma empresa que já estava com outro vendedor na ficha, mas com quem
ninguém conversou ainda, passa para quem criou a campanha (fica anotado no histórico do lead). Se o outro vendedor
já conversou com ela, ela continua com ele.

Campanhas montadas antes desta regra podem mostrar o aviso **"⚠️ X empresas desta campanha estão com outro
responsável"**. Clique em **"Passar para ... e corrigir as assinaturas"**: as empresas passam para quem criou a
campanha, que passa a assinar as mensagens que ainda vão sair.

Quando uma campanha ou uma empresa passa para outra pessoa, o nome muda nas mensagens que ainda vão sair: nas do
sistema, nas escritas pela IA, nas que a equipe editou, nas dos modelos salvos em Templates e no roteiro das ligações.
Muda onde a pessoa se apresenta ("Aqui é o Carlos, da MS" vira "Aqui é Ana, da MS", sem o "o" ou o "a") e onde ela
assina ("Um abraço, Carlos"). O cliente que também se chama Carlos continua Carlos. Na dúvida, o nome fica como está, e
palavras como "Obrigado" e "Obrigada" também: se a equipe escreveu a mensagem de um jeito diferente, confira na página
da campanha.

**Cada marca só envia pelo que é dela (desde 23/12/2026).** A campanha fala em nome da marca em que foi feita e só sai
por um número de WhatsApp e um e-mail **dessa marca**, seja quem for o dono da campanha. O admin master conta como uma
pessoa da MS. Por isso, quando ele cria uma campanha dentro do Grupo Certy (Painel master > **Entrar na AR**), a tela
pergunta **de quem é a campanha** e mostra as pessoas do Grupo Certy que criam campanhas. A campanha já nasce no nome da
pessoa escolhida: ela assina as mensagens, que saem pelo WhatsApp e pelo e-mail dela. A pergunta aparece:
- na **Nova campanha** e no **Corrigir e montar de novo**, numa tela antes dos passos (para trocar, clique em **Escolher
  outra pessoa**);
- na **Renovação** (quadro 3), se ninguém foi escolhido no quadro 4 para assinar os avisos;
- nas **Empresas novas** (**Buscar agora** e a lista de uma busca), se o passo 4 está sem dono;
- no **Iniciar cadência** de **Leads** e da ficha do lead, e no resultado da **Prospecção**.

A campanha que já está no nome do admin master espera até ter por onde sair. Há três jeitos de resolver:
- **Passar a campanha para uma pessoa da marca (o mais simples):** na página da campanha aparece o quadro **"Passar
  esta campanha para uma pessoa do Grupo Certy"**. Escolha a pessoa e clique em **Passar a campanha**. O nome dela entra
  nas mensagens que ainda vão sair, e tudo sai pelo WhatsApp e pelo e-mail dela. As empresas que estavam com o admin
  master vão junto; as que já estavam com outra pessoa da equipe continuam com ela.
- **Compartilhar com o admin master:** uma pessoa do Grupo Certy compartilha com ele, pelo nome, o número (tela
  WhatsApp) e o e-mail (Contas de e-mail). A campanha continua no nome dele e sai por ali.
- **Ter um número e um e-mail da marca:** o admin master adiciona um número do Grupo Certy em **WhatsApp > Meu
  WhatsApp** (quadro **Adicionar número**) e cadastra um e-mail dentro da marca (**Contas de e-mail**). A campanha
  continua no nome dele e sai por ali.

Enquanto nada disso é feito, os envios esperam, o sininho do admin master diz o que falta, e os quadros de vagas mostram
"Quem envia ainda não tem número de WhatsApp do Grupo Certy". Vale também para a Renovação e para a mensagem mandada pela
ficha de um lead da marca.

**Número em MODO TESTE:** no WhatsApp Leads, o modo teste só **simula** o envio: a mensagem não chega. Por isso a
escolha automática do número (campanhas da IA SDR, Empresas novas e Renovação) **nunca usa um número em modo teste
quando há um número de verdade conectado** (QR code), e no sistema de verdade **nunca usa um número em modo teste**:
sem número de verdade conectado, a mensagem **espera na fila** e a pessoa recebe o aviso para conectar o WhatsApp
(desde 17/11/2026, quando 45 mensagens "saíram" simuladas depois que um número caiu). Nas listas de números ele aparece
como **"MODO TESTE (não chega de verdade)"**, e a página da campanha mostra um aviso vermelho se o número escolhido para ela estiver em modo teste.
(Em 11 e 12/11/2026, 14 mensagens de campanha saíram por números em modo teste e não chegaram.)

### E-mails que não existem

Muitos e-mails da base da Receita estão desatualizados. O sistema tira esses endereços das campanhas sozinho:

- **Antes de enviar**, confere se o domínio do e-mail existe e recebe e-mails (ex.: `contato@contabil-fechada.exemplo.com.br`,
  cujo domínio não existe). Esse e-mail nem sai.
- **Depois de enviar**, a cada 5 minutos lê as mensagens de devolução que chegam na caixa ("Endereço não
  encontrado", "Undeliverable", "Mail delivery failed"). O e-mail daquele lead é marcado como **não existe**.
  Na primeira vez, ele também lê as devoluções dos últimos 60 dias que já estão na caixa.
- Lead marcado: os próximos e-mails da campanha para ele são cancelados, e a ficha mostra o selo vermelho
  **"não existe"** ao lado do e-mail. Se você corrigir o endereço em **Editar**, ele volta a receber.
- Recusa temporária (caixa cheia, servidor da empresa fora do ar) **não** tira o e-mail enquanto o servidor de envio
  ainda está tentando (no Gmail, o aviso "Delivery Status Notification (**Delay**)"). Quando ele **desiste** depois de
  alguns dias ("Delivery Status Notification (**Failure)**"), o e-mail não foi entregue: o lead é marcado ("caixa de
  entrada cheia há dias" ou "o servidor do e-mail não recebe mensagens") e os próximos e-mails para ele são cancelados.
  Recusa por limite de envio ou reputação de quem envia não tira o e-mail (o endereço existe).
- Na página da campanha, o botão **Conferir e-mails** faz a conferência de todos de uma vez.
- **Corrigir e reenviar:** na página da campanha aparece o quadro **"E-mails que não existem"**, com as empresas
  marcadas, o motivo e botões para pesquisar no site, no Google e no Instagram. Digite o e-mail certo e clique em
  **Salvar e reenviar** (ou **Salvar**). A empresa volta para o cronograma: os envios parados voltam, com as datas
  empurradas para hoje em diante (o intervalo entre eles continua igual), e o e-mail que tinha voltado é reenviado
  hoje para o endereço novo. Se o endereço novo também não existir, o sistema avisa e não salva.

Obs.: a conferência do domínio não descobre se uma caixa específica existe (ex.: `fulano@exemplo.com.br`). Isso
só se sabe quando a devolução chega, e aí o sistema tira o e-mail sozinho.

### Consulta Assertiva (telefones, e-mails e sócios por CNPJ, CPF, telefone, e-mail ou nome)

A **Assertiva** encontra telefones (avisando se têm WhatsApp e se estão no cadastro "não perturbe"), e-mails,
endereços e sócios. **Cada marca usa as próprias credenciais e paga as próprias consultas.**

1. **Credenciais (o administrador, uma vez):** em **Configurações > Integrações**, quadro **Assertiva**, cole o
   **Client ID** e o **Client Secret** (portal da Assertiva > Integração > Credenciais), escolha a **finalidade** das
   consultas (para prospecção, "Legítimo interesse") e clique em **Salvar credenciais**. Depois, **Testar as
   credenciais** (não gasta consulta). As credenciais ficam guardadas criptografadas e nunca aparecem na tela. O
   Admin Master configura cada marca depois de "Entrar na AR".
2. **Consultar:** no menu **Consulta Assertiva**, escolha CNPJ, CPF, telefone ou e-mail e digite; ou busque por
   **nome** (com estado e cidade, se quiser). Na ficha do lead com CNPJ, use **Buscar contatos na Assertiva**.
3. **No lead:** no resultado aberto pela ficha, cada telefone, e-mail e sócio tem um botão (**Usar como WhatsApp**,
   **Usar como telefone**, **Usar como e-mail**, **Usar como responsável**). Só entra o que veio da Assertiva, e o
   valor de antes fica no histórico do lead.

**Custos:** cada consulta é cobrada pela Assertiva. A mesma consulta feita pela marca nos últimos **30 dias** aparece
de novo **sem cobrar**; "Consultar de novo" cobra outra. Os resultados ficam guardados 30 dias e depois são apagados
(LGPD). Quem pode consultar: administrador e gestor (o administrador libera para outros em Papéis e permissões,
"Consultar na Assertiva"). Telefone com o selo **não perturbe**: evite usar para prospecção.

### API oficial do WhatsApp (Meta)

O número oficial da empresa na Meta (Plataforma do WhatsApp Business) não tem o risco de bloqueio do QR code, mas a
Meta cobra por mensagem e a primeira mensagem para cada contato precisa ser um **modelo aprovado** por ela. Hoje o
sistema guarda as chaves, testa a conexão, manda uma mensagem de teste e recebe as respostas, o SAIR e a situação das
mensagens (entregue, lida). As campanhas continuam saindo pelos números do QR code até os modelos ficarem prontos.

Como ligar (o administrador da AR; o Admin Master, dentro da AR):
1. **Meta for Developers** (developers.facebook.com/apps) > **Criar app** > caso de uso **Conectar-se com clientes
   pelo WhatsApp** > escolha o portfólio da empresa > **Começar a usar a API** > **Criar uma conta do WhatsApp
   Business**. Não precisa usar o número de teste: o sistema liga o app à conta do WhatsApp sozinho quando você
   salvar o token.
2. **Número**: na mesma tela, **Adicionar número de telefone** (nome de exibição, um número que não esteja em nenhum
   WhatsApp, código por SMS ou ligação). Cadastre também a **forma de pagamento** (Gerenciador do WhatsApp >
   Faturamento): sem ela nenhuma mensagem sai, nem o teste.
3. **Publique o app**: Configurações do app > Básico (ícone, Política de Privacidade do site, categoria) >
   **Publicar**. Sem isso as respostas dos clientes não chegam ao sistema.
4. **Configurações do negócio** > Usuários > **Usuários do sistema** > Adicionar (Admin) > atribua o app e a conta de
   mensagens do número (Contas > Contas de mensagens; controle total) > **Gerar token** (validade "Nunca", permissões `whatsapp_business_messaging`,
   `whatsapp_business_management` e `business_management`). **Não mande o token para ninguém**: ele vai só na tela do
   sistema.
5. No sistema: **Configurações > WhatsApp > API oficial da Meta**. Preencha a Identificação do número de telefone
   (Gerenciador do WhatsApp > Números de telefone > clique no número), o token e
   a chave secreta do app (Meta for Developers > seu app > Configurações do app > Básico) e clique em
   **Salvar e testar**. O ID da conta de mensagens pode ficar em branco: o sistema descobre pelo token (se não achar, a tela diz o que
   fazer). O
   token e a chave ficam guardados protegidos e não aparecem mais na tela; para trocar, cole de novo.
6. **Ativar o número** (número novo): no quadro **Ativar o número na Meta**, digite duas vezes uma senha de 6 números
   e clique em **Ativar o número**. A Meta só aceita esse passo pelo sistema. **Anote a senha num lugar seguro**: o
   sistema não guarda, e a Meta pede essa senha para mudar o número de lugar ou apagá-lo. A Meta aceita até 10
   tentativas a cada 3 dias. Enquanto o número não estiver ativado, a tela avisa e os avisos da Renovação não saem por
   ele.
7. **Webhook**: no Meta for Developers > seu app > WhatsApp > Configuração, cole a **URL de retorno** e o **token de
   verificação** que aparecem na tela do sistema e assine o campo **messages**.
8. **Enviar teste**: mande antes um "oi" do seu celular para o número oficial (a Meta só deixa mandar texto livre
   para quem escreveu nas últimas 24 horas). Depois digite o seu celular e clique em **Enviar teste**: chega uma
   mensagem de teste em texto simples, de graça. O modelo de exemplo "hello_world" da Meta não serve: ele só sai dos
   números de teste dela.

**Foto do perfil do número oficial:** o número oficial não abre no celular, então a foto muda pelo sistema. Em
**Configurações > WhatsApp > API oficial da Meta**, no quadro **Foto do perfil no WhatsApp**, escolha a imagem (JPG ou
PNG, até 5 MB) e clique em **Trocar a foto**. O sistema usa o quadrado do meio da imagem e o WhatsApp mostra a foto num
círculo: deixe o logo no centro, longe dos cantos. A foto que está valendo aparece ao lado do botão; para os clientes,
a nova aparece em alguns minutos.

Quem responder ao número oficial: a resposta aparece no lead (para os próximos toques e avisa a equipe) e quem
mandar SAIR deixa de receber mensagens da marca desse número; o SAIR em resposta a um aviso de renovação que saiu por
esse número para só aquela renovação. Por enquanto, responda pelo app WhatsApp Business do celular.

**Avisos da Renovação pelo número oficial:**
1. Em **Configurações > WhatsApp > API oficial da Meta**, clique em **Enviar os modelos para a Meta aprovar**. São
   dois: o aviso com a arte e o aviso só com o texto, com os botões **Quero renovar**, **Já renovei** e **Parar
   avisos**. A Meta costuma responder em minutos (às vezes em até 24 horas); o sistema confere sozinho de hora em hora.
2. Aprovado, use **Enviar um aviso de exemplo** para ver como chega no seu celular.
3. Na tela **Renovação**, quadro 4, ligue **Enviar o WhatsApp dos avisos pela API oficial da Meta** e salve. Vale também
   para as campanhas de renovação em andamento da sua marca. Para voltar ao número do QR code, é só desligar.

**Onde ver as respostas: menu API Oficial.** O número oficial não abre em celular (ele fica ligado direto na Meta).
Tudo o que ele manda e tudo o que chega nele aparece no menu **API Oficial**, separado das Conversas: a lista das
conversas (a mais recente primeiro, com as mensagens novas em destaque) e, ao clicar, a conversa com os avisos que
saíram (com ✓ enviada, ✓✓ entregue e ✓✓ lida, ou o motivo de não ter sido entregue) e tudo o que o cliente escreveu ou
tocou nos botões, inclusive de quem não é cliente cadastrado. O aviso que foi com a arte mostra a **imagem** em cima do
texto, como no WhatsApp: dá para conferir se saiu certa (nome, certificado, vencimento). Clique na imagem para vê-la
inteira numa aba nova. A imagem fica guardada o mesmo tempo da conversa (12 meses).
As **fotos e figurinhas que os clientes mandam** para o número oficial também aparecem na conversa, com a legenda: o
sistema baixa cada uma da Meta em até 1 minuto ("Imagem: aparece aqui em instantes" enquanto isso). A Meta guarda a
foto só 7 dias; se ela não entregar, a mensagem avisa "a Meta não entregou". Áudio, vídeo e documento ainda não
aparecem aqui (fale com o cliente pelo seu WhatsApp). O número vermelho ao lado de **API Oficial** é quantas
mensagens novas chegaram (some quando alguém abre a conversa). Para responder, fale com o cliente pelo seu WhatsApp ou
por telefone (responder pelo número oficial, de dentro do sistema, é o próximo passo). O item só aparece na marca que
tem a API oficial configurada.

**Quem vê as conversas do número oficial:** ele não precisa ser compartilhado, porque é da empresa, não de uma pessoa.
Todos da equipe da marca com a permissão "Ver as conversas da API oficial do WhatsApp" veem as conversas no menu
**API Oficial** (essa permissão vem ligada em todos os papéis). Em **Configurações > WhatsApp**, o quadro **Número
oficial (API da Meta)** mostra o número e a lista de quem vê. Para tirar alguém: **Configurações > Exceções por
pessoa**.

Como fica: os mesmos dias e horários de sempre, a arte do aviso em cima (quem tem vários certificados recebe a lista
no texto) e sem o limite de 20 por dia do QR code (a Meta cobra por mensagem). Quando o cliente toca em um botão:
**Quero renovar** vira uma oportunidade quente para a equipe; **Já renovei** marca como Renovado só o certificado
daquele aviso: se ele já não está ativo e o cliente tem outro ativo, ou se o cliente tem vários, a equipe confere qual
(a resposta vai para Oportunidades; revisão de 04/12/2026); **Parar avisos** funciona como o SAIR dos avisos: para só
os avisos daquela renovação, e os certificados que vencerem depois continuam recebendo aviso. A arte é desenhada pelo
WhatsApp Leads, no servidor; se ele não responder, o aviso sai só com o texto.

**Calendário para quem quer renovar.** Na tela **Renovação**, quadro 4, ligue **Calendário para quem tocar em "Quero
renovar"** e escolha a **Agenda de quem atende**. Quem tocar em "Quero renovar" recebe na hora, pelo número oficial, o
botão **Escolher o horário**: abre um calendário com os próximos 15 dias (só os dias com horário livre) e a lista de
horários. Ao confirmar:
- o horário vira uma **reunião na Agenda** de quem atende (nunca duas no mesmo horário; se alguém pegou o horário
  antes, o sistema marca o livre mais perto e avisa o cliente);
- o cliente recebe: "Combinado! Nossa equipe vai falar com você na quarta, 25/11, às 10:00 para fazer a sua
  renovação.";
- a equipe recebe o aviso no sininho, e a conversa aparece na tela **API Oficial**.
Os horários livres saem do expediente da pessoa (Configurações > Usuários) e das reuniões que já estão na Agenda dela.
No expediente, um dia com horário diferente vai separado por ponto e vírgula, por exemplo
`seg-qui 08:00-18:00; sex 08:00-17:30` (segunda a quinta das 8h às 18h, sexta das 8h às 17h30).
Para testar no seu celular: mande um "oi" do seu WhatsApp para o número oficial e, em **Configurações > WhatsApp**,
use **Testar o calendário** (a confirmação do teste vem com "[TESTE]" e não marca reunião). A Meta só deixa mandar o
calendário até 24 horas depois do toque do cliente.

## 5. Perfis de acesso

| Perfil | Vê |
|---|---|
| Administrador | Tudo, inclusive Configurações, usuários e todos os números de WhatsApp; as regras de envio do WhatsApp ele só vê (quem muda é o Admin Master) |
| Gestor | O que é dele e o de **quem está abaixo** (funcionários e vendedores), com os indicadores; aprova as campanhas dessas pessoas e configura a Renovação e as Empresas novas (não altera configurações) |
| Funcionário MS | Quase toda a plataforma (prospecção, campanhas, IA, cadências, templates, categorias, conversas); **vê** o que é dele e o dos vendedores, mas só **mexe** no que é dele e no que for compartilhado com ele; não mexe em Configurações |
| Vendedor | Só os próprios leads, campanhas, tarefas e vendas |
| Parceiro | Só o portal: própria carteira, indicações, vendas e comissão. O cliente que ele indica vira uma tarefa para o vendedor dele ou, sem vendedor, para um administrador da marca. O **Vendedor responsável**, na ficha do parceiro, é uma pessoa da marca dele |

**Liberar a Renovação para outra pessoa** (por exemplo, uma vendedora): Configurações > **Exceções por pessoa** >
escolha a pessoa > Permissão **Renovação · Ver a Renovação** (só ver) e, se ela também for importar a planilha e
montar os avisos, **Renovação · Mexer na Renovação** > Regra PERMITIR > Salvar exceção. A Renovação não dá as
Empresas novas (busca paga na CNPJá), que continuam em **IA SDR · Configurar as Empresas novas**.

**Quem está acima vê o que é de quem está abaixo** (pedido de 17/11/2026): Administrador > Gestor > Funcionário >
Vendedor. Colegas do mesmo nível não veem o que é um do outro, e quem está abaixo não vê o que é de quem está acima.
Nas telas com o filtro "de quem" (Campanhas, Minha fila, Leads, Pipeline, Agenda e Dashboard), quem está acima escolhe
uma das pessoas abaixo ou "todos". Essas telas abrem com o que é da própria pessoa ("Só as minhas"); na lista de
**Campanhas**, quando não aparece nenhuma (por exemplo, um usuário novo, que ainda não criou campanha), a tela diz quantas
campanhas a equipe tem e mostra o botão **Ver as campanhas da equipe** (26/11/2026). As **Oportunidades** continuam abertas para a equipe toda (16/11/2026). As telas
**Renovação** e **Empresas novas** (planilha da certificadora e busca paga na CNPJá) são só de quem as configura
(administrador e gestor).

**Nos Leads, ver não é mexer** (revisão de 04/12/2026). Na ficha de um lead que a pessoa só vê (ex.: o funcionário, no
lead de um vendedor), aparece o aviso "Você pode ver este lead, mas não mexer nele" e os botões de mexer somem. Mudar
o status (também no Pipeline), registrar contato, mandar mensagem, converter, opt-out e excluir os dados ficam com o
responsável ou com quem está acima dele. Nas ações em lote da lista, os leads que a pessoa só vê ficam de fora, com
aviso.

Crie usuários em **Configurações > Usuários** (o perfil padrão é Funcionário MS).

**Troca de senha no primeiro login** (pedido de `<responsável>` em 26/11/2026): a senha que o administrador cria para alguém
(**+ Nova pessoa**, ou **Nova senha** em **Editar**) é **provisória**. Logo depois de entrar com ela (e do código do
celular, para administrador e gestor), a pessoa vê a tela **Troque a sua senha** e só abre o sistema depois de criar
uma senha só dela: mínimo 8 caracteres, com letras e números, e diferente da que recebeu. Vale para todos os papéis
(também o parceiro do portal) e todas as marcas, e também para a senha criada pelo `redefinir_senha.bat`. Na lista de
Usuários, quem ainda não trocou aparece com o selo **troca a senha no login**. Quem já usava o sistema não precisa
trocar; quem tinha sido cadastrado e ainda não tinha entrado troca no primeiro login.

**Admin master:** quem criou o sistema (na MS, `<dono do sistema>`) aparece com o selo **admin master**. Só ele cria ou
promove administradores e dá permissões de administração. O cadastro, a senha e o código do celular dele só ele muda; os
dos outros administradores, só ele também. Ninguém muda o próprio papel, a própria equipe nem as próprias permissões.

**Cada marca (AR) vê só o que é dela.** O sistema separa as marcas: hoje a **AR MS Certificados** e o **Grupo Certy**.
Quem é de uma marca vê e mexe só nos leads, campanhas, tarefas, conversas, números de WhatsApp, e-mails, certificados
e relatórios da própria marca, mesmo sendo administrador. A marca de cada pessoa vem da empresa que ela representa
(Minha conta). O admin master vê todas as marcas. Os modelos de mensagem, as cadências e as categorias continuam
iguais para todas.

A mesma empresa pode ser lead de duas marcas, cada uma com o seu responsável e a sua reserva de 60 dias: a campanha, a
busca e o cadastro de uma marca só olham os leads dela e não mexem nos da outra. O aviso **APROVAÇÃO NECESSÁRIA** vai
para os administradores e gestores da marca da campanha; o admin master recebe os da MS, os das campanhas que ele criar e
os da marca que não tem administrador nem gestor ativo.

**Configurações de cada marca:** em **Configurações > Geral** (organizada em grupos: Horário de envio, WhatsApp,
E-mail, Campanhas e IA SDR, Parceria, Acompanhamento, Menu e Avisos e LGPD; chaves de liga/desliga, relógio nos
horários e um botão "Salvar alterações" sempre à vista), o administrador de uma marca muda só as configurações da
própria marca (horários e limites de envio, textos da parceria, regras da IA SDR, prazos). Os prazos valem também no que
o sistema faz sozinho: **Marcar SEM RESPOSTA depois de** conta para os leads da marca (no mínimo 1 dia), e **Alertas de
vencimento**, para os certificados dela. Os da plataforma (proteção dos números de WhatsApp, avisos de problema, módulos
e banco) só o admin master muda. Fora das marcas, ele muda o valor **padrão**, que vale para as marcas sem valor próprio
(menos o WhatsApp dos convites, o link e o texto do programa de parceria, que são só de cada marca); dentro de uma marca,
muda os dela, e os campos com o selo **todas as marcas** mudam para todas. A **Renovação** e as **Empresas novas** são de
cada marca, nas próprias telas; só a conta da CNPJá (a chave, os créditos e a lista das empresas que já vieram) é uma
para todas.

**Painel master** (link "Painel master", só para o admin master): mostra as marcas com os números de cada uma; **Entrar
na AR** pede o motivo (fica registrado) e, até clicar em **Sair da AR** (na faixa amarela do topo) ou por até
**2 horas** (depois volta sozinho para a plataforma; para continuar, entre de novo), mostra só aquela marca, como o
administrador dela vê; **Nova AR** (escreva o nome da empresa: o apelido, que vira o endereço dela, é preenchido
sozinho, sem acento nem espaço; depois de criar, entre na AR e coloque a marca em Configurações > Marca);
**Suspender** (as pessoas da marca não entram até reativar); e os
**módulos de cada marca**. O administrador de uma marca não muda os papéis do sistema, os modelos de mensagem, as
cadências e as categorias que valem para todas: ele cria os da própria marca (pode copiar de um da plataforma).
O admin master muda os papéis do sistema, os modelos de mensagem e as cadências da plataforma **só fora das marcas**:
dentro de uma, um aviso aparece no lugar do botão de salvar (clique em **Sair da AR** e abra de novo). O que ele cria
dentro de uma marca é só dela.
O que o admin master faz dentro de uma marca aparece no histórico dela (Configurações > Logs), marcado como dele.

**A marca de cada empresa nas telas e nas mensagens.** O endereço é um só para todas as marcas. A tela de entrada é
neutra (sem o nome de nenhuma marca); depois de entrar, cada pessoa vê o **nome, o logo, as cores e a fonte da própria
marca**, e as mensagens dela saem em nome da marca. Quem muda: o administrador da marca, em **Configurações > Marca**
(nome nas mensagens, nome curto nas telas, "a" ou "o" antes do nome, apresentação curta, site, domínio do e-mail da
equipe, estado e cidade da marca, cor principal, cor dos detalhes, cor do fundo, fonte e logo). O "a" ou "o" faz as
telas e as mensagens dizerem "da MS" ou "do Grupo Certy". Nos modelos escritos com "MS", cada marca envia com o nome
dela; o nome do cliente não muda, nem o que começa por "MS" ("MS Engenharia Ltda"). O **estado e a cidade da marca**
puxam os feriados de quem ainda não informou a própria cidade; ao salvar, os toques que caíam num feriado dela mudam de
dia. O logo vai no menu
colorido: de preferência a versão branca, em PNG com fundo transparente, até 300 KB. Se o logo veio num fundo branco ou
cinza (JPG) e aparece como um retângulo no menu, marque **"Tirar o fundo liso do logo"** e salve (com o arquivo novo ou,
sem arquivo, para o logo de agora): o fundo some e o logo fica direto na cor do menu. Logo escuro ou colorido pode sumir
no menu sem o fundo: confira em "Como fica" (o menu de cima em miniatura) e, se não gostar, envie o arquivo de novo sem
marcar. Logo comprido (como o do Grupo Certy) fica um pouco mais baixo no menu de cima, para caber. Botões e títulos
usam a cor principal um pouco mais escura quando a original não dá leitura com letra branca. Depois de salvar, as outras
pessoas veem a mudança em até 5 minutos.
O admin master muda o **nome neutro da plataforma** (tela de entrada) em Configurações > Marca, fora das marcas.
Ali também fica o **logo da plataforma**: ele aparece no alto das telas do admin master fora das marcas, no lugar
do nome em texto (a tela de entrada continua só com o nome). Envie a versão branca, em PNG com fundo transparente;
"Tirar o logo" volta o nome em texto. Para a MS foi usado o **símbolo MS** sem o "Certificação Digital": o manual
da marca pede só o símbolo quando o logo fica com menos de 120 px de largura, como na barra de cima.
O e-mail de cada pessoa precisa ser do **domínio da marca** dela (Configurações > Marca); o e-mail principal, as
chaves (CNPJá), a base da Receita e as listas importadas são da plataforma: só o admin master muda.
A arte do aviso de vencimento (Renovação) também é de cada marca: a MS usa a do site dela, e a marca sem o endereço da
arte (quadro 4 da Renovação) manda só o texto.

**Dados de uma marca (LGPD):** para entregar os dados a uma marca, dois cliques em **exportar_ar.bat** no computador
que tem o acesso ao servidor, opção **2 = sistema na internet** (pede o apelido da marca e uma senha; ele entra no
servidor, exporta lá e traz o arquivo fechado para `dados\exportacoes`; mande a senha por outro caminho). Para apagar
uma marca que saiu da plataforma, **apagar_ar.bat**, opção 2, que só funciona depois de exportar no mesmo dia e pede
para digitar o apelido e SIM. As conversas da equipe com o SDR Core (o balão) e as notas às respostas dele não vão no
arquivo, porque são de quem escreveu, e saem quando a marca é apagada. A memória dos leads vai. A AR MS nunca é
apagada por ele. A opção 1 (padrão) usa o banco de teste. Até 04/12/2026 a opção da internet mexia no banco antigo, de
reserva, e não no sistema no ar.

### Configurações organizadas por assunto

Em **Configurações**, um menu à esquerda separa tudo por assunto (no celular, é uma faixa que rola para o lado):
**Empresa** (Geral, Marca, Score dos leads), **Pessoas e acesso** (Usuários, Papéis e permissões, Exceções por pessoa,
Equipes e, para o admin master, Módulos), **Comunicação** (Contas de e-mail, Domínio do e-mail e WhatsApp), **Dados e IA** (Integrações, LGPD e dados,
Categorias de parceiros, Base de conhecimento da IA) e **Segurança** (Registro de atividades).

**Score dos leads:** os pesos e as faixas são de cada marca. **Salvar e recalcular** refaz a nota de todos os leads da
marca; o admin master fora das marcas refaz a de todas, cada lead com os pesos da marca dele.

**Usuários separados por marca:** cada marca tem o seu quadro com as pessoas dela (nome e e-mail, papel, equipe,
situação). **Editar** abre os campos da pessoa logo abaixo da linha; **+ Nova pessoa** cria a pessoa já na marca do
quadro (equipe, parceiro e papel precisam ser da mesma marca). A busca no topo acha a pessoa pelo nome ou e-mail. O
admin master vê todas as marcas (e a plataforma); o administrador de uma marca vê só a dele. O e-mail é único no
sistema todo: se já for de uma pessoa de outra marca, aparece o aviso "Este e-mail já é usado no sistema. Fale com o
suporte da plataforma." (antes dava erro).

### Permissões (Configurações > Pessoas e acesso, só o administrador)

Cada perfil acima é um **papel**. Em **Configurações > Papéis e permissões** (e nos itens ao lado dele) você pode:

1. **Papéis:** ver e mudar o que cada papel pode fazer. As permissões ficam em grupos que abrem e fecham (Painel,
   Leads, IA SDR...), cada um mostrando quantas estão liberadas. Em cada item escolha **Não**, **Só os próprios** (só
   o que é da pessoa), **Só a equipe**, **Eu e quem está abaixo** (o que é da pessoa e o de quem tem papel abaixo do
   dela) ou **Tudo**. Clique em **Salvar permissões do papel**. O Administrador tem sempre tudo.
2. **Novo papel:** clique em **+ Novo papel**, dê um nome (ex.: "Vendedor sênior"), escolha de qual papel copiar e
   ajuste. Depois escolha esse papel para a pessoa em Configurações > Usuários.
3. **Exceções por pessoa:** escolha uma pessoa (a lista separa as marcas) para dar uma exceção só para ela:
   - **PERMITIR** libera algo que o papel não dá (ex.: cobrir as férias de alguém, até uma data);
   - **NEGAR** tira algo do papel (ex.: não exportar planilhas). O NEGAR sempre vence.
   Ao lado aparece o **acesso real** da pessoa: o que ela consegue fazer agora e por quê.
4. **Equipes:** crie equipes (ex.: "Unidade Recife") e escolha a equipe de cada pessoa em Configurações > Usuários.
   Serve para o alcance "Só a equipe" (ex.: um líder que vê os leads do time dele).
5. **Módulos:** ligue ou desligue partes inteiras (Vendas, Agenda, IA SDR, Prospecção, Consulta Assertiva, Conversas,
   IA Comercial, SDR Core, Portal). Desligado some do menu **e fica bloqueado para todos**. Para ligar ou desligar só numa marca,
   o admin master usa **Painel master > Módulos de cada AR** (as outras marcas não mudam). O módulo **E-mail em HTML
   com a marca** não tem menu: ligado, o 2º e-mail em diante das campanhas sai em HTML com a marca; desligado, sai só
   em texto.

Se alguém tentar abrir um lead, parceiro, cliente ou venda de outra pessoa trocando o número no endereço, o sistema
responde "Página não encontrada". Toda mudança de permissão fica no **Registro de atividades**. Quem receber poder de
administrar (usuários, configurações ou permissões) passa a entrar também com o código do celular.

**Verificação em 2 etapas (administrador e gestor):** além da senha, o sistema pede um código de 6 números do
celular.
1. Instale no celular o app **Google Authenticator** ou **Microsoft Authenticator** (grátis).
2. No primeiro login depois da senha, o sistema mostra um QR code: no app, toque em **+** > **Ler código QR** e
   aponte para a tela. Digite o código de 6 números que aparecer.
3. Guarde os **8 códigos de recuperação** que aparecem em seguida (papel ou print fora do celular). Cada um serve
   para entrar uma vez se você perder o celular.
4. Nos próximos logins: senha + o código que o app mostra na hora. Marque "Não pedir o código neste computador por
   30 dias" no computador do trabalho.

**Perdeu ou trocou de celular?** Use um código de recuperação, ou peça ao administrador para clicar em **zerar** na
sua linha em Configurações > Usuários: no próximo login você lê um QR code novo. Se o próprio administrador ficar sem
acesso: `redefinir_senha.bat` (escolha "sistema na internet") cria uma senha nova e desliga o código do celular. Essa
senha também é provisória: depois de entrar, o sistema pede para trocar por uma senha sua.

Como usar o `redefinir_senha.bat` (no computador que baixa as cópias de segurança do sistema; desde 02/12/2026 é o
computador que publica o sistema, porque o da MS quebrou; ele usa o mesmo acesso ao servidor):
1. Dois cliques em `redefinir_senha.bat`, na pasta `prospeccao-parceiros`.
2. Em "Onde?", aperte **Enter** (1 = sistema na internet). O programa entra no servidor do sistema e as perguntas
   seguintes vêm de lá.
3. Digite o número da pessoa na lista e a senha nova duas vezes (a senha não aparece enquanto você digita).
4. Na mensagem "Pronto!", a senha já vale no sistema. Passe a senha à pessoa por um canal seguro.

Se aparecer "Este computador não tem o acesso ao servidor do sistema", use o computador que baixa as cópias de
segurança ou peça ajuda ao suporte. A opção 2 muda só a cópia do sistema que fica neste computador, não o sistema na
internet. (Até 26/11/2026 a opção 1 mudava o banco antigo, de antes da mudança para o servidor, e a senha do sistema
na internet continuava a mesma.)

**Regra da MS: cada usuário tem o seu disparo** (pedido de `<responsável>` em 13/11/2026). Os disparos de uma pessoa nunca
saem pelo WhatsApp ou pelo e-mail de outra pessoa: o **e-mail** sai só pelo do cadastro dela (**Contas de e-mail**); o
**WhatsApp**, pelo número dela ou por um que outra pessoa **compartilhou** com ela. Ser administrador não muda isso.
Sem e-mail ou número, os disparos dela esperam e ela recebe um aviso para cadastrar.

**Cada pessoa com o seu WhatsApp:** em **WhatsApp > Meu WhatsApp** (Configurações > Comunicação, ou o grupo Operação do menu
para quem não vê as Configurações), cada um conecta o próprio número pelo
QR code. A IA SDR manda os WhatsApps dos leads de cada pessoa pelo número dela (ou por um compartilhado com ela);
sem número, as mensagens esperam e a pessoa recebe um aviso para conectar. Em **Conversas**, cada um vê só as conversas do
próprio número e dos números compartilhados com ele (o histórico de um número removido: o dono dele e o administrador). O número oficial da API da Meta aparece na mesma tela, no quadro
**Número oficial (API da Meta)**, e não precisa ser compartilhado (ver "Quem vê as conversas do número oficial").
**Compartilhar um número:** no cartão do número, **Compartilhar este número** → "Toda a equipe" ou escolha as
pessoas. O dono do número, o administrador e o gestor escolhem com quem compartilhar; só o dono e o administrador
conectam, pausam ou desligam. Quem não é o dono não pode se incluir, não pode liberar para toda a equipe e não mexe no
número (ou no e-mail) de um administrador: isso só o dono ou o admin master. **"Toda a equipe" vale só para a equipe
da mesma marca do número**, como no e-mail (revisão de 04/12/2026), e a lista de pessoas só mostra quem é dela: quem é
de outra marca precisa conectar o próprio número ou receber um da marca dele; até lá, os WhatsApps de campanha dele
esperam e ele recebe o aviso.
O que é de uma marca só sai por um número e um e-mail dela (veja "Quem assina e envia a campanha").

**O Admin Master adiciona quantos números quiser** (pedido de 23/12/2026; as outras pessoas têm um cada): em **Meu
WhatsApp**, no quadro **Adicionar número**, ele dá um nome, escolhe de qual marca é o número (dentro de uma marca, é
dela) e clica em **Conectar com QR code**. Não ligue o mesmo WhatsApp em dois cartões: ele mandaria até o dobro, com
mais risco de bloqueio, e uma marca veria as conversas da outra. Os envios do Admin Master saem pelo primeiro número
adicionado que estiver conectado (modo teste não conta), da marca do envio; o principal só entra se nenhum estiver, e os
compartilhados com ele vêm depois. Na campanha dele dá para escolher outro. Os administradores da marca também veem e
cuidam do número e das conversas dele, e o resto da equipe só o usa se for compartilhado. Ao remover um número, as
conversas dele continuam guardadas, só para ler, e não passam para o próximo que for adicionado.

**Cada pessoa com o seu e-mail:** em **Contas de e-mail** (Configurações > Comunicação, ou o item **E-mail** do grupo
Operação do menu para quem não vê as Configurações), cada um pode cadastrar o próprio e-mail @mscertificados.com.br
(com a senha de app do Google, 16 letras) e clicar em **Enviar e-mail de teste**. Os e-mails das campanhas dos leads
de cada pessoa saem pelo e-mail dela, e as respostas chegam na caixa dela (a IA SDR lê todas as caixas marcadas).
Sem e-mail próprio cadastrado, os e-mails dos leads dela saem por um **e-mail que compartilharam com ela** (o dono
da conta, o administrador ou o gestor escolhe com quem compartilhar, no cartão da conta) e as respostas chegam nessa
caixa. Sem nenhum dos dois, os e-mails **esperam** e ela recebe um aviso para cadastrar. O **e-mail principal da MS**
nunca é usado para os disparos de outras pessoas, mesmo compartilhado (ele é do cadastro do administrador dono dele). Os limites de envio por hora e por dia valem
para a marca inteira, somando todas as contas dela.

**Gestor com o domínio da própria empresa:** o gestor (e o administrador) pode cadastrar um e-mail de outro domínio,
por exemplo joao@contabil.exemplo.com.br. Em **Contas de e-mail**:
1. Em **Onde fica este e-mail?**, escolha **Google Workspace** ou **Outro provedor** (Microsoft 365, Hostinger,
   Locaweb, servidor próprio...).
2. Outro provedor: copie do painel do provedor o **servidor de envio (SMTP)** e a porta (quase sempre 587 ou 465) e
   o **servidor de leitura (IMAP)** (porta 993). Digite a senha do e-mail. A tela traz os dados do Microsoft 365 e
   da Hostinger como exemplo. Os dois servidores precisam ser **nomes da internet**: nomes que levam a este servidor
   ou à rede interna são recusados ao salvar e na hora de usar. A leitura das respostas usa só a porta **993** (IMAP
   com SSL). Se o teste da leitura não conecta, a tela mostra o servidor e a porta, sem o motivo técnico (revisão de
   04/12/2026).
3. Clique em **Salvar** e depois em **Enviar e-mail de teste**.
4. Logo abaixo aparece **"O domínio ... está pronto para não cair no spam?"**, com SPF, DKIM e DMARC. O que estiver
   "Falta configurar" traz o passo a passo; quem cuida do domínio faz isso em poucos minutos.

Gmail, Hotmail e Yahoo pessoais não são aceitos (caem no spam e a conta pode ser bloqueada). Outras pessoas só podem
usar outro domínio se o administrador der a permissão **"Enviar pelo próprio domínio"** em Configurações > Exceções por pessoa; tirando a
permissão, a conta para de enviar na hora.

## 6. Problemas comuns

| Mensagem / situação | O que fazer |
|---|---|
| "O Python não foi encontrado" | Instale o Python marcando "Add Python to PATH" e rode `instalar.bat` de novo |
| "O sistema ainda não foi instalado" | Rode `instalar.bat` |
| Esqueci a senha | Outro administrador cria uma senha nova em Configurações > Usuários, ou rode `redefinir_senha.bat` no computador que baixa as cópias de segurança e aperte Enter em "Onde?" (sistema na internet). A senha nova é provisória: depois de entrar, o sistema pede para trocar por uma senha sua |
| "Este computador não tem o acesso ao servidor do sistema" (`redefinir_senha.bat`) | Rode no computador que baixa as cópias de segurança do sistema (ele tem o acesso ao servidor), ou peça ajuda ao suporte. Nada foi mudado |
| "Não consegui entrar no servidor" (`redefinir_senha.bat`) | Confira a internet do computador e rode de novo. Nada foi mudado |
| "Troque a sua senha" logo depois de entrar | Você entrou com a senha que recebeu do administrador (provisória). Crie uma senha só sua: mínimo 8 caracteres, com letras e números, diferente da que recebeu. Até trocar, nenhuma outra tela abre. Para sair sem trocar, clique em "Sair e trocar depois" |
| "Código errado" no login | O código muda a cada 30 segundos: digite o que o app mostra agora. Se sempre der errado, acerte a hora automática do celular |
| Perdi o celular do código | Use um código de recuperação ou peça ao administrador para clicar em "zerar" em Configurações > Usuários |
| "Entrada travada por segurança" | Depois de 5 tentativas erradas seguidas (senha ou código do celular), a entrada fica travada por 15 minutos; a mensagem diz a partir de que horas tentar de novo. A cada erro a tela avisa quantas tentativas restam. Se a pessoa não lembrar a senha, o administrador cria uma nova (Configurações > Usuários; a de um administrador, só o Admin Master). O contato do suporte que aparece na mensagem fica em Configurações > Marca (Admin Master, fora das empresas) |
| "O formulário expirou" | Recarregue a página (F5) e repita |
| Lead da base sem responsável | A Receita não tem sócio-administrador pessoa física para essa empresa: preencha à mão |
| A busca acha poucos escritórios | Importe a **base da Receita Federal** (Configurações > Integrações) |
| O Google recusa mesmo com a senha de app certa | Depois de várias tentativas erradas o Google bloqueia por alguns minutos: espere e teste de novo. Para conferir a senha a partir deste computador: dois cliques em `testar_email_daqui.bat` |
| "Connection unexpectedly closed" ao testar o e-mail | É senha errada: o Google fecha a conexão em vez de avisar. Use a **senha de app** de 16 letras (não a senha normal) |
| "O Google recusou a senha" | Use a **senha de app** (16 letras) da conta de envio, não a senha normal (Configurações > E-mail mostra o passo a passo) |
| E-mails caindo no spam | Configurações > E-mail mostra o que falta no DNS (DKIM e DMARC); comece com poucos e-mails por dia |
| Ver se o e-mail/WhatsApp já foi para o lead | Menu **Envios**, em abas: **Enviados** (tudo o que saiu, separado por dia, com a situação: na fila, enviada, não saiu, respondeu; e os testes da campanha, marcados com 🧪, que vão só para quem testou) e **Próximos envios** (o que ainda vai sair, com o motivo: "atrasado" = passou mais de 30 minutos da hora marcada e ainda não saiu, mostrado com a hora que perdeu, também quando o sistema o remarcou; "Programado" = a hora marcada ainda não chegou). Filtros por período, situação, canal, campanha e nome da empresa: os números contam todos os envios do período, mesmo quando a lista mostra só os 300 mais novos (ou os 200 próximos). No topo, **Aguardando seu clique** mostra o que precisa de um clique hoje; **Na fila** (últimos 90 dias), **Não saíram** e **Respostas** contam todas as campanhas e os dois canais, e o clique abre a lista completa. Na campanha: **Andamento por empresa**. Na ficha do lead: **Envios para este lead** |
| Arquivar ou excluir uma campanha | Na lista de campanhas (ou dentro da campanha): **Arquivar** tira da lista (veja em "Arquivadas"); **Excluir** apaga a campanha e cancela o que estava programado. As empresas continuam em Leads. Cada pessoa vê e mexe só nas próprias campanhas (administrador e gestor veem todas) |
| Não vejo as campanhas da equipe | A lista abre em **Só as minhas**. Clique em **Todas** e escolha **Toda a equipe** no seletor à direita (ou clique em **Ver as campanhas da equipe**, que aparece quando a lista está vazia). As arquivadas ficam em **Arquivadas**, e as da Renovação, na tela **Renovação**. Cada usuário vê só as campanhas da própria marca, e o vendedor só as dele |
| Onde envio os WhatsApps da campanha? | Dentro da campanha aprovada, em **WhatsApp de hoje**: um botão por mensagem, sai pelo seu número |
| "... ainda não conectou um WhatsApp do Grupo Certy" ou "... não tem um e-mail do Grupo Certy" (admin master) | A campanha ou o lead é dessa marca, e o que é de uma marca só sai por um número e um e-mail dela. Na página da campanha, use **Passar esta campanha para uma pessoa do Grupo Certy**. Ou tenha os dois: adicione um número dessa marca em **WhatsApp > Meu WhatsApp** e cadastre um e-mail dentro dela, ou peça para alguém de lá compartilhar os dela com você |
| "Escolha de quem é a campanha: uma pessoa do Grupo Certy" (admin master) | Você está fazendo uma campanha dessa marca, e ela sai pelo WhatsApp e pelo e-mail de uma pessoa de lá. Escolha a pessoa em **De quem é a campanha** e clique de novo. Lista vazia: cadastre alguém da marca em Configurações > Usuários |
| "Nada foi mudado: esta tela tinha sido aberta em outra marca" (Empresas novas, Renovação, Configurações > Geral, Marca, Score, Feriados e quadro da Assertiva, e Permissões > Módulos; admin master) | A sua entrada na marca acabou (2 horas) ou foi trocada em outra aba, e a tela ainda era a de antes. Nada foi gravado, importado, buscado nem enviado. Confira de qual marca é a tela agora e faça de novo. Em Configurações > LGPD e dados o aviso é "Nada foi anonimizado" e, na Nova campanha, "Nada foi criado", pelo mesmo motivo |
| "Escolha quem é o dono das campanhas diárias" (Empresas novas) | A busca automática está ligada, mas ninguém da marca foi escolhido para assinar. Escolha a pessoa no passo 4 e clique em **Salvar configuração** |
| Como testo uma campanha antes de aprovar? | Na campanha, cartão **Testar antes de aprovar**: escolha a campanha e o canal (WhatsApp ou e-mail); as mensagens chegam no SEU e-mail/WhatsApp com "[TESTE]" (o WhatsApp sai pelo número escolhido na campanha ou por um seu, da marca dela). Nenhum lead recebe nada e não conta nos limites |
| "Teste A/B do 1º contato: as duas versões estão iguais no que a campanha envia" | A versão B não mudou nada do que sai: por exemplo, só o e-mail é diferente e a campanha vai só por WhatsApp. Mude o texto do canal que está marcado, ou desligue o teste |
| O teste A/B do 1º contato não diz qual versão é a melhor | Faltam empresas (30 de cada lado, no mínimo) ou os 7 dias para responder, ou as duas trazem quase o mesmo resultado. As próximas campanhas com as mesmas duas versões somam: não mude nenhuma palavra |
| Testei e o e-mail chegou só em texto. O HTML não funciona? | Funciona: o **1º e-mail** sai só em texto (com a arte "do 2º toque em diante" e com o e-mail com a marca). No teste, escolha **Todos os 4 toques**: o 1º chega em texto e os outros com a arte. A tela do teste avisa isso. Se a campanha foi criada com o **Visual** em "Só texto (sem visual)", nenhum e-mail leva a arte (só o e-mail com a marca, se estiver ligado) |
| A campanha tem empresas sem WhatsApp. O que faço? | Empresas que só têm telefone fixo entram na campanha também. No cartão **Pesquisar WhatsApp** da campanha, clique em Google/Instagram, ache o número e salve: as mensagens passam a ir para ele |
| A campanha tem mensagem de WhatsApp e de e-mail? | Sim. Cada toque tem os dois modelos lado a lado. Se achar o e-mail (ou o WhatsApp) da empresa, clique em **Enviar este toque por e-mail/WhatsApp** |
| Onde vejo os modelos de cada segmento? | Em **Cadências > Templates de mensagem**, escolha o segmento. São 15 por segmento (8 de WhatsApp e 7 de e-mail); dá para editar. No lead, aparecem os do segmento dele |
| Dá para pesquisar empresas por CNAE? | Sim. Em **Prospecção**, abra **Pesquisar por CNAE**, marque (ex.: 6319-4/00) ou digite os códigos. Ao lado aparece quantas empresas há na base |
| Campanhas repetindo as mesmas empresas | Não acontece mais: cada campanha pula as empresas que já estão em outra campanha ativa (ou já contatadas) e busca mais fundo na base. Cancelar uma campanha libera as empresas dela |
| Campanha com "erro" ao montar | Leia o motivo na campanha e clique em **Corrigir e montar de novo**: a tela abre com tudo o que foi escolhido; troque o que precisar e clique em **Montar a campanha de novo** (é a mesma campanha, não cria outra). Região sem empresas: confira cidade/bairro e estado (bairro funciona, ex.: "Boa Viagem" / PE) e a base (uma lista importada só tem as empresas dos estados dela). Uma empresa com site quebrado não para mais a campanha: ela segue com os dados da Receita |
| A campanha não manda e-mails sozinha | Configure o SMTP no `.env` e confira em Configurações se "fila envia e-mails sozinha" = 1; o envio só acontece em dias úteis, no horário configurado |
| "APROVAÇÃO NECESSÁRIA" não some | Clique em APROVAR CAMPANHA (qualquer pessoa da equipe pode aprovar) |
| Nenhum horário para reunião | Confira o expediente da pessoa em Configurações > Usuários (nos feriados da cidade dela não há horários) |
| Um toque mudou de dia sozinho | Caía num feriado de quem envia (nacional ou da cidade, em Configurações > Feriados): foi para o próximo dia de envio |
| "Os servidores do OpenStreetMap estão ocupados" | Tente de novo em alguns minutos ou use a base da Receita |
| "O limite diário... foi atingido" | Continue amanhã ou aumente o limite em Configurações |
| "Já houve uma mensagem para este lead há menos de 20 horas" | Controle de frequência: contate amanhã |
| "Este número já fez 20 contatos frios hoje" | Proteção contra bloqueio: o resto sai amanhã (ou por outro número). O teto fica em Configurações > Geral |
| "Este número está com os contatos frios pausados até amanhã" | 3 pessoas pediram para sair hoje: revise o texto e a lista da campanha. Amanhã volta sozinho |
| A **Memória do lead** está vazia | A IA lê uns 5 minutos depois que o lead escreve, até 40 conversas por dia em cada marca, e só com o SDR Core ligado. Na ficha, clique em **Ler a conversa agora**: se não der, a tela diz por quê. Quem já é parceiro só é lido quando alguém pede |
| Nada aparece em **Para decidir** (Inteligência) | É normal com poucos envios: ali só entra a diferença que dificilmente é sorte. **O que ainda não dá para saber** mostra quanto falta de cada lado. Para haver o que comparar, use duas opções (de pergunta, tom ou cadência) no mesmo período, em mais de uma campanha |
| "Aguardando: o toque anterior desta empresa ainda não saiu" | O toque anterior da empresa está parado (atrasado mais de 2 dias ou sem WhatsApp). Envie o anterior na Minha fila ou cancele-o: os próximos voltam a sair sozinhos |
| "Nenhum cliente para avisar agora" (Renovação) | Ninguém com certificado vencendo nos próximos 30 dias fora de campanha. Importe o relatório de renovação mais recente |
| "Não achei a coluna Vencimento na planilha" | O arquivo não é o Relatório de renovação. Exporte de novo no sistema da certificadora e importe o .xlsx |
| "Avisos saíram sem a arte" (Renovação) | O WhatsApp Leads (no servidor) não conseguiu desenhar a arte. Avise quem cuida do sistema: o motivo aparece em `journalctl -u whatsapp-leads` (o **Google Chrome** do servidor é instalado pelo `instalar_servidor.sh`) |
| Cliente da Renovação "Sem WhatsApp e sem e-mail" | A planilha não tem celular nem e-mail dele. Corrija o cadastro no sistema da certificadora e importe o relatório de novo |
| "Sai sozinho depois do WhatsApp desta empresa" | Empresas novas: o e-mail espera o WhatsApp da mesma empresa sair primeiro (o WhatsApp tem prioridade). Não precisa fazer nada |
| E-mail "[Prospecção] ⚠️ ..." | Aviso automático de problema: o próprio e-mail diz o que fazer. Quando resolver, chega o "✅ Resolvido" |
| (site na internet) "O WhatsApp Leads não está respondendo" ou o selo "WhatsApp Leads fora do ar" | O WhatsApp Leads do servidor não está respondendo: avise quem cuida do sistema (no servidor: `systemctl status whatsapp-leads`). A conferência diária do servidor (07:15) também tenta religar. Não abra o WhatsApp Leads em outro computador |
| (site na internet) Campanha ou busca parada em "Na fila" | Espere 1 minuto. Se continuar, avise quem cuida do sistema: o relógio do servidor (`prospeccao-relogio`) pode estar parado (veja **Configurações > Integrações > Relógio das filas**) |
| A IA não escreve as mensagens | Sem a chave da IA, o sistema usa os templates. Veja `docs/configuracao.md` |
| O balão não deixa escrever ("Toque numa opção acima") | A IA do SDR Core está desligada: as opções prontas funcionam, e o admin master liga as perguntas escritas em Configurações > Integrações |
| "A marca já fez as 300 perguntas deste mês" ou "Você já fez as 30 perguntas de hoje" (balão) | É o limite de perguntas para a IA, que são pagas. As opções prontas continuam; o admin master aumenta o limite em Análise > SDR Core > Configurar o agente |
| "A IA está indisponível agora" (balão) | Em geral, acabaram os créditos ou o limite de gasto da conta da Anthropic, ou a chave venceu. O admin master confere em platform.claude.com e em Configurações > Integrações, e recebe um e-mail quando isso se repete |
| O balão não aparece | O módulo está desligado na marca (Painel master > Módulos de cada AR), ou a pessoa não tem a permissão "Usar o SDR Core". No celular, ele não aparece dentro da tela Conversas, para não cobrir o botão de enviar |

**Seus dados ficam na pasta `dados/`. Não apague essa pasta.** Faça cópia dela de vez em quando (backup).

**Cópia de segurança do sistema na internet:** é feita no **servidor**, todo dia às **06:10** (Prospecção) e às
**06:30** (WhatsApp Leads), **criptografada** (ninguém abre sem a senha) e **aberta e conferida** logo depois de
feita; o servidor guarda as 14 mais novas. O computador que publica o sistema **baixa** as cópias do dia (de hora em
hora, a partir das 08:15) para `dados\backups` e para o Google Drive (`Meu Drive\Backup Sistema MS`). Detalhes em
[`docs/migracao-hostinger.md`](docs/migracao-hostinger.md), "Cópias fora do servidor".
- **A senha das cópias** fica no servidor e precisa estar guardada também **fora dele** (gerenciador de senhas,
  cofre ou papel guardado): sem ela, nenhuma cópia abre (nem as chaves do servidor). Não mande essa senha por e-mail
  nem WhatsApp.
- **As chaves do servidor vão junto** (desde 05/12/2026): a cópia da Prospecção leva também
  `chaves_AAAA-MM-DD.cripto`, com a mesma senha. São essas chaves que abrem as senhas das contas de e-mail, os tokens
  da Meta e da Assertiva, as chaves Pix e o 2 etapas guardados no sistema, e que fazem valer os links de descadastro
  dos e-mails já enviados: sem elas, a cópia não serviria num servidor novo. Como a senha das cópias passa a abrir
  também essas chaves, guarde-a com ainda mais cuidado. Servidor perdido:
  [`docs/migracao-hostinger.md`](docs/migracao-hostinger.md), item "Servidor novo".
- **Onde ver:** em **Configurações > Integrações** (Admin Master), a linha da cópia mostra a última cópia e a última
  vez que ela foi para o Google Drive (selo vermelho **parada há mais de 3 dias e meio**). Uma cópia que chegou pela metade
  (internet caiu, computador desligado no meio) não vai para o Drive: é baixada de novo na vez seguinte.
- Cópia atrasada: a conferência diária do servidor (07:15) e os avisos por e-mail avisam. A conferência diária também
  avisa por e-mail quando as cópias ficam mais de 3 dias e meio (84 h) sem ir para o Google Drive (o computador que baixa está
  desligado ou com erro). O prazo é longo de propósito: o computador costuma ficar desligado no fim de semana.
- **Cópia na hora** (antes de uma mudança arriscada): peça a quem cuida do sistema (no servidor:
  `systemctl start prospeccao-copia`). O `fazer_backup.bat` do computador não faz mais cópia: até 04/12/2026 ele
  copiava o banco antigo, de reserva, e não o sistema no ar.
- **Voltar uma cópia** (só em emergência: dados apagados por engano): dois cliques em `restaurar_backup.bat`, no
  computador que tem o acesso ao servidor, opção **1 = sistema na internet**. Ele entra no servidor, para o site, o
  relógio, o WhatsApp Leads e a cópia automática das 06:10, mostra as cópias de lá e, depois de você digitar SIM,
  **apaga o que está hoje no sistema** e coloca a cópia escolhida; no fim religa tudo, **menos os envios automáticos
  (o relógio)**, que ficam desligados de propósito, mesmo com a cópia inteira (desde 05/12/2026). A opção 2 volta a
  cópia só no banco deste computador (`dados/banco.db`), para olhar uma cópia antiga sem mexer no sistema no ar.
  **Por que o relógio fica desligado:** o que saiu depois da cópia (e-mails e WhatsApps) não está nela; as tarefas
  voltam como pendentes, e o relógio religado mandaria tudo de novo para os leads. A tela final mostra a hora da
  cópia: cancele na **Minha fila** (e em Envios, nos próximos) o que já tinha saído depois dessa hora (os WhatsApps
  aparecem nas Conversas; os e-mails, na caixa de enviados) e só então peça a quem cuida do sistema para religar
  (`systemctl enable --now prospeccao-relogio.timer`, o comando aparece na tela). Não precisa mais desligar o relógio
  antes: o roteiro desliga sozinho.
  Se a volta parar no meio (erro, Ctrl+C, a conexão caiu), o banco pode ter ficado pela metade: volte uma cópia
  inteira. Se der erro **antes** de começar a apagar (senha errada, disco cheio ao abrir a cópia), a tela diz que
  nada foi mudado no banco, e tudo volta como estava, o relógio também. Se a cópia automática das 06:10 estiver
  sendo feita (leva alguns minutos), ele nem começa: espere e tente de novo. Passo a passo em
  [`docs/migracao-hostinger.md`](docs/migracao-hostinger.md), item "Voltar uma cópia".

**Avisos por e-mail quando algo para:** o sistema confere tudo a cada 5 minutos e manda um e-mail para os
administradores quando: o WhatsApp Leads (que roda no servidor desde 18/11/2026) para de responder (mais de 15
minutos), um número de WhatsApp em uso fica desconectado (mais de 15 minutos), os e-mails da fila não saem (também
quando a caixa de envio recusa os e-mails das campanhas por mais de 1 hora, por exemplo com a senha de app trocada ou
a conta bloqueada), uma rotina dá erro 3 vezes seguidas, o banco chega a 80% do **Tamanho máximo do banco**
(Configurações > Geral > Avisos e LGPD; padrão 10000 MB), o backup fica dias sem ser feito ou o agendador fica parado
(o aviso chega quando ele volta).
- **WhatsApp Leads parado:** o aviso ("WhatsApp parado: o WhatsApp Leads não responde") manda avisar quem cuida do
  sistema, para conferir o serviço `whatsapp-leads` no servidor. Não abra o WhatsApp Leads num computador: dois
  ligados disputam os mesmos números.
- **WhatsApp Leads perto de vencer:** o WhatsApp recusa as versões antigas do WhatsApp Leads, como na noite de
  21/12/2026, em que dois números pararam. Umas 3 semanas antes da data estimada sai o aviso "O WhatsApp Leads precisa
  ser atualizado até ...", só para a MS (o Admin Master e os administradores da AR MS), com um lembrete por semana. Até
  lá tudo deve continuar funcionando, mas a data é uma estimativa: peça logo a atualização a quem cuida do sistema, para
  ela estar no ar antes desse dia. Se a data chegar, ou se o WhatsApp recusar a versão antes dela, o título passa a
  dizer "agora": os números podem parar a qualquer hora, e a atualização é urgente.
- **Caixa de e-mail recusando:** o aviso da caixa de uma pessoa vai para os administradores da marca dela (e para a
  plataforma); o da caixa principal, só para a plataforma.
- **Erro repetido numa fila de envio** (e-mail, WhatsApp, API oficial ou calendário da Renovação): o aviso diz de qual
  marca é e vai também para os administradores dela. As outras marcas continuam enviando, e a mensagem que deu erro tenta
  de novo sozinha, depois das outras. O calendário da Renovação e a confirmação do horário tentam até 3 vezes: se não
  saírem, fale com o cliente, que já está em **Oportunidades**.
- **Tamanho máximo do banco:** se a tela mostrar **500** (valor antigo do plano grátis do Supabase, que ficou gravado
  onde a tela já foi salva), troque para **10000** e salve: com 500, o aviso de banco cheio sai cedo demais.
- **Assinador MS:** também confere o **servidor de licenças do Assinador MS** (desde 26/11/2026): se ele não
  responder em duas conferências seguidas (uns 10 minutos), o aviso vai só para a MS (o Admin Master e os
  administradores da AR MS), nunca para as outras marcas. Enquanto ele estiver fora, quem já entrou no Assinador
  continua assinando por até 72 horas, mas ninguém consegue entrar na conta nem renovar a licença.
- **Relógio das filas:** quem chama o sistema a cada minuto é o relógio do servidor (`prospeccao-relogio`; o relógio
  de reserva do computador está desligado desde 02/12/2026). Em **Configurações > Integrações** (Admin Master), a
  linha "Relógio das filas" mostra a última rodada (selo vermelho **parado há mais de 30 min**). Com o relógio parado,
  os avisos de dentro do sistema também param (eles rodam junto com o relógio): quem avisa é o **vigia do GitHub**,
  porque o `/api/saude` passa a responder 503 (revisão de 05/12/2026).

Vem um lembrete a cada 12 horas (o do WhatsApp Leads perto de vencer, por semana) enquanto o problema durar e outro
e-mail quando volta ao normal. O aviso também aparece no sino. Quem recebe: os administradores, ou a lista em
**Configurações > Geral > Avisos e LGPD > "Quem recebe os avisos de problema"**. Para testar: **Configurações >
Integrações > Mandar e-mail de teste do aviso**. Quem é de uma marca vê ali só os administradores da marca dele, e o
e-mail de teste vai só para eles.

Testes automáticos: dois cliques em `testar.bat` (não mexe nos seus dados).

Documentação técnica: pasta [`docs/`](docs/README.md).
