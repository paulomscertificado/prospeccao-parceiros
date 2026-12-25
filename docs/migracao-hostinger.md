# Migração para o servidor da Hostinger (opção B): roteiro da noite

Decidido em 17/11/2026 (doc "Plano Hostinger – servidor próprio do sistema",
https://claude.ai/artifact/BV6pabhv1V2thY3Eh8Xyg4): o sistema inteiro (site, banco e WhatsApp Leads) sai da Vercel,
do Supabase e do computador da MS e vai para um Hostinger VPS KVM 2 no Brasil. `<responsável>` pediu a migração na noite de
**17/11/2026, a partir das 22h**: as etapas 0 a 3 do plano numa noite só, com um ponto de decisão antes da virada. A
Vercel e o Supabase ficam intactos, de reserva, por 30 dias (etapa 4).

Tudo que roda está em `servidor/` (testes em `testes/test_servidor_hostinger.py`):

| Arquivo | Onde roda | O que faz |
| --- | --- | --- |
| `instalar_servidor.sh` | servidor (root), 1 vez | Ubuntu atualizado, PostgreSQL 17, Caddy, Google Chrome, firewall (22/80/443), entrada só com chave, fail2ban, atualizações automáticas, swap |
| `instalar_sistema.sh <endereço>` | servidor (root) | Instala/atualiza Prospecção e WhatsApp Leads, serviços, Caddy (cadeado). Não liga o relógio nem o WhatsApp Leads pela 1ª vez |
| `migrar_banco.sh <arquivo>` | servidor (root) | Copia o Supabase inteiro (pg_dump/pg_restore, só lê o Supabase) e confere as linhas tabela por tabela (`conferir_contagens.py`). Recusa se o servidor já for o sistema em uso |
| `modo_ensaio.sh ligar/desligar` | servidor (root) | Bloqueia a saída de e-mail (SMTP/IMAP) enquanto o oficial ainda é a Vercel |
| `redefinir_senha.sh [--conferir]` | servidor (root, com terminal) | Senha nova (provisória) para um usuário do sistema no ar: o `redefinir_senha.py` como o usuário `prospeccao`, com as configurações do site. É o que a opção 1 do `redefinir_senha.bat` roda por `ssh -t` (26/11/2026). `--conferir` só abre o banco |
| `restaurar_backup.sh [--conferir]` | servidor (root, com terminal) | Volta uma cópia de segurança no banco do sistema no ar: para o relógio, o WhatsApp Leads, o site, a cópia automática das 06:10 e as conferências automáticas, roda o `restaurar_backup.py --aqui` como o usuário `prospeccao`, com as configurações do site, e religa o que estava ligado, menos o relógio, que fica desabilitado se o banco começou a ser apagado (cópia inteira ou não: confira a Minha fila antes de religar; 05/12/2026). É o que a opção 1 do `restaurar_backup.bat` roda por `ssh -t` (04/12/2026). `--conferir` só abre o banco e conta as cópias |
| `dados_da_marca.sh exportar\|apagar <apelido>` | servidor (root, com terminal) | LGPD: exporta ou apaga os dados de uma marca (AR) no banco do sistema no ar (`exportar_ar.py`/`apagar_ar.py`, como o usuário `prospeccao`). É o que a opção 2 do `exportar_ar.bat` e do `apagar_ar.bat` roda por `ssh -t` (04/12/2026) |
| `com_configuracoes.py` | servidor (usuário `prospeccao`) | Carrega as configurações do site (`/etc/prospeccao/ambiente`) antes de rodar `restaurar_backup.py`, `exportar_ar.py` ou `apagar_ar.py`: sem elas o programa abriria outro banco |
| `prospeccao*.service/.timer`, `whatsapp-leads-copia.*`, `Caddyfile.modelo` | servidor | Site (uvicorn em 127.0.0.1:8001, `api.index:app`), relógio a cada minuto (`/api/cron`), cópias diárias 06:10 e 06:30 |
| `pc/preparar_migracao.py <endereço>` | computador da MS | Monta as configurações em `dados/migracao/` (tem senhas; só mostra nomes). Servidor novo: `--da-copia <chaves_AAAA-MM-DD.cripto>` monta as mesmas a partir da cópia das chaves, em qualquer computador com as cópias (05/12/2026; "Servidor novo", abaixo) |
| `pc/enviar_codigo.sh <IP> [versão]` | computador com a chave do servidor (Git Bash) | Manda o código sem os dados: a `main` do GitHub e, se a pasta dele estiver ao lado, o WhatsApp Leads. Também é o jeito de publicar depois da virada (02/12/2026: mostra o que entra no ar e guarda a versão anterior) |
| `pc/entrar_no_servidor.py` | computador com a chave do servidor | Entra no servidor por `ssh -t` (`SERVIDOR_IP` do `dados/agendador.txt` e a chave `~/.ssh/ms_servidor`) para o `restaurar_backup.bat`, o `exportar_ar.bat` e o `apagar_ar.bat`, e traz o arquivo exportado (`scp`) |
| `pc/enviar_configuracao.sh <IP>` | computador da MS (Git Bash) | Põe as configurações no servidor e apaga `dados/migracao` daqui (o `supabase_sessao.url` só vem na migração do Supabase) |
| `pc/enviar_whatsapp_dados.sh <IP>` | computador da MS (Git Bash) | Na virada: leva banco, sessões e mídias do WhatsApp Leads (recusa se o daqui estiver ligado) |
| `pc/chamar_cron_servidor.ps1` | computador das cópias (o da MS; desde 02/12/2026, o que publica) | Nova versão do `dados/chamar_cron.ps1` depois da virada: não religa o WhatsApp Leads, baixa as cópias do servidor para o Drive; relógio de reserva só com `CRON_SECRET` (desligado desde 02/12/2026) |
| `pc/baixar_copias.py` | computador das cópias (o da MS; desde 02/12/2026, o que publica) | Baixa as cópias do dia (Prospecção, WhatsApp Leads e licenças do Assinador) e manda para o Google Drive ("Cópias fora do servidor", abaixo) |
| `vercel_redirecionar.json` | Vercel | `vercel.json` de depois da virada: o endereço antigo leva para o novo (links de descadastro dos e-mails já enviados continuam valendo) |

## Configurações (conferido em 17/11/2026)

As 12 configurações da Vercel estão marcadas como **sensíveis**: o `vercel env pull` devolve só "[SENSITIVE]". Por isso
o `preparar_migracao.py` monta tudo com o que está no computador da MS, conferido contra a nuvem no mesmo dia: a chave de
criptografia (`dados/chave_criptografia.txt`) abriu os valores criptografados do banco da nuvem e a chave de sessão
(`dados/chave_sessao.txt`) gerou um link de descadastro que o site aceitou. `CRON_SECRET` e `WHATSAPP_PONTE_TOKEN` vêm do
`dados/agendador.txt`; `IA_MODELO` e `OSM_CONTATO` do `.env`. E-mail (SMTP/IMAP) e a chave da CNPJá estão no próprio banco
(`env_criptografado`), então vão junto com a cópia. A chave da Anthropic do `.env` NÃO foi na virada: a IA não estava
ligada na nuvem. Ela foi ligada em 28/11/2026, já no servidor novo: a `ANTHROPIC_API_KEY` fica no
`/etc/prospeccao/ambiente.base`, vale para o sistema inteiro, também para o SDR Core (o agente do balão), e vai na cópia
das chaves (`chaves_AAAA-MM-DD.cripto`). A chave só do balão (`AGENTE_API_KEY`, desde 23/12/2026) é opcional: é colada
na tela e fica no banco, como a da CNPJá.

O banco do Supabase é PostgreSQL 17.11, 47 tabelas, 140 MB, sem funções, gatilhos, políticas ou tipos de extensões no
schema public: a cópia por `pg_dump`/`pg_restore` é exata (sequências inclusive). O `pg_dump` usa o modo "Session pooler"
(porta 5432 do mesmo endereço; o "Transaction pooler" da porta 6543 não serve para isso).

## O que `<responsável>` faz (antes das 22h; quanto antes, melhor)

1. Contratar na Hostinger o **VPS KVM 2 por 24 meses**: local **Brasil**, sistema **Ubuntu 24.04** sem painel (o da MS veio com o **Ubuntu 26.04**, Python 3.14: funcionou igual). Criar a
   senha de root e guardar só com ela. Colar a chave SSH (está no doc do plano e em
   `whatsapp-leads/docs/servidor-nuvem-passo-a-passo.md`).
2. Mandar o **IP** e o **nome do servidor** (hostname, algo como `srv123456.hstgr.cloud`), que aparecem no painel do VPS.
3. Escolher o endereço: (1) o nome do servidor (recomendado para hoje: grátis, neutro, sem mexer em DNS); (2)
   `sistema.mscertificados.com.br` (precisa de um registro no DNS); (3) um domínio da plataforma.
4. Avisar a equipe: o sistema fica fora do ar das 22h às 23h30. Depois o endereço antigo leva para o novo, e todos entram
   de novo (senha e código).
5. Às 22h, estar com os celulares dos números do WhatsApp à mão (se algum pedir o QR code de novo).

## Ensaio (assim que o IP chegar; não mexe no sistema de hoje)

Na pasta `prospeccao-parceiros` deste computador (o código desta pasta já com a migração na `main`):

```bash
ssh -i ~/.ssh/ms_servidor -o StrictHostKeyChecking=accept-new root@IP "uname -a"                          # entra só com a chave
scp -i ~/.ssh/ms_servidor servidor/instalar_servidor.sh root@IP:/root/ && ssh -i ~/.ssh/ms_servidor root@IP "sed -i 's/\r$//' /root/instalar_servidor.sh && bash /root/instalar_servidor.sh"
.venv/Scripts/python.exe servidor/pc/preparar_migracao.py ENDERECO
bash servidor/pc/enviar_codigo.sh IP
bash servidor/pc/enviar_configuracao.sh IP
ssh -i ~/.ssh/ms_servidor root@IP "bash /opt/prospeccao/servidor/modo_ensaio.sh ligar && bash /opt/prospeccao/servidor/instalar_sistema.sh ENDERECO && bash /opt/prospeccao/servidor/migrar_banco.sh /root/migracao/supabase_sessao.url"
```

Servidor da MS (17/11/2026): **`<nome do servidor na Hostinger>`** (IP `<IP do servidor>`), o endereço escolhido por
`<responsável>`. Os valores de verdade ficam na ficha da pasta pai (`Claude code/CLAUDE.md`), fora do git: este
repositório é público. Desde 18/11/2026 o endereço do sistema é **https://sistema.mscertificados.com.br** (registro A
na Cloudflare, proxy desligado); o nome do servidor e o da Vercel levam para ele
(`instalar_sistema.sh sistema.mscertificados.com.br <nome do servidor na Hostinger>`). Ensaio
feito na mesma noite: 47 tabelas iguais (226.098 linhas), cadeado e arte da Renovação funcionando.

