# SDR MS (prospeccao-parceiros): ficha do projeto

Regras gerais em `../../CLAUDE.md`. Servidor, publicação, cópias e os valores dos marcadores estão em `../CLAUDE.md`
(Sistema MS, fora do git). Este repositório é **público**. Histórico: `docs/historico.md`.

## Contexto
Sistema web da MS Certificação Digital (e de marcas parceiras, em white label) para prospectar escritórios de
contabilidade e torná-los parceiros que indicam clientes, vender certificado digital para empresas recém-abertas
(Empresas novas) e avisar clientes do vencimento do certificado (Renovação). Campanhas por WhatsApp e e-mail, IA SDR,
conversas, oportunidades, vendas, comissões e painel do Admin Master. Código, telas e textos em português. O manual de
uso é o `LEIAME.md`: atualize junto com cada mudança de tela ou regra.

## Papel no Sistema MS
É o centro do Sistema MS: guarda leads e campanhas e decide o que sai e quando. Os WhatsApps saem pelo WhatsApp Leads
(`../whatsapp-leads`). Cuida também da manutenção e das conferências do servidor dos três sistemas e, deste computador,
da publicação e das cópias fora do servidor.

## Tecnologias
Python + FastAPI + SQLAlchemy + Jinja2. PostgreSQL no servidor; SQLite no computador e nos testes. Anthropic (IA),
CNPJá (Empresas novas), API oficial do WhatsApp (Meta), SMTP e IMAP.

## Estrutura
- `app/main.py`: o app FastAPI; registra as rotas de `app/rotas/` e, no servidor, prepara o banco antes de cada pedido.
- `app/banco.py`: conexão, `sessao()`, `agora()`, configurações (`ler_config`/`gravar_config`, por marca) e
  `migrar_colunas` (coluna nova nasce sozinha). `app/modelos.py`: todas as tabelas. `app/config.py`: padrões e fuso.
- `app/rotas/`: uma por área: `sdr` (campanhas), `envios`, `fila` (Minha fila), `conversas`, `whatsapp`, `oficial`
  (API oficial), `empresas_novas`, `renovacao`, `leads`, `agenda`, `comercial`, `painel` (dashboard), `admin`
  (configurações), `master` (Admin Master), `permissoes`, `auth`, `api` (`/api/cron`, `/api/saude`), `portal`,
  `visuais`, `agente` (o balão do SDR Core).
- `app/campanhas.py`: montar e aprovar campanhas, filas automáticas de e-mail e WhatsApp, janela de envio, regras de atraso.
- `app/cadencias.py` (toques e horários; `ativas_da_marca`: as cadências da plataforma e as da marca);
  `app/vagas.py` e `app/vagas_email.py` (vagas por número e por marca).
- `app/textos_prontos.py`: ritmo humanizado do Grupo Certy (3 toques com os textos da equipe, sem IA; nome de quem envia
  e saudação pela hora do envio). Ângulos `humano_*`; a cadência é só da marca (`tenant_id`).
- `app/versoes.py`: o texto do 1º contato em duas versões (teste A/B das Empresas novas e dos textos prontos): o que a campanha
  guarda, o sorteio e o texto mudado à mão. O resultado é de `app/aprendizado_contas.py` ("Teste A/B do 1º contato", em
  `docs/ia-sdr.md`).
- `app/rotinas.py`: o relógio (rodada a cada minuto e rotina de hora). `app/trabalhos.py`: tarefas longas em etapas.
- `app/sdr.py` (IA SDR e envio de WhatsApp), `app/ia.py` (Anthropic), `app/mensagens.py` (limites e registro de envios).
  `app/pedido_de_saida.py`: a única decisão do que é um pedido para sair (campanhas, equipe e número oficial).
- SDR Core, o agente do balão (conversa com a equipe, só lê): `app/agente.py` (conversas, limites, a pergunta em segundo
  plano), `app/agente_ferramentas.py` (o que ele consulta), `app/agente_atalhos.py` (opções prontas, sem IA),
  `app/agente_instrucoes.py` (o que a IA sabe), `app/agente_ia.py` (Anthropic), `templates/_agente*.html`,
  `static/agente.js` e `agente.css`. Detalhes em `docs/ia-sdr.md`, "SDR Core".
