#!/usr/bin/env bash
# Dados de uma marca (AR) no sistema no ar, para a LGPD (04/12/2026): exporta (exportar_ar.py) ou apaga (apagar_ar.py)
# a marca no banco do servidor, com as configurações do site (/etc/prospeccao/ambiente), como o usuário do sistema
# (prospeccao). O arquivo exportado fica em /opt/prospeccao/dados/exportacoes (o apagar_ar.py exige o de hoje).
# Roda NO SERVIDOR, como root, com terminal. Quem chama: o exportar_ar.bat e o apagar_ar.bat do computador (opção 2,
# por ssh -t; o exportar_ar.py traz o arquivo para o computador depois) ou, à mão:
#   bash /opt/prospeccao/servidor/dados_da_marca.sh exportar <apelido da marca>
#   bash /opt/prospeccao/servidor/dados_da_marca.sh apagar <apelido da marca>
set -euo pipefail
P=/opt/prospeccao
ACAO=${1:-}
APELIDO=${2:-}
if [ "$ACAO" != exportar ] && [ "$ACAO" != apagar ]; then
    echo "Uso: dados_da_marca.sh exportar|apagar <apelido da marca>. Nada foi mudado."
    exit 1
fi
if ! [[ "$APELIDO" =~ ^[a-z0-9][a-z0-9-]*$ ]]; then
    echo "Apelido de marca inválido: só letras minúsculas, números e hífen (ex.: grupo-certy). Nada foi mudado."
    exit 1
fi
if [ ! -t 0 ]; then
    echo "O programa faz perguntas: entre no servidor com um terminal (ssh -t). Nada foi mudado."
    exit 1
fi
cd "$P"
exec runuser -u prospeccao -- env PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 \
    "$P/.venv/bin/python" -W ignore "$P/servidor/com_configuracoes.py" /etc/prospeccao/ambiente "${ACAO}_ar.py" \
    "$APELIDO" --nuvem --aqui
