#!/usr/bin/env python3
"""Manutenção programada do servidor (pedido de <responsável> em 28/11/2026: "crie uma agenda de manutenções programada,
dentro do servidor, para sempre estar fazendo").

Agenda (temporizadores do systemd, instalados pelo servidor/instalar_sistema.sh):

- ms-manutencao.timer, todo domingo às 03:00 (modo "semanal"):
    1. cópias de segurança novas (Prospecção, WhatsApp Leads e licenças do Assinador);
    2. todas as atualizações do Ubuntu (as de segurança o unattended-upgrades já instala todo dia às 05:00, sorteado
       até 05:30: sem reiniciar o servidor, mas reinicia na hora o banco, o site, o WhatsApp Leads e o Assinador quando
       muda uma biblioteca deles);
    3. limpeza: kernels antigos (só eles), pacotes baixados e registros do sistema acima de 1 GB;
    4. reinício SÓ quando precisa (sistema operacional novo ou serviço usando biblioteca antiga). Se alguém estiver
       publicando ou conectado no servidor, espera até 30 minutos; depois disso o reinício fica para o domingo seguinte;
    5. conferência (abaixo): na hora, ou 3 minutos depois de o servidor ligar de novo.
- ms-manutencao-conferir.timer, 3 minutos depois de o servidor ligar e todo dia às 07:15 (modo "conferir"): serviços,
  agendamentos, endereços do site, cadeado (certificado), disco e cópias de segurança. Serviço parado é reiniciado uma
  vez (--consertar); serviço desligado de propósito (desabilitado) fica como está. Desde 05/12/2026 também: o relógio
  da Prospecção desabilitado ou sem nenhuma rodada boa nos últimos 10 minutos, e as cópias que não vão para fora do
  servidor há mais de 84 h (a marca copias_fora.ok, que o computador grava ao baixá-las: servidor/pc/baixar_copias.py;
  o modo "instalar" cria a marca que faltar, para a conta começar dali).

O que aconteceu fica em /var/log/ms-manutencao.log; a situação da última manutenção e da última conferência fica em
/var/lib/ms-manutencao/ultima.json, que os avisos da Prospecção leem (app/alertas.py: e-mail para o Admin Master quando
algo deu errado ou a agenda parou).

Uso, como root:  python3 /usr/local/sbin/ms_manutencao.py situacao | ensaio | conferir [--consertar] | semanal | instalar
"ensaio" mostra o que a semanal faria agora, sem atualizar, limpar nem reiniciar. Doc: docs/manutencao-servidor.md.
Só biblioteca padrão do Python: roda com o python3 do Ubuntu, fora das .venv dos sistemas.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from urllib import error as urlerror
from urllib import request
from urllib.parse import urlparse

PASTA = Path(os.environ.get("MS_MANUTENCAO_PASTA", "/var/lib/ms-manutencao"))
SITUACAO = PASTA / "ultima.json"          # lida pelos avisos da Prospecção (config.MANUTENCAO_SITUACAO)
ENSAIO = PASTA / "ensaio.json"
MARCA_REINICIO = PASTA / "depois_do_reinicio"  # a semanal reiniciou: a conferência do boot termina o registro dela
REGISTRO = Path(os.environ.get("MS_MANUTENCAO_REGISTRO", "/var/log/ms-manutencao.log"))
TRAVA = Path("/run/ms-manutencao.lock")
AMBIENTE_PROSPECCAO = Path("/etc/prospeccao/ambiente")
DOMINIO_PADRAO = "sistema.mscertificados.com.br"
VERSAO = 1

COPIAS = [("prospeccao-copia", "da Prospecção"), ("whatsapp-leads-copia", "do WhatsApp Leads"),
          ("assinador-licencas-copia", "das licenças do Assinador")]
SERVICOS = {"prospeccao": "do sistema (site)", "whatsapp-leads": "do WhatsApp Leads",
            "postgresql@17-main": "do banco de dados", "caddy": "que atende o endereço do site (Caddy)",
            "assinador-licencas": "de licenças do Assinador", "assinador-validacao": "de validação do Assinador",
            "fail2ban": "de proteção contra invasões (fail2ban)", "ufw": "do firewall (ufw)"}
AGENDAMENTOS = ["prospeccao-relogio.timer", "prospeccao-copia.timer", "whatsapp-leads-copia.timer",
                "assinador-licencas-copia.timer", "assinador-licencas-selo.timer", "assinador-licencas-limpeza.timer",
                "ms-manutencao.timer", "ms-manutencao-conferir.timer", "apt-daily.timer", "apt-daily-upgrade.timer"]
# Roda a cada minuto: a falha de uma rodada (no minuto em que o site reinicia) some sozinha na seguinte.
FALHAS_QUE_SOMEM = {"prospeccao-relogio.service", "ms-manutencao-conferir.service"}
# O relógio da Prospecção (filas, respostas e os avisos por e-mail). Desabilitado é problema: a conferência não o religa
# (pode ter sido de propósito numa intervenção). Falhando é problema quando nenhuma rodada terminou bem nos últimos 10
# minutos (a do minuto em que o site reinicia não conta). Com ele parado, os avisos por e-mail também param: quem avisa
# é o vigia do GitHub, pelo /api/saude (503 com o relógio sem rodar há mais de 30 minutos).
RELOGIO_TIMER, RELOGIO_SERVICO = "prospeccao-relogio.timer", "prospeccao-relogio.service"
RELOGIO_FALHANDO_MIN = 10
# Marca que o computador que baixa as cópias para o Google Drive grava aqui pelo ssh (servidor/pc/baixar_copias.py)
# quando o Drive fica com as mais novas de cada sistema. Mais velha que 84 h = as cópias fora do servidor pararam (de
# 28/11 a 02/12/2026 elas pararam e ninguém soube). 84 h = 3 dias e meio: o computador costuma ficar desligado de
# sexta à tarde a segunda de manhã, e com 48 h vinha um aviso falso todo fim de semana.
NOME_COPIAS_FORA = "copias_fora.ok"
COPIAS_FORA_HORAS = 84
# (pasta, arquivos, horas sem cópia nova que viram problema, nome)
PASTAS_DAS_COPIAS = [("/opt/prospeccao/dados/backups", "nuvem_*.db.cripto", 30, "da Prospecção"),
                     ("/opt/whatsapp-leads/dados/backups", "whatsapp_*.db.cripto", 30, "do WhatsApp Leads"),
                     ("/var/backups/assinador-licencas", "licencas_*.cripto", 13, "das licenças do Assinador")]
ENDERECOS = [("/login", "prospeccao"), ("/api/saude", "prospeccao"), ("/assinador/api/v1/ready", "assinador-licencas")]
DISCO_CHEIO = 85          # % do disco usado
CADEADO_DIAS = 14         # o Caddy renova o certificado sozinho ~30 dias antes; com menos de 14 algo travou
ESPERA_OCUPADO = timedelta(minutes=30)
ESPERA_SERVICOS_SEG = 120  # depois de ligar, espera os serviços subirem antes de conferir
# Programas que não podem ser cortados por um reinício (publicação, migração, atualização do Ubuntu em andamento).
# "/usr/bin/unattended-upgrade" e não só "unattended-upgrade": o unattended-upgrade-shutdown fica rodando o tempo todo.
PUBLICANDO = ["instalar_sistema", "instalar_servidor", "servidor/instalar", "migrar_banco", "restaurar_backup",
              "alembic", "/usr/bin/unattended-upgrade", "apt-get", "/usr/bin/dpkg"]
JOURNAL_MAXIMO = "1G"
HISTORICO = 12            # quantas manutenções semanais ficam resumidas no arquivo de situação
KERNEL_COM_VERSAO = re.compile(r"^linux-[a-z0-9.+-]*?(\d+\.\d+\.\d+-\d+)")


# ---------------------------------------------------------------- Registro e situação

def registrar(texto: str) -> None:
    linha = f"{datetime.now():%d/%m/%Y %H:%M:%S} {texto}"
    print(linha, flush=True)
    try:
        REGISTRO.parent.mkdir(parents=True, exist_ok=True)
        with REGISTRO.open("a", encoding="utf-8") as arquivo:
            arquivo.write(linha + "\n")
    except OSError:
        pass


def registrar_saida(titulo: str, saida: str) -> None:
    """A saída inteira de um comando (apt) vai só para o arquivo de registro, não para a tela."""
    try:
        with REGISTRO.open("a", encoding="utf-8") as arquivo:
            arquivo.write(f"--- {titulo}\n{saida.rstrip()}\n---\n")
    except OSError:
        pass


def ler_situacao() -> dict:
    try:
        dados = json.loads(SITUACAO.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        registrar(f"O arquivo {SITUACAO} estava ilegível: começa de novo.")
        return {}
    return dados if isinstance(dados, dict) else {}


def gravar_json(caminho: Path, dados: dict) -> None:
    """Grava de uma vez (arquivo novo + troca): quem lê nunca pega o arquivo pela metade."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_name(caminho.name + ".novo")
    temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        os.chmod(temporario, 0o644)  # a Prospecção (usuário prospeccao) lê
    except OSError:
        pass
    os.replace(temporario, caminho)