- `app/memoria.py`: a memória de cada lead (a IA lê a conversa depois que ela para: fatos, objeções, retorno pedido, etapa e
  próxima ação). `app/aprendizado.py` (guardar, aprovar, usar) e `app/aprendizado_contas.py` (as contas, sem IA): o que os
  resultados de cada marca mostram, na tela Inteligência. Detalhes em `docs/ia-sdr.md`, "Memória dos leads" e "O que a marca
  aprende".
- `app/empresas_novas.py` (busca na CNPJá), `app/renovacao.py`, `app/feriados.py`, `app/whatsapp_oficial.py` (Meta),
  `app/conexoes.py` (números de WhatsApp), `app/alertas.py` (avisos por e-mail).
- `app/ars.py`, `app/isolamento.py`, `app/marca.py`: white label (marcas = AR). `app/autorizacao.py`: permissões.
- `app/integracoes/`: `email_smtp`, `email_imap`, `whatsapp_leads` (ponte com o WhatsApp Leads), `whatsapp_cloud`, `dns_email`.
- `app/util.py` (números, textos, máscaras); `app/rede.py`: endereços que o servidor abre (site do lead, servidor de
  e-mail do "Outro provedor"): só os da internet, conferidos no DNS (`rede.host_publico`; `event_hooks=rede.SO_INTERNET`
  nos `httpx`, que confere também cada redirecionamento).
- `app/templates/` e `app/static/`: telas Jinja2, CSS e JS.
- `testes/`: pytest (cerca de 150 arquivos); `conftest.py` cria um banco SQLite temporário.
- `servidor/`: instalação e rotinas do servidor (`instalar_servidor.sh`, `instalar_sistema.sh`, unidades systemd,
  `Caddyfile.modelo`, `ms_manutencao.py`, `aviso_google.gs`) e os roteiros que o computador chama por `ssh -t`
  (`redefinir_senha.sh`, `restaurar_backup.sh`, `dados_da_marca.sh`; os dois últimos pelo `com_configuracoes.py`);
  `servidor/pc/`: scripts que rodam no computador, como o `enviar_codigo.sh` da publicação (Git Bash), o
  `baixar_copias.py` das cópias, o `entrar_no_servidor.py` (`ssh -t` e `scp` dos `.bat` acima) e o
  `preparar_migracao.py` (`--da-copia` monta as configurações de um servidor novo pela cópia das chaves).
- `docs/`: `migracao-hostinger.md` (servidor e publicação), `manutencao-servidor.md`, `arquitetura.md`,
  `white-label.md`, `ia-sdr.md`, `renovacao.md`, `whatsapp-oficial.md`, `permissoes.md`, `historico.md`.
- `.claude/agents/sdr-core.md`: o SDR Core, agente comercial do Claude Code (só lê): escreve campanhas, mensagens e
  respostas para uma marca por vez ("use o sdr-core para o Grupo Certy..."). Não é a IA SDR do sistema (`app/sdr.py`). O
  mesmo agente dentro do sistema é o do balão. Mudou uma tela, regra ou cadência que a seção 12 dele cita, ou a regra do
  aprendizado (seção 13)? Mude nele e em `INSTRUCOES` (`app/agente_instrucoes.py`) junto.
- Raiz: `.bat`/`.py` de uso no computador (instalar, iniciar, testar, backup, importar...); `api/index.py` e
  `vercel.json` (a Vercel só redireciona o endereço antigo); `.github/workflows/vigia.yml`; `docker-compose.yml` (forma
  alternativa de instalar, que a produção não usa).

## Arquitetura (fluxos principais)
- Campanha: criada (Nova campanha da IA SDR/parceiros, "Buscar agora" das Empresas novas ou Renovação) → `gerando`
  (montagem em etapas) → `aguardando_aprovacao` (toques `rascunho`) → aprovar (`campanhas.aprovar`) → `ativa` (toques
  `pendente`, colocados nas vagas do número) → toque enviado vira `feita`. Com a configuração `aprovacao_obrigatoria`
  em "0", a campanha é aprovada ao ficar pronta. Cadência padrão da IA SDR: 4 toques (D1, D3, D7, D12).
