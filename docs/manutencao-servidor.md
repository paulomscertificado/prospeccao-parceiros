# Manutenção programada do servidor

Pedido de `<responsável>` em 28/11/2026: "crie uma agenda de manutenções programada, dentro do servidor, para sempre estar
fazendo". O servidor da Hostinger (`sistema.mscertificados.com.br`, ver [migracao-hostinger.md](migracao-hostinger.md))
cuida de si mesmo: toda semana se atualiza e se limpa, reinicia só quando precisa e confere todo dia se está tudo no ar.

Código: `servidor/ms_manutencao.py` (só biblioteca padrão do Python; roda com o `python3` do Ubuntu, como root) e os
agendamentos `servidor/ms-manutencao.*` e `servidor/ms-manutencao-conferir.*`. Testes:
`testes/test_manutencao_servidor.py` (com um servidor de mentira: nada roda no Linux de verdade).

## Agenda: tudo o que roda sozinho no servidor

| Quando | O quê | Agendamento |
|---|---|---|
| A cada minuto | Relógio da Prospecção (filas, respostas; os avisos por e-mail a cada 5 min) | `prospeccao-relogio.timer` |
| A cada 5 minutos | Selo da auditoria do Assinador | `assinador-licencas-selo.timer` |
| A cada 6 horas (00:15, 06:15, 12:15, 18:15) | Cópia das licenças do Assinador | `assinador-licencas-copia.timer` |
| Todo dia às 04:40 | Teste de restauração da cópia das licenças | `assinador-licencas-limpeza.timer` |
| Todo dia às 06:10 e 06:30 | Cópias da Prospecção (com as chaves do servidor desde 05/12/2026: sem elas, termina com erro) e do WhatsApp Leads | `prospeccao-copia.timer`, `whatsapp-leads-copia.timer` |
| Todo dia às 05:00 (sorteado até 05:30) | Atualizações de **segurança**: não reinicia o servidor, mas reinicia na hora o banco, o site, o WhatsApp Leads e o Assinador quando muda uma biblioteca deles (`needrestart`) | `apt-daily-upgrade.timer` (unattended-upgrades; horário no `apt-daily-upgrade.timer.d/ms.conf`, do `instalar_servidor.sh`) |
| **Todo dia às 07:15 e 3 minutos depois de o servidor ligar** | **Conferência**: serviços, agendamentos, endereços, cadeado, disco e cópias; serviço parado é reiniciado | `ms-manutencao-conferir.timer` |
| **Todo domingo às 03:00** | **Manutenção semanal**: cópias, todas as atualizações, limpeza, reinício se precisar e conferência | `ms-manutencao.timer` |
| Todo dia depois das 8h (com o computador que publica ligado; até 28/11/2026 era o da MS) | Baixa as cópias do servidor (Prospecção, WhatsApp Leads e licenças) e manda para o Google Drive | Tarefa do Windows `SDR MS\Copias do servidor` → `dados/chamar_cron.ps1` (no computador; `docs/migracao-hostinger.md`, "Cópias fora do servidor") |
| **A cada 5 minutos, no Google (fora do servidor)** | **Aviso de fora**: abre a tela de entrada; fora do ar por cerca de 10 minutos = e-mail | Apps Script "Aviso do servidor MS" (abaixo) |

Domingo às 03:00 não tem campanha saindo (a Renovação só sai de segunda a sexta, das 10h às 18h, e o WhatsApp automático
no horário comercial) e fica longe do teste de restauração (04:40) e das cópias diárias (06:10).

A atualização diária de segurança roda às 05:00 pelo mesmo motivo: no horário do Ubuntu (06:00, sorteado até 07:00)
ela reiniciou o banco e os sistemas às 06:11 de 02/12 e às 06:31 de 04/12/2026, no meio da janela das cópias (06:10,
06:15 e 06:30). Conferir no servidor: `systemctl show apt-daily-upgrade.timer -p TimersCalendar -p DropInPaths`.

