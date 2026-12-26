# Publicar na Vercel (sistema na nuvem)

> **Desde 17/11/2026 o sistema não roda mais na Vercel:** site, banco e WhatsApp Leads estão juntos no servidor da Hostinger ([migracao-hostinger.md](migracao-hostinger.md), que também diz como publicar). O servidor roda com `MODO_NUVEM=1`, então continua valendo o que este documento explica do **modo nuvem** (trabalhos em etapas, relógio por `/api/cron`, configurações de e-mail no banco e a **ponte com o WhatsApp Leads**), com uma diferença: o WhatsApp Leads roda no mesmo servidor, não num computador. Onde o texto diz "o computador" (o do WhatsApp Leads), leia "o WhatsApp Leads do servidor": ele chama `http://127.0.0.1:8001/api/ponte/*` com o endereço e a senha de `/etc/whatsapp-leads/ambiente` (`PROSPECCAO_URL` e `PROSPECCAO_TOKEN`, igual ao `WHATSAPP_PONTE_TOKEN` daqui), sem `ligar_nuvem.bat`. O resto (Vercel, Supabase, planos e o passo a passo) é da época da Vercel e ficou como histórico; hoje a Vercel só redireciona o endereço antigo.

**Como era até 17/11/2026.** Endereço: o domínio gratuito da Vercel (`https://<projeto>.vercel.app`, escolha de `<responsável>`; domínio próprio é opcional). O sistema roda na Vercel, os dados ficam num
**PostgreSQL** (Supabase, plano grátis) e o **WhatsApp continua no computador da MS** (WhatsApp Leads).
Planos: Vercel **Hobby** e Supabase **Free** (escolha da MS); ver "Plano grátis" abaixo.

## O que muda na nuvem (e por quê)

| Neste computador | Na Vercel | Onde está no código |
|---|---|---|
| Banco `dados/banco.db` (SQLite) | PostgreSQL (`DATABASE_URL`) | `config.py`, `banco.py` (`preparar_banco_na_nuvem`) |
| Chaves geradas em `dados/` | `SECRET_KEY` e `CHAVE_CRIPTOGRAFIA` obrigatórias nas variáveis | `config.py` (`FaltaConfiguracao`) |
| Relógio interno a cada 60 s | Hoje: **Agendador do Windows** (computador da MS) chama `/api/cron?reserva=1` a cada minuto, com `CRON_SECRET`, e o Vercel Cron 1 vez por dia. No Pro (Fase 0): Vercel Cron a cada minuto e o computador só de reserva | `vercel.json`, `rotas/api.py`, `relogio.py`, `rotinas.rodada(None)` |
| Linhas de execução em segundo plano | **Trabalhos em etapas** retomáveis (campanha, busca, personalização) | `trabalhos.py` |
| Tela de e-mail grava no `.env` | Grava no banco, **criptografado**; todas as cópias releem a cada 30 s | `arquivo_env.py` |
| Prospecção chama o WhatsApp Leads | **Ponte invertida**: o WhatsApp Leads chama a nuvem (1 min de dia, 5 min à noite) | `integracoes/whatsapp_leads.py`, `rotas/api.py`, `whatsapp-leads/app/ponte_nuvem.py` |
| Importar base pela tela | Base copiada do computador por `enviar_para_nuvem.bat` | `enviar_para_nuvem.py` |
| Log em `dados/sistema.log` | Logs da Vercel (Project > Logs) | `api/index.py` |
| Fuso do Windows | Horário de Brasília fixo (UTC-3) | `config.py` (`FUSO_HORARIO`) |

O modo nuvem liga sozinho quando a variável `VERCEL` existe (a Vercel cria) ou com `MODO_NUVEM=1`.

