// O teste A/B do 1º contato (_duas_versoes.html): mostra a versão B, copia uma na outra e confere as duas antes de enviar, para
// não perder o que foi escrito. As regras valem de novo no servidor.
(() => {
  const junto = (texto) => texto.trim().split(/\s+/).join(' ');
  document.querySelectorAll('[data-duas-versoes]').forEach((quadro) => {
    const da = (letra) => [...quadro.querySelectorAll(`[data-versao="${letra}"]`)];
    const a = da('a'), b = da('b'), testar = quadro.querySelector('[data-testar]');
    const par = (campo, outros) => outros.find((outro) => outro.dataset.campo === campo.dataset.campo);
    const copiar = (de, para) => de.forEach((campo) => { par(campo, para).value = campo.value; });
    const vazia = () => b.every((campo) => !campo.value.trim());
    const iguais = () => a.every((campo) => junto(campo.value) === junto(par(campo, b).value));
    const mostrar = () => quadro.querySelectorAll('[data-so-no-teste]').forEach((el) => { el.hidden = !testar.checked; });

    testar.addEventListener('change', () => {
      if (testar.checked && vazia()) copiar(a, b);
      mostrar();
    });
    quadro.querySelector('[data-copiar-a]').addEventListener('click', () => {
      if (vazia() || iguais() || confirm('Trocar o que está escrito na versão B pelo texto da versão A?')) copiar(a, b);
    });
    const ficar = quadro.querySelector('[data-ficar-com-a-b]');
    if (ficar) {
      ficar.addEventListener('click', () => {
        if (!confirm('A versão B passa a ser a única, e o teste A/B é desligado. Depois é só salvar. Continuar?')) return;
        copiar(b, a);
        testar.checked = false;
        mostrar();
      });
    }
    const equipe = quadro.querySelector('[data-texto-da-equipe]');  // Nova campanha: a versão A volta ao texto pronto
    if (equipe) {
      equipe.addEventListener('click', () => {
        const texto = JSON.parse(equipe.dataset.textoDaEquipe);
        a.forEach((campo) => { campo.value = texto[campo.dataset.campo]; });
      });
    }
    quadro.closest('form').addEventListener('submit', (ev) => {
      if (quadro.closest('[hidden]') || !testar.checked) return;  // outro ritmo escolhido, ou sem teste
      const falta = [...a, ...b].find((campo) => !campo.value.trim());
      const erro = falta ? 'Teste A/B do 1º contato: preencha as duas versões, ou desligue o teste.'
        : iguais() ? 'Teste A/B do 1º contato: as duas versões estão iguais. Mude alguma coisa na versão B, ou desligue o teste.' : '';
      if (!erro) return;
      ev.preventDefault();
      window.aviso(erro);
      if ('open' in quadro) quadro.open = true;
      (falta || b[0]).focus();
    });
    mostrar();  // voltou pelo Voltar do navegador, que guarda a chave como estava
  });
})();