## A manutenção semanal, passo a passo (`ms_manutencao.py semanal`)

1. **Cópias de segurança novas** (Prospecção, WhatsApp Leads e licenças), antes de mexer em qualquer coisa.
2. **Atualizações**: `apt-get update` e `apt-get upgrade --with-new-pkgs` (nunca remove pacote; os arquivos de
   configuração do servidor ficam os nossos, `--force-confold`). Atualização que ficou pela metade: `dpkg --configure -a`.
3. **Limpeza**: kernels antigos (só pacotes de kernel com a versão no nome, nunca o kernel em uso; qualquer outro pacote
   sem uso fica e aparece como aviso no registro), `apt-get clean` e os registros do sistema (journal) acima de 1 GB.
4. **Reinício só quando precisa**: o Ubuntu pediu (`/var/run/reboot-required`) ou o `needrestart` mostra kernel novo,
   microcódigo novo ou serviço rodando com biblioteca antiga. Antes de reiniciar, espera até 30 minutos se houver uma
   publicação, migração ou atualização rodando (`instalar_sistema`, `alembic`, `apt-get`, `dpkg`,
   `/usr/bin/unattended-upgrade`...) ou alguém conectado por SSH; se continuar ocupado, o reinício fica para o domingo
   seguinte (fica no registro, não é problema). O reinício leva cerca de 1 minuto: todos os serviços e agendamentos
   voltam sozinhos e os números do WhatsApp reconectam.
5. **Conferência** (abaixo): na hora ou, se reiniciou, 3 minutos depois de ligar (essa conferência fecha o registro da
   semanal).

O agendamento da semanal não tem `Persistent`: se o servidor estiver desligado no domingo às 03:00, a manutenção fica
para o domingo seguinte. Nunca roda fora de hora (por exemplo logo depois de ligar numa terça-feira à tarde).

## A conferência (`ms_manutencao.py conferir --consertar`)

- **Serviços**: site (`prospeccao`), `whatsapp-leads`, banco (`postgresql@17-main`), `caddy`, `assinador-licencas`,
  `assinador-validacao`, `fail2ban` e `ufw`. Parado e habilitado: reinicia uma vez. Desabilitado: foi de propósito, não
  mexe (só anota).
- **Agendamentos** habilitados que pararam: liga de novo. Por isso o `servidor/restaurar_backup.sh` (voltar uma cópia)
  para a conferência enquanto a cópia volta e, se o banco começou a ser apagado (cópia inteira ou não, desde
  05/12/2026), deixa o relógio desabilitado (e não só parado): a conferência diária avisa disso até alguém religá-lo.
- **Unidades com falha** (`systemctl --failed`), menos o relógio, que roda a cada minuto e se resolve sozinho (o
  relógio tem item próprio, abaixo: desabilitado ou sem rodada boa em 10 min).
- **Endereços**: `/login`, `/api/saude` e `/assinador/api/v1/ready` precisam responder 200 (3 tentativas).
- **Cadeado** (certificado) do site: com menos de 14 dias para vencer, algo travou a renovação automática do Caddy.
- **Disco**: 85% ou mais.
- **Cópias de segurança**: Prospecção e WhatsApp Leads com até 30 horas, licenças com até 13 horas.
- **Relógio da Prospecção** (`prospeccao-relogio`, desde 05/12/2026): o agendamento desabilitado é problema e não é
  religado (pode ter sido de propósito, numa intervenção: `systemctl enable --now prospeccao-relogio.timer` liga de
  novo); habilitado e parado, é ligado de novo como os outros; nenhuma rodada boa nos últimos 10 minutos (pelo
  `journalctl -u prospeccao-relogio`) é problema. Sem rodada há mais de 30 minutos, o `/api/saude` responde 503 (a
  conferência anota "responde 503" em vez de "não abre"). Com o relógio parado, os avisos por e-mail do próprio sistema
  também param (eles rodam dentro da rodada): quem avisa é o vigia do GitHub (`.github/workflows/vigia.yml`), que
  falha com o 503.