- Relógio: o servidor chama `/api/cron` a cada minuto; `rotinas.rodada` roda as filas (e-mail, WhatsApp, API oficial),
  lê e-mails (5 min), Empresas novas e Renovação (15 min), avisos (5 min), a memória dos leads (2 min, numa thread), as
  contas do aprendizado (1 vez por dia em cada marca) e a rotina de hora (feriados, replanejar vagas, limpezas).
- Fila de e-mail: um por vez (3 a 4 min), limites por hora, dia, domínio e campanha. Fila de WhatsApp: um por número a
  cada 8 a 12 min, limites por número (dia, hora, contatos frios) e 20 h entre dois envios do mesmo canal para a mesma
  empresa. WhatsApp com mais de 2 dias de atraso não sai sozinho.
- Números de WhatsApp: cada pessoa tem o seu (ou usa um compartilhado); o Admin Master adiciona quantos quiser, cada um
  de uma marca. A Renovação pode sair pela API oficial da Meta.
- Vagas (`app/vagas.py`): ao aprovar, cada WhatsApp entra numa vaga do número (pelo ritmo, no horário de envio da
  marca). De hora em hora, os atrasados de dias anteriores e as horas lotadas vão para a próxima vaga.
- Envios e Minha fila contam a fila inteira pela mesma função (`proximos_envios`, em `app/rotas/fila.py`): regra nova
  sobre o que aparece nelas vai ali. Atrasado x Programado: atrasado = passou mais de 30 min da hora marcada
  (`campanhas.TOLERANCIA_ATRASO`) ou foi remarcado pelo sistema (`Tarefa.atrasado_desde`, gravado por
  `campanhas.guardar_atraso`); filtros Atrasados | Hoje | Amanhã | Próximos dias sem repetir.
- Telas: Envios (enviados, próximos, regras), Minha fila, Conversas, Oportunidades, Empresas novas, Renovação,
  Campanhas, Configurações e Painel master (Admin Master: a plataforma e as marcas).
- Balão do SDR Core (`base.html`, em toda tela da equipe; tela `/agente`): a opção pronta é respondida por regras; a
  pergunta escrita volta "pensando", uma thread conversa com a IA e o balão pergunta até ficar pronta. Marca da sessão,
  permissão e alcance conferidos em cada consulta. Módulo `modulo_agente` (Painel master), permissões `agente.usar` e
  `agente.configurar`, limites `agente_limite_mes`, `agente_limite_dia` e `agente_limite_memoria` por marca.
- Memória e aprendizado: nada envia nem muda sozinho. A próxima mensagem e o retorno pedido ("me chama em março", uma `Tarefa`
  com `angulo="retorno"`) esperam uma pessoa; o que os resultados mostram só vale depois que alguém com
  `inteligencia.aprovar` aprova.
- White label: cada marca (AR, tabela `tenants`) tem configurações próprias (`configuracoes_ar`) e visual
  (`marcas_ar`); o filtro por marca nas consultas é automático (`isolamento.py`).

## Banco de dados (tabelas principais)
- `leads` (empresas e contatos), `campanhas` (`versoes` = o texto do 1º contato como estava na montagem, com a segunda versão se
  houver teste A/B), `tarefas` (toques das campanhas e agenda: data, hora, canal, status; `atrasado_desde` = a hora que o toque
  perdeu, só para as telas; `versao` = qual versão a empresa recebe), `mensagens` (envios e respostas), `historico` (linha do
  tempo do lead), `oportunidades` (lead que respondeu).
- `usuarios`, `equipes`, `papeis`, `permissoes_papel`, `excecoes_permissao`, `conexoes_whatsapp`, `contas_email`,
  `contas_whatsapp_oficial`.
- `configuracoes` (plataforma), `configuracoes_ar`, `tenants`, `marcas_ar`, `acessos_master`.
- `mensagens_whatsapp`/`anexos_whatsapp` (cópia das conversas), `ponte_whatsapp` (fila para o WhatsApp Leads),
  `comandos_whatsapp` (pedidos da tela WhatsApp), `trabalhos` e `travas` (tarefas longas e trava entre cópias do sistema).