Depois: `https://ENDERECO/login` abre com cadeado; `<responsável>` pode entrar e **só olhar** (Dashboard, Leads, Renovação,
Conversas). Com o modo ensaio o servidor não manda nem lê e-mail, o relógio e o WhatsApp Leads do servidor estão
desligados, mas ações como "Buscar agora" (créditos da CNPJá) ainda gastariam de verdade: não clicar. Teste da arte:

```bash
sudo -u wleads bash -c 'set -a; . /etc/whatsapp-leads/ambiente; set +a; export HOME=/opt/whatsapp-leads/dados; cd /opt/whatsapp-leads && .venv/bin/python -c "from app import arte_aviso; print(len(arte_aviso.gerar({\"modelo\": \"cnpj\", \"tipo\": \"A1\", \"nome\": \"TESTE DA MIGRACAO\", \"doc\": \"\", \"data\": \"2026-12-31\"})), \"bytes de PNG\")"'
```

Se o Chrome reclamar de "sandbox": acrescentar `ARTE_CHROME_EXTRA=--no-sandbox` em `/etc/whatsapp-leads/ambiente`.

## A noite (22:00)

| Hora | Passo | Conferir |
| --- | --- | --- |
| 22:00 | **Congelar o de hoje.** No computador: guardar `dados/chamar_cron.ps1` como `dados/chamar_cron_vercel.ps1`, copiar `servidor/pc/chamar_cron_servidor.ps1` para `dados/chamar_cron.ps1`; em `dados/agendador.txt`: `SITE=https://ENDERECO` e `SERVIDOR_IP=IP`. Parar o WhatsApp Leads daqui (PowerShell abaixo) | Porta 8000 fechada; ele não volta sozinho (a tarefa nova não religa) |
| 22:05 | **Banco:** `ssh root@IP "bash /opt/prospeccao/servidor/migrar_banco.sh /root/migracao/supabase_sessao.url"` | "tabelas iguais" e site respondendo 200 |
| 22:15 | **WhatsApp Leads:** `bash servidor/pc/enviar_whatsapp_dados.sh IP`, depois `ssh root@IP "systemctl enable --now whatsapp-leads"` | `journalctl -u whatsapp-leads -n 50` sem erro; `dados/sistema.log` com a ponte em 200; tela WhatsApp do site novo com os números conectados (senão, QR code) |
| 22:30 | **Relógio e e-mail:** `ssh root@IP "bash /opt/prospeccao/servidor/modo_ensaio.sh desligar && systemctl enable --now prospeccao-relogio.timer"` | `journalctl -u prospeccao-relogio -n 5` sem falha |
| 22:40 | **Portão da virada** (lista abaixo) | Tudo marcado; senão, voltar (plano A) |
| 22:55 | **Endereço antigo leva para o novo:** na `main`, `vercel.json` = `servidor/vercel_redirecionar.json` com o endereço; commit e push | Vercel "Ready"; o endereço antigo responde 307 para o novo |
| 23:05 | **Cópias:** `.venv/Scripts/python.exe servidor/pc/baixar_copias.py` (depois da 1ª cópia do servidor; rodar `systemctl start prospeccao-copia whatsapp-leads-copia` no servidor para ter uma já) | Arquivos de hoje em `dados/backups`, `whatsapp-leads/dados/backups` e no Google Drive |
| 23:10 | `<responsável>` avisa a equipe | |