- **Cópias fora do servidor** (desde 05/12/2026; de 28/11 a 02/12 elas pararam e ninguém soube): o computador que
  baixa as cópias para o Google Drive (`servidor/pc/baixar_copias.py`) grava `/var/lib/ms-manutencao/copias_fora.ok`
  a cada rodada sem erro (o Drive ficou com as mais novas de cada sistema). Marca com mais de 84 horas (3 dias e
  meio, para o fim de semana com o computador desligado não avisar; eram 48 h até 05/12/2026), ou sem marca, é
  problema. O modo `instalar` (em toda publicação) cria a marca que faltar, para a conta começar dali, e não renova a
  que existe. Em Configurações > Integrações, a linha da cópia mostra a última vez que ela foi para o Google Drive.

O motivo fica registrado: `diaria`, `depois_do_reinicio` (da semanal), `ligou` (o servidor ligou fora da manutenção:
queda, painel da Hostinger...), `semanal` ou `avulsa` (rodada à mão).

## Onde ver o que aconteceu

- Resumo: `sudo python3 /usr/local/sbin/ms_manutencao.py situacao` (última semanal, última conferência e as últimas
  semanais).
- Tudo, com a saída do apt: `/var/log/ms-manutencao.log` (logrotate mensal, 12 meses).
- Situação em JSON, lida pelos avisos: `/var/lib/ms-manutencao/ultima.json` (o histórico guarda as 12 últimas semanais).
- Próximas rodadas: `systemctl list-timers 'ms-manutencao*'`.

## Avisos por e-mail (`app/alertas.py`, `_problemas_da_manutencao`)

O sistema lê a situação a cada 5 minutos e avisa a plataforma (Admin Master e a lista de Configurações > Avisos):

| Chave | Quando | Repete |
|---|---|---|
| `manutencao:parada` | a semanal não roda há 8 dias ou a conferência há 50 horas | lembrete a cada 12 h; "resolvido" quando volta |
| `manutencao:presa` | a semanal começou e não terminou em 3 horas (por exemplo: reiniciou e a conferência não rodou) | idem |
| `manutencao:servidor` | a última conferência achou problema que não conseguiu consertar sozinha | idem; "resolvido" na conferência seguinte sem problema |
| `evento:manutencao:AAAA-MM-DD` | um passo da semanal não terminou (cópia, atualização, limpeza) | **um e-mail só**, sem lembrete nem "resolvido"; aparece por 24 h |
| `manutencao:instalacao` | no servidor, o arquivo da situação não existe ou não dá para ler | lembrete a cada 12 h |

Limite: se o servidor inteiro cair, ou o site não voltar, esses avisos não saem, porque quem manda o e-mail é o próprio
sistema. A conferência tenta reiniciar o site antes, e os avisos de sempre (WhatsApp parado, agendador parado) avisam
quando ele volta. Para a queda inteira existe o aviso de fora, no Google (próxima seção), e, de reserva, o vigia do
GitHub (seção seguinte). Com o relógio das filas parado, os avisos de dentro também param (eles rodam dentro da
rodada), mesmo com o site no ar: aí quem avisa é o vigia do GitHub, porque o `/api/saude` responde 503 (o aviso do
Google abre só o `/login`, que continua respondendo).

## Aviso de fora do servidor (Google Apps Script)

Pedido de `<responsável>` em 28/11/2026 ("Sim, quero" para um aviso também quando o servidor inteiro cair). Roda no
Google, fora do servidor, então avisa mesmo com o servidor desligado. É o aviso de fora principal.

