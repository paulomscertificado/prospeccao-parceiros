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
