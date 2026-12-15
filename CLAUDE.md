# SDR MS (prospeccao-parceiros): ficha do projeto

## O que é
Sistema web da MS Certificação Digital (e de marcas parceiras, em white label) para prospectar escritórios de
contabilidade e torná-los parceiros que indicam clientes, vender certificado digital para empresas recém-abertas
(Empresas novas) e avisar clientes do vencimento do certificado (Renovação). Campanhas por WhatsApp e e-mail, IA SDR,
conversas, oportunidades, vendas, comissões e painel do Admin Master.
Python + FastAPI + SQLAlchemy + Jinja2. PostgreSQL no servidor; SQLite no computador e nos testes. Código, telas e
textos em português. O manual de uso é o `LEIAME.md`: atualize junto com cada mudança de tela ou regra.

## Mapa
- `app/main.py`: o app FastAPI; registra as rotas de `app/rotas/` e, no servidor, prepara o banco antes de cada pedido.
- `app/banco.py`: conexão, `sessao()`, `agora()`, configurações (`ler_config`/`gravar_config`, por marca) e
  `migrar_colunas` (coluna nova nasce sozinha). `app/modelos.py`: todas as tabelas. `app/config.py`: padrões e fuso.
- `app/rotas/`: uma por área: `sdr` (campanhas), `envios`, `fila` (Minha fila), `conversas`, `whatsapp`, `oficial`
  (API oficial), `empresas_novas`, `renovacao`, `leads`, `agenda`, `comercial`, `painel` (dashboard), `admin`
  (configurações), `master` (Admin Master), `permissoes`, `auth`, `api` (`/api/cron`, `/api/saude`), `portal`, `visuais`.
- `app/campanhas.py`: montar e aprovar campanhas, filas automáticas de e-mail e WhatsApp, janela de envio, regras de atraso.
- `app/cadencias.py` (toques e horários; `ativas_da_marca`: as cadências da plataforma e as da marca);
  `app/vagas.py` e `app/vagas_email.py` (vagas por número e por marca).
- `app/textos_prontos.py`: ritmo humanizado do Grupo Certy (3 toques com os textos da equipe, sem IA; nome de quem envia
  e saudação pela hora do envio). Ângulos `humano_*`; a cadência é só da marca (`tenant_id`).
- `app/rotinas.py`: o relógio (rodada a cada minuto e rotina de hora). `app/trabalhos.py`: tarefas longas em etapas.
- `app/sdr.py` (IA SDR e envio de WhatsApp), `app/ia.py` (Anthropic), `app/mensagens.py` (limites e registro de envios).
- `app/empresas_novas.py` (busca na CNPJá), `app/renovacao.py`, `app/feriados.py`, `app/whatsapp_oficial.py` (Meta),
  `app/conexoes.py` (números de WhatsApp), `app/alertas.py` (avisos por e-mail).
- `app/ars.py`, `app/isolamento.py`, `app/marca.py`: white label (marcas = AR). `app/autorizacao.py`: permissões.
- `app/integracoes/`: `email_smtp`, `email_imap`, `whatsapp_leads` (ponte com o WhatsApp Leads), `whatsapp_cloud`, `dns_email`.
- `app/util.py` (números, textos, máscaras); `app/rede.py`: endereços que o servidor abre (site do lead, servidor de
  e-mail do "Outro provedor"): só os da internet, conferidos no DNS (`rede.host_publico`; `event_hooks=rede.SO_INTERNET`
  nos `httpx`, que confere também cada redirecionamento).
- `app/templates/` e `app/static/`: telas Jinja2, CSS e JS.
- `testes/`: pytest (cerca de 110 arquivos); `conftest.py` cria um banco SQLite temporário.
- `servidor/`: instalação e rotinas do servidor (`instalar_servidor.sh`, `instalar_sistema.sh`, unidades systemd,
  `Caddyfile.modelo`, `ms_manutencao.py`, `aviso_google.gs`) e os roteiros que o computador chama por `ssh -t`
  (`redefinir_senha.sh`, `restaurar_backup.sh`, `dados_da_marca.sh`; os dois últimos pelo `com_configuracoes.py`);
  `servidor/pc/`: scripts que rodam no computador, como o `enviar_codigo.sh` da publicação (Git Bash), o
  `baixar_copias.py` das cópias, o `entrar_no_servidor.py` (`ssh -t` e `scp` dos `.bat` acima) e o
  `preparar_migracao.py` (`--da-copia` monta as configurações de um servidor novo pela cópia das chaves).
- `docs/`: `migracao-hostinger.md` (servidor e publicação), `manutencao-servidor.md`, `arquitetura.md`,
  `white-label.md`, `ia-sdr.md`, `renovacao.md`, `whatsapp-oficial.md`, `permissoes.md`.