- **Onde está**: projeto "Aviso do servidor MS" no Apps Script da conta Google de `<dono do sistema>`
  (`<e-mail do dono do sistema>`), no endereço `<endereço do projeto no Apps Script>`. Os valores de verdade ficam na
  ficha da pasta pai (`Claude code/CLAUDE.md`), fora do git: este repositório é público.
- **Código**: `servidor/aviso_google.gs` é a cópia guardada aqui; a que roda é a do Google. Mudou o arquivo: colar de novo
  no editor do Apps Script e salvar (Ctrl+S). Testes: `testes/test_aviso_google.py` (roda o `.gs` no Node, com um
  Google de mentira; nada sai do computador).
- **Como funciona** (agendamento `conferir`, a cada 5 minutos): abre `https://sistema.mscertificados.com.br/login`, que
  também consulta o banco. Na primeira falha tenta de novo 20 segundos depois. Fora do ar em 2 conferências seguidas
  (cerca de 10 minutos) = e-mail "⚠️ Sistema fora do ar", com o erro, o que fica parado e o que fazer (abrir o site,
  painel da Hostinger > VPS > Iniciar, chamar o Claude); lembrete "⚠️ Continua fora do ar" a cada 3 horas; quando volta,
  "✅ Sistema de volta" com quanto tempo ficou fora. O reinício da manutenção de domingo (cerca de 1 minuto) e as
  publicações não viram aviso. O estado fica nas propriedades do projeto (`estado`).
- **Quem recebe**: `AVISAR = []` = o dono da conta (`<dono do sistema>`). Para mais pessoas, pôr os e-mails em
  `AVISAR` no editor do Google e salvar (aqui, no `servidor/aviso_google.gs`, só com marcadores: o repositório é
  público).
- **Testar**: no editor, escolher a função `testar` e clicar em Executar = e-mail "[TESTE] Aviso do servidor".
- **Desligar**: escolher `desligar` e Executar. **Ligar de novo**: `instalar` (apaga o agendamento antigo, cria um novo
  e manda o e-mail "Aviso do servidor ligado").
- **Onde ver**: no Apps Script, "Execuções" (cada conferência) e "Acionadores" (o agendamento `conferir`); no servidor,
  os pedidos aparecem em `/var/log/caddy/acesso.log` com o programa "Google-Apps-Script".
- **Por que uma tentativa só quando já está fora do ar**: o Google limita o tempo que os agendamentos podem rodar por
  dia (6 horas na conta do Google Workspace), e com o servidor desligado cada tentativa espera até 1 minuto pela
  resposta: 288 conferências por dia x 1 minuto ficam abaixo do limite.