Parar o WhatsApp Leads deste computador (PowerShell):

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*whatsapp-leads*iniciar.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

Portão da virada (todos):
- [ ] contagens iguais (passo 22:05);
- [ ] `<responsável>` entra no site novo com senha e código;
- [ ] Dashboard, Leads, Renovação e Conversas abrem com os dados de hoje;
- [ ] tela WhatsApp: os números conectados;
- [ ] Renovação, área de teste: um aviso "[TESTE]" chega no WhatsApp e no e-mail de quem testa, com a arte;
- [ ] o relógio roda sem erro há pelo menos 5 minutos.

## Se der errado

- **Plano A, antes do passo 22:55** (a Vercel ainda atende): no servidor `systemctl disable --now prospeccao-relogio.timer
  whatsapp-leads`; no computador, voltar `dados/chamar_cron_vercel.ps1` para `dados/chamar_cron.ps1` e o `SITE` antigo em
  `dados/agendador.txt`. Em 1 minuto a tarefa religa o WhatsApp Leads daqui (os dados daqui foram copiados, não movidos).
  Mensagens trocadas pelo WhatsApp do servidor nesse meio tempo ficam só lá. O Supabase não foi tocado.
- **Plano B, depois do passo 22:55:** `git revert` do commit do `vercel.json` (push) e depois o plano A. Vale só na mesma
  noite: o que for gravado no servidor depois disso não está no Supabase.
