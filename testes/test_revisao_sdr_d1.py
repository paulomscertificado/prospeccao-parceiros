"""Revisão de 04/12/2026 (servidor, cópias, manuais e dados no repositório público).

Desde 17/11/2026 o sistema roda no servidor da Hostinger e o dados/supabase.txt é o Supabase antigo, de reserva. Mesmo
assim a cópia "na hora", a restauração, a importação de listas grandes e a exportação/exclusão de uma marca (LGPD)
ainda usavam esse banco congelado. Agora elas rodam no servidor (por ssh -t, como o redefinir_senha.bat) ou só
explicam onde fazer. Mais: o instalar_sistema.sh confere o Caddyfile novo antes de trocar e termina com erro se o site
não voltar; a atualização diária do Ubuntu saiu da janela das cópias; o vigia do GitHub deixou os minutos cheios; e
nenhum e-mail real fica nos arquivos do repositório (público).

Testado sem internet e sem servidor: o ssh e o scp daqui são de mentira e nada sai deste computador.
"""

import ipaddress
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
SERVIDOR = RAIZ / "servidor"
sys.path.insert(0, str(SERVIDOR / "pc"))
import baixar_copias  # noqa: E402  (o acesso ao servidor das cópias de segurança)
import entrar_no_servidor  # noqa: E402

IP = "203.0.113.10"  # endereço de documentação: não existe
ANTIGO = "postgresql://postgres.antigo:segredo@aws-0-sa-east-1.pooler.supabase.com:6543/postgres"


def _computador(tmp_path: Path, monkeypatch, com_ip: bool = True, com_chave: bool = True) -> Path:
    """Um computador de mentira com (ou sem) o acesso ao servidor, e com o supabase.txt antigo ao lado."""
    (tmp_path / "dados").mkdir(exist_ok=True)
    if com_ip:
        (tmp_path / "dados" / "agendador.txt").write_text(f"SERVIDOR_IP={IP}\n", encoding="utf-8")
    (tmp_path / "dados" / "supabase.txt").write_text(f"DATABASE_URL={ANTIGO}\n", encoding="utf-8")
    chave = tmp_path / "ms_servidor"
    if com_chave:
        chave.write_text("chave de mentira\n", encoding="utf-8")
    monkeypatch.setattr(baixar_copias, "RAIZ", tmp_path)
    monkeypatch.setattr(baixar_copias, "CHAVE", chave)
    return chave


def _ssh_de_mentira(monkeypatch, codigo: int = 0) -> list:
    chamadas = []

    def rodar(comando, *args, **kwargs):
        chamadas.append(comando)
        return subprocess.CompletedProcess(comando, codigo, "", "")

    monkeypatch.setattr(subprocess, "run", rodar)
    return chamadas


def _respostas(monkeypatch, *respostas: str) -> list:
    perguntas, fila = [], list(respostas)

    def responder(pergunta=""):
        perguntas.append(pergunta)
        return fila.pop(0)

    monkeypatch.setattr("builtins.input", responder)
    return perguntas


def _nao_pode(*args, **kwargs):
    raise AssertionError("não devia ser chamado")


# --- cópia de segurança (sdr-servidor-7, infra-2) ---------------------------------------------------------------

def test_copia_nunca_usa_o_supabase_antigo(monkeypatch, tmp_path, capsys):
    import fazer_backup

    antigo = tmp_path / "supabase.txt"
    antigo.write_text(f"DATABASE_URL={ANTIGO}\n", encoding="utf-8")
    monkeypatch.setattr(fazer_backup, "ARQUIVO_SUPABASE", antigo)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert fazer_backup.endereco_da_nuvem() == ""  # até 04/12/2026: o endereço do Supabase antigo
    monkeypatch.setattr(fazer_backup, "fazer", _nao_pode)
    monkeypatch.setattr(sys, "argv", ["fazer_backup.py"])
    assert fazer_backup.main() == 1
    saida = capsys.readouterr().out
    assert "feita no servidor" in saida and "06:10" in saida and "Nada foi feito" in saida
    monkeypatch.setenv("DATABASE_URL", "postgresql://prospeccao:x@127.0.0.1:5432/prospeccao")  # no servidor
    assert fazer_backup.endereco_da_nuvem() == "postgresql+psycopg://prospeccao:x@127.0.0.1:5432/prospeccao"