- `parceiros`, `clientes`, `produtos`, `vendas` (`certificado_anterior_id` = o certificado que a venda de renovação
  renovou), `certificados` (Renovação), `cadencias`/`passos_cadencia`, `logs` (auditoria), `notificacoes`,
  `base_conhecimento` (respostas da IA).
- `memorias_lead` (uma por lead), `memoria_uso` (conversas lidas e gasto por marca e dia) e `aprendizados` (o que cada marca
  aprendeu: contas, códigos e a pergunta ou o texto dela que ganhou). `oportunidades.motivo` guarda também no que deu o
  atendimento, e `motivo_em`, até que hora da conversa ele vale.
- `agente_conversas`/`agente_mensagens` (conversas de cada pessoa com o SDR Core, 90 dias), `agente_notas` (os polegares da
  equipe, só códigos) e `agente_uso` (perguntas e gasto por pessoa e dia).

## Integrações
- WhatsApp Leads (mesmo servidor), pela ponte: `app/integracoes/whatsapp_leads.py` e as rotas `/api/ponte/*` de
  `app/rotas/api.py`. No servidor o SDR roda com `MODO_NUVEM=1` (posto pelo `instalar_sistema.sh`), que liga
  `config.WHATSAPP_PONTE`: os envios esperam na `ponte_whatsapp` e os pedidos das telas WhatsApp e Conversas na
  `comandos_whatsapp`. O WhatsApp Leads vem buscá-los em `/api/ponte/troca`, com o cabeçalho `x-token` =
  `WHATSAPP_PONTE_TOKEN` (no WhatsApp Leads, `PROSPECCAO_TOKEN`), a cada 1 min de dia e 5 min à noite, ou de poucos
  em poucos segundos com a tela WhatsApp ou Conversas aberta ou com envios e pedidos esperando (o `intervalo` da
  resposta), e devolve status, respostas, fotos e áudios. Nas duas tabelas, `retirada_em` = a hora em que o WhatsApp
  Leads levou; sem confirmação em 3 h, a mensagem volta a "aguardando" e o pedido vira "erro"
  (`docs/deploy-vercel.md`). A arte do aviso da Renovação (`URL_DA_ARTE` em `app/renovacao.py`) é desenhada pelo
  WhatsApp Leads.
- Sem a ponte (num computador com a pasta `../whatsapp-leads` ao lado), o SDR chama a API direta do WhatsApp Leads:
  `WHATSAPP_LEADS_URL` (padrão `http://127.0.0.1:8000`), com o token de `WHATSAPP_LEADS_TOKEN` ou da pasta vizinha
  (`WHATSAPP_LEADS_PASTA`, arquivo `dados/token_integracao.txt`). No servidor isso não é usado.
- Assinador MS (mesmo servidor): `app/alertas.py` confere o `/ready` da API de licenças; o `servidor/Caddyfile.modelo`
  importa o `assinaturas.caddy` do Assinador; o `servidor/pc/baixar_copias.py` traz também as cópias das licenças.
- Meta (`app/whatsapp_oficial.py`, webhook em `app/rotas/api.py`), e-mail (`app/integracoes/email_smtp`, `email_imap`,
  `dns_email`), Anthropic (`app/ia.py` e, no balão, `app/agente_ia.py`) e CNPJá (`app/empresas_novas.py`).
- IA em produção: ligada nas campanhas, na leitura das respostas, no balão e na memória dos leads, pela
  `ANTHROPIC_API_KEY` do servidor
  (`/etc/prospeccao/ambiente.base`). A chave só do balão (`AGENTE_API_KEY`, colada em Configurações > Integrações) é
  opcional e não desliga a das campanhas.

## Servidor e rotinas
- VPS da Hostinger (Ubuntu): PostgreSQL local, Caddy (HTTPS), serviço `prospeccao` (uvicorn). Endereço e detalhes em
  `docs/migracao-hostinger.md`. O Supabase antigo ficou só de reserva.