### Plano grátis (Vercel Hobby + Supabase Free)
- **Agendador.** No Hobby a Vercel só aceita cron 1 vez por dia e o deploy **falha** com `* * * * *`
  ([documentação](https://vercel.com/docs/cron-jobs/usage-and-pricing)); por isso o `vercel.json` tem
  `0 11 * * *` (8h de Brasília), só de reserva. Na nuvem, buscas, campanhas, fila de e-mail e respostas **só andam
  quando `/api/cron` é chamado**, então o computador da MS (que já fica ligado por causa do WhatsApp Leads) chama
  `GET https://SEU-SITE/api/cron` a cada minuto pelo **Agendador de Tarefas do Windows** (`dados\chamar_cron.ps1`, que
  também religa o WhatsApp Leads escondido com `iniciar.py --escondido` se ele estiver fechado), com o cabeçalho
  `Authorization: Bearer <CRON_SECRET>`. Computador desligado = sistema parado até o cron diário das 8h.
  Alternativa sem depender do computador: cron-job.org (grátis, a cada minuto, aceita cabeçalho) ou o pg_cron +
  pg_net do próprio Supabase (grátis; chama `/api/cron` com o cabeçalho; precisa ligar as extensões no projeto).
  Enquanto depender do computador, `app/alertas.py` avisa por e-mail quando o agendador volta depois de mais de
  30 minutos parado (`alertas.marcar_rodada`).
- **Fase 0 do white label (13/11/2026): relógio na nuvem.** Com o Pro, troque o `vercel.json` para `* * * * *`. O
  cron da Vercel se apresenta como `vercel-cron/1.0` e manda o `CRON_SECRET` sozinho; `app/relogio.py` guarda a hora
  de cada chamada (configuração `relogio_filas`) e, depois de 3 intervalos seguidos entre 30 s e 2 minutos, marca
  desde quando a nuvem chama a cada minuto (uma chamada repetida segundos depois não conta). **Não desligue a tarefa do Windows**: ela também faz os backups e religa o
  WhatsApp Leads. Ela chama `/api/cron?reserva=1` (mudança em `dados\chamar_cron.ps1`, que fica fora do git), e a
  rodada só roda se a nuvem não chamou nos últimos 3 minutos; cada vez que a reserva precisa rodar é contada.
  Portão da Fase 0: 7 dias seguidos sem a reserva rodar (Configurações > Integrações, quadro dos avisos). Nuvem
  parada por mais de 10 minutos vira aviso por e-mail (`alertas.problemas_agora`, chave `relogio`).
- **Termos da Vercel.** O Hobby é para uso pessoal não comercial, e a Vercel conta como comercial qualquer site
  feito por alguém pago para isso ([fair use](https://vercel.com/docs/limits/fair-use-guidelines)). A MS
  escolheu o Hobby sabendo disso; se a Vercel pausar o projeto, a saída é passar para o Pro.
- **Supabase Free: 500 MB.** A base da Receita (814 mil empresas, com índices) deu uns 300 MB num teste com
  dados de tamanho parecido; com o resto do sistema deve ficar entre 350 e 400 MB. Confira o tamanho real depois
  da cópia (`select pg_size_pretty(pg_database_size('postgres'))`). Projeto parado 7 dias é pausado (com o
  agendador isso não acontece) e o plano grátis **não tem backup automático**: por isso existe o backup diário
  abaixo.
- **Banco de teste (white label, 13/11/2026).** Projeto grátis e separado no Supabase para ensaiar mudanças grandes
  com os dados de verdade: `salvar_banco_teste.bat` guarda o endereço em `dados/supabase_teste.txt` (troca o
  `[YOUR-PASSWORD]` pela senha digitada, testa a entrada e recusa se for o banco da nuvem); `copiar_para_teste.bat`
  restaura nele o backup mais novo (`restaurar_backup.restaurar`), nunca na nuvem. Ver `docs/white-label.md`.
- **Backup diário (criptografado desde 11/2026, auditoria P0.5).** `fazer_backup.py` copia o banco da nuvem (tudo
  menos `base_receita`) para um SQLite temporário, compacta e criptografa (AES-256-GCM, chave derivada com scrypt da
  senha em `dados/senha_backup.txt`, criada no primeiro backup) em `dados/backups/nuvem_AAAA-MM-DD.db.cripto`, abre a
  cópia de novo e confere (`pragma integrity_check` + contagem de leads/usuários) e apaga o temporário: nada fica
  aberto no computador. Cópia fora do PC: `BACKUP_PASTA_FORA` no `.env` ou, sozinho, o Google Drive para computador
  (`<letra>:\Meu Drive\Backups Prospeccao MS`). Guarda 14 dias aqui e lá (`apagar_antigos`, contando as cópias
  abertas antigas). Grava `backup_ultimo` na nuvem; `app/alertas.py` avisa se passar de 84 h. O
  `dados/chamar_cron.ps1` considera feito o dia que tem `.db` ou `.db.cripto`. Restaurar: `restaurar_backup.py` aceita
  os dois tipos, daqui e do Google Drive, e pede a senha se o arquivo não existir (computador novo). Testes:
  `testes/test_backup_criptografado.py`. Roda sozinho 1 vez por dia, a
  partir das 12:00, pelo `dados/chamar_cron.ps1` (escondido; se falhar, tenta de novo depois de 2 h; saída em
  `dados/backups/saida.txt` e `erros.txt`). À mão: `fazer_backup.bat`. Para voltar uma cópia (emergência, APAGA o que
  está na nuvem menos a base da Receita): `restaurar_backup.bat`, que pede para digitar SIM. Desde 14/11/2026 as
  conversas do WhatsApp (`mensagens_whatsapp`) ficam fora do backup: são cópia das do WhatsApp Leads (que tem o próprio
  backup) e eram 3/4 dos ~55 MB de cada backup. A restauração não mexe nelas e, se faltarem, volta o
  `wl_conv_ultimo_id` para a maior que ficou (`restaurar_backup._reabrir_conversas`): o WhatsApp Leads manda de novo.
  Também ficam fora as imagens dos avisos do número oficial (`imagens_oficiais`, ~200 KB cada, 23/11/2026): só servem
  para ver na tela API Oficial, e a tela confere o `wamid` para nunca mostrar a imagem de outra mensagem.
- **Tráfego do Supabase (egress, 5 GB/mês no grátis).** Em 14/11/2026 o mês estava em 7,44 GB. Medido com
  `extensions.pg_stat_statements` (linhas devolvidas por consulta; uma consulta de linha só numa tabela larga gasta
  mais com a descrição das colunas do que com o dado). Cortes feitos: status das mensagens da ponte e dos envios numa
  consulta só (`api._guardar_conversas`, `sdr.aplicar_novidades_whatsapp`; eram ~2,4 milhões de consultas de uma
  linha); lista da tela Conversas sem uma consulta por conversa (`conversas._ultimas_mensagens`); telas Conversas e
  WhatsApp só se atualizam com a aba visível; filas de e-mail e WhatsApp trazem só os ids e carregam as tarefas em lotes
  de 10 com o lead junto (`campanhas._em_lotes`); leitura de e-mails pergunta só pelos remetentes
  (`rotinas._EmailsDeLeads`); backup sem as conversas. Para conferir de novo: a consulta acima ordenada por `rows`.
  **17/11/2026 (consumo alto de novo):** com a tela Conversas aberta, a conversa inteira (até 300 mensagens, ~60 KB
  nas conversas longas, que passam de 5 mil mensagens) ia a cada 5 s e a lista era refeita a cada 15 s passando por
  todas as 169 mil mensagens. Agora cada atualização manda a **marca** do que a tela já tem
  (`conversas._marca`): a conversa confere só as 30 mensagens mais novas (id e status) e o que está saindo; a lista,
  o maior id de `mensagens_whatsapp` (índice principal) e a versão `wl_conversas_versao` (muda ao ler mensagens ou
  trocar um nome, `conversas._mudou`). Nada mudou = resposta `{"igual": true}`; tudo de novo só quando muda, ao
  abrir a conversa e a cada 5 min. A ponte troca a cada 10 s com a tela Conversas aberta (era 5 s; a tela WhatsApp
  continua 5 s), a tela WhatsApp se atualiza de 10 em 10 s (3 s só com QR code ou pedido esperando), as telas anotam
  que estão abertas no máximo a cada 10 s (`whatsapp_leads.marcar_tela`) e o status do computador (`wl_status`) só é
  regravado quando muda ou a cada 50 s (`api._gravar_status`). Teste: `testes/test_economia_banco.py`.
- **Base da Receita na nuvem.** A tela Configurações > Integrações não importa a base na nuvem: uma importação
  inteira não cabe no limite de 500 MB junto com o resto. Ramo ou região novos entram por importação própria e
  filtrada (como os restaurantes da Região Metropolitana do Recife), feita pelo suporte.
- **Conexão com o Supabase.** Use o *Transaction pooler* (porta 6543) na `DATABASE_URL` da Vercel: a conexão
  direta só funciona por IPv6. Esse pooler não aceita *prepared statements*, por isso o `banco.py` e o
  `enviar_para_nuvem.py` abrem as conexões com `prepare_threshold=None`.

### Limites da Vercel considerados
- **Duração**: `maxDuration` de 300 s (`vercel.json`), aceito no Hobby e no Pro
  ([limites](https://vercel.com/docs/functions/limitations)). Cada chamada do agendador trabalha até
  `SEGUNDOS_POR_RODADA` (240 s) e para; o resto continua no minuto seguinte.
- **Disco**: apagado a toda hora, só `/tmp` aceita gravação. Nada importante é gravado em arquivo.
- **Preset "Other"**: a Vercel reconhece o FastAPI no `requirements.txt` e sugere o preset *FastAPI*; com ele a
  pasta `api/` deixa de virar função e o build **falha** (`The pattern "api/index.py" defined in functions doesn't
  match any Serverless Functions`) ([documentação](https://vercel.com/docs/functions/runtimes/python/api-directory)).
  O `"framework": null` do `vercel.json` força o *Other* (`api/index.py` + `rewrites`), seja qual for a escolha no painel.

### Trabalhos em etapas (`app/trabalhos.py`)
Tabela `trabalhos` (tipo, ref_id, status, estado em JSON). Cada tipo registra `etapa(ref_id, usuario_id, estado,
prazo) -> terminou?`. As etapas processam lotes (`em_lotes`) e param no prazo; o `estado` guarda o ponto exato.
A tabela `travas` impede que duas chamadas mexam no mesmo trabalho (e que duas rodadas enviem o mesmo e-mail);
uma trava vence sozinha se a Vercel cortar a chamada. `pegar_trava` devolve o "dono" (a hora em que ela vence) e
`soltar_trava(nome, dono)` só solta a trava de quem a pegou: quem passou do tempo não solta a de quem entrou depois
(revisão de 04/12/2026). Neste computador, o trabalho começa na hora numa linha de
execução e, se o sistema for fechado no meio, continua ao abrir de novo.

### Ponte com o WhatsApp Leads
Vale também no servidor (desde 17/11/2026), onde o WhatsApp Leads roda ao lado do sistema e chama
`http://127.0.0.1:8001/api/ponte/*`: onde abaixo está "o computador", leia "o WhatsApp Leads do servidor".

1. A cada 1 min em horário comercial (dias úteis, 07:30 às 19:00) e a cada 5 min fora dele (`ponte_nuvem.espera_parado`)
   o WhatsApp Leads faz `POST /api/ponte/troca` (cabeçalho `x-token`) com o status do WhatsApp (e `espera`, esse
   intervalo em segundos) e
   recebe as mensagens esperando (`ponte_whatsapp`), que ficam marcadas "retirada" **antes** da resposta: se a
   conexão cair, a mensagem não sai duas vezes. Desde 05/12/2026 (`retirada_em`, a hora da retirada): a mensagem sem
   confirmação 3 horas depois (`ESPERA_DA_CONFIRMACAO`; o pior lote, 50 avisos com arte a ~90 s de Chrome cada, leva
   uns 75 min) volta a "aguardando" e vai de novo na troca seguinte (`_sem_confirmacao`, no começo de cada troca). Não
   sai duas vezes: o WhatsApp Leads guarda o id daqui em cada mensagem da fila (`mensagens.id_ponte`) e devolve a
   confirmação da que já tem (`integracao.envio_repetido`, últimos 7 dias); por isso, retirada há mais de 6 dias vira
   "erro" com aviso (e o envio na ficha, "falhou"). Os pedidos da tela WhatsApp ("retirado") não voltam, porque lá
   seriam feitos de novo: depois das mesmas 3 horas viram "erro" com o aviso e a tela para de esperar. O que foi
   retirado antes desta versão (sem `retirada_em`) fica como está. **Só publique junto com o WhatsApp Leads da mesma
   revisão** (o de antes não reconhece o envio repetido).
2. Coloca cada uma na fila de lá (mesmas pausas, horário, limite diário e lista de quem saiu).
3. `POST /api/ponte/retorno` com o id de cada mensagem lá e as novidades (respostas → IA SDR, status, opt-outs).
   Revisão de 04/12/2026: os confirmados, os pedidos e o status são gravados primeiro, numa transação só deles; a cópia
   das conversas vai à parte (um erro nela não desfaz os confirmados, e ela volta na próxima troca); cada resposta é
   tratada na sua transação (`_aplicar_novidades`, numa linha de execução à parte para a IA não parar as outras telas),
   e o `wl_ultimo_id` anda a cada uma, então a que já entrou não entra de novo quando o computador manda outra vez.
   A resposta que dá erro fica no registro de atividades (`resposta_whatsapp_com_erro`) e não trava as seguintes. A
   trava `ponte_respostas` impede que duas trocas tratem as mesmas respostas ao mesmo tempo (o computador manda de
   novo depois de 60 s sem resposta). Antes era tudo uma transação só: um erro numa resposta desfazia também os
   confirmados e voltava a cada troca. Os bloqueados (quem mandou SAIR) vêm antes das respostas, mas com elas à mão
   (`recebidas_do_lote`): o SAIR da troca diz por qual número QR ele chegou (`sdr.leads_do_sair_no_qr`, conferência de
   05/12/2026).
   Desde 25/12/2026 o retorno perde o caractere nulo (`\x00`) dos textos antes de tudo (`util.sem_nulo`): o PostgreSQL recusa
   o texto com ele, e uma mensagem assim no lote parava a cópia das conversas de todos os números, porque o mesmo lote
   voltava a cada troca. E a mensagem que uma pessoa mandou (`manual`: a tela Conversas e os testes) e voltou com erro, ou
   ficou sem confirmação, vira uma linha "não saiu" na conversa (`api._nao_saiu`: `MensagemWhatsApp` com `status` "erro", o
   motivo e `id_wl` = menos o id da ponte) e um aviso para quem mandou. Se a confirmação ainda chegar, essa linha sai e fica
   a cópia que vem de lá. O histórico do lead também ganha uma linha (`api._na_ficha_do_lead`), com o motivo e a hora da
   linha "enviada pela tela Conversas", que fica e é por onde se acha o lead. Isso vale também para a mensagem que entrou na
   fila de lá e falhou ou foi cancelada depois (o número não tem WhatsApp, por exemplo): a notícia vem na cópia das
   conversas (`api._guardar_conversas`). Testes: `testes/test_defeitos_do_ensaio.py`.

**Tela WhatsApp** (`rotas/whatsapp.py`, menu "WhatsApp"): a mesma tela do WhatsApp Leads (situação, QR code,
modo teste, pausar, desligar, regras de envio). Cada botão vira um pedido na tabela `comandos_whatsapp`; a troca
entrega os pedidos (`comandos`, marcados "retirado") e o retorno devolve o resultado e o status atualizado
(com o QR code em imagem). Enquanto a tela está aberta (`wl_tela_vista_em` < 30 s, anotado no máximo a cada 10 s
por `whatsapp_leads.marcar_tela`), a troca responde `intervalo: 3` e o WhatsApp Leads passa a trocar a cada 5 s (o
mínimo dele); com a tela Conversas aberta (`wl_conversas_vista_em`), `intervalo: 10`; fora disso, no ritmo de cima.
A tela se atualiza de 3 em 3 s só com QR code ou pedido esperando o computador; senão, de 10 em 10 s. Só o
administrador age.

**Vários números** (`app/conexoes.py`, tabela `conexoes_whatsapp`): cada usuário conecta o próprio número (id
`u<id do usuário>`; o da MS é `principal`). O Admin Master adiciona quantos quiser, cada um de uma marca
(`conexoes.adicionar`, 23/12/2026; id `u<id dele>-<código>`, sempre novo: o do número removido continua nas conversas
guardadas e na campanha que o escolheu). `conexoes.dono_do_id` diz de quem é o id; `conexoes.numeros_para_disparar`, a
ordem de uso; e `conexoes.em_uso`, qual dos dele a conversa nova e a conta da Minha fila usam: o que está enviando. A
conversa nova dele abre por um número da marca do lead ou, sem lead, da marca da tela (fora das marcas, da MS), mesmo
desconectado. A bolinha do menu e o botão de enviar (`conexoes.para_o_menu`) contam também os compartilhados com ele e,
dentro de uma marca em que ele tem número, só os de lá. No WhatsApp Leads cada número é um conector (`whatsapp.Conexoes`,
sessão em `dados/sessoes/<id>.db`; o principal continua em `dados/sessao_whatsapp.db`) com fila, pausa e limite
diário próprios; só o principal dispara as automações/Atendente IA de lá (SAIR vale em todos). O status chega em
`status.conexoes`; pedidos e envios levam `conexao`. A IA SDR envia pelo número do responsável pelo lead
(`conexoes.responsavel` → `para_enviar`: o próprio ou um compartilhado com ele — `pode_disparar`, regra de `<responsável>` em
13/11/2026: ser administrador não basta para disparar pelo número de outra pessoa; o número fixado na campanha só vale
se for do responsável ou compartilhado com ele, `da_campanha(db, camp, quem)` — sempre um número de verdade antes de
um em MODO TESTE, `conexoes.em_modo_teste`: o modo teste do WhatsApp Leads só simula; em 11 e 12/11/2026, 14 mensagens
de campanha saíram pelo principal em modo teste com um número de verdade conectado; só com números em modo teste: em
produção (`config.PRODUCAO`) o envio espera e avisa como "ainda não conectou" (17/11/2026: 45 mensagens saíram
simuladas pelo principal depois que o número de um administrador da AR MS caiu), fora de produção sai por ele); sem número, a fila espera e
avisa a pessoa (1 vez por dia). Se o administrador fixou um número na campanha (`Campanha.conexao_id`, passo 4 ou página da
campanha), ele vale para todos os WhatsApps dela (`conexoes.da_campanha`; desconectado = espera, não troca de número, e
`campanhas._avisar_numero_escolhido` avisa cada pessoa que dispara por ele, 1 vez por dia;
em modo teste = a página da campanha avisa em vermelho que as mensagens não chegam). Dono e administrador compartilham (`/whatsapp/compartilhar`: toda a equipe ou
pessoas escolhidas). "Toda a equipe" é a equipe da marca (AR) do número, como no e-mail (revisão de 04/12/2026,
`conexoes.mesma_marca`): as filas rodam sem o filtro da AR e, antes, os WhatsApps de campanha de quem é de outra marca
e não tinha número saíam pelo principal da MS (e as respostas chegavam na MS); agora esperam e a pessoa é avisada para
conectar o próprio número. Sem AR conta como a AR MS (o Admin Master dispara pela MS, como os leads e as campanhas
dele). Pelo nome, só com quem é da marca do número (e o Admin Master): a lista e a rota tiram os outros, que não
veriam as conversas nem enviariam por ele (23/12/2026). O número é sempre da marca da campanha ou do lead (sem os
dois, da tarefa: `conexoes.marca_do_envio`; `do_envio` junta tudo), também o próprio da pessoa e o fixado na campanha:
dentro de outra marca, o Admin Master só envia por um número dela, que ele adicionou ou que compartilharam com ele pelo
nome. O teste de uma campanha segue a mesma regra, e o da Renovação também, no número automático (o escolhido à mão no
teste vale como está; 23/12/2026). Conversas filtram por número acessível.

**Tela Conversas** (`rotas/conversas.py`, menu "Conversas"): a troca manda `desde_conversas` e o retorno traz
`conversas` = todas as mensagens do WhatsApp Leads (qualquer contato, entrada e saída) depois desse id, de 300 em
300 (`integracao.conversas_desde`), mais o status das enviadas nas últimas 6 h. Ficam em `mensagens_whatsapp`
(chave = telefone com DDD, sem 55 e **com o 9 dos celulares**: `util.com_nono_digito`, em `_guardar_conversas` e
em `conversas._chave`). O WhatsApp entrega muitos celulares antigos sem o 9; até nov/2026 a chave ficava sem ele e a
mensagem escrita na tela (com o 9) ia para outra conversa e "sumia". As linhas antigas foram ajustadas por
`banco.migrar_conversas_com_nono` (roda em `criar_tabelas`; a marca `dados:conversas-com-nono` na versão do esquema
faz a nuvem rodar uma vez). A busca por número acha com ou sem o 9. Enquanto há lote cheio (`wl_conv_pendente`) a ponte troca a cada 3 s.
O que se escreve na tela vira `ponte_whatsapp.manual = 1` → `integracao.enviar_manual` → fila "manual" (sai na
hora). Opt-out da Prospecção bloqueia; quando o número é de um lead, entra no histórico dele.
**Qual número abre** (24/11/2026, pedido de `<responsável>`: a resposta de um lead chegou pelo WhatsApp de um administrador da AR MS e a de
outro lead também, mas o "Ver conversa" das Oportunidades abria o número principal, vazio ou só com a 1ª mensagem): a
conversa é de um contato **num número** (`telefone` + `conexao`). `/conversas?telefone=` sem `numero` (ou com um que a
pessoa não vê) abre pelo número da mensagem mais recente com o contato entre os que ela vê
(`conversas._numero_da_conversa`); sem conversa, pelo número padrão (`_numero_padrao`). A API da conversa faz o mesmo
sem `numero`, e a resposta inteira traz `outros_numeros` (`_outros_numeros`: os outros números que a pessoa vê com
conversa com o contato, o mais recente primeiro); a tela mostra o aviso `#c-outros` "Este contato também tem conversa
pelo ..." com o nome que abre a de lá. Em 24/11/2026, 79 contatos tinham conversa em 2 números ou mais.
Teste: `testes/test_conversa_numero_certo.py`.
**Número oficial (API da Meta)** (27/11/2026, pedido de `<responsável>`: "quando eu clico em ver conversa não aparece nada pra
mim"; a cliente tocou em "Quero renovar" no aviso que saiu pelo número oficial, e a conversa estava só em
`mensagens_oficiais`): nas Oportunidades, o "Ver conversa" do lead cujo último WhatsApp saiu pelo número oficial
(`Mensagem.conexao` "oficial:...", `rotas/sdr._conversa_pelo_oficial`, uma consulta para a tela toda) abre
`/oficial?telefone=` para quem tem `oficial.ver`; os outros, `/conversas?telefone=` como antes. A API da conversa traz
`no_oficial` (`conversas._conversou_pelo_oficial`: há mensagens em `mensagens_oficiais` com o telefone e a pessoa tem
`oficial.ver`), e o aviso `#c-outros` ganha o link para a tela API Oficial. Teste: `testes/test_ver_conversa_oficial.py`.

**Apagar para todos** (24/11/2026, pedido de `<responsável>`: "suba a opção de apagar mensagem no whatsapp lead"): nos "Dados da
mensagem" (`_dados_mensagem.html`, `abrirDadosMensagem({..., apagada, apagada_por, apagar})`) o botão aparece quando a
conversa diz `pode_apagar` (permissão `conversas.enviar`, ponte ligada e `conversas._motivo_para_nao_apagar` vazio:
saída, `status` enviada, com `id_wl`, ainda não apagada e `criado_em` há menos de `HORAS_PARA_APAGAR` = 48 h, o prazo
de "cerca de 2 dias" do WhatsApp). `POST /conversas/api/mensagem/{id}/apagar` (CSRF; 404 se o número não está entre os
que a pessoa vê, `_numeros`, como no envio; 409 com o motivo) cria o `comandos_whatsapp` `apagar_mensagem` com
`{"conexao", "id_wl"}` e registra `apagou_mensagem_whatsapp` no registro de atividades; a tela pergunta a
`GET /conversas/api/apagar/{pedido}` (só quem pediu) a cada 2 s por até 1 min: `esperando`, `apagada` ou `erro` (com o
motivo que o WhatsApp Leads devolveu). No WhatsApp Leads, `integracao.apagar_mensagem` confere de novo (mesmo número,
enviada, 48 h pela hora em que saiu; número em modo teste recusa a de verdade, a do modo teste só fica marcada) e pede
ao WhatsApp o "apagar para todos" (`ConectorQR.apagar` → neonize `revoke_message(chat, eu, id)`), grava
`mensagens.apagada_em` e `recibo_em` (o status vai de novo para a nuvem com `apagada_em`). Na volta,
`api.ponte_retorno` chama `conversas.mensagem_apagada` (comando feito → `mensagens_whatsapp.apagada_em` e
`apagada_por_id`); o status (`_guardar_conversas`) também grava `apagada_em` se faltar. A conversa e a lista mostram
"🚫 Você apagou esta mensagem" (a lista sem o "Você:"). **Para nós a mensagem não some** (24/11/2026, pedido de `<responsável>`:
"apague para o cliente mas não para nós", como o sistema de atendimento dela): a bolha mostra o aviso em vermelho
(`.aviso-apagada`) em cima do texto em itálico, com a foto/o áudio/o arquivo e os ✓✓. A recebida que o **contato** apagou
também: o WhatsApp Leads reconhece o aviso do WhatsApp (`whatsapp.mensagem_que_apagou`: protocolMessage REVOKE) e grava
`apagada_em` na mensagem do mesmo número, da mesma conversa e do lado de quem apagou (`whatsapp.apagada_no_whatsapp`;
também a que o celular do número apagou), sem criar mensagem nova; `conversas_desde` manda no status também as recebidas
com `recibo_em` recente, e `_guardar_conversas` grava `apagada_em` e muda a versão das conversas (as listas abertas se
atualizam). Recebida apagada = "🚫 Essa mensagem foi apagada pelo contato" (`conversas.APAGADA_PELO_CONTATO`, na
bolha e na lista).
**Apagar conversa** (25/11/2026, pedido de `<responsável>`: "deletar a conversa com o determinado número"): botão
`#apagar-conversa` no topo da conversa aberta (só com a ponte ligada e a permissão `conversas.apagar`, nova no catálogo:
a equipe toda, padrão `E`; nasceu só para administrador e gestor e, no mesmo dia, `<responsável>` pediu para todos, "não está
aparecendo para as outras marcas", onde quem usa as Conversas é vendedor ou funcionário:
`autorizacao._liberar_apagar_conversa` dá uma vez aos papéis que já existiam, config `permissoes_apagar_conversa_todos`).
`POST /conversas/api/apagar-conversa` `{"telefone", "numero"}` (CSRF; 404 se o
número não está entre os que a pessoa vê, `_numeros`; 409 sem mensagem para apagar) apaga de `mensagens_whatsapp` as da
conversa (telefone + número) que não estão `na_fila` e os `anexos_whatsapp` delas, cria o comando `apagar_conversa`
`{"telefone": "55...", "conexao", "ate_id"}` (o maior `id_wl` apagado), registra `apagou_conversa_whatsapp` (telefone
mascarado), anota no histórico do lead (sem o conteúdo) e muda a versão das conversas (as listas abertas tiram a
conversa). No WhatsApp Leads, `integracao.apagar_conversa` apaga as mensagens do contato (`chave_telefone`, com ou sem o
9) por aquele número até `ate_id`, menos as `na_fila`, e os arquivos que ainda estavam em `dados/anexos`; o lead de lá
fica (SAIR, etiquetas, nome). Mensagem que chega depois tem `id_wl` maior e abre a conversa de novo. `/api/ponte/anexo/
<id_wl>` responde 410 para mensagem que já veio (`id_wl` <= `wl_conv_ultimo_id`) e não está mais aqui, e o WhatsApp
Leads tem o 410 em `RECUSA_DEFINITIVA` (com 409 ele tentaria para sempre e seguraria as fotos seguintes). Não mudam:
`contatos_whatsapp`, o lead e o histórico dele, `mensagens` (Envios) e a conversa do contato por outro número. Teste:
`testes/test_apagar_conversa.py` (e a parte 30 do `whatsapp-leads/testes/teste_ponta_a_ponta.py`).
A tela API Oficial não tem o botão (não foi pedido; antes de fazer, conferir na Meta se a Cloud API apaga mensagem
enviada: em 24/11/2026 a documentação só falava do aviso de mensagem apagada pelo cliente). Teste:
`testes/test_apagar_mensagem.py` (e as partes 26 e 29 do `whatsapp-leads/testes/teste_ponta_a_ponta.py`).

**Fotos e áudios** (24/11/2026, pedido de `<responsável>`: "faça com que whatsapp leads também consiga ler imagens e reproduzir
áudios"): o WhatsApp Leads baixa a foto, a figurinha e o áudio de cada mensagem nova (as que chegam e as que saem pelo
celular do número; `whatsapp.guardar_anexo`, o áudio vira mp3 pelo ffmpeg do servidor) e, depois de a mensagem chegar
à nuvem, manda o arquivo em `POST /api/ponte/anexo/<id_wl>` (senha da ponte, o tipo no content-type: jpeg, png, webp,
gif, mp3, ogg, m4a/mp4, aac; até 15 MB; 409 se a mensagem ainda não chegou, 415/413 recusa de vez). Fica em
`anexos_whatsapp` (AR da mensagem, fora do backup, sai com o prazo da conversa em
`leads_servico.apagar_conversas_antigas`) e a mensagem ganha `mensagens_whatsapp.anexo` = `imagem`/`audio` (entra na
marca da conversa: a tela aberta se redesenha quando o arquivo chega). A conversa traz `anexo` e `anexo_url`
(`/conversas/anexo/<id>`: `conversas.ver` e número que a pessoa vê, como a conversa; aceita `Range`, que o Safari do
iPhone exige para tocar áudio). A tela mostra a foto (clique = inteira numa aba nova) e um `<audio>` com a legenda
embaixo; com um áudio tocando, a conversa não se redesenha até ele parar. As mensagens de antes não têm o arquivo (o
WhatsApp Leads só baixa as novas). Vídeo, documento e visualização única (como no WhatsApp Web): só o rótulo. Teste: `testes/test_anexos_conversas.py` (e a
parte 27 do `whatsapp-leads/testes/teste_ponta_a_ponta.py`).

**Enviar arquivo (📎)** (24/11/2026, pedido de `<responsável>`: "dê também a possibilidade de enviar arquivos"):
`POST /conversas/api/enviar-arquivo` (multipart: `arquivo`, `telefone`, `numero`, `texto` = legenda, `nome`; CSRF no
cabeçalho; `conversas.enviar`, número entre os que a pessoa vê, opt-out e ponte como no envio de texto). O arquivo chega
inteiro antes de o pedido entrar na fila das telas (`conversas._receber_o_arquivo`; `docs/arquitetura.md`, "Conexões com o
banco"). Só as extensões
de `conversas.TIPOS_DE_ARQUIVO` (o tipo vem da extensão, nunca do navegador), até `MAXIMO_ARQUIVO` (15 MB); o nome
perde a pasta do computador (`_nome_do_arquivo`). O arquivo espera em `arquivos_envio` (fora do backup) e a
`ponte_whatsapp` ganha `arquivo_id`; a troca manda `arquivo: {id, hash, tipo, nome}` e o computador baixa em
`GET /api/ponte/arquivo/<id>` (senha da ponte) e confere o sha256. Confirmada a mensagem (`confirmados` com `id_wl`),
`api._arquivo_enviado` passa o arquivo para `anexos_whatsapp` (com o nome) e apaga de `arquivos_envio`; com erro, só
apaga. A cópia da mensagem (`_guardar_conversas`) ganha `anexo` = `imagem`/`audio`/`documento`
(`conversas.tipo_de_anexo`). A conversa mostra o documento com 📄 e o nome (`anexo_nome`); `/conversas/anexo/<id>` abre
PDF, foto e áudio no navegador e faz baixar o resto (`attachment`, nome em `filename*`). Enquanto sai, a bolha mostra
📎 e o nome (`enviando[].arquivo`). Lista: a última mensagem como no WhatsApp (📷 Foto, 🎤 Áudio, 📄 nome). Arquivo que
o WhatsApp Leads não confirmou em 7 dias sai de `arquivos_envio` (`leads_servico.apagar_conversas_antigas`). No WhatsApp
Leads: `ponte_nuvem._baixar_arquivo` (um arquivo por mensagem em `dados/arquivos`), `mensagens.midia_tipo/midia_nome`;
foto sai por `enviar_imagem`, o resto por `enviar_documento` (neonize `send_document`, com nome, tipo e legenda) e o
arquivo sai de lá depois de enviado. Teste: `testes/test_enviar_arquivo.py` (e a parte 28 do
`whatsapp-leads/testes/teste_ponta_a_ponta.py`).

**Número vermelho do menu Conversas** (23/11/2026, pedido de `<responsável>`: "assim como oportunidades tem um contador de
mensagens coloque também em conversas e api oficial"): `conexoes.mensagens_nao_lidas` = recebidas com `lida` falso nos
números que a pessoa vê (`conexoes.acessiveis`, a soma das bolinhas da lista), calculado em `web.tela` com a AR de quem
vê; a lista (`/conversas/api/lista`) devolve `nao_lidas_total` e a tela acerta o número do menu sem recarregar. Lida =
alguém abriu a conversa na tela (`conversas._marcar_lidas`) **ou respondeu como gente**: saída com origem `celular` ou
`manual` (`conexoes.ORIGENS_DE_GENTE`) deixa lidas as recebidas até a hora dela na mesma conversa
(`conexoes.marcar_respondidas`, chamado em `api._guardar_conversas` para as conversas que chegaram no lote). Resposta da
IA (`ia`), da automação e da campanha (`sdr`) não conta. A equipe responde quase tudo pelo celular (4.477 respostas pelo
celular e 73 pela tela até 23/11/2026): sem essa regra, o número só crescia. As antigas foram acertadas uma vez por
`banco.marcar_conversas_respondidas` (em `criar_tabelas`, marca `dados:conversas-respondidas-lidas`). A contagem usa o
índice parcial `ix_mensagens_whatsapp_nao_lidas` (`banco.INDICES_PARCIAIS`, criado também em tabela que já existe por
`criar_indices_parciais`; a marca `indice:<nome>` faz a nuvem criar na publicação). Teste: `testes/test_contador_conversas.py`.
O da API Oficial (`oficial_nao_lidas`) já existia: ver `docs/whatsapp-oficial.md`.

**Avisos como no WhatsApp** (23/11/2026, pedido de `<responsável>`: "replique o funcionamento de notificações do WhatsApp para o
sistema, além de que adicione esse som para quando alguém responder em alguma conversa ou algum disparo de alguma
campanha"): `static/notificacoes.js` (em todas as telas da equipe, `base.html`) pergunta a `GET /novidades`
(`rotas/novidades.py` → `app/novidades.resumo`, porteiro `usuario_logado`, parceiro recebe vazio) a cada 15 s com a aba
à vista e 30 s escondida, mandando até onde já viu (`c` = `mensagens_whatsapp.id`, `o` = `mensagens_oficiais.id`, `n` =
`notificacoes.id`; guardado no `localStorage` com a hora: mais de 10 min sem olhar = recomeça sem avisar o que chegou,
para não abrir o sistema com uma enxurrada de avisos). A resposta traz os contadores do menu
(`novidades.contadores`, o mesmo cálculo do `web.tela`), os maiores ids e as novidades (até 5 de cada tipo, só não
lidas): **conversa** (recebida nos números que a pessoa vê, `conexoes.acessiveis`), **oficial** (recebida no número
oficial da AR, com `oficial.ver`) e **resposta** (aviso do sininho da pessoa com link `/oportunidades...`, criado por
`sdr.notificar` na resposta de campanha; os outros avisos do sininho só mudam o "Avisos (N)"). O navegador atualiza
os números (`#contador-conversas`, `#contador-oficial`, `#contador-oportunidades`, `#link-avisos`), põe "(N)" no
título da aba (Conversas + API Oficial + Oportunidades), toca `static/sons/notificacao.wav` (o som que `<responsável>`
mandou, 0,7 s) uma vez por pergunta e, com a permissão do navegador (`Notification`, botão "Ativar avisos na tela" no
menu que abre no nome da pessoa, no canto de cima) e o sistema fora da frente, mostra até 3 avisos na tela do computador (`tag` por conversa; o clique
abre o `link`, só endereço do próprio sistema). Som ligado/desligado fica no navegador (`ms_novidades_som`). Com
várias abas, a primeira que vê a novidade avisa (as outras comparam com o guardado). Conversa aberta na tela à vista não
avisa (`window.conversaAberta` das telas Conversas e API Oficial); essas telas se atualizam na hora com o evento
`novidades`. Tela Conversas: filtros **Tudo** / **Não lidas** (`/conversas/api/lista?nao_lidas=1`: só as conversas
com recebida não lida, pelo índice das não lidas + `HAVING`). Teste: `testes/test_novidades.py`.

Sem sinal do computador por mais que o intervalo dele + 2 minutos (pelo menos 3 min: de dia, 3 min; à noite, 7 min;
`whatsapp_leads.espera_do_computador` usa a `espera` que ele informa, ou a regra do horário se ele não informar), a
tela mostra "O WhatsApp Leads não está respondendo" e o botão de envio avisa em vez de deixar a mensagem esperando
sem prazo. Até 12/11/2026 eram 3 min fixos e, à noite (sinal de 5 em 5 min), a tela dizia "desligado" entre o 3º e o
5º minuto. Senha: `WHATSAPP_PONTE_TOKEN` daqui = `PROSPECCAO_TOKEN` do WhatsApp Leads (no servidor, em
`/etc/whatsapp-leads/ambiente`; na época da Vercel, o token do `ligar_nuvem.bat`).

## Passo a passo

### 1. Contas (`<responsável>` cria)
1. **GitHub**: repositório **privado** `prospeccao-parceiros`.
2. **Vercel**: conta entrando com o GitHub; plano **Hobby** (grátis).
3. **Banco**: em supabase.com, *New project* no plano **Free**, região **East US (North Virginia)**, a mesma das
   funções da Vercel (`iad1`, padrão do Hobby): banco longe das funções deixa cada tela lenta. Em *Connect* >
   *Transaction pooler*, copie o endereço (porta 6543, com a senha do banco): ele vai na variável `DATABASE_URL`.

### 2. Código no GitHub
Enviar a pasta `prospeccao-parceiros` para o repositório. O `.gitignore` já deixa de fora `dados/`, `.env`
e `.venv/`. O `.vercelignore` deixa de fora também testes, documentação e os `.bat`.

### 3. Variáveis
Dois cliques em **`enviar_para_nuvem.bat`** → informe o endereço do site → abre-se
`dados/variaveis_para_vercel.txt` com tudo pronto: `AMBIENTE`, `URL_PUBLICA`, `SECRET_KEY`,
`CHAVE_CRIPTOGRAFIA` (a mesma daqui, para as chaves Pix dos parceiros continuarem legíveis), `CRON_SECRET`,
`WHATSAPP_PONTE_TOKEN` e as chaves que já estavam no `.env`. Cole em *Settings > Environment Variables*
e **apague o arquivo**.

### 4. Dados
No mesmo `enviar_para_nuvem.bat`, cole o endereço do *Transaction pooler* do Supabase. Ele copia leads, histórico, usuários, campanhas, configurações e a base da Receita
(10 a 20 minutos). Rodar de novo pergunta antes de apagar o que estiver lá (digitar `SIM`).

### 5. Publicar
Na Vercel: *Add New > Project* > importar o repositório > *Deploy* (o *Framework Preset* fica *Other* pelo
`vercel.json`; se o painel mostrar *FastAPI*, troque para *Other*). Teste em `https://<projeto>.vercel.app`:
login com o mesmo e-mail e senha, painel, uma busca pequena.

### 6. Endereço do site
Usamos o endereço gratuito da Vercel (*Settings > Domains* mostra o `.vercel.app`). A variável `URL_PUBLICA`
precisa ser **exatamente** esse endereço (com https), senão o link de descadastro dos e-mails aponta para o lugar
errado: ao mudar, faça *Redeploy*. Domínio próprio (ex.: `parceiros.mscertificados.com.br`) é opcional: *Settings >
Domains* + registro CNAME no DNS, e trocar a `URL_PUBLICA`.
O **DKIM** e o **DMARC** do e-mail continuam precisando do DNS do mscertificados.com.br (ver `configuracao.md`, seção 5).

### 7. WhatsApp
No computador do WhatsApp Leads: dois cliques em **`ligar_nuvem.bat`** (pasta `whatsapp-leads`) → endereço do
site + `WHATSAPP_PONTE_TOKEN` → feche e abra o `iniciar.bat` dele. Em até 1 minuto o rodapé da Prospecção
mostra "WhatsApp conectado". **O computador precisa ficar ligado** com o WhatsApp Leads aberto.

### 8. E-mail
Configurações > E-mail na nuvem (fica guardado criptografado no banco) > *Enviar e-mail de teste*.

## Conferir se está tudo rodando
- Agendador de Tarefas do Windows: a tarefa que chama `/api/cron` roda a cada minuto (última execução com
  resultado 0); na Vercel, *Logs* mostra as chamadas a `/api/cron` com resposta 200.
- *Logs*: mensagens "Fila: N e-mails enviados", "Prospecção ... respostas".
- Uma campanha nova sai de "Na fila" em até 1 minuto.

## Atualizar
Cada envio para o GitHub publica sozinho. Mudanças de tabelas são aplicadas no primeiro acesso (versão do
esquema guardada em `configuracoes.versao_esquema`).

## Economia de processamento na Vercel (27/10/2026)

- `dados/chamar_cron.ps1`: pula se chamou há menos de 50 s (a tarefa tem 2 gatilhos repetindo a cada minuto) e,
  fora do horário comercial (antes das 07:30, depois das 19:00 e fim de semana), chama só a cada 15 min.
- Ponte do WhatsApp Leads (`whatsapp-leads/app/ponte_nuvem.py`): parada, troca a cada 60 s no horário comercial e
  300 s fora dele (5 s com a tela WhatsApp aberta, 10 s com a tela Conversas); a segunda chamada (`/api/ponte/retorno`) só sai quando há novidade
  (ou a cada 10 min).