def gravar_situacao(dados: dict) -> None:
    dados["versao"] = VERSAO
    gravar_json(SITUACAO, dados)


@contextmanager
def trava():
    """Uma manutenção ou conferência por vez. Devolve False se outra já está rodando."""
    import fcntl  # só existe no Linux (os testes, no Windows, não passam por aqui)

    TRAVA.parent.mkdir(parents=True, exist_ok=True)
    with TRAVA.open("w") as arquivo:
        try:
            fcntl.flock(arquivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


# ---------------------------------------------------------------- Leitura das saídas (testadas sem servidor)

def ler_needrestart(texto: str) -> dict:
    """Saída de "needrestart -b": KSTA 1 = kernel em uso é o mais novo; 2 ou 3 = kernel novo esperando reinício;
    UCSTA 2 = microcódigo novo; SVC = serviço rodando com biblioteca antiga."""
    dados: dict = {"servicos": []}
    for linha in (texto or "").splitlines():
        chave, _, valor = linha.partition(":")
        chave, valor = chave.strip(), valor.strip()
        if chave == "NEEDRESTART-SVC":
            dados["servicos"].append(valor)
        elif chave.startswith("NEEDRESTART-"):
            dados[chave[len("NEEDRESTART-"):]] = valor
    return dados


def motivos_para_reiniciar(pedido: list[str] | None, needrestart: dict) -> list[str]:
    """Por que reiniciar agora. Lista vazia = não precisa. `pedido` = pacotes do /var/run/reboot-required (None = não
    pediu)."""
    motivos = []
    if pedido is not None:
        motivos.append("o sistema operacional pediu" + (f" ({', '.join(pedido[:5])})" if pedido else ""))
    if needrestart.get("KSTA") in ("2", "3"):
        motivos.append(f"kernel novo instalado ({needrestart.get('KEXP') or 'versão nova'})")
    if needrestart.get("UCSTA") == "2":
        motivos.append("microcódigo novo do processador")
    if needrestart.get("servicos"):
        motivos.append("serviços usando bibliotecas antigas: " + ", ".join(needrestart["servicos"][:8]))
    return motivos


def pacotes_da_simulacao(texto: str, acoes: tuple[str, ...] = ("Inst",)) -> list[str]:
    """Pacotes de uma simulação do apt-get (-s): "Inst nome [versão] (...)" ou "Purg/Remv nome [versão]"."""
    nomes = []
    for linha in (texto or "").splitlines():
        partes = linha.split()
        if len(partes) >= 2 and partes[0] in acoes and partes[1] not in nomes:
            nomes.append(partes[1])
    return nomes


def contagem_do_apt(texto: str) -> dict:
    """ "3 upgraded, 1 newly installed, 0 to remove and 2 not upgraded." -> números (o apt roda com LC_ALL=C)."""
    achado = re.search(r"(\d+) upgraded, (\d+) newly installed, (\d+) to remove and (\d+) not upgraded", texto or "")
    if not achado:
        return {}
    atualizados, novos, removidos, segurados = (int(n) for n in achado.groups())
    return {"atualizados": atualizados, "novos": novos, "removidos": removidos, "segurados": segurados}


def so_kernels_antigos(nomes: list[str], kernel_em_uso: str) -> bool:
    """A limpeza automática só tira pacotes de kernel com versão no nome, e nunca o kernel em uso. Qualquer outro pacote
    sem uso fica para alguém conferir com calma."""
    em_uso = re.match(r"\d+\.\d+\.\d+-\d+", kernel_em_uso or "")
    if not nomes or not em_uso:
        return False
    for nome in nomes:
        achado = KERNEL_COM_VERSAO.match(nome)
        if not achado or achado.group(1) == em_uso.group(0):
            return False
    return True


def ler_dominio(texto: str) -> str:
    """O endereço do sistema (URL_PUBLICA do /etc/prospeccao/ambiente). Só essa linha é lida."""
    for linha in (texto or "").splitlines():
        if linha.startswith("URL_PUBLICA="):
            valor = linha.split("=", 1)[1].strip().strip("'\"")
            return urlparse(valor if "://" in valor else f"https://{valor}").hostname or DOMINIO_PADRAO
    return DOMINIO_PADRAO


# ---------------------------------------------------------------- O servidor de verdade

class Servidor:
    """O que a manutenção faz no Linux. Os testes trocam por um de mentira (testes/test_manutencao_servidor.py)."""

    def rodar(self, comando: list[str], tempo: float | None = 120, ambiente: dict | None = None) -> tuple[int, str]:
        env = dict(os.environ, LC_ALL="C", LANG="C", **(ambiente or {}))
        try:
            r = subprocess.run(comando, capture_output=True, text=True, timeout=tempo, env=env)
        except subprocess.TimeoutExpired:
            return 124, f"passou de {tempo} segundos"
        except FileNotFoundError:
            return 127, f"{comando[0]} não existe neste servidor"
        return r.returncode, (r.stdout or "") + (r.stderr or "")

    def agora(self) -> datetime:
        return datetime.now().replace(microsecond=0)

    def dormir(self, segundos: float) -> None:
        time.sleep(max(segundos, 0))

    def kernel(self) -> str:
        return os.uname().release

    def segundos_ligado(self) -> float:
        try:
            return float(Path("/proc/uptime").read_text().split()[0])
        except (OSError, ValueError, IndexError):
            return 10 ** 6

    def ligado_desde(self) -> datetime:
        return self.agora() - timedelta(seconds=int(self.segundos_ligado()))

    def existe(self, unidade: str) -> bool:
        codigo, saida = self.rodar(["systemctl", "show", "-p", "LoadState", "--value", unidade], 30)
        return codigo == 0 and saida.strip() == "loaded"

    def ativo(self, unidade: str) -> bool:
        return self.rodar(["systemctl", "is-active", "--quiet", unidade], 30)[0] == 0

    def habilitado(self, unidade: str) -> bool:
        return self.rodar(["systemctl", "is-enabled", "--quiet", unidade], 30)[0] == 0

    def relogio_sem_rodada_boa(self) -> bool:
        """True = nos últimos RELOGIO_FALHANDO_MIN minutos o relógio terminou rodadas com erro e nenhuma bem (pelo
        registro do systemd: "Failed with result"/"Failed to start" a cada rodada com erro, "Deactivated
        successfully"/"Finished" a cada rodada boa). Sem registro (nenhuma rodada, journal fora do ar) = False: o
        agendamento parado ou desabilitado é conferido à parte."""
        codigo, saida = self.rodar(["journalctl", "-u", RELOGIO_SERVICO, f"--since=-{RELOGIO_FALHANDO_MIN}min",
                                    "-o", "cat", "--no-pager", "-q"], 60)
        if codigo != 0:
            return False
        com_erro = "Failed with result" in saida or "Failed to start" in saida
        return com_erro and "Deactivated successfully" not in saida and "Finished" not in saida

    def reiniciar_servico(self, unidade: str) -> bool:
        self.rodar(["systemctl", "restart", unidade], 180)
        for _ in range(10):
            if self.ativo(unidade):
                return True
            self.dormir(3)
        return False

    def ligar_agendamento(self, unidade: str) -> bool:
        self.rodar(["systemctl", "start", unidade], 60)
        return self.ativo(unidade)

    def falhas(self) -> list[str]:
        codigo, saida = self.rodar(["systemctl", "list-units", "--failed", "--plain", "--no-legend", "--no-pager"], 30)
        nomes = []
        for linha in saida.splitlines() if codigo == 0 else []:
            partes = [p for p in linha.split() if p not in ("●", "*")]
            if partes:
                nomes.append(partes[0])
        return nomes

    def copia(self, servico: str) -> tuple[int, str]:
        return self.rodar(["systemctl", "start", f"{servico}.service"], 900)

    def apt(self, *argumentos: str, tempo: float = 3600) -> tuple[int, str]:
        codigo, saida = self.rodar(["apt-get", "-q", "-o", "DPkg::Lock::Timeout=900", *argumentos], tempo,
                                   {"DEBIAN_FRONTEND": "noninteractive", "NEEDRESTART_SUSPEND": "1",
                                    "NEEDRESTART_MODE": "l"})
        registrar_saida("apt-get " + " ".join(argumentos) + f" (saiu com {codigo})", saida)
        return codigo, saida

    def dpkg_pela_metade(self) -> bool:
        codigo, saida = self.rodar(["dpkg", "--audit"], 120)
        return bool(saida.strip())

    def dpkg_terminar(self) -> None:
        codigo, saida = self.rodar(["dpkg", "--configure", "-a"], 1800, {"DEBIAN_FRONTEND": "noninteractive"})
        registrar_saida(f"dpkg --configure -a (saiu com {codigo})", saida)

    def limpar_registros(self) -> None:
        self.rodar(["journalctl", f"--vacuum-size={JOURNAL_MAXIMO}"], 300)

    def needrestart(self) -> str:
        codigo, saida = self.rodar(["needrestart", "-b", "-r", "l"], 300)
        return "" if codigo == 127 else saida

    def reinicio_pedido(self) -> list[str] | None:
        if not Path("/var/run/reboot-required").exists():
            return None
        try:
            return [p for p in Path("/var/run/reboot-required.pkgs").read_text().split() if p]
        except OSError:
            return []

    def ocupado(self) -> str:
        """Por que NÃO reiniciar agora ('' = pode). Só diz QUAL programa: a linha inteira dos processos pode ter senha
        (o curl do relógio leva o CRON_SECRET)."""
        for nome in PUBLICANDO:
            codigo, saida = self.rodar(["pgrep", "-f", nome], 30)
            if codigo == 0 and saida.strip():
                return f"um programa que não pode ser cortado está rodando ({nome})"
        codigo, saida = self.rodar(["ss", "-Htn", "state", "established", "( sport = :22 )"], 30)
        if codigo == 0 and saida.strip():
            return "alguém está conectado no servidor (SSH)"
        return ""

    def reiniciar(self) -> None:
        os.sync()
        self.rodar(["systemctl", "reboot"], 60)

    def dominio(self) -> str:
        try:
            return ler_dominio(AMBIENTE_PROSPECCAO.read_text(encoding="utf-8"))
        except OSError:
            return DOMINIO_PADRAO

    def endereco(self, url: str, tentativas: int = 3) -> str:
        """'' = abriu (200); senão o erro, em poucas palavras."""
        erro = ""
        for tentativa in range(tentativas):
            try:
                pedido = request.Request(url, headers={"User-Agent": "ms-manutencao"})
                with request.urlopen(pedido, timeout=20) as resposta:
                    if resposta.status == 200:
                        return ""
                    erro = f"erro {resposta.status}"
            except urlerror.HTTPError as falha:
                erro = f"erro {falha.code}"
            except (urlerror.URLError, OSError) as falha:
                erro = type(getattr(falha, "reason", falha)).__name__
            if tentativa < tentativas - 1:
                self.dormir(10)
        return erro

    def cadeado_dias(self, dominio: str) -> int | None:
        try:
            with socket.create_connection((dominio, 443), timeout=20) as conexao:
                with ssl.create_default_context().wrap_socket(conexao, server_hostname=dominio) as segura:
                    certificado = segura.getpeercert()
            return int((ssl.cert_time_to_seconds(certificado["notAfter"]) - time.time()) // 86400)
        except (OSError, ssl.SSLError, KeyError, ValueError):
            return None

    def disco(self) -> tuple[int, float]:
        uso = shutil.disk_usage("/")
        return round(uso.used * 100 / uso.total), round(uso.free / 1024 ** 3, 1)

    def pasta_existe(self, pasta: str) -> bool:
        return Path(pasta).is_dir()

    def copia_mais_nova(self, pasta: str, padrao: str) -> datetime | None:
        datas = [a.stat().st_mtime for a in Path(pasta).glob(padrao) if a.is_file()]
        return datetime.fromtimestamp(max(datas)).replace(microsecond=0) if datas else None

    def copias_fora(self) -> datetime | None:
        """Quando o computador confirmou por último que o Google Drive tem as cópias mais novas (None = nunca)."""
        try:
            return datetime.fromtimestamp((PASTA / NOME_COPIAS_FORA).stat().st_mtime).replace(microsecond=0)
        except OSError:
            return None


# ---------------------------------------------------------------- Conferência

def conferir(srv, consertar: bool = False, motivo: str = "avulsa") -> dict:
    """Confere o servidor. Com `consertar`, serviço parado (e habilitado) é reiniciado uma vez e agendamento parado é
    ligado de novo. Devolve o resultado (problemas = o que continua errado)."""
    falta = ESPERA_SERVICOS_SEG - srv.segundos_ligado()
    if falta > 0:  # acabou de ligar: os serviços ainda estão subindo
        srv.dormir(falta)
    resultado: dict = {"quando": srv.agora().isoformat(), "motivo": motivo, "problemas": [], "consertado": [],
                       "avisos": []}
    problemas, consertado = resultado["problemas"], resultado["consertado"]
    for unidade, nome in SERVICOS.items():
        if not srv.existe(unidade) or srv.ativo(unidade):
            continue
        if not srv.habilitado(unidade):
            resultado["avisos"].append(f"O serviço {nome} está desligado de propósito (desabilitado).")
        elif consertar and srv.reiniciar_servico(unidade):
            consertado.append(f"O serviço {nome} estava parado e voltou depois de reiniciado.")
        else:
            problemas.append(f"O serviço {nome} está parado" + (" e não voltou nem reiniciando." if consertar else "."))
    relogio_anotado = False  # o relógio já entrou no resultado (desabilitado, parado ou falhando)
    for unidade in AGENDAMENTOS:
        if unidade == RELOGIO_TIMER and srv.existe(unidade) and not srv.habilitado(unidade):
            relogio_anotado = True
            problemas.append("O relógio da Prospecção (prospeccao-relogio.timer) está desabilitado: as filas, a "
                             "leitura das respostas e os avisos por e-mail param (se ele ainda roda, para no próximo "
                             "reinício). Se foi de propósito, numa intervenção no servidor, terminar antes de ligar de "
                             "novo: systemctl enable --now prospeccao-relogio.timer.")
            continue
        if not srv.existe(unidade) or not srv.habilitado(unidade) or srv.ativo(unidade):
            continue
        relogio_anotado = relogio_anotado or unidade == RELOGIO_TIMER
        if consertar and srv.ligar_agendamento(unidade):
            consertado.append(f"O agendamento {unidade} estava parado e foi ligado de novo.")
        else:
            problemas.append(f"O agendamento {unidade} está parado.")
    if not relogio_anotado and srv.existe(RELOGIO_TIMER) and srv.relogio_sem_rodada_boa():
        relogio_anotado = True
        problemas.append(f"O relógio da Prospecção (prospeccao-relogio) não terminou bem nenhuma rodada nos últimos "
                         f"{RELOGIO_FALHANDO_MIN} minutos: as filas, a leitura das respostas e os avisos por e-mail "
                         "não andam (o erro fica em journalctl -u prospeccao-relogio).")
    for unidade in srv.falhas():
        if unidade not in FALHAS_QUE_SOMEM:
            problemas.append(f"{unidade} terminou com erro na última vez que rodou.")
    dominio = srv.dominio()
    for caminho, servico in ENDERECOS:
        if srv.existe(servico):
            erro = srv.endereco(f"https://{dominio}{caminho}")
            if caminho == "/api/saude" and erro == "erro 503":  # o site responde: é o relógio das filas parado
                if not relogio_anotado:  # (já anotado acima, ou religado agora: a próxima rodada tira o 503)
                    problemas.append(f"https://{dominio}/api/saude responde 503: o relógio das filas não roda há mais "
                                     "de 30 minutos (journalctl -u prospeccao-relogio).")
            elif erro:
                problemas.append(f"O endereço https://{dominio}{caminho} não abre ({erro}).")
    dias = srv.cadeado_dias(dominio)
    resultado["cadeado_dias"] = dias
    if dias is None:
        problemas.append(f"Não consegui conferir o cadeado (certificado) de {dominio}.")
    elif dias < CADEADO_DIAS:
        problemas.append(f"O cadeado (certificado) de {dominio} vence em {dias} dia(s) e não foi renovado.")
    usado, livre = srv.disco()
    resultado["disco_usado_pct"], resultado["disco_livre_gb"] = usado, livre
    if usado >= DISCO_CHEIO:
        problemas.append(f"O disco está {usado}% cheio (sobram {livre} GB).")
    agora_ = srv.agora()
    for pasta, padrao, horas, nome in PASTAS_DAS_COPIAS:
        if not srv.pasta_existe(pasta):
            continue
        mais_nova = srv.copia_mais_nova(pasta, padrao)
        if mais_nova is None:
            problemas.append(f"Não há nenhuma cópia de segurança {nome}.")
        elif agora_ - mais_nova > timedelta(hours=horas):
            problemas.append(f"A cópia de segurança {nome} não é feita desde {mais_nova:%d/%m às %H:%M}.")
    # Revisão de 05/12/2026: de 28/11 a 02/12 as cópias pararam de ir para o Google Drive e ninguém soube.
    fora = srv.copias_fora()
    if fora is None:
        problemas.append(f"Falta a marca das cópias levadas para fora do servidor ({PASTA / NOME_COPIAS_FORA}): o "
                         "computador que baixa as cópias para o Google Drive (servidor/pc/baixar_copias.py) grava uma "
                         "nova a cada vez que dá certo.")
    elif agora_ - fora > timedelta(hours=COPIAS_FORA_HORAS):
        problemas.append("As cópias de segurança não vão para fora do servidor (Google Drive) desde "
                         f"{fora:%d/%m às %H:%M}: o computador que baixa as cópias está desligado ou com erro (veja o "
                         "dados/agendador.log e o dados/backups/baixar_saida.txt dele).")
    resultado["reinicio_pendente"] = srv.reinicio_pedido() is not None
    resultado["ligado_desde"] = srv.ligado_desde().isoformat()
    resultado["kernel"] = srv.kernel()
    return resultado


def resumo(conferencia: dict) -> str:
    partes = [f"{len(conferencia.get('problemas') or [])} problema(s)"]
    if conferencia.get("consertado"):
        partes.append(f"{len(conferencia['consertado'])} consertado(s) sozinho(s)")
    return ", ".join(partes)


# ---------------------------------------------------------------- Manutenção semanal

def _salvar_semanal(registro: dict) -> None:
    dados = ler_situacao()
    dados["semanal"] = registro
    gravar_situacao(dados)


def esperar_livre(srv) -> str:
    """Espera ninguém estar publicando nem conectado (até ESPERA_OCUPADO). '' = livre; senão o motivo de não reiniciar."""
    limite = srv.agora() + ESPERA_OCUPADO
    while True:
        motivo = srv.ocupado()
        if not motivo:
            return ""
        if srv.agora() >= limite:
            return motivo
        registrar(f"Esperando para reiniciar: {motivo}.")
        srv.dormir(60)


def finalizar(registro: dict, conferencia: dict, srv) -> dict:
    """Fecha o registro da semanal com a conferência (na hora ou depois do reinício) e guarda o histórico."""
    registro["conferencia"] = conferencia
    registro["fim"] = srv.agora().isoformat()
    registro["kernel_depois"] = srv.kernel()
    registro["situacao"] = "com_problemas" if registro.get("problemas") or conferencia.get("problemas") else "ok"
    dados = ler_situacao()
    dados["semanal"] = registro
    dados["conferencia"] = conferencia
    historico = [h for h in dados.get("historico") or [] if h.get("inicio") != registro.get("inicio")]
    historico.append({"inicio": registro.get("inicio"), "situacao": registro["situacao"],
                      "atualizados": (registro.get("atualizacoes") or {}).get("atualizados", 0),
                      "reiniciou": bool((registro.get("reinicio") or {}).get("feito_em")),
                      "problemas": len(registro.get("problemas") or []) + len(conferencia.get("problemas") or [])})
    dados["historico"] = historico[-HISTORICO:]
    gravar_situacao(dados)
    registrar(f"Manutenção semanal terminada: {registro['situacao']} ({resumo(conferencia)}).")
    return registro


def semanal(srv) -> dict:
    registro: dict = {"inicio": srv.agora().isoformat(), "situacao": "em_andamento", "kernel_antes": srv.kernel(),
                      "copias": {}, "atualizacoes": {}, "limpeza": {}, "reinicio": {}, "problemas": [], "avisos": []}
    problemas = registro["problemas"]
    registrar(f"== Manutenção semanal começou (kernel em uso: {registro['kernel_antes']})")
    _salvar_semanal(registro)

    # 1. Cópias de segurança novas antes de mexer em qualquer coisa
    for servico, nome in COPIAS:
        if not srv.existe(f"{servico}.service"):
            continue
        codigo, _ = srv.copia(servico)
        registro["copias"][servico] = "ok" if codigo == 0 else f"falhou ({codigo})"
        registrar(f"Cópia {nome}: {registro['copias'][servico]}")
        if codigo:
            problemas.append(f"A cópia de segurança {nome} não terminou (erro {codigo}).")
    _salvar_semanal(registro)

    # 2. Todas as atualizações (nunca remove pacote: "upgrade --with-new-pkgs"; arquivos de configuração ficam os nossos)
    codigo, _ = srv.apt("update", tempo=1800)
    if codigo:
        problemas.append(f"Não consegui baixar a lista de atualizações (erro {codigo}).")
    _, simulacao = srv.apt("-s", "upgrade", "--with-new-pkgs", tempo=600)
    pacotes = pacotes_da_simulacao(simulacao)
    registro["atualizacoes"] = {"pacotes": pacotes[:80], "atualizados": 0}
    if pacotes:
        codigo, saida = srv.apt("-y", "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold",
                                "upgrade", "--with-new-pkgs")
        registro["atualizacoes"].update(contagem_do_apt(saida))
        registro["atualizacoes"]["codigo"] = codigo
        if codigo:
            problemas.append(f"As atualizações não terminaram (erro {codigo}).")
    registrar(f"Atualizações: {registro['atualizacoes'].get('atualizados', 0)} pacote(s) atualizado(s)"
              + (f" de {len(pacotes)}" if pacotes else ""))
    if srv.dpkg_pela_metade():
        srv.dpkg_terminar()
        if srv.dpkg_pela_metade():
            problemas.append("Uma atualização ficou pela metade e não consegui terminar (dpkg --audit).")
    _salvar_semanal(registro)

    # 3. Limpeza: só kernels antigos (nunca o em uso), pacotes baixados e registros do sistema acima de 1 GB
    _, simulacao = srv.apt("-s", "autoremove", "--purge", tempo=600)
    sobrando = pacotes_da_simulacao(simulacao, ("Purg", "Remv"))
    if sobrando and so_kernels_antigos(sobrando, srv.kernel()):
        codigo, _ = srv.apt("-y", "autoremove", "--purge", tempo=1800)
        registro["limpeza"]["kernels_antigos"] = sobrando if codigo == 0 else []
        if codigo:
            problemas.append(f"A limpeza dos kernels antigos não terminou (erro {codigo}).")
    elif sobrando:
        registro["avisos"].append("Pacotes sem uso que não são kernel ficaram para alguém conferir: "
                                  + ", ".join(sobrando[:10]))
    srv.apt("clean", tempo=300)
    srv.limpar_registros()
    _salvar_semanal(registro)

    # 4. Reinício só quando precisa, e nunca no meio de uma publicação ou com alguém conectado
    motivos = motivos_para_reiniciar(srv.reinicio_pedido(), ler_needrestart(srv.needrestart()))
    registro["reinicio"] = {"motivos": motivos}
    if motivos:
        registrar("Precisa reiniciar: " + "; ".join(motivos))
        ocupado = esperar_livre(srv)
        if ocupado:
            registro["reinicio"]["adiado"] = ocupado
            registro["avisos"].append(f"O reinício ficou para o próximo domingo: {ocupado}.")
            registrar(f"Reinício adiado: {ocupado}.")
        else:
            registro["situacao"] = "reiniciando"
            registro["reinicio"]["feito_em"] = srv.agora().isoformat()
            _salvar_semanal(registro)
            MARCA_REINICIO.write_text(registro["inicio"], encoding="utf-8")
            registrar("Reiniciando (a conferência roda 3 minutos depois de ligar).")
            srv.reiniciar()
            return registro

    # 5. Sem reinício: confere agora
    return finalizar(registro, conferir(srv, consertar=True, motivo="semanal"), srv)


def depois_de_ligar(srv, consertar: bool, motivo_padrao: str) -> dict:
    """Modo "conferir": termina o registro da semanal se foi ela que reiniciou; senão é a conferência diária (ou a de
    um reinício fora da manutenção)."""
    try:
        inicio_da_semanal = MARCA_REINICIO.read_text(encoding="utf-8").strip()
    except OSError:
        inicio_da_semanal = ""
    if inicio_da_semanal:
        motivo = "depois_do_reinicio"
    elif srv.segundos_ligado() < 15 * 60:
        motivo = "ligou"  # o servidor ligou sem ser pela manutenção (queda, painel da Hostinger...)
    else:
        motivo = motivo_padrao
    conferencia = conferir(srv, consertar=consertar, motivo=motivo)
    dados = ler_situacao()
    registro = dados.get("semanal") or {}
    if inicio_da_semanal and registro.get("inicio") == inicio_da_semanal:
        finalizar(registro, conferencia, srv)
    else:
        dados["conferencia"] = conferencia
        gravar_situacao(dados)
        registrar(f"Conferência ({motivo}): {resumo(conferencia)}.")
    for texto in conferencia["problemas"]:
        registrar(f"  PROBLEMA: {texto}")
    for texto in conferencia["consertado"]:
        registrar(f"  consertado: {texto}")
    try:
        MARCA_REINICIO.unlink()
    except OSError:
        pass
    return conferencia


def ensaio(srv) -> dict:
    """O que a semanal faria agora, sem fazer: nada é atualizado, limpo, reiniciado nem consertado."""
    _, simulacao = srv.apt("-s", "upgrade", "--with-new-pkgs", tempo=600)
    _, limpeza = srv.apt("-s", "autoremove", "--purge", tempo=600)
    sobrando = pacotes_da_simulacao(limpeza, ("Purg", "Remv"))
    kernels = so_kernels_antigos(sobrando, srv.kernel())
    return {"quando": srv.agora().isoformat(),
            "copias": [nome for servico, nome in COPIAS if srv.existe(f"{servico}.service")],
            "atualizaria": pacotes_da_simulacao(simulacao),
            "limparia": sobrando if kernels else [], "deixaria": [] if kernels else sobrando,
            "reiniciaria_por": motivos_para_reiniciar(srv.reinicio_pedido(), ler_needrestart(srv.needrestart())),
            "ocupado_agora": srv.ocupado(),
            "conferencia": conferir(srv, consertar=False, motivo="ensaio")}


# ---------------------------------------------------------------- Textos para quem olha no servidor

def _data(texto) -> str:
    try:
        return f"{datetime.fromisoformat(str(texto)):%d/%m/%Y %H:%M}"
    except ValueError:
        return "nunca"


def texto_da_situacao(dados: dict) -> str:
    linhas = ["Manutenção programada do servidor (docs/manutencao-servidor.md)"]
    semanal_ = dados.get("semanal") or {}
    if semanal_:
        atualizacoes = semanal_.get("atualizacoes") or {}
        reinicio = semanal_.get("reinicio") or {}
        linhas.append(f"- Última semanal: {_data(semanal_.get('inicio'))} -> {semanal_.get('situacao', '?')}; "
                      f"{atualizacoes.get('atualizados', 0)} atualização(ões); "
                      + ("reiniciou" if reinicio.get("feito_em") else
                         f"reinício adiado ({reinicio['adiado']})" if reinicio.get("adiado") else "sem reinício"))
        for texto in semanal_.get("problemas") or []:
            linhas.append(f"    PROBLEMA: {texto}")
        for texto in semanal_.get("avisos") or []:
            linhas.append(f"    aviso: {texto}")
    else:
        linhas.append(f"- Nenhuma semanal ainda (instalada em {_data(dados.get('instalada_em'))}).")
    conferencia = dados.get("conferencia") or {}
    if conferencia:
        linhas.append(f"- Última conferência: {_data(conferencia.get('quando'))} ({conferencia.get('motivo')}) -> "
                      f"{resumo(conferencia)}; disco {conferencia.get('disco_usado_pct')}% "
                      f"({conferencia.get('disco_livre_gb')} GB livres); cadeado vence em "
                      f"{conferencia.get('cadeado_dias')} dia(s)")
        for texto in conferencia.get("problemas") or []:
            linhas.append(f"    PROBLEMA: {texto}")
        for texto in conferencia.get("consertado") or []:
            linhas.append(f"    consertado: {texto}")
    for item in (dados.get("historico") or [])[-6:]:
        linhas.append(f"    {_data(item.get('inicio'))}: {item.get('situacao')}, {item.get('atualizados', 0)} "
                      f"atualização(ões), {'reiniciou' if item.get('reiniciou') else 'sem reinício'}")
    return "\n".join(linhas)


def texto_do_ensaio(resultado: dict) -> str:
    conferencia = resultado["conferencia"]
    linhas = ["ENSAIO da manutenção semanal (nada foi mudado):",
              f"- Cópias que faria: {', '.join(resultado['copias']) or 'nenhuma'}",
              f"- Atualizaria {len(resultado['atualizaria'])} pacote(s)"
              + (f": {', '.join(resultado['atualizaria'][:15])}" if resultado["atualizaria"] else ""),
              f"- Kernels antigos que tiraria: {', '.join(resultado['limparia']) or 'nenhum'}"]
    if resultado["deixaria"]:
        linhas.append(f"- Pacotes sem uso que deixaria (não são kernel): {', '.join(resultado['deixaria'][:10])}")
    motivos = resultado["reiniciaria_por"]
    linhas.append("- Reiniciaria: " + ("sim, porque " + "; ".join(motivos) if motivos else "não (não precisa)"))
    if motivos and resultado["ocupado_agora"]:
        linhas.append(f"  (agora esperaria: {resultado['ocupado_agora']})")
    linhas.append(f"- Conferência: {resumo(conferencia)}; disco {conferencia['disco_usado_pct']}%; cadeado vence em "
                  f"{conferencia['cadeado_dias']} dia(s)")
    linhas += [f"    PROBLEMA: {texto}" for texto in conferencia["problemas"]]
    linhas += [f"    aviso: {texto}" for texto in conferencia["avisos"]]
    return "\n".join(linhas)


# ---------------------------------------------------------------- Entrada

def main(argumentos: list[str] | None = None, srv=None) -> int:
    argumentos = sys.argv[1:] if argumentos is None else argumentos
    modo = argumentos[0] if argumentos else "situacao"
    if modo == "situacao":
        print(texto_da_situacao(ler_situacao()))
        return 0
    if modo not in ("semanal", "conferir", "ensaio", "instalar"):
        print(__doc__)
        return 2
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        print("Rode como root (sudo).")
        return 1
    srv = srv or Servidor()
    PASTA.mkdir(parents=True, exist_ok=True)
    os.chmod(PASTA, 0o755)
    with trava() as conseguiu:
        if not conseguiu:
            registrar(f"Outra manutenção ou conferência está rodando: o modo {modo} não rodou agora.")
            return 0
        if modo == "instalar":
            dados = ler_situacao()
            dados.setdefault("instalada_em", srv.agora().isoformat())
            gravar_situacao(dados)
            marca = PASTA / NOME_COPIAS_FORA
            if not marca.exists():  # a conta das 84 h sem cópia fora do servidor começa aqui (a conferência avisa)
                marca.touch()
            print(f"Manutenção programada pronta (situação em {SITUACAO}).")
        elif modo == "semanal":
            semanal(srv)
        elif modo == "conferir":
            motivo = "diaria" if os.environ.get("INVOCATION_ID") else "avulsa"  # INVOCATION_ID = rodou pelo systemd
            depois_de_ligar(srv, consertar="--consertar" in argumentos, motivo_padrao=motivo)
        else:
            resultado = ensaio(srv)
            gravar_json(ENSAIO, resultado)
            print(texto_do_ensaio(resultado))
    return 0


if __name__ == "__main__":
    sys.exit(main())
