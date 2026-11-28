"""Aviso de fora do servidor (servidor/aviso_google.gs, 28/11/2026): o Apps Script que roda no Google e avisa quando o
sistema inteiro fica fora do ar. Testado com o Node, com o Google de mentira (nada sai daqui)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

AVISO = Path(__file__).resolve().parent.parent / "servidor" / "aviso_google.gs"

# Roda o .gs num "Google de mentira" e devolve, passo a passo, os e-mails e o estado guardado.
SIMULACAO = r"""
const fs = require("fs"), vm = require("vm");
let agora = Date.parse("2026-11-29T15:00:00Z");
class DataFalsa extends Date {
  constructor(...a) { if (a.length) { super(...a); } else { super(agora); } }
  static now() { return agora; }
}
const propriedades = {}, enviados = [], gatilhos = [];
let respostas = [], esperas = 0, buscas = 0;
const google = {
  Date: DataFalsa, JSON, Math, String,
  PropertiesService: {getScriptProperties: () => ({
    getProperty: k => (k in propriedades ? propriedades[k] : null),
    setProperty: (k, v) => { propriedades[k] = v; },
    deleteProperty: k => { delete propriedades[k]; }})},
  UrlFetchApp: {fetch: (url, opcoes) => {
    if (!opcoes.validateHttpsCertificates) throw new Error("o cadeado precisa ser conferido");
    buscas += 1;
    const r = respostas.shift();
    if (r === "cai") throw new Error("Timeout: " + url);
    return {getResponseCode: () => r};
  }},
  MailApp: {sendEmail: (para, assunto, texto) => enviados.push({para, assunto, texto})},
  Session: {getEffectiveUser: () => ({getEmail: () => "dona@exemplo.com.br"})},
  Utilities: {sleep: ms => { esperas += ms; },
              formatDate: (d, fuso, formato) => fuso + " " +
                new Date(d.getTime() - 3 * 3600e3).toISOString().slice(5, 16).replace("T", " ")},
  ScriptApp: {
    getProjectTriggers: () => gatilhos.slice(),
    deleteTrigger: g => { gatilhos.splice(gatilhos.indexOf(g), 1); },
    newTrigger: nome => ({timeBased: () => ({everyMinutes: m => ({create: () => {
      const g = {getHandlerFunction: () => nome, minutos: m}; gatilhos.push(g); return g; }})})})},
};
vm.createContext(google);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), google);
const passos = [];
function passo(nome, minutos, lista, funcao) {
  agora += minutos * 60000;
  respostas = lista.slice();
  buscas = 0;
  const antes = enviados.length;
  vm.runInContext(funcao + "()", google);
  passos.push({nome, emails: enviados.slice(antes), estado: JSON.parse(propriedades.estado || "{}"), buscas,
               sobrou: respostas.length, gatilhos: gatilhos.map(g => [g.getHandlerFunction(), g.minutos])});
}
passo("instalar", 0, [200], "instalar");
passo("instalar_de_novo", 1, [200], "instalar");
passo("ok", 4, [200], "conferir");
passo("piscou", 5, ["cai", 200], "conferir");
passo("caiu_1", 5, ["cai", "cai"], "conferir");
passo("caiu_2", 5, [502], "conferir");
passo("caiu_3", 5, [502], "conferir");
passo("lembrete", 180, [502], "conferir");
passo("voltou", 10, [200], "conferir");
passo("testar", 5, [200], "testar");
passo("desligar", 1, [], "desligar");
console.log(JSON.stringify({passos, esperas}));
"""


@pytest.fixture(scope="module")
def simulacao(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("sem Node neste computador")
    roteiro = tmp_path_factory.mktemp("aviso") / "simular.js"
    roteiro.write_text(SIMULACAO, encoding="utf-8")
    r = subprocess.run([node, str(roteiro), str(AVISO)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    dados = json.loads(r.stdout)
    return {p["nome"]: p for p in dados["passos"]}, dados["esperas"]


def test_instalar_liga_um_agendamento_so_e_manda_o_email_de_confirmacao(simulacao):
    passos, _ = simulacao
    assert passos["instalar"]["gatilhos"] == [["conferir", 5]]
    assert passos["instalar_de_novo"]["gatilhos"] == [["conferir", 5]]  # instalar de novo não duplica
    email = passos["instalar"]["emails"][0]
    assert email["para"] == "dona@exemplo.com.br" and email["assunto"] == "Aviso do servidor ligado: sistema.mscertificados.com.br"
    assert "respondeu normalmente" in email["texto"] and "a cada 5 minutos" in email["texto"]


def test_queda_de_segundos_nao_avisa(simulacao):
    passos, esperas = simulacao
    assert passos["ok"]["emails"] == [] and passos["ok"]["estado"]["falhas"] == 0
    assert passos["piscou"]["emails"] == [] and passos["piscou"]["estado"]["falhas"] == 0  # caiu e voltou em 20 s
    assert esperas >= 20000


def test_fora_do_ar_avisa_na_segunda_conferencia_lembra_e_avisa_que_voltou(simulacao):
    passos, _ = simulacao
    assert passos["caiu_1"]["emails"] == [] and passos["caiu_1"]["estado"]["falhas"] == 1
    assert passos["caiu_1"]["buscas"] == 2  # a primeira falha tenta de novo 20 segundos depois
    # Já fora do ar, uma tentativa por conferência (o Google limita o tempo de execução por dia).
    assert passos["caiu_2"]["buscas"] == passos["caiu_3"]["buscas"] == passos["lembrete"]["buscas"] == 1
    aviso = passos["caiu_2"]["emails"]
    assert len(aviso) == 1 and aviso[0]["assunto"] == "⚠️ Sistema fora do ar: sistema.mscertificados.com.br"
    texto = aviso[0]["texto"]
    assert "não responde desde America/Sao_Paulo 11-29 12:15" in texto  # a 1ª falha, na hora de Brasília
    assert "a última resposta foi America/Sao_Paulo 11-29 12:10" in texto and "erro 502" in texto
    assert "hpanel.hostinger.com" in texto and "Assinador" in texto and "Claude" in texto
    assert passos["caiu_3"]["emails"] == []  # não repete a cada 5 minutos
    lembrete = passos["lembrete"]["emails"]
    assert len(lembrete) == 1 and lembrete[0]["assunto"].startswith("⚠️ Continua fora do ar")
    voltou = passos["voltou"]["emails"]
    assert len(voltou) == 1 and voltou[0]["assunto"] == "✅ Sistema de volta: sistema.mscertificados.com.br"
    assert "cerca de 3 h 20 min" in voltou[0]["texto"]
    assert passos["voltou"]["estado"] == {"falhas": 0, "ultimoOk": "2026-11-29T18:35:00.000Z"}


def test_teste_e_desligar(simulacao):
    passos, _ = simulacao
    assert passos["testar"]["emails"][0]["assunto"].startswith("[TESTE]")
    assert passos["desligar"]["gatilhos"] == []
    assert all(p["sobrou"] == 0 for p in passos.values())  # cada conferência usou as respostas esperadas
