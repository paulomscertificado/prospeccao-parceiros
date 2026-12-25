#!/usr/bin/env bash
# Instala ou atualiza a Prospecção e o WhatsApp Leads no servidor. O código já foi enviado para /opt/prospeccao e
# /opt/whatsapp-leads (servidor/pc/enviar_codigo.sh) e as configurações para /etc (servidor/pc/enviar_configuracao.sh).
# Roda NO SERVIDOR, como root. Pode rodar de novo: é também o jeito de publicar uma versão nova.
# Uso: bash /opt/prospeccao/servidor/instalar_sistema.sh <endereço do sistema> [endereços antigos...]
#   ex.: ... sistema.mscertificados.com.br <nome do servidor na Hostinger>  (os antigos só levam para o novo, com
#   cadeado; os valores de verdade estão na ficha da pasta pai, fora do git)
#
# Cuidado (ver docs/migracao-hostinger.md): este roteiro NÃO liga o relógio (filas e envios automáticos) e NÃO liga o
# WhatsApp Leads pela primeira vez. Os dois só ligam na virada, depois que o computador da MS parou os dele; senão
# o mesmo envio sairia duas vezes e o mesmo número do WhatsApp ficaria ligado em dois lugares.
set -euo pipefail
umask 022   # os serviços leem o que o roteiro cria, seja qual for o umask de quem chama (21/12/2026: ver o passo 5)
DOMINIO=${1:?Informe o endereço do sistema, ex.: sistema.mscertificados.com.br}
shift
ANTIGOS=("$@")   # endereços de antes (18/11/2026: o nome do servidor na Hostinger): levam para o novo, mantendo o caminho
P=/opt/prospeccao
W=/opt/whatsapp-leads
S=$P/servidor
# Confere os endereços antes de mexer em /etc (04/12/2026): um "https://" ou uma "/" quebrava o sed do passo 5
# e deixava o Caddyfile vazio, e o Caddy só caía no reinício seguinte.
for endereco in "$DOMINIO" "${ANTIGOS[@]}"; do
    [ -z "$endereco" ] || [[ "$endereco" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || {
        echo "Endereço inválido: \"$endereco\" (só letras, números, ponto e hífen; sem https:// nem /). Nada foi mudado."
        exit 1
    }
done

[ -s /etc/prospeccao/senha_postgres ] || { echo "Rode antes o instalar_servidor.sh."; exit 1; }
[ -s /etc/prospeccao/ambiente.base ] || { echo "Falta /etc/prospeccao/ambiente.base (servidor/pc/enviar_configuracao.sh)."; exit 1; }
[ -f $P/requirements.txt ] || { echo "Falta o código em $P (servidor/pc/enviar_codigo.sh)."; exit 1; }

echo "== 1/6 Configurações (as da Vercel + banco deste servidor + endereço)"
SENHA=$(cat /etc/prospeccao/senha_postgres)
{
    grep -v -E '^(DATABASE_URL|URL_PUBLICA|PP_PASTA_DADOS|MODO_NUVEM)=' /etc/prospeccao/ambiente.base
    echo "DATABASE_URL=postgresql://prospeccao:${SENHA}@127.0.0.1:5432/prospeccao"
    echo "URL_PUBLICA=https://${DOMINIO}"
    echo "PP_PASTA_DADOS=$P/dados"
    echo "MODO_NUVEM=1"
} > /etc/prospeccao/ambiente.novo
install -m 640 -o root -g prospeccao /etc/prospeccao/ambiente.novo /etc/prospeccao/ambiente
rm -f /etc/prospeccao/ambiente.novo
for chave in SECRET_KEY CHAVE_CRIPTOGRAFIA CRON_SECRET WHATSAPP_PONTE_TOKEN AMBIENTE; do
    grep -q "^${chave}=" /etc/prospeccao/ambiente || { echo "Falta ${chave} nas configurações. Nada foi ligado."; exit 1; }
done

echo "== 2/6 Bibliotecas da Prospecção"
[ -x $P/.venv/bin/python ] || python3 -m venv $P/.venv
$P/.venv/bin/pip install -q --upgrade pip
$P/.venv/bin/pip install -q -r $P/requirements.txt
install -d -m 700 -o prospeccao -g prospeccao $P/dados $P/dados/backups
[ -f $P/dados/senha_backup.txt ] && chown prospeccao:prospeccao $P/dados/senha_backup.txt && chmod 600 $P/dados/senha_backup.txt

echo "== 3/6 Bibliotecas do WhatsApp Leads"
if [ -f $W/requirements.txt ]; then
    [ -x $W/.venv/bin/python ] || python3 -m venv $W/.venv
    $W/.venv/bin/pip install -q --upgrade pip
    $W/.venv/bin/pip install -q -r $W/requirements.txt
    install -d -m 700 -o wleads -g wleads $W/dados
    chown -R wleads:wleads $W/dados
    [ -s /etc/whatsapp-leads/ambiente ] || echo "ATENÇÃO: falta /etc/whatsapp-leads/ambiente (servidor/pc/enviar_configuracao.sh)."
else
    echo "ATENÇÃO: o código do WhatsApp Leads não está em $W (servidor/pc/enviar_codigo.sh)."
fi

echo "== 4/6 Serviços (site, relógio, cópias de segurança, manutenção programada)"
for u in prospeccao.service prospeccao-relogio.service prospeccao-relogio.timer prospeccao-copia.service \
         prospeccao-copia.timer whatsapp-leads-copia.service whatsapp-leads-copia.timer \
         ms-manutencao.service ms-manutencao.timer ms-manutencao-conferir.service ms-manutencao-conferir.timer; do
    install -m 644 $S/$u /etc/systemd/system/$u
done
[ -f $W/servidor/whatsapp-leads.service ] && install -m 644 $W/servidor/whatsapp-leads.service /etc/systemd/system/whatsapp-leads.service
# Manutenção programada do servidor (28/11/2026, pedido de <responsável>; docs/manutencao-servidor.md): todo domingo às 03:00
# cópias, atualizações, limpeza e reinício só se precisar; conferência 3 min depois de ligar e todo dia às 07:15.
sed 's/\r$//' $S/ms_manutencao.py > /usr/local/sbin/ms_manutencao.py.novo
chmod 755 /usr/local/sbin/ms_manutencao.py.novo
mv -f /usr/local/sbin/ms_manutencao.py.novo /usr/local/sbin/ms_manutencao.py
printf '%s\n' '/var/log/ms-manutencao.log {' '    monthly' '    rotate 12' '    compress' '    missingok' \
    '    notifempty' '}' > /etc/logrotate.d/ms-manutencao
install -d -m 755 /var/lib/ms-manutencao
python3 /usr/local/sbin/ms_manutencao.py instalar
systemctl daemon-reload
systemctl enable prospeccao.service prospeccao-copia.timer whatsapp-leads-copia.timer \
    ms-manutencao.timer ms-manutencao-conferir.timer >/dev/null
systemctl start prospeccao-copia.timer whatsapp-leads-copia.timer ms-manutencao.timer ms-manutencao-conferir.timer

echo "== 5/6 Site com cadeado (Caddy) em https://${DOMINIO}${ANTIGOS[*]:+ (e ${ANTIGOS[*]} levando para ele)}"
# O Caddyfile novo é montado e conferido ao lado e só então troca o do ar (04/12/2026: gravado direto no lugar, um
# Caddyfile com erro, até de um /etc/caddy/extras/*.caddy do Assinador, ficava esperando o próximo reinício do Caddy
# para derrubar o site, a validação de assinaturas e as licenças).
sed -e "s/__DOMINIO__/${DOMINIO}/g" -e '/^__REDIRECIONAMENTOS__$/d' $S/Caddyfile.modelo > /etc/caddy/Caddyfile.novo
for antigo in "${ANTIGOS[@]}"; do   # cada endereço antigo leva para o novo, mantendo o caminho
    [ -n "$antigo" ] && [ "$antigo" != "$DOMINIO" ] || continue
    printf '\n%s {\n\tredir https://%s{uri} 307\n}\n' "$antigo" "$DOMINIO" >> /etc/caddy/Caddyfile.novo
done
install -d -o caddy -g caddy /var/log/caddy
# registro criado pelo root (um validate rodado à mão, por exemplo) volta para o Caddy, que não conseguia abrir e não
# ligava (17/11/2026, 1ª instalação)
chown -R caddy:caddy /var/log/caddy
install -d /etc/caddy/extras   # o Caddyfile importa /etc/caddy/extras/*.caddy (assinador-ms/servidor/instalar.sh põe o dele)
CADDY_OK=1
# Confere com o usuário do Caddy, que é quem lê o arquivo no ar. Em 21/12/2026 o roteiro foi chamado com umask 077: o
# root lia o Caddyfile novo, o Caddy não, e o site ficou 35 s fora do ar.
sudo -u caddy caddy validate --config /etc/caddy/Caddyfile.novo --adapter caddyfile >/dev/null || CADDY_OK=0
if [ "$CADDY_OK" = 0 ]; then
    rm -f /etc/caddy/Caddyfile.novo
    echo "ERRO no Caddyfile novo (acima): o Caddy segue com o de antes, sem mudança, e o site não foi reiniciado."
    exit 1
fi
mv -f /etc/caddy/Caddyfile.novo /etc/caddy/Caddyfile
systemctl reload caddy || systemctl restart caddy

echo "== 6/6 Ligando o que já pode ligar"
SITE_OK=1
TABELAS=$(sudo -u postgres psql -d prospeccao -tAc "SELECT count(*) FROM pg_tables WHERE schemaname='public'")
if [ "$TABELAS" -gt 0 ]; then
    systemctl restart prospeccao.service
    for _ in $(seq 1 30); do   # -m: um site parado não prende este roteiro (24/12/2026)
        curl -fsS -m 30 -o /dev/null http://127.0.0.1:8001/login && break
        sleep 2
    done
    curl -fsS -m 30 -o /dev/null -w "Site respondendo: %{http_code}\n" http://127.0.0.1:8001/login || {
        SITE_OK=0
        echo "O site NÃO respondeu: journalctl -u prospeccao -n 50"
    }
else
    echo "Banco ainda vazio: o site só liga depois da cópia do banco (servidor/migrar_banco.sh)."
fi
if systemctl is-enabled --quiet whatsapp-leads.service 2>/dev/null; then
    systemctl restart whatsapp-leads.service
    echo "WhatsApp Leads reiniciado (já estava ligado neste servidor)."
else
    echo "WhatsApp Leads instalado e DESLIGADO: só liga na virada (docs/migracao-hostinger.md)."
fi
if systemctl is-enabled --quiet prospeccao-relogio.timer 2>/dev/null; then
    echo "Relógio ligado (filas e envios automáticos rodando neste servidor)."
else
    echo "Relógio DESLIGADO: só liga na virada (systemctl enable --now prospeccao-relogio.timer)."
fi
if [ "$SITE_OK" = 0 ]; then   # 04/12/2026: terminava com "Pronto." e código 0 mesmo com o site fora
    echo "ERRO: a versão nova foi instalada, mas o site não voltou."
    if [ -d /root/prospeccao-anterior ]; then
        echo "Para voltar a versão anterior (aqui no servidor, como root; o banco é preparado com o site parado):"
        echo "  systemctl stop prospeccao && rsync -a --delete --exclude /dados --exclude /.venv /root/prospeccao-anterior/ $P/ && systemd-run -q --wait --pipe --collect -p User=prospeccao -p EnvironmentFile=/etc/prospeccao/ambiente -p WorkingDirectory=$P $P/.venv/bin/python -c 'from app.banco import preparar_banco_na_nuvem as preparar; preparar()' && bash $S/instalar_sistema.sh ${DOMINIO}${ANTIGOS[*]:+ ${ANTIGOS[*]}}"
    fi
    exit 1
fi
echo "Pronto."