- Raiz: `.bat`/`.py` de uso no computador (instalar, iniciar, testar, backup, importar...); `api/index.py` e
  `vercel.json` (a Vercel só redireciona o endereço antigo); `.github/workflows/vigia.yml`.

## Fluxos principais
- Campanha: criada (Nova campanha da IA SDR/parceiros, "Buscar agora" das Empresas novas ou Renovação) → `gerando`
  (montagem em etapas) → `aguardando_aprovacao` (toques `rascunho`) → aprovar (`campanhas.aprovar`) → `ativa` (toques
  `pendente`, colocados nas vagas do número) → toque enviado vira `feita`. Com a configuração `aprovacao_obrigatoria`
  em "0", a campanha é aprovada ao ficar pronta. Cadência padrão da IA SDR: 4 toques (D1, D3, D7, D12).
- Relógio: o servidor chama `/api/cron` a cada minuto; `rotinas.rodada` roda as filas (e-mail, WhatsApp, API oficial),
  lê e-mails (5 min), Empresas novas e Renovação (15 min), avisos (5 min) e a rotina de hora (feriados, replanejar
  vagas, limpezas).
- Fila de e-mail: um por vez (3 a 4 min), limites por hora, dia, domínio e campanha. Fila de WhatsApp: um por número a
  cada 8 a 12 min, limites por número (dia, hora, contatos frios) e 20 h entre dois envios do mesmo canal para a mesma
  empresa. WhatsApp com mais de 2 dias de atraso não sai sozinho.
- Números de WhatsApp: cada pessoa tem o seu (ou usa um compartilhado). Quem envia é o app separado WhatsApp Leads
  (mesmo servidor), pela ponte. A Renovação pode sair pela API oficial da Meta.
- Vagas (`app/vagas.py`): ao aprovar, cada WhatsApp entra numa vaga do número (pelo ritmo, no horário de envio da
  marca). De hora em hora, os atrasados de dias anteriores e as horas lotadas vão para a próxima vaga.
- Atrasado x Programado (Envios e Minha fila, `app/rotas/fila.py`): atrasado = passou mais de 30 min da hora marcada
  (`campanhas.TOLERANCIA_ATRASO`) ou foi remarcado pelo sistema (`Tarefa.atrasado_desde`, gravado por
  `campanhas.guardar_atraso`); filtros Atrasados | Hoje | Amanhã | Próximos dias sem repetir.
- Telas: Envios (enviados, próximos, regras), Minha fila, Conversas, Oportunidades, Empresas novas, Renovação,
  Campanhas, Configurações e Painel master (Admin Master: a plataforma e as marcas).
- White label: cada marca (AR, tabela `tenants`) tem configurações próprias (`configuracoes_ar`) e visual
  (`marcas_ar`); o filtro por marca nas consultas é automático (`isolamento.py`).

## Banco de dados (tabelas principais)
- `leads` (empresas e contatos), `campanhas`, `tarefas` (toques das campanhas e agenda: data, hora, canal, status;
  `atrasado_desde` = a hora que o toque perdeu, só para as telas),
  `mensagens` (envios e respostas), `historico` (linha do tempo do lead), `oportunidades` (lead que respondeu).
- `usuarios`, `equipes`, `papeis`, `permissoes_papel`, `excecoes_permissao`, `conexoes_whatsapp`, `contas_email`,
  `contas_whatsapp_oficial`.
- `configuracoes` (plataforma), `configuracoes_ar`, `tenants`, `marcas_ar`, `acessos_master`.
- `mensagens_whatsapp`/`anexos_whatsapp` (cópia das conversas), `ponte_whatsapp` (fila para o WhatsApp Leads) e
  `comandos_whatsapp` (pedidos da tela WhatsApp): `retirada_em` = a hora em que o WhatsApp Leads levou; sem
  confirmação em 3 h, a mensagem volta a "aguardando" e o pedido vira "erro" (`docs/deploy-vercel.md`),
  `trabalhos` e `travas` (tarefas longas e trava entre cópias do sistema).
- `parceiros`, `clientes`, `produtos`, `vendas` (`certificado_anterior_id` = o certificado que a venda de renovação
  renovou), `certificados` (Renovação), `cadencias`/`passos_cadencia`, `logs`
  (auditoria), `notificacoes`, `base_conhecimento` (respostas da IA).

## Servidor e publicação
- Roda num VPS da Hostinger (Ubuntu) desde 18/11/2026: PostgreSQL local, Caddy (HTTPS), serviço `prospeccao`
  (uvicorn), com o WhatsApp Leads e o Assinador MS no mesmo servidor. Endereço e detalhes em `docs/migracao-hostinger.md`.
  O Supabase antigo ficou de reserva.