- Rotinas (systemd, `servidor/*.timer`): relógio a cada minuto; cópias às 06:10 (Prospecção) e 06:30 (WhatsApp
  Leads); manutenção semanal no domingo às 03:00 (cópias, atualizações, limpeza, reinício se precisar); conferência
  diária às 07:15 e 3 min depois de ligar (`docs/manutencao-servidor.md`), que confere também o relógio (desabilitado,
  ou sem rodada boa em 10 min pelo `journalctl`) e as cópias fora do servidor (marca
  `/var/lib/ms-manutencao/copias_fora.ok` com mais de 84 h, 3 dias e meio, para o fim de semana com o computador
  desligado não avisar). Atualizações de segurança todo dia às 05:00 (até 05:30), fora da janela das cópias:
  reiniciam na hora o banco e os sistemas quando muda uma biblioteca deles.
- Avisos: `app/alertas.py` (e-mail aos administradores: filas paradas, cópia que falhou, manutenção, API de licenças do
  Assinador); de fora do servidor, o Apps Script do Google (`servidor/aviso_google.gs`, a cada 5 min, o principal) e,
  de reserva, o `.github/workflows/vigia.yml`, que confere `/api/saude` quando o GitHub consegue rodar (de 1 a 5 vezes
  por dia) e se desliga depois de 60 dias sem mudança no repositório. O `/api/saude` responde 503 quando o relógio das
  filas não roda há mais de 30 min (`relogio.parado_desde`) e o vigia falha com isso: os avisos de `app/alertas.py`
  rodam dentro da rodada e param junto, e o Apps Script só abre o `/login`. Nas máquinas da Amazon (AWS) que o GitHub
  usa, a conexão com o servidor não abre desde 13/12/2026: lá, sem nenhuma resposta, o vigia termina só com um aviso,
  sem e-mail (`docs/manutencao-servidor.md`, "Vigia do GitHub").
- Voltar uma cópia (`restaurar_backup.bat`, opção 1) e exportar ou apagar os dados de uma marca (`exportar_ar.bat` e
  `apagar_ar.bat`, opção 2) rodam no servidor, por `ssh -t` (`servidor/restaurar_backup.sh`,
  `servidor/dados_da_marca.sh`). O `restaurar_backup.sh` para também a cópia automática (`prospeccao-copia.timer`,
  volta ao estado de antes) e, depois que o banco começou a ser apagado, deixa o relógio desabilitado mesmo com a cópia
  inteira (conferir a Minha fila e religar com `systemctl enable --now prospeccao-relogio.timer`); erro antes de apagar
  o banco: nada mudou. Com a cópia das 06:10 em andamento (`prospeccao-copia.service`, oneshot: "activating"), o
  roteiro nem começa. Cópia na hora: `systemctl start prospeccao-copia` no servidor.
- Cópias fora do servidor (tarefa do Windows, veja `../CLAUDE.md`): `dados/chamar_cron.ps1` →
  `servidor/pc/baixar_copias.py` (`docs/migracao-hostinger.md`, "Cópias fora do servidor"). O `baixar_copias.py` baixa
  com o nome terminado em `.parcial` e só conta a cópia com o tamanho que ela tem no servidor; rodada sem erro grava a
  marca `copias_fora.ok` no servidor por `ssh`; sem o `.venv`, a tarefa registra o erro no `dados/agendador.log`.
- A cópia da Prospecção leva junto as chaves do servidor: `chaves_AAAA-MM-DD.cripto`, cópia do
  `/etc/prospeccao/ambiente.base` (com `SECRET_KEY` e `CHAVE_CRIPTOGRAFIA`), com a mesma senha das cópias, gravada por
  `fazer_backup.guardar_chaves`; sem elas, o `prospeccao-copia` termina com erro. O `baixar_copias.py` traz esse
  arquivo com as cópias da Prospecção. Servidor novo: `servidor/pc/preparar_migracao.py --da-copia`
  (`docs/migracao-hostinger.md`, "Servidor novo").

## Regras
- Coluna nova: `banco.migrar_colunas` cria no PostgreSQL no primeiro acesso depois da publicação (o mais seguro é
  nullable e sem default). Coluna de texto que cresceu no código (`String(n)` maior) cresce no PostgreSQL também (só
  aumenta; o tamanho entra em `_versao_do_esquema`).