- **WhatsApp Leads não funciona no servidor** (biblioteca, sessões): ele pode continuar NESTE computador falando com o
  site novo pela internet. Basta voltar a versão antiga da tarefa (religa o WhatsApp Leads daqui) com
  `prospeccao_nuvem.json` do WhatsApp Leads apontando para `https://ENDERECO`.

## Como foi a virada (17/11/2026)

Feita na mesma noite do ensaio, das 23:28 às 23:45, com o portão completo: cópia final igual (47 tabelas, 226.098
linhas), WhatsApp Leads no servidor (o principal e mais um número em modo teste, um terceiro conectado e um quarto
desconectado de propósito por causa da restrição do WhatsApp), relógio sem falha, e-mail conferido entrando no SMTP e
no IMAP sem enviar nada (o teste da Renovação não rodou: quem assina não tem conta de e-mail, e a MS
estava sem número de verdade conectado), arte desenhada no servidor. Endereço antigo redirecionando (307) desde 23:45.
Ajustes da noite: Caddy não ligava (arquivo de registro criado pelo root; corrigido no `instalar_sistema.sh`), faltava
o ffmpeg (instalado; agora no `instalar_servidor.sh`) e o CRON_SECRET foi trocado no servidor e no `dados/agendador.txt`
porque apareceu na conversa ao listar processos (a linha do curl do relógio mostra o segredo: não listar com `ps`).

## Depois da virada

