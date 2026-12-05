#!/usr/bin/env bash
# Volta uma cópia de segurança no banco do sistema no ar (04/12/2026): roda o restaurar_backup.py com o banco e as
# configurações do site (/etc/prospeccao/ambiente), como o usuário do sistema (prospeccao). Antes, para o que grava no
# banco (o relógio, o WhatsApp Leads e o site); no fim religa o que estava ligado, aconteça o que acontecer. Se a cópia
# começou a voltar e parou no meio, o relógio fica parado (nada sai com o banco pela metade).
# Roda NO SERVIDOR, como root. Quem chama: o restaurar_backup.bat do computador (opção 1, por ssh -t) ou, à mão:
#   bash /opt/prospeccao/servidor/restaurar_backup.sh             pergunta qual cópia e pede SIM (precisa de um terminal)
#   bash /opt/prospeccao/servidor/restaurar_backup.sh --conferir  só confere o banco e as cópias; não para nem muda nada
# As cópias ficam em /opt/prospeccao/dados/backups (as 14 mais novas). Passo a passo: docs/migracao-hostinger.md.
set -euo pipefail
P=/opt/prospeccao
PROGRAMA=("$P/.venv/bin/python" -W ignore "$P/servidor/com_configuracoes.py" /etc/prospeccao/ambiente
          restaurar_backup.py --aqui)
cd "$P"
if [ "${1:-}" = "--conferir" ]; then
    exec runuser -u prospeccao -- env PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 "${PROGRAMA[@]}" --conferir
fi
if [ ! -t 0 ]; then
    echo "O programa faz perguntas: entre no servidor com um terminal (ssh -t). Nada foi mudado."
    exit 1
fi

# o relógio (rodadas a cada minuto), o WhatsApp Leads (manda as conversas para o site) e o site
PARADOS=()
for unidade in prospeccao-relogio.timer whatsapp-leads.service prospeccao.service; do
    if systemctl is-active --quiet "$unidade"; then
        PARADOS+=("$unidade")
    fi
done
religar() {
    local i
    for (( i=${#PARADOS[@]}-1; i>=0; i-- )); do   # na ordem contrária: o site primeiro, o relógio por último
        systemctl start "${PARADOS[$i]}" || echo "ATENÇÃO: ${PARADOS[$i]} não voltou (systemctl status ${PARADOS[$i]})."
    done
    if [ ${#PARADOS[@]} -gt 0 ]; then
        echo "Religados: ${PARADOS[*]}."
    fi
}
trap religar EXIT
trap 'exit 130' INT TERM HUP   # Ctrl+C ou a conexão caiu: sai pelo EXIT, que religa
if [ ${#PARADOS[@]} -gt 0 ]; then
    echo "Parando ${PARADOS[*]} enquanto a cópia volta (nada grava no banco no meio)."
    systemctl stop "${PARADOS[@]}"
fi

CODIGO=0
runuser -u prospeccao -- env PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 "${PROGRAMA[@]}" || CODIGO=$?
if [ "$CODIGO" -eq 3 ]; then   # restaurar_backup.PELA_METADE
    RELIGAR=()
    for unidade in "${PARADOS[@]}"; do
        [ "$unidade" = prospeccao-relogio.timer ] || RELIGAR+=("$unidade")
    done
    PARADOS=("${RELIGAR[@]}")
    echo "O relógio (filas e envios automáticos) ficou PARADO. Volte uma cópia inteira e depois:"
    echo "  systemctl start prospeccao-relogio.timer"
fi
exit "$CODIGO"