- Marcas: o filtro automático só vale na sessão de uma tela. A de `banco.sessao()` (rotinas, campanhas, buscas, ponte)
  vê todas: procure e crie dizendo a marca (`cadencias.marca_da_campanha`, `criar_lead(..., ar=)`,
  `sdr._da_mesma_ar`) e leia a configuração com `usar_config_da_ar`. Teste: `testes/test_marcas_separadas.py`.
- Envio: o número, a conta de e-mail e o nome da empresa no texto são os da marca da campanha ou do lead
  (`conexoes.marca_do_envio`), não os da pessoa: o Admin Master é da MS e também faz campanhas dentro das marcas. Use
  `conexoes.do_envio`, `contas_email.para_enviar(db, quem, ar)` e `marca.aplicar(texto, quem, ar)`. O que é da plataforma
  (papel, cadência, modelo) só muda fora das marcas (`autorizacao.motivo_para_nao_mudar`). Teste:
  `testes/test_marcas_admin_master.py`.
- Dono da campanha: é uma pessoa da marca dela. Quem cria e não é da marca (o Admin Master dentro dela) escolhe a pessoa
  na tela. Tela nova que cria campanha: `campanhas.pedir_dono` para perguntar (`_dono_da_campanha.html`) e
  `campanhas.dono_escolhido` no `POST`, antes de criar ou de gastar crédito.
- Configuração de cada marca: em `banco.CHAVES_DA_AR` (sem valor próprio, a marca usa o da plataforma) ou em
  `banco.CHAVES_SO_DA_AR` (nunca usa o da plataforma: a das Empresas novas). A conta da CNPJá é uma só: a chave e a lista
  de exclusão são da plataforma. Teste: `testes/test_empresas_novas_por_marca.py`.
- Ajuste de dados que roda uma vez na publicação: nome novo em `banco.AJUSTES_DE_DADOS` e a chamada em `criar_tabelas`.
- Hora de Brasília (`config.py` fixa UTC-3): `date.today()` e `banco.agora()` são a hora local.
- Rota `async def` que fala com a rede (sites, APIs, SMTP, IMAP) trava o site inteiro enquanto espera: use
  `await run_in_threadpool(...)` ou uma rota `def` comum (exemplos: "Enviar agora" da Minha fila, as ações da
  campanha em `rotas/sdr.py` e o webhook da Meta em `rotas/api.py`).
- Endereço de volta que vem da tela (`voltar_para`): só por `_destino_seguro` (`rotas/sdr.py`), senão leva para outro site.
  Texto que chega de fora entra no banco sem o caractere nulo (`util.sem_nulo`): o PostgreSQL recusa.
- As filas e as vagas leem `Tarefa.data`/`hora`; `vagas.replanejar` regrava data e hora dos atrasados de hora em hora.
- O planejador de vagas conta pelo ritmo (6 por hora no horário de envio), não pelos limites por dia do número (total e
  contatos frios) nem pelo da campanha, que a fila respeita: o que passa disso sobra para o dia seguinte.
- Leitura da resposta (`pedido_de_saida.py`, `sdr.robo_com_certeza`): para o robô a sequência continua, então nas campanhas só conta
  como robô o que nenhuma pessoa escreveria, e nunca quem fala em sair; na dúvida, a IA lê e, sem ela, uma pessoa. Mudou uma frase?
  Rode `testes/test_leitura_da_resposta.py` e compare a versão no ar com a nova nas respostas de verdade, só no servidor e só com
  contagens. `sdr.e_resposta_automatica` é também dos limites de envio: não mude nela por causa da leitura.
- Consulta nova para o SDR Core: em `agente_ferramentas.py`, com a permissão da tela que mostra o dado, `_da_marca` em
  toda consulta e `limpo` em todo texto livre (telefone, e-mail e CPF não vão para a IA). Nada de data ou nome em
  `INSTRUCOES`: o que muda a cada pergunta desfaz o cache e encarece.
- Tela nova que mostre a memória de um lead: sempre por `memoria.visoes` (ou `visao`, `ficha`), que esconde o que passou só
  por um número de WhatsApp que a pessoa não abre. Nada lento (IA) dentro de um pedido nem da rodada do relógio.
