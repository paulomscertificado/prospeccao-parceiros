# White label: várias ARs (marcas) na mesma plataforma

Plano completo (diagnóstico, arquitetura, regras de acesso, fluxo de navegação e as 7 fases com portão): documento
"Plataforma White Label – Diagnóstico e Arquitetura" (https://claude.ai/artifact/5hJjyDGvMam8aEADVQpNKq).
O dono da plataforma e Admin Master é `<dono do sistema>` (`Usuario.master`).

| Fase | O quê | Portão (só segue quando) | Situação |
|---|---|---|---|
| 0 | Vercel Pro, Supabase Pro, relógio das filas na nuvem, ambiente de teste | 7 dias seguidos sem a reserva do computador | Código do relógio publicado (`app/relogio.py`); planos esperando o cartão |
| 1 | A AR entra nos dados (`tenants` + `tenant_id`) | nenhuma linha sem AR, contagens iguais, nenhuma ligação cruzando ARs | **Concluída em 14/11/2026**: ensaio no banco de teste e aplicação na nuvem com a conferência OK (leads: 1.387 na AR MS, 111 no Grupo Certy); linhas novas de hora em hora |
| 2 | Isolamento obrigatório (filtro, porteiro com AR, RLS, testes nas 178 rotas) | nenhuma rota abre registro de outra AR | **Parte 1 (isolamento dos dados) no ar desde 14/11/2026**; **parte 2 (configurações por AR) no ar desde 14/11/2026**; RLS, `NOT NULL` e índices adiados (ver abaixo) |
| 3 | Permissões por AR e painel /master | admin de uma AR não alcança outra nem o /master | **No ar desde 14/11/2026** (painel /master, o que é da plataforma só o master muda, módulos por AR); admins das ARs promovidos em 14/11/2026 |
| 4 | WhatsApp, e-mail e filas por AR | uma AR parada não atrasa as outras | **Fila justa e avisos por AR no ar desde 14/11/2026**; WhatsApp Leads: no servidor central desde 17/11/2026 (o mesmo do sistema, um só para todas as ARs) |
| 5 | Marca (white label) | nenhuma tela ou mensagem mostra a MS em outra AR | **No ar desde 14/11/2026**: um endereço para todas (tela de entrada neutra), marca de cada AR nas telas e nas mensagens; marca do Grupo Certy gravada pelo manual, logo sem o fundo desde 16/11/2026; nome e domínio da plataforma depois |
| 6 | Auditoria, LGPD e planos | exportar e apagar uma AR de teste sem tocar nas outras | **Auditoria e LGPD no ar desde 14/11/2026** (quem agiu como quem; exportar e apagar uma AR, ensaiados no banco de teste); planos e cobrança depois da validação (decidido em 14/11/2026) |

Os planos pagos são obrigatórios antes da Fase 3 (a primeira AR nova): o Hobby da Vercel não permite uso comercial
e o banco grátis tem 500 MB. **Desde a virada de 17/11/2026 o sistema roda no servidor da Hostinger** (site e banco;
a Vercel só redireciona e o Supabase fica de reserva até a etapa 4): o aviso dos planos pagos saiu da tela Nova AR
em 23/11/2026.

## Fase 1: a AR entra nos dados

**Banco.** Tabela nova `tenants` (slug, nome, CNPJ, situação, plano) e a coluna `tenant_id` (modelos.`DaAR`) em
36 das 41 tabelas. Ficam sem coluna: `base_receita`, `bases_dados` e `bases_empresas` (listas da CNPJá: da
plataforma, todas as ARs usam — decisão de 13/11/2026), `categorias` e `travas`. A coluna nasce vazia e sem índice
(a publicação a cria com `banco.migrar_colunas`); índices, `NOT NULL` e chaves compostas ficam para a Fase 2.

**ARs de hoje.** `ms` (AR MS Certificados) e `grupo-certy` (Grupo Certy), criadas por `ars.garantir_ars`.
A AR de cada pessoa vem da empresa representada (`empresa_nome` com "Certy" ou e-mail `@grupocerty`): Grupo Certy;
senão, MS. O Admin Master fica sem AR (é da plataforma).

**Regras** (`app/ars.py`, só preenchem o que está vazio):

| Tabela | AR |
|---|---|
| leads | a do vendedor; do Admin Master → decisão `do_master`; sem vendedor → decisão `sem_dono` |
| historico, oportunidades | a do lead |
| campanhas | Renovação → MS (planilha da MS); senão a de quem criou (Master → `do_master`) |
| tarefas, mensagens | a do lead; senão a da campanha (ou certificado, cliente, pessoa) |
| certificados | a da campanha ou do lead; senão MS |
| conexoes_whatsapp, contas_email | a do dono; a principal → MS |
| mensagens_whatsapp, ponte_whatsapp | a do número por onde passou (`conexao`); número desconhecido → MS |
| contatos_whatsapp | a da última conversa com o telefone |
| buscas, buscas_cnpja (+ empresas), visuais (+ arquivos), artes_aviso, comandos, trabalhos | a do dono ou da campanha/busca de origem |
| equipes | a dos membros; papéis criados na tela → MS; os 5 papéis do sistema ficam vazios (modelo) |
| notificacoes, logs, excecoes_permissao | a da pessoa; as do Admin Master ficam vazias |
| base_conhecimento, produtos | MS |
| templates, cadencias, passos_cadencia, configuracoes | vazias = da plataforma (a cópia por AR é da Fase 2) |

Decididas em 14/11/2026 (`ars.PADRAO`): os leads e as campanhas do Admin Master vão para a AR MS, e os leads sem dono
também. Para outra escolha numa AR futura: `--master=` e `--sem-dono=` no `migrar_ar.py`.

**Conferência** (`ars.conferir`, o portão): nenhuma linha sem AR nas tabelas obrigatórias (vazio só onde é
permitido: Admin Master, papel do sistema) e nenhuma ligação cruzando ARs (`ars.LIGACOES`: histórico → lead, tarefa →
campanha, campanha → quem criou...). Uma ligação cruzada aponta dado a corrigir à mão antes da Fase 2.

**Como rodar** (sempre primeiro no teste):
1. Banco de teste: projeto grátis no Supabase; `salvar_banco_teste.bat` guarda o endereço em
   `dados/supabase_teste.txt` (recusa se for o mesmo da nuvem); `copiar_para_teste.bat` põe nele a última cópia de
   segurança (com o esquema de hoje, sem `tenant_id`).
2. `python migrar_ar.py ensaio`: cria a tabela e as colunas no teste (como a publicação faria), simula, mostra as
   contagens por AR e a conferência, e desfaz.
3. `python migrar_ar.py aplicar`: grava no teste, em lotes de 5.000 (com `VACUUM` nas tabelas grandes), confere e
   liga o preenchimento de hora em hora (configuração `ar_preenchimento`).
4. Com o ensaio aprovado e as decisões respondidas: publicar a versão da Fase 1 (cria a coluna vazia na nuvem; nada
   muda para quem usa), fazer um backup e rodar `python migrar_ar.py aplicar --nuvem` (pede SIM).
5. Daí em diante, `rotinas._rotina_hora` chama `ars.preencher_novos`: as linhas criadas desde a última hora ganham
   a AR pelas mesmas regras. Até a Fase 2 ninguém lê o `tenant_id`.

Plano de volta: a coluna fica e nenhum dado se perde; para desligar o preenchimento, apagar `ar_preenchimento`.
Testes: `testes/test_ars.py` (banco SQLite próprio com pessoas da MS, do Grupo Certy e o Admin Master).

## Fase 2, parte 1: cada AR vê e grava só o que é dela

**Onde** (`app/isolamento.py`): `seguranca.usuario_logado` chama `isolamento.ligar(db, usuario)` e a sessão do banco
da tela passa a ter a AR da pessoa (`db.info["ar"]`). Admin Master: sem AR (vê a plataforma toda até a Fase 3 trazer o
"Entrar numa AR"). Pessoa sem AR que não é o Admin Master: AR -1, não vê nada (na dúvida, fecha).

**Filtro automático** (evento `do_orm_execute` + `with_loader_criteria`): toda consulta do ORM dessa sessão — listas,
`db.get`, relações e update/delete do ORM — só alcança a AR da pessoa. `templates`, `cadencias`, `passos_cadencia`,
`papeis`, `permissoes_papel` e `usuarios`: a AR da pessoa OU a plataforma (vazio). `configuracoes` fica sem filtro
(chave única no sistema todo até a parte 2). Sessões sem AR (rotinas, cron, ponte do WhatsApp, scripts) veem tudo:
trabalham para todas as ARs. O que existe uma vez só e é da plataforma (número e e-mail principais) é procurado com
`.execution_options(sem_filtro_de_ar=True)`, senão a tela de outra AR tentaria criar de novo.

**AR nas linhas novas** (evento `before_flush`): a da sessão; sem ela, a do registro "pai" (lead, campanha, cliente...)
ou do dono (Admin Master como dono → AR MS); conversas e mensagens da ponte, a do número (`conexao`); sem nada, a do
trabalho em segundo plano que está rodando (`isolamento.no_trabalho_da_ar`, ligado em `trabalhos.executar` com a AR da
campanha ou da busca: `trabalhos.ar_do_trabalho`) e, fora de um trabalho, AR MS. Em 17/11/2026 o lead e os avisos da
campanha de renovação que a administradora do Grupo Certy montou foram parar na MS (o lead criado por administrador
nasce sem vendedor): a campanha ficou vazia na tela dela e a aprovação não achou os avisos (`testes/test_renovacao_ar.py`).
Pessoa nova: a da tela de quem criou ou, pelo sistema, a da empresa representada. Notificações e registros de ação: a
da pessoa (as do Admin Master ficam vazias). Permissões de um papel e passos de uma cadência: sempre a do papel ou da
cadência, vazia no que é da plataforma, salve quem salvar (`isolamento.DO_PAI`). A rotina de hora em hora
(`ars.preencher_novos`) segue de rede de segurança.

**Testes** (`testes/test_isolamento.py`): uma administradora do Grupo Certy percorre todas as rotas GET (com e sem os
ids de tudo da AR MS) sem ver nada da MS; as rotas POST com ids da MS não mudam nada; a AR MS não abre lead do Grupo
Certy (404) e o Admin Master abre os dois. Ensaio no Postgres do banco de teste (14/11/2026): Admin Master 1.276 leads,
AR MS 1.165, Grupo Certy 111, sem AR 0; alteração do Grupo Certy num lead da MS: 0 linhas.

**Falta (parte 2 e Fase 3):** configurações por AR (`configuracoes` com AR na chave); RLS no Postgres (usuário do banco
que não ignora a regra); `tenant_id` obrigatório e índices começando por ele; chaves únicas por AR
(`contatos_whatsapp.telefone`, `equipes.nome`, `papeis.codigo`); papéis, cadências, modelos e categorias da plataforma
hoje podem ser editados por administrador de qualquer AR (Fase 3: cópia por AR); "Entrar numa AR" do Admin Master.

## Fase 2, parte 2: configurações de cada AR

**Onde:** tabela `configuracoes_ar` (`modelos.ConfiguracaoAR`, chave = AR + configuração) e `banco.CHAVES_DA_AR` (envio,
horários, limites de volume, textos e regras da IA SDR, score, dias, retenção, base da Receita escondida). Sem valor
próprio, a AR usa o da plataforma (`configuracoes`). As outras chaves são da plataforma e só o Admin Master muda
(proteção dos números, avisos de problema, módulos, banco). A Renovação é toda de cada marca desde 24/11/2026
(`renov_*`).

**Empresas novas, uma configuração por marca** (23/12/2026): a busca diária, o horário, os estados, quem fica de fora, o
dono, os canais, a arte e o que a tela guarda da última busca estão em `banco.CHAVES_SO_DA_AR`, que `ler_config` nunca
troca pelo valor da plataforma: a marca que não configurou fica desligada e sem dono, com os padrões da tela
(`empresas_novas.PADRAO`). A configuração que valia para todas passou para a MS na publicação
(`banco.empresas_novas_para_a_ms`, em `AJUSTES_DE_DADOS`; a linha da plataforma fica lá, sem uso). Os textos de venda
(`novas_mensagens`, de cada marca desde 22/12/2026) usam os da plataforma, de antes da separação, enquanto a marca não
salva os dela. A segunda versão do 1º contato e o teste A/B dela (`novas_mensagem_b` e `novas_teste_ab`, 25/12/2026) são
sempre só da marca. A conta da CNPJá é uma só: a chave e a lista de exclusão (`novas_lista_exclusao`) são da plataforma.
Fora das marcas, o Admin Master mexe na configuração da MS (`rotas/empresas_novas._na_marca_da_tela`).

O SDR Core, o agente do balão (23/12/2026), só usa o valor da própria marca no nome, na saudação, nas perguntas prontas
e nas instruções (`agente.ajustes_da_marca`, com `config_propria_da_ar`): o que fosse escrito fora das marcas não passa
para nenhuma. Os limites de perguntas e de conversas lidas também são de cada marca, mas só o Admin Master muda.

**O que cada marca aprende** (24/12/2026; `app/aprendizado.py`, `docs/ia-sdr.md`, "O que a marca aprende") é só dela: as
contas, os aprovados e as notas da equipe têm `tenant_id`, e a rotina diz a marca em toda consulta. A única leitura que passa
de uma marca para outra é `aprendizado._que_sustentam` (Painel master e relógio), e só olha as marcas que ligaram "Dividir com
as outras marcas" (`aprendizado_compartilhar`, em `CHAVES_SO_DA_AR`: começa desligado e nunca vem da plataforma). O que o
Admin Master recomenda fica em `aprendizados_gerais`, da plataforma. Para as outras vai a frase de `aprendizado_contas.geral`,
sem números e sem a origem; segmento, cadência, toque, teste A/B, texto do 1º contato, preço, notas e o que a marca escreveu
nunca vão. Cada marca decide se usa. Recomendar uma opção tira a oposta da lista (as duas diriam o contrário uma da outra).
A recomendação cai quando nenhuma marca que divide a sustenta mais, e as que a usavam sem números próprios param de usar, a
não ser que alguém delas clique em "Usar mesmo assim". Testes: `testes/test_aprendizado*.py`.

**Leitura e gravação** (`banco.ler_config`/`gravar_config`): numa tela de pessoa de uma AR, as chaves da AR leem e
gravam o valor dela (os valores próprios da AR são lidos uma vez por sessão, `_valores_da_ar`); o Admin Master muda o
padrão da plataforma. Rotinas escolhem a AR do registro com `banco.usar_config_da_ar(db, ar)` (ou, num trecho só,
`with config_da_ar(db, ar)`): filas de e-mail e WhatsApp (por tarefa: envio ligado e horário da AR), respostas do
WhatsApp e do e-mail e fim das cadências (pela AR do lead) e alertas de vencimento (pela AR do certificado). A fila só
para de vez se nenhuma AR quiser o envio (`banco.algum_valor`) ou estiver no horário
(`mensagens.dentro_do_horario_de_alguma_ar`). Tela Configurações > Geral: pessoa de AR vê "sua AR" e só os campos dela; o
POST ignora as chaves da plataforma de quem não é o Admin Master. Dentro de uma AR, o Admin Master muda os valores dela, e
os campos que continuam sendo da plataforma (fora de `CHAVES_DA_AR`) têm o selo "todas as marcas".

**Nome de contato do WhatsApp** (`contatos_whatsapp`, chave = telefone): se o telefone já tem nome de outra AR, a
tela não grava nem manda renomear no WhatsApp Leads (que é um só para todas as ARs) e avisa (409).

**Testes:** `testes/test_config_ar.py`. Ensaio no Postgres de teste (14/11/2026): tabela criada pela preparação do
banco; o Grupo Certy gravou 09:45 e só ele viu; AR MS e Admin Master seguiram com o padrão.

**Adiados, com o motivo:**
- RLS no Postgres: as buscas da plataforma que precisam passar por cima do filtro (`sem_filtro_de_ar`: número e e-mail
  principais, nome de contato) seriam barradas no banco, e o pooler de transação exige marcar a AR a cada transação.
  Hoje não há SQL direto nas telas; a barreira é o filtro do ORM + a varredura de todas as rotas. Rever quando houver
  usuário de banco por AR ou integração externa.
- `tenant_id` obrigatório (`NOT NULL`): um backup de antes de 14/11/2026 (sem a coluna) não voltaria mais. A AR já é
  garantida no `before_flush`, conferida pelo `migrar_ar.py conferir` e preenchida de hora em hora.
- Índices começando pela AR: com o volume de hoje as consultas filtradas já usam os índices que existem.
- Chaves únicas por AR (`contatos_whatsapp.telefone`, `equipes.nome`, `papeis.codigo`): junto com a Fase 3.

## Fase 3: permissões por AR e painel /master

**Administrador de AR** = perfil `admin` que não é o Admin Master. Pelo isolamento ele já vê e mexe só na própria AR;
desde a Fase 3 também não muda o que vale para todas as ARs: papéis do sistema, modelos de mensagem e cadências sem AR,
categorias e módulos (`autorizacao.motivo_para_nao_mudar` / `da_plataforma`, mensagem `MSG_DA_PLATAFORMA`), nem as regras de
envio do WhatsApp Leads, que são uma só para os números de todas as ARs (ele vê sem poder mudar; revisão de
04/12/2026, `rotas/whatsapp.comando_whatsapp`). Ele cria os próprios
(papel novo copiando de um do sistema, modelo e cadência novos), que nascem na AR dele. Nomes que são únicos no sistema
todo (código do papel, nome da equipe) são conferidos também nas outras ARs (`sem_filtro_de_ar`).

**O Admin Master muda o que é da plataforma só fora das marcas** (23/12/2026): papel do sistema, cadência e modelo de
mensagem sem AR. Dentro de uma marca, a tela mostra o texto com o nome dela e só o que ela vê; por isso, no lugar do
botão de salvar aparece o motivo (`MSG_FORA_DAS_MARCAS`), e a gravação também recusa. O que ele cria ali nasce na marca.
As linhas de papel ou de cadência da plataforma que estiverem com uma marca voltam para a plataforma na preparação do
banco (`banco.devolver_linhas_da_plataforma`, em `AJUSTES_DE_DADOS`).

**Painel /master** (`app/rotas/master.py`, link "Painel master" só para o Admin Master; para os outros as rotas dão
404): lista das ARs com pessoas, leads, campanhas ativas, WhatsApps e administradores; **Entrar na AR** pede o motivo,
grava em `acessos_master` e põe a AR na sessão (`request.session["ar_entrada"]` → `isolamento.ligar`), com faixa no
topo e o botão "Sair da AR"; **Nova AR** (nome, apelido, CNPJ; o apelido sai do nome ou do que a pessoa escreveu, sem acento, minúsculo e com
hífen: `master.apelido_da_ar`, o mesmo cálculo no script da tela; 23/11/2026, a tela recusava "Certifica Recife" e o
`pattern` do campo, inválido para o navegador, não avisava antes); **Suspender/Reativar**
(pessoa de AR suspensa não entra: `seguranca.usuario_logado`); **Módulos de cada AR** (as chaves de
`autorizacao.MODULOS` estão em `banco.CHAVES_DA_AR` e em `CHAVES_SO_MASTER`: cada AR tem as suas, só o master muda; o
menu lê as da AR da pessoa em `web.tela`).

**Testes:** `testes/test_master.py` (o portão: administradora do Grupo Certy recebe 404 no /master e não muda papel,
modelo, cadência, categoria nem módulo da plataforma; o master entra com motivo, vê só a AR e sai; AR suspensa não
entra; módulos por AR; papel de mesmo nome em duas ARs) e `testes/test_modulos_por_ar.py` (toda chave de módulo nas
duas listas; a Assertiva ficou de fora até 19/11/2026 e o painel ligava/desligava em todas as ARs). O teste do
porteiro (`test_permissoes`) voltou a enxergar as rotas (o FastAPI novo guarda os routers incluídos à parte).

**Feito em 14/11/2026:** administradores das ARs promovidos (duas pessoas na AR MS e uma no Grupo
Certy; só o Admin Master dá o papel de administrador, e ele pede o código do celular na entrada).

## Fase 4: filas justas e avisos por AR

**Fila justa** (`campanhas._da_vez` / `_revezar` / `_anotar_vez`, configuração `revezamento:<canal>`): as filas de
e-mail, de WhatsApp e da API oficial buscam os toques prontos com a AR de cada um e põem na frente os da AR que mandou há
mais tempo (dentro da AR, a ordem de sempre). A lista da rodada é cortada por AR, e não de uma vez só (`_da_vez`): a que
tem muitos envios esperando não tira a vez das outras, e a que está sozinha usa a rodada inteira. Na fila da API oficial,
cada AR tem também a sua parte dos pedidos de arte (`ARTES_POR_RODADA`). Os intervalos são os de sempre: um e-mail
automático por vez para a plataforma toda, com 3 a 4 minutos sorteados entre eles, e cada número de WhatsApp com a vez
dele, de 8 a 12 minutos; só muda quem tem a vez.

**Uma AR parada não trava as outras:** limite do dia ou da hora de uma AR (e-mail) ou limite que não é do número
(WhatsApp) para só aquela AR naquela rodada (`ars_paradas`). Na fila da API oficial, cada AR tem a sua conta na Meta: o
problema na conta de uma (não está pronta, token vencido, bloqueio, limite da Meta: `whatsapp_oficial.problema_da_conta`)
ou a falta de conexão com a Meta para só os avisos dela, até a rodada seguinte. Só o WhatsApp Leads fora do ar para tudo
(vale para todas). Os limites de e-mail contam só os envios da AR que está sendo tratada (`mensagens._contar_saida` com
`usar_config_da_ar`), então o volume de uma AR não gasta o limite da outra.

**Erro inesperado** (o que não é uma recusa: um dado estranho, o banco não aceitou) no envio de uma AR, ou no que se
confere antes dele (feriado, etapa da Renovação, conta ou número): as outras ARs seguem na mesma rodada, e o que já foi
feito nela fica. Cada toque tem o seu trecho no banco (`db.begin_nested` nas filas de e-mail e de WhatsApp; `db.commit` a
cada aviso ou pedido nas da API oficial): o erro desfaz só o que era dele. A exceção é o e-mail que o banco não deixa
registrar na hora de enviar: a rodada, que manda um e-mail só, é desfeita e refeita na seguinte, e só a espera da empresa
fica.
- E-mail e WhatsApp pelo QR code: a empresa espera 30 minutos (a mensagem pode ter saído, então não se repete logo para o
  cliente) e depois fica no fim da fila até o dia seguinte (`campanhas._fazer_esperar`, configurações
  `fila_email_em_espera` e `fila_whatsapp_em_espera`). O dia e a hora do toque não mudam, para o seguinte dela não sair
  antes. A AR para só naquela rodada; no e-mail que deu erro já na hora de enviar, quem para é a conta, por 4 minutos.
- API oficial: a AR para só naquela rodada, e o aviso tenta de novo depois de 30 minutos.
- Calendário e confirmação da Renovação (`whatsapp_oficial.processar_agendamentos`): a AR para só naquela rodada, e o
  pedido tenta de novo na seguinte, até 3 vezes. O que saiu é gravado na hora: um erro depois não manda de novo. Os
  pedidos entram na rodada um de cada AR por vez.
- 3 erros seguidos de uma AR na mesma fila, sem nada dela ter saído entre eles, viram o aviso "Erro repetido" com o nome
  dela (`rotinas._contar_por_marca`, `alertas.da_marca`). No e-mail contam os de antes do envio; os da hora de enviar
  seguem o aviso da caixa de envio (`alertas.caixa_com_erro`).

**Número e e-mail de "Toda a equipe" são da marca:** a conta de e-mail compartilhada com toda a equipe só vale para a
mesma AR (`contas_email.compartilhadas_para_disparo`) e, desde a revisão de 04/12/2026, o número de WhatsApp também
(`conexoes.pode_disparar` → `mesma_marca`; sem AR conta como a AR MS, a do Admin Master). Antes, como as filas rodam
sem o filtro da AR, o WhatsApp de campanha de uma pessoa de outra marca sem número conectado saía pelo número principal
da MS. Agora o toque espera e a pessoa recebe o aviso para conectar o próprio número (ou para alguém compartilhar um
com ela pelo nome). Testes: `testes/test_revisao_sdr_a1.py`.

**O que é de uma marca sai por ela** (23/12/2026): a marca do envio é a da campanha do toque; fora de campanha, a do lead;
sem lead, a da tarefa (`conexoes.marca_do_envio`), seja quem for o responsável. Dela são o número (`conexoes.do_envio`,
`para_enviar(..., ar)`), a conta de e-mail (`contas_email.para_enviar(..., ar)`) e o nome da empresa no texto
(`marca.aplicar(..., ar)`): nas filas, na Minha fila, na Agenda, na ficha do lead, na Renovação e nas contas de vagas e de
capacidade. O Admin Master é da MS: para enviar por outra marca, precisa de um número e de uma conta dela compartilhados
com ele pelo nome, ou cadastrados por ele dentro dela (o que ele cadastra numa marca é dela: `contas_email.minha(..., ar)`
acha a conta de cada uma, e o domínio pedido e o nome que o lead vê são os da marca; o número ele também adiciona de
fora das marcas, dizendo de qual é: `conexoes.adicionar`). Sem isso o envio espera, o sininho
diz o que falta (um aviso por dia e por marca) e a página da campanha oferece passá-la para uma pessoa da marca
(`campanhas.passar_para`, `POST /campanhas/{id}/passar-campanha`): essa pessoa assina o que falta sair, e as empresas que
estavam com o dono de antes vão junto, com a reserva.

**A campanha já nasce no nome de uma pessoa da marca** (23/12/2026): quem cria a campanha de uma marca de que não é (o
Admin Master dentro dela, ou na ficha e na busca de um lead dela) escolhe de quem ela é. `campanhas.pedir_dono` diz se a
tela pergunta e quem aparece (as pessoas da marca com `campanhas.criar`); `campanhas.dono_escolhido` confere a escolha em
todo `POST` que cria campanha e, sem ela, nada é criado nem buscado na CNPJá. Quando a marca já escolheu quem assina
(quadro 4 da Renovação, passo 4 das Empresas novas), a campanha é dessa pessoa, sem perguntar; esses dois quadros só
aceitam gente da marca (`conexoes.equipe_da_marca`), e `renovacao.dono` e `empresas_novas.dono` tratam quem é de outra
como ninguém escolhido. Telas: `campanha_dono.html` (antes dos passos da Nova campanha e do Corrigir, com `?dono=`) e
`_dono_da_campanha.html` (Renovação, Empresas novas, Leads, ficha do lead e resultado da Prospecção). No "Iniciar
cadência" em lote, a campanha é de uma marca só: a da cadência, se ela for de uma marca, ou a dos leads marcados; o Admin
Master fora das marcas que misturar fica com os da MS, e a tela diz quantos ficaram de fora. A empresa que estava com
quem não é da marca passa para o dono da campanha ao entrar nela (`campanhas.passar_empresa`, em `cadencias.aplicar`).
Testes: `testes/test_marcas_admin_master.py`.

**Avisos por AR** (`alertas._admins`, `destinatarios(db, ar, todos)`, `_avisar(..., ar, todos)`): número desconectado
e pausa de contatos frios vão para o Admin Master (ou a lista `alertas_emails`) e para os administradores da AR dona do
número; WhatsApp Leads parado vai para todos os administradores (afeta todas as ARs); banco, backup, rotina,
relógio e e-mails da fila vão para a plataforma (Admin Master ou a lista), menos o "Erro repetido" das filas de envio
(e-mail, WhatsApp, API oficial e calendário da Renovação) quando o erro é nos envios de uma AR: esse é dela
(`alertas.da_marca`) e vai também para os administradores dela. Caixa de envio recusando a fila automática
há mais de 1 hora (revisão de 04/12/2026, `alertas.caixa_com_erro`): a caixa de uma pessoa vai para os administradores
da AR dela (`contas_email._ar_da_conta`), a principal vai para a plataforma. O "resolvido" segue o mesmo caminho.
API de licenças do Assinador MS parada (26/11/2026, `alertas.conferir_licencas`) e versão do WhatsApp Leads perto de
vencer (22/12/2026, `alertas._versao_vencendo`) são da AR MS: Admin Master (ou a lista) e os administradores da AR MS,
nunca as outras ARs. No quadro "Problemas abertos agora" (Configurações > Integrações)
quem é de uma AR vê só os da plataforma e os da AR dele (`alertas.ativos(db, ar)`). Em "Recebem" ele vê só os
administradores da AR dele, e o "Mandar e-mail de teste do aviso" vai só para eles (`admin._recebem_os_avisos`; até a
revisão de 04/12/2026 a marca via a lista da plataforma ou o e-mail do Admin Master e mandava o teste para eles).

**Testes:** `testes/test_fila_justa.py` (ordem da vez; limite de uma AR contando só os envios dela; o portão: AR MS no
limite e o e-mail do Grupo Certy sai na mesma rodada; quem recebe cada aviso) e `testes/test_marcas_prazos_e_filas.py` (a
fila cheia de uma AR e a AR sozinha, nas três filas; o problema na conta de uma).

**Feito em 17/11/2026** (decidido em 14/11): o WhatsApp Leads roda no servidor central da Hostinger, o mesmo do sistema, para todas as ARs, no lugar do computador da MS (que ligava o WhatsApp Leads e caía junto com ele). Como está montado: `docs/migracao-hostinger.md` e, no repositório do WhatsApp Leads, `docs/servidor-nuvem-passo-a-passo.md`. Uma AR que quiser o próprio computador continua possível depois (a parte abaixo).
Com a resposta: tabela `instancias_whatsapp` (AR, token próprio, último sinal), a ponte (`/api/ponte/*`) identifica a
instância pelo token e só entrega os envios dos números da AR dela, e o estado (`wl_status`) passa a ser por instância.

## Fase 5: marca de cada AR

**Endereço (decidido em 14/11/2026):** um só para todas as ARs, o atual da Vercel (`URL_PUBLICA`). A tela de entrada
fica neutra (sem a MS) e a marca da AR (nome, logo, cores, site) aparece depois de entrar, pela AR da pessoa. A MS
fica igual às outras. O nome e o domínio da plataforma ficam para depois; subdomínio por AR e domínio próprio
(`tenant_dominios`) adiados.
**Por quê:** sem custo e sem nada para as ARs configurarem agora. Aceito: a marca só aparece depois de entrar e os
links dos e-mails (descadastro, avisos) levam o endereço da Vercel.
**Marca de cada AR** (`app/marca.py`, tabela `marcas_ar`, Configurações > Marca): nome nas mensagens, nome curto
nas telas, artigo ("a MS", "o Grupo Certy"), apresentação, site, domínio do e-mail da equipe, cores (principal,
detalhes, fundo), fonte (lista `FONTES`) e logo (PNG/JPG/WebP até 300 KB; SVG não, pode levar código). As telas
recebem `marca` (`web.tela`): `{{ marca.curto }}`, `{{ marca.frase('com') }}` ("com a MS", "com o Grupo Certy"),
`{{ marca.logo_url }}`, `{{ marca.logo_largo }}`, `{{ marca.css }}`. Antes de entrar e para o Admin Master fora das ARs: a plataforma
(`plataforma_nome`, "sua empresa" nas frases). A plataforma tem um logo próprio desde 28/11/2026, só no alto das
telas do Admin Master fora das ARs (linha `marca.AR_DA_PLATAFORMA` = 0 de `marcas_ar`: nenhuma AR tem o id 0, então
exportar, apagar e o isolamento de cada AR nunca a pegam; `marca.salvar_logo_da_plataforma`). A marca fica na memória 5 minutos (tráfego do Supabase); o logo, no
navegador, por uma semana (o endereço muda com a versão).
**O nome da marca depois de "de", "em", "com" ou "por"** sai sempre por `marca.frase`, nas telas, nos avisos e nos
textos: "da MS", "do Grupo Certy". Com o nome curto, ou com um nome que começa por ele, vale o artigo da marca
(Configurações > Marca > Como se fala). Nos outros nomes por extenso (`nome=True`) e no da AR (`nome=ar.nome`, no Painel
master), a primeira palavra decide quando ela diz ("o Grupo...", "a Certificadora...", "a AR..."); se não diz, vale o da
marca também. Nos textos das mensagens, escreva "da {minha_empresa}": `marca.aplicar` põe o artigo da marca, também nas
mensagens que já estavam montadas.
**Logo no menu** (16/11/2026, o JPG do Grupo Certy: logo branco num fundo cinza-claro, cortado no menu): o bloco do
alto do menu é `templates/_marca_menu.html` (menu e prévia "Como fica"). Logo largo (`marcas_ar.logo_proporcao` =
largura/altura >= `marca.LOGO_LARGO` 1,8, medida ao salvar e, para os de antes, em `marca.garantir`) fica sozinho na
linha de cima, na largura do menu, com "Parceiros · Prospecção B2B" embaixo, e não vira ícone da aba; os outros ficam
lado a lado com o traço e o rótulo, como o da MS. A caixa "Tirar o fundo liso do logo" (`marca.tirar_fundo_do_logo`,
Pillow, que já vinha com o fpdf2) vale para o arquivo novo ou, sem arquivo, para o logo de agora: o fundo é a cor das
bordas da imagem (90% delas perto de uma cor só, senão fica como veio), vira transparente por "cor para transparência"
(a borda do desenho fica meio transparente, sem contorno da cor antiga; diferenças de até 3 tons contam como fundo,
por causa do JPG), as sobras em volta são cortadas, imagem acima de 240 px de altura diminui, e sai PNG.
**Mensagens:** os modelos continuam escritos com o nome da MS e `marca.aplicar` troca pela marca do envio (a da campanha,
a do lead ou a da tarefa) ou, para quem é dela, pela "empresa que eu represento" (Minha conta). Sem nenhuma das três, a
marca da AR de quem envia (Admin Master: a AR MS). O que é só da MS (validação em Recife, a arte do aviso de vencimento do
site da MS, o WhatsApp do convite) sai para as outras.
`banco.CHAVES_DA_MARCA` (nome, link e texto do programa de parceria, WhatsApp do convite): sem valor próprio da AR, vêm
da marca dela (`marca.config_da_marca`), nunca da plataforma; os textos da MS que eram da plataforma passaram para a
AR MS (`marca.garantir`, uma vez por publicação, que também cria a marca da AR MS com o logo de sempre e troca o papel
"Funcionário MS" por "Funcionário"). E-mail da equipe: o domínio da marca da AR (`contas_email.dominio_da_equipe` e
`dominio_ok`, também na hora de enviar). Alertas, PDF dos relatórios, autenticador (2 etapas) e prompts da IA: neutros
ou com a marca de quem pede.
**O que é da plataforma** (e-mail principal, chave da CNPJá, base da Receita, listas importadas, backup e relógio):
só o Admin Master vê e muda (`admin._so_da_plataforma`).
**Teste do portão:** `testes/test_marca_ar.py` (uma administradora do Grupo Certy percorre todas as telas, as abas das
Configurações e os modelos e cadências da plataforma sem achar a MS; as mensagens dela saem com a marca dela).
Ensaio no Postgres de teste (14/11/2026): marca da AR MS criada com o logo, textos da MS só nela, marca do Grupo Certy
gravada; dados das ARs iguais antes e depois (MS 189.492 linhas, Grupo Certy 1.234).

**Para mudar depois:** a Vercel aceita até 50 domínios por projeto, também no Hobby (subdomínio = registro CNAME no DNS
do dono do domínio; vários de uma vez = `*.dominio` com a validação delegada em `_acme-challenge`). Um `.com.br` custa
R$ 40 por ano no Registro.br (Pix ou boleto).

## Fase 6: auditoria e LGPD

**Quem agiu como quem** (`isolamento._ar_nas_novas`): o que o Admin Master faz DENTRO de uma AR (depois de "Entrar na
AR") fica no histórico (`logs`) daquela AR, com o nome dele e marcado "[Admin Master dentro da AR]"; os
administradores da AR veem em Configurações > Logs. Fora de uma AR, o histórico dele é da plataforma.
As entradas dele nas ARs (motivo, início e fim) ficam em `acessos_master` (painel /master).

**Exportar uma AR** (`exportar_ar.py`/`.bat`, `ars.exportar`): um SQLite só com as linhas da AR (as tabelas dela, a
própria AR, as configurações e as entradas do Admin Master nela; menos as conversas com o SDR Core, que são de quem
escreveu), fechado com uma senha digitada (mínimo 10
caracteres; a mesma criptografia do backup) em `dados/exportacoes/ar_<apelido>_<data>.db.cripto`. Nada fica aberto no
computador. A senha vai para a AR por outro caminho.

**Apagar uma AR** (`apagar_ar.py`/`.bat`, `ars.apagar`): só com a exportação do mesmo dia, digitando o apelido e SIM;
a AR MS nunca (`PROTEGIDAS`). Apaga só linhas com o `tenant_id` dela (desfaz antes as ligações em ciclo e apaga leads,
buscas, parceiros e pessoas por último) e a própria AR; registra no histórico da plataforma.

**Testes e ensaio:** `testes/test_lgpd_ar.py` (exporta só a AR; apaga sem mudar as outras nem a plataforma; travas do
script; histórico do master dentro da AR). Ensaio no Postgres de teste (14/11/2026): AR de ensaio exportada e apagada
(6 linhas); AR MS (189.492 linhas) e Grupo Certy (1.234) iguais antes e depois.

**Decidido em 14/11/2026:** planos e cobrança só depois da validação da plataforma ("por enquanto não vamos pensar em
nada de cobrança ou valores"); os limites de hoje (por número, por dia e por AR) continuam valendo.

**Plano de segurança, itens que faltavam (14/11/2026):** a entrada do Admin Master numa AR vale por 2 horas
(`seguranca.PRAZO_ENTRADA_SEG`, `_prazo_da_entrada`; a faixa mostra até quando; depois fecha o `acessos_master` e
volta para a plataforma); limite de pedidos também por pessoa (240 por minuto) e por AR (1.200), além do IP
(`limite_pessoa`, `limite_ar`; a AR vai na sessão); registro de atividades com e-mail e telefone mascarados
(`util.mascarar_contatos` em `registrar_log`; só inclusão, nada no sistema apaga) e, desde 15/11/2026, com o
módulo (`LogAuditoria.modulo`, pelo tipo de registro: `seguranca.MODULOS_DO_REGISTRO`) e o "antes e depois" das
mudanças (`LogAuditoria.mudancas`, JSON; `seguranca.diferencas`) nas Configurações > Geral e Score, no cadastro das
pessoas, na Marca e nos módulos (teste `testes/test_registro_mudancas.py`); prazo de guarda da cópia das
conversas (`guarda_conversas_meses`, 0 = sem prazo, só o master muda; `leads_servico.apagar_conversas_antigas` na
rotina de hora em hora, 5.000 por vez). Decisões: a cópia continua com TODAS as conversas (a tela Conversas é a caixa
de entrada da equipe; só 625 das 178 mil mensagens eram de leads, clientes ou parceiros) e o prazo é de 12 meses (na
publicação saíram 8.548 mensagens de 01/04/2025 a 14/11/2025, todas da AR MS: ficaram 169.324). **No ar desde 14/11/2026, com o prazo de 12 meses ligado.** Teste: `testes/test_seguranca_lgpd.py`.

**Outras decisões de 14/11/2026:** a mesma empresa pode receber mensagens de duas ARs (cada AR é independente; a
reserva de 60 dias continua valendo entre as pessoas de uma mesma AR; o nome escolhido de um contato na tela
Conversas é um por telefone: a segunda AR não troca nem vê o da primeira, `conversas._de_outra_ar`); a chave da
CNPJá continua da plataforma (sem preferência; rever com os planos); o administrador da AR MS continua o mesmo.
Por causa disso (15/11/2026): cada resposta é da AR que recebeu. WhatsApp: o lead da AR do número que recebeu
(`sdr.ar_da_conexao`, `lead_pelo_telefone(..., ar, conexao=)`; com vários leads no número, o que recebeu o último
WhatsApp pela mesma conversa, os números QR ou o número oficial, revisão de 04/12/2026 e de 05/12/2026); e-mail:
o lead do e-mail nosso respondido, senão o da AR da caixa que recebeu
(`rotinas.lead_da_resposta`). O SAIR no WhatsApp vale só para a AR do número que recebeu (decisão do dono em
05/12/2026; antes valia para TODAS as ARs, e uma marca tirava das listas os contatos das outras com um SAIR para o
número dela): número oficial, a AR da conta (`rotas/api.py`); número QR, `sdr.leads_do_sair_no_qr` (a lista de
bloqueio do WhatsApp Leads não diz qual número recebeu o pedido: vale o último SAIR do telefone nas respostas da troca
ou na cópia das conversas, com a AR do número por onde passou; sem ele, a AR do último WhatsApp que saiu pelos números
QR; sem nada disso, todas, como antes; com a cópia ainda chegando, `wl_conv_pendente`, espera a próxima troca). Os
leads das outras ARs continuam, mas o WhatsApp Leads é um só e bloqueia o contato em todos os números QR: os WhatsApps
QR das outras marcas para ele não saem até alguém desbloquear lá (e-mail e número oficial seguem). Exceção desde
26/11/2026: o SAIR em resposta a um aviso de renovação para só aquela renovação, `docs/renovacao.md`. Descadastro por
e-mail continua por lead (AR). Testes: `testes/test_respostas_por_ar.py` e `testes/test_revisao_sdr_bx.py`.

**Em segundo plano, cada marca só com o que é dela (22/12/2026):** o filtro automático (`isolamento.py`) só vale na sessão
de uma tela. As rotinas, a montagem das campanhas, as buscas e a ponte usam `banco.sessao()`, que vê todas as marcas:
nelas, quem procura ou cria um registro diz a marca.
- Lead: `leads_servico.achar_duplicado` procura a empresa repetida só na marca do lead, e `criar_lead(..., ar=)` recebe a
  da campanha ou da busca (sem ela, `isolamento.ar_da_nova`: a da tela ou a de quem é o lead). Vale para a campanha da IA
  SDR, a Prospecção, as Empresas novas (`etapa_importar` e `registrar_busca`, pelo CNPJ) e o cadastro à mão do Admin
  Master fora das marcas, que nasce na MS ou na marca da pessoa que ele escolher como responsável. Na montagem
  (`campanhas._montar`), lead de outra marca fica de fora; se não sobra nenhum, a campanha termina com erro e o motivo.
- Empresas novas: a busca, a lista das empresas e a campanha são da marca da configuração em uso
  (`empresas_novas.marca_da_busca`: a da tela ou a da rodada). O relógio roda a busca do dia de cada marca com ela ligada
  (`marcas_com_busca`: fora a suspensa e a que está sem o módulo das campanhas), e o erro de uma não para as outras. "Já
  veio na busca de..." e o que sobrou, já pago, de um teste (`reaproveitaveis`) contam só as buscas dela. A lista de
  exclusão da CNPJá leva os CNPJs de todas as marcas: a conta é uma só, e a empresa que já veio para uma não é cobrada de
  novo.
- Empresa já abordada: a campanha e a busca de empresas (`criar_lead(..., prospeccao=True)`) não trazem de novo a que uma
  campanha da mesma marca já abordou pelo lead de outra, enquanto ela não volta para a base
  (`leads_servico.ja_abordada_pela_marca`): o envio, a resposta e o pedido para sair ficaram naquele lead.
- E-mail devolvido (`rotinas._ler_devolucoes`): o endereço que não existe é marcado nos leads de todas as marcas; a
  recusa a quem enviou (5.7.x), só no lead da marca da caixa ou no do e-mail que voltou.
- Conversas (`conversas._lead_da_conversa`): a ficha é a do lead da marca do número da conversa, também para o Admin
  Master fora das marcas, que vê os números de todas; sem um lead nela, a que ele vê.
- Configurações: a montagem e a personalização da campanha, a pesquisa das empresas e a busca da Prospecção ligam as da
  marca em cada sessão que abrem (`banco.usar_config_da_ar`): o WhatsApp do convite, a comissão, o horário, a aprovação e
  os pesos do score são os dela. "Salvar e recalcular" do Score refaz a nota de cada lead com os pesos e as faixas da marca
  dele (`score.recalcular_todos`), também quando o Admin Master salva fora das marcas.
- Aviso da Renovação que atrasou: os dias e os textos são os da marca da campanha em todo envio, também no "Enviar" da
  Agenda. É a própria `renovacao.ajustar_a_etapa` que liga a configuração dela (`banco.config_da_ar`); quem a chama não
  precisa. A arte também: a escolha "Arte do aviso junto", a página e os dias são os da marca do aviso
  (`renovacao.arte_do_toque`, no WhatsApp, e `email_com_arte`, no e-mail).
- Prazos: o fim das cadências conta o `dias_sem_resposta` da marca do lead (`campanhas.finalizar_cadencias`; no mínimo 1
  dia), e os alertas de vencimento, o `alertas_vencimento` da marca do certificado (`vendas_servico.processar_vencimentos`,
  o mesmo na rotina e nas telas). Sem valor próprio, vale o da plataforma. As telas mostram os da marca (Vencimentos, no
  quadro de importar, e Envios > "Como funcionam os disparos"; fora das marcas, os da MS).
- Tarefa do certificado que vai vencer e do cliente indicado no Portal: é do vendedor do parceiro, se ele está ativo e é
  da marca; senão, de um administrador da marca do cliente ou do parceiro, de um gestor dela ou, por último, do Admin
  Master, que conta como MS (`vendas_servico.responsavel_padrao`). A que ainda está pendente com quem saiu ou é de outra
  marca passa para essa pessoa na rotina de hora em hora e quando alguém abre Vencimentos (`_passar_para_a_marca`, que
  confere por marca, pessoa e parceiro: a tela não pode pesar com muitas tarefas). A ficha do parceiro só oferece e só
  aceita um vendedor da marca dele (`rotas/comercial._vendedores_do_parceiro`); o que já estava escolhido continua até
  alguém trocar, mesmo quem saiu ou o funcionário que cadastrou o parceiro. Dentro de uma marca, a ficha não diz o nome de
  quem é de outra ("Pessoa de outra marca").
- Ação em lote numa tela: fora das marcas o Admin Master vê todas, então quem muda vários registros de uma vez diz de qual
  marca (a da tela; fora delas, a MS). Ligar ou desligar a API oficial e o e-mail em HTML e mudar os feriados da Renovação
  muda só as campanhas em andamento dela (`renovacao.aplicar_envio_oficial`, `aplicar_email_html`,
  `remarcar_feriados(ar=)`); "Aplicar retenção agora" (`leads_servico.aplicar_retencao`), só os leads dela, com o prazo
  dela (0 = sem prazo).
- Tela que ficou aberta: os formulários da Nova campanha, das Empresas novas, da Renovação, de Configurações (Geral, Marca,
  Score, Feriados, Assertiva e a retenção) e de Permissões > Módulos levam a marca em que a tela foi aberta (campo `marca`; 0 = a
  plataforma). Se mudou (a entrada do Admin Master venceu ou foi trocada em outra aba), nada é feito e a tela avisa
  (`web.aberta_em_outra_marca`). Formulário novo que muda o que é de cada marca: ponha o campo e chame essa função antes
  de tudo.
- Nome do cliente nas mensagens: na mensagem montada, `marca.aplicar` troca a MS pela empresa de quem envia só quando "MS"
  está sozinho ou é o nosso nome inteiro. Seguido de mais nome, é o de um cliente e fica: "MS Engenharia Ltda",
  "MS & Filhos", "MS e Filhos", "MS - Tec", "MS Certificação Ambiental" (`marca.SEM_MAIS_NOME`). No texto de um modelo,
  antes de entrar o nome do cliente, todo "MS" é o nosso: "Parceria MS e {{empresa}}", "da MS Recife"
  (`marca.aplicar(..., modelo=True)`). É assim nos Templates, nas Categorias, no texto da comissão, nas Empresas novas e na
  Renovação. Código novo que monta mensagem com um texto escrito à mão: `mensagens.do_modelo`, que põe a marca e só depois
  as variáveis.
- Resposta por um número: é do lead que recebeu a última mensagem por ele (`sdr.lead_que_recebeu_por`), mesmo que seja de
  outra marca; sem ela, do lead da marca do número. O SAIR vale para os leads da marca do número e para os que receberam
  mensagem por ele (`sdr.leads_do_sair_no_qr`). A resposta automática só volta por um número ou uma conta da marca do lead
  (`rotinas._pela_marca_do_lead`); nos outros casos, quem responde é a equipe.
- Aviso "APROVAÇÃO NECESSÁRIA": administradores e gestores da marca da campanha, com o Admin Master na MS, nas campanhas
  que ele criar e na marca sem administrador nem gestor ativo (`campanhas.sdr_notificar_aprovacao`).
- Resposta automática: só a base de conhecimento da marca do lead (`sdr.resposta_da_base`); por e-mail, a da marca da
  campanha a que ele respondeu. Os 5 itens de fábrica são da MS: a marca sem itens próprios responde só com o aviso de
  que a equipe continua o atendimento. Fora das marcas, o Admin Master vê os itens de todas, com o nome da marca em cada
  um, e o que ele adiciona nasce na MS.
- Textos de venda das Empresas novas: os da marca da campanha (`banco.usar_config_da_ar` em `etapa_importar`), com o
  nome e a assinatura dela (`textos_do_lead` usa a marca do lead, também na campanha que o Admin Master cria dentro de
  uma marca). O Admin Master fora das marcas edita os da MS.

Testes: `testes/test_marcas_separadas.py`, `testes/test_empresas_novas_por_marca.py`,
`testes/test_marcas_prazos_e_filas.py` (prazos, filas, erro inesperado, ação em lote, tela que ficou aberta, score, tarefa
sem vendedor e o nome da marca e do cliente nos textos) e, para o que o Admin Master faz dentro de uma marca,
`testes/test_marcas_admin_master.py`.
