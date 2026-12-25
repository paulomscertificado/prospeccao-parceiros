// Prospecção de Parceiros – funções comuns das telas.
(function () {
  const csrf = () => document.querySelector('meta[name="csrf"]').content;

  function aviso(texto) {
    const el = document.createElement('div');
    el.className = 'copiado';
    el.textContent = texto;
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 3200);
  }
  window.aviso = aviso;

  async function postarJSON(url, dados) {
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf() },
      body: JSON.stringify(dados),
    });
    let corpo = {};
    try { corpo = await r.json(); } catch (e) { /* sem corpo */ }
    if (!r.ok) throw new Error(corpo.erro || 'Não foi possível salvar. Recarregue a página.');
    return corpo;
  }
  window.postarJSON = postarJSON;

  async function copiarTexto(texto) {
    try {
      await navigator.clipboard.writeText(texto);
    } catch (e) {
      const area = document.createElement('textarea');
      area.value = texto;
      document.body.appendChild(area);
      area.select();
      document.execCommand('copy');
      area.remove();
    }
  }

  window.copiarTexto = copiarTexto;

  // Botões "Copiar mensagem" e "Abrir no WhatsApp": registram no histórico (limite diário, opt-out).
  document.addEventListener('click', async (ev) => {
    const botao = ev.target.closest('[data-copiar], [data-whatsapp]');
    if (!botao) return;
    ev.preventDefault();
    const origem = document.getElementById(botao.dataset.alvo);
    const texto = origem ? (origem.value !== undefined && origem.tagName !== 'DIV' ? origem.value : origem.innerText) : '';
    const dados = { lead_id: botao.dataset.lead || null, canal: botao.dataset.canal || 'whatsapp', corpo: texto,
                    assunto: botao.dataset.assunto || '', tarefa_id: botao.dataset.tarefa || null };
    try {
      const r = await postarJSON('/api/mensagens/registrar', dados);
      await copiarTexto(texto);
      if (botao.dataset.whatsapp) {
        window.open(botao.dataset.whatsapp + '?text=' + encodeURIComponent(texto), '_blank', 'noopener');
      }
      aviso(r.aviso ? 'Copiado. Atenção: ' + r.aviso : 'Mensagem copiada! Cole e envie.');
    } catch (e) {
      aviso(e.message);
    }
  });

  // "Copiar" sem anotar nada no lead (o resumo da memória; a mensagem sugerida, para quem não mexe nele).
  document.addEventListener('click', async (ev) => {
    const botao = ev.target.closest('[data-so-copiar]');
    if (!botao) return;
    await copiarTexto(document.getElementById(botao.dataset.soCopiar).textContent.trim());
    aviso('Copiado! É só colar.');
  });

  // Cartão "Memória do lead" (ficha): enquanto a IA lê a conversa, só ele se troca pelo novo, por até 3 minutos. O que a
  // pessoa está escrevendo no resto da página fica como está.
  function esperarALeitura(voltas) {
    const cartao = document.querySelector('[data-lendo]');
    if (!cartao || voltas > 45) return;
    setTimeout(async () => {
      try {
        const r = await fetch(cartao.dataset.lendo);
        const novo = r.ok && !r.redirected ? await r.text() : '';
        if (novo && !novo.includes('data-lendo=') && !cartao.contains(document.activeElement)) cartao.outerHTML = novo;
      } catch (e) { /* sem conexão: tenta na próxima volta */ }
      esperarALeitura(voltas + 1);
    }, 4000);
  }
  esperarALeitura(0);

  // Seleção de todos os itens de uma lista.
  document.addEventListener('change', (ev) => {
    if (ev.target.matches('[data-marcar-todos]')) {
      document.querySelectorAll(ev.target.dataset.marcarTodos).forEach((c) => { c.checked = ev.target.checked; });
    }
  });

  // Confirmação antes de ações importantes.
  document.addEventListener('submit', (ev) => {
    const msg = (ev.submitter && ev.submitter.dataset.confirmar) || ev.target.dataset.confirmar;
    if (msg && !confirm(msg)) ev.preventDefault();
  });

  // Formulário demorado que gasta créditos (data-enviando, ex.: "Buscar e montar campanha" das Empresas novas): depois
  // de enviar, os botões ficam desligados com o texto de data-enviando e um 2º clique não dispara outra busca paga.
  // Desliga no setTimeout para o valor do botão clicado ainda ir junto no envio.
  document.addEventListener('submit', (ev) => {
    const form = ev.target;
    if (ev.defaultPrevented || !form.dataset || !form.dataset.enviando) return;
    if (form.dataset.enviado) { ev.preventDefault(); return; }
    form.dataset.enviado = '1';
    setTimeout(() => form.querySelectorAll('button:not([type="button"])').forEach((b) => {  // o "Fechar" continua
      b.dataset.rotulo = b.textContent;
      b.disabled = true;
      b.textContent = form.dataset.enviando;
    }), 0);
  });
  // Voltou para a página pelo Voltar do navegador (que guarda a página como estava): os botões voltam a funcionar.
  window.addEventListener('pageshow', (ev) => {
    if (!ev.persisted) return;
    document.querySelectorAll('form[data-enviado]').forEach((form) => {
      delete form.dataset.enviado;
      form.querySelectorAll('button[data-rotulo]').forEach((b) => {
        b.disabled = false;
        b.textContent = b.dataset.rotulo;
        delete b.dataset.rotulo;
      });
    });
  });

  // As telas que se atualizam sozinhas (campanha sendo montada, busca, API Oficial) esperam quem está lendo ou escrevendo
  // no balão do SDR Core.
  window.atualizarTela = function () {
    if (document.querySelector('.ag-aberto:is(:hover, :focus-within)')) setTimeout(window.atualizarTela, 3000);
    else location.reload();
  };

  // Avisos de uma ação (presos no alto da tela): o × fecha; os de sucesso somem sozinhos depois de 15 s.
  document.addEventListener('click', (ev) => {
    const fechar = ev.target.closest('.fechar-aviso');
    if (fechar) fechar.closest('.aviso').remove();
  });
  setTimeout(() => document.querySelectorAll('.avisos-da-acao .aviso-ok').forEach((el) => el.remove()), 15000);

  // A altura do que fica preso no alto da tela (o menu de cima; no celular, a barra do ☰), em --altura-topo: os avisos
  // presos, o menu das Configurações e os links para um quadro da página (#...) ficam logo abaixo dele (estilo.css).
  function medirOTopo() {
    const celular = document.querySelector('.topo-celular');
    const barra = document.querySelector('nav.menu');
    let altura = 0;
    if (celular && getComputedStyle(celular).display !== 'none') altura = celular.offsetHeight;
    else if (barra && getComputedStyle(barra).position === 'sticky') altura = barra.offsetHeight;
    document.documentElement.style.setProperty('--altura-topo', altura + 'px');
  }
  medirOTopo();
  window.addEventListener('resize', medirOTopo);

  // Menu no celular: o ☰ abre e fecha a gaveta; clicar fora dela fecha.
  const botaoMenu = document.getElementById('abrir-menu');
  const menu = document.querySelector('nav.menu');
  if (botaoMenu && menu) {
    botaoMenu.addEventListener('click', (ev) => { ev.stopPropagation(); menu.classList.toggle('aberto'); });
    document.addEventListener('click', (ev) => {
      if (menu.classList.contains('aberto') && !menu.contains(ev.target)) menu.classList.remove('aberto');
    });
  }

  // Menu da pessoa no canto de cima (Minha conta, Sair, som e avisos): fecha ao clicar fora dele ou com Esc.
  const pessoa = document.querySelector('.cima-pessoa');
  if (pessoa) {
    document.addEventListener('click', (ev) => { if (pessoa.open && !pessoa.contains(ev.target)) pessoa.open = false; });
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && pessoa.open) pessoa.open = false; });
  }
})();
