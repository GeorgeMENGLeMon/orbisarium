/* Documentation-only SVG/PNG export. No application imports or data access. */
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const root = path.resolve(__dirname, '..');
const dir = path.join(root, 'docs/context/figures/reference-book');
const data = JSON.parse(fs.readFileSync(path.join(dir, 'figures.json'), 'utf8'));
const icons = JSON.parse(fs.readFileSync(path.resolve(dir, data.iconSource), 'utf8')).icons;
const esc = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const attrs = values => Object.entries(values).map(([k, v]) => `${k}="${esc(v)}"`).join(' ');

function svg(f) {
  const out = [`<svg xmlns="http://www.w3.org/2000/svg" width="${f.width}" height="${f.height}" viewBox="0 0 ${f.width} ${f.height}" role="img" aria-labelledby="title desc">`,
    `<title id="title">${esc(f.title)}</title><desc id="desc">${esc(f.description)}</desc>`,
    '<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto"><path d="M2 1 L8 5 L2 9" fill="none" stroke="#63736e" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker></defs>',
    '<style>text{fill:#181d1b;font-family:"PingFang SC","Noto Sans CJK SC",Arial,sans-serif}.title,.node-title{font-family:"Chalkboard SE","PingFang SC",Arial,sans-serif}.title{font-size:29px;font-weight:600}.subtitle{font-size:18px}.node-title{font-size:19px;font-weight:600}.copy{font-size:17px}.footer{font-size:13px;fill:#53605b}</style>',
    `<rect width="${f.width}" height="${f.height}" fill="#fff"/>`,
    `<text class="title" x="32" y="44">${esc(f.title)}</text>`,
    `<text class="subtitle" x="32" y="76">${esc(f.subtitle)}</text>`];
  for (const e of f.edges) {
    out.push(`<polyline id="${e.id}" data-meaning="${esc(e.meaning)}" points="${e.points.map(p => p.join(',')).join(' ')}" fill="none" stroke="#63736e" stroke-width="1.7" stroke-linejoin="round" marker-end="url(#arrow)"${e.dashed ? ' stroke-dasharray="6 5"' : ''}/>`);
  }
  for (const n of f.nodes) {
    if (!icons[n.icon]) throw new Error(`Unknown icon ${n.icon}`);
    out.push(`<g id="${n.id}" data-node="true"><rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="8" fill="#fff" stroke="${n.color}" stroke-width="1.8"/>`);
    out.push(`<svg x="${n.x + 16}" y="${n.y + 17}" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#181d1b" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${icons[n.icon].map(([tag, a]) => `<${tag} ${attrs(a)}/>`).join('')}</svg>`);
    out.push(`<text class="node-title" x="${n.x + 50}" y="${n.y + 35}">${esc(n.title)}</text>`);
    n.lines.forEach((line, i) => out.push(`<text class="copy" x="${n.x + 16}" y="${n.y + 64 + i * 23}">${esc(line)}</text>`));
    out.push('</g>');
  }
  for (const n of f.notes || []) out.push(`<text class="copy" x="${n.x}" y="${n.y}" text-anchor="middle">${esc(n.text)}</text>`);
  out.push(`<text class="footer" x="${f.width / 2}" y="${f.height - 18}" text-anchor="middle">${esc(f.footer)}</text></svg>`);
  return out.join('\n') + '\n';
}

async function main() {
  const check = process.argv.includes('--check');
  for (const f of data.figures) {
    const target = path.join(dir, `${f.id}.svg`);
    const output = svg(f);
    if (check) {
      if (!fs.existsSync(target) || fs.readFileSync(target, 'utf8') !== output) throw new Error(`Stale SVG ${f.id}`);
    } else fs.writeFileSync(target, output);
  }
  if (process.argv.includes('--png')) {
    let playwright;
    try { playwright = require('playwright'); }
    catch { playwright = require('node:module').createRequire(path.join(root, 'webui/package.json'))('playwright'); }
    const {chromium} = playwright;
    const browser = await chromium.launch({channel: 'chrome', headless: true});
    try {
      const page = await browser.newPage({deviceScaleFactor: 2});
      for (const f of data.figures) {
        await page.setViewportSize({width: f.width, height: f.height});
        await page.goto(pathToFileURL(path.join(dir, `${f.id}.svg`)).href);
        await page.evaluate(() => document.fonts.ready);
        const errors = await page.evaluate(() => {
          const issues = [];
          for (const g of document.querySelectorAll('g[data-node]')) {
            const frame = g.querySelector('rect').getBBox();
            for (const text of g.querySelectorAll('text')) {
              const b = text.getBBox();
              if (b.x < frame.x + 8 || b.y < frame.y + 8 || b.x + b.width > frame.x + frame.width - 8 || b.y + b.height > frame.y + frame.height - 8) issues.push({node: g.id, text: text.textContent});
            }
          }
          return issues;
        });
        if (errors.length) throw new Error(`${f.id}: ${JSON.stringify(errors)}`);
        await page.screenshot({path: path.join(dir, `${f.id}.png`)});
      }
    } finally { await browser.close(); }
  }
  console.log(`Reference figures: ${data.figures.length} SVG ${check ? 'checked' : 'generated'}${process.argv.includes('--png') ? ', PNG rendered at 2x' : ''}`);
}
main().catch(e => { console.error(e); process.exitCode = 1; });