def test_banco_de_teste_igual_ao_supabase_antigo_e_recusado(monkeypatch, tmp_path, capsys):
    import copiar_para_teste

    teste, reserva = tmp_path / "supabase_teste.txt", tmp_path / "supabase.txt"
    for arquivo in (teste, reserva):
        arquivo.write_text(f"DATABASE_URL={ANTIGO}\n", encoding="utf-8")
    (tmp_path / "backups").mkdir()
    (tmp_path / "backups" / "nuvem_2026-12-01.db").write_bytes(b"copia")
    monkeypatch.setattr(copiar_para_teste, "ARQUIVO", teste)
    monkeypatch.setattr(copiar_para_teste, "NUVEM", reserva)
    monkeypatch.setattr(copiar_para_teste, "PASTA", tmp_path / "backups")
    monkeypatch.setattr(copiar_para_teste, "restaurar", _nao_pode)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert copiar_para_teste.main() == 1
    assert "mesmo do sistema de verdade" in capsys.readouterr().out


# --- voltar uma cópia (sdr-servidor-2) ----------------------------------------------------------------------------

@pytest.mark.parametrize("resposta", ["1", ""], ids=["opcao-1", "enter-e-o-padrao"])
def test_restaurar_opcao_1_volta_a_copia_no_servidor(tmp_path, monkeypatch, capsys, resposta):
    import restaurar_backup

    chave = _computador(tmp_path, monkeypatch)
    chamadas = _ssh_de_mentira(monkeypatch)
    perguntas = _respostas(monkeypatch, resposta)
    monkeypatch.setattr(restaurar_backup, "restaurar", _nao_pode)  # nada volta neste computador

    assert restaurar_backup.main([]) == 0
    assert len(perguntas) == 1 and "sistema na internet" in perguntas[0]  # o resto é perguntado lá
    assert len(chamadas) == 1
    comando = chamadas[0]
    assert Path(comando[0]).stem == "ssh" and "-t" in comando and comando[comando.index("-i") + 1] == str(chave)
    assert comando[-2:] == [f"root@{IP}", "bash /opt/prospeccao/servidor/restaurar_backup.sh"]
    assert f"Entrando no servidor do sistema ({IP})" in capsys.readouterr().out


def test_restaurar_sem_acesso_ao_servidor_nao_muda_nada(tmp_path, monkeypatch, capsys):
    import restaurar_backup

    _computador(tmp_path, monkeypatch, com_chave=False)
    monkeypatch.setattr(subprocess, "run", _nao_pode)
    _respostas(monkeypatch, "1")
    assert restaurar_backup.main([]) == 1
    saida = capsys.readouterr().out
    assert "a chave do servidor" in saida and "Nada foi mudado" in saida


def test_restaurar_no_servidor_usa_o_banco_das_configuracoes(monkeypatch):
    """No servidor (--aqui, com as configurações do site), o destino é o DATABASE_URL de lá: nunca o supabase.txt."""
    import restaurar_backup
    from app import config

    usados = []
    monkeypatch.setattr(restaurar_backup, "motor_da_nuvem", lambda endereco: usados.append(endereco) or "motor")
    monkeypatch.setattr(config, "NA_NUVEM", True)
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql+psycopg://prospeccao:x@127.0.0.1:5432/prospeccao")
    assert restaurar_backup.banco_daqui() == "motor"
    assert usados == ["postgresql+psycopg://prospeccao:x@127.0.0.1:5432/prospeccao"]
    # num computador que aponta para outro banco: recusa, em vez de adivinhar
    monkeypatch.setattr(config, "NA_NUVEM", False)
    assert restaurar_backup.banco_daqui() is None


def test_restaurar_aqui_recusa_banco_que_nao_e_o_deste_computador(monkeypatch, capsys):
    import restaurar_backup
    from app import config

    monkeypatch.setattr(config, "NA_NUVEM", False)
    monkeypatch.setattr(config, "DATABASE_URL", ANTIGO)
    monkeypatch.setattr(restaurar_backup, "restaurar", _nao_pode)
    assert restaurar_backup.main(["--aqui"]) == 1
    assert "escolha a opção 1" in capsys.readouterr().out