- Teste A/B do 1º contato: quem muda à mão o texto de um toque passa por `campanhas.editar_texto_do_canal` (ou chama
  `versoes.escrita_a_mao`), que tira a empresa da conta; toque novo copiado de outro (reenvio, e-mail incluído) copia também a
  `versao`. Mudou um texto pronto da equipe? O teste que o usava recomeça do zero.
- Aprendizado: o que é de uma marca só chega a outra pela frase de `aprendizado_contas.geral`. Mudou uma conta de
  `aprendizado_contas.py`? Confira a proporção de enganos ("O que a marca aprende", em `docs/ia-sdr.md`).
- Mudou a ponte com o WhatsApp Leads? Mude o lado de lá junto (`../whatsapp-leads/app/ponte_nuvem.py` e
  `app/integracao.py`).
- Commits em português: título "Área: resumo", depois o pedido com a data e a lista do que mudou.

## Testes
- Testes (PowerShell): `$env:PYTHONIOENCODING="utf-8"; .venv\Scripts\python.exe -m pytest -q -p no:cacheprovider testes`
  (cerca de 10 min) ou `testar.bat`. Para um arquivo, troque `testes` pelo caminho dele.
- Preparar (uma vez): `instalar.bat` cria o `.venv` e instala `requirements-dev.txt` (o sistema e o pytest).
- Rodar local: `iniciar.bat` → http://localhost:8001 (cria `dados/` com banco e chaves locais).
- Os testes usam SQLite e a produção PostgreSQL: SQL específico de um banco pode quebrar no outro.
- O banco dos testes é um só para a rodada inteira e guarda os envios dos outros testes: teste que depende dos limites
  de envio ajusta esses limites dentro dele, como o `testes/test_sdr.py` já faz.
- Nos testes, o "agora" é trocado por módulo (monkeypatch em `fila.agora`, `vagas.agora`...); não há freezegun.

## Publicação
- Testes → commit → push na `main` → `bash servidor/pc/enviar_codigo.sh <IP do servidor>` e depois, no servidor,
  `instalar_sistema.sh sistema.mscertificados.com.br <nome do servidor na Hostinger>` (comandos prontos em
  `../CLAUDE.md`; passo a passo em `docs/migracao-hostinger.md`, "Publicar"). O push NÃO publica o sistema: na Vercel (projeto `prospeccao-parceiros`), ele só publica de novo o
  `vercel.json`, que leva o endereço antigo `prospeccao-parceiros.vercel.app` para o sistema. Não apague esse projeto
  nem mude o `vercel.json`: os links de descadastro dos e-mails antigos usam esse endereço.
- `enviar_codigo.sh` manda a `main` do GitHub (o que não teve push não vai), mostra o que entra no ar, marca a versão em
  `/opt/prospeccao/VERSAO` e guarda a anterior em `/root/prospeccao-anterior`; o WhatsApp Leads vai junto se a pasta
  `whatsapp-leads` estiver ao lado. Se o site não voltar, o `instalar_sistema.sh` termina com erro e mostra o comando
  para voltar a versão anterior.

## Segurança
- Repositório público: nada de senhas, chaves, IPs, e-mails ou dados de clientes. `dados/` e `.env` ficam fora do git.
  Nos documentos, use marcadores (`<responsável>`, `<dono do sistema>`, `<IP do servidor>`, `<nome do servidor na
  Hostinger>`); os valores ficam em `../CLAUDE.md`, fora do git. E-mail só de exemplo (`exemplo.com.br`):
  `testes/test_revisao_sdr_d1.py` recusa os outros fora de `testes/`.

## Não fazer
- Não importe o app fora do pytest (ex.: `python -c "import app..."`) na pasta do projeto: ele cria `dados/` com banco e
  chaves novos.
- Não use o `dados/supabase.txt` (Supabase antigo) como banco do sistema: `fazer_backup`, `restaurar_backup`,
  `importar_lista` e os da LGPD não o usam.
- Não mova esta pasta sem a `whatsapp-leads` ao lado nem sem mudar a tarefa do Windows das cópias (`../CLAUDE.md`).
