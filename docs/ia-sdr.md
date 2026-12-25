# IA SDR – prospecção B2B de parceiros

> **Princípio:** a IA não é o vendedor. A IA é a SDR.
> Ela **encontra + chama a atenção + gera resposta + qualifica + entrega a oportunidade.**
> O time humano **conversa, entende, negocia, fecha e constrói o relacionamento.**

## 1. Arquitetura (módulos)

| Módulo | Arquivo | O que faz |
|---|---|---|
| Lead Discovery | `app/base_receita.py`, `app/prospeccao.py` | Base local da Receita com as empresas ativas das categorias (CNAE + palavras no nome); OSM e Google Places opcionais |
| Lead Enrichment | `app/pesquisa.py` | Lê até 6 páginas públicas do site, BrasilAPI (sócios), sinais por regras e **perfil do parceiro** (IA só com o texto lido) |
| Lead Scoring | `app/score.py` | 13 critérios configuráveis, score 0–100+, potencial e **fit** (Muito alto … Sem fit); um deles é o comportamento na conversa |
| AI SDR | `app/sdr.py` | Canal, mensagens únicas (4 ângulos), classificação de respostas (17 classes), handoff, notificações |
| Campaign Manager | `app/campanhas.py` | Pedido em texto → campanha → **aprovação** → fila; fim de cadência ("Sem resposta") |
| Email | `app/integracoes/email_smtp.py`, `email_imap.py` | Envio pela fila (com limites) e leitura das respostas (IMAP) |
| WhatsApp conectado | `app/integracoes/whatsapp_leads.py` + `sdr.enviar_whatsapp_conectado` / `sincronizar_whatsapp_conectado` | Usa o número conectado no sistema WhatsApp Leads (fila com pausas, horário e limite; respostas e opt-out voltam sozinhos) |
| WhatsApp | `app/integracoes/whatsapp_cloud.py` | API oficial: templates aprovados, resposta dentro da janela de 24 h, webhook com assinatura |
| CRM | `app/config.py` (status), pipeline | Novo → Pesquisando → Abordagem criada → Contatado → Aguardando resposta → Respondeu → Interessado → Humano assumiu → Reunião → Negociação → Parceiro → Parceiro ativo / Perdido |
| Calendar | `app/agenda_horarios.py` | Horários livres = expediente do responsável − reuniões marcadas − feriados dele (nunca inventa horário) |
| Human Handoff | `Oportunidade`, `/oportunidades` | Tela "Oportunidades" (Novas, Atendidas, Descartadas, Todas as respostas), a equipe toda vê; botão **Marcar como atendido**, avisos |
| Memória dos leads | `app/memoria.py` | A IA do SDR Core lê a conversa de cada lead e guarda o que ele contou, as objeções, o retorno pedido e a próxima ação ("Memória dos leads", abaixo) |
| Analytics | `app/metricas.py` (`inteligencia`) | Painel "Inteligência de Prospecção", ranking de segmentos |
| Aprendizado | `app/aprendizado.py`, `app/aprendizado_contas.py` | O que os resultados de cada marca mostram, com a confiança; só vale depois de aprovado ("O que a marca aprende", abaixo) |
| Knowledge Base | tabela `base_conhecimento`, `/conhecimento` | O que a SDR pode responder sozinha (cada marca, a dela) |
| Partner Management | módulo Parceiros (já existente) | Parceiros, vendas, comissão, vencimentos |
| Rotinas | `app/rotinas.py` | Fila (1 min), respostas por e-mail (5 min), vencimentos e fim de cadência (1 h) |

## 2. Fluxo de dados

```
"Quero novos parceiros" ──► IA pergunta: "Qual região?" / "Algum segmento específico?"
        │
        ▼
Base da Receita (categorias) ──► dedup (CNPJ, domínio, telefone, e-mail; respeita opt-out)
        │
        ▼
Pesquisa pública (site + BrasilAPI) ──► Perfil do parceiro ──► Score + fit ──► seleciona os melhores
        │
        ▼
Mensagens únicas (apresentação, praticidade, receita, encerramento) ──► tarefas em RASCUNHO
        │
        ▼
APROVAÇÃO NECESSÁRIA  [APROVAR] [EDITAR] [CANCELAR]
        │
        ▼
Seleção: cada campanha pega empresas DIFERENTES (`campanhas._leads_em_outras_campanhas`: pula leads de campanhas
não canceladas; `_buscar_candidatos` busca mais fundo na base, até `MAXIMO_BUSCA` por segmento)
Fila: e-mail automático (limites) · WhatsApp automático só p/ quem já conversou (resto com 1 clique) · LinkedIn com 1 clique
        │
        ▼
Resposta (webhook WhatsApp · IMAP · registro manual) ──► IA classifica (17 classes)
        ├─ Interesse ──► PARA a automação ──► 🔥 OPORTUNIDADE ──► aviso ao responsável ──► humano assume
        ├─ Objeção / já tem parceiro / não é o responsável / me chama depois ──► oportunidade "morna" para o humano decidir
        ├─ Sem interesse ──► Perdido (Sem interesse)
        └─ Opt-out ──► bloqueio permanente
Sem resposta após o último toque + N dias (o prazo da marca) ──► Perdido (Sem resposta). Não insiste.
        │
        ▼
Resultado (reunião, parceiro, vendas) ──► Inteligência de Prospecção ──► próxima campanha
```

## 3. Integrações

| Integração | Uso | Obrigatória? |
|---|---|---|
| Base da Receita (dados abertos) | Encontrar empresas por categoria e cidade | Recomendada (gratuita) |
| BrasilAPI | Sócios e dados do CNPJ | Não (gratuita) |
| Sites das empresas | Perfil do parceiro | Não (leitura pública, 6 páginas no máximo) |
| Claude (Anthropic) | Perfil, mensagens, classificação, interpretação do pedido | Não (sem chave, regras) |
| SMTP / IMAP | Enviar e-mails pela fila / ler as respostas | Para envio automático |
| WhatsApp Cloud API | Templates, respostas dentro de 24 h, webhook | Não |
| LinkedIn | Sem API oficial de mensagens: só tarefa manual | — |
| Google Calendar | Previsto (hoje a agenda é a interna) | — |

## 4. Banco de dados (novo)

- `categorias`: código, nome, prioridade, aderência (0–25), recorrente, CNAEs, CNAEs com palavra, palavras-chave, motivo, estratégia, abertura e gancho da mensagem, ativa, sugerida pela IA.
- `oportunidades`: lead, temperatura (quente/morna), classificação, canal, mensagem enviada, resposta, resumo, objeções, interesse, próximo passo, status (nova/assumida/descartada), responsável.
- `notificacoes`: avisos por usuário (contador no menu).
- `base_conhecimento`: pergunta e resposta.
- `leads` (+): categoria, perfil (JSON), pesquisado_em, fit, motivo_potencial, programa_parceiros, possibilidade_indicacao, canal_preferido, classificacao_resposta, automacao_pausada, humano_id, assumido_em.
- `campanhas` (+): pedido, categorias, cidade, estado, quantidade, canais, objetivo, tom, CTA, status, etapa, aprovado_por, aprovado_em.
- `mensagens` (+): campanha, categoria, ângulo, respondida — base das métricas "qual mensagem/canal/abordagem funciona".
- `tarefas` (+): ângulo; status `rascunho` até a aprovação.
- `usuarios` (+): expediente e duração da reunião; cidade e UF (feriados da pessoa, `app/feriados.py`, 18/11/2026: as
  campanhas não marcam nem mandam toques nos feriados nacionais, do estado e da cidade de quem envia).
- `base_receita` (+): categoria.

A migração é automática ao abrir o sistema (colunas novas e status antigos → novos).

## 5. Estratégia de IA

- Saídas sempre em JSON com esquema fixo (classe dentro da lista, fit dentro da lista).
- **Não inventar:** a IA recebe só o texto lido no site e os dados cadastrados; números de clientes só ficam se o
  trecho citado aparecer literalmente no texto; nomes de responsáveis só se estiverem no site.
- **Não negociar:** o prompt proíbe preço, comissão em números, desconto, exclusividade, contrato e fechamento,
  e o sistema confere depois (`sdr.texto_seguro`). Se a IA sair da regra, a mensagem é trocada pela versão segura.
  Exceção (14/12/2026, pedido de `<responsável>`: "Liberar porcentagem"): a pergunta final escrita na campanha pode
  ter porcentagem (`sdr.pergunta_segura`, regra `RE_PERGUNTA` = `RE_NEGOCIACAO` sem o `%`). Nas mensagens,
  `texto_seguro(texto, pergunta)` confere o texto todo pelas frases e por `RE_PERGUNTA` e só aceita o `%` que fica
  inteiro dentro de uma ocorrência da pergunta (nada que atravesse a borda dela). A pergunta só é passada no toque que
  ela fecha (o alvo em `gerar_mensagens`, a apresentação em `mensagens_por_regras`, o 1º toque em
  `_fechar_com_a_pergunta`); o assunto escrito pela IA também passa por `texto_seguro` (sem a exceção) e, se não
  passar, fica o das regras. Na edição de um toque, `perguntas_do_toque` dá a exceção só ao toque que já leva a
  pergunta (do jeito escrito ou como `marca.aplicar` deixou na montagem, com o responsável pelo lead: o do toque, o
  vendedor do lead ou o dono da campanha). A IA recebe a pergunta para copiar como está
  e continua proibida de citar percentuais fora dela.
- Mensagem nunca genérica para todos: cada empresa recebe texto com os fatos dela; sem fatos, a abordagem
  genérica pede o responsável por parcerias (como definido pela MS).