- Rotinas (systemd, `servidor/*.timer`): relógio a cada minuto; cópias às 06:10 (Prospecção) e 06:30 (WhatsApp
  Leads); manutenção semanal no domingo às 03:00 (cópias, atualizações, limpeza, reinício se precisar); conferência
  diária às 07:15 e 3 min depois de ligar (`docs/manutencao-servidor.md`), que desde 05/12/2026 confere também o
  relógio (desabilitado, ou sem rodada boa em 10 min pelo `journalctl`) e as cópias fora do servidor (marca
  `/var/lib/ms-manutencao/copias_fora.ok` com mais de 84 h, 3 dias e meio, para o fim de semana com o computador
  desligado não avisar). Atualizações de segurança todo dia às 05:00
  (até 05:30), fora da janela das cópias: reiniciam na hora o banco e os sistemas quando muda uma biblioteca deles.
- Avisos: `app/alertas.py` (e-mail aos administradores: filas paradas, cópia que falhou, manutenção, API de licenças do
  Assinador); de fora do servidor, o Apps Script do Google (`servidor/aviso_google.gs`, a cada 5 min, o principal) e,
  de reserva, o `.github/workflows/vigia.yml`, que confere `/api/saude` quando o GitHub consegue rodar (de 1 a 5 vezes
  por dia desde 22/11/2026, não a cada 30 min) e se desliga depois de 60 dias sem mudança no repositório. O
  `/api/saude` responde 503 quando o relógio das filas não roda há mais de 30 min (`relogio.parado_desde`) e o vigia
  falha com isso: os avisos de `app/alertas.py` rodam dentro da rodada e param junto, e o Apps Script só abre o `/login`.
- Voltar uma cópia (`restaurar_backup.bat`, opção 1) e exportar ou apagar os dados de uma marca (`exportar_ar.bat` e
  `apagar_ar.bat`, opção 2) rodam no servidor, por `ssh -t` (`servidor/restaurar_backup.sh`, `servidor/dados_da_marca.sh`). Desde 05/12/2026 o
  `restaurar_backup.sh` para também a cópia automática (`prospeccao-copia.timer`, volta ao estado de antes) e, depois
  que o banco começou a ser apagado, deixa o relógio desabilitado mesmo com a cópia inteira (conferir a Minha fila e
  religar com `systemctl enable --now prospeccao-relogio.timer`); erro antes de apagar o banco: nada mudou. Com a
  cópia das 06:10 em andamento (`prospeccao-copia.service`, oneshot: "activating"), o roteiro nem começa.
  Cópia na hora: `systemctl start prospeccao-copia` no servidor. O `dados/supabase.txt` (Supabase antigo) nunca é o banco
  do sistema: `fazer_backup`, `restaurar_backup`, `importar_lista` e os da LGPD não o usam mais (04/12/2026).
