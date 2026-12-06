/* The full index and original links also work without JavaScript. */
const routes = JSON.parse(document.querySelector('#routes').textContent);
const works = [...document.querySelectorAll('.work')];
const families = [...document.querySelectorAll('.family')];
const selection = document.querySelector('#selection');
const pair = document.querySelector('#pair');
const aliases = {watch:'talk', works:'learning', components:'component', figures:'paper'};
const byId = id => document.getElementById(id);

function selectRoute() {
  const requested = location.hash.slice(1) || 'featured';
  const key = aliases[requested] || requested;
  const group = routes.groups[key] ? key : Object.keys(routes.groups).find(g => routes.groups[g].includes(key));
  const scene = routes.scenes[key];
  const single = works.find(w => w.id === key);
  const editorial = ['compare','discover','pair'].includes(key);
  const ids = scene || (group ? [...new Set(routes.groups[group].flatMap(id => routes.scenes[id]))] :
    single ? [key] : key === 'all' ? works.map(w => w.id) : routes.featured);
  families.forEach(node => {
    node.hidden = node.id !== group;
    node.querySelectorAll('.scenario').forEach(s => {
      s.classList.toggle('selected', s.id === key);
      s.querySelector('h3 a').setAttribute('aria-current', s.id === key ? 'true' : 'false');
      s.querySelector('.matches').hidden = true;
    });
  });
  const title = single ? single.querySelector('h3').textContent :
    scene ? byId(key).querySelector('h3').textContent :
    group ? byId(group).querySelector('h2').textContent :
    key === 'all' ? '全部作品' : '本期精选';
  byId("lookup").hidden = key !== "all";
  selection.textContent = title + ' · ' + ids.length;
  byId('collection').hidden = editorial;
  works.forEach(w => {
    w.hidden = !ids.includes(w.id);
    w.style.order = String(ids.indexOf(w.id));
  });
  if (key === "all") filterAll();
  const showPair = ['compare','pair','compare-versions','cs-faithful','cs-redraw','cachesmith'].includes(key);
  pair.hidden = !showPair;
  if (key === 'pair' || key === 'compare') pair.open = true;
  byId('compare').hidden = key !== 'compare';
  byId('discover').hidden = key !== 'discover';
  document.querySelector('.routes').hidden = key !== 'discover';
  document.querySelectorAll('header a').forEach(a => {
    const target = a.hash.slice(1);
    a.setAttribute('aria-current',target === (group || key) ? 'page' : 'false');
  });
}
function filterAll() {
  const term = byId('find').value.trim().toLocaleLowerCase();
  let count = 0;
  for (const work of works) {
    const matches = work.textContent.toLocaleLowerCase().includes(term);
    work.hidden = !matches;
    if (matches) count++;
  }
  selection.textContent = term ? '查找结果 · ' + count : '全部作品 · ' + count;
}
byId('find').addEventListener('input',filterAll);
byId('lookup').addEventListener('submit',event=>event.preventDefault());
document.querySelectorAll('details.online').forEach(details => {
  details.addEventListener('toggle',() => {
    const box = details.querySelector('div');
    if (!details.open || box.childElementCount) return;
    for (const url of details.dataset.images.split(' ')) {
      const img = new Image();
      img.alt = details.closest('article').querySelector('h3').textContent + ' · 作者原图';
      img.addEventListener('error',() => {
        const a = document.createElement('a');
        a.href = url; a.target = '_blank'; a.rel = 'noopener';
        a.textContent = '未能载入，在作者原站打开 ↗';
        img.replaceWith(a);
      });
      box.appendChild(img); img.src = url;
    }
  });
});
document.documentElement.classList.add("enhanced");
selectRoute();
// Restore the referring list and its scroll position when a reader returns.
history.scrollRestoration = 'manual';
function rememberPosition() {
  history.replaceState({...history.state, top:scrollY}, '');
}
document.addEventListener('click', event => {
  const anchor = event.target.closest('a[href^="#"]');
  if (!anchor || event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  rememberPosition();
  history.pushState({top:0}, '', anchor.hash);
  selectRoute();
  window.scrollTo(0,0);
  const next = byId('selection');
  const target = !byId('collection').hidden && works.some(w => '#'+w.id === anchor.hash) ? next :
    document.querySelector('header nav a[aria-current="page"]') || document.querySelector('header nav a');
  if (!target.hasAttribute('tabindex') && target.tagName !== 'A') target.tabIndex = -1;
  target.focus({preventScroll:true});
});
addEventListener('popstate', () => {
  selectRoute();
  window.scrollTo(0,history.state?.top || 0);
});
addEventListener('hashchange',selectRoute);
// Simple offline reading notes; a downloaded copy may have separate browser storage.
document.querySelectorAll('[data-note]').forEach(input => {
  const key = 'visual-authoring:reference-note:' + input.dataset.note;
  const status = input.closest('details').querySelector('small');
  try { input.value = localStorage.getItem(key) || ''; }
  catch { status.textContent = '此浏览器不提供本机保存。'; }
  input.addEventListener('change',() => {
    try {
      if (input.value.trim()) localStorage.setItem(key,input.value); else localStorage.removeItem(key);
      status.textContent = '已保存到当前浏览器。';
    } catch { status.textContent = '无法保存，请复制文字。'; }
  });
});
document.querySelectorAll('.pane input').forEach(slider => {
  slider.addEventListener('input', () => {
    const panel = slider.closest('.pane');
    panel.querySelector('img').style.width = slider.value + '%';
    panel.querySelector('output').textContent = slider.value + '%';
  });
});
document.querySelectorAll('.version-picker select').forEach(picker => {
  picker.addEventListener('change', () => {
    const pane = picker.closest('.pane'), img = pane.querySelector('img');
    const title = picker.selectedOptions[0].textContent;
    pane.querySelector('h3').textContent = title;
    img.alt = title; img.src = picker.value;
    pane.querySelector('.pan').scrollTo(0,0);
    pane.querySelector('a').href = picker.value;
    const zoom = pane.querySelector('input');
    zoom.value = '100';
    zoom.dispatchEvent(new Event('input'));
  });
});
if (location.protocol === 'file:') {
  const match = location.pathname.match(/^(.*)\/(?:\.codex\/skills\/chat-derived-skills\/skills|\.agents\/skills|Design\/skills)\/visual-authoring\/examples\/index\.html$/);
  if (match) document.querySelectorAll('[data-studyos]').forEach(a => {
    a.href = match[1] + '/StudyOS/_Local/Resources/Visual_References/Diagramming/Examples/' + a.dataset.studyos;
    a.hidden = false;
  });
}
