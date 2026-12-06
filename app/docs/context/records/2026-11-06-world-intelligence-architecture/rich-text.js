const article = document.getElementById('architecture-discussion');
const announcer = document.getElementById('copy-status');
for (const button of article.querySelectorAll('[data-copy]')) {
  button.addEventListener('click', async () => {
    const code = article.querySelector('#' + button.dataset.copy);
    try {
      await navigator.clipboard.writeText(code.textContent);
      announcer.textContent = 'Code copied.';
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      announcer.textContent = 'Code selected. Use Copy to copy the selection.';
    }
  });
}
const dialog = document.getElementById('graph-dialog');
const graph = article.querySelector('.data-graph');
document.getElementById('expand-graph').addEventListener('click', () => {
  const copy = graph.cloneNode(true);
  copy.querySelector('marker').id = 'expanded-arrow';
  for (const edge of copy.querySelectorAll('.edge')) edge.setAttribute('marker-end', 'url(#expanded-arrow)');
  copy.removeAttribute('id');
  copy.querySelectorAll('[id]').forEach(node => { if (node.tagName.toLowerCase() !== 'marker') node.removeAttribute('id'); });
  dialog.querySelector('.graph-scroll').replaceChildren(copy);
  dialog.showModal();
});
dialog.querySelector('[data-close]').addEventListener('click', () => dialog.close());
dialog.addEventListener('click', event => {
  if (event.target === dialog) {
    const rect = dialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
  }
});
