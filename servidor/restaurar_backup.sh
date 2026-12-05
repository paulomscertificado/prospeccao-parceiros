#!/usr/bin/env bash
# Volta uma cópia de segurança no banco do sistema no ar (04/12/2026): roda o restaurar_backup.py com o banco e as
# configurações do site (/etc/prospeccao/ambiente), como o usuário do sistema (prospeccao). Antes, para o que grava no
# banco (o relógio, o WhatsApp Leads e o site) e as conferências automáticas do ms_manutencao.py (07:15, depois de
# ligar e aos domingos), que religariam tudo no meio; no fim religa o que estava ligado, aconteça o que acontecer.
# Se a cópia começou a voltar e não terminou (erro, Ctrl+C ou a conexão caiu), o relógio fica DESABILITADO: nada sai
# com o banco pela metade, e nem a conferência das 07:15 nem um reinício do servidor o religam. Depois de voltar uma
# cópia inteira: systemctl enable --now prospeccao-relogio.timer
# Roda NO SERVIDOR, como root. Quem chama: o restaurar_backup.bat do computador (opção 1, por ssh -t) ou, à mão:
#   bash /opt/prospeccao/servidor/restaurar_backup.sh             pergunta qual cópia e pede SIM (precisa de um terminal)
#   bash /opt/prospeccao/servidor/restaurar_backup.sh --conferir  só confere o banco e as cópias; não para nem muda nada
# As cópias ficam em /opt/prospeccao/dados/backups (as 14 mais novas). Passo a passo: docs/migracao-hostinger.md.
set -euo pipefail
P=/opt/prospeccao
MARCA=$P/dados/restaurando.txt   # o restaurar_backup.py cria antes de apagar o banco e apaga quando terminou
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

# as conferências automáticas (religam serviço parado), o relógio (rodadas a cada minuto), o WhatsApp Leads (manda as
# conversas para o site) e o site
PARADOS=()
for unidade in ms-manutencao-conferir.timer ms-manutencao.timer prospeccao-relogio.timer whatsapp-leads.service \
        prospeccao.service; do
    if systemctl is-active --quiet "$unidade"; then
        PARADOS+=("$unidade")
    fi
done
religar() {
    local i unidade
    local resto=()
    trap '' INT TERM HUP   # outro Ctrl+C não interrompe a volta dos serviços
    set +e                 # nem um aviso que não chega à tela (a conexão caiu)
    if [ -e "$MARCA" ]; then   # a cópia começou a voltar e não terminou: o relógio fica desabilitado
        rm -f "$MARCA"
        systemctl disable --quiet prospeccao-relogio.timer
        for unidade in "${PARADOS[@]}"; do
            [ "$unidade" = prospeccao-relogio.timer ] || resto+=("$unidade")
        done
        PARADOS=("${resto[@]}")
        echo "O relógio (filas e envios automáticos) ficou DESLIGADO: o banco pode ter ficado pela metade."
        echo "Volte uma cópia inteira e depois: systemctl enable --now prospeccao-relogio.timer"
    fi
    for (( i=${#PARADOS[@]}-1; i>=0; i-- )); do   # na ordem contrária: o site primeiro, as conferências por último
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

rm -f "$MARCA"   # sobra de uma vez anterior
CODIGO=0
runuser -u prospeccao -- env PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 PP_MARCA_RESTAURACAO="$MARCA" \
    "${PROGRAMA[@]}" || CODIGO=$?
exit "$CODIGO"