@pytest.mark.parametrize("erro, codigo", [(RuntimeError("caiu no meio"), 3), (None, 1)], ids=["pela-metade", "senha"])
def test_restaurar_pela_metade_avisa_o_roteiro_do_servidor(tmp_path, monkeypatch, capsys, erro, codigo):
    """Saída 3 = a cópia começou a voltar e parou: o restaurar_backup.sh deixa o relógio parado."""
    import restaurar_backup

    (tmp_path / "nuvem_2026-12-01.db").write_bytes(b"copia antiga aberta")
    monkeypatch.setattr(restaurar_backup, "PASTA", tmp_path)
    monkeypatch.setattr(restaurar_backup, "pasta_fora_do_pc", lambda: None)
    monkeypatch.setattr(restaurar_backup, "banco_daqui", lambda: "banco")

    def falha(*args, **kwargs):
        if erro:
            kwargs["antes_de_apagar"]()  # o banco começou a ser apagado
        raise erro or restaurar_backup.SenhaErrada("A senha das cópias não confere.")

    monkeypatch.setattr(restaurar_backup, "restaurar", falha)
    _respostas(monkeypatch, "1", "SIM")
    assert restaurar_backup.main(["--aqui"]) == codigo
    assert restaurar_backup.PELA_METADE == 3


@pytest.mark.parametrize("como, codigo, sobra", [("inteira", 0, True), ("sem-sim", 0, False), ("senha", 1, False),
                                                 ("pela-metade", 3, True), ("ctrl-c-no-meio", None, True)])
def test_restaurar_no_servidor_marca_quando_comeca_a_apagar(tmp_path, monkeypatch, como, codigo, sobra):
    """A marca (PP_MARCA_RESTAURACAO, do restaurar_backup.sh) existe antes de o banco começar a ser apagado e só sai
    quando nada mudou: se sobrar, o roteiro deixa o relógio desligado. Desde 05/12/2026 ela fica também quando a cópia
    voltou inteira, com "inteira" e a hora da cópia (o relógio religado mandaria de novo o que já tinha saído)."""
    import restaurar_backup

    (tmp_path / "nuvem_2026-12-01.db").write_bytes(b"copia antiga aberta")
    monkeypatch.setattr(restaurar_backup, "PASTA", tmp_path)
    monkeypatch.setattr(restaurar_backup, "pasta_fora_do_pc", lambda: None)
    monkeypatch.setattr(restaurar_backup, "banco_daqui", lambda: "banco")
    marca = tmp_path / "restaurando.txt"
    monkeypatch.setenv("PP_MARCA_RESTAURACAO", str(marca))
    vista = []

    def voltar(*args, **kwargs):
        if como == "senha":  # conferida antes de apagar qualquer coisa
            vista.append(marca.exists())
            raise restaurar_backup.SenhaErrada("A senha das cópias não confere.")
        kwargs["antes_de_apagar"]()
        vista.append(marca.exists())
        if como == "pela-metade":
            raise RuntimeError("caiu no meio")
        if como == "ctrl-c-no-meio":
            raise KeyboardInterrupt
        return {"leads": 3, "usuarios": 2}

    monkeypatch.setattr(restaurar_backup, "restaurar", voltar)
    _respostas(monkeypatch, "1", "NAO" if como == "sem-sim" else "SIM")
    if codigo is None:
        with pytest.raises(KeyboardInterrupt):
            restaurar_backup.main(["--aqui"])
    else:
        assert restaurar_backup.main(["--aqui"]) == codigo
    assert vista == {"sem-sim": [], "senha": [False]}.get(como, [True])
    assert marca.exists() is sobra
    if como == "inteira":
        assert marca.read_text(encoding="utf-8").splitlines()[0] == "inteira"


def test_roteiro_de_restauracao_no_servidor():
    roteiro = (SERVIDOR / "restaurar_backup.sh").read_text(encoding="utf-8")
    assert "runuser -u prospeccao" in roteiro and "/etc/prospeccao/ambiente" in roteiro
    assert '"$P/servidor/com_configuracoes.py" /etc/prospeccao/ambiente' in roteiro
    assert "restaurar_backup.py --aqui" in roteiro
    # para o que grava no banco antes e religa no fim, aconteça o que acontecer
    assert roteiro.index("trap religar EXIT") < roteiro.index('systemctl stop "${PARADOS[@]}"')
    assert '[ ! -t 0 ]' in roteiro and roteiro.index("[ ! -t 0 ]") < roteiro.index("systemctl stop")
    assert 'PP_MARCA_RESTAURACAO="$MARCA"' in roteiro
    # a manutenção de domingo espera uma restauração em andamento antes de reiniciar
    assert "restaurar_backup" in (SERVIDOR / "ms_manutencao.py").read_text(encoding="utf-8")


ESPERADOS = ["ms-manutencao-conferir.timer", "ms-manutencao.timer", "prospeccao-copia.timer", "prospeccao-relogio.timer",
             "whatsapp-leads.service", "prospeccao.service"]


