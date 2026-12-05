#!/usr/bin/env bash
# Volta uma cópia de segurança no banco do sistema no ar (04/12/2026): roda o restaurar_backup.py com o banco e as
# configurações do site (/etc/prospeccao/ambiente), como o usuário do sistema (prospeccao). Antes, para o que grava no
# banco (o relógio, o WhatsApp Leads e o site), a cópia automática das 06:10 (prospeccao-copia.timer: uma cópia do
# banco pela metade tomaria o lugar das boas) e as conferências automáticas do ms_manutencao.py (07:15, depois de
# ligar e aos domingos), que religariam tudo no meio; no fim religa o que estava ligado, aconteça o que acontecer.
# Menos o relógio: se a cópia começou a voltar (o banco começou a ser apagado), inteira ou não, ele fica DESABILITADO
# (revisão de 05/12/2026), e nem a conferência das 07:15 nem um reinício do servidor o religam. Pela metade (erro,
# Ctrl+C ou a conexão caiu), nada sai com o banco quebrado. Inteira, as tarefas voltam como estavam na hora da cópia:
# o que saiu depois dela (e-mails e WhatsApps) volta como pendente e sairia de novo para os leads. Confira a Minha fila,
# cancele o que já tinha saído e só então religue: systemctl enable --now prospeccao-relogio.timer
# Roda NO SERVIDOR, como root. Quem chama: o restaurar_backup.bat do computador (opção 1, por ssh -t) ou, à mão:
#   bash /opt/prospeccao/servidor/restaurar_backup.sh             pergunta qual cópia e pede SIM (precisa de um terminal)
#   bash /opt/prospeccao/servidor/restaurar_backup.sh --conferir  só confere o banco e as cópias; não para nem muda nada
# As cópias ficam em /opt/prospeccao/dados/backups (as 14 mais novas). Passo a passo: docs/migracao-hostinger.md.
set -euo pipefail
P=/opt/prospeccao
MARCA=$P/dados/restaurando.txt   # o restaurar_backup.py cria logo antes de apagar o banco; "inteira" = terminou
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
# A cópia automática das 06:10 já rodando (oneshot: "activating" enquanto roda, que o is-active --quiet não conta como
# ligado): parar o timer não a interrompe, e a cópia gravada no meio da volta (pela metade) tomaria o lugar das boas.
ESTADO_COPIA=$(systemctl is-active prospeccao-copia.service 2>/dev/null || true)
case "$ESTADO_COPIA" in
    active|activating|deactivating|reloading|refreshing)
        echo "A cópia automática do banco está sendo feita agora (começa às 06:10 e leva alguns minutos)."
        echo "Espere ela terminar e rode de novo. Nada foi mudado."
        exit 1;;
esac

# as conferências automáticas (religam serviço parado), a cópia automática (06:10), o relógio (rodadas a cada minuto),
# o WhatsApp Leads (manda as conversas para o site) e o site
PARADOS=()
for unidade in ms-manutencao-conferir.timer ms-manutencao.timer prospeccao-copia.timer prospeccao-relogio.timer \
        whatsapp-leads.service prospeccao.service; do
    if systemctl is-active --quiet "$unidade"; then
        PARADOS+=("$unidade")
    fi
done
religar() {
    local i unidade situacao quando
    local resto=()
    trap '' INT TERM HUP   # outro Ctrl+C não interrompe a volta dos serviços
    set +e                 # nem um aviso que não chega à tela (a conexão caiu)
    if [ -e "$MARCA" ]; then   # a cópia começou a voltar (inteira ou não): o relógio fica desabilitado
        situacao=$(head -n 1 "$MARCA" 2>/dev/null)
        quando=$(sed -n 2p "$MARCA" 2>/dev/null)
        rm -f "$MARCA"
        systemctl disable --quiet prospeccao-relogio.timer
        for unidade in "${PARADOS[@]}"; do
            [ "$unidade" = prospeccao-relogio.timer ] || resto+=("$unidade")
        done
        PARADOS=("${resto[@]}")
        echo
        if [ "$situacao" = inteira ]; then
            echo "O relógio (filas e envios automáticos) ficou DESLIGADO de propósito. A cópia voltou as tarefas como"
            echo "estavam na hora dela (${quando:-veja a data da cópia}): os e-mails e WhatsApps que saíram depois disso"
            echo "voltaram como pendentes e, com o relógio ligado, iriam de novo para os leads."
            echo "Antes de religar, abra a Minha fila (e Envios, nos próximos) e cancele os toques que já tinham saído"
            echo "depois dessa hora (os WhatsApps aparecem nas Conversas; os e-mails, na pasta de enviados do e-mail)."
            echo "Depois, para religar, aqui no servidor: systemctl enable --now prospeccao-relogio.timer"
        else
            echo "O relógio (filas e envios automáticos) ficou DESLIGADO: o banco pode ter ficado pela metade."
            echo "Volte uma cópia inteira e depois: systemctl enable --now prospeccao-relogio.timer"
        fi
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