- **Permissões** (dadas por `<responsável>` na conta de `<dono do sistema>` em 28/11/2026; o Google avisa "app não
  verificado" porque o projeto é nosso): acessar serviço externo (abrir o site), enviar e-mail, rodar sem ninguém por
  perto (o agendamento) e ver o e-mail da conta (para quem mandar). Na tela do Google, marcar "Selecionar tudo": as
  caixinhas vêm desmarcadas e, só com "Continuar", o Google não libera nada e o editor volta a pedir a autorização
  (aconteceu na primeira vez).

## Vigia do GitHub (reserva)

`.github/workflows/vigia.yml` abre `https://sistema.mscertificados.com.br/api/saude` e, se o sistema não responder em
3 tentativas, a rodada falha e o GitHub manda e-mail para a conta dona do repositório (menos numa máquina da Amazon
sem nenhuma resposta, logo abaixo). Desde 05/12/2026 o `/api/saude`
também responde 503 quando o relógio das filas não roda há mais de 30 minutos, e o vigia falha com isso: com o relógio
parado, os avisos por e-mail do próprio sistema param junto, e é o vigia quem avisa (o registro da rodada, em
Actions, mostra desde quando o relógio está parado).

- **Quando roda**: está marcado para os minutos 7 e 37 de cada hora das 07:00 às 20:59 e para o minuto 23 de
  madrugada (antes eram os minutos 0, 30 e 15), mas o GitHub roda os agendamentos quando consegue: desde 22/11/2026
  foram de 1 a 5 rodadas por dia, com intervalos de até 17 horas, e não as 38 marcadas. Por isso é só uma reserva; o
  aviso de fora principal é o Apps Script (seção anterior), a cada 5 minutos. Contar as rodadas:
  `gh run list --workflow vigia.yml --limit 100`.
- **Máquinas da Amazon** (desde 13/12/2026): o GitHub roda parte das rodadas na AWS (nos Estados Unidos, us-east-1 e
  us-west-2), e de lá a conexão com o servidor não abre (`curl: (28) Connection timed out`). O servidor nem recebe a
  tentativa: nada no `/var/log/caddy/acesso.log` nem bloqueio do `ufw`, que deixa todos entrarem no 443, e nos mesmos
  minutos ele atende os outros acessos e o Apps Script. De 13 a 18/12/2026, 6 das 7 rodadas na AWS falharam assim, com
  o sistema no ar, e as 10 na Microsoft (Azure) deram certo; antes de 13/12 a AWS também funcionava. Desde 18/12/2026,
  sem nenhuma resposta numa máquina da Amazon (o endereço dela está na lista pública da AWS,
  `https://ip-ranges.amazonaws.com/ip-ranges.json`), a rodada termina com o aviso "Rodada sem conclusão", sem e-mail.
  Qualquer resposta com problema (como o 503) e qualquer outra máquina continuam falhando. Onde a rodada rodou: no
  registro dela, "Set up job" > "Runner Image Provisioner" > "Cloud:". Testes: `testes/test_vigia.py`.
- **Pode se desligar sozinho**: o repositório é público, e o GitHub desliga os agendamentos depois de 60 dias sem
  nenhuma mudança no repositório. De tempos em tempos (e sempre que o GitHub avisar), conferir em Actions >
  "Vigia do sistema" ou com `gh workflow list`: se aparecer desligado (`disabled_inactivity`), clicar em
  "Enable workflow" (ou `gh workflow enable vigia.yml`).

## Comandos úteis (no servidor, como root)

- Ensaio, sem mudar nada (mostra o que a semanal faria agora): `python3 /usr/local/sbin/ms_manutencao.py ensaio`
- Conferir agora, só olhando: `python3 /usr/local/sbin/ms_manutencao.py conferir`
- Conferir e consertar: `systemctl start ms-manutencao-conferir.service`
- Rodar a semanal agora (**pode reiniciar o servidor**): `systemctl start ms-manutencao.service`
- Pausar a semanal: `systemctl disable --now ms-manutencao.timer` (a próxima publicação, `instalar_sistema.sh`, liga de
  novo; depois de 8 dias sem rodar chega o aviso "parada"). Voltar: `systemctl enable --now ms-manutencao.timer`.
- Mudar o dia ou a hora: trocar o `OnCalendar` de `servidor/ms-manutencao.timer` e publicar.

## Instalação

Pelo `servidor/instalar_sistema.sh` (passo 4/6), em toda publicação: copia o `ms_manutencao.py` para
`/usr/local/sbin/` (tirando o `\r` do Windows), instala as 4 unidades e o logrotate, cria `/var/lib/ms-manutencao` e
registra a instalação (`ms_manutencao.py instalar`; até a primeira semanal, os prazos dos avisos contam da instalação).

## Histórico

- 27-28/11/2026: manutenção avulsa pedida por `<responsável>` (kernel 7.0.0-44 e 13 atualizações, reinício às 03:00 de 28/11),
  que deu origem à agenda.
- 28/11/2026: agenda instalada (semanal aos domingos às 03:00 e conferência diária às 07:15).
- 28/11/2026, 19:18: aviso de fora ligado no Google (o primeiro pedido dele chegou ao servidor e recebeu 200).