- **Vigia de fora do servidor** (18/11/2026): `.github/workflows/vigia.yml` confere `https://ENDERECO/api/saude` no
  GitHub; se o sistema não responder em 3 tentativas, o workflow falha e o GitHub manda e-mail para a conta dona do
  repositório. Está marcado para a cada 30 minutos (de madrugada, a cada hora), mas o GitHub roda quando consegue:
  desde 22/11/2026, de 1 a 5 rodadas por dia. Por isso é só uma reserva; o aviso de fora principal é o Apps Script do
  Google, a cada 5 minutos (`docs/manutencao-servidor.md`, que diz também como religar o vigia se o GitHub o desligar
  depois de 60 dias sem mudança no repositório). Ao trocar de endereço, trocar também nos dois.
- O servidor foi reiniciado na noite da virada por uma atualização do sistema (libc6): tudo voltou sozinho em menos
  de 1 minuto. Atualização que pede reinício: `ls /var/run/reboot-required`; reiniciar de madrugada.

- **Publicar** uma versão nova: testes, commit e push na `main` (a Vercel só redireciona). Depois, num computador com
  a chave `~/.ssh/ms_servidor` cadastrada no servidor, na pasta `prospeccao-parceiros` (Git Bash):

  ```bash
  bash servidor/pc/enviar_codigo.sh IP
  ssh -i ~/.ssh/ms_servidor root@IP "bash /opt/prospeccao/servidor/instalar_sistema.sh sistema.mscertificados.com.br <nome do servidor na Hostinger>"
  ```

  O primeiro manda a `main` do GitHub (o que não teve push não vai) e mostra o que entra no ar; o WhatsApp Leads só vai
  se a pasta `whatsapp-leads` estiver ao lado desta (senão o do servidor fica como está). O segundo instala e reinicia:
  sempre com os dois endereços, senão o nome do servidor deixa de levar para o novo (o `IP` e o nome de verdade, e os
  dois comandos prontos, estão na ficha da pasta pai, fora do git). A versão no ar fica marcada em
  `/opt/prospeccao/VERSAO` (commit e hora). Desde 04/12/2026 o `instalar_sistema.sh` recusa endereço com `https://`
  ou `/` antes de mexer em qualquer coisa, só troca o Caddyfile depois de conferir o novo (com erro, o de antes fica)
  e, se o site não voltar, termina com erro e mostra o comando para voltar a versão anterior (item abaixo).
- **Voltar** para a versão anterior: o código que estava no ar fica em `/root/prospeccao-anterior` (só o da última
  publicação). No servidor, como root, nesta ordem: `systemctl stop prospeccao`; `rsync -a --delete --exclude /dados
  --exclude /.venv /root/prospeccao-anterior/ /opt/prospeccao/`; `systemd-run -q --wait --pipe --collect -p
  User=prospeccao -p EnvironmentFile=/etc/prospeccao/ambiente -p WorkingDirectory=/opt/prospeccao
  /opt/prospeccao/.venv/bin/python -c 'from app.banco import preparar_banco_na_nuvem as preparar; preparar()'`; e o mesmo
  `instalar_sistema.sh`. O terceiro prepara o banco com o site parado: as versões de até 24/12/2026 (832912d) preparam com
  os dois processos juntos e podem travar ao ligar. Se o site ficar sem responder depois de ligar, `systemctl restart
  prospeccao` resolve. Ou mandar uma versão mais antiga da `main`: `bash servidor/pc/enviar_codigo.sh IP <commit>`.
- **Cópias de segurança** (no servidor, todo dia): Prospecção às 06:10 (`prospeccao-copia.timer`) e WhatsApp Leads às
  06:30 (`whatsapp-leads-copia.timer`), criptografadas, em `/opt/prospeccao/dados/backups` e
  `/opt/whatsapp-leads/dados/backups`; o computador das cópias baixa as do dia ("Cópias fora do servidor", abaixo).
  A da Prospecção leva junto, desde 05/12/2026, as **chaves do servidor**: `chaves_AAAA-MM-DD.cripto` é o
  `/etc/prospeccao/ambiente.base` (`SECRET_KEY`, `CHAVE_CRIPTOGRAFIA`, `CRON_SECRET`, `WHATSAPP_PONTE_TOKEN`...),
  criptografado com a mesma senha e conferido. Sem ele, um servidor novo voltaria a cópia com as senhas das contas de
  e-mail, os tokens da Meta e da Assertiva, as chaves Pix e o 2 etapas ilegíveis, e os links de descadastro dos
  e-mails já enviados deixariam de valer ("Servidor novo", abaixo). Se as chaves não puderem ser guardadas, o
  `prospeccao-copia` termina com erro (a cópia do banco fica feita) e a conferência diária avisa; o motivo está em
  `journalctl -u prospeccao-copia` (os valores nunca aparecem).
  Cópia na hora (antes de uma mudança arriscada): `ssh -i ~/.ssh/ms_servidor root@IP "systemctl start prospeccao-copia
  whatsapp-leads-copia"`. O `fazer_backup.bat` do computador não faz mais cópia: o computador não tem o banco do
  sistema (até 04/12/2026 ele copiava o Supabase antigo, de reserva, e a cópia baixada do dia podia ficar para trás).
