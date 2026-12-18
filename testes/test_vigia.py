"""Vigia do GitHub (.github/workflows/vigia.yml), pedido de 18/12/2026 ("Sim, ajuste o vigia").

Desde 13/12/2026 o GitHub roda parte das rodadas do vigia em máquinas da Amazon (AWS) que não conseguem abrir conexão
com o servidor da Hostinger, e o vigia mandava o e-mail de falha com o sistema no ar. Agora, sem nenhuma resposta numa
máquina da Amazon, a rodada termina com um aviso e sem e-mail; resposta com problema (como o 503 do relógio parado) e
qualquer outra máquina continuam falhando.

Roda o passo do vigia no bash, como o GitHub (bash -e), com o curl, o sleep e o python3 de mentira: nada sai deste
computador.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
VIGIA = RAIZ / ".github" / "workflows" / "vigia.yml"
# Endereços de documentação (não existem) no lugar dos da máquina do GitHub e da lista pública da AWS
NA_AWS, NA_AWS_V6, FORA_DA_AWS = "192.0.2.20", "2001:db8::5", "198.51.100.7"
LISTA_DA_AWS = ('{"prefixes": [{"ip_prefix": "192.0.2.0/24", "region": "us-west-2", "service": "EC2"}], '
                '"ipv6_prefixes": [{"ipv6_prefix": "2001:db8::/32", "region": "us-east-1", "service": "EC2"}]}')

# RESPOSTAS: o que o /api/saude dá em cada tentativa (000 = a conexão não abre, como nas máquinas da Amazon).
# IP_DA_MAQUINA: o que o checkip.amazonaws.com responde (vazio = não responde).
DE_MENTIRA = r"""
curl() {
    local endereco="${*: -1}" saida=""
    while [ $# -gt 0 ]; do
        if [ "$1" = -o ]; then saida="$2"; shift; fi
        shift
    done
    echo "curl $endereco" >> "$PASTA_TESTE/chamadas.txt"
    case "$endereco" in
        */api/saude)
            local vez codigo
            vez=$(grep -c 'api/saude' "$PASTA_TESTE/chamadas.txt")
            codigo=$(echo "$RESPOSTAS" | cut -d, -f"$vez")
            case "$codigo" in
                000) echo "curl: (28) Connection timed out after 20002 milliseconds" >&2; printf 000; return 28 ;;
                200) printf '{"ok":true}' > "$saida"; printf 200 ;;
                *) printf '{"ok":false,"erro":"relogio das filas parado desde 09:00"}' > "$saida"; printf '%s' "$codigo" ;;
            esac ;;
        https://checkip.amazonaws.com)
            if [ -z "$IP_DA_MAQUINA" ]; then echo "curl: (6) Could not resolve host" >&2; return 6; fi
            echo "$IP_DA_MAQUINA" ;;
        https://ip-ranges.amazonaws.com/ip-ranges.json)
            printf '%s' "$LISTA_DA_AWS" > "$saida" ;;
        *)
            echo "endereço inesperado: $endereco" >&2; return 99 ;;
    esac
}
sleep() { echo "sleep $*" >> "$PASTA_TESTE/chamadas.txt"; }
python3() { "$PYTHON_TESTE" "$@"; }
"""


def _bash() -> str:
    candidatos = (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash") or "")
    bash = next((b for b in candidatos if b and Path(b).is_file()), "")
    if not bash:
        pytest.skip("sem bash neste computador")
    return bash


def _passo_do_vigia() -> str:
    """O roteiro do passo "O sistema responde?" como o GitHub o roda: o bloco depois de "run: |", sem o recuo."""
    linhas = VIGIA.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")
    inicio = next(i for i, linha in enumerate(linhas) if linha.strip() == "run: |") + 1
    recuo = len(linhas[inicio]) - len(linhas[inicio].lstrip())
    roteiro = []
    for linha in linhas[inicio:]:
        if linha.strip() and len(linha) - len(linha.lstrip()) < recuo:
            break
        roteiro.append(linha[recuo:])
    return "\n".join(roteiro).rstrip() + "\n"


def _rodar(pasta: Path, respostas: str, ip_da_maquina: str = ""):
    roteiro = pasta / "vigia.sh"
    roteiro.write_bytes((DE_MENTIRA + _passo_do_vigia()).encode("utf-8"))
    ambiente = {**os.environ, "PASTA_TESTE": pasta.as_posix(), "RUNNER_TEMP": pasta.as_posix(),
                "RESPOSTAS": respostas, "IP_DA_MAQUINA": ip_da_maquina, "LISTA_DA_AWS": LISTA_DA_AWS,
                "PYTHON_TESTE": Path(sys.executable).as_posix()}
    r = subprocess.run([_bash(), "-e", roteiro.as_posix()], capture_output=True, text=True, encoding="utf-8",
                       env=ambiente, timeout=120)
    chamadas = (pasta / "chamadas.txt").read_text(encoding="utf-8").splitlines()
    return r, chamadas


def _contar(chamadas: list[str], trecho: str) -> int:
    return sum(trecho in chamada for chamada in chamadas)


@pytest.mark.parametrize("respostas, tentativa", [("200", 1), ("000,200", 2), ("503,000,200", 3)])
def test_sistema_no_ar_passa_sem_perguntar_pela_amazon(tmp_path, respostas, tentativa):
    r, chamadas = _rodar(tmp_path, respostas, NA_AWS)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"Sistema no ar (tentativa {tentativa})." in r.stdout
    assert _contar(chamadas, "api/saude") == tentativa and _contar(chamadas, "sleep 60") == tentativa - 1
    assert not _contar(chamadas, "amazonaws") and "::" not in r.stdout


@pytest.mark.parametrize("ip, regiao", [(NA_AWS, "us-west-2"), (NA_AWS_V6, "us-east-1")])
def test_maquina_da_amazon_sem_nenhuma_resposta_termina_com_aviso_e_sem_falhar(tmp_path, ip, regiao):
    """O caso dos e-mails de 13 a 18/12/2026: as 3 tentativas sem conexão numa máquina da Amazon."""
    r, chamadas = _rodar(tmp_path, "000,000,000", ip)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "::warning::Rodada sem conclusão" in r.stdout and f"(AWS {regiao})" in r.stdout
    assert "::error::" not in r.stdout
    # as 3 tentativas, sem a espera depois da última, e só então a pergunta pela Amazon
    assert _contar(chamadas, "api/saude") == 3 and _contar(chamadas, "sleep 60") == 2
    assert chamadas[-2:] == ["curl https://checkip.amazonaws.com", "curl https://ip-ranges.amazonaws.com/ip-ranges.json"]


@pytest.mark.parametrize("ip", [FORA_DA_AWS, ""])  # outra máquina (como as da Microsoft) ou sem como saber
def test_outra_maquina_sem_nenhuma_resposta_falha_e_manda_email(tmp_path, ip):
    r, chamadas = _rodar(tmp_path, "000,000,000", ip)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "::error::O sistema da MS não respondeu" in r.stdout and "::warning::" not in r.stdout
    assert _contar(chamadas, "api/saude") == 3 and _contar(chamadas, "checkip.amazonaws.com") == 1


@pytest.mark.parametrize("respostas", ["503,503,503", "000,503,000"])
def test_resposta_com_problema_falha_ate_na_maquina_da_amazon(tmp_path, respostas):
    """O 503 do relógio das filas parado (ou qualquer resposta sem "ok": true) falha em qualquer máquina e mostra a
    resposta, que diz desde quando o relógio está parado."""
    r, chamadas = _rodar(tmp_path, respostas, NA_AWS)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "::error::O sistema da MS respondeu com problema" in r.stdout
    assert "relogio das filas parado desde 09:00" in r.stdout
    assert _contar(chamadas, "api/saude") == 3 and not _contar(chamadas, "amazonaws")