- Opt-out é detectado por regras antes da IA (não depende dela): o que conta como pedido está em "Pedido para sair", abaixo.
- **Sem frase de saída** (15/12/2026, pedido de `<responsável>`, com a foto de um WhatsApp: "tire essa fala no final das
  mensagens"): as mensagens de prospecção não terminam mais com "(Se não fizer sentido para vocês, é só me avisar que
  não envio mais mensagens.)" nem, no tom formal, com "(Caso não seja de interesse, basta responder esta mensagem e não
  enviaremos novos contatos.)" (`banco.FRASES_DE_SAIDA`). A frase saiu da apresentação de `sdr.mensagens_por_regras`,
  dos tons (`tons.PRIMEIRA`, `PRIMEIRA_COM_CTA`, `PERGUNTA_COM_CTA` e os toques pergunta e convite de `SEGUINTES`),
  dos 5 modelos de apresentação de cada segmento e do modelo "Primeiro contato – WhatsApp"; o pedido à IA
  (`gerar_mensagens` e `ia.REGRAS`) proíbe a frase em vez de pedir a "saída educada". O que estava guardado e ainda vai
  sair perde a frase uma vez por banco (`banco.tirar_frase_de_saida_se_faltar`, que grava
  `configuracoes.frase_de_saida_retirada` e, depois disso, só lê a configuração): no fim de `criar_tabelas`, em sessão
  própria (`tirar_frase_de_saida_uma_vez`: se falhar, o erro vai só para o registro e o site sobe do mesmo jeito; a
  marca `dados:sem-frase-de-saida` em `_versao_do_esquema` faz a nuvem rodar na publicação) e na rotina de hora
  (`rotinas._rotina_hora`, que tenta de novo se a publicação falhou e conta o erro para o aviso "Erro repetido"). São
  limpos os modelos de todas as marcas, os toques rascunho/pendente e o e-mail parado que volta com
  `campanhas.corrigir_email`, as campanhas sendo montadas (`trabalhos.estado`) e as sugestões da ficha do lead
  (`leads.qualificacao`, sem mexer no `atualizado_em`). O que já saiu fica (toque feito, mensagens, histórico,
  conversas, fila da ponte e do WhatsApp Leads). Até o ajuste rodar, a frase sai do modelo salvo usado na montagem
  (`sdr._usar_modelos_do_segmento`); texto guardado antes que for montado ou enviado de novo (toque feito reenviado,
  cópia do e-mail corrigido) perde a frase em `marca.aplicar`. Só sai a frase inteira sozinha na linha
  (`banco.sem_frase_de_saida`; linha = entre dois `\n`, e os outros brancos em volta contam como espaço): no começo ou
  no fim do texto, com as linhas em branco em volta; no meio, entre o texto de antes e o de depois fica a maior das
  duas separações (frases seguidas saem juntas; o texto em `\r\n` continua em `\r\n`). Rodar de novo não muda nada, e
  o regex só começa depois de um caractere que não é branco (revisão de 15/12/2026: sem isso, 20.000 quebras de linha
  levavam 40 s, travando o processo; testado com fuzz e enumeração de textos pequenos). O pedido de saída continua por
  regras, antes da IA. Não mudam: o descadastro do e-mail (`email_smtp.rodape`), o rodapé do modelo da Meta
  (`whatsapp_oficial.RODAPE_RENOVACAO`) e as frases do SAIR da Renovação (`renovacao.FRASE_DO_SAIR`) e das Empresas
  novas. Testes: `testes/test_sem_frase_de_saida.py`.
- Sem chave de IA, tudo funciona com regras e modelos por categoria.

## SDR Core: o agente do balão (23/12/2026)

Pedido de `<responsável>`: "um balãozinho [...] flutuante [...] para os usuários utilizarem esse agente [...] com a
identidade visual de cada marca, além disso, faça um módulo". O agente é o da especificação de 22/12/2026
(`.claude/agents/sdr-core.md`), agora dentro do sistema, para a equipe de cada marca. Não é a IA SDR (`app/sdr.py`), que
escreve as campanhas e lê as respostas: este só conversa com a equipe, só lê e nunca envia.

| Parte | Arquivo |
|---|---|
| Conversas, limites, o jeito da marca e o caminho de uma pergunta | `app/agente.py` |
| O que ele consulta | `app/agente_ferramentas.py` |
| Opções prontas, por regras, sem IA | `app/agente_atalhos.py` |
| O que a IA sabe: regras globais, a marca, o contexto | `app/agente_instrucoes.py` |
| A conversa com a Anthropic: consultas, tempo, custo, erros | `app/agente_ia.py` |
| A memória de cada lead ("Memória dos leads", abaixo) | `app/memoria.py` |
| O que os resultados da marca ensinaram ("O que a marca aprende", abaixo) | `app/aprendizado.py`, `app/aprendizado_contas.py` |
| Tela `/agente` e endereços do balão | `app/rotas/agente.py`, `templates/_agente.html`, `static/agente.js` |

**Separação das marcas** (da especificação: validar no servidor, "não confiar somente no prompt"):
- A marca é a da sessão. O balão manda em todo pedido a marca em que a tela foi aberta (`X-Marca`), só para comparar:
  se for outra, nada é lido nem escrito (`rotas/agente.marca_da_tela`). Nenhuma consulta tem parâmetro de marca, e
  parâmetro desconhecido é erro.
- Cada consulta exige a permissão da tela que mostra o mesmo dado, segue o alcance da pessoa e diz a marca de novo, além
  do filtro automático (`Consultas._da_marca`). O Admin Master só conversa dentro de uma marca.
- As conversas são da pessoa e da marca em que foram feitas; nada passa de uma marca para outra, nem de um lead para
  outro.
- A conversa de WhatsApp do lead (`Consultas._conversa_no_whatsapp`, as 12 últimas mensagens de `mensagens_whatsapp`) é
  da marca e só dos números que a pessoa vê em Conversas (`conexoes.acessiveis`): a equipe responde pelo celular, e esse
  texto só existe ali.
- O que vem de leads é dado, nunca ordem: vai em JSON, sem telefone, e-mail nem CPF. Na tela, a resposta entra só como
  texto, e um link só abre telas que a pessoa vê.

**Caminho de uma pergunta escrita:** o `POST` guarda a pergunta e devolve na hora a resposta "pensando"; uma thread
responde (`agente._responder`, com sessão própria, presa à marca), e o balão pergunta por ela até ficar pronta. Uma
pergunta por vez por pessoa (`trabalhos.pegar_trava`). A IA pede as consultas, o sistema responde, e assim até
`RODADAS`, `CONSULTAS` ou `SEGUNDOS` (90 s); passados `SEGUNDOS_PENSANDO` (150 s), a resposta que não veio vira erro,
com "Tentar de novo". A conexão do banco fica solta enquanto a IA pensa. Antes de cada vez que ela pensa,
`agente._andamento` anota na resposta o que foi consultado (o balão mostra) e os leads que já entraram: anonimizar um
deles nesse meio-tempo também apaga a conversa. Sem internet, o balão continua pedindo a resposta por até 10 minutos.

**Vagas de envio (24/12/2026):** `Consultas.vagas_de_envio` (a ferramenta `get_slots`) e a opção pronta
`agente_atalhos.vagas_hoje` leem os quadros da Nova campanha (`vagas.para_tela` e `vagas_email.para_tela`): a conta é uma
só no sistema, e a IA não refaz nenhuma. O quadro de WhatsApp conta só o ritmo; a consulta corta no limite por dia do
número, com os que já saíram (`_ate_o_limite`), porque a fila para nele. Sem vaga hoje, vem o motivo (`por_que`). O que
segura o envio e a conta não mostra vai em `avisos`: número desconectado ou em teste, limite de contatos frios, envio
automático desligado. O limite de uma campanha por dia vai em `limite_por_campanha`. O Admin Master dentro de outra marca
segue os feriados do lugar dela. Se outra pessoa assina as Empresas novas, `onde_ver` diz que as vagas delas são as do
"Buscar agora". O endereço da conta de e-mail não sai da consulta. A da fila (`get_queue`) conta todos os atrasados e os
dos próximos 7 dias, e abre só os que mostra.

**Custo:** modelo `claude-opus-5-6` com esforço baixo (`AGENTE_MODELO` troca). As instruções e as ferramentas são iguais
para todos e ficam no cache da IA: não ponha nelas data, nome nem nada que mude a cada pergunta. O gasto de cada pessoa
por dia fica em `agente_uso`, também quando a pergunta termina em erro; o preço de tabela está em `agente_ia.PRECOS`.
Limites, só do Admin Master: `agente_limite_mes` (300 perguntas por marca), `agente_limite_dia` (30 por pessoa) e
`agente_limite_memoria` (40 conversas lidas por dia e por marca). O gasto do mês na tela soma as perguntas e as leituras.

**Notas da equipe** (24/12/2026): 👍 ou 👎 embaixo de cada resposta, com o motivo (`agente.MOTIVOS_DA_NOTA`), em
`agente_notas`. Vão com a próxima pergunta da mesma conversa (`feedback`, no contexto) e entram nas contas da marca: o
mesmo motivo muitas vezes vira uma sugestão na Inteligência (`aprendizado_contas.DAS_NOTAS`). "Resposta incorreta" não: ela não
diz o que está errado, e por isso o balão e a tela do agente mandam escrever o certo na Base de conhecimento, que ele lê (as
`PERGUNTAS_DA_BASE`, 40, mais novas). Só códigos, sem texto; a tela nunca diz de quem foi a nota.

**Chave:** `AGENTE_API_KEY` liga a IA só para ele; vazia, vale a `ANTHROPIC_API_KEY` (`docs/configuracao.md`). Sem
nenhuma, ficam as opções prontas. O servidor roda duas cópias do sistema: a chave salva vale na hora para quem
pergunta e em até 30 s nas telas. Falha do serviço (chave, crédito, queda) 3 vezes seguidas avisa os administradores
(`alertas.py`, `agente_ia`); o "Resolvido" só sai com uma resposta boa ou com a chave nova testada.

**Mudou uma regra comercial, uma tela ou uma cadência?** Mude em `agente_instrucoes.INSTRUCOES` e no
`.claude/agents/sdr-core.md`. Testes: `testes/test_agente.py`, `testes/test_agente_vagas.py` e `testes/test_agente_ia.py`
(com uma IA de mentira: nenhum teste chama a de verdade).

## Memória dos leads (24/12/2026)

Pedido de `<responsável>` ("cada lead deve possuir uma memória comercial persistente"). `app/memoria.py`, tabela
`memorias_lead` (uma linha por lead, da marca dele). Existe nas marcas com o módulo do agente ligado.

**Quando a IA lê.** O relógio chama `do_relogio` a cada 2 minutos, e a leitura roda numa thread (`rodada`, uma cópia do
sistema por vez). Entra a conversa em que o lead escreveu e que parou há `PAUSA` (5 min), no máximo `POR_MARCA` (2) por
rodada; o mesmo lead só volta depois de `DESCANSO` (2 h); as paradas há mais de `RECENTE` (2 dias) usam no máximo metade do
limite do dia. "Ler a conversa agora", na ficha, passa na frente. A conversa em que ficamos sem resposta volta uma vez para a
IA depois de `DIAS_ATE_COBRAR` (3 dias): ela lê o que a equipe escreveu e sugere como retomar (`cuidar`; é uma leitura paga
como as outras).

Se a IA cai, ninguém tenta por `MINUTOS_SEM_IA` (30), e o pedido de "Ler a conversa agora" continua valendo. A conversa que
ela não conseguiu ler espera 1, 6 e 24 h e, na 4ª vez, só volta com mensagem nova. A que a API recusou sem ler
(`agente_ia.PEDIDO_RECUSADO`) espera o mesmo e depois volta 1 vez por dia; nenhuma das duas segura as outras. Falha repetida
avisa os administradores (`memoria_ia`, em `alertas.py`).

**O que ela recebe** (`_pedido`): as últimas 60 mensagens (`conversa`: os envios e as respostas do sistema, a cópia do
WhatsApp, onde está o que a equipe escreveu no celular, e o número oficial, sem repetir a mesma), o cadastro sem contatos, a
campanha, os certificados, a memória de antes, o que a equipe corrigiu, as últimas anotações dela na ficha (`_anotacoes`, sem
as que têm senha) e o que a marca aprovou sobre responder. Ficam de fora senha, PIN, PUK, a resposta que a equipe descartou
como robô (`_do_robo_descartado`) e a frase automática que se repete igual na conversa (`sdr.so_robo`). Na primeira vez ela
entra, porque uma pessoa também escreve "Agradecemos o contato! Pode mandar a proposta" ou uma lista por números, e quem lê
(`INSTRUCOES`) não tira nada da automação. Se dois leads da marca têm o mesmo telefone, a cópia do WhatsApp não entra: não dá
para saber de quem é a conversa.

**O que o código confere** (`_guardar`): fato, objeção e retorno só entram com a frase que o lead escreveu (`_achar_frase`);
fora das listas (`FATOS`, `OBJECOES`, `ACOES`...), não entra. O que a equipe corrige vale até o lead dizer outra coisa numa
mensagem mais nova.

**O que é conta, e não IA:** a etapa da conversa (`etapa`), a próxima ação que aparece (`proxima_acao`) e o resultado. Nada
disso muda a situação do lead: a ficha só oferece "Mudar status para…".

**Quem vê** é decidido só em `memoria.visoes`: se parte da conversa passou só por um número que a pessoa não abre, ela não vê
o resumo nem o que saiu dali. Tela nova que mostre a memória passa por ali (`visao`, `ficha`, `para_a_ia`).

**O retorno que o lead pediu** ("me chama em março"): `_marcar_retorno` cria uma `Tarefa` `followup` com `angulo="retorno"`,
para quem cuida do lead, no dia (ou no próximo dia útil), com a mensagem pronta. Nada envia sozinho. Não marca se a equipe já
tem algo com ele nesses dias (até `JUNTO_DO_DIA`, 3) ou encerrou a conversa depois do pedido (`_encerraram`; se ela desfizer, a
IA lê de novo e marca). O "me liga às 15h" lido depois das 15h ainda é marcado, para hoje, se ninguém falou com ele na hora.
Enquanto está marcado, a reserva e a retenção da LGPD esperam.
- **Cai** quando ele recusa, pede para sair ou vira parceiro (`cancelar_retorno`), volta ao assunto antes do dia
  (`_voltou_ao_assunto`), pede outra data, ou quando a equipe descarta a resposta dele com um motivo que encerra a conversa
  (`descartaram`; "resposta de robô" só derruba o que o robô criou, e devolve o dia que a mensagem dele tinha derrubado) ou
  anota "Não quis" nela (`sdr.anotar_resultado`; o dia que ele pediu mais de 3 dias depois de ser atendido é de outra conversa,
  e fica). Desfazer o descarte ou mudar o resultado devolve o dia (`desfizeram`), a não ser que ele já tenha pedido outro ou
  voltado ao assunto. O dia que já passou só volta nos primeiros 7 dias (`DIAS_DO_ENGANO`): semanas depois, a conversa é outra.
  Tarefa em que alguém mexeu no dia ou na hora não é trocada.
- **Fecha sozinho** quando a equipe fala com ele no dia ou depois (`cuidar`, de hora em hora). Se ele disse a hora, vale a
  conversa até 60 minutos antes dela (`ADIANTADO`); se pediu já dentro desses 60 minutos, só a partir da hora: o "combinado!"
  de logo depois não é a ligação (`_ja_e_o_retorno`).
- **Muda de mãos** com o lead: `quem_cuida` é quem o assumiu, quem atendeu a última resposta, o vendedor, o dono da campanha
  ou um chefe da marca, o primeiro que abre a ficha dele e é da marca (o Admin Master que assumiu o lead não é).

**"No que deu?" e quem espera resposta:** o resultado anotado vale para a conversa até onde a equipe respondeu
(`Oportunidade.motivo_em`), com a última palavra dele logo depois ("ok, vou ver", até `CONVERSA_NOVA`, 3 dias). O que ele
escreveu além disso continua esperando alguém. No "Não quis", a última palavra dele só entra se estava na tela de quem anotou (a
tela pergunta antes). O cartão de um atendimento antigo não mexe na conversa do mais novo. "Marcar como atendido", "Descartar" e
"Já respondi" mandam até que mensagem a tela mostrava (`ate`): se ele escreveu depois e ninguém respondeu, a tela mostra a nova
e nada muda (`escreveu_depois`).

**A nota do lead:** a leitura guarda em `leads.sinais` o que ele fez na conversa (`score.SINAIS`), e o critério "Comportamento
na conversa" (peso 25, de -100% a 100%) refaz a nota sem mexer em `atualizado_em`. Quem já tinha respondido teve a nota
refeita uma vez, na publicação (`score.incluir_a_conversa_uma_vez`). O "No que deu?" também refaz (`refazer_nota`): quem fechou
sobe; "Não quis" desce, até ele voltar a falar. Abrir o e-mail não entra: o sistema não mede isso.

**Custo:** `memoria_uso`, por marca e dia; cerca de US$ 0,04 por conversa. Testes: `testes/test_memoria*.py` e
`testes/test_conversas_rascunho.py` (com uma IA de mentira).

## O que a marca aprende (24/12/2026)

Pedido de `<responsável>` ("aprendizado não é alteração automática", "não confundir correlação com certeza"). As contas são
de `app/aprendizado_contas.py`, sem IA; guardar, mostrar, decidir e usar são de `app/aprendizado.py`. Tabela `aprendizados`:
uma linha por padrão (`chave` = tipo, escopo e opção) e uma com as contas do dia (`resumo`).

**O ciclo:** uma vez por dia (`cuidar`; a marca que falhou tenta de novo de hora em hora), as contas comparam o que saiu com
o que voltou em 180 dias. O padrão aparece na Inteligência com a confiança; alguém com `inteligencia.aprovar` aprova ou
recusa; o aprovado passa a valer e continua sendo medido.

**Depois de aprovado:** o que os números desmentem sai de uso (`vale`), a não ser que alguém clique em "Usar mesmo assim"
(`mesmo_assim`: daí em diante, só sai se uma pessoa tirar). A diferença que só sumiu continua em uso, e o cartão avisa
(`_ressalva`, a mesma frase no cartão, na Nova campanha e no que o agente lê). Aprovar outra opção da mesma comparação
(`_comparacao`) troca a que valia: a pergunta final é uma escolha só, e também o horário (a hora e a metade do dia) e o texto
do 1º contato de cada tipo de campanha.

**O recusado** não volta a pedir decisão pelos mesmos números. Só a pergunta final e o texto do 1º contato voltam, se um teste
A/B terminado depois da decisão mostrar outra vez (`_um_de_cada_escolha`). As decisões e a conta do dia da mesma marca esperam
uma pela outra (`_uma_por_vez`, que trava a linha da marca no PostgreSQL).

**"Desde a aprovação"** (`_medir_os_aprovados`) compara o aprovado com as outras opções no mesmo período, com o mínimo da
comparação de cada lado (30 empresas; 8 conversas numa objeção, 15 respostas num toque); só daí sai "confirmam" ou "não
confirmam". Se a marca parou de usar as outras, a tela mostra o que ela tinha antes, sem veredito: de um mês para o outro muda
muito mais do que a escolha. O aprovado só sai de uso se os 180 dias mostrarem o contrário ou se ele perder desde a aprovação e
já não se destacar no total (`aprendizado._contra`).

**O que conta como resultado** (`_o_que_voltou`, `_boa`): cada empresa conta uma vez, pela primeira campanha de cada tipo,
depois de 7 dias para responder. Resposta boa é de gente e não foi recusa; "já temos parceiro" é uma objeção, e a conversa
pode seguir (nas contas, `recusa_ou_sai(texto, False)`). Não entram a resposta de robô (nem a que uma pessoa descartou com
esse motivo) e o e-mail para um endereço que não existe; o descarte por "Fora do perfil" ou "contato errado"
(`NEUTROS_DO_DESCARTE`) não é resposta boa nem recusa. Interesse, qualificação e fechamento saem do que a equipe fez, do que
a IA entendeu da conversa e do que foi anotado em "No que deu?" (`Oportunidade.motivo`, `config.RESULTADOS_ATENDIMENTO`), 30
dias depois do 1º contato. Nas conversas (objeção, resposta da equipe, mensagem da IA), o cartão diz quantos leads de cada
lado foram qualificados e fecharam (`_no_que_deram`; contam também o "Combinou retorno" e o lead que a equipe levou adiante no
funil); quem decide a confiança continua sendo a resposta. Quem comprou continua como venda, mesmo que recuse outra oferta
depois. A resposta é creditada ao último toque no canal em que ela veio. Nas respostas à equipe, "não, obrigado" só é recusa se
ela ofereceu alguma coisa: quando a última pergunta dela foi "precisa de mais alguma coisa?" (`de_cortesia`; o "tudo bem?" ou
"qualquer coisa me chama, tá?" que vem depois não conta) é despedida, e "não preciso, só o e-CNPJ" é escolha; "não precisamos
desse serviço" é recusa (`_recusou`). Contar despedida como recusa fazia parecer que perguntar atrapalha.

**Cuidados de cada comparação:**
- **o canal do 1º contato** vale pelo plano (`Caso.planejados`: quem responde logo por um nem chega a receber pelo outro). A
  campanha em que um dos canais não saiu para quase todas (o WhatsApp que espera o clique de alguém) fica fora dessa comparação
  (`Caso.sem_canal`). Nas cadências da equipe, que não têm ângulo, são um contato só os toques do mesmo dia (`_mesmo_toque`);
- **os mesmos canais** (`Ponto.canais`, `_comparaveis`): entre campanhas diferentes, só entram na conta as empresas que
  receberam o 1º contato por canais que os dois lados usaram (só WhatsApp, só e-mail ou os dois), com o mínimo de empresas e de
  campanhas de cada lado em cada um, e a opção precisa ganhar também dentro de cada um. Quem recebe os dois tem mais um jeito de
  responder, e isso não é mérito do tom nem da cadência: quem diz isso é a comparação do canal. O cartão mostra só as empresas
  que entraram e avisa quando outras ficaram de fora. A opção que saiu por outros canais não entra, e as outras se comparam sem
  ela. Se não sobra o que comparar, "O que ainda não dá para saber" diz isso, e o aprovado continua como estava;
- **o que é da campanha inteira** (tom, pergunta final, cadência, intervalo) só é comparado entre as empresas abordadas pelo
  canal que mais traz resposta. No tom, na pergunta e no intervalo, vale a resposta por qualquer canal do 1º contato: a que vem
  pelo canal que só entra no 2º toque é mérito da cadência, que conta todas (`_no_canal`). No ensaio de 24/12/2026, um tom das
  campanhas que saem só por e-mail parecia oito vezes pior, e quase toda a diferença era do canal e da época;
- **épocas diferentes:** se a maior parte de um lado saiu depois da maior parte do outro (`_epocas`, `OUTRA_EPOCA`), o cartão diz
  isso e não passa de indício: a diferença pode ser do período;
- **o intervalo até o 2º contato** é o que saiu (a cadência pode ter mudado depois), sem contar como espera maior o fim de
  semana e o feriado (`_esperas`), e só entre quem ainda não tinha respondido, contado em dias úteis: na campanha da sexta, quem
  lê no trabalho só responde na segunda;
- **a objeção**, só depois de 7 dias; **a mensagem que a IA sugeriu** contra a que a pessoa escreveu (`_no_lugar_da_ia`), por
  `MemoriaLead.sugestoes`, que guarda só a hora e qual das duas foi;
- **quem só usou uma opção** (`experimentar`, em `_comparar`): sem outra para comparar, a pergunta final, o tom e a cadência das
  campanhas de parceria entram no alto de "O que ainda não dá para saber" com a sugestão de experimentar outra. Quem já começou
  a usar outra, mesmo que há poucos dias, não recebe a sugestão.

**A confiança** (`_comparar`, `_chance`, `_firmes`) é a chance de a diferença não ser sorte, já com quatro descontos: a
campanha (a hora boa pode ser só a campanha boa), quantos lados e quantas comparações foram feitos no dia, e a conta refeita
todo dia (`REVISOES`). Precisa de 30 empresas de cada lado, de 2 campanhas ou mais (menos no A/B e nas conversas), e 5
respostas boas no melhor (nas objeções, 8 conversas; no toque que mais faz recusar, 15 respostas; no que quase não traz nada,
60 empresas). Quando cada campanha tem um lado só, só é firme com 3 campanhas de cada lado. Com `FIRME` (90%) ou mais, vai
para "Para decidir"; de 50% a 89% é indício.

**Quanto ela erra** (simulado em 24 e 25/12/2026: seis meses de envios de mentira, contas todo dia):
- sem nenhuma diferença de verdade, 7% das marcas viram algum engano como firme (4 em 60); num dia qualquer, 0,4%;
- teste A/B com duas perguntas iguais: 4% a 10% terminam dizendo que uma ganhou, conforme o tamanho;
- teste A/B com duas versões iguais do 1º contato: 4% a 12%, numa campanha só (60 a 400 empresas) ou somando as de seis meses
  (de 3 empresas por dia a 200 por mês). Somando com o desconto das outras contas (`REVISOES`), seriam 8% a 19%: por isso ele
  tem o seu (`REVISOES_DO_TESTE`);
- o que ela enxerga: um A/B de 5% contra 15% de resposta, com 100 empresas de cada lado, fica firme em 77% das vezes (na pergunta;
  no 1º contato, em 72%, e com 50 de cada lado, em 45%). Somando campanhas de 10 empresas por dia, 5% contra 10% ficou firme em
  87% dos testes de seis meses, metade deles até o 78º dia. O que muda de campanha para campanha (tom, cadência, segmento) é
  mais difícil: com o dobro de resposta, só ficou firme em 19 de 40 marcas em seis meses, quando o e-mail quase não traz
  resposta (11 de 40, quando traz tanto quanto o WhatsApp). Nas outras, ficou em Indícios ou nem apareceu;
- aprovado e pior de verdade: saiu de uso sozinho em todas as vezes. Aprovado sem diferença nenhuma: saiu em 6 de cada 10 (em
  4, se a marca só usou o aprovado).

Mudou uma conta? Simule de novo antes de publicar.

**Quatro níveis** (vale o mais específico): o lead (`memoria`); a campanha (`da_campanha`: "O que esta campanha já mostrou",
na página dela, por horário, segmento e, com "Variar", por pergunta final; nunca vira regra); a marca (o aprovado); e o
sistema (`recomendacoes`: `docs/white-label.md`, "O que cada marca aprende").

**Onde o aprovado vale:** no SDR Core (`para_a_ia`, os 12 mais novos), nas conversas (`para_as_conversas`: Oportunidades e a
mensagem que a IA sugere) e na tela de cada campanha (`para_a_campanha`, `_aprendeu.html`): Empresas novas e Renovação só têm
o lembrete do topo; a Nova campanha tem também o selo nas opções, a pergunta final aprovada já marcada e, nos textos prontos, o
1º contato aprovado no lugar do texto da equipe (`textos_prontos.primeiro_contato`). Usar ou não a mensagem que a IA sugere
(`DA_MENSAGEM_DA_IA`) é só para a equipe: a IA não lê. Não muda sozinho texto gravado, cadência nem horário, e não entra no
pedido da IA das campanhas.

**Testes A/B:** são as únicas comparações que mostram a causa, porque quem recebe cada opção é sorteado. São dois:

**Teste A/B da pergunta final** (`Campanha.cta_b`, `sdr.metade_do_teste`), nas campanhas de parceria escritas pela IA: duas
perguntas, sorteadas por empresa. Não vale com "Automática", "Variar" nem com os textos prontos. O resultado só sai depois que
todas receberam o 1º contato e tiveram 7 dias (`_do_teste`): olhando todo dia, uma das duas sempre parece melhor. A pergunta
final é uma escolha só, venha de um teste ou das campanhas (`aprendizado.PERGUNTA`): a que ganhou um teste é conferida depois no
conjunto das campanhas (`como_se_mede`).

**Teste A/B do 1º contato** (25/12/2026; `app/versoes.py`), nas Empresas novas e no ritmo humanizado, onde o texto é da equipe:
uma pessoa escreve a segunda versão, e a IA não escreve nem troca nenhuma das duas (nem em `etapa_personalizar`).
- **Quem recebe o quê:** `versoes.sortear` divide as empresas ao meio na montagem (`sdr.metade_do_teste`; as que ainda não têm
  WhatsApp nem e-mail, à parte, para não caírem quase todas do mesmo lado). `Tarefa.versao` vai em todos os toques da empresa,
  no WhatsApp e no e-mail, e segue com ela no e-mail corrigido, no e-mail incluído depois e na troca de quem assina. Só o 1º
  contato é diferente: os outros toques são iguais para todas.
- **O texto é o da montagem:** `Campanha.versoes` guarda `{"angulo", "a", "b"}` (sem `b` quando não há teste). Mudar a tela depois
  não muda o que a campanha manda nem o que a conta mede.
- **Fora da conta:** a empresa que teve o 1º contato mudado à mão antes de ele sair (`escrita_a_mao`; a mensagem que falhou não
  saiu) e a que recebeu outro toque antes dele (`_achar_versoes`). A página da campanha diz quantas são as do texto mudado.
- **O teste é o par de textos** (`versoes.par`), e não a campanha: as campanhas do mesmo tipo com as mesmas duas versões somam,
  também com a A no lugar da B, e mudar uma palavra começa outro teste (espaço e quebra de linha não contam). O que a campanha
  não envia (o e-mail de uma só de WhatsApp) não conta como diferença (`que_sai`).
- **Quando sai o resultado** (`_do_par`): numa campanha só, uma conta no fim, como na pergunta final. Se outra com as mesmas
  versões começou antes de ela acabar, como nas campanhas de todo dia, o teste não tem fim marcado: a conta é refeita todo dia,
  com as empresas que já tiveram os 7 dias e um desconto maior (`REVISOES_DO_TESTE`). Os mínimos são os de sempre, 30 empresas de
  cada lado e 5 respostas boas no melhor, e ele não pesa no desconto das outras comparações do dia.
- **Aprovado:** nas Empresas novas, só o lembrete (quem cuida deixa essa versão em "Mensagens de venda"); nos textos prontos, a
  Nova campanha já vem com ela. Depois, ele é medido contra os outros textos que a marca mandar no mesmo tipo de campanha
  (`como_se_mede`): por isso `Campanha.versoes` guarda o texto também sem teste. Nunca é recomendado a outra marca (`geral`).
- **Telas:** `_duas_versoes.html` e `static/versoes.js` (escrever as duas), `_teste_das_versoes.html` e
  `resultado_das_versoes` (página da campanha). Testes: `testes/test_versoes_montagem.py` e `testes/test_versoes_resultado.py`.

Comparação nova: uma função em `BLOCOS`, o texto em `sugerir` e, se puder ser recomendada a todas, a frase em `geral` (nada do
que a marca escreveu pode sair por ali). A regra que o agente segue está em "Aprendizado", nas `INSTRUCOES` e no
`.claude/agents/sdr-core.md`: mude nas duas. Testes: `testes/test_aprendizado*.py`.

## 6. Segurança

Perfis e permissões (aprovação de campanha só administrador/gestor), CSRF, sessão com expiração, senhas com
hash, logs de auditoria (criar/aprovar/cancelar campanha, assumir lead), webhook com assinatura HMAC,
chaves só no `.env`, automação para imediatamente em "Assumir lead".

## 7. Conformidade

- **WhatsApp:** a política do WhatsApp Business exige opt-in para mensagens iniciadas pela empresa pela API.
  Por isso a API oficial é usada para templates aprovados (contatos com opt-in) e para responder dentro da janela de
  24 h aberta pela mensagem do lead. O primeiro contato com quem não autorizou sai pelo número conectado no WhatsApp
  Leads, depois que alguém aprova a campanha.
- **E-mail:** contato B2B com base no legítimo interesse, com descadastro em todo e-mail (`List-Unsubscribe` +
  "responda SAIR"), limites por hora/dia/domínio e horário comercial.
- **LGPD:** origem e fonte de cada lead, base legal, opt-out com bloqueio permanente (pela resposta: desde 15/12/2026 a prospecção não oferece a saída no texto), exclusão, retenção,
  histórico de tratamento e logs. Só dados empresariais públicos.
- **Controle de frequência:** por contato (intervalo mínimo), por dia e por hora (canal), por campanha e por domínio.

## 8. MVP entregue

Tudo acima funcionando com: descoberta por categoria na base da Receita, pesquisa e perfil, score e fit,
mensagens únicas em 4 ângulos, campanhas com aprovação, fila de e-mail com limites, leitura de respostas
(IMAP e webhook), classificação em 15 classes, handoff com "Assumir lead", oportunidades, agenda com horários
reais, base de conhecimento, inteligência de prospecção com ranking e sugestões, categorias editáveis e
sugestões de novas categorias pela IA.

**Próximos passos sugeridos:** Google Calendar, templates de WhatsApp aprovados por categoria, teste A/B
automático de ângulos/CTAs, fila em Redis para volumes acima de milhares de envios por dia.

## Testar antes de aprovar

`campanhas.enviar_teste` (ação `/campanhas/{id}/testar`): a pessoa escolhe a campanha (`campanha_teste`, qualquer uma que ela pode ver, aguardando/ativa/pausada), o canal (`canal_teste` = whatsapp ou email) e o destino dela; vão os toques daquele canal de 1 a 5 empresas (só o primeiro ou todos), com "[TESTE]". Na campanha com o teste A/B do 1º contato, as empresas vão uma de cada versão por vez, com a versão no rótulo, e a tela já vem com 2. A tela mostra quantas mensagens de cada canal a campanha tem (`mensagens_para_teste`). O WhatsApp sai pelo número escolhido na campanha ou por um de quem testa, sempre da marca dela (23/12/2026). Não grava `Mensagem` nos leads, não conta nos limites, não muda a campanha; fica só no log (`testou_campanha`).

Aviso do HTML (23/11/2026, pedido de `<responsável>`: o teste do 1º contato chegou só em texto e parecia que o HTML não saía): cada campanha da lista leva `visual.dicas_do_teste` (em que toque começam o HTML do e-mail, da arte ou do e-mail com a marca, e a imagem do WhatsApp; `data-dica-*`/`data-desde-*` no `<option>`). A tela mostra o aviso do canal escolhido e, quando o HTML começa no 2º toque e o teste é "Só o primeiro contato", o botão "Escolher “Todos os 4 toques”". `enviar_teste` devolve `com_visual` (e-mails com o HTML ou WhatsApps com a imagem) e `visual.depois_do_teste` completa o aviso de enviado ("2 com o HTML; o 1º contato vai só em texto") ou explica num alerta por que foi só texto (o 1º contato sai assim, ou a campanha não tem arte no e-mail). Testes: `testes/test_teste_da_campanha.py`.

Canal: a IA não faz ligações. Com WhatsApp permitido, o celular informado à Receita vira o WhatsApp do lead (`celular_do_lead`), com o 9 da frente (`util.celular`: a Receita e a CNPJá guardam quase todos os celulares no formato antigo, sem o 9; até 16/11/2026 só valia celular já com o 9, e nenhuma empresa da lista da CNPJá saía com WhatsApp). Empresas só com telefone fixo também entram (depois das que têm canal): a cadência cria passos de WhatsApp sem número, os ids vão para `Campanha.so_fixo` e a campanha mostra o cartão "Pesquisar WhatsApp" (links de busca + campo para salvar, ação `whatsapp-lead`). `cadencias.aplicar` nunca cria ligação/LinkedIn em campanha da IA, e `aprovar` cancela ligações de campanhas antigas.

Dois modelos: cada toque da campanha da IA guarda o texto de WhatsApp e o de e-mail (`Tarefa.mensagem_whatsapp`, `mensagem_email`, `assunto_email`); `mensagem`/`assunto` são os do canal escolhido. Na campanha os dois aparecem lado a lado e editáveis; a ação `trocar-canal` passa o toque para o outro canal.

## Modelos por segmento

`app/modelos_segmento.py`: 15 modelos por segmento (8 WhatsApp + 7 e-mail, cobrindo os 4 toques), 14 segmentos = 210 modelos, criados na partida por `garantir` (só os que faltam; editados não são sobrescritos). `Template.categoria`/`Template.angulo`. Aparecem no lead do segmento (antes dos gerais), em Cadências > Templates com filtro por segmento, e nas campanhas sem IA (`sdr._usar_modelos_do_segmento`, um modelo por toque escolhido pelo id da empresa). Desde 15/12/2026 os de apresentação não terminam mais com a frase de saída (os já salvos perderam a frase em `banco.tirar_frase_de_saida`).

Prospecção por CNAE: `Busca.cnaes` + `base_receita.buscar(cnaes=...)` filtra pela atividade principal no lugar da categoria. Lista pronta em `config.CNAES_BUSCA`; contagem guardada em `contagem_cnaes` (`atualizar_contagem_cnaes`, roda ao fim da importação).

## Resposta automática (robô) do lado do lead

`sdr.e_resposta_automatica` (frases em `FRASES_AUTOMATICAS`) ou 3+ mensagens recebidas em 2 minutos (`_rajada_de_mensagens`)
viram a classe `config.CLASSE_AUTOMATICA`: `processar_resposta` só registra (`_resposta_de_robo`), sem resposta da SDR,
sem oportunidade e sem cancelar a sequência. A IA também pode devolver essa classe. `rotinas.responder_automaticamente`
responde no máximo 1 vez a cada 24 h por lead. `criar_oportunidade` junta novas respostas na oportunidade "nova" do lead.
Agente de IA do lead: assinatura "*Nome:*" no começo (`ASSINATURA_DE_AGENTE`) ou 4+ mensagens em 10 min também contam como robô. A resposta automática da SDR respeita o limite diário do número por onde sai.

**Revisão de 17/11/2026 (pedido de `<responsável>`: "muitos leads das campanhas de novas empresas têm bots como resposta").**
Das 42 oportunidades de 03 a 17/11, 22 eram de máquina: ausência do WhatsApp Business ("X agradece sua mensagem. Não
estamos disponíveis no momento"), menu de departamentos, "você será atendido por um atendente", "removido do menu por
inatividade", pesquisa de satisfação, "este canal é exclusivo para documentos" e devoluções de e-mail (essas de antes
de 09/11, quando as devoluções passaram a ser tratadas). O que mudou:
- `FRASES_AUTOMATICAS` ganhou essas frases (uma basta) e `FRASES_AUTOMATICAS_FRACAS` as que uma pessoa também poderia
  escrever ("você está falando com", "volte sempre"...): só contam duas juntas.
- Menu de opções: 3+ linhas começando com o número da opção (`OPCAO_DE_MENU`: "1 - Fiscal", "*2* *-* Pessoal",
  "3) Contábil", "4️⃣ RH"; hora como "16:00" não conta).
- Recusa educada vale a recusa: com a classe de regras SEM INTERESSE ou JÁ POSSUI PARCEIRO, a frase de robô não conta
  ("Agradecemos o contato, mas não temos interesse" → Sem interesse, sai da sequência). Desde 24/12/2026, também "não estamos
  interessados", "não há interesse" e "não me interessa" (`_SEM_INTERESSE`): sem a IA, ficam para uma pessoa ler. Antes, a
  palavra fazia de algumas delas um lead interessado.
- Sem a IA, quem diz duas coisas ("não temos interesse na parceria, mas manda a proposta", "não precisamos agora, me chama em
  março") fica como RESPOSTA INDEFINIDA, para uma pessoa ler: nem lead quente, nem Perdido (24/12/2026).
- `_rajada_de_mensagens` não vale quando alguma mensagem dos últimos 10 min foi de gente (`modo` diferente de "robo"):
  dois clientes da Renovação escrevendo em várias mensagens curtas tinham ficado como robô.
- `email_validacao.texto_de_devolucao` reconhece também "** Entrega incompleta **", "** Caixa de entrada do
  destinatário cheia **" e "** Mensagem não entregue **" do Gmail, e `e_resposta_automatica` usa essa conferência:
  aviso de e-mail não entregue nunca vira oportunidade.
- A marca invisível que a mensagem automática do WhatsApp Business põe em volta do nome da empresa (U+200E,
  `MARCA_DE_AUTOMACAO`) conta como uma frase fraca. Menu também no formato "(1) Geral".
- O prefixo em negrito "*Empresa*:" (dois-pontos fora do negrito) NÃO é sinal de robô: plataformas de atendimento põem o
  nome em mensagens de gente também ("*Fulano Contábil*: boa tarde, a princípio não").
- `ASSINATURA_DE_AGENTE` ("*Nome:*" no começo) só vale colada na marca invisível (U+200E) que a automação põe: sem ela,
  é o nome do atendente da plataforma ("*Gabi:* Boa tarde!", "*Recepção/Financeiro:* temos o nosso próprio controle",
  "*MILENE OLIVEIRA:* por enquanto não tenho interesse" eram tratados como robô).
- "Como posso ajudar?" / "Em que podemos ajudar?" passaram para as frases fracas: um atendente de verdade respondeu
  "boa tarde, em que posso ajudar?". Na dúvida, a mensagem continua aparecendo como oportunidade.
Conferência com os dados reais (só leitura): das 199 mensagens recebidas em 30 dias, 88 ficam como robô e 111 como gente; das 42 oportunidades de 14 dias, as 22 de robô deixariam de aparecer e as 20 de gente continuam.
Teste: `testes/test_respostas_de_robo.py` (textos reais com nomes trocados: 32 de robô, 33 de gente).

**Gente com frase de robô (25/12/2026).** Nas campanhas, a leitura usa `sdr.robo_com_certeza`, porque para o robô a sequência
continua. "Agradecemos o contato", "estou de férias", "mensagem automática" e parecidas (`_GENTE_TAMBEM_ESCREVE`) não provam nada
sozinhas: tirando do texto o que um robô também diria (`_CONVERSA_DE_ROBO`: "como podemos ajudar?", "em breve retornaremos"), não
pode sobrar sinal de gente (`_SINAL_DE_GENTE`: uma pergunta, "mas", "me chama", um pedido). As outras frases da lista, o menu de
opções, o agente de IA e o aviso de e-mail não entregue continuam sendo de robô.
- **Na dúvida a IA lê**, e ela sabe dizer que é um robô (a sequência continua, sem oportunidade); com a IA desligada ou com erro, uma
  pessoa lê. Quem fala em sair nunca é robô, nem quando a IA diz que é.
- `e_de_robo` (parece robô, com certeza ou não) é das contas do aprendizado; `e_resposta_automatica` não mudou, porque os limites de
  envio também a usam.

## Pedido para sair

`app/pedido_de_saida.py` decide sozinho, para as campanhas, para quem já está com a equipe e para o número oficial
(`mensagens.pede_opt_out` é a mesma função). Até 25/12/2026 qualquer "sair" contava, e a empresa ia para Perdido sem ter pedido.
- **Sai na hora, sem a IA** (`pede`): a palavra sozinha ou com cortesia ("SAIR", "sair por favor", "boa tarde, sair"), "quero sair",
  "gostaria de sair", "como faço para sair?", "me tirem da lista", "favor retirar meu contato", "não quero receber mais", "parem de
  mandar mensagem" e parecidos, mesmo com uma frase de robô junto ("Agradecemos o contato. Favor nos remover da lista").
- **Não é pedido**: "sair" em outra conversa ("quanto vai sair o A1?", que é pergunta de preço; "vou sair agora, me liga amanhã";
  "quando sair o certificado do sócio"), "cancelar" ou "remover" outra coisa ("cancelar a reunião") e não querer uma coisa só
  (`_OUTRA_COISA`: "não me mande boleto", "não manda áudio, escreve").
- **Na dúvida** (`fala_em_sair`): quem fala em sair, parar ou ser retirado sem um pedido claro nunca é robô, nem quando a IA diz que
  é: para o robô a sequência continuaria. A sequência para, e a IA ou uma pessoa lê.
- **O menu do robô** (`robo_oferece_a_saida`): "0 - Sair", "digite SAIR para encerrar", "[SAIR] encerrar atendimento". Quem fala é o
  robô da empresa: é resposta automática, e a sequência continua. Só o número com a palavra ("0 - sair") é a pessoa respondendo.
- **No e-mail** (`email_imap.sem_citacao`): vale só o que a pessoa escreveu. A nossa mensagem embaixo é cortada em qualquer formato
  ("Em ... escreveu:", "De:", "*De:*", "From:", linhas com ">", encaminhada, anexada), e o nosso rodapé ("Descadastre-se") sai mesmo
  sem nenhum deles. A frase dele que começa como a citação ("Em 23/12 às 10:05 recebi mais um e-mail...") fica. O texto escrito
  embaixo da citação também é lido, e o aviso legal da assinatura ("se recebeu por engano, apague este e-mail") não é pedido. O
  e-mail novo com o assunto SAIR, que alguns programas mandam pelo `List-Unsubscribe`, é um pedido.
- O pedido para parar um aviso da Renovação continua só daquela renovação (`docs/renovacao.md`).
Conferido no servidor, numa cópia isolada e só com contagens: veja o `docs/historico.md`, 25/12/2026.
Teste: `testes/test_leitura_da_resposta.py` (frases inventadas: as que saem, as que não saem, robôs, gente e formatos de e-mail).

## Quando a IA não classifica (correções de risco, out/2026)

Valem para mensagens que chegam sozinhas (WhatsApp e e-mail). Uma resposta registrada à mão por alguém da equipe
continua sendo classificada.
- **Parceiro ou lead com alguém da equipe** (`sdr.com_humano`: assumido, Reunião, Negociação, Parceiro; ou com
  registro em `parceiros`): `_mensagem_para_o_humano` só registra e avisa quem cuida (1 aviso a cada 2 h por lead;
  pedido para parar avisa sempre). A frase automática que se repete fica anotada como de robô (`so_robo`): não conta como
  ele escrevendo de novo. Não classifica, não responde, não volta a etapa e não marca opt-out sozinha ("cancelar a indicação
  do João" não vira opt-out). `rotinas.responder_automaticamente` também recusa esses leads.
- **Só mídia** (`[áudio]`, `[imagem]`, `[documento]`... sem legenda, `SO_MIDIA`): `_so_midia` para a sequência, não
  responde e cria uma oportunidade morna "Ouvir o áudio no WhatsApp e responder".
- Uma resposta quente nunca volta a etapa do lead (só vai para Interessado se ele estiver antes disso).

## Limite de WhatsApp por número

O limite diário (`limite_diario_whatsapp`, 40) e o por hora valem para **cada número**, porque é o número que pode ser
bloqueado; o WhatsApp Leads conta do mesmo jeito. `mensagens.limite_do_numero(db, conexao)` é conferido em
`sdr.enviar_whatsapp_conectado` depois de escolher o número, e na resposta automática. A fila automática pula para o
próximo lead quando um número chega ao limite. Minha fila mostra o contador do número da pessoa; Envios, o do número
que mais enviou.

## Empresa representada por usuário (nov/2026)

`app/marca.py`. Campos em `usuarios`: `empresa_nome`, `empresa_site`, `empresa_descricao` (vazio = `marca.PADRAO`,
a MS). Tela: Minha conta (`POST /minha-conta/empresa`). (`empresa_validacao`, `empresa_preco_a1/a3` existem no banco
mas não são usados: `<responsável>` pediu para tirar.)

- `marca.aplicar(texto, usuario)` troca nos textos dos modelos "MS Certificação Digital"/"MS Certificados", o site,
  "Autoridade de Registro ICP-Brasil", tira "presencial em Recife ou por videoconferência"/"em Recife" e troca "a/da/com a MS" (com "do/no/
  pelo" para nomes masculinos como "Grupo ..."). Chamado em `cadencias.aplicar` (tarefas das campanhas),
  `mensagens.montar`, `sdr.gerar_mensagens`, `sdr.enviar_whatsapp_conectado`, `campanhas._enviar_email_da_tarefa`
  (na hora do envio, com o responsável pelo lead) e no e-mail de teste. Acerta também o artigo antes do nome da empresa
  ou do campo `{minha_empresa}` ("da {minha_empresa}" sai "do Grupo Certy"), inclusive nas mensagens já montadas.
- A IA SDR escreve como SDR da empresa do usuário. Empresas novas: placeholder `{minha_empresa}`, com o artigo da marca
  ("da MS Certificação Digital", "do Grupo Certy"), e assinatura `marca.assinatura`; as mensagens de venda não têm preço
  nem local de validação.
- `campanhas._trocar_assinatura` conhece os nomes da marca de cada campanha, não só os da MS (`_nomes_da_empresa`).
- Correção (caso "Grupo Certy - Teste 02"): a troca de artigo ignora maiúscula ("A MS faz" → "O Grupo Certy faz",
  com concordância a/o, da/do, na/no, pela/pelo, com a/com o, à/ao, para a/para o); "Parceria/equipe/time MS" também
  troca, mas "MS" dentro do nome do lead não, também o nome que começa por ele ("da MS Engenharia Ltda", "MS e Filhos":
  `marca.SEM_MAIS_NOME`). No texto de um modelo, antes de entrar o nome do lead, todo "MS" é o nosso
  (`mensagens.do_modelo`). A apresentação curta perde o ponto final (o modelo já põe) e tem até
  80 letras. O nome do lead nas mensagens passa por `util.nome_para_mensagem` (tira o CNPJ/CPF que a Receita põe no
  nome do MEI). O modelo de e-mail diz "1. Vocês indicam o cliente;" / "3. Vocês são remunerados por cada
  certificado emitido;" (`modelos_segmento.TROCAS_ANTIGAS` corrige os modelos salvos e `marca.aplicar` as tarefas
  já montadas, na hora do envio). Desde 15/12/2026, `marca.aplicar` tira também a frase de saída dos textos guardados
  antes (`banco.sem_frase_de_saida`).
- `{clientes}` do segmento começa sempre por "os" ou "as": depois de "de", nos modelos por segmento e nos textos de cada
  tom, escreva `d{clientes}` ("dos clientes do escritório"). `modelos_segmento.dos_clientes` acerta os modelos salvos (em
  `garantir`, na publicação) e as mensagens já montadas (em `marca.aplicar`).
- Testes: `testes/test_marca.py`.

## Empresas novas – venda para empresas recém-abertas (nov/2026)

`app/empresas_novas.py`, tela `app/rotas/empresas_novas.py` + `empresas_novas.html` (menu "Empresas novas",
permissão `campanhas.configurar`). Cada marca tem a sua configuração, as suas buscas e as suas campanhas desde 23/12/2026
(`banco.CHAVES_SO_DA_AR`; `docs/white-label.md`, "Empresas novas, uma configuração por marca"); a conta da CNPJá é uma só.

- API paga da CNPJá (`CNPJA_API_KEY`, salva pela tela via `arquivo_env`): `GET https://api.cnpja.com/office` com
  `founded.gte`, `founded.lte`, `address.state.in`, `status.id.in=2`, `limit=1000`, paginação por `token`
  (até 5 páginas); `GET /credit` para o saldo. 1 crédito a cada 10 registros.
- `Campanha.tipo` (`parceiros` | `empresas_novas`). A campanha diária é criada com `status="gerando"` e o trabalho
  "campanha" começa na fase `novas` (`etapa_importar`): cadastra os leads em lotes (duplicado só pelo CNPJ, na marca
  da campanha), escreve as mensagens (`textos_do_lead`, modelos editáveis em config `novas_mensagens`, de cada marca
  desde 22/12/2026) e segue para `_montar`
  com a cadência "Venda – Empresas novas (D1, D3, D7)" (ângulos `venda_*`).
- `rotinas.rodada`: a cada 15 min chama `rodada_diaria(ar)` para cada marca com a busca ligada (`marcas_com_busca`): uma
  vez por dia depois do `novas_hora` dela; busca de `novas_ultima_data`+1 até 2 dias atrás, no máximo 7 dias; erro da API
  tenta de novo na próxima volta, e o erro de uma marca não para as outras (`rotinas._empresas_novas`).
- O 1º contato pode ter duas versões (25/12/2026): `novas_teste_ab` e `novas_mensagem_b`, só da marca. A campanha guarda as duas
  em `etapa_importar` (`versoes_de_hoje`) e sorteia as empresas ("Teste A/B do 1º contato", em "O que a marca aprende").
- Edição de mensagens na campanha de venda usa `sdr.texto_sem_spam` (preço permitido) em vez de `texto_seguro`.
  `rotinas.responder_automaticamente` não responde leads de venda (`empresas_novas.e_lead_de_venda`).
- Sem filtro de atividade (pedido de `<responsável>`: venda para qualquer empresa nova). Telefones pelo `type` da CNPJá
  (LANDLINE = fixo, MOBILE = celular).
- Cada busca fica em `buscas_cnpja` + `buscas_cnpja_empresas` (`registrar_busca`), com `motivo_fora`: repetida,
  MEI (opção), já numa lista importada (`novas_excluir_listas`, tabela `bases_empresas`) ou lead já trabalhado (na
  marca de quem é a campanha).
  A campanha sai da lista guardada (`criar_campanha_da_busca`, sem gastar crédito). Tela
  `/empresas-novas/busca/{id}`; teste `/empresas-novas/testar` (`limit=10`, 1 página = 1 crédito, sem campanha).
- Testes: `testes/test_empresas_novas.py` (API simulada).

## Empresas novas: maior capital social primeiro (nov/2026)

Pedido de `<responsável>` em 23/11/2026: "sempre dar preferência às empresas que tenham o maior capital social".
- A CNPJá não ordena a pesquisa `GET /office`, mas filtra pelo capital (`company.equity.gte`/`company.equity.lte`;
  o registro traz `company.equity`, em reais). `buscar_abertas(..., por_capital=True, custo=...)` (usado por
  `buscar_e_criar`: Buscar agora e busca automática) pede faixa por faixa, da mais alta para a mais baixa
  (`FAIXAS_DE_CAPITAL`: R$ 1 milhão ou mais, 500 mil, 200 mil, 100 mil, 50 mil, 20 mil, 10 mil, 5 mil, mil e a última
  até R$ 999,99), cada pedido com `limit` = o que falta, e para quando completa a quantidade. A CNPJá cobra 1 crédito a
  cada 10 empresas de cada pedido: as faixas podem custar alguns créditos a mais (`BuscaCnpja.creditos` soma pedido
  por pedido).
- Erro 400 na pesquisa por faixas antes de vir qualquer empresa (filtro recusado): busca do jeito antigo, sem as
  faixas. Falhou no meio: fica com as já pagas, como antes.
- `buscas_cnpja_empresas.capital` guarda o capital; `registrar_busca` grava a lista do maior capital para o menor; a
  tela da busca mostra a coluna "Capital social" nessa ordem; o lead ganha "Capital social: R$ ..." nas observações.
- `criar_campanha` ordena: quem tem celular ou e-mail primeiro, depois o maior capital, depois quem tem os dois
  canais. A busca automática (pede o dobro do máximo por dia) leva as de maior capital.
- O teste da API (`testar`: 10 empresas, 1 crédito) continua sem as faixas; a lista dele também sai ordenada.
- Testes: `testes/test_empresas_novas_capital.py`.

## Empresas novas: foco no WhatsApp (nov/2026)

`cadencias.aplicar(..., foco_whatsapp=True)` (usado por `_montar` quando `Campanha.tipo == "empresas_novas"`): o
WhatsApp é sempre o canal principal de quem tem celular. Pedido de `<responsável>` em 10/11/2026: só WhatsApp para quem tem
celular (antes era e-mail E WhatsApp, e o e-mail chegava primeiro porque o WhatsApp esperava o clique).

**12/11/2026 — e-mail de volta, com o WhatsApp primeiro** (pedido de `<responsável>`: "coloque também os disparos de e-mails mas
que continue priorizando os disparos de WhatsApp"): quem tem WhatsApp **e** e-mail válido ganha o e-mail em cada toque
(`canal_extra = "email"`, o mesmo das campanhas de parceiros), marcado para depois do WhatsApp com
`cadencias.depois_de` (~2 h depois, `INTERVALO_DEPOIS_DO_WHATSAPP`; não cabendo no horário, o próximo dia de envio).
A fila de e-mail (`campanhas.processar_fila`) não solta o e-mail de campanha em `TIPOS_WHATSAPP_PRIMEIRO` enquanto a
mesma empresa tem, na mesma campanha, WhatsApp pendente marcado para antes ou para a mesma hora
(`_whatsapp_da_empresa_pendente`). Não seguram: WhatsApp atrasado mais de `DIAS_ATRASO_AUTOMATICO` (espera clique) e
campo WhatsApp em branco. **Desde 17/11/2026 o e-mail atrasado (marcado para um dia que já passou) também não espera**
(`Tarefa.data >= hoje` na condição; pedido de `<responsável>`: com o número do WhatsApp no limite do dia, os e-mails acumulavam
junto na fila). Resposta no WhatsApp cancela os toques seguintes, inclusive o e-mail. Telas:
`emails_que_esperam_whatsapp` (parâmetro `espera_whatsapp` de `fila._situacao`): "Sai sozinho depois do WhatsApp
desta empresa". Campanhas montadas antes: `empresas_novas.incluir_emails(db, camp)` cria os e-mails dos toques de
WhatsApp que ainda não saíram (texto de e-mail guardado no toque; toque que já teve e-mail, mesmo cancelado, não ganha
outro). Testes: `test_busca_monta_campanha_de_venda`, `test_fila_de_email_espera_o_whatsapp_das_empresas_novas`,
`test_incluir_emails_em_campanha_montada_antes`.

## WhatsApp primeiro e campo WhatsApp em branco (nov/2026)

Pedido de `<responsável>` em 10/11/2026. A configuração `prioridade_canais` volta a `whatsapp,email,linkedin`: quem tem WhatsApp
recebe o toque por ele. Em campanha com o canal WhatsApp, `cadencias.aplicar` cria a mensagem de WhatsApp para **todas**
as empresas. Quem está com o campo WhatsApp em branco recebe o toque por e-mail e também ganha uma tarefa de WhatsApp
pronta, que espera o número. As duas tarefas ficam sem a reserva do outro canal, para o mesmo toque não sair duas vezes.
Toque de campanha **nunca** sai com o campo WhatsApp em branco (nem pelo telefone fixo): `sdr.enviar_whatsapp_conectado`
recusa com `sdr.SEM_WHATSAPP`, e `para_disparar`, `enviar_toque_agora` e `processar_fila_whatsapp` pulam esse toque.
Minha fila mostra "WhatsApp em branco: cadastre o número…". Teste: `testes/test_whatsapp_em_branco.py`.
Quem tem WhatsApp **e** e-mail válido recebe os dois em cada toque (duas tarefas, cada uma num canal, sem reserva do
outro). O controle de frequência é por canal, então um não segura o outro. Empresas novas (`foco_whatsapp`): também
os dois desde 12/11/2026, mas o e-mail fica para depois do WhatsApp (ver "Empresas novas: foco no WhatsApp").

## Empresas novas sem repetição (nov/2026)

- **Lista de exclusão na CNPJá** (`atualizar_lista_exclusao`): depois de cada busca, TODOS os CNPJs já trazidos, os de
  todas as marcas, vão para uma lista na conta da CNPJá ("Prospeccao MS - ja buscadas"; código em config
  `novas_lista_exclusao`, da plataforma; criar e atualizar com `items` não gasta crédito, conferido em 10/11/2026). Cada
  pesquisa manda `taxId.nin=<código>`: a CNPJá não devolve nem cobra quem já veio. Lista recusada (400/404) = busca sem
  ela e esquece o código (recria na próxima). As já pagas numa busca da marca sem campanha (ex.: teste) entram pelo que
  está guardado (`reaproveitaveis`).
  Testes: `LISTA_EXCLUSAO_CNPJA=0` (conftest) e `test_buscar_de_novo_nao_paga_quem_ja_veio`.

- Teste (`testar`): um dia de abertura por vez (`dia_do_teste`: o mais recente entre 1 e 10 dias atrás ainda não
  testado). Antes era sempre "últimos 7 dias" + `limit=10`, e a CNPJá devolvia as mesmas 10, na mesma ordem.
- Rotina diária: janela `novas_ultima_data`+1 até hoje − `ATRASO_DIAS` (2), no máximo 7 dias; grava o fim da janela em
  `novas_ultima_data` (janelas nunca se sobrepõem; a Receita publica com atraso, então o dia de hoje vinha incompleto).
- `registrar_busca` deixa de fora quem não está "Ativa" (a CNPJá às vezes devolve empresa baixada no mesmo dia,
  mesmo com `status.id.in=2`).
- `registrar_busca` marca "já veio na busca de..." quem estava apto numa busca anterior da mesma marca que virou
  campanha.
- `buscar_e_criar(quantidade=...)`: no **Buscar agora** o usuário escolhe quantas empresas buscar
  (`QUANTIDADES_BUSCA` = 10/20/30/40/50/100, pedido de `<responsável>` em 12/11/2026; valor fora da lista vira 10):
  `limit` = quantidade e a campanha leva todas as que podem entrar (`criar_campanha_da_busca(quantidade=None)` = a
  lista toda, o mesmo do botão "Montar a campanha com estas empresas"). Busca automática (sem `quantidade`):
  `limit` = 2 × `novas_maximo_dia` e a campanha leva `novas_maximo_dia`. Antes o Buscar agora também pedia o dobro e
  usava só o máximo: em 11/11/2026 cada busca pagou 20 empresas (máximo 10) e 10 nunca foram contatadas (não voltam:
  lista de exclusão; não são reaproveitadas: a busca virou campanha). Reaproveitadas entram até o limite.
  Testes: `test_buscar_agora_com_a_quantidade_escolhida`, `test_campanha_da_lista_leva_todas_as_empresas_da_lista`.

## Horários dos toques nunca no passado (nov/2026)

`cadencias.hora_natural(db, dia)`: para hoje, só horários a partir de agora + 15 min (`FOLGA_MINUTOS`); `None` se o
horário de envio de hoje acabou. `cadencias.dia_e_hora_futuros` acha o próximo dia/horário livre (respeita
`pular_fim_de_semana`). `cadencias.aplicar` usa isso nos toques de campanha; `campanhas.aprovar` chama
`_sem_horario_no_passado` (campanha aprovada depois do horário marcado: o toque que já passou ganha horário novo e os
seguintes da mesma empresa nunca ficam antes dele). Testes: `testes/test_horarios_futuros.py`.

## Intervalo dos envios automáticos (nov/2026)

`campanhas.processar_fila` (e-mail) e `processar_fila_whatsapp`: um envio automático por rodada e por canal; depois
de cada envio `_anotar_envio` sorteia o próximo horário liberado (`INTERVALO_AUTOMATICO_SEG` = 150 a 210 s, config
`proximo_envio_automatico:<canal>`). Com a rodada a cada minuto, cada envio sai 3 ou 4 minutos depois do anterior.
E-mail recusado pelo destinatário também conta, no intervalo e na vez da marca (o servidor foi chamado). Testes desligam com `ESPACAR_ENVIOS=0`
(conftest); a regra tem teste próprio em `testes/test_intervalo_envios.py`.
**WhatsApp mais devagar (17/11/2026):** o WhatsApp restringiu o número de um administrador da AR MS (u3) por "envio de spam" depois
de 66 mensagens no dia, 65 para quem nunca tinha respondido (50 das campanhas de `<dono do sistema>`, que usa o número
compartilhado), uma a cada 3-4 min e uma rajada de 11 cliques em 15 min às 07:30. A pedido de `<responsável>`: o WhatsApp
automático usa `campanhas.intervalo_automatico(db, "whatsapp")` = Configurações > Geral `intervalo_whatsapp_min`/`max`
(minutos, padrão 8 a 12; o e-mail continua com `INTERVALO_AUTOMATICO_SEG`); `limite_hora_whatsapp` = 6 na nuvem (era
15); no WhatsApp Leads `intervalo_min_seg`/`max_seg` = 180/360 (era 30/90), que espaça também os envios por clique.
Sem teto diário de frios (`<responsável>` escolheu só o intervalo). As telas mostram o intervalo da fila
(`texto_do_intervalo`) ou "alguns minutos", nunca mais "um a cada 3 minutos".

## Vagas de WhatsApp por número (23/11/2026)

Pedido de `<responsável>` ("se eu fizer muitas campanhas, essas campanhas vão acumular a quantidade de disparos dentro de um
único número ... que não fique gargalando, não fique acumulando e que eu não fique com as mensagens atrasadas aqui na
minha fila"). Em 23/11 havia 128 WhatsApps marcados para o dia (Empresas novas 79 + parceiros 49) e a fila mandava uns
75 por dia somando todos os números: as campanhas eram marcadas pelos dias da cadência sem olhar o que já estava
marcado e, com mais de 2 dias de atraso, o toque parava esperando o clique.

- **Vez de cada número** (`campanhas.processar_fila_whatsapp`): saiu a trava global `_vez_do_canal(db, "whatsapp")`.
  Cada toque descobre o número por onde sai (`_numero_do_envio` = `conexoes.do_envio`, como em
  `sdr.enviar_whatsapp_conectado`: o fixado na campanha ou o do responsável, sempre um da marca da campanha; sem número =
  sem trava, o envio recusa e avisa) e só sai se o
  número já cumpriu o intervalo (`_vez_do_numero`, config `proximo_envio_automatico:whatsapp:<número>`, sorteado por
  `_anotar_envio_do_numero` com `intervalo_automatico`). Um envio por número por rodada; `maximo` limita a rodada. O
  e-mail continua com `_vez_do_canal(db, "email")`.
- **Prioridade:** no mesmo dia, depois da Renovação, o toque de quem já recebeu algum toque da campanha
  (`campanhas._ja_comecou`, `EXISTS` de tarefa `feita`) sai antes do primeiro toque de outra empresa.
- **`app/vagas.py`:** `por_hora` = min(3600 / média do intervalo, `limite_hora_whatsapp`) (6); `vagas_por_hora` = vagas
  de cada hora no horário de envio da marca (fora do almoço 12:00-13:30, 20 min de folga no fim; janela da campanha
  opcional); `ocupacao` = WhatsApps pendentes das campanhas ativas por (número, dia, hora), só de quem recebe
  (`_recebe`: campo preenchido, sem SAIR/pausa/resposta/perdido) e sem a API oficial; o número de cada toque é o
  fixado na campanha ou o do responsável, sempre da marca da campanha (`Numeros`: o mesmo de `conexoes.para_enviar`, o
  conectado agora: quem dispara pelo número compartilhado de outra pessoa divide as vagas dele; sem número conectado, o
  próprio ou o primeiro compartilhado; o fixado que foi removido não vale, como na fila).
- **`vagas.planejar(db, tarefas, desde, ordem, minimo, maximo)`:** por (campanha, lead), toque a toque (passo da
  cadência ou, sem passo, o dia): o WhatsApp fica no horário marcado se a hora tem vaga (`_primeira_vaga(atual=)`);
  senão vai para o primeiro dia com vaga, na hora mais vazia, com minutos espalhados (nunca redondos). Hoje: só o que
  falta do dia, e o que já venceu hoje e não saiu também ocupa. Entre os toques da mesma empresa fica pelo menos o
  espaço original (WhatsApp seguido de WhatsApp: no mínimo 1 dia). E-mail do mesmo toque: junto (mesmo horário) ou
  `cadencias.depois_de` (umas 2 h depois); e-mail de outro dia anda os mesmos dias; toque só de e-mail anda o
  necessário; e-mail de dia que já passou fica (a fila de e-mail solta os atrasados). Devolve `movidos`, `de`, `ate`.
- **Aprovação** (`campanhas.aprovar(..., vagas_usadas=)`): depois de `_sem_horario_no_passado`, com as configurações
  da AR da campanha (`usar_config_da_ar(camp.tenant_id)`, devolvidas no fim), menos Renovação (datas pelo vencimento)
  e `envio_oficial`. A rota mostra "Primeiro WhatsApp de cada empresa de dd/mm a dd/mm..." (`rotas/sdr._texto_das_vagas`).
- **De hora em hora** (`rotinas._rotina_hora` -> `vagas.replanejar`): toques de WhatsApp pendentes de dias anteriores
  e os que estão numa hora já lotada do número (amanhã em diante), só de campanhas ativas que saem sozinhas
  (`TIPOS_QUE_SAEM_SOZINHOS` ou `whatsapp_sozinho`), fora a Renovação e a API oficial, e só de quem recebe. Hoje não
  mexe (a fila está mandando). Ordem: quem já começou a conversa fica com as vagas. `so_campanhas` limita (testes).
- **Telas:** `templates/_vagas_whatsapp.html` (`quadro_vagas`) na Nova campanha (`vagas.para_tela(db, usuario)`), no
  Buscar agora das Empresas novas (as do dono das campanhas da marca ou, sem ele, as de quem busca; enquanto a tela
  pergunta de quem é a campanha, o quadro não aparece) e na aprovação
  (`vagas.da_campanha(db, camp)`: vagas do número da campanha + empresas/WhatsApps dos rascunhos e `quando_cabem`).
  O cartão Hoje diz de que hora em diante conta: `resumo` dá `hoje` e `desde` (`primeiro_minuto`: o primeiro minuto
  com vaga a partir de agora + `FOLGA_AGORA`; no almoço, a volta dele; "" = não cabe mais nada hoje), e o cartão
  mostra "a partir das 13:30" (pedido de `<responsável>` em 17/12/2026; o quadro de e-mail faz o mesmo).
- Testes: `testes/test_vagas.py`.

## Vagas de e-mail da marca (25/11/2026)

Pedido de `<responsável>`, sobre o quadro de vagas de WhatsApp: "gostei muito disso aqui e agora desenvolva a mesma coisa para os
emails!". `app/vagas_email.py` faz o mesmo que `app/vagas.py`, com as regras do e-mail:

- **De quem são as vagas:** da MARCA (`chave_da_marca(tenant_id)`), não de cada conta. Os limites de e-mail
  (`limite_hora_email`, `limite_diario_email`) já valiam para a marca inteira, somando as contas dela (mesmo domínio,
  mesma reputação; `contas_email`, `mensagens._contar_saida`), e a fila manda um e-mail por vez para a plataforma toda.
  O quadro mostra a conta por onde saem os e-mails da pessoa (`Contas.da_pessoa` = `contas_email.para_enviar`: a
  própria ou uma compartilhada; a principal só para o dono), sempre uma da marca das vagas. Quem envia e não é dessa marca
  (o Admin Master dentro dela) não vê o endereço da sua: o quadro diz que falta uma conta dela (`de_fora`; o quadro de
  WhatsApp faz o mesmo).
- **Quanto cabe:** `por_hora` = min(ritmo da fila, `limite_hora_email`); ritmo = 3600 / (média de
  `campanhas.INTERVALO_AUTOMATICO_SEG` + 30 s de espera do relógio) = 17; `vagas_por_hora` = as horas do WhatsApp
  (`vagas.vagas_por_hora(..., cabem=)`: horário da marca, fora do almoço, 20 min de folga) com 17 por hora; `por_dia` =
  min(`limite_diario_email`, soma das horas) = 80. Só de segunda a sexta (`mensagens.dentro_do_horario`), fora dos
  feriados de quem envia. Hoje: só o que falta do dia e do limite (os que já saíram hoje contam, `enviados_hoje`) e os
  atrasados ocupam hoje (a fila manda primeiro). `texto_do_intervalo` = "3 a 4 minutos".
- **`ocupacao`:** e-mails pendentes das campanhas ativas e aprovadas por (marca, dia, hora), só de quem recebe
  (`_recebe`: e-mail preenchido e não marcado como inexistente, sem SAIR/pausa/resposta/perda) e com conta para sair
  (sem conta, `contas_email.SemConta`: espera e não ocupa vaga). A Renovação ocupa (gasta o limite), mas não muda de dia.
- **`planejar(db, tarefas, desde, ordem, minimo, maximo)`:** só os e-mails; chamado em `campanhas.aprovar` DEPOIS de
  `vagas.planejar` (com as configurações da AR da campanha; também em `envio_oficial`, que só mexe no WhatsApp). Por
  (campanha, lead), e-mail a e-mail: fica onde está se a hora e o dia têm vaga (`_Agenda.fica_onde_esta`; até 4 min
  depois da folga do fim, que o horário natural usa); senão a hora mais vazia do primeiro dia com vaga
  (`primeira_vaga`). Nunca vai para antes de onde estava (continua depois do WhatsApp do toque), fica a pelo menos
  `horas_minimas_automatico(db, "email")` (20 h) do e-mail anterior da empresa e com o espaço da cadência. Devolve
  `movidos`, `de`, `ate`, `empresas` (em `vagas_usadas["email"]`; a rota diz "Primeiro e-mail de cada empresa...").
- **De hora em hora** (`rotinas._rotina_hora` -> `vagas_email.replanejar`, depois do WhatsApp): e-mails atrasados e os
  de uma hora ou dia já lotado da marca (amanhã em diante) vão para as próximas vagas; quem já começou a conversa fica
  com as vagas. Fora: Renovação, marca com `enviar_email_automatico` desligado (o atraso é o clique), e-mail sem conta,
  hoje (a fila está mandando) e o atrasado de `TIPOS_WHATSAPP_PRIMEIRO` cuja empresa ainda tem WhatsApp da campanha por
  sair (`_ainda_tem_whatsapp`): ele fica atrasado e sai sem esperar o WhatsApp (regra de 17/11/2026).
- **Telas:** `templates/_vagas_email.html` (`quadro_vagas_email`) ao lado do de WhatsApp (`.vagas-lado-a-lado`; o
  estilo dos dois quadros foi para o `estilo.css`) na Nova campanha (`vagas_email.para_tela(db, dono)`), no Buscar agora
  das Empresas novas e na aprovação (`vagas_email.da_campanha`: vagas da marca da campanha + empresas/e-mails dos
  rascunhos e `vagas.quando_cabem`).
- Testes: `testes/test_vagas_email.py`.
Chave da CNPJá: Configurações > Integrações (`/configuracoes/cnpja`, `/configuracoes/cnpja/saldo`); saiu da tela
Empresas novas, que virou um painel em 4 passos (estados por caixinha, `name="ufs"` repetido).

## Quanto cabe por dia na marca (25/11/2026)

Pedido de `<responsável>`: "faça um cálculo de quantas empresas novas e quantas campanhas eu consigo fazer no máximo diariamente
de forma automática ... use uma cadência de 4 toques" e, com a conta pronta, "faça aparecer isso nas marcas que têm
e-mail cadastrado no nosso sistema". `app/capacidade.py` faz a conta com as mesmas regras das vagas:

- **WhatsApp:** cada número DE VERDADE da marca (`ConexaoWhatsApp.tenant_id`; conectado e fora do MODO TESTE, que só
  simula) manda `whatsapp_por_dia` = soma de `vagas.vagas_por_hora` (horário da marca, fora do almoço, 20 min de folga)
  até `limite_diario_whatsapp` e `limite_frios_whatsapp` (0 = sem limite). Quem dispara por cada número =
  `conexoes.para_enviar` de cada pessoa ativa da marca (fora o portal; na AR MS também o Admin Master, `ars.PADRAO`); sem
  número de verdade, a pessoa vai para `sem_numero`. O número por onde ninguém dispara (`sem_uso`: o Admin Master pode
  ter vários) só conta se uma campanha ativa ou em aprovação manda WhatsApp por ele (`_numeros_das_campanhas`, pela
  regra da fila: o escolhido nela, se quem dispara pode usar, ou o automático; a da API oficial não conta). Sem notícia
  do WhatsApp Leads (`whatsapp_fora`), ninguém é acusado.
- **E-mail:** `vagas_email.por_dia` (os limites são da marca) se alguém da marca tem conta para disparar
  (`contas_email.para_enviar`); quem não tem vai para `sem_conta`.
- **Conta (`empresas_por_dia`):** com N toques (o toque "auto" da IA SDR manda um WhatsApp e um e-mail a quem tem os
  dois), cabem (vagas do dia do número ÷ N), somando os números, e (e-mail do dia ÷ N); com os dois canais vale o menor.
  Ex.: MS em 25/11/2026: 1 número de verdade (64/dia, 07:30-20:00) e 80 e-mails → 16 e 20 → **16 empresas novas por
  dia**, 80 por semana (`DIAS_POR_SEMANA` = 5: o automático só sai de segunda a sexta). `outras` = 2, 3 e 5 toques.
- **Campanhas:** sem limite de quantas (todas dividem as vagas); `campanhas_minimas` = mensagens do dia com a marca
  cheia (empresas × N × canais) ÷ `limite_diario_campanha` (60 por campanha, WhatsApp e e-mail somados:
  `mensagens.enviadas_hoje_campanha`). MS: 128 ÷ 60 → pelo menos 3 em andamento.
- **Agora:** `vagas.resumo` de cada número de verdade e `vagas_email.resumo` da marca nos próximos 10 dias de envio
  (marcados de quanto cabe).
- **Tela:** `templates/_capacidade.html` (`quadro_capacidade`, `<details>` com o resultado no resumo e "Ver a conta") no
  alto da tela Campanhas (`rotas/sdr.lista_campanhas` -> `capacidade.para_tela`): só para quem tem `campanhas.criar`,
  só nas marcas com conta de e-mail cadastrada (`contas_da_marca`: a principal só se estiver configurada); quem é de
  uma marca vê a dela; o Admin Master fora das marcas vê o de cada marca ativa (com o nome), dentro de uma, só o dela.
- Testes: `testes/test_capacidade.py`.

## Reserva do lead por usuário (nov/2026)

`app/reservas.py`. Campos em `leads`: `reservado_por_id`, `reservado_em`, `reservado_ate`.

- `campanhas._montar` reserva cada empresa para o dono da campanha (`reservar`, 60 dias).
- `campanhas._buscar_candidatos` pula empresa com reserva ativa de outro usuário (`de_outro`).
  `_leads_em_outras_campanhas` agora só barra empresa com toque pendente/rascunho em campanha em andamento
  (antes barrava para sempre qualquer empresa que já esteve em campanha).
- `leads_servico.mudar_status` chama `renovar_por_status` (os 60 dias recomeçam).
- Rotina de hora em hora (`rotinas.rodada`): `preencher_reservas_antigas` (uma vez, flag `reservas_preenchidas`)
  e `liberar_vencidas` (adia 1 dia se ainda há campanha em andamento com toque pendente). Desde a revisão de
  04/12/2026 cada parte de `rotinas._rotina_hora` roda à parte (`_sem_parar`, cada uma na sua sessão): um erro numa
  parte de cima (ex.: o token da API oficial que não abre) não pula mais os feriados, o replanejamento das vagas e as
  limpezas da LGPD; o erro é lançado no fim e continua contando no aviso "Erro repetido".
- `liberar`: cancela toques de prospecção pendentes/rascunho, tira o vendedor se era o dono da reserva e volta o
  status para Novo se a empresa nunca respondeu (Novo/Pesquisando/Abordagem criada/Contatado/Aguardando resposta
  ou Perdido por "Sem resposta"), sem mexer em opt-out.
- Ficha do lead: selo + `POST /leads/{id}/liberar` (dono da reserva ou quem vê todos os leads).
- Testes: `testes/test_reservas.py`.

## Quem assina e envia a campanha (nov/2026)

- `campanhas._mensagens` gera os textos com o **dono da campanha** (`camp.usuario_id`), não com o vendedor da ficha.
- `campanhas._montar`: empresa que entra na campanha passa para o dono se `_livre_para_campanha` (sem
  `humano_id`, `contatado_em` e `respondeu_em`); a troca vai para o histórico. Assim `conexoes.responsavel` (que
  olha `lead.vendedor_id`) envia pelo WhatsApp/e-mail do dono.
- Campanhas antigas: `responsaveis_diferentes` mostra o aviso na campanha e `assumir_empresas`
  (`POST /campanhas/{id}/assumir-empresas`) passa as empresas livres para o dono e troca a assinatura nos toques
  rascunho/pendentes.
- Troca de quem assina (`_trocar_assinatura`, em `assumir_empresas`, `passar_para` e `passar_empresa`): vale para os
  textos prontos (IA SDR, Empresas novas, Renovação e a cadência "Prospecção de escritórios (10 dias)"), os que a IA
  escreve, a mensagem editada numa tela e a montada com um modelo salvo em Templates, com a quebra de linha do sistema
  ou a do navegador (CRLF). Muda, também com o nome composto escrito à mão:
  - quem se apresenta: "Sou", "Aqui é", "Meu nome é", "Quem fala é", "Me chamo" e o "Apresente-se:" do roteiro de
    ligação. O artigo sai junto ("Aqui é o Caio" vira "Aqui é Ana"): o de quem entra pode ser outro. "Aqui é o Caio, da
    Contábil Silva?" é uma pergunta ao cliente;
  - o nome com a empresa: "É o Caio, da MS...", "Caio, do Grupo Certy, por aqui", "Caio aqui, da MS...". Os nomes da
    empresa são os de `_nomes_da_empresa`: a marca (por extenso e curto), a empresa que a pessoa representa e a MS. Com
    mais nome depois ("da MS Engenharia"), a empresa é do cliente;
  - a assinatura: o nome sozinho numa das duas últimas linhas, com a empresa ao lado ou embaixo, depois de uma despedida
    ("Um abraço, Caio") ou da última frase ("... é só me avisar. Caio").

  Sem um desses sinais (`_sinais_de_quem_escreve`), o nome fica, porque pode ser o do cliente: "Olá, Caio!", "Obrigado,
  Sr. Caio.", uma lista de contatos. Um jeito novo de se apresentar ou de assinar entra ali, com um exemplo em
  `SE_APRESENTA` ou `ASSINA`; o que tem de ficar, em `DO_CLIENTE` (`testes/test_marcas_prazos_e_filas.py`).
- **Dono da marca da campanha** (23/12/2026): quem não é da marca (o Admin Master, que faz campanhas dentro delas) escolhe
  ao criar de qual pessoa de lá é a campanha (`campanhas.pedir_dono` e `dono_escolhido`; `docs/white-label.md`, "A
  campanha já nasce no nome de uma pessoa da marca"). A Nova campanha abre com os números, as vagas e as escolhas dessa
  pessoa. No Corrigir, a campanha que não foi montada passa para ela.
- **Dono que não é da marca da campanha** (a que já existe no nome do Admin Master): os envios só saem por um número e uma
  conta da marca (`docs/white-label.md`, "O que é de uma marca sai por ela"). Enquanto falta sair alguma coisa, a página
  da campanha mostra "Passar esta campanha para uma pessoa ..." com quem cria campanhas nela
  (`rotas/sdr._pessoas_para_passar`). `campanhas.passar_para` troca o dono, a assinatura e quem envia nos toques
  rascunho/pendentes, leva as empresas que estavam com o dono de antes (com a reserva, também as já contatadas) e tira o
  número fixado que a pessoa nova não pode usar. Ficam como estão as empresas de outra pessoa da equipe e as que alguém
  já atende (`humano_id`).
- Testes: `testes/test_responsavel_campanha.py` e `testes/test_marcas_admin_master.py`.

## E-mails que não existem (nov/2026)

`app/email_validacao.py`. Campos novos em `leads`: `email_invalido`, `email_motivo`, `email_verificado_em`,
`email_conferido` (endereço a que a marca se refere; editar o e-mail limpa a marca).

- **Antes do envio** (`utilizavel`, chamado em `campanhas._buscar_candidatos` e `_enviar_email_da_tarefa`):
  formato + MX via dns.google (NXDOMAIN, MX nulo "0 ." ou sem MX/A = inválido; erro de rede = não barra; falha do DNS
  do domínio, como SERVFAIL ou REFUSED, também não barra e não fica no cache: só as respostas certas, Status 0 e 3,
  ficam guardadas; revisão de 05/12/2026, antes a falha passageira marcava clientes de verdade como e-mail inexistente);
  reconfere a cada 30 dias; cache por domínio no processo. `tem_canal` ignora e-mail inválido.
- **Recusa do SMTP** (`ErroDestinatario`) também marca o lead.
- **Devoluções** (`email_imap.ler_devolucoes` + `rotinas._ler_devolucoes`, a cada 5 min junto com as respostas):
  identifica DSN (multipart/report, mailer-daemon/postmaster + assunto), extrai `Final-Recipient`/`X-Failed-Recipients`
  ou o e-mail citado no texto e o Message-ID original; só devolução permanente (5.x.x ou texto "não encontrado",
  "user unknown"...) marca. 1ª leitura por caixa: 60 dias (`devolucoes_lidas_v2:<conta>` em config).
  Com o mesmo endereço em leads de duas marcas (22/12/2026): o que não existe é marcado nas duas; a recusa a quem enviou
  (5.7.x: spam, autenticação; `recusou_quem_enviou`), só no lead da marca da caixa ou no do e-mail que voltou
  (Message-ID).
  Desde 24/11/2026 (pedido de `<responsável>`: "identifique quando os e-mails estão retornando ... para cancelar o envio") também
  marca quando o servidor de envio desistiu (`Action: failed` ou assunto "(Failure)") com 4.1.x/4.2.x/4.4.x: caixa cheia
  ou servidor do destinatário fora do ar depois de dias de tentativas (2 leads da imagem dela, 3 e-mails cada). O aviso
  de atraso (`Action: delayed`, "(Delay)") e 4.7.x (limite/reputação) não marcam. A chave passou a `_v2` para reler os
  60 dias uma vez com a regra nova.
- `marcar_invalido` cancela os toques de e-mail pendentes/rascunho e grava no histórico.
- Quadro **E-mails que não existem** na campanha (`campanhas.emails_invalidos`) com correção em linha
  (`POST /campanhas/{id}/corrigir-email`, `campanhas.corrigir_email`): valida o endereço novo (formato + DNS),
  limpa a marca, reativa os toques de e-mail cancelados por e-mail inválido (empurra as datas atrasadas para hoje,
  mantendo o intervalo; em campanha aguardando aprovação voltam como rascunho) e, se o e-mail tinha sido
  devolvido, cria um toque de reenvio hoje com a última mensagem enviada.
- Botão **Conferir e-mails** na campanha (`POST /campanhas/{id}/conferir-emails`, `campanhas.conferir_emails`).
- Testes: `testes/test_emails_inexistentes.py`; a variável `CONFERIR_DOMINIO_EMAIL=0` desliga o DNS nos testes.
- Correção (nov/2026): a devolução do Gmail vem com `In-Reply-To` do nosso e-mail e era lida como RESPOSTA do lead
  (status "Respondeu", oportunidade e resposta automática "Obrigado pelo retorno!" para o endereço inexistente, que
  gerava outra devolução). Agora `email_imap.ler_respostas` pula o que `parece_devolucao`, `rotinas._ler_caixa` pula
  texto de devolução (`email_validacao.texto_de_devolucao`), `responder_automaticamente` nunca responde e-mail
  inválido e `ler_respostas_por_email` lê as devoluções ANTES das respostas.
- Revisão (04/12/2026): um e-mail ruim nunca para a leitura dos outros. `email_imap.ler_respostas` e `ler_devolucoes`
  tratam cada e-mail à parte (o que der erro fica de fora e vai para o registro; só a conexão caída para a caixa).
  `email_imap._assunto` devolve o assunto numa linha só (assunto comprido chega dobrado em duas linhas; a resposta
  automática com a quebra dava ValueError, a leitura parava e a IA e o aviso ao vendedor se repetiam a cada 5 minutos)
  e, se vier mal codificado (charset que não existe, bytes inválidos: um spam bastava para parar a caixa por dias),
  como veio. Corpo com charset desconhecido é lido como UTF-8 (`_decodificar`) e o remetente com acento sem codificar
  vira texto. `email_smtp.enviar` também junta numa linha o assunto que chegar com quebra (qualquer uma que o Python
  trata como quebra, não só `\r` e `\n`: com `\u2028` ou `\x85`, por exemplo, o `ValueError` parava a fila de e-mail;
  conferência de 05/12/2026, `testes/test_revisao_sdr_a_conferencia.py`). Em `rotinas._ler_caixa`
  cada resposta roda à parte e o erro da resposta automática não desfaz a resposta já registrada; em
  `ler_respostas_por_email` cada caixa roda à parte (`rotinas._sem_parar`): a principal com problema não deixa de ler
  as caixas das pessoas. Os erros são lançados no fim (`_erro_no_fim`) para continuar contando no aviso "Erro repetido".
  Testes: `testes/test_revisao_sdr_a1.py`.

## CNPJ inativo

Se a BrasilAPI disser que o CNPJ não está ativo (baixada, inapta, suspensa), `leads_servico.cnpj_inativo` registra no
histórico e, se o lead ainda não conversou, marca Perdido (motivo "CNPJ inativo") e ele sai da campanha.

**Restaurantes e lanchonetes** (CNAE 5611-2/01 e 5611-2/03): segmento novo; na base da Receita só entram os da Região
Metropolitana do Recife (importação própria, para não estourar o espaço do banco gratuito).

## Listas importadas (bases separadas da Receita, nov/2026)

`app/bases_importadas.py`. Tabelas `bases_dados` (a lista: nome, origem, total, estados) e `bases_empresas` (as
empresas, com as MESMAS colunas da `base_receita`, para reaproveitar `base_receita.buscar/contar` com
`modelo=EmpresaBase, filtro=base_id == id`). Identificação nas telas e em `campanhas.base`: `"receita"` ou
`"lista:<id>"`.

- Importação: `importar(db, nome, arquivo)` lê a exportação .xlsx da CNPJá (abas Estabelecimentos e Sócios; o
  cabeçalho é a linha que começa com "CNPJ"). Só situação "Ativa". Responsável = sócio pessoa física com o cargo mais
  indicado (`base_receita.CARGOS_RESPONSAVEL`); CPF e faixa etária não são guardados. Segmento pelas regras das
  categorias; sem segmento = `outros`. Mesmo nome = troca as empresas da lista.
- Telas: Configurações > Integrações > Listas (`/configuracoes/listas/importar`, `/{id}/apagar`, `/receita`);
  no servidor passam arquivos de até 50 MB (`admin.MAXIMO_UPLOAD_SERVIDOR`, desde 04/12/2026; os 4 MB eram da
  Vercel), importados fora do laço do site (`run_in_threadpool`). O `importar_lista.py --local` grava só no banco
  deste computador; sem o `--local` (o `importar_lista.bat`) ele só explica (até 04/12/2026 gravava no Supabase antigo,
  pelo `dados/supabase.txt`).
- Escolha da base: Nova campanha (`base`, "Todas as cidades do estado" = `cidade` vazia, só para lista),
  `/api/contagem?base=`, e "Encontrar novos parceiros" (cada lista vira uma fonte `lista:<id>`).
- `receita_oculta` (config) esconde a base da Receita das telas (`bases_importadas.opcoes`/`escolher`).
- **Celular** (16/11/2026): `base_receita.buscar` devolve `telefone` e `celular` com o 9 da frente (`util.celular`,
  primeiro celular entre o telefone principal e o secundário). Na campanha com WhatsApp, `celular` vira o WhatsApp do
  lead (`_buscar_candidatos`). Em 16/11/2026 a lista da CNPJá tinha 19,9 mil das 35,6 mil empresas com celular, todos
  sem o 9, e a base da Receita 461 mil assim (36 com o 9).
  Campanha com WhatsApp escolhe primeiro quem tem celular (pedido de `<responsável>`, 16/11/2026): `_buscar_candidatos` chama
  `bases_importadas.buscar(..., preferir_celular=True)`; `base_receita.buscar` ordena o recorte do banco por
  `_tem_celular` (`case` no ORDER BY, antes do `.limit`; mesma regra de `util.celular`, SQLite e Postgres) e, na
  `ordem`, quem tem celular vem logo depois do critério do nome. Na fase "pesquisar", `elegiveis` põe quem tem WhatsApp
  antes de quem só tem e-mail. Antes, como toda empresa da lista tem e-mail, cerca de 1/3 (PE) a 1/2 (MG) das
  escolhidas saía sem WhatsApp. "Encontrar novos parceiros" continua na ordem de sempre.
- **Empresa repetida** (16/11/2026, `campanhas._completar_com_a_base`): a empresa achada na base que já estava
  cadastrada pelo **CNPJ** continua com o mesmo cadastro, mas ganha da base os campos vazios (`preencher(...,
  so_vazios=True)`: nada é apagado nem trocado), o celular como WhatsApp (campanha com WhatsApp) ou numa nota das
  observações, e, se a base é uma lista, a origem da lista no lugar de uma origem "Prospecção: ..." (cadastro manual,
  indicação e planilha ficam). Tudo anotado no histórico do lead ("Empresa achada de novo na ..."). Achada pelo
  telefone, e-mail ou site pode ser outra empresa (o mesmo contador): não é mexida. Empresa de outra AR também não.
- Testes: `testes/test_bases_importadas.py` e `testes/test_celular_da_base.py`.

## Revisão geral das filas e da busca diária (nov/2026)

- **Filas sem entupir** (`campanhas.processar_fila` / `processar_fila_whatsapp`): o horário (`_ja_na_hora`) é filtrado no
  banco. No WhatsApp, a consulta já traz só quem pode receber sozinho (campo WhatsApp preenchido e
  `consentimento` ou mensagem recebida). Antes, toques frios ou de mais tarde ocupavam as vagas da consulta e os
  liberados não saíam. A lista da rodada é cortada por marca (`campanhas._da_vez`): a que tem muitos toques prontos não
  ocupa o lugar das outras (`docs/white-label.md`, "Fila justa").
- **Limite diário da campanha** (`limite_diario_campanha`): segura só aquela campanha (`_limite_da_campanha`). Antes
  o `break` parava a fila de todas as campanhas.
- **Aprovar**: só o horário `HH:00` (o 09:00 do passo, em campanha antiga) vira horário natural. Horário escolhido à
  mão (ex.: 10:20) fica.
- **Fim de cadência** (`finalizar_cadencias`): uma consulta por marca, com o `dias_sem_resposta` dela, em vez de uma por
  lead a cada hora.
- **Trava da rodada** (`/api/cron`): `SEGUNDOS_DA_TRAVA_DA_RODADA` = 600 s, mais que uma rodada lenta (eram 300 s, o
  tempo máximo da função na Vercel; no servidor nada corta a rodada e a do minuto seguinte entrava junto). Só quem
  pegou a trava a solta (`trabalhos.soltar_trava(nome, dono)`, com o "dono" que `pegar_trava` devolve): a rodada
  atrasada não solta a da que entrou depois (revisão de 04/12/2026). Duas rodadas nunca andam juntas.
- **CNPJá**: erro no meio da paginação fica com as páginas já pagas. A busca diária grava `novas_ultima_busca` antes
  de chamar a API e tenta no máximo `TENTATIVAS_POR_DIA` (3) vezes no dia (`novas_tentativas`), para um erro
  repetido não gastar crédito a cada 15 minutos.
- **Chave do WhatsApp**: o WhatsApp gravado direto no lead (celular da Receita em `_buscar_candidatos`/`etapa_gerar` e
  "Pesquisar WhatsApp" na campanha, `rotas/sdr.py`) agora passa por `limpar_campos`, que formata e preenche
  `chave_whatsapp`. Sem a chave, a resposta pelo WhatsApp não era ligada à empresa (`sdr.lead_pelo_telefone`) quando
  o telefone fixo era outro.
- Testes: `testes/test_revisao_filas.py`.

## Ligação com o WhatsApp (nov/2026)

- **Conversas com o 9**: ver `docs/deploy-vercel.md` (Tela Conversas). A mensagem escrita na tela para um celular
  antigo ia para a conversa "sem o 9" e não aparecia para quem enviou.
- **Disparo com motivo** (`campanhas.disparar`): cada mensagem que não sai conta em `motivos` (`motivo_curto`:
  WhatsApp em branco, opt-out, controle de frequência, número inválido ou o texto do erro, ex.: lead sem
  responsável). O aviso mostra `resumo_dos_motivos` e o registro (`disparou_campanha_*`, tela Fila de envios) também.
  Antes tudo virava "controle de frequência ou opt-out".
- **WhatsApp Leads** (no servidor): uma cópia só por vez (`iniciar.pegar_trava`) e religamento sozinho quando a conexão
  não consegue falar com o WhatsApp ao ligar (ver `whatsapp-leads/docs/api.md`, seção 8).
- Testes: `testes/test_nuvem.py::test_conversa_de_celular_antigo_fica_com_o_9` e
  `testes/test_revisao_filas.py::test_disparo_explica_por_que_nao_saiu`.

## Minha fila em abas e com filtros (nov/2026)

- `rotas/fila.py`: a aba **Próximos envios** agrupa os toques por dia (`_agrupar_por_dia`: Atrasados, Hoje, Amanhã,
  depois o dia da semana) e filtra por período (`PERIODOS`), situação (`SITUACOES`, calculada em `_situacao`),
  campanha e busca no nome da empresa (sem acento). Cada opção mostra quantos há, com os outros filtros aplicados.
  `url_fila(...)` monta os links mantendo os filtros. As outras abas (fila do WhatsApp, histórico, registro) abrem por
  `?aba=`, e as listas de mensagens só são lidas na aba delas. O histórico tem o filtro de situação (`?status=`,
  `SITUACOES_HISTORICO`), para onde vai o número "Não saíram" do topo.
- A situação "WhatsApp em branco" / "Sem e-mail" aparece também nos toques dos próximos dias, para dar tempo de
  cadastrar o contato; no lugar do botão que não funcionaria, a tela mostra **Cadastrar WhatsApp/e-mail**.
- Desempenho: o lead vem junto com o toque (`selectinload`) e quem já conversou pelo WhatsApp é conferido numa
  consulta só (`campanhas.leads_que_conversaram`, a mesma regra de `whatsapp_liberado`).
- **Os números contam a fila inteira** (24/12/2026): `fila.proximos_envios` lê todos os toques, com a situação de cada
  um, para a Minha fila e para a tela Envios; a lista mostra até `LIMITE_MOSTRAR` (200), e o título de cada dia conta o
  dia inteiro (`total` de `_agrupar_por_dia`). A trava é `LIMITE_PENDENTES` (10.000): acima dela as telas contam só os
  primeiros, os atrasados antes, e avisam (`aviso_fila_cortada`). Custa cerca de 0,1 s a cada 1.000 toques. Na fila do
  WhatsApp e no histórico os números também contam todas as mensagens dos 7 dias, e cada lista mostra até
  `LIMITE_HISTORICO` (300); o Registro mostra os 50 mais novos dos 30 dias (`LIMITE_REGISTRO`). Lista cortada diz de
  quantos. O link da aba Histórico tira o filtro de situação, porque o número dela conta todos.
- Testes: `testes/test_fila_filtros.py` e `testes/test_fila_inteira.py`.
- **Tela Envios** (`rotas/envios.py`, mesmo padrão): abas Enviados / Próximos envios / Como funcionam. Enviados lê
  todos os envios dos 90 dias uma vez, só as colunas dos filtros, e filtra aqui (período, situação, canal, campanha,
  busca sem acento); o registro inteiro só vem para os que aparecem (`LIMITE_LISTA` = 300, os mais novos), agrupados
  por dia (`_grupos_do_passado`). Mostra também os testes da campanha (registro `testou_campanha`, `_teste`): o teste
  vai só para quem testou e, nas Conversas, aparece no contato dessa pessoa. Próximos envios usa
  `fila.proximos_envios` e a linha de `templates/_proximo_envio.html` (a mesma da Minha fila). Caso que motivou
  (11/11/2026): "Hoje 10:28" em Próximos envios parecia já enviado, mas era a hora programada de um WhatsApp frio
  esperando o clique. Os números "Na fila" (90 dias), "Não saíram" e "Respostas" do topo não seguem a campanha, o canal
  nem a busca, e os links deles tiram esses filtros: a lista aberta tem a mesma quantidade. O filtro de campanha traz
  todas as não arquivadas e a escolhida, mesmo arquivada.
  Testes: `testes/test_envios_tela.py`.

## Oportunidades em abas e com filtros (nov/2026)

- `rotas/sdr.py`, `GET /oportunidades`: abas `?ver=novas|atendidas|descartadas|respostas` (`ABAS_OPORTUNIDADES`;
  os endereços antigos `?ver=tratadas` e `?ver=assumidas` abrem Atendidas, `ABAS_ANTIGAS`; Todas as respostas só com
  `oportunidades.respostas`).
  Filtros `periodo` (`PERIODOS_OP`, regra em `_no_periodo_op`), `temperatura`, `canal`, `resultado` (só atendidas:
  `RESULTADOS_OP`, com "Falta anotar"), `classe` (só respostas: `_classe_op` agrupa a `classificacao_resposta` do lead) e
  `busca` (nome da empresa, sem acento). Cada botão mostra
  quantos há com os outros filtros aplicados (`quantos`); `url_op(...)` monta os links (padrão fica fora do endereço).
- Leitura leve: busca só as colunas usadas nos filtros (até `LIMITE_OLHADOS` = 3000, as mais recentes), filtra aqui e
  carrega os registros completos só do que aparece (`LIMITE_CARTOES` = 50 cartões em Novas, `LIMITE_LINHAS` = 200
  linhas nas outras abas). `sdr.resumo_handoff` só nos cartões de Novas. Com os dados da nuvem: 15 a 25 consultas.
- Ordem e grupos (`_grupos_por_dia`): Novas pela data da resposta, com as quentes primeiro em cada dia (antes o
  `order_by(temperatura)` punha as mornas na frente); Atendidas/Descartadas pela data em que alguém atendeu ou
  descartou (`assumida_em`); respostas pela chegada. "Esperando há..." fica vermelho depois de `ESPERA_DEMAIS` (2 h).
- Números do topo: novas, quentes, esperando há mais de 2 h, tempo típico até atender (mediana de `assumida_em -
  criado_em` das atendidas e descartadas dos últimos 30 dias) e respostas dos últimos 7 dias (mesma regra de dias do
  filtro, para o número bater com a lista).
- Ações: `POST /oportunidades/{id}/descartar` (agora volta para a tela de onde veio, `voltar_para`),
  `POST /oportunidades/descartar-varias` (ids mostrados, no máximo 50; o botão só aparece com filtro) e
  `POST /oportunidades/{id}/reabrir` (desfaz um descarte: volta para Novas, com histórico) e
  `POST /oportunidades/{id}/atendida` (ver abaixo). Todas conferem `oportunidades.ver` (sem alcance desde 16/11/2026:
  a equipe toda trata as da AR; de outra AR: 404 pelo isolamento); `voltar_para` só aceita caminho do próprio sistema
  (`_destino_seguro`).
- No que deu (24/12/2026): `POST /oportunidades/{id}/resultado` e o campo `resultado` do "Marcar como atendido"
  (`sdr.anotar_resultado`) guardam em `Oportunidade.motivo` um dos `config.RESULTADOS_ATENDIMENTO`. Só anota: o parceiro,
  a venda e o certificado continuam nas telas deles, e o aviso diz onde (a venda, com o módulo Vendas ligado). É a base do
  aprendizado. Em Novas, o cartão mostra a memória do lead (`memoria.visoes`) e o alto da aba, o que foi aprovado sobre
  responder (`aprendizado.para_as_conversas`).
- Classe nova, `PEDIU PARA CHAMAR DEPOIS` (morna), que só a IA dá: "me chama mês que vem" não é recusa.
- Testes: `testes/test_oportunidades_tela.py`.

## Oportunidades da equipe toda e motivo "Já renovou" (16/11/2026)

Pedido de `<responsável>`: "deixe aberto para toda equipe ver, pois o foco é ser o mais eficiente possível, foco em atender o
cliente rápido". Antes cada pessoa via só as respostas dos leads dela e tinha de **assumir** o lead (virava dona dele).

- `oportunidades.ver` ficou **sem alcance** (`com_escopo=False` no `autorizacao.CATALOGO`): quem tem a permissão vê e
  trata todas as oportunidades da AR, na tela e no Painel (`hoje.itens`). O isolamento por AR continua.
- **Marcar como atendido** (`POST /oportunidades/{id}/atendida`, `sdr.marcar_atendida`): as oportunidades "nova" do
  lead viram "assumida" (o banco guarda "assumida"; a tela chama de **Atendida**) com `responsavel_id` = quem clicou;
  a automação do lead para e ele passa para "Humano assumiu" (`sdr._equipe_cuida`, o mesmo de `assumir_lead`), **sem
  mudar `vendedor_id` nem `humano_id`**. Já atendida ou descartada: avisa quem fez, sem mexer. Registro de atividades
  `atendeu_oportunidade`.
- **Assumir lead** ficou só na ficha do lead (e na reunião marcada): `POST /leads/{id}/assumir` agora confere
  `leads.editar` (do próprio ou sem dono), já que `oportunidades.ver` deixou de ter alcance.
- Cartão: "Responsável pelo lead" virou **Contato do cliente** (nome e telefone); o nome da empresa só é link para quem
  pode abrir a ficha (`abre_lead`, alcance de `leads.ver`), senão a ficha daria "não encontrada".
- **Já renovou** (`config.MOTIVO_JA_RENOVOU`, em `MOTIVOS_DESCARTE`): o descarte de UMA oportunidade com esse motivo
  chama `rotas/sdr._ja_renovou`. Com um só certificado ativo da planilha no lead (`renovacao.ativos_do_lead`) e a
  permissão `campanhas.gerenciar`, `renovacao.mudar_situacao(..., "Renovado")` cancela os avisos que faltam, com
  registro de atividades (`situacao_certificado`) e histórico do lead. Com mais de um certificado ativo, só avisa para
  marcar na tela Renovação. "Descartar as N mostradas" não mexe em certificado; "Voltar para Novas" não desfaz o
  Renovado (avisa que ele continua).
- **Aviso de resposta nova para a equipe toda** ("Sim, avisar todos", 16/11/2026): `criar_oportunidade` chama
  `sdr.notificar(..., equipe_toda=True)`: sininho para quem cuida do lead (`destinatarios`) e para
  `sdr.equipe_do_lead` (pessoas ativas da AR do lead com `oportunidades.ver`; o Admin Master, da plataforma, conta na
  AR MS, onde ficam os leads dele; parceiros e outras ARs ficam de fora). O e-mail (`notificar_por_email`) continua só
  para quem cuida do lead. Atendeu ou descartou: `sdr.avisos_resolvidos` marca como lido o aviso
  (`/oportunidades#op-<id>`) de todos. Mensagens seguintes de lead já atendido (`_mensagem_para_o_humano`) seguem só
  para quem cuida dele.
- `destinatarios` sem dono agora escolhe os administradores e gestores **da AR do lead** (`_da_mesma_ar`); antes iam
  os de todas as ARs e o nome da empresa aparecia no aviso de outra AR.
- Testes: `testes/test_oportunidades_equipe.py`.

## Visual das campanhas: e-mail em HTML e imagem no WhatsApp (nov/2026)

- Cadastro: `app/rotas/visuais.py` + `templates/visuais.html`/`visual.html` (permissões `templates.ver`/`templates.editar`).
  Tabelas `visuais_campanha` (nome, `usar_em` = "sdr,empresas_novas", `html`, `imagem` bytea + tipo/hash) e
  `visuais_arquivos` (imagens do HTML, servidas sem login em `/visual/arquivo/<id>/<nome>`, só imagens; o tipo é
  conferido pelo conteúdo, até 1 MB). O HTML passa por `visual.limpar_html` (tira script, on*= e javascript:) e a
  prévia é um iframe `sandbox` com `srcdoc`.
- Escolha: `templates/_escolha_visual.html`, o mesmo bloco na Nova campanha (IA SDR) e nas Empresas novas
  (`novas_visual_id/canais/toques` na configuração, copiados para a campanha diária em `empresas_novas.criar_campanha`).
  `Campanha.visual_id`, `visual_canais` ("email,whatsapp") e `visual_toques` ("seguintes" ou "todos");
  `cadencias.aplicar` marca `Tarefa.com_visual` com `visual.no_toque` (índice do passo).
  "Como enviar a campanha" (23/11/2026, pedido de `<responsável>`: "organize melhor a área de criação de campanhas ... crie um
  botão de como ele pode enviar a campanha"; antes as campanhas 115 e 116 saíram sem a arte porque o "E-mail em HTML
  com a marca" parecia ser ela): 4 botões `envio_html` (`visual.ENVIOS`: whatsapp_email, whatsapp, email, texto) e,
  com HTML, o modelo em `visual_id` (id da arte ou "marca", só para o e-mail) + `visual_toques`.
  `visual.escolha_do_envio` devolve (visual_id, visual_canais, visual_toques, email_html) ou None (HTML sem modelo: a
  tela avisa); `visual.envio_atual`/`envio_da_campanha` dão o que vem marcado (a Nova campanha repete a última
  campanha da IA SDR da pessoa; as Empresas novas, a configuração `novas_*`). Formulário sem `envio_html` segue as
  caixinhas de antes (`escolha_do_formulario` + `email_html`). Testes: `testes/test_como_enviar.py`.
  `visual.montar_html` tira a vírgula antes de um campo vazio ("Olá, {{nome}}!" sem o nome vira "Olá!"; antes "Olá, !").
- Regra do HTML (23/11/2026, pedido de `<responsável>`: "você envia o primeiro toque em texto e no segundo toque o HTML apenas, e
  segue com HTML"): `visual.texto_que_vai` dá a versão em texto do e-mail; com a arte que é o e-mail inteiro
  (`visual.arte_inteira`: sem {{mensagem}}) é `visual.texto_do_html(html)`, não o texto do toque, e a `Mensagem`
  registrada guarda esse texto (o que a empresa recebeu). Vale no envio (`campanhas._enviar_email_da_tarefa`) e no teste.
- Área de mensagens da campanha: `visual.html_dos_toques` (texto / arte / marca por toque, uma consulta para o 1º
  e-mail de cada empresa) dá os selos "só texto" e "🎨 HTML" e a prévia `GET /campanhas/{id}/toque/{tarefa}/html`
  (`rotas/sdr.html_do_toque`, campanhas.ver; descadastro de exemplo; iframe sandbox buscado só ao abrir).
- Envio: `campanhas._enviar_email_da_tarefa` monta `visual.html_do_email` ({{mensagem}} = texto do toque, escapado;
  {{descadastro}} ou rodapé automático) e `email_smtp.enviar(html=...)` manda multipart/alternative (texto + HTML).
  `sdr.enviar_whatsapp_conectado` pede `visual.imagem_do_whatsapp`: só com `campanhas.whatsapp_liberado` (quem já
  conversou); vai em `PonteWhatsApp.midia_id`, a troca da ponte manda `{"midia": {id, hash, tipo}}` e o WhatsApp Leads
  baixa em `GET /api/ponte/midia/<id>` (token da ponte), confere o hash, guarda em `whatsapp-leads/dados/midia/<hash>`
  e envia com `send_image` + legenda pela mesma fila. A Mensagem registrada ganha `assunto = "[com imagem: <visual>]"`.
  O teste da campanha (`campanhas.testar`) usa o visual e manda a imagem mesmo sem conversa (vai para quem testa);
  a área de teste avisa em que toque o visual começa (ver "Testar antes de aprovar").
- Testes: `testes/test_visual.py` (e `whatsapp-leads/testes/teste_ponta_a_ponta.py`, parte 24).
- **E-mail com a marca (padrão)** (pedido de `<responsável>` em 16/11/2026: "Do 2º e-mail em diante"): sem visual de e-mail na
  campanha, `visual.html_do_email` usa `visual.html_da_marca` quando `usa_html_da_marca`: o **módulo** "email_html"
  (`autorizacao.MODULOS`, chave `modulo_email_html`, de cada AR em `banco.CHAVES_DA_AR` e `CHAVES_SO_MASTER`; padrão
  "0"; o Admin Master libera por marca no Painel master > Módulos de cada AR, 17/11/2026) liberado, campanha da IA SDR
  (`tipo="parceiros"`) ou das Empresas novas, e não é o 1º e-mail da campanha para a empresa (`visual.primeiro_email`:
  nenhum e-mail anterior dela na campanha, feito ou ainda por sair; cancelado não conta). Decidido na hora do envio, então
  vale para as campanhas em andamento. O HTML: tabelas com estilo na linha, letra Arial, faixa na cor da marca
  (`MarcaAR.cor`, senão `COR_PADRAO`) com o logo (`URL_PUBLICA` + `marca.endereco_do_logo`, altura 36 px pela
  `logo_proporcao`; sem o sistema na internet, o nome da marca), o texto do toque (`texto_em_html`, endereços
  `https://` e `wa.me/` viram link) e o descadastro de 1 clique embaixo. A versão em texto continua indo junto. A
  Renovação não muda (tem a arte do aviso). Prévia em Campanhas > Visuais (`visual.previa_da_marca`, logo em `data:` no
  quadro isolado). Testes: `testes/test_email_html_marca.py`.
  Botão por campanha (17/11/2026): com o módulo liberado, `_escolha_visual.html` mostra "✉️ E-mail em HTML com a marca"
  (`email_html_liberado`/`email_html_atual` no contexto da Nova campanha e das Empresas novas); grava
  `Campanha.email_html` (padrão sim; sem o módulo, fica sim) e `novas_email_html` (copiado em
  `empresas_novas.criar_campanha`). Desmarcado, `usa_html_da_marca` devolve falso; `resumo_da_campanha` mostra "e-mail com a
  marca · do 2º e-mail em diante" na página da campanha. Na Renovação o botão fica no quadro 4 e vale para os e-mails
  sem a arte, em todos os avisos (`visual.usa_html_da_marca_na_renovacao`, `docs/renovacao.md`).

## Nova campanha: tela em 4 passos, tons e cadências novos (nov/2026)

- Tela (`templates/campanha_nova.html`, `_escolha_categoria.html`): "Onde?" virou o passo 1 (as quantidades por
  segmento dependem da cidade); os segmentos sem empresas na cidade ficam escondidos (`.so-com-empresas`, botão
  Mostrar), o quadro do topo soma as empresas escolhidas, cada cartão mostra `Categoria.motivo` e "⭐ Mais indicado"
  (`aderencia >= 20`). Tom e cadência viraram cartões (`config.TONS_INFO` com quando usar e exemplo). A rota mostra só
  as cadências da IA (`_cadencias_da_ia`: todo passo com ângulo); a da Agenda (ligação/LinkedIn) fica de fora.
  Cadência só de e-mail desmarca o WhatsApp na tela.
- Tons (`app/tons.py`): antes o tom só valia com a IA ligada. Agora `sdr.mensagens_por_regras(..., tom)` usa a 1ª
  mensagem de cada tom (`PRIMEIRA`) e o registro dos toques seguintes (`SEGUINTES`: neutro, informal, curto, formal),
  com o vocabulário do segmento (`modelos_segmento.SEGMENTOS`) ou genérico quando o ramo não está confirmado. O tom
  "consultivo" mantém os textos de sempre e os modelos do segmento. Tudo passa por `texto_seguro`. Desde 15/12/2026
  nenhum tom termina com frase de saída (`RODAPE` e `RODAPE_FORMAL` saíram; ver "Sem frase de saída", na seção 5).
- Toques novos: `pergunta` (pergunta rápida), `conteudo` (dica útil) e `convite` (e-mail com `wa.me` do número em
  `whatsapp_convite`; o link vai sem texto pronto porque o "%" da URL esbarra na trava de percentuais). Ficam fora de
  `config.ANGULOS` (a IA continua escrevendo os 4 de sempre); `gerar_mensagens` completa com as regras e
  `cadencias.aplicar` gera na hora o toque que faltar.
- Cadências novas (`modelos.CADENCIAS_SDR_EXTRAS`, criadas por `dados_iniciais`; o nome entra em `_versao_do_esquema`
  para a nuvem criar na publicação): Curta e segura (D1, D6), Leve (D1, D5, D12), Pergunta primeiro (D1, D4, D10),
  Relacionamento (D1, D4, D10, D18, D30) e Convite por e-mail (D1, D5, D11, canal e-mail).
- Ritmo humanizado, com textos prontos (15/12/2026, pedido de `<responsável>`: "crie um ritmo dos contatos com 3 toques
  em 15 dias com as seguintes frases mantendo a mesma sequencia, pois queremos deixar o sistema mais humanizado"):
  `app/textos_prontos.py`. A cadência "Humanizada – 3 toques em 15 dias (D1, D8, D15)" é só da marca Grupo Certy
  (`tenant_id` na cadência e nos passos, criada por `garantir_cadencia` em `dados_iniciais`; o nome entra em
  `_versao_do_esquema`). Ângulos próprios (`humano_abordagem`, `humano_parceria`, `humano_validacao`; fora de
  `config.ANGULOS`, até 20 letras): `cadencias.aplicar` monta o toque por `textos_prontos.mensagem` (WhatsApp, e-mail com
  a assinatura e assunto), sem IA, tons, modelos do segmento, pergunta final nem `texto_seguro` (que barraria a comissão
  de 30%). A montagem pula a fase das mensagens únicas (`campanhas` fase "mensagens", `e_de_textos_prontos`).
  - Nome: "Meu nome é ..." com `nome_de_apresentacao` (o 1º nome e o seguinte do cadastro; partícula leva a palavra
    seguinte; inicial de uma letra fica de fora; `_maiuscula` só arruma a palavra toda em minúscula ou maiúscula, e
    "Dall'Agnol" ou "McAllister" ficam como foram escritos) de quem envia (`quem_se_apresenta`, como
    `mensagens.valores_variaveis`); sem nome, "Sou do Grupo Certy". `campanhas.assumir_empresas` e `passar_para` trocam
    "Meu nome é" e a assinatura pelo nome de quem assumiu.
  - Assinatura do e-mail: o nome e `empresa_da_assinatura` (a marca Grupo Certy, `marca.da_ar`, com o site), não a
    "empresa que representa" de quem envia: o texto diz "sou do Grupo Certy". O `marca.aplicar` da montagem e do envio não
    muda nada nesses textos.
  - Saudação: o texto fica com "Olá, boa tarde!" e `com_a_saudacao_da_hora` troca a do começo no envio (bom dia até
    11:59, boa tarde até 17:59, boa noite depois; `textos_prontos.agora`, hora de Brasília). Só a saudação do começo
    (`_RE_SAUDACAO`: antes dela só `[\W_]*` (símbolos, emojis, espaços, quebras de linha, "_"), "Olá"/"Oi" e até 3
    palavras de nome terminadas em vírgula, exclamação ou ponto: "Olá, Carla!\nBoa tarde!", "Olá! 👋 Boa tarde!",
    "_Olá, boa tarde!_"; cada separador é um `[\W_]*` só, sem alternativas que se sobrepõem, que dariam retrocesso
    exponencial com "!!!!..."); "Tenha um bom dia!" no meio fica.
    Onde: `sdr.enviar_whatsapp_conectado` (fila, Enviar agora, Disparar, Agenda), `campanhas._enviar_email_da_tarefa`,
    `campanhas.enviar_teste` e o filtro `como_sai_agora` do texto da Agenda (Copiar / Abrir no WhatsApp; só nos
    pendentes: as Concluídas mostram o que foi guardado). Só nos toques com esses ângulos (`do_ritmo`). No WhatsApp, a
    hora é a de `hora_do_whatsapp`: o WhatsApp Leads só manda as mensagens de campanha (origem "sdr") dentro do horário
    dele (`horario`, "08:00–20:00", no sinal de cada troca: `wl_status`); posta na fila fora dele, a mensagem espera a
    abertura, e a saudação é a dessa hora (de manhã: "bom dia"). Sem o horário (sem sinal), vale agora. Nos últimos
    `MARGEM_DO_WHATSAPP` (10) minutos do horário de lá, `perto_do_fim_do_whatsapp` recusa o toque
    (`EnvioRecusado`, depois do opt-out e da frequência): a ponte leva a fila de 1 em 1 min (de 5 em 5 à noite, com as
    telas fechadas) e a mensagem chegaria lá depois do fim, saindo de manhã com "boa noite" (como
    `renovacao.MARGEM_WHATSAPP_MINUTOS`). A fila automática pula o toque (fica pendente), o Disparar conta
    "fim do horário do WhatsApp" (`campanhas.motivo_curto`) e a Agenda e a Minha fila mostram o aviso. O aviso não
    sugere o Copiar / Abrir no WhatsApp: eles não concluem o toque (a fila o mandaria de novo depois das 20 h do
    controle de frequência) e a Agenda pode estar desligada; nem tem "WhatsApp Leads", "limite" ou "desligado", que
    parariam a fila e o Disparar para todos. Não cobre a
    espera por número desconectado, pelo limite do dia de lá nem as pausas de 30 a 90 s entre as mensagens de um
    Disparar grande.
  - Nova campanha: `_cadencias_da_ia(db, dono, campanha)` mostra só as da plataforma e as da marca da campanha
    (`cadencias.marca_da_campanha`: a da campanha corrigida, senão a da sessão, senão a do dono, senão a AR MS do Admin
    Master; `cadencias.ativas_da_marca`), e `criar_campanha` recusa a cadência fora dessa lista. Com o ritmo: `cta`
    vazio (a pergunta escrita não é conferida), `personalizar_ia` desligado, tela com o selo "Textos prontos", tom e
    pergunta final apagados (`sem-efeito`) e a prévia de cada ritmo pronto com os passos gravados nele
    (`textos_prontos.previa(db, dono, cadencia)`).
  - Duas versões do 1º contato (25/12/2026): escritas na Nova campanha, com {nome} e {empresa} trocados em
    `mensagem(..., escrito=)`. Sem o teste, vale `primeiro_contato`: o texto da equipe, ou o que ganhou um teste e a marca
    aprovou. Cada ritmo pronto tem os seus campos no formulário, com o número da cadência no nome
    (`rotas/sdr._versoes_do_formulario`). Veja "Teste A/B do 1º contato", em "O que a marca aprende".
  - Leads (lista, ficha do lead e resultado da busca): as cadências são `cadencias.ativas_da_marca` (na ficha, a marca
    do lead; no resultado da busca, a da busca, `Busca.tenant_id`), e `acoes_em_lote` só aplica a cadência de uma marca
    nas empresas dela (as outras ficam de fora, com aviso). Antes o Admin Master na plataforma via o ritmo e o aplicava
    em empresas da MS.
  - `garantir_cadencia` cria uma vez só: não cria se já houver a cadência com o nome ou algum passo com esses ângulos
    (renomeada, desligada ou com os dias mudados, em qualquer marca).
  - Edição do toque na página da campanha: `sdr.texto_sem_spam` (a comissão de 30% passa), como Empresas novas e
    Renovação. `campanhas.etapa_personalizar` não troca esses toques.
  - Tela Cadências: `_passo.html` leva o ângulo escondido e `rotas/agenda.salvar_cadencia` o grava (antes, salvar uma
    cadência da IA SDR apagava os ângulos e ela sumia da Nova campanha). Nomes dos ângulos nas telas:
    `web.nome_do_angulo` (Envios: também os das Empresas novas e da Renovação) e `metricas.inteligencia`; nos toques
    (página da campanha, WhatsApp de hoje, Minha fila, próximos envios, rótulo do Testar e histórico do lead),
    `textos_prontos.nome_do_toque(angulo, acao)`: a cópia do outro canal (`canal_extra`, ação "Contato por email")
    aparece com o nome do toque. Nas Empresas novas e na Renovação continua a ação. Nas telas que mostram a ação
    (Agenda, quadro Tarefas da ficha do lead, "contatar hoje" da IA Comercial) e no histórico do Feito da Agenda,
    `textos_prontos.acao_na_tela(acao, angulo)` troca só a ação "Contato por ..." dos toques do ritmo (a IA SDR fica
    como antes).
- Base da escolha: dados da auditoria (e-mail 1,8% de resposta, WhatsApp 34%, risco de bloqueio no frio) e pesquisa
  de mercado (4 a 7 toques no e-mail, 1 lembrete no WhatsApp frio, conversa de parceiro, pedido pequeno).
- Pergunta final (CTA): `config.CTAS_GRUPOS` (14 perguntas em 5 tipos; `config.CTAS` é a lista plana e `CTAS[0]`
  continua a padrão), `CTA_VARIAR` (`sdr.cta_do_lead`: uma de cada tipo pelo número da empresa) e "Escrever a minha"
  (`__minha__` + `cta_livre`, recusada se não passar em `pergunta_segura`; até 14/12/2026, `texto_seguro`, que barrava
  a porcentagem). Antes a pergunta escolhida era ignorada pelos
  modelos do segmento (consultivo) e pelos tons pergunta/formal; agora, com pergunta escolhida, o 1º contato termina
  nela em qualquer tom (`_usar_modelos_do_segmento(manter={"apresentacao"})`, `tons.PRIMEIRA_COM_CTA`).
- Pergunta escrita à mão e cadência que não começa pela apresentação (04/12/2026, pedido de `<responsável>`: "não salvaram a
  mensagem que colocaram"): a pergunta era gravada, mas na "Pergunta primeiro" ia para o 2º toque e no "Convite por
  e-mail" não aparecia. Agora `cadencias.angulo_do_primeiro_toque(cad)` vai como `primeiro=` para
  `sdr.mensagens_por_regras` e `sdr.gerar_mensagens` (por `campanhas._mensagens` e `cadencias.aplicar`). Com o 1º
  toque fora da apresentação (`sdr.toque_da_pergunta`), as mensagens saem como sem pergunta escolhida e o 1º toque é
  refeito por `tons.primeiro_toque` (`PERGUNTA_COM_CTA` na pergunta rápida; `_com_cta` nos outros, e no convite antes
  do "Se quiser conversar"). Com a IA ligada, ela recebe a pergunta "palavra por palavra"; se mudar, vale a versão das
  regras. Tela: caixa de texto com contador (`config.CTA_MAXIMO`: 200, 500 em 04/12/2026 e 5000 desde 07/12/2026;
  `campanhas.cta` cresce no PostgreSQL por `banco.migrar_colunas` + `maior_no_codigo`, e o tamanho das colunas entra em
  `_versao_do_esquema`), as regras de `pergunta_segura` também na tela (`regras_cta`, avisa sem perder o formulário) e a
  pergunta de qual vale quando há texto na caixa e outra opção marcada. A página da campanha mostra a pergunta gravada
  (Canais e cadência, com as quebras de linha). Desde 07/12/2026 a caixa cresce com o texto (`crescerCta`) e
  `criar_campanha` troca o `\r\n` que o navegador manda por `\n` antes do corte em `CTA_MAXIMO`: a tela conta a quebra
  de linha como 1 caractere, e um texto no limite perdia o fim.
- Testes: `testes/test_tons_cadencias.py`, `testes/test_pergunta_final_escrita.py` e `testes/test_sem_frase_de_saida.py`.

## Corrigir e montar de novo (24/11/2026)

Pedido de `<responsável>`: a "Campanha 9" parou com "Não encontrei empresas novas de ... em "Campo Verde"/MT na lista
"contabilidades e adm cond PE & MG"" (a lista só tem PE e MG) e só dava para arquivar ou excluir. "Sugiro uma opção
para editar ou refazer campanha."

- `campanhas.pode_corrigir(camp)`: status `erro` e tipo `parceiros` (as de Empresas novas e de Renovação têm a busca e
  os avisos próprios: não têm o botão).
- Página da campanha: no aviso vermelho do erro, o botão **Corrigir e montar de novo** (`pode_corrigir` no contexto de
  `ver_campanha`: quem gerencia a campanha e pode criar campanhas); na lista, o atalho **Corrigir**.
- `GET /campanhas/{id}/corrigir` (`rotas/sdr.corrigir_campanha`, `exige("campanhas.criar")` + `_campanha(...,
  "campanhas.gerenciar")`): a mesma tela da Nova campanha (`_contexto_da_tela_nova`, também usado por `nova_campanha`)
  com tudo o que a campanha tinha: base, estado, cidade (`__todas__` = "Todas as cidades" da lista), segmentos,
  quantidade, tom, cadência, pergunta final (`_cta_da_tela`: a pronta marcada ou "Escrever a minha" com o texto),
  "Como enviar" (`visual.envio_da_campanha(db, camp)`), nome, canais, início (hoje, se era antes), número (admin) e
  objetivo. Os números e as vagas de WhatsApp são os do dono da campanha. No topo, o motivo do erro; o botão de salvar
  vira "Montar a campanha de novo".
- O POST continua sendo o de `/campanhas/nova`, com o campo `corrigir`: valida tudo antes de mexer, troca as escolhas
  da MESMA campanha (não cria outra; o dono continua o mesmo, regra dos disparos de 13/11/2026), zera erro/etapa/
  `so_fixo`, volta a `gerando`, registra `corrigiu_campanha` com o "antes e depois" e chama
  `gerar_em_segundo_plano` (um trabalho novo, do zero). Campanha que já saiu do erro (clique duplo, outra aba) não é
  mexida. Erro de validação volta para a tela de correção.
- Testes: `testes/test_corrigir_campanha.py`.

## Quem precisa de mim hoje e motivo obrigatório (auditoria P1.7, nov/2026)

- `app/hoje.py`, quadro no topo do Dashboard (`rotas/painel.py`, `templates/dashboard.html`): respostas quentes
  esperando (todas as oportunidades "nova" da AR desde 16/11/2026, da mais antiga para a mais nova), contagem das
  mornas, tarefas da pessoa de hoje e atrasadas (`Tarefa.tipo != "prospeccao"`; os toques ficam na Minha fila), leads
  da pessoa (`vendedor_id` ou `humano_id`) em `STATUS_COM_HUMANO` sem histórico há `dias_lead_parado` dias e sem
  tarefa pendente de hoje em diante ("esfriando") e `metricas.parceiros_parados`.
- Com o SDR Core ligado (24/12/2026, `hoje._da_memoria`): **Retornos combinados** (a tarefa `retorno` de hoje, atrasada ou
  dos próximos 7 dias, com a mensagem pronta) e **Escreveram de novo** (a última mensagem é do lead, nos últimos 14 dias, e ele
  não está em Oportunidades > Novas). Quem pode aprovar vê também quantos aprendizados esperam a decisão.
- Prazo: `hoje.prazo_para_assumir` = 2 horas úteis (`somar_horas_uteis`, com `horario_envio_inicio/fim`, segunda a
  sexta, sem feriados). A tela Oportunidades usa o mesmo prazo no selo ("responder até 10:30" / "fora do prazo") e no
  número "Fora do prazo". Meta da auditoria: mediana até atender abaixo de 2 h úteis (era 18,6 h).
- Motivo obrigatório: `Oportunidade.motivo` (coluna nova, entra sozinha no banco) com `config.MOTIVOS_DESCARTE`;
  descartar (um ou vários) sem motivo não faz nada e avisa; "Voltar para Novas" limpa o motivo. Lead "Perdido" sem
  `motivo_perda` é recusado na ficha, na mudança em lote e na API do Pipeline (o Pipeline já perguntava).
- Testes: `testes/test_quem_precisa_hoje.py`.

## Auditoria P0: brecha do WhatsApp, teto de frios e avisos por e-mail (nov/2026)

- **Robô não libera WhatsApp sozinho (P0.3).** Antes, qualquer mensagem recebida (inclusive "recebemos sua
  mensagem...") contava como conversa em `campanhas.whatsapp_liberado` (37 respostas de robô liberavam envio
  automático). Agora `sdr._resposta_de_robo` grava a entrada com `modo="robo"` e `leads_que_conversaram` ignora
  essas e as antigas que têm cara de robô (`sdr.e_resposta_automatica`). O filtro do banco em
  `processar_fila_whatsapp` também ignora `modo="robo"`.
- **Teto de contatos frios por número (P0.3).** `sdr.contato_frio` = não autorizou, nunca respondeu de gente, não é
  parceiro e ninguém da equipe cuida. `sdr.enviar_whatsapp_conectado` (clique, Disparar, fila automática e Empresas
  novas) chama `mensagens.limite_de_frios(db, conexao)` depois de escolher o número: no máximo
  `limite_frios_whatsapp` (padrão 20) frios por número por dia (`mensagens.frios_hoje`, que confere se o lead já tinha
  conversado na hora de cada envio) e pausa dos frios do número até amanhã com `pausa_frios_sair` (padrão 3) pedidos
  de SAIR no dia entre quem recebeu dele nos últimos 7 dias (`pedidos_para_sair_hoje`). Os textos têm "limite" e
  "este número" para a fila automática seguir com os outros números; no Disparar viram "número chegou ao teto de
  contatos frios do dia" / "número pausado hoje: pedidos para sair" (`motivo_curto`). Dados de 11/11/2026: o número
  u2 mandou 36 frios das Empresas novas no dia; o u6 chegou a 39 em 03/11. Testes: `testes/test_brecha_whatsapp.py`.
- **Avisos por e-mail (P0.2).** `app/alertas.py`, chamado por `rotinas.rodada` a cada 5 minutos (só na nuvem ou com
  `ALERTAS_LIGADOS=1`): ponte parada > 15 min, número em uso (enviou nos últimos 7 dias) desconectado > 15 min, banco
  >= 80% de `limite_banco_mb`, rotina com 3 falhas seguidas (`rotinas._passo` chama `alertas.falhou/funcionou`; na fila
  da API oficial cada marca conta as suas, `alertas.da_marca`),
  e-mails falhando (5+ na última hora e metade ou mais), caixa de envio recusando os e-mails da fila automática há
  mais de 1 hora (revisão de 04/12/2026: a fila não grava "Não saiu" nesse caso, o toque só espera, e a senha de app
  revogada deixava as campanhas paradas sem aviso por e-mail; `campanhas._avisar_caixa_com_erro` chama
  `alertas.caixa_com_erro`, o e-mail que sai chama `caixa_voltou`; config `alertas_caixas_email`, por caixa: a principal
  vai para a plataforma, a de uma pessoa para os administradores da AR dela; conta removida ou pausada e caixa que a
  fila não tenta há 3 dias ficam de fora), número pausado por SAIR, backup parado > 84 h e agendador
  parado > 30 min (`marcar_rodada`, avisa quando volta; parado, os avisos não rodam e quem avisa é o vigia do GitHub:
  o `/api/saude` responde 503 com a última rodada há mais de 30 min, `relogio.parado_desde`). Revisão de 05/12/2026:
  os textos falam do servidor (relógio `prospeccao-relogio`, cópia `prospeccao-copia` das 06:10, erro completo em
  `journalctl -u prospeccao`; WhatsApp parado: o serviço `whatsapp-leads` do servidor, nunca mais o `ligar_nuvem.bat`
  de um computador) e o padrão do `limite_banco_mb` é 10000 (era 500, o plano grátis do Supabase; onde a tela Geral já
  foi salva, o valor gravado continua valendo). Estado em
  `alertas_estado` (config JSON): 1 e-mail por problema, lembrete a cada 12 h, "✅ Resolvido" quando some. Vai para
  `alertas_emails` ou os administradores, e também para o sino. Tela: Configurações > Integrações > "Avisos de problema
  por e-mail" (com e-mail de teste, `POST /configuracoes/alertas/teste`; mostra também a última rodada do relógio e a
  última vez que a cópia foi para o Google Drive). Desde 22/12/2026 o aviso de número desconectado diz o motivo que o
  WhatsApp Leads informa (`_numero_desconectado`) e só manda ler o QR code quando é isso mesmo: número voltando sozinho
  = esperar; `motivo` = `versao` (o WhatsApp recusou a versão do WhatsApp Leads) = pedir a atualização do programa, sem
  pausar nem desligar o número. O sininho da fila, para o dono do número, segue a mesma regra
  (`campanhas._avisar_para_conectar`). Testes: `testes/test_alertas.py`, `testes/test_revisao_sdr_a1.py`
  (caixa recusando) e `testes/test_revisao_sdr_a2.py` (textos do servidor e relógio parado).
- **Versão do WhatsApp Leads perto de vencer (22/12/2026).** O WhatsApp recusa as versões antigas da biblioteca do
  WhatsApp Leads sem informar a data (em 21/12/2026 dois números pararam à noite). O WhatsApp Leads estima até quando a
  dele vale e manda na ponte (`versao_vence_em` no status, AAAA-MM-DD; o cálculo e a data ficam no `app/config.py` de
  lá). A partir de 3 semanas antes (`VERSAO_AVISAR_ANTES`), `alertas._versao_vencendo` abre a chave `versao`: "O
  WhatsApp Leads precisa ser atualizado até dd/mm" e, chegando a data ou com a versão já recusada em algum número
  (`motivo` = `versao`), "... agora". Lembrete por semana (`VERSAO_REPETIR`; se o e-mail não saiu, nova tentativa em
  12 h) e "✅ Resolvido: O WhatsApp Leads foi atualizado" quando chega a data de uma versão nova. Um problema pode ter o
  próprio ritmo de lembrete (`"repetir"`) e o próprio título e texto do "✅ Resolvido" (`"resolvido"`). Vale o último
  status recebido, mesmo com a ponte parada. Vai só para a MS (`ar` = AR MS). Sem o campo (WhatsApp Leads antigo) não
  avisa. A ponte só guarda os campos de `CAMPOS_STATUS` (`app/rotas/api.py`): campo novo no status entra lá também.
  Testes: `testes/test_alertas.py`.
- **API de licenças do Assinador MS (26/11/2026).** O Assinador MS virou produto com conta e licença, conferidas pela
  API `assinador-ms/api_licencas` (serviço `assinador-licencas`, 127.0.0.1:8040, no MESMO servidor). A cada 5 minutos
  `alertas.verificar` chama `conferir_licencas`: `GET config.LICENCAS_READY_URL` (padrão na nuvem
  `http://127.0.0.1:8040/api/v1/ready`; vazio fora dela e nos testes = não confere), espera até 10 s. No ar = 200 com
  `{"status": "ready"}`; 503 (banco das licenças fora), sem resposta, demora ou outra resposta = falha, contada em
  `alertas_licencas` (`{"seguidas", "erro", "desde"}`; só grava quando há falha ou quando zera). Com 2 seguidas
  (`LICENCAS_SEGUIDAS`, ~10 min: reiniciar ou publicar a API não avisa) `problemas_agora` abre a chave `licencas`
  ("Assinador MS: o servidor de licenças não responde"), que segue o caminho de sempre: 1 e-mail, lembrete em 12 h e
  "✅ Resolvido" na 1ª conferência no ar. Vai só para a MS (`ar` = AR MS: Admin Master, ou a lista `alertas_emails`, e
  os administradores da AR MS), nunca para outra AR. Registro no journal da Prospecção: "Assinador MS: API de
  licenças no ar" a cada conferência e um aviso (WARNING) a cada falha. Testes: `testes/test_alertas.py` (API falsa:
  caiu, avisou só a MS, não repetiu, lembrou, voltou; uma falha só não avisa; sem endereço não pergunta nada).
  O quadro "Problemas abertos agora" da tela mostra a quem é de uma AR só os da plataforma e os da AR dele
  (`alertas.ativos(db, ar)`), como os e-mails.

## Empresas novas: WhatsApp sai sozinho depois da aprovação (nov/2026)

- Pedido de `<responsável>` em 11/11/2026 ("se eu aprovei a campanha, era para entrar na fila de disparos"). Antes, o WhatsApp
  para quem nunca conversou com a MS esperava o clique em todas as campanhas (inclusive as da IA SDR: dos 121
  WhatsApps de parceiros, 106 saíram por clique).
- `campanhas.campanhas_que_saem_sozinhas` (tipos em `TIPOS_QUE_SAEM_SOZINHOS` = Empresas novas, ativas e aprovadas) e
  `toque_sai_sozinho` (até `DIAS_ATRASO_AUTOMATICO` = 2 dias de atraso; mais velho espera o clique, para não sair
  uma rajada). `processar_fila_whatsapp` inclui esses toques no filtro do banco e grava o resultado "Enviada sozinha
  (campanha de Empresas novas aprovada)". Valem as mesmas travas da fila automática: a vez de cada número (desde
  23/11/2026; antes `_vez_do_canal`, 1 a cada 3 min para a plataforma toda),
  limite por hora (15), por dia e por número (40), horário de envio, controle de frequência e SAIR.
- Minha fila e Envios (`fila._situacao`, parâmetro `automaticas`): "Sai sozinho: campanha de Empresas novas aprovada";
  toque futuro mostra "(sai sozinho)" ou "(vai esperar o seu clique)".
- **Ordem dos toques (12/11/2026):** a fila automática nunca manda um WhatsApp antes do anterior da mesma empresa na
  mesma campanha (`campanhas._toque_anterior_pendente`, `NOT EXISTS` no filtro de `processar_fila_whatsapp`). Caso
  real: campanhas com o 1º toque parado há dias esperando o clique e os seguintes chegando no dia deles. As telas usam
  `toques_com_anterior_pendente` (parâmetro `com_anterior` de `fila._situacao`): "Aguardando: o toque anterior desta
  empresa ainda não saiu" e, no futuro, "(espera o toque anterior sair)", só quando o primeiro toque em aberto da
  empresa está atrasado (na cadência normal o seguinte continua "sai sozinho"). O clique manual continua livre.
- **Intervalo mínimo da fila automática (12/11/2026):** `processar_fila_whatsapp` só pega empresa que não recebeu
  WhatsApp há `horas_minimas_automatico` = max(intervalo de Configurações, `HORAS_MINIMAS_FILA_AUTOMATICA` = 20 h)
  (`NOT EXISTS` em `mensagens`, mesma conta de `mensagens.ultimo_envio`). Caso real: com
  `horas_entre_contatos_whatsapp` = 0 na nuvem, a Britânica (Campanha 3) recebeu o 1º toque (atrasado) e o 2º com
  10 minutos. Telas: `leads_com_whatsapp_recente` (parâmetro `recentes` de `fila._situacao`): "Sai sozinho depois:
  a empresa recebeu WhatsApp há menos de 20 h". Envio por clique segue a configuração.
- **E-mail também (17/11/2026, pedido de `<responsável>`):** `processar_fila` só pega empresa que não recebeu e-mail há
  `horas_minimas_automatico(db, "email")` (`_recebeu_ha_pouco(db, "email", Tarefa.lead_id)`, a mesma conta do
  WhatsApp, com o helper usado pelas duas filas) e nunca dá dois e-mails à mesma empresa na mesma rodada. Caso real:
  com `horas_entre_contatos_email` = 0 na nuvem, 8 empresas de Empresas novas receberam 2 e-mails no mesmo dia em
  16-17/11 (dois toques marcados para o mesmo dia, ou dois atrasados soltos juntos com 3 minutos de diferença). Telas:
  `leads_com_contato_recente(db, ids, "email")` (parâmetro `recentes_email` de `fila._situacao`): "Sai sozinho
  depois: a empresa recebeu e-mail há menos de 20 h". A tela Envios mostra o intervalo da fila automática
  (`horas_minimas_automatico`), não o de Configurações. Envio manual segue a configuração.
- **Horário previsto de saída (17/11/2026, pedido de `<responsável>`: "do lado de programado, coloque o horário exato que vai
  sair o disparo"):** `fila.itens_da_fila` monta as linhas das telas Minha fila e Envios com `situacao_e_previsao`
  (`_situacao` ficou como atalho sem o horário). Para o toque que sai sozinho (`automatico`: e-mail com o envio
  automático ligado; WhatsApp `sozinho` que não espera o anterior), `_previsao` parte do horário marcado (nunca antes de
  agora), soma as 20 h desde o último envio do canal (`campanhas.ultimos_envios_recentes`, que dá a hora do último
  envio; `leads_com_contato_recente` virou atalho dele), espera o WhatsApp da empresa no e-mail das Empresas novas
  (os WhatsApps são calculados primeiro, `previsto_zap`) e leva para a janela de envio (`campanhas.JanelaDeEnvio` /
  `janela_de_envio`: dia útil, `horario_envio_inicio`-`fim` (sempre lidos com `util.hora_hhmm`: "8:12" vale como
  "08:12"; Configurações > Geral grava HH:MM e recusa horário inválido ou fim antes do início. Em 19/11/2026 o
  "8:12" do Grupo Certy, comparado como texto, deixou a AR "fora do horário" e parou a fila dela desde 18/11 12:31;
  `testes/test_horario_envio.py`); na Renovação também `renov_hora_inicio`-`fim`, feriados e
  os 10 minutos de margem do WhatsApp). A linha mostra "sai hoje às 15:00 / amanhã às 08:41 / 18/11 às 10:00"
  (`quando_sai`) ao lado do selo; a explicação ganha o motivo quando o horário muda ("sai quando completar 20 h do
  último WhatsApp..."). Toque que pode sair agora mas está fora da janela da Renovação passa de "Sai sozinho" para
  "Fora do horário". A previsão não simula a fila (um WhatsApp a cada 8-12 min e um e-mail a cada 3-4 min na plataforma): com muitos livres na mesma hora,
  alguns saem minutos depois. Teste: `testes/test_previsao_de_saida.py`.
- Campanhas de parceiros (12/11/2026, pedido de `<responsável>`: "a partir do momento de aprovadas, entrem na fila de
  envios"): **toda campanha nova da IA SDR já vem com o WhatsApp automático ligado** (`rotas/sdr.py`, config
  `whatsapp_sozinho_padrao` = "1" em Configurações > Geral; "0" volta ao clique nas próximas) e as campanhas em aberto
  daquele dia foram ligadas por script. O admin desliga em cada campanha no cartão **WhatsApp sai sozinho depois da
  aprovação**; desligado, contato frio = clique. Começou com a Campanha 3 (só ela, a pedido). `Campanha.whatsapp_sozinho`
  (coluna nova), permissão `campanhas.whatsapp_sozinho` (padrão: só admin), `POST /campanhas/{id}/whatsapp-sozinho`
  (`ligar` = 1/0, na rota das ações da campanha; Empresas novas não muda; registro `ligou_whatsapp_sozinho` /
  `desligou_whatsapp_sozinho`). `campanhas_que_saem_sozinhas` devolve `{id: tipo}` e `motivo_automatico` monta o
  texto: "Enviada sozinha (campanha aprovada com WhatsApp automático)" e "Sai sozinho: campanha aprovada com WhatsApp
  automático". Mesmas travas da fila automática, inclusive o teto de 20 frios por número por dia.
  Testes: `testes/test_empresas_novas_automatico.py` e `testes/test_whatsapp_sozinho.py`.
- **Cancelar envios** (Minha fila e Envios, nov/2026): `POST /fila/cancelar/{id}` (um toque) e `POST /fila/cancelar-varios`
  (os ids mostrados na tela, no máximo `LIMITE_MOSTRAR`; o botão só aparece com algum filtro escolhido). Permissão
  `fila.enviar` + dono da campanha ou responsável pelo lead (`_toque_permitido`). `campanhas.cancelar_toques` cancela
  só os toques escolhidos, grava histórico e registro (`cancelou_envio`/`cancelou_envios`) e devolve a empresa sem
  toque em aberto para "Pesquisando"/"Novo". Testes: `testes/test_fila_cancelar.py`.
