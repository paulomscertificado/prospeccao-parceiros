"""Conversas (24/12/2026): o texto, o arquivo e, na "Nova mensagem", o celular e o nome são de um contato só. Ao abrir outro,
ficam guardados e voltam com ele; o que saiu não volta, e o que não saiu não some. Roda o JavaScript inteiro de
templates/conversas.html no Node, numa página de mentira: cada passo é o que a pessoa faz."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"

PAGINA = r"""
const fs = require('fs');
const ler = arquivo => fs.readFileSync(arquivo, 'utf8').replace(/\r\n/g, '\n');
const html = ler(process.argv[2]), comum = ler(process.argv[3]);
const dados = { telefone_inicial: '', numero_inicial: 'n1', numero_em_uso: 'n1', "numeros|map(attribute='id')|list": ['n1', 'n2'],
                numeros: [{ id: 'n1', nome: 'Um' }, { id: 'n2', nome: 'Dois' }] };
const codigo = html.slice(html.indexOf('<script>') + 8, html.lastIndexOf('</script>'))
  .replace(/\{\{ (.+?)\|json \}\}/g, (_, nome) => JSON.stringify(dados[nome]));
if (/\{[{%]/.test(codigo)) throw new Error('a tela mudou: sobrou Jinja no JavaScript');
const inicio = comum.indexOf('async function postarJSON('), postarJSON = comum.slice(inicio, comum.indexOf('\n  }\n', inicio) + 5);

// ---- o navegador
const elementos = {}, relogio = [], janela = { getSelection: () => '', addEventListener: (tipo, f) => { janela[tipo] = f; } };
const el = id => elementos[id] = elementos[id] || {
  id, value: '', textContent: '', innerHTML: '', style: {}, dataset: {}, files: [], ouvintes: {}, disabled: false, hidden: false,
  scrollHeight: 0, scrollTop: 0, clientHeight: 0, parentElement: { style: {} }, classList: { toggle() {}, add() {}, remove() {} },
  querySelector: () => null, querySelectorAll: () => [], select() {}, focus() { doc.activeElement = this; },
  addEventListener(tipo, f) { (this.ouvintes[tipo] = this.ouvintes[tipo] || []).push(f); } };
const doc = { visibilityState: 'visible', activeElement: null, getElementById: id => id === 'contador-conversas' ? null : el(id),
  querySelectorAll: () => [], querySelector: () => ({ content: 'csrf' }), addEventListener() {} };
const dispara = (id, tipo, extra) => (el(id).ouvintes[tipo] || []).forEach(
  f => f({ preventDefault() {}, target: { closest: () => null }, ...extra }));

// ---- o servidor: responde às mensagens quando o teste manda
const FONES = { A: '81999990001', B: '81999990002', C: '81999990003', D: '81999990004' };
const letra = fone => (Object.entries(FONES).find(([, f]) => f === fone) || ['', fone])[0] || fone;
const enviados = [], esperando = [], conversas = []; let segura = false;
const situacao = { disponivel: true, conectado: true };
const responde = (corpo, status) => ({ ok: !status, status: status || 200, redirected: false, json: async () => corpo,
                                       text: async () => typeof corpo === 'string' ? corpo : '' });
async function fetch(url, opcoes) {
  if (url.startsWith('/conversas/api/lista')) return responde({ conversas: [], situacao, marca: 'l' });
  if (url.startsWith('/conversas/api/memoria/')) return responde('');
  if (url.startsWith('/conversas/api/conversa/')) {
    const telefone = url.split('/').pop().split('?')[0], numero = new URLSearchParams(url.split('?')[1]).get('numero');
    const corpo = responde({ telefone, telefone_formatado: telefone, nome: letra(telefone), numero, mensagens: [], enviando: [], situacao });
    return segura ? new Promise(ok => conversas.push(() => ok(corpo))) : corpo;
  }
  if (url.endsWith('/apagar-conversa')) {
    const corpo = responde({ apagadas: 1, ficaram: 0 });
    return segura ? new Promise(ok => conversas.push(() => ok(corpo))) : corpo;
  }
  const d = url.endsWith('arquivo') ? Object.fromEntries(opcoes.body.entries()) : JSON.parse(opcoes.body);
  enviados.push([letra(d.telefone), d.texto, d.arquivo ? d.arquivo.name : '', d.numero]);
  return new Promise(ok => esperando.push(erro => ok(erro ? responde({ erro }, 409) : responde({ ok: true, telefone: d.telefone, numero: d.numero }))));
}

const alertas = [], telas = [], pedidos = JSON.parse(process.argv[4]); let endereco = '';
const pagina = new Function('document', 'window', 'fetch', 'alert', 'confirm', 'aviso', 'history', 'setInterval', 'csrf',
  postarJSON + codigo + '\nreturn { abrir, atual: () => atual, nova: () => modoNovo, numero: () => numeroAtual };')(
  doc, janela, fetch, m => alertas.push(m), () => true, () => {}, { replaceState(a, b, url) { endereco = url; } }, f => relogio.push(f), () => 'csrf');

// ---- o que a pessoa faz
const passos = {
  abre(quem) { const [fone, numero] = quem.split(' pelo '); doc.activeElement = null; pagina.abrir(FONES[fone], numero || 'n1'); },
  nova() { dispara('nova', 'click'); },
  celular(quem) { el('novo-telefone').value = FONES[quem]; dispara('novo-telefone', 'input'); },
  nome(nome) { el('novo-nome').value = nome; },
  escreve(texto) { el('texto').focus(); el('texto').value = texto; dispara('texto', 'input'); },
  escolhe(nome) { el('arquivo').files = [new File(['x'], nome)]; dispara('arquivo', 'change'); },
  enter() { dispara('texto', 'keydown', { key: 'Enter' }); },
  saiu() { esperando.shift()(); },
  falhou() { esperando.shift()('sem conexão'); },
  usa(sugestao) { el('sugestao').textContent = sugestao; dispara('c-memoria', 'click', { target: { closest: () => ({ dataset: { usar: 'sugestao' } }) } }); },
  busca(texto) { el('busca').focus(); el('busca').value += texto; },
  pergunta_ao_balao(texto) {
    const caixa = el('pergunta'); caixa.closest = seletor => seletor === '.ag-painel' ? {} : null;
    caixa.focus(); caixa.value = texto; },
  muda_o_nome(texto) { dispara('editar-nome', 'click'); el('campo-nome').value = texto; },
  digita(texto) { doc.activeElement.value += texto; },
  apaga_a_conversa() { dispara('apagar-conversa', 'click'); },
  segura() { segura = true; },
  solta() { conversas.forEach(f => f()); },
  // o que está na tela: de quem é a caixa, o texto e o arquivo
  olha() { telas.push([pagina.nova() ? ['nova', letra(el('novo-telefone').value), el('novo-nome').value].filter(Boolean).join(' ') : letra(pagina.atual()),
    el('texto').value, el('arquivo-escolhido').hidden || !el('arquivo-nome').textContent ? '' : el('arquivo-nome').textContent]); },
  olha_o_botao() { telas.push(el('botao-enviar').disabled ? 'desligado' : 'ligado'); },
  olha_o_cursor() { telas.push([doc.activeElement.id, doc.activeElement.value]); },
  olha_o_alto() { telas.push(el('c-nome').textContent); },
  olha_o_numero() { telas.push(pagina.numero()); },
  olha_o_endereco() { telas.push(endereco); },
  clica_no_aviso(quem) { janela.abrirConversa(FONES[quem], 'n1'); },
  // o "Voltar": a página abre, o navegador devolve o que estava nos campos e só então avisa
  o_navegador_devolveu(texto) { el('texto').value = texto; el('novo-telefone').value = FONES.D; janela.pageshow({ persisted: false }); },
  sai_da_pagina() { let pergunta = false; janela.beforeunload({ preventDefault() { pergunta = true; } }); telas.push(pergunta); },
  rola(topo) { Object.assign(el('mensagens'), { scrollHeight: 1000, clientHeight: 400, scrollTop: +topo }); },
  abre_a_memoria() { dispara('c-memoria', 'click'); el('mensagens').clientHeight = 270; },
  olha_a_rolagem() { telas.push(el('mensagens').scrollTop); },
};
(async () => {
  for (const passo of pedidos) {
    const [nome, ...resto] = passo.split(' ');
    passos[nome](resto.join(' '));
    for (let i = 0; i < 6; i++) await new Promise(ok => setTimeout(ok));
  }
  console.log(JSON.stringify({ telas, enviados, alertas }));
})();
"""


@pytest.fixture(scope="module")
def tela(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("sem Node neste computador")
    roteiro = tmp_path_factory.mktemp("conversas") / "pagina.js"
    roteiro.write_text(PAGINA, encoding="utf-8")

    def rodar(*passos):
        r = subprocess.run([node, str(roteiro), str(APP / "templates" / "conversas.html"), str(APP / "static" / "app.js"),
                            json.dumps(passos)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert r.returncode == 0, r.stderr
        volta = json.loads(r.stdout)
        return volta["telas"], volta["enviados"], volta["alertas"]
    return rodar


# ---------------------------------------------------------------- trocar de contato
def test_o_que_se_escreve_para_um_contato_nao_vai_para_outro_e_volta_com_ele(tela):
    telas, enviados, _ = tela(
        "abre A", "escreve para A", "escolhe a.pdf", "abre B", "olha", "escreve para B", "nova", "olha",
        "celular C", "nome Carla", "escreve para C", "escolhe c.pdf", "abre A", "olha", "abre B", "olha", "nova", "olha")
    assert telas == [["B", "", ""], ["nova", "", ""], ["A", "para A", "a.pdf"], ["B", "para B", ""],
                     ["nova C Carla", "para C", "c.pdf"]] and enviados == []


def test_a_sugestao_em_que_ninguem_mexeu_nao_fica_na_caixa(tela):
    assert tela("abre A", "usa Oi, João!", "olha", "abre B", "abre A", "olha", "usa Oi, João!", "digita  Tudo bem?", "abre B",
                "abre A", "olha")[0] == [["A", "Oi, João!", ""], ["A", "", ""], ["A", "Oi, João! Tudo bem?", ""]]


def test_a_conversa_que_chega_atrasada_nao_entra_na_nova_mensagem(tela):
    assert tela("segura", "abre A", "nova", "solta", "olha_o_alto")[0] == ["Nova mensagem"]


# ---------------------------------------------------------------- com a mensagem ainda saindo
def test_o_enter_duas_vezes_manda_uma_mensagem_e_o_que_saiu_nao_volta(tela):
    telas, enviados, _ = tela("abre A", "escreve oi", "enter", "enter", "olha_o_botao", "saiu", "olha", "olha_o_botao",
                              "abre B", "abre A", "olha", "escreve outra", "enter", "saiu")
    assert telas == ["desligado", ["A", "", ""], "ligado", ["A", "", ""]] and [e[1] for e in enviados] == ["oi", "outra"]


def test_a_tela_fica_no_contato_que_a_pessoa_abriu(tela):
    abriu = ("abre A", "escreve para A", "escolhe a.pdf", "enter", "abre B", "escreve para B")
    assert tela(*abriu, "saiu", "olha", "abre A", "olha") == (
        [["B", "para B", ""], ["A", "", ""]], [["A", "para A", "a.pdf", "n1"]], [])
    telas, enviados, alertas = tela(*abriu, "falhou", "olha", "abre A", "olha", "enter")
    assert telas == [["B", "para B", ""], ["A", "para A", "a.pdf"]] and enviados == [["A", "para A", "a.pdf", "n1"]] * 2
    assert alertas == ["A mensagem para A não saiu: sem conexão"]


def test_a_mensagem_de_um_contato_nao_segura_a_de_outro(tela):
    telas, enviados, _ = tela(
        "abre A", "escreve para A", "escolhe grande.zip", "enter", "abre B", "olha_o_botao", "escreve para B", "enter",
        "abre A", "olha_o_botao", "enter", "saiu", "olha", "olha_o_botao", "saiu", "abre B", "olha")
    assert telas == ["ligado", "desligado", ["A", "", ""], "ligado", ["B", "", ""]]
    assert enviados == [["A", "para A", "grande.zip", "n1"], ["B", "para B", "", "n1"]]


@pytest.mark.parametrize("depois,sobra", [("oi tudo bem?", "tudo bem?"), ("outra coisa", "outra coisa"), ("oi", "")])
def test_o_que_se_escreve_enquanto_a_mensagem_sai_nao_some(tela, depois, sobra):
    """Na conversa, com outro contato aberto no meio e na mensagem nova, que abre a conversa dele com o rascunho que já havia."""
    escreveu = ("escreve oi", "enter", f"escreve {depois}")
    assert tela("abre A", *escreveu, "saiu", "olha")[0] == [["A", sobra, ""]]
    assert tela("abre A", *escreveu, "abre B", "saiu", "abre A", "olha")[0] == [["A", sobra, ""]]
    assert tela("abre C", "escreve rascunho", "nova", "celular C", *escreveu, "saiu", "olha", "nova", "olha")[0] == [
        ["C", f"rascunho\n{sobra}".strip(), ""], ["nova", "", ""]]
    assert tela("nova", "celular C", *escreveu, "nova", "celular D", "saiu", "abre C", "olha")[0] == [["C", sobra, ""]]
    assert tela("nova", "celular C", *escreveu, "abre C", "saiu", "olha", "nova", "olha")[0] == [["C", sobra, ""], ["nova", "", ""]]


@pytest.mark.parametrize("outra", [("nova", "celular D"), ("celular D",), ("abre A", "nova", "celular D")],
                         ids=["nova_de_novo", "trocou_o_celular", "passou_por_outra_conversa"])
def test_o_texto_e_o_arquivo_de_uma_nova_nao_vao_para_a_proxima(tela, outra):
    """O boleto de C ainda subia quando a pessoa começou a mensagem de D: só vai para D o que ela pôs para D, sem esperar."""
    comecou = ("nova", "celular C", "nome Carla", "escreve para C", "escolhe c.pdf", "enter", *outra)
    de_c, de_d = ["C", "para C", "c.pdf", "n1"], ["D", "para C", "", "n1"]
    telas, enviados, _ = tela(*comecou, "olha", "olha_o_botao", "saiu", "olha", "escreve para C", "enter", "saiu", "olha")
    assert telas == [["nova D", "", ""], "ligado", ["nova D", "", ""], ["D", "", ""]] and enviados == [de_c, de_d]
    telas, enviados, alertas = tela(*comecou, "escreve para C", "falhou", "olha", "enter")
    assert telas == [["nova D", "para C", ""]] and enviados == [de_c, de_d]
    assert alertas == ["A mensagem para Carla não saiu: sem conexão\n\nEra esta: para C\n📎 c.pdf"]


def test_a_nova_que_nao_saiu_volta_inteira(tela):
    telas, enviados, _ = tela("nova", "celular C", "escreve para C", "escolhe c.pdf", "enter", "abre A", "falhou", "nova", "olha", "enter")
    assert telas == [["nova C", "para C", "c.pdf"]] and enviados == [["C", "para C", "c.pdf", "n1"]] * 2


def test_a_sugestao_que_nao_saiu_volta_para_a_caixa(tela):
    telas, enviados, _ = tela("abre A", "usa Segue o boleto!", "escolhe a.pdf", "enter", "abre B", "falhou", "abre A", "olha")
    assert telas == [["A", "Segue o boleto!", "a.pdf"]] and enviados == [["A", "Segue o boleto!", "a.pdf", "n1"]]
    # ela viu o aviso ainda em A, foi a B e voltou para mandar de novo
    assert tela("abre A", "usa Segue o boleto!", "enter", "falhou", "sai_da_pagina", "abre B", "abre A", "olha", "sai_da_pagina")[0] == [
        True, ["A", "Segue o boleto!", ""], True]


def test_a_conversa_apagada_leva_o_que_estava_escrito_nela(tela):
    """Ficava guardado um texto que não aparece em lugar nenhum, e o navegador perguntava antes de sair da tela."""
    assert tela("abre A", "escreve teste", "apaga_a_conversa", "sai_da_pagina", "abre B", "olha")[0] == [False, ["B", "", ""]]
    # enquanto apagava, ela já escrevia para B
    assert tela("abre A", "escreve teste", "segura", "apaga_a_conversa", "abre B", "escreve para B", "solta", "olha", "abre A", "olha")[
        0] == [["B", "para B", ""], ["A", "", ""]]


def test_o_aviso_de_que_nao_saiu_diz_o_contato_certo(tela):
    """A internet caiu: a conversa de B nem chegou, e o alto da tela ainda mostrava o nome de A."""
    [aviso] = tela("abre A", "segura", "abre B", "escreve oi", "enter", "abre C", "falhou")[2]
    assert aviso == "A mensagem para 81999990002 não saiu: sem conexão"


def test_o_que_ia_na_nova_que_nao_saiu_aparece_inteiro_no_aviso(tela):
    telas, _, [aviso] = tela("nova", "celular C", "escreve oi", "enter", "escreve oi tudo bem?", "nova", "celular D", "falhou",
                             "sai_da_pagina")
    assert aviso.endswith("Era esta: oi tudo bem?") and telas == [False]


def test_o_mesmo_contato_em_dois_numeros_fica_no_que_a_pessoa_abriu(tela):
    telas, enviados, _ = tela("abre A", "escreve pelo um", "enter", "abre A pelo n2", "escreve pelo dois", "saiu", "olha_o_numero", "enter")
    assert telas == ["n2"] and [(e[1], e[3]) for e in enviados] == [("pelo um", "n1"), ("pelo dois", "n2")]


@pytest.mark.parametrize("comeco", [("abre A",), ("nova", "celular A")], ids=["conversa", "nova"])
def test_a_mensagem_que_saiu_nao_leva_o_cursor_da_busca(tela, comeco):
    """O arquivo subia e a pessoa já procurava o próximo contato: o resto do nome ia para a caixa de A, e o Enter o mandava."""
    assert tela(*comeco, "escreve segue", "enter", "busca Mar", "saiu", "digita ia", "olha_o_cursor", "olha", "abre B", "olha_o_cursor")[
        0] == [["busca", "Maria"], ["A", "", ""], ["texto", ""]]


@pytest.mark.parametrize("comeco", [("abre A",), ("nova", "celular A")], ids=["conversa", "nova"])
def test_a_mensagem_que_saiu_nao_leva_o_cursor_do_balao(tela, comeco):
    """O resto da pergunta ao SDR Core ("quanto ele me deve?") ia para a caixa do cliente."""
    passos = ["escreve segue", "enter", "pergunta_ao_balao quanto ele ", "saiu", "digita me deve?", "olha_o_cursor", "olha"]
    assert tela(*comeco, *passos)[0] == [["pergunta", "quanto ele me deve?"], ["A", "", ""]]


def test_a_mensagem_que_saiu_nao_fecha_o_nome_que_a_pessoa_muda(tela):
    assert tela("abre A", "escreve segue", "enter", "muda_o_nome Mar", "saiu", "digita ia", "olha_o_cursor")[0] == [["campo-nome", "Maria"]]


def test_sair_da_pagina_com_o_arquivo_subindo_pergunta_antes(tela):
    assert tela("abre A", "escreve oi", "enter", "sai_da_pagina", "saiu", "escolhe a.pdf", "enter", "sai_da_pagina", "saiu",
                "sai_da_pagina")[0] == [False, True, False]


def test_sair_da_pagina_com_algo_escrito_pergunta_antes(tela):
    assert tela("abre A", "sai_da_pagina", "usa Oi, João!", "sai_da_pagina", "escreve Separei os valores", "sai_da_pagina", "abre B",
                "sai_da_pagina", "abre A", "enter", "sai_da_pagina", "saiu", "sai_da_pagina")[0] == [False, False, True, True, False, False]


def test_o_aviso_do_canto_da_tela_abre_a_conversa_sem_recarregar(tela):
    """Recarregar a tela perdia o que a pessoa escrevia."""
    assert tela("abre A", "escreve para A", "clica_no_aviso B", "olha", "abre A", "olha", "clica_no_aviso A", "olha")[0] == [
        ["B", "", ""], ["A", "para A", ""], ["A", "para A", ""]]
    assert "window.abrirConversa(item.telefone, item.numero)" in (APP / "static" / "notificacoes.js").read_text(encoding="utf-8")


def test_o_voltar_do_navegador_nao_poe_a_nova_na_conversa_de_outro(tela):
    """Ele abre o endereço de novo e devolve aos campos o que estava escrito: com a nova aberta, o endereço ainda era o de A."""
    assert tela("abre A", "olha_o_endereco", "nova", "olha_o_endereco")[0] == ["/conversas?telefone=81999990001&numero=n1", "/conversas"]
    assert tela("o_navegador_devolveu para D", "olha", "abre A", "olha", "nova", "olha")[0] == [
        ["", "", ""], ["A", "", ""], ["nova D", "para D", ""]]


def test_abrir_a_memoria_nao_esconde_a_ultima_mensagem(tela):
    assert tela("abre A", "rola 600", "abre_a_memoria", "olha_a_rolagem", "rola 100", "abre_a_memoria", "olha_a_rolagem")[0] == [1000, 100]