- Cópias fora do servidor: desde 02/12/2026 é o computador que publica (o da MS quebrou) que baixa as cópias de todo
  dia (Prospecção, WhatsApp Leads e licenças do Assinador) para `dados/backups` e para o Google Drive
  (`Meu Drive\Backup Sistema MS`): tarefa do Windows `SDR MS\Copias do servidor`, de hora em hora a partir das 08:15,
  → `dados/chamar_cron.ps1` → `servidor/pc/baixar_copias.py` (`docs/migracao-hostinger.md`, "Cópias fora do
  servidor"). O relógio de reserva do computador ficou desligado (sem `CRON_SECRET` em `dados/agendador.txt`).
  O `baixar_copias.py` baixa com o nome terminado em `.parcial` e só conta a cópia com o tamanho que ela tem no
  servidor; rodada sem erro grava a marca `copias_fora.ok` no servidor por `ssh` (a conferência diária avisa com mais
  de 84 h); sem o `.venv`, a tarefa registra o erro no `dados/agendador.log`. Desde 05/12/2026 a cópia da Prospecção
  leva junto as chaves do servidor: `chaves_AAAA-MM-DD.cripto`, cópia do `/etc/prospeccao/ambiente.base` (com
  `SECRET_KEY` e `CHAVE_CRIPTOGRAFIA`), com a mesma senha das cópias, gravada por `fazer_backup.guardar_chaves`; sem
  elas, o `prospeccao-copia` termina com erro. O `baixar_copias.py` traz esse arquivo com as cópias da Prospecção.
  Servidor novo: `servidor/pc/preparar_migracao.py --da-copia` (`docs/migracao-hostinger.md`, "Servidor novo").
- Publicar: testes → commit → push na `main` → num computador com a chave SSH do servidor (`~/.ssh/ms_servidor`):
  `bash servidor/pc/enviar_codigo.sh <IP>` e depois, no servidor, `instalar_sistema.sh sistema.mscertificados.com.br
  <nome do servidor na Hostinger>` (os dois endereços; os valores de verdade e os comandos prontos estão na ficha da
  pasta pai, fora do git; passo a passo em `docs/migracao-hostinger.md`, "Publicar"). Se o site não voltar, o
  `instalar_sistema.sh` termina com erro e mostra o comando para voltar a versão anterior. O push NÃO
  publica sozinho. `enviar_codigo.sh` manda a `main` do GitHub (o que não teve push não vai), mostra o que entra no ar,
  marca a versão em `/opt/prospeccao/VERSAO` e guarda a anterior em `/root/prospeccao-anterior`; o WhatsApp Leads só
  vai se a pasta `whatsapp-leads` estiver ao lado.
- A devolução das mensagens "retirada" sem confirmação (05/12/2026) precisa do WhatsApp Leads que não põe o mesmo
  envio duas vezes na fila (a antiga branch `revisao-0412/whatsapp-leads`): os dois já estão na `main` de cada
  repositório e no servidor (em 15/12/2026, a pasta `whatsapp-leads` ao lado era igual ao que roda).
- Coluna nova: `banco.migrar_colunas` cria no PostgreSQL no primeiro acesso depois da publicação (o mais seguro é
  nullable e sem default). Coluna de texto que cresceu no código (`String(n)` maior) cresce no PostgreSQL também
  (só aumenta; o tamanho entra em `_versao_do_esquema`).

## Comandos
- Testes (PowerShell): `$env:PYTHONIOENCODING="utf-8"; .venv\Scripts\python.exe -m pytest -q -p no:cacheprovider testes`
  (cerca de 10 min) ou `testar.bat`. Para um arquivo, troque `testes` pelo caminho dele.
- Preparar (uma vez): `instalar.bat` cria o `.venv` e instala `requirements-dev.txt` (o sistema e o pytest).
- Rodar local: `iniciar.bat` → http://localhost:8001 (cria `dados/` com banco e chaves locais).

## Cuidados
- Repositório público: nada de senhas, chaves, IPs, e-mails ou dados de clientes. `dados/` e `.env` ficam fora do git.
  Nos documentos, use marcadores (`<responsável>`, `<dono do sistema>`, `<IP do servidor>`, `<nome do servidor na
  Hostinger>`) e deixe os valores na ficha da pasta pai, fora do git. E-mail só de exemplo (`exemplo.com.br`):
  `testes/test_revisao_sdr_d1.py` recusa os outros fora de `testes/`.
- Não importe o app fora do pytest (ex.: `python -c "import app..."`) na pasta do projeto: ele cria `dados/` com banco e
  chaves novos.
- Hora de Brasília (`config.py` fixa UTC-3): `date.today()` e `banco.agora()` são a hora local. Nos testes, o "agora" é
  trocado por módulo (monkeypatch em `fila.agora`, `vagas.agora`...); não há freezegun.
- Testes usam SQLite e a produção PostgreSQL: SQL específico de um banco pode quebrar no outro.
- O banco dos testes é um só para a rodada inteira e guarda os envios dos outros testes: teste que depende dos limites
  de envio ajusta esses limites dentro dele, como o `testes/test_sdr.py` já faz.
- Rota `async def` que fala com a rede (sites, APIs, SMTP, IMAP) trava o site inteiro enquanto espera: use
  `await run_in_threadpool(...)` ou uma rota `def` comum (exemplos: "Enviar agora" da Minha fila, as ações da
  campanha em `rotas/sdr.py` e o webhook da Meta em `rotas/api.py`).
- As filas e as vagas leem `Tarefa.data`/`hora`; `vagas.replanejar` regrava data e hora dos atrasados de hora em hora.
- O planejador de vagas conta pelo ritmo (6 por hora no horário de envio), não pelos limites por dia do número (total e
  contatos frios) nem pelo da campanha, que a fila respeita: o que passa disso sobra para o dia seguinte.
- No servidor, não liste processos com `ps`: a linha do relógio mostra um segredo.
- Assinador MS: projeto separado, com repositório privado próprio (`assinador-ms`), no mesmo servidor (API de
  licenças e validação online em `/assinaturas`). O SDR MS só confere se ele está no ar e baixa as cópias das licenças;
  o Caddy deste projeto importa a configuração que o instalador do Assinador põe.
- Commits em português: título "Área: resumo", depois o pedido com a data e a lista do que mudou.

Mantenha esta ficha atualizada quando mudar arquivos, rotas, tabelas, rotinas ou a publicação.
