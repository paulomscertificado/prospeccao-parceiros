// SDR Core: o balão do agente em toda tela da equipe e a tela /agente (app/agente.py, templates/_agente.html; pedido da
// Maria em 23/12/2026).
// - A pergunta volta na hora com a resposta "pensando"; este arquivo pergunta por ela até ficar pronta, mesmo se a pessoa
//   trocar de tela no meio.
// - A conversa aberta e o texto ainda não mandado ficam guardados na aba (sessionStorage), por pessoa e por marca. O
//   convite aparece até a pessoa abrir ou dispensar o balão pela primeira vez.
// - O texto da resposta vem da IA: entra na tela só como texto (nunca como HTML), e um link só abre telas do sistema.
(function () {
  'use strict';
  const fonte = document.getElementById('agente-dados');
  const balao = document.getElementById('agente');  // na tela /agente não há balão: a conversa é a da página
  const raiz = balao || document.getElementById('agente-pagina');
  if (!fonte || !raiz) return;
  const dados = JSON.parse(fonte.textContent);
  const $ = (seletor) => raiz.querySelector(seletor);
  const painel = $('.ag-painel'), corpo = $('.ag-corpo'), lista = $('.ag-lista'), menu = $('.ag-menu');
  const formulario = $('.ag-escrever'), campo = formulario && formulario.querySelector('textarea');
  const enviar = formulario && formulario.querySelector('button');
  const celular = window.matchMedia('(max-width: 760px), (max-height: 500px)');       // também o celular deitado
  const largo = window.matchMedia('(min-width: 1200px) and (min-height: 501px)');  // a tela abre espaço para o painel

  // ---------------------------------------------------------------- o que fica guardado no navegador
  function ler(onde, chave) { try { return JSON.parse(window[onde].getItem(chave) || 'null'); } catch (e) { return null; } }
  function gravar(onde, chave, valor) { try { window[onde].setItem(chave, JSON.stringify(valor)); } catch (e) { /* aba privada */ } }
  const CHAVE = 'agente:' + dados.pessoa + ':' + dados.ar;
  const estado = { aberto: false, conversa: null, esperando: null, chegou: false, rascunho: '' };
  const lembrar = () => Object.assign(estado, ler('sessionStorage', CHAVE));
  const guardar = () => gravar('sessionStorage', CHAVE, estado);

  // ---------------------------------------------------------------- pedidos ao sistema
  function falha(texto, codigo) { const e = new Error(texto); e.codigo = codigo; return e; }
  async function pedir(url, enviado) {
    const opcoes = { headers: { 'X-Marca': dados.ar } };  // a marca em que esta tela foi aberta: o servidor confere
    if (enviado !== undefined) {
      Object.assign(opcoes, { method: 'POST', body: JSON.stringify(enviado) });
      Object.assign(opcoes.headers, {
        'Content-Type': 'application/json', 'X-CSRF-Token': document.querySelector('meta[name="csrf"]').content });
    }
    let r, recebido = null;
    try { r = await fetch(url, opcoes); } catch (e) { throw falha('Sem conexão com o sistema. Confira a internet e tente de novo.', 0); }
    try { recebido = await r.json(); } catch (e) { /* não veio JSON */ }
    if (r.ok && recebido) return recebido;
    if (r.status === 401) throw falha('A sua sessão terminou. Recarregue a página e entre de novo.', 401);
    throw falha((recebido && recebido.erro) || 'Não deu certo agora. Recarregue a página e tente de novo.', r.status);
  }

  // ---------------------------------------------------------------- escrever na tela
  function criar(tag, classe, texto) {
    const el = document.createElement(tag);
    if (classe) el.className = classe;
    if (texto !== undefined) el.textContent = texto;
    return el;
  }
  function botao(classe, texto, aoClicar) {
    const b = criar('button', classe, texto);
    b.type = 'button';
    b.addEventListener('click', aoClicar);
    return b;
  }

  // Só telas do sistema que a pessoa abre, a ficha de um lead ou campanha e a campanha nova já preenchida. O endereço é
  // montado de novo aqui: nada do que a IA escreveu além disso passa (nem outro site, nem /sair).
  function linkPermitido(endereco) {
    let u;
    try { u = new URL(endereco, location.origin); } catch (e) { return null; }
    if (!endereco.startsWith('/') || u.origin !== location.origin) return null;
    if (u.pathname === '/campanhas/nova' && dados.telas.includes('/campanhas')) {
      let pedido = endereco.split('pedido=')[1] || '';  // escrito como texto: um "&" faz parte dele
      if (!pedido.includes(' ')) pedido = pedido.replace(/\+/g, ' ');
      try { pedido = decodeURIComponent(pedido); } catch (e) { /* um "%" solto: fica como veio */ }
      return '/campanhas/nova' + (pedido ? '?pedido=' + encodeURIComponent(pedido.slice(0, 300)) : '');
    }
    const ficha = u.pathname.match(/^(\/leads|\/campanhas)\/(\d{1,9})$/);
    if (!dados.telas.includes(ficha ? ficha[1] : u.pathname)) return null;
    return u.pathname + (/^#[\w-]{1,40}$/.test(u.hash) ? u.hash : '');
  }

  function escreverLinha(no, texto) {  // **negrito** e [tela](/caminho); o resto é texto
    let fim = 0;
    for (const m of texto.matchAll(/\*\*([^\n]+?)\*\*|\[([^\]\n]+)\]\(((?:[^()\n]|\([^()\n]*\))*)\)/g)) {
      no.append(texto.slice(fim, m.index));
      fim = m.index + m[0].length;
      if (m[1] !== undefined) {
        const b = criar('b');
        escreverLinha(b, m[1]);
        no.append(b);
        continue;
      }
      const destino = linkPermitido(m[3].trim());
      if (!destino) { no.append(m[2]); continue; }
      const a = criar('a', '', m[2]);
      a.href = destino;
      no.append(a);
    }
    no.append(texto.slice(fim));
  }

  function botaoDeCopiar(rotulo, texto) {
    const b = botao('ag-copiar', rotulo, async () => {
      await window.copiarTexto(texto);
      b.textContent = 'Copiado ✓';
      setTimeout(() => { b.textContent = rotulo; }, 2000);
    });
    return b;
  }

  // Mensagem pronta para o lead: num quadro branco, com o botão de copiar (no e-mail, um para o assunto e um para o texto)
  function mensagemPronta(canal, texto) {
    const caixa = criar('div', 'ag-pronta');
    const linha = (titulo, copiado) => {
      const el = criar('div', 'ag-pronta-topo');
      el.append(criar('b', '', titulo), botaoDeCopiar('Copiar', copiado));
      caixa.append(el);
    };
    const assunto = canal === 'email' && texto.match(/^\s*assunto:\s*(.+?)\s*(?:\n|$)/i);
    const resto = (assunto ? texto.slice(assunto[0].length) : texto).trim();
    if (assunto) linha('Assunto: ' + assunto[1], assunto[1]);
    linha({ whatsapp: 'WhatsApp', email: 'E-mail' }[canal] || 'Texto pronto', resto);
    caixa.append(criar('div', 'ag-pronta-texto', resto));
    return caixa;
  }

  function escrever(no, texto) {
    let itens = null, paragrafo = null, pronta = null;
    const fecharPronta = () => { no.append(mensagemPronta(pronta.canal, pronta.linhas.join('\n'))); pronta = null; };
    for (const bruta of texto.replace(/\r/g, '').split('\n')) {
      const cerca = bruta.match(/^(\s*)```\s*([\w-]*)[^`]*$/);
      if (cerca) {
        itens = paragrafo = null;
        if (pronta) fecharPronta(); else pronta = { canal: cerca[2].toLowerCase(), recuo: cerca[1].length, linhas: [] };
        continue;
      }
      if (pronta) {  // dentro de uma lista, o quadro vem recuado: o recuo não é do texto
        pronta.linhas.push(bruta.slice(Math.min(pronta.recuo, bruta.search(/\S|$/))));
        continue;
      }
      const linha = bruta.trim().replace(/^#{1,6}\s+/, '');
      if (!linha) { itens = paragrafo = null; continue; }
      const item = linha.match(/^(?:[-•*]|(\d{1,3})[.)])\s+(.+)$/);
      if (item) {
        const tipo = item[1] ? 'OL' : 'UL';
        paragrafo = null;
        if (!itens || itens.tagName !== tipo) {
          itens = criar(tipo);
          if (item[1]) itens.start = Number(item[1]);
          no.append(itens);
        }
        const li = criar('li');
        escreverLinha(li, item[2]);
        itens.append(li);
        continue;
      }
      itens = null;
      if (paragrafo) paragrafo.append(criar('br')); else { paragrafo = criar('p'); no.append(paragrafo); }
      escreverLinha(paragrafo, linha);
    }
    if (pronta) fecharPronta();  // a resposta foi cortada no meio do texto
  }

  // ---------------------------------------------------------------- a conversa
  let naTela = [];         // as mensagens mostradas: {dados, el}
  let carregamento = null; // a conversa sendo aberta: a pergunta feita nessa hora espera
  let troca = 0;           // sobe a cada troca de conversa: o que chega atrasado da outra não entra nesta
  let usadas = [];         // as opções já usadas aqui, da mais antiga para a mais nova: vão para o fim da fila
  let enviando = false;

  // A nota da resposta: o polegar grava na hora, e os motivos aparecem para quem quiser dizer o porquê. Clicar de novo no
  // mesmo polegar tira a nota.
  function polegar(item, boa) {
    const nota = item.dados.nota, marcado = !!nota && nota.boa === boa;
    const motivos = dados.motivos[boa ? 'boa' : 'ruim'];
    const nome = boa ? 'Gostei' : 'Não gostei';
    const b = botao('ag-polegar' + (boa ? '' : ' ag-para-baixo') + (marcado ? ' marcado' : ''), undefined,
      () => darNota(item, marcado ? null : { boa, motivos: [] }, !marcado));
    b.append(painel.querySelector('.ag-modelo-polegar').content.cloneNode(true));
    b.setAttribute('aria-pressed', marcado);
    b.setAttribute('aria-label', nome);
    b.title = marcado && nota.motivos.length ? nome + ': ' + nota.motivos.map((c) => motivos[c]).join(', ') : nome;
    return b;
  }
  function mostrarNota(item, comMotivos) {
    const caixa = criar('div', 'ag-nota'), { nota } = item.dados;
    caixa.append(polegar(item, true), polegar(item, false));
    if (nota && comMotivos) {
      const motivos = criar('div', 'ag-motivos');
      motivos.append(criar('span', '', nota.boa ? 'O que foi bom?' : 'O que faltou?'));
      Object.entries(dados.motivos[nota.boa ? 'boa' : 'ruim']).forEach(([codigo, nome]) => {
        const tem = nota.motivos.includes(codigo);
        const b = botao(tem ? 'marcado' : '', nome, () => darNota(item, { boa: nota.boa,
          motivos: tem ? nota.motivos.filter((c) => c !== codigo) : nota.motivos.concat(codigo) }, true));
        b.setAttribute('aria-pressed', tem);
        motivos.append(b);
      });
      if (nota.motivos.includes('incorreta')) {
        motivos.append(criar('span', '', 'Para ele não repetir o erro, o certo entra em Configurações > Base de conhecimento.'));
      }
      caixa.append(motivos);
    }
    const antes = item.el.querySelector('.ag-nota');
    if (antes) antes.replaceWith(caixa); else item.el.append(caixa);
  }
  async function darNota(item, nota, comMotivos) {
    if (!item.notas) item.certa = item.dados.nota;  // a que está guardada no servidor
    const foco = item.el.contains(document.activeElement) && document.activeElement;
    const onde = foco ? [...item.el.querySelectorAll('.ag-nota button')].indexOf(foco) : -1;
    const mudar = (n, abertos) => {
      item.dados.nota = n;
      mostrarNota(item, abertos);
      const botoes = item.el.querySelectorAll('.ag-nota button');
      if (onde >= 0 && botoes[onde]) botoes[onde].focus({ preventScroll: true });  // o botão clicado foi trocado por outro
    };
    mudar(nota, comMotivos);
    if (comMotivos) item.el.scrollIntoView({ block: 'nearest' });
    const vez = item.notas = (item.notas || 0) + 1;
    try {
      await (item.gravando = (item.gravando || Promise.resolve()).catch(() => {}).then(() => pedir(
        '/api/agente/mensagens/' + item.dados.id + '/nota', nota || { boa: null })));
      item.certa = nota;
    } catch (e) {
      item.gravando = null;
      if (item.notas === vez) { mudar(item.certa, false); avisar(e.message); }
    }
  }

  function preencher(item, m) {
    item.dados = m;
    const { el } = item, bolha = el.querySelector('.ag-bolha');
    el.classList.toggle('ag-pensando', m.situacao === 'pensando');
    el.classList.toggle('ag-com-erro', m.situacao === 'erro');
    bolha.replaceChildren();
    if (m.papel === 'pessoa') { bolha.textContent = m.texto; return; }
    if (m.situacao === 'pensando') {
      const pontos = criar('span', 'ag-pontos');
      pontos.append(criar('i'), criar('i'), criar('i'));
      bolha.append(pontos, criar('span', 'ag-andamento', m.texto || 'Pensando…'));
      return;
    }
    escrever(bolha, m.texto);
    if (m.situacao === 'pronta' && m.id && dados.motivos) mostrarNota(item, false);
    if (m.situacao === 'erro') {
      const antes = naTela[naTela.indexOf(item) - 1];
      if (antes && antes.dados.papel === 'pessoa') {
        bolha.append(botao('ag-de-novo', 'Tentar de novo', () => perguntar(antes.dados.texto, { no_lugar_de: m.id })));
      }
    }
  }

  function mostrar(m) {
    const minha = m.papel === 'pessoa';
    const el = criar('div', 'ag-msg ' + (minha ? 'ag-minha' : 'ag-dele'));
    if (!minha) {
      el.append(criar('span', 'ag-nome', dados.nome), painel.querySelector('.ag-modelo-avatar').content.cloneNode(true));
    }
    el.append(criar('div', 'ag-bolha'));
    const item = { el, dados: m };
    naTela.push(item);
    preencher(item, m);
    corpo.append(el);
    return item;
  }

  function tirar(item) { item.el.remove(); naTela = naTela.filter((i) => i !== item); }

  // Pergunta e resposta à vista: o começo da pergunta no alto (ou o fim da conversa, se tudo couber)
  function rolarAte(item) { if (item) corpo.scrollTop = item.el.offsetTop - 12; }

  function pilulas() {
    corpo.querySelectorAll('.ag-pilulas').forEach((el) => el.remove());
    if (!dados.atalhos.length || estado.esperando) return;
    const servem = [...dados.atalhos].sort((a, b) => usadas.indexOf(a.texto) - usadas.indexOf(b.texto));
    const caixa = criar('div', 'ag-pilulas');
    (naTela.length > 1 ? servem.slice(0, 3) : servem).forEach((a) => {  // quantas vêm: agente_atalhos.NO_BALAO
      caixa.append(botao('ag-pilula', a.texto, () => perguntar(a.texto, { atalho: a.codigo })));
    });
    corpo.append(caixa);
  }

  function avisar(texto, deNovo) {  // um recado do sistema no fim da conversa; não fica guardado
    corpo.querySelectorAll('.ag-recado').forEach((el) => el.remove());
    if (!texto) return;
    const recado = criar('div', 'ag-recado', texto);
    recado.setAttribute('role', 'alert');
    if (deNovo) recado.append(botao('ag-de-novo', 'Tentar de novo', deNovo));
    corpo.append(recado);
    corpo.scrollTop = corpo.scrollHeight;
  }

  const focar = () => (campo && !campo.disabled && !celular.matches ? campo : corpo).focus({ preventScroll: true });
  function podeEnviar() { if (enviar) enviar.disabled = enviando || !!estado.esperando || campo.disabled || !campo.value.trim(); }

  function comecar() {  // conversa vazia: a saudação e as opções prontas
    naTela = [];
    corpo.replaceChildren();
    mostrar({ papel: 'agente', situacao: 'pronta', texto: dados.saudacao });
    pilulas();
    podeEnviar();
  }

  function carregar() {
    corpo.setAttribute('aria-live', 'off');  // o leitor de tela não lê de novo a conversa que já estava lá
    carregamento = abrirConversa().then(() => setTimeout(() => corpo.setAttribute('aria-live', 'polite'), 500));
  }
  async function abrirConversa() {
    if (!estado.conversa) { comecar(); return; }
    const vez = troca;
    let r;
    try {
      r = await pedir('/api/agente/conversas/' + estado.conversa);
    } catch (e) {
      if (vez !== troca) return;
      if (e.codigo === 404) {
        estado.conversa = estado.esperando = null;
        guardar();
        comecar();
        return;
      }
      naTela = [];
      corpo.replaceChildren();
      avisar(e.message, carregar);
      carregamento = null;  // abrir o balão de novo também tenta outra vez
      return;
    }
    if (vez !== troca) return;
    naTela = [];
    corpo.replaceChildren();
    r.mensagens.forEach(mostrar);
    const ultima = r.mensagens[r.mensagens.length - 1];
    if (ultima && ultima.situacao === 'pensando') acompanhar(ultima.id);
    pilulas();
    podeEnviar();
    rolarAte(naTela[naTela.length - 2]);
    marcarNaLista();
  }

  // Em Conversas, o lead da conversa aberta conta como a ficha dele ("o que eu respondo para ele?")
  function telaAberta() {
    const lead = document.querySelector('#c-lead a[href^="/leads/"]');
    return lead ? lead.getAttribute('href') : location.pathname;
  }

  async function perguntar(texto, extra) {
    texto = (texto || '').trim();
    if (!texto || enviando || estado.esperando) return;
    enviando = true;
    mostrarLista(false);
    if (!carregamento && estado.conversa) carregar();  // não tinha carregado (sem internet): vem antes da pergunta
    let vez;
    do { vez = troca; await carregamento; } while (vez !== troca);
    avisar('');
    corpo.querySelectorAll('.ag-pilulas').forEach((el) => el.remove());
    usadas = usadas.filter((t) => t !== texto).concat(texto);
    // "Tentar de novo": a pergunta e a resposta que falhou saem da tela, e voltam se esta também não for
    const falhou = extra && extra.no_lugar_de ? naTela.findIndex((i) => i.dados.id === extra.no_lugar_de) : 0;
    const saem = falhou > 0 ? naTela.slice(falhou - 1, falhou + 1) : [];
    saem.forEach((i) => { i.el.hidden = true; });
    const pergunta = mostrar({ papel: 'pessoa', situacao: 'pronta', texto });
    const resposta = mostrar({ papel: 'agente', situacao: 'pensando', texto: '' });
    if (!raiz.contains(document.activeElement)) focar();  // a opção clicada saiu da tela e levou o foco
    rolarAte(pergunta);
    podeEnviar();
    try {
      const r = await pedir('/api/agente/perguntar', Object.assign(
        { texto, conversa: estado.conversa, pagina: telaAberta() }, extra));
      const nova = estado.conversa !== r.conversa.id;
      saem.forEach(tirar);
      if (vez === troca) {  // senão, a pessoa já abriu outra conversa: esta fica na lista, com a resposta
        estado.conversa = r.conversa.id;
        pergunta.dados = r.mensagens[0];
        preencher(resposta, r.mensagens[1]);
        if (r.mensagens[1].situacao === 'pensando') acompanhar(r.mensagens[1].id); else pilulas();
        guardar();
        rolarAte(pergunta);
      }
      if (nova && !balao) listar();
    } catch (e) {
      tirar(pergunta);
      tirar(resposta);
      saem.forEach((i) => { i.el.hidden = false; });
      if (!extra && campo && !campo.value) { campo.value = texto; ajustarCampo(); }
      pilulas();
      avisar(e.message);
    }
    enviando = false;
    podeEnviar();
  }

  // Pergunta pela resposta até ela ficar pronta. O próprio sistema desiste depois de 150 s e devolve o erro.
  let acompanhada = null;
  async function acompanhar(id) {
    estado.esperando = id;
    guardar();
    if (acompanhada === id) return;
    acompanhada = id;
    const comeco = Date.now();
    let caiu = 0;  // desde quando os pedidos falham
    while (estado.esperando === id) {
      await new Promise((pronto) => setTimeout(pronto, Date.now() - comeco < 10000 ? 1200 : 2500));
      if (estado.esperando !== id) break;  // outra conversa foi aberta ou esta foi apagada
      let m;
      try {
        m = await pedir('/api/agente/mensagens/' + id);
        caiu = 0;
      } catch (e) {  // internet ou servidor fora: a resposta fica guardada lá, então espera até 10 minutos pela volta
        caiu = caiu || Date.now();
        const espera = (e.codigo === 0 || e.codigo >= 500) && Date.now() - caiu < 600000;
        m = espera ? { id, papel: 'agente', situacao: 'pensando', texto: 'Sem conexão. Tentando de novo…' }
          : { id, papel: 'agente', situacao: 'erro', texto: e.message };
      }
      if (estado.esperando !== id) break;
      const item = naTela.find((i) => i.dados.id === id);
      if (m.situacao === 'pensando') {
        if (item && item.dados.texto !== m.texto) preencher(item, m);
        continue;
      }
      estado.esperando = null;
      estado.chegou = !!balao && painel.hidden;
      guardar();
      if (item) {
        preencher(item, m);
        pilulas();
        rolarAte(naTela[naTela.indexOf(item) - 1]);
      }
      selo();
      podeEnviar();
    }
    if (acompanhada === id) acompanhada = null;
  }

  function outraConversa(id) {
    troca += 1;
    usadas = [];
    estado.conversa = id;
    estado.esperando = null;
    guardar();
    mostrarLista(false);
    marcarNaLista();
    if (id) carregar(); else comecar();
    focar();
  }

  // ---------------------------------------------------------------- a lista de conversas e o menu
  function marcarNaLista() {
    lista.querySelectorAll('[data-conversa]').forEach((el) => {
      el.classList.toggle('atual', Number(el.dataset.conversa) === estado.conversa);
    });
  }
  async function listar() {
    let r;
    try { r = await pedir('/api/agente/conversas'); } catch (e) { lista.replaceChildren(criar('p', 'ag-vazia', e.message)); return; }
    lista.replaceChildren(botao('ag-nova', '+ Nova conversa', () => outraConversa(null)));
    r.conversas.forEach((c) => {
      const b = botao('ag-conversa', undefined, () => outraConversa(c.id));
      b.dataset.conversa = c.id;
      b.append(criar('span', '', c.titulo), criar('small', '', c.quando));
      lista.append(b);
    });
    if (!r.conversas.length) lista.append(criar('p', 'ag-vazia', 'As suas conversas ficam guardadas aqui.'));
    marcarNaLista();
  }
  function mostrarLista(sim) {
    painel.classList.toggle('ag-com-lista', sim);
    if (sim) listar();
  }
  function mostrarMenu(sim) {
    if (!menu) return;
    menu.hidden = !sim;
    const b = $('[data-ag="menu"]');
    if (b) b.setAttribute('aria-expanded', String(sim));
  }
  async function apagar() {
    if (!estado.conversa) { comecar(); return; }
    if (!confirm('Apagar esta conversa? Não dá para desfazer.')) return;
    try { await pedir('/api/agente/conversas/' + estado.conversa + '/apagar', {}); } catch (e) { avisar(e.message); return; }
    outraConversa(null);
    if (!balao) listar();
  }

  // ---------------------------------------------------------------- o balão: abrir, fechar, convite e selo
  const VISTO = 'agente-convite:' + dados.pessoa;
  function selo() {
    if (!balao) return;
    $('.ag-selo').hidden = !estado.chegou;
    $('.ag-botao').setAttribute('aria-label', 'Conversar com ' + dados.nome + (estado.chegou ? ': resposta nova' : ''));
  }
  function abrir(comFoco) {
    if (!balao || !painel.hidden) return;
    painel.hidden = false;
    balao.classList.add('ag-aberto');
    balao.classList.toggle('ag-surgindo', comFoco);  // já aberta na tela anterior: continua no lugar, sem animação
    $('.ag-convite').hidden = true;
    const b = $('.ag-botao');
    b.setAttribute('aria-expanded', 'true');
    b.title = 'Fechar a conversa';
    estado.aberto = true;
    estado.chegou = false;
    guardar();
    selo();
    if (carregamento) rolarAte(naTela[naTela.length - 2]); else carregar();
    if (campo) ajustarCampo();
    if (comFoco) { gravar('localStorage', VISTO, 1); focar(); }
  }
  function fechar(comFoco) {
    if (!balao || painel.hidden) return;
    mostrarMenu(false);
    mostrarLista(false);
    painel.hidden = true;
    balao.classList.remove('ag-aberto');
    const b = $('.ag-botao');
    b.setAttribute('aria-expanded', 'false');
    b.title = 'Conversar com ' + dados.nome;
    estado.aberto = false;
    guardar();
    if (comFoco) b.focus();
  }
  function convidar() {  // a saudação e duas opções, para quem ainda não conhece o balão; nunca por cima de uma conversa
    if (celular.matches || !painel.hidden || dados.fora || balao.matches('.ag-no-chat') || ler('localStorage', VISTO)) return;
    const saudacao = criar('span');
    escreverLinha(saudacao, dados.saudacao);
    $('.ag-saudacao').textContent = saudacao.textContent;
    $('.ag-convite .ag-pilulas').replaceChildren(...dados.atalhos.slice(0, 2).map((a) => botao('ag-pilula', a.texto, () => {
      abrir(true);
      perguntar(a.texto, { atalho: a.codigo });
    })));
    $('.ag-convite').hidden = false;
    $('.ag-selo').hidden = false;
  }

  // ---------------------------------------------------------------- cliques e teclado
  const acoes = {
    alternar: () => (painel.hidden ? abrir(true) : fechar(false)),
    abrir: () => abrir(true),
    fechar: () => fechar(true),
    dispensar: () => { gravar('localStorage', VISTO, 1); $('.ag-convite').hidden = true; selo(); },
    lista: () => mostrarLista(!painel.classList.contains('ag-com-lista')),
    menu: () => mostrarMenu(menu.hidden),
    nova: () => { mostrarMenu(false); outraConversa(null); },
    apagar: () => { mostrarMenu(false); apagar(); },
  };
  raiz.addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-ag]');
    if (b) acoes[b.dataset.ag]();
  });
  document.addEventListener('click', (ev) => { if (!ev.target.closest('.ag-menu, [data-ag="menu"]')) mostrarMenu(false); });
  raiz.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Escape') return;
    if (menu && !menu.hidden) mostrarMenu(false); else fechar(true);
  });

  function ajustarCampo() {
    campo.style.height = 'auto';
    campo.style.height = Math.min(campo.scrollHeight + 2, 120) + 'px';
    estado.rascunho = campo.value;
    guardar();
    podeEnviar();
  }
  function mandar(ev) {
    ev.preventDefault();
    const texto = campo.value.trim();
    if (!texto || enviando || estado.esperando) return;
    campo.value = '';
    ajustarCampo();
    perguntar(texto);
  }
  if (formulario) {
    campo.addEventListener('input', ajustarCampo);
    campo.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) mandar(ev); });
    formulario.addEventListener('submit', mandar);
  }

  // ---------------------------------------------------------------- ao abrir a tela
  function iniciar() {
    lembrar();
    if (campo && !campo.disabled) campo.value = estado.rascunho;
    if (!balao) {
      carregar();
      if (campo) ajustarCampo();
      if (!dados.fora) listar();
    } else {
      selo();
      // só reabre sozinha onde a tela abre espaço para ela: no resto cobriria os botões
      if (estado.aberto && largo.matches) abrir(false); else setTimeout(convidar, 1500);
    }
    if (estado.esperando) acompanhar(estado.esperando);
  }
  iniciar();
  // Voltar do navegador: a página volta como estava, e a conversa pode ter andado em outra tela
  window.addEventListener('pageshow', (ev) => {
    if (!ev.persisted) return;
    lembrar();
    const { aberto } = estado;
    fechar(false);
    estado.aberto = aberto;
    guardar();
    carregamento = null;
    iniciar();
  });
}());