- **Voltar uma cópia** (dados apagados por engano, banco estragado; APAGA o que está no banco hoje): dois cliques no
  `restaurar_backup.bat`, opção 1, num computador com a chave do servidor. Ele entra no servidor por `ssh -t` e roda o
  `servidor/restaurar_backup.sh`: para o relógio, o WhatsApp Leads, o site, a cópia automática das 06:10
  (`prospeccao-copia.timer`) e as conferências automáticas (nada grava no banco no meio, nenhuma cópia do banco pela
  metade toma o lugar das boas, e a das 07:15 não religa nada), lista as cópias do servidor, pede o número e SIM,
  volta a cópia e religa o que estava ligado, mesmo com erro ou Ctrl+C. Menos o relógio (revisão de 05/12/2026):
  se o banco começou a ser apagado, ele fica **desabilitado**, com a cópia inteira ou não (nem a conferência das
  07:15 nem um reinício do servidor o religam).
  - Cópia inteira: o que foi mandado depois da cópia (e-mails e WhatsApps) não está nela, as tarefas voltam como
    pendentes e o relógio religado mandaria de novo para os leads. A tela final diz a hora da cópia. Antes de religar,
    cancelar na Minha fila (ou em Envios, nos próximos) o que já tinha saído depois dessa hora (os WhatsApps aparecem
    nas Conversas, que não vão na cópia; os e-mails, na caixa de enviados) e só então, no servidor:
    `systemctl enable --now prospeccao-relogio.timer`.
  - Parou no meio (erro, Ctrl+C ou a conexão caiu depois de começar a apagar): o banco pode ter ficado pela metade.
    Voltar uma cópia inteira e seguir o item acima.
  - Parou antes de apagar (senha errada, disco cheio ao abrir a cópia, Ctrl+C na pergunta): a tela diz que nada foi
    mudado no banco, e tudo volta como estava, o relógio também.
  - Com a cópia automática das 06:10 sendo feita (leva alguns minutos), o roteiro nem começa e diz que nada foi
    mudado: parar o timer não interrompe a cópia já em andamento. Espere e rode de novo.
  Direto no servidor: `ssh -t -i ~/.ssh/ms_servidor root@IP "bash /opt/prospeccao/servidor/restaurar_backup.sh"`
  (`--conferir` só abre o banco e conta as cópias). Cópia que só existe no computador ou no Drive: mandar antes para
  `/opt/prospeccao/dados/backups` (`scp`, depois `chown prospeccao:prospeccao`). A senha das cópias é a do
  `dados/senha_backup.txt` do servidor. Ainda não ensaiado no banco de verdade: na primeira vez, ensaiar num banco
  PostgreSQL descartável no servidor e conferir as contagens de leads e usuários.
  WhatsApp Leads: com o serviço parado (`systemctl stop whatsapp-leads`), rodar o `restaurar_backup.py` dele como o
  usuário `wleads`, na pasta `/opt/whatsapp-leads` (ele guarda o banco de antes), e religar
  (`systemctl start whatsapp-leads`); depois, conferir na tela WhatsApp se os números continuam conectados.
- **Dados de uma marca (LGPD)**: `exportar_ar.bat` e `apagar_ar.bat`, opção 2, entram no servidor por `ssh -t` e rodam
  `servidor/dados_da_marca.sh exportar|apagar <apelido>` no banco do sistema no ar. O arquivo exportado fica em
  `/opt/prospeccao/dados/exportacoes` e vem para o `dados/exportacoes` do computador; o apagar exige a exportação do
  dia no servidor (feita antes) e pede para digitar o apelido e SIM. Até 04/12/2026 a opção "nuvem" mexia no Supabase
  antigo.
