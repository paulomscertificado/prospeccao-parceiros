#!/usr/bin/env bash
# Manda para o servidor o código da Prospecção (a main do GitHub) e, se a pasta dele estiver ao lado desta, o do
# WhatsApp Leads, sem os dados. É o jeito de publicar uma versão nova: depois, instalar_sistema.sh no servidor
# (docs/migracao-hostinger.md, "Publicar").
# Uso (Git Bash, na pasta prospeccao-parceiros): bash servidor/pc/enviar_codigo.sh <IP do servidor> [versão]
#   [versão]: um commit que já está na main do GitHub (padrão: o último), para mandar exatamente a versão conferida
#   ou voltar para uma mais antiga.
# Desde 02/12/2026 (o computador da MS quebrou e a publicação passou a sair de outro computador com a chave):
# - vai a main do GitHub, não a pasta: o que não teve push não vai para o servidor;
# - sem a pasta whatsapp-leads ao lado, o WhatsApp Leads do servidor fica como está;
# - mostra o que entra no ar, marca a versão em /opt/prospeccao/VERSAO e guarda o código que estava no ar em
#   /root/<sistema>-anterior (para voltar: docs/migracao-hostinger.md).
set -euo pipefail
IP=${1:?Informe o IP do servidor}
OPCOES=(-i "$HOME/.ssh/ms_servidor" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20)
RAIZ=$(cd "$(dirname "$0")/../.." && pwd)
GIT=(git --no-pager -C "$RAIZ")
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

"${GIT[@]}" fetch -q origin main || { echo "Não consegui ler a main do GitHub. Nada foi enviado."; exit 1; }
VERSAO=$("${GIT[@]}" rev-parse -q --verify "${2:-origin/main}^{commit}") \
    || { echo "Versão desconhecida: ${2:-}. Nada foi enviado."; exit 1; }
"${GIT[@]}" merge-base --is-ancestor "$VERSAO" origin/main \
    || { echo "Essa versão não está na main do GitHub: faça o push antes. Nada foi enviado."; exit 1; }
"${GIT[@]}" merge-base --is-ancestor HEAD origin/main \
    || echo "Atenção: esta pasta tem commits que não estão na main do GitHub. Eles não vão para o servidor."

NO_AR=$(ssh "${OPCOES[@]}" "root@$IP" 'cat /opt/prospeccao/VERSAO 2>/dev/null || true') \
    || { echo "Não entrei no servidor $IP (a chave ~/.ssh/ms_servidor está cadastrada nele?). Nada foi enviado."; exit 1; }
NO_AR=${NO_AR%% *}
[[ $NO_AR =~ ^[0-9a-f]{40}$ ]] || NO_AR=""
echo "Prospecção: vai a versão $("${GIT[@]}" log -1 --date=format:%d/%m/%Y --format='%h de %cd: %s' "$VERSAO")"
if [ -z "$NO_AR" ]; then
    echo "  A versão no ar não está marcada (foi publicada antes de 02/12/2026)."
elif [ "$NO_AR" = "$VERSAO" ]; then
    echo "  É a mesma que já está no ar."
elif "${GIT[@]}" merge-base --is-ancestor "$NO_AR" "$VERSAO" 2>/dev/null; then
    echo "  Entra no ar:"
    "${GIT[@]}" log --format='    %h %s' "$NO_AR..$VERSAO"
elif "${GIT[@]}" merge-base --is-ancestor "$VERSAO" "$NO_AR" 2>/dev/null; then
    echo "  Volta de versão. Sai do ar:"
    "${GIT[@]}" log --format='    %h %s' "$VERSAO..$NO_AR"
else
    echo "  No ar está a ${NO_AR:0:7}, que não está na main do GitHub."
fi

"${GIT[@]}" archive --format=tar -o "$TMP/prospeccao.tar" "$VERSAO"
NOMES=(prospeccao)
if [ -d "$RAIZ/../whatsapp-leads" ]; then
    tar -C "$RAIZ/../whatsapp-leads" --exclude=./.venv --exclude=./dados --exclude=./testes --exclude='__pycache__' \
        --exclude='*.pyc' -cf "$TMP/whatsapp-leads.tar" .
    NOMES+=(whatsapp-leads)
else
    echo "WhatsApp Leads: a pasta dele não está neste computador; o do servidor fica como está."
fi
ARQUIVOS=()
for nome in "${NOMES[@]}"; do ARQUIVOS+=("$TMP/$nome.tar"); done
scp -q "${OPCOES[@]}" "${ARQUIVOS[@]}" "root@$IP:/root/"
ssh "${OPCOES[@]}" "root@$IP" "bash -s -- $VERSAO ${NOMES[*]}" <<'REMOTO'
set -euo pipefail
VERSAO=$1
shift
command -v rsync >/dev/null || { apt-get update -qq && apt-get install -y -qq rsync; }
for nome in "$@"; do
    novo="/root/novo-$nome"
    rm -rf "$novo" && mkdir -p "$novo"
    tar -xf "/root/$nome.tar" -C "$novo"
    [ -n "$(ls -A "$novo")" ] || { echo "O pacote de $nome chegou vazio: nada foi trocado."; exit 1; }
    # arquivos feitos no Windows: sem o \r no fim das linhas (o bash e o systemd do Linux não aceitam)
    find "$novo" -type f \( -name '*.sh' -o -name '*.service' -o -name '*.timer' -o -name 'Caddyfile*' \) \
        -exec sed -i 's/\r$//' {} +
    if [ "$nome" = prospeccao ]; then
        echo "$VERSAO $(TZ=America/Sao_Paulo date '+%d/%m/%Y %H:%M')" > "$novo/VERSAO"
    fi
    mkdir -p "/opt/$nome"
    # o código que estava no ar fica guardado (só o da última publicação), para voltar se precisar
    rsync -a --delete --exclude /dados --exclude /.venv "/opt/$nome/" "/root/$nome-anterior/"
    rsync -a --delete --exclude /dados --exclude /.venv "$novo/" "/opt/$nome/"
    rm -rf "$novo" "/root/$nome.tar"
done
chmod +x /opt/prospeccao/servidor/*.sh /opt/whatsapp-leads/servidor/*.sh 2>/dev/null || true
echo "Código novo no servidor ($*); o anterior ficou em /root/<nome>-anterior. Dados e bibliotecas, como estavam."
echo "Para a versão nova entrar no ar: instalar_sistema.sh (docs/migracao-hostinger.md, \"Publicar\")."
REMOTO
