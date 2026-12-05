"""Migração para o servidor da Hostinger (docs/migracao-hostinger.md, opção B do plano de 17/11/2026): as ferramentas
que rodam no computador da MS e no servidor, testadas aqui sem internet e sem servidor."""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
SERVIDOR = RAIZ / "servidor"


def _modulo(caminho: str, nome: str):
    spec = importlib.util.spec_from_file_location(nome, RAIZ / caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture()
def preparar():
    return _modulo("servidor/pc/preparar_migracao.py", "preparar_migracao")


def test_endereco_do_supabase_vai_para_o_modo_sessao(preparar):
    url = preparar.endereco_sessao(
        '"postgresql://postgres.abc:s%40nha@aws-0-sa-east-1.pooler.supabase.com:6543/postgres?pgbouncer=true"')
    assert url == "postgresql://postgres.abc:s%40nha@aws-0-sa-east-1.pooler.supabase.com:5432/postgres?sslmode=require"
    assert preparar.endereco_sessao("postgresql+psycopg://u:p@h.com:6543/postgres").startswith("postgresql://u:p@h.com:5432/")
    with pytest.raises(ValueError):
        preparar.endereco_sessao("sqlite:///dados/banco.db")


def test_linhas_do_arquivo_de_configuracao_do_servidor(preparar):
    assert preparar.linha_de_ambiente("A", "abc-123_=/+") == "A=abc-123_=/+"
    assert preparar.linha_de_ambiente("B", "MS Certificados <a@b.com>") == "B='MS Certificados <a@b.com>'"
    assert preparar.linha_de_ambiente("C", "it's \"x\"") == 'C="it\'s \\"x\\""'


def _computador_de_mentira(raiz: Path, com_agendador: bool = True) -> None:
    dados = raiz / "dados"
    dados.mkdir()
    (dados / "chave_sessao.txt").write_text("sessao-123\n", encoding="utf-8")
    (dados / "chave_criptografia.txt").write_text("cripto-456=\n", encoding="utf-8")
    if com_agendador:
        (dados / "agendador.txt").write_text("# NAO compartilhar\nSITE=https://antigo.vercel.app\nCRON_SECRET=cron-789\n"
                                             "WHATSAPP_PONTE_TOKEN=ponte-000\n", encoding="utf-8")
    (dados / "supabase.txt").write_text("DATABASE_URL=postgresql://postgres.ref:segredo@pooler.supabase.com:6543/postgres\n",
                                        encoding="utf-8")
    (dados / "senha_backup.txt").write_text("senha-das-copias\n", encoding="utf-8")
    (raiz / ".env").write_text("IA_MODELO=claude-x\nANTHROPIC_API_KEY=nao-levar\nOSM_CONTATO=a@b.com\n", encoding="utf-8")


def test_configuracoes_saem_deste_computador_e_nao_levam_a_ia(preparar, tmp_path, monkeypatch):
    _computador_de_mentira(tmp_path)
    monkeypatch.setattr(preparar, "RAIZ", tmp_path)
    monkeypatch.setattr(preparar, "DADOS", tmp_path / "dados")
    valores, faltou = preparar.configuracoes("srv1.hstgr.cloud")
    assert faltou == []
    assert valores["SECRET_KEY"] == "sessao-123" and valores["CHAVE_CRIPTOGRAFIA"] == "cripto-456="
    assert valores["CRON_SECRET"] == "cron-789" and valores["WHATSAPP_PONTE_TOKEN"] == "ponte-000"
    assert valores["AMBIENTE"] == "producao" and valores["IA_MODELO"] == "claude-x" and valores["OSM_CONTATO"] == "a@b.com"
    assert "ANTHROPIC_API_KEY" not in valores  # a IA não está ligada na nuvem (decisão da Maria): não liga no servidor
    assert valores["URL_PUBLICA"] == "https://srv1.hstgr.cloud" and valores["MODO_NUVEM"] == "1"


def test_preparar_grava_os_arquivos_e_so_mostra_nomes(preparar, tmp_path, monkeypatch, capsys):
    _computador_de_mentira(tmp_path)
    monkeypatch.setattr(preparar, "RAIZ", tmp_path)
    monkeypatch.setattr(preparar, "DADOS", tmp_path / "dados")
    monkeypatch.setattr(preparar, "SAIDA", tmp_path / "dados" / "migracao")
    monkeypatch.setattr("sys.argv", ["preparar_migracao.py", "https://srv1.hstgr.cloud/"])
    assert preparar.main() == 0
    saida = tmp_path / "dados" / "migracao"
    base = (saida / "ambiente.base").read_text(encoding="utf-8")
    assert "SECRET_KEY=sessao-123" in base and "URL_PUBLICA=https://srv1.hstgr.cloud" in base and "\r" not in base
    assert "PROSPECCAO_TOKEN=ponte-000" in (saida / "wl_ambiente").read_text(encoding="utf-8")
    assert ":5432/postgres?sslmode=require" in (saida / "supabase_sessao.url").read_text(encoding="utf-8")
    assert (saida / "senha_backup.txt").read_text(encoding="utf-8").strip() == "senha-das-copias"
    mostrado = capsys.readouterr().out
    for segredo in ("sessao-123", "cripto-456", "cron-789", "ponte-000", "segredo", "senha-das-copias"):
        assert segredo not in mostrado


def test_preparar_para_se_faltar_chave(preparar, tmp_path, monkeypatch):
    _computador_de_mentira(tmp_path, com_agendador=False)
    monkeypatch.setattr(preparar, "RAIZ", tmp_path)
    monkeypatch.setattr(preparar, "DADOS", tmp_path / "dados")
    monkeypatch.setattr(preparar, "SAIDA", tmp_path / "dados" / "migracao")
    monkeypatch.setattr("sys.argv", ["preparar_migracao.py", "srv1.hstgr.cloud"])
    assert preparar.main() == 1
    assert not (tmp_path / "dados" / "migracao").exists()


def test_conferencia_das_contagens():
    conferir = _modulo("servidor/conferir_contagens.py", "conferir_contagens")
    assert conferir.comparar({"leads": 10, "tarefas": 5}, {"leads": 10, "tarefas": 5}) == []
    assert conferir.comparar({"leads": 10, "tarefas": 5}, {"leads": 9, "extra": 1}) == [
        "extra: só existe no destino", "leads: origem 10 x destino 9", "tarefas: falta no destino"]


def test_backup_acha_o_banco_do_servidor(monkeypatch, tmp_path):
    import fazer_backup

    monkeypatch.setattr(fazer_backup, "ARQUIVO_SUPABASE", tmp_path / "nao_existe.txt")
    monkeypatch.setenv("DATABASE_URL", "postgresql://prospeccao:x@127.0.0.1:5432/prospeccao")
    assert fazer_backup.endereco_da_nuvem() == "postgresql+psycopg://prospeccao:x@127.0.0.1:5432/prospeccao"
    monkeypatch.setenv("DATABASE_URL", "sqlite:///dados/banco.db")  # o banco local nunca vira "banco da nuvem"
    assert fazer_backup.endereco_da_nuvem() == ""


def test_copias_baixadas_ficam_so_as_mais_novas(tmp_path):
    baixar = _modulo("servidor/pc/baixar_copias.py", "baixar_copias")
    for dia in range(1, 21):
        (tmp_path / f"nuvem_2026-11-{dia:02d}.db.cripto").write_text("x", encoding="utf-8")
    (tmp_path / "whatsapp_2026-11-01.db.cripto").write_text("x", encoding="utf-8")
    baixar.limpar(tmp_path, "nuvem_")
    restantes = sorted(a.name for a in tmp_path.glob("nuvem_*"))
    assert len(restantes) == baixar.FICAM and restantes[0] == "nuvem_2026-11-07.db.cripto"
    assert (tmp_path / "whatsapp_2026-11-01.db.cripto").exists()  # cada sistema limpa só as suas


def _servidor_de_mentira(monkeypatch, baixar, no_servidor: dict[str, list[str]],
                         conteudo: dict[str, str] | None = None) -> list[list[str]]:
    """Troca o ssh (lista as cópias de no_servidor com o prefixo pedido e o tamanho: "bytes caminho"; a marca das cópias
    fora do servidor só é anotada) e o scp (grava no destino o conteúdo da cópia: "copia", ou o de `conteudo`). Devolve
    os comandos."""
    comandos, conteudo = [], conteudo or {}

    def rodar(comando, **_):
        comandos.append(comando)
        if Path(comando[0]).stem == "ssh":
            if "ls -1t" not in comando[-1]:  # a marca no servidor (baixar_copias.MARCA_NO_SERVIDOR)
                return subprocess.CompletedProcess(comando, 0, "", "")
            pasta = next(p for p in no_servidor if f"ls -1t {p}/" in comando[-1])
            nomes = [n for n in no_servidor[pasta] if f"ls -1t {pasta}/{n.split('_', 1)[0]}_*" in comando[-1]]
            return subprocess.CompletedProcess(comando, 0, "".join(
                f"{len(conteudo.get(n, 'copia').encode())} {pasta}/{n}\n" for n in nomes), "")
        Path(comando[-1]).write_text(conteudo.get(comando[-2].rsplit("/", 1)[-1], "copia"), encoding="utf-8")
        return subprocess.CompletedProcess(comando, 0, "", "")

    monkeypatch.setattr(baixar.subprocess, "run", rodar)
    return comandos


def test_copias_ficam_nesta_pasta_e_no_drive_sem_baixar_o_que_o_drive_ja_tem(monkeypatch, tmp_path):
    """02/12/2026: o computador que baixa as cópias não tem as pastas whatsapp-leads e assinador-ms com o código. As
    cópias ficam em dados/backups (nunca numa pasta ao lado, que o enviar_codigo.sh mandaria para o servidor) e no
    Drive em "Backup Sistema MS", como no computador da MS."""
    baixar = _modulo("servidor/pc/baixar_copias.py", "baixar_copias_drive")
    raiz, drive = tmp_path / "prospeccao-parceiros", tmp_path / "Meu Drive" / "Backup Sistema MS"
    (raiz / "dados").mkdir(parents=True)
    (raiz / "dados" / "agendador.txt").write_text("SERVIDOR_IP=10.0.0.1\n", encoding="utf-8")
    (drive / "Prospeccao").mkdir(parents=True)
    (drive / "Prospeccao" / "nuvem_2026-12-01.db.cripto").write_text("ja estava", encoding="utf-8")
    comandos = _servidor_de_mentira(monkeypatch, baixar, {
        "/opt/prospeccao/dados/backups": ["nuvem_2026-12-02.db.cripto", "nuvem_2026-12-01.db.cripto"],
        "/opt/whatsapp-leads/dados/backups": ["whatsapp_2026-12-02.db.cripto"],
        "/var/backups/assinador-licencas": ["licencas_2026-12-02_061500.cripto"]},
        conteudo={"nuvem_2026-12-01.db.cripto": "ja estava"})  # o Drive tem a de 01/12 inteira (o mesmo tamanho)
    monkeypatch.setattr(baixar, "RAIZ", raiz)
    monkeypatch.setattr(baixar, "pasta_do_drive", lambda: drive)

    assert baixar.main(["--ultimas", "14"]) == 0
    copias = raiz / "dados" / "backups"
    assert (copias / "nuvem_2026-12-02.db.cripto").is_file()
    assert not (copias / "nuvem_2026-12-01.db.cripto").exists()  # já estava no Drive: não baixa de novo
    assert (copias / "whatsapp-leads" / "whatsapp_2026-12-02.db.cripto").is_file()
    assert (copias / "assinador-licencas" / "licencas_2026-12-02_061500.cripto").is_file()
    for pasta, nome in (("Prospeccao", "nuvem_2026-12-02.db.cripto"), ("WhatsApp Leads", "whatsapp_2026-12-02.db.cripto"),
                        ("Assinador Licencas", "licencas_2026-12-02_061500.cripto")):
        assert (drive / pasta / nome).read_text(encoding="utf-8") == "copia"
    assert (drive / "Prospeccao" / "nuvem_2026-12-01.db.cripto").read_text(encoding="utf-8") == "ja estava"
    assert sorted(a.name for a in tmp_path.iterdir()) == ["Meu Drive", "prospeccao-parceiros"]  # nada ao lado
    # uma lista por sistema (e a das chaves do servidor); o último ssh grava a marca no servidor
    listas = [c[-1] for c in comandos if Path(c[0]).stem == "ssh" and "ls -1t" in c[-1]]
    assert len(listas) == len(baixar.SISTEMAS) and all(lista.endswith("| head -14") for lista in listas)
    assert len([c for c in comandos if Path(c[0]).stem == "scp"]) == 3
    assert comandos[-1][-1].endswith(f"touch {baixar.MARCA_NO_SERVIDOR}")  # o servidor fica sabendo

    comandos.clear()  # de novo: nada a baixar nem a copiar; sem --ultimas, as 3 mais novas
    assert baixar.main([]) == 0
    assert [c[-1][-7:] for c in comandos if "ls -1t" in c[-1]] == ["head -3"] * len(baixar.SISTEMAS)
    assert not [c for c in comandos if Path(c[0]).stem == "scp"]


def test_sem_google_drive_as_copias_ficam_aqui_e_a_tarefa_tenta_de_novo(monkeypatch, tmp_path, capsys):
    baixar = _modulo("servidor/pc/baixar_copias.py", "baixar_copias_sem_drive")
    (tmp_path / "dados").mkdir()
    (tmp_path / "dados" / "agendador.txt").write_text("SERVIDOR_IP=10.0.0.1\n", encoding="utf-8")
    _servidor_de_mentira(monkeypatch, baixar, {"/opt/prospeccao/dados/backups": ["nuvem_2026-12-02.db.cripto"],
                                               "/opt/whatsapp-leads/dados/backups": [],
                                               "/var/backups/assinador-licencas": []})
    monkeypatch.setattr(baixar, "RAIZ", tmp_path)
    monkeypatch.setattr(baixar, "pasta_do_drive", lambda: None)
    assert baixar.main([]) == 1  # erro: o chamar_cron.ps1 tenta de novo em 2 horas
    assert (tmp_path / "dados" / "backups" / "nuvem_2026-12-02.db.cripto").is_file()
    assert "Google Drive" in capsys.readouterr().out


def test_tarefa_do_computador_so_chama_o_relogio_com_cron_secret():
    """Desde 02/12/2026 o computador que baixa as cópias não chama o relógio de reserva: o servidor chama sozinho e,
    como ele não se apresenta como o cron da Vercel, a reserva não seria dispensada (app/relogio.py)."""
    bruto = (SERVIDOR / "pc" / "chamar_cron_servidor.ps1").read_bytes()
    assert bruto.isascii()  # o PowerShell 5.1 lê arquivo sem BOM como ANSI
    texto = bruto.decode("ascii")
    guarda = texto.index('if (-not $cfg["SITE"] -or -not $cfg["CRON_SECRET"]) { exit }')
    assert texto.index("baixar_copias.py") < guarda < texto.index("Invoke-WebRequest")


def test_arquivos_do_servidor_com_fim_de_linha_do_linux_e_bash_valido():
    do_linux = [a for a in SERVIDOR.rglob("*") if a.is_file() and (
        a.suffix in (".sh", ".service", ".timer") or a.name.startswith("Caddyfile"))]
    assert len(do_linux) >= 14
    for arquivo in do_linux:
        assert b"\r\n" not in arquivo.read_bytes(), arquivo.name
    bash = next((b for b in (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash") or "") if b and Path(b).is_file()), "")
    if not bash:
        pytest.skip("sem bash neste computador")
    for script in SERVIDOR.rglob("*.sh"):
        r = subprocess.run([bash, "-n", str(script)], capture_output=True, text=True)
        assert r.returncode == 0, f"{script.name}: {r.stderr}"


def test_relogio_e_copias_do_servidor_apontam_para_o_lugar_certo():
    relogio = (SERVIDOR / "prospeccao-relogio.service").read_text(encoding="utf-8")
    assert "http://127.0.0.1:8001/api/cron" in relogio and "Bearer ${CRON_SECRET}" in relogio and "%" not in relogio
    site = (SERVIDOR / "prospeccao.service").read_text(encoding="utf-8")
    assert "api.index:app" in site and "--host 127.0.0.1" in site and "--proxy-headers" in site
    assert "__DOMINIO__" in (SERVIDOR / "Caddyfile.modelo").read_text(encoding="utf-8")
    # endereços antigos levam para o novo (18/11/2026: srv2170631.hstgr.cloud -> sistema.mscertificados.com.br)
    assert "__REDIRECIONAMENTOS__" in (SERVIDOR / "Caddyfile.modelo").read_text(encoding="utf-8")
    assert "redir https://%s{uri} 307" in (SERVIDOR / "instalar_sistema.sh").read_text(encoding="utf-8")
    instalar = (SERVIDOR / "instalar_sistema.sh").read_text(encoding="utf-8")
    assert "enable --now prospeccao-relogio" not in instalar.replace("systemctl enable --now prospeccao-relogio.timer)", "")
    assert "MODO_NUVEM=1" in instalar and "PP_PASTA_DADOS" in instalar


def test_roteiros_sem_quebra_de_linha_escrita_por_engano():
    """Um "\n" escrito no lugar da quebra de linha passa no bash -n, mas vira um argumento "n" (17/11/2026)."""
    import re

    for script in SERVIDOR.rglob("*.sh"):
        for numero, linha in enumerate(script.read_text(encoding="utf-8").splitlines(), 1):
            assert not re.search(r"\n\s+--", linha), f"{script.name}:{numero}"