- **Outro computador** para publicar (02/12/2026: o da MS quebrou e a publicação passou a sair de outro): no Git Bash,
  `ssh-keygen -t ed25519 -f ~/.ssh/ms_servidor -N ""`; cadastrar o conteúdo de `~/.ssh/ms_servidor.pub` no painel da
  Hostinger (VPS, Chaves SSH; as chaves já cadastradas continuam valendo) e testar com
  `ssh -i ~/.ssh/ms_servidor root@IP "uname -a"`.
- **Cópias fora do servidor** (desde 02/12/2026 no computador que publica: o da MS quebrou, e as cópias do Google
  Drive tinham parado em 28/11). A tarefa do Windows `SDR MS\Copias do servidor` roda de hora em hora, a partir das
  08:15, o `dados/chamar_cron.ps1` (cópia de `servidor/pc/chamar_cron_servidor.ps1`), que 1 vez por dia chama o
  `servidor/pc/baixar_copias.py`: as 3 cópias mais novas de cada sistema vão para `dados/backups` (as do WhatsApp
  Leads e das licenças em subpastas) e para `Meu Drive\Backup Sistema MS\` (`Prospeccao`, `WhatsApp Leads`,
  `Assinador Licencas`); ficam as 14 mais novas de cada. Desde 05/12/2026 vêm junto as chaves do servidor
  (`chaves_AAAA-MM-DD.cripto`, com as da Prospecção), e só conta como baixada (ou como já no Drive) a cópia com o
  tamanho que tem no servidor. Resultado: linha "copias" em `dados/agendador.log` e
  `dados/backups/baixar_saida.txt`. Depois de dias sem rodar: `.venv\Scripts\python.exe servidor\pc\baixar_copias.py
  --ultimas 14`. As cópias só abrem com a senha do `dados/senha_backup.txt` do servidor: ela precisa estar guardada
  também fora dele.
  Revisão de 05/12/2026: cada cópia é baixada (e copiada para o Drive) com o nome terminado em `.parcial` e só ganha
  o nome final inteira, com o tamanho que tem no servidor (antes, um download cortado ficava com o nome final e ia
  para o Drive como se estivesse inteiro; a que estiver com o tamanho errado é baixada de novo). Rodada sem erro grava
  a marca `/var/lib/ms-manutencao/copias_fora.ok` no servidor: com ela mais velha que 84 horas (3 dias e meio, para
  o fim de semana com o computador desligado não avisar), a conferência diária do servidor avisa por e-mail ([manutencao-servidor.md](manutencao-servidor.md)). Sem o `.venv`, a tarefa registra
  o erro no `dados/agendador.log` (antes pulava sem registrar nada).
  O relógio de reserva ficou desligado (sem `CRON_SECRET` no `dados/agendador.txt`): o servidor já chama o relógio a
  cada minuto (a conferência diária religa o agendamento se ele parar e avisa se estiver desabilitado ou sem rodada
  boa; sem rodada há mais de 30 minutos, o `/api/saude` responde 503 e o vigia do GitHub avisa); e a chamada do
  computador não fica só de reserva, porque o `app/relogio.py` só a dispensa quando quem chamou foi o cron da Vercel
  (faria rodadas a mais).
  Para montar em outro computador: a chave do item acima, o `.venv` (`instalar.bat`), o Google Drive para computador
  aberto com a conta da MS, `dados/agendador.txt` com a linha `SERVIDOR_IP=IP`, o `chamar_cron_servidor.ps1` copiado
  para `dados/chamar_cron.ps1` e a tarefa (PowerShell, na pasta `prospeccao-parceiros`; o `conhost --headless` roda
  sem abrir janela):

  ```powershell
  $ps1 = Join-Path (Get-Location) "dados\chamar_cron.ps1"
  $acao = New-ScheduledTaskAction -Execute "conhost.exe" -Argument "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$ps1`""
  $gatilho = New-ScheduledTaskTrigger -Daily -At 08:15
  $gatilho.Repetition = (New-ScheduledTaskTrigger -Once -At 08:15 -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Hours 15)).Repetition
  $ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -MultipleInstances IgnoreNew
  Register-ScheduledTask -TaskPath "\SDR MS\" -TaskName "Copias do servidor" -Action $acao -Trigger $gatilho -Settings $ajustes
  ```
- **Servidor novo** (o servidor foi perdido: disco, problema na conta da Hostinger, apagado por engano). Precisa de: a
  cópia `nuvem_AAAA-MM-DD.db.cripto` e a `chaves_AAAA-MM-DD.cripto` mais novas (em `dados\backups` ou no Drive,
  `Backup Sistema MS\Prospeccao`), a senha das cópias (guardada fora do servidor) e a chave `~/.ssh/ms_servidor`
  cadastrada no servidor novo, no painel da Hostinger ("Outro computador", acima; se o IP for o mesmo de antes, apagar
  o registro antigo com `ssh-keygen -R IP`). As chaves precisam ser as de antes: com chaves novas, a cópia volta com
  as senhas das contas de e-mail, os tokens da Meta e da Assertiva, as chaves Pix e o 2 etapas ilegíveis, e os links
  de descadastro dos e-mails já enviados deixam de valer. Primeiro, no PowerShell (a senha não aparece na tela), na
  pasta `prospeccao-parceiros`:

  ```powershell
  .venv\Scripts\python.exe servidor\pc\preparar_migracao.py --da-copia dados\backups\chaves_AAAA-MM-DD.cripto
  ```

  Ele grava em `dados\migracao` o `ambiente.base` do servidor de antes, o do WhatsApp Leads (o `PROSPECCAO_TOKEN` é o
  `WHATSAPP_PONTE_TOKEN`) e a senha das cópias (as do servidor novo continuam com ela), e só mostra os nomes. Trocar o
  IP no registro A do endereço (Cloudflare, proxy desligado; o cadeado só sai depois disso), na linha `SERVIDOR_IP` do
  `dados/agendador.txt` e na ficha da pasta pai. Depois, no Git Bash, na mesma pasta (`IP` = o do servidor novo):

  ```bash
  scp -i ~/.ssh/ms_servidor servidor/instalar_servidor.sh root@IP:/root/ && ssh -i ~/.ssh/ms_servidor root@IP "sed -i 's/\r$//' /root/instalar_servidor.sh && bash /root/instalar_servidor.sh"
  bash servidor/pc/enviar_codigo.sh IP
  bash servidor/pc/enviar_configuracao.sh IP
  ssh -i ~/.ssh/ms_servidor root@IP "bash /opt/prospeccao/servidor/instalar_sistema.sh sistema.mscertificados.com.br <nome do servidor na Hostinger>"
  scp -i ~/.ssh/ms_servidor dados/backups/nuvem_AAAA-MM-DD.db.cripto root@IP:/opt/prospeccao/dados/backups/
  ssh -t -i ~/.ssh/ms_servidor root@IP "chown prospeccao:prospeccao /opt/prospeccao/dados/backups/*.cripto && bash /opt/prospeccao/servidor/restaurar_backup.sh"
  ssh -i ~/.ssh/ms_servidor root@IP "bash /opt/prospeccao/servidor/instalar_sistema.sh sistema.mscertificados.com.br <nome do servidor na Hostinger>"
  ```

  O `enviar_configuracao.sh` apaga o `dados/migracao` depois de mandar. O primeiro `instalar_sistema.sh` não liga o
  site (o banco ainda está vazio); o segundo, depois da cópia, liga. Depois: o WhatsApp Leads (a cópia dele vai para
  `/opt/whatsapp-leads/dados/backups`, com `chown wleads:wleads`, e volta como em "Voltar uma cópia"; os números podem
  pedir o QR code de novo) e `systemctl enable --now whatsapp-leads`; com o site conferido,
  `systemctl enable --now prospeccao-relogio.timer`. As cópias deste computador voltam a ser baixadas sozinhas (com o
  IP novo). O Assinador MS tem o próprio roteiro (`assinador-ms`, `docs/licencas/recuperacao.md`). Ainda não ensaiado:
  na primeira vez, ensaiar num servidor de teste.
- Registros: `journalctl -u prospeccao`, `-u prospeccao-relogio`, `-u whatsapp-leads`; acessos em `/var/log/caddy/`.
- **Etapa 4 (30 dias depois, com o OK de `<responsável>`):** pausar o Supabase (guardar antes o último `/root/migracao/*.dump`) e
  manter a Vercel só redirecionando.