@pytest.mark.parametrize("como, codigo, relogio_volta", [
    ("inteira", 0, False), ("sem-sim", 0, True), ("ctrl-c-na-pergunta", 130, True), ("falhou-antes", 1, True),
    ("pela-metade", 3, False), ("conexao-caiu-no-meio", 130, False)])
def test_restaurar_no_servidor_religa_tudo_e_so_o_relogio_fica_se_parou_no_meio(tmp_path, como, codigo, relogio_volta):
    """Roda o restaurar_backup.sh com o systemctl e o runuser de mentira. Para também as conferências automáticas (a das
    07:15 religaria tudo no meio). Se a cópia começou a voltar e não terminou, o relógio fica desabilitado: nem a
    conferência nem um reinício do servidor o religam (até 04/12/2026, a conferência das 07:15 o religava). Desde
    05/12/2026, também quando a cópia voltou inteira (as tarefas voltam pendentes) e a cópia automática fica parada."""
    roteiro = (SERVIDOR / "restaurar_backup.sh").read_text(encoding="utf-8")
    assert roteiro.count("P=/opt/prospeccao\n") == 1 and roteiro.count("if [ ! -t 0 ]; then") == 1
    de_mentira = r"""
systemctl() { echo "systemctl $*" >> "$PASTA_TESTE/chamadas.txt"; return 0; }
runuser() {
    local a marca=""
    for a in "$@"; do case "$a" in PP_MARCA_RESTAURACAO=*) marca=${a#PP_MARCA_RESTAURACAO=};; esac; done
    echo "runuser $marca" >> "$PASTA_TESTE/chamadas.txt"
    case "$COMO" in
        inteira) printf 'inteira\n04/12/2026 às 06:11\n' > "$marca"; return 0;;
        sem-sim) return 0;;
        falhou-antes) return 1;;
        ctrl-c-na-pergunta) kill -INT $$; return 130;;
        pela-metade) : > "$marca"; return 3;;
        conexao-caiu-no-meio) : > "$marca"; kill -HUP $$; return 129;;
    esac
}
"""
    texto = roteiro.replace("P=/opt/prospeccao\n", 'P="$PASTA_TESTE"\n').replace("if [ ! -t 0 ]; then", "if false; then")
    (tmp_path / "dados").mkdir()
    (tmp_path / "dados" / "restaurando.txt").write_text("sobra de outra vez", encoding="utf-8")
    teste = tmp_path / "restaurar_backup.sh"
    teste.write_bytes(texto.replace("set -euo pipefail\n", de_mentira + "set -euo pipefail\n", 1).encode("utf-8"))

    r = subprocess.run([_bash(), str(teste)], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PASTA_TESTE": tmp_path.as_posix(), "COMO": como})
    assert r.returncode == codigo, r.stdout + r.stderr
    chamadas = (tmp_path / "chamadas.txt").read_text(encoding="utf-8").splitlines()
    # 1º confere se a cópia automática está rodando (05/12/2026), depois quais unidades estão ligadas, e só então para
    assert chamadas[0] == "systemctl is-active prospeccao-copia.service"
    i = chamadas.index("systemctl stop " + " ".join(ESPERADOS))
    assert i == len(ESPERADOS) + 1
    assert chamadas[i + 1] == f"runuser {tmp_path.as_posix()}/dados/restaurando.txt"
    religados = [c.removeprefix("systemctl start ") for c in chamadas if c.startswith("systemctl start ")]
    if relogio_volta:
        assert religados == ESPERADOS[::-1] and not any("disable" in c for c in chamadas)
        assert "DESLIGADO" not in r.stdout
    else:
        assert religados == [u for u in ESPERADOS[::-1] if u != "prospeccao-relogio.timer"]
        assert "systemctl disable --quiet prospeccao-relogio.timer" in chamadas
        assert "ficou DESLIGADO" in r.stdout and "systemctl enable --now prospeccao-relogio.timer" in r.stdout
        assert ("de propósito" in r.stdout and "04/12/2026 às 06:11" in r.stdout) is (como == "inteira")
    assert not (tmp_path / "dados" / "restaurando.txt").exists()


def _com_configuracoes():
    """servidor/com_configuracoes.py como módulo (fica na pasta servidor/, fora do caminho dos imports)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("com_configuracoes", SERVIDOR / "com_configuracoes.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_com_configuracoes_roda_o_programa_com_o_banco_do_servidor(tmp_path, monkeypatch):
    com_configuracoes = _com_configuracoes()
    ambiente = tmp_path / "ambiente"
    ambiente.write_text("DATABASE_URL=postgresql://prospeccao:x@127.0.0.1:5432/prospeccao\nMODO_NUVEM=1\n",
                        encoding="utf-8")
    (tmp_path / "dados").mkdir()
    (tmp_path / "dados" / "supabase.txt").write_text(f"DATABASE_URL={ANTIGO}\n", encoding="utf-8")
    (tmp_path / "programa.py").write_text(
        "import os, sys\nfrom pathlib import Path\n"
        "Path(__file__).with_name('viu.txt').write_text(os.environ['DATABASE_URL'] + '|' + ' '.join(sys.argv[1:]))\n"
        "sys.exit(7)\n", encoding="utf-8")
    monkeypatch.setattr(com_configuracoes, "RAIZ", tmp_path)
    monkeypatch.setattr(com_configuracoes, "PROGRAMAS", ("programa.py",))
    monkeypatch.setattr(os, "environ", dict(os.environ))  # o que o programa grava não vaza para os outros testes
    monkeypatch.setattr(sys, "argv", list(sys.argv))
    monkeypatch.setattr(sys, "path", list(sys.path))
    with pytest.raises(SystemExit) as saida:
        com_configuracoes.main([str(ambiente), "programa.py", "grupo-certy", "--aqui"])
    assert saida.value.code == 7  # a saída do programa vira a do roteiro (o restaurar_backup.sh lê o 3)
    viu = (tmp_path / "viu.txt").read_text(encoding="utf-8")
    assert viu == "postgresql://prospeccao:x@127.0.0.1:5432/prospeccao|grupo-certy --aqui"


def test_com_configuracoes_so_roda_os_programas_dele(tmp_path, capsys):
    com_configuracoes = _com_configuracoes()
    sem_banco = tmp_path / "ambiente"
    sem_banco.write_text("MODO_NUVEM=1\n", encoding="utf-8")
    assert com_configuracoes.main([str(sem_banco), "qualquer.py"]) == 1
    assert com_configuracoes.main([str(sem_banco), "restaurar_backup.py", "--aqui"]) == 1
    assert com_configuracoes.main([str(tmp_path / "nao_existe"), "exportar_ar.py"]) == 1
    saida = capsys.readouterr().out
    assert saida.count("Nada foi mudado") == 3 and "DATABASE_URL" in saida


# --- dados de uma marca, LGPD (sdr-servidor-6) --------------------------------------------------------------------

def test_exportar_marca_no_sistema_no_ar_roda_no_servidor_e_traz_o_arquivo(tmp_path, monkeypatch, capsys):
    import exportar_ar
    import migrar_ar

    _computador(tmp_path, monkeypatch)
    chamadas = _ssh_de_mentira(monkeypatch)
    monkeypatch.setattr(exportar_ar, "PASTA", tmp_path / "exportacoes")
    monkeypatch.setattr(migrar_ar, "endereco", _nao_pode)  # nem o supabase.txt nem o de teste são abertos

    assert exportar_ar.main(["grupo-certy", "--nuvem"]) == 0
    ssh, scp = chamadas
    assert Path(ssh[0]).stem == "ssh" and "-t" in ssh
    assert ssh[-2:] == [f"root@{IP}", "bash /opt/prospeccao/servidor/dados_da_marca.sh exportar grupo-certy"]
    arquivo = exportar_ar.arquivo_de("grupo-certy")
    assert Path(scp[0]).stem == "scp" and scp[-2:] == [
        f"root@{IP}:/opt/prospeccao/dados/exportacoes/{arquivo.name}", str(arquivo)]
    assert "Arquivo trazido para este computador" in capsys.readouterr().out


def test_apagar_marca_no_sistema_no_ar_roda_no_servidor(tmp_path, monkeypatch):
    import apagar_ar

    _computador(tmp_path, monkeypatch)
    chamadas = _ssh_de_mentira(monkeypatch)
    assert apagar_ar.main(["grupo-certy", "--nuvem"], perguntar=_nao_pode) == 0  # as perguntas vêm do servidor
    assert chamadas[0][-1] == "bash /opt/prospeccao/servidor/dados_da_marca.sh apagar grupo-certy"
    assert apagar_ar.main(["ms", "--nuvem"]) == 1 and len(chamadas) == 1  # a AR MS continua protegida aqui


def test_marca_com_apelido_estranho_nem_entra_no_servidor(tmp_path, monkeypatch, capsys):
    import exportar_ar

    _computador(tmp_path, monkeypatch)
    monkeypatch.setattr(subprocess, "run", _nao_pode)
    assert exportar_ar.main(["grupo;certy", "--nuvem"]) == 1
    assert "Apelido de marca inválido" in capsys.readouterr().out


def test_no_servidor_a_marca_usa_o_banco_das_configuracoes(monkeypatch):
    import exportar_ar
    import migrar_ar

    monkeypatch.setenv("DATABASE_URL", "postgresql://prospeccao:x@127.0.0.1:5432/prospeccao")
    monkeypatch.setattr(migrar_ar, "endereco", _nao_pode)
    assert exportar_ar._banco(["grupo-certy", "--nuvem", "--aqui"]) == "postgresql://prospeccao:x@127.0.0.1:5432/prospeccao"


def test_migrar_ar_nao_grava_mais_no_supabase_antigo(monkeypatch, capsys):
    import migrar_ar

    assert "nuvem" not in migrar_ar.ARQUIVOS  # até 04/12/2026: "nuvem" = dados/supabase.txt
    monkeypatch.setattr(migrar_ar, "endereco", _nao_pode)
    assert migrar_ar.main(["aplicar", "--nuvem"]) == 1
    assert "só roda no banco de TESTE" in capsys.readouterr().out


def test_roteiro_da_marca_no_servidor():
    roteiro = (SERVIDOR / "dados_da_marca.sh").read_text(encoding="utf-8")
    assert 'if [ "$ACAO" != exportar ] && [ "$ACAO" != apagar ]' in roteiro
    assert "^[a-z0-9][a-z0-9-]*$" in roteiro and "[ ! -t 0 ]" in roteiro
    assert "runuser -u prospeccao" in roteiro and '"${ACAO}_ar.py"' in roteiro and '"$APELIDO" --nuvem --aqui' in roteiro
    for bat in ("exportar_ar.bat", "apagar_ar.bat"):
        assert "2 = sistema na INTERNET (entra no servidor)" in (RAIZ / bat).read_text(encoding="utf-8")


# --- listas de empresas (sdr-servidor-8) --------------------------------------------------------------------------

def test_lista_grande_entra_pela_tela_no_servidor(monkeypatch):
    from app import config
    from app.rotas import admin

    cinco_mb = 5 * 1024 * 1024
    monkeypatch.setattr(config, "NA_NUVEM", True)  # MODO_NUVEM=1 no servidor
    monkeypatch.delenv("VERCEL", raising=False)
    assert admin._maximo_da_lista() > cinco_mb  # até 04/12/2026: 4 MB (o limite da Vercel) também no servidor
    monkeypatch.setenv("VERCEL", "1")
    assert 0 < admin._maximo_da_lista() < cinco_mb
    monkeypatch.delenv("VERCEL")
    monkeypatch.setattr(config, "NA_NUVEM", False)
    assert admin._maximo_da_lista() == 0  # no computador, sem limite


def test_importar_lista_do_computador_nao_mexe_no_sistema_no_ar(tmp_path, monkeypatch, capsys):
    import fazer_backup
    import importar_lista
    from app import bases_importadas

    antigo = tmp_path / "supabase.txt"
    antigo.write_text(f"DATABASE_URL={ANTIGO}\n", encoding="utf-8")
    monkeypatch.setattr(fazer_backup, "ARQUIVO_SUPABASE", antigo)
    monkeypatch.setattr(bases_importadas, "importar", _nao_pode)
    monkeypatch.setattr(sys, "argv", ["importar_lista.py", str(tmp_path / "lista.xlsx"), "Lista grande"])
    assert importar_lista.main() == 1
    saida = capsys.readouterr().out
    assert "Configurações > Integrações > Listas de empresas" in saida and "50 MB" in saida and "Nada foi feito" in saida


# --- publicação: Caddyfile conferido antes e erro quando o site não volta (sdr-servidor-10) -----------------------

def _bash() -> str:
    bash = next((b for b in (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash") or "") if b and Path(b).is_file()),
                "")
    if not bash:
        pytest.skip("sem bash neste computador")
    return bash


def test_instalar_sistema_recusa_endereco_estranho_antes_de_mexer_em_etc(tmp_path):
    """Roda só o começo do roteiro (antes da primeira linha que olha /etc): nada é instalado, nem num servidor."""
    roteiro = (SERVIDOR / "instalar_sistema.sh").read_text(encoding="utf-8")
    corte = roteiro.index("[ -s /etc/prospeccao/senha_postgres ]")
    codigo = [linha for linha in roteiro[:corte].splitlines() if linha.strip() and not linha.lstrip().startswith("#")]
    assert any("Endereço inválido" in linha for linha in codigo) and not any("/etc" in linha for linha in codigo)
    comeco = tmp_path / "comeco.sh"
    comeco.write_bytes(roteiro[:corte].encode("utf-8"))
    bash = _bash()

    def rodar(*enderecos):
        return subprocess.run([bash, str(comeco), *enderecos], capture_output=True, text=True, encoding="utf-8")

    for ruins in (["https://sistema.exemplo.com.br"], ["sistema.exemplo.com.br/"],
                  ["sistema.exemplo.com.br", "antigo.exemplo.com.br/x"], ["sistema.exemplo.com.br", "a b"]):
        r = rodar(*ruins)
        assert r.returncode == 1 and "Endereço inválido" in r.stdout and "Nada foi mudado" in r.stdout, ruins
    assert rodar("sistema.exemplo.com.br", "srv1.exemplo-hospedagem.cloud").returncode == 0


def test_instalar_sistema_nao_depende_do_umask_de_quem_chama(tmp_path):
    """21/12/2026: chamado com umask 077, o roteiro deixou o Caddyfile e as bibliotecas fechados para os serviços."""
    roteiro = (SERVIDOR / "instalar_sistema.sh").read_text(encoding="utf-8")
    comeco = tmp_path / "comeco.sh"
    comeco.write_bytes((roteiro[:roteiro.index("[ -s /etc/prospeccao/senha_postgres ]")] + "umask\n").encode("utf-8"))
    r = subprocess.run([_bash(), "-c", 'umask 077; umask; bash "$0" sistema.exemplo.com.br', comeco.as_posix()],
                       capture_output=True, text=True, encoding="utf-8")
    assert (r.returncode, r.stdout.split()) == (0, ["0077", "0022"]), r.stderr


def test_instalar_sistema_confere_o_caddyfile_novo_antes_de_trocar():
    roteiro = (SERVIDOR / "instalar_sistema.sh").read_text(encoding="utf-8")
    assert not re.search(r">>?\s*/etc/caddy/Caddyfile\s*$", roteiro, re.M)  # nada grava direto no do ar
    # quem confere é o usuário que lê o do ar (21/12/2026: o root lia um arquivo que o Caddy não conseguia abrir)
    validar = roteiro.index("\nsudo -u caddy caddy validate --config /etc/caddy/Caddyfile.novo")
    assert roteiro.count("caddy validate --") == 1
    trocar = roteiro.index("mv -f /etc/caddy/Caddyfile.novo /etc/caddy/Caddyfile")
    assert roteiro.index("> /etc/caddy/Caddyfile.novo") < validar < trocar < roteiro.index("systemctl reload caddy")
    erro = roteiro.index('if [ "$CADDY_OK" = 0 ]; then')
    assert validar < erro < trocar and "exit 1" in roteiro[erro:trocar]
    # o registro volta para o Caddy antes da conferência (senão ela falharia por ele) e, assim, mesmo com erro
    assert roteiro.index("chown -R caddy:caddy /var/log/caddy") < validar


def test_instalar_sistema_termina_com_erro_se_o_site_nao_voltar():
    roteiro = (SERVIDOR / "instalar_sistema.sh").read_text(encoding="utf-8")
    assert "SITE_OK=0" in roteiro
    final = roteiro[roteiro.index('if [ "$SITE_OK" = 0 ]; then'):]
    assert "exit 1" in final and "/root/prospeccao-anterior" in final and "rsync -a --delete" in final
    assert final.index("exit 1") < final.index('echo "Pronto."')
    assert roteiro.rstrip().endswith('echo "Pronto."')


# --- atualização diária fora da janela das cópias (infra-3) -------------------------------------------------------

def test_atualizacao_diaria_sai_do_horario_das_copias():
    roteiro = (SERVIDOR / "instalar_servidor.sh").read_text(encoding="utf-8")
    dropin = roteiro[roteiro.index("/etc/systemd/system/apt-daily-upgrade.timer.d/ms.conf <<'EOF'"):]
    dropin = dropin[:dropin.index("\nEOF\n")]
    linhas = dropin.splitlines()[1:]
    assert linhas == ["[Timer]", "OnCalendar=", "OnCalendar=*-*-* 05:00", "RandomizedDelaySec=30min"]
    assert "systemctl daemon-reload" in roteiro[roteiro.index("apt-daily-upgrade.timer.d/ms.conf"):]
    # 05:00 + até 30 min: longe do teste das licenças (04:40) e das cópias (06:10, 06:15 e 06:30)
    agenda = (RAIZ / "docs" / "manutencao-servidor.md").read_text(encoding="utf-8")
    linha = next(l for l in agenda.splitlines() if "apt-daily-upgrade.timer" in l and l.startswith("|"))
    assert "05:00" in linha and "reinicia na hora o banco" in linha and "sem reiniciar |" not in linha
    assert "sem reiniciar);" not in (SERVIDOR / "ms_manutencao.py").read_text(encoding="utf-8")


# --- vigia do GitHub (sdr-servidor-13, infra-1) ---------------------------------------------------------------------

def test_vigia_fora_dos_minutos_cheios_e_sem_falar_em_repositorio_privado():
    vigia = (RAIZ / ".github" / "workflows" / "vigia.yml").read_text(encoding="utf-8")
    assert "privado" not in vigia and "60 dias" in vigia
    crons = re.findall(r'cron: "([^"]+)"', vigia)
    assert crons
    for cron in crons:
        minutos = cron.split()[0]
        assert "*" not in minutos and not {int(m) for m in minutos.split(",")} & {0, 15, 30, 45}, cron
    manual = (RAIZ / "docs" / "manutencao-servidor.md").read_text(encoding="utf-8")
    assert "60 dias" in manual and "gh workflow enable vigia.yml" in manual


# --- repositório público: sem e-mails reais, endereço do Apps Script nem IP (sdr-servidor-12) ---------------------

# Domínios de exemplo (os das telas e dos manuais) e os dois endereços da própria MS que são públicos por natureza: o
# remetente das campanhas e o contato exigido pela política do OpenStreetMap.
DOMINIOS_DE_EXEMPLO = ("exemplo.com.br", "exemplo.com", "example.com", "example.org", "example.net", "teste.com.br",
                       "empresa.com.br", "suaempresa.com.br", "escritorio.com.br", "x.com.br")
ENDERECOS_DA_MS = {"contato@mscertificados.com.br", "parcerias@mscertificados.com.br"}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")


def _arquivos_do_git() -> list[tuple[str, str]]:
    """(caminho, texto) dos arquivos de texto do repositório, fora de testes/ (os testes usam domínios inventados)."""
    try:
        r = subprocess.run(["git", "ls-files", "-z"], cwd=RAIZ, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("sem git neste computador")
    if r.returncode != 0:
        pytest.skip("fora de um repositório git")
    arquivos = []
    for nome in r.stdout.decode("utf-8").split("\0"):
        if not nome or nome.startswith("testes/") or not (RAIZ / nome).is_file():
            continue
        dados = (RAIZ / nome).read_bytes()
        if b"\0" in dados:
            continue  # imagem, PDF...
        try:
            arquivos.append((nome, dados.decode("utf-8")))
        except UnicodeDecodeError:
            continue
    assert len(arquivos) > 100
    return arquivos


def test_repositorio_sem_emails_reais():
    achados = []
    for nome, texto in _arquivos_do_git():
        for m in EMAIL.finditer(texto):
            endereco, dominio = m.group(0).lower(), m.group(1).lower()
            if endereco in ENDERECOS_DA_MS or any(dominio == d or dominio.endswith("." + d) for d in DOMINIOS_DE_EXEMPLO):
                continue
            achados.append(f"{nome}: {endereco}")
    assert not achados, "e-mail fora dos domínios de exemplo (use exemplo.com.br): " + ", ".join(achados[:20])


def test_repositorio_sem_endereco_do_apps_script_nem_ip_de_servidor():
    achados = []
    for nome, texto in _arquivos_do_git():
        if re.search(r"script\.google\.com/(?:home/)?projects/[A-Za-z0-9_-]{20,}", texto) or re.search(
                r"script\.google\.com/macros/s/[A-Za-z0-9_-]{20,}", texto):
            achados.append(f"{nome}: endereço do projeto do Apps Script")
        for m in re.finditer(r"(?<![\w.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\w.])", texto):
            try:
                ip = ipaddress.ip_address(m.group(0))
            except ValueError:
                continue
            documentacao = any(ip in ipaddress.ip_network(r) for r in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24"))
            if ip.is_global and not documentacao:
                achados.append(f"{nome}: IP {m.group(0)}")
    assert not achados, "use marcadores (<IP do servidor>...) e deixe o valor na ficha da pasta pai: " + ", ".join(achados)
