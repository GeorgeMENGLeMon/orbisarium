/* Documentation-only SVG/PNG export. No application imports or data access. */
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {pathToFileURL} = require('node:url');
const root = path.resolve(__dirname, '..');
const dir = path.join(root, 'docs/context/figures/reference-book');
const source = fs.readFileSync(path.join(dir, 'figures.json'), 'utf8');
const data = JSON.parse(source);
const icons = JSON.parse(fs.readFileSync(path.resolve(dir, data.iconSource), 'utf8')).icons;
const esc = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const attrs = values => Object.entries(values).map(([k, v]) => `${k}="${esc(v)}"`).join(' ');
const num = n => Number(n.toFixed(3));

// Actual centerline rounding: a rounded join alone still leaves an angular route.
function roundedRoute(points, radius = 12) {
  if (points.length < 2 || radius < 0) throw new Error('Invalid route');
  points.forEach((p, i) => {
    if (p.length !== 2 || !p.every(Number.isFinite)) throw new Error('Invalid route point');
    if (i && ((p[0] === points[i-1][0]) === (p[1] === points[i-1][1]))) throw new Error('Route must be orthogonal and nonzero');
  });
  const d = [`M${points[0].join(' ')}`];
  for (let i = 1; i < points.length - 1; i++) {
    const a = points[i-1], b = points[i], c = points[i+1];
    const before = Math.hypot(b[0]-a[0], b[1]-a[1]);
    const after = Math.hypot(c[0]-b[0], c[1]-b[1]);
    if ((b[0]-a[0])*(c[1]-b[1]) === (b[1]-a[1])*(c[0]-b[0])) {
      if ((b[0]-a[0])*(c[0]-b[0]) + (b[1]-a[1])*(c[1]-b[1]) < 0) throw new Error('Reversing route');
      d.push(`L${b.join(' ')}`); continue;
    }
    const r = Math.min(radius, before/2, after/2);
    const entry = b.map((v,j) => num(v+(a[j]-v)*r/before));
    const exit = b.map((v,j) => num(v+(c[j]-v)*r/after));
    d.push(`L${entry.join(' ')} Q${b.join(' ')} ${exit.join(' ')}`);
  }
  d.push(`L${points.at(-1).join(' ')}`);
  return d.join(' ');
}
function routedPoints(edge) {
  const p = edge.points.map(p => [...p]);
  for (const [i,j,gap] of [[0,1,4],[p.length-1,p.length-2,6]]) {
    const dist = Math.hypot(p[j][0]-p[i][0],p[j][1]-p[i][1]);
    p[i] = p[i].map((v,k)=>num(v+(p[j][k]-v)*Math.min(gap,dist/4)/dist));
  }
  return p;
}
function icon(name,x,y,size=32) {
  if (!icons[name]) throw new Error(`Unknown icon ${name}`);
  return `<svg data-icon="${name}" x="${x}" y="${y}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="#111" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${icons[name].map(([tag,a])=>`<${tag} ${attrs(a)}/>`).join('')}</svg>`;
}
function roleColor(n) {
  const c = data.style.palette.colors[n.role];
  if (!c || n.color) throw new Error(`Use a declared palette role: ${n.id}`);
  return c;
}
function node(n) {
  const plain = n.kind === 'plain';
  const foundation = n.kind === 'foundation';
  const stacked = n.kind === 'stacked' || foundation;
  const lineHeight = 26;
  const textHeight = n.lines.length * lineHeight;
  const out = [`<g id="${n.id}" data-node="true" data-role="${n.role}" data-kind="${n.kind || 'card'}"><title>${esc(n.fullTitle || n.title)}</title>`];
  out.push(`<rect data-frame="true" x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="${foundation ? 14 : 13}" fill="#fff" stroke="${plain?'none':roleColor(n)}" stroke-width="${foundation||n.core?5:4}"/>`);
  if (stacked) {
    const center = n.x + n.w / 2;
    const headingHeight = foundation ? 32 : 26;
    const top = n.y + (n.h - 32 - 12 - headingHeight - textHeight) / 2;
    const baseline = top + 44 + headingHeight - 6;
    out.push(icon(n.icon, center - 16, top, 32));
    out.push(`<text class="node-title${foundation ? ' foundation-title' : ''}" x="${center}" y="${baseline}" text-anchor="middle">${esc(n.title)}</text>`);
    n.lines.forEach((line, i) => out.push(`<text class="copy" x="${center}" y="${baseline + (i + 1) * lineHeight}" text-anchor="middle">${esc(line)}</text>`));
  } else {
    const x = n.x + 60;
    const baseline = n.y + (n.h - 28 - textHeight) / 2 + 20;
    out.push(icon(n.icon, n.x + 16, n.y + (n.h - 32) / 2));
    out.push(`<text class="node-title" x="${x}" y="${baseline}">${esc(n.title)}</text>`);
    n.lines.forEach((line, i) => out.push(`<text class="copy" x="${x}" y="${baseline + (i + 1) * lineHeight}">${esc(line)}</text>`));
  }
  out.push('</g>'); return out.join('\n');
}
function label(e) {
  const l=e.label, a=e.points[l.segment], b=e.points[l.segment+1];
  if (!a || !b) throw new Error(`Label segment missing: ${e.id}`);
  const t=l.fraction ?? 0.5;
  const x=num(a[0]+(b[0]-a[0])*t), y=num(a[1]+(b[1]-a[1])*t-(a[1]===b[1]?18:0));
  const width=l.width;
  if (!(width>0)) throw new Error(`Label width missing: ${e.id}`);
  if (l.lines) {
    const top = y - 22 * (l.lines.length - 1);
    return `<g data-for="${e.id}" data-edge-label="${e.id}" class="edge-label"><rect data-label-backdrop="true" x="${num(x-width/2)}" y="${top-20}" width="${width}" height="${l.lines.length*22+6}" fill="#fff"/><text x="${x}" y="${top}" text-anchor="middle">${l.lines.map((s,i)=>`<tspan x="${x}" dy="${i?22:0}">${esc(s)}</tspan>`).join('')}</text></g>`;
  }
  return `<g data-for="${e.id}" data-edge-label="${e.id}" data-segment="${l.segment}" data-placement="${a[1]===b[1]?'above':'inline'}" class="edge-label"><rect data-backing="true" data-label-backdrop="true" x="${num(x-width/2)}" y="${y-20}" width="${width}" height="28" fill="#fff"/><text x="${x}" y="${y}" text-anchor="middle">${esc(l.text)}</text></g>`;
}
function svg(f, model=data, modelSource=source) {
  const typography = model.typography || 'conceptual';
  if (!['technical','conceptual'].includes(typography)) throw Error('Unknown typography profile');
  const fonts = data.style.typography;
  const heading = typography === 'technical' ? fonts.technicalHeading : fonts.conceptualHeading;
  const hash=crypto.createHash('sha256').update(modelSource).digest('hex');
  const out=[`<svg xmlns="http://www.w3.org/2000/svg" width="${f.width}" height="${f.height}" viewBox="0 0 ${f.width} ${f.height}" role="img" aria-labelledby="title desc" data-typography="${typography}">`,
    `<title id="title">${esc(f.title)}</title><desc id="desc">${esc(f.description)}</desc>`,
    `<metadata>${esc(JSON.stringify({modelSha256:hash,style:model.style,question:f.question,answer:f.answer,source:model.source,chapter:f.chapter,...(f.status?{status:f.status,sourceBindings:f.sourceRefs}: {})}))}</metadata>`,
    '<defs><marker id="arrow" markerUnits="userSpaceOnUse" markerWidth="15" markerHeight="14" refX="12" refY="7" orient="auto"><path d="M2 2 L12 7 L2 12" fill="none" stroke="#111" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></marker></defs>',
    `<style>text{fill:#111;font-family:${fonts.body};font-weight:400}.title,.node-title{font-family:${heading}}.title{font-size:29px;font-weight:600}.subtitle{font-size:18px}.node-title{font-size:19px;font-weight:600}.foundation-title{font-size:24px}.copy,.edge-label text{font-size:17px}.group-title{font-size:19px;font-weight:600}.footer{font-size:13px}</style>`,
    `<rect width="${f.width}" height="${f.height}" fill="#fff"/>`,
    `<text class="title" x="32" y="44">${esc(f.title)}</text>`];
  if (f.subtitle) out.push(`<text class="subtitle" x="32" y="76">${esc(f.subtitle)}</text>`);
  for (const g of f.groups || []) {
    out.push(`<g id="${g.id}" data-group="true" data-role="${g.role}"><rect x="${g.x}" y="${g.y}" width="${g.w}" height="${g.h}" rx="14" fill="#fff" stroke="${roleColor(g)}" stroke-width="3"/>${icon(g.icon,g.x+18,g.y+16)}<text class="group-title" x="${g.x+62}" y="${g.y+39}">${esc(g.title)}</text></g>`);
  }
  for (const g of f.guides || []) out.push(`<path data-guide="${esc(g.id)}" d="${roundedRoute(g.points,0)}" fill="none" stroke="#aaa" stroke-width="1.2" stroke-dasharray="5 6"/>`);
  for (const e of f.edges) out.push(`<path id="${e.id}" data-edge="true" data-from="${e.from}" data-to="${e.to}" data-meaning="${esc(e.meaning)}" d="${roundedRoute(routedPoints(e),12)}" fill="none" stroke="#111" stroke-width="2.2" stroke-linecap="round" marker-end="url(#arrow)"${e.dashed?' stroke-dasharray="7 6"':''}/>`);
  f.nodes.forEach(n=>out.push(node(n)));
  f.edges.forEach(e=>out.push(label(e)));
  for (const n of f.notes || []) out.push(`<text class="copy" x="${n.x}" y="${n.y}" text-anchor="${n.anchor||'middle'}">${esc(n.text)}</text>`);
  if (f.footer) out.push(`<text class="footer" x="${f.width/2}" y="${f.height-18}" text-anchor="middle">${esc(f.footer)}</text>`);
  out.push('</svg>');
  return out.join('\n')+'\n';
}
async function main() {
  const check=process.argv.includes('--check');
  for (const f of data.figures) {
    const target=path.join(dir,`${f.id}.svg`), output=svg(f);
    if (check) {if (!fs.existsSync(target)||fs.readFileSync(target,'utf8')!==output) throw new Error(`Stale SVG ${f.id}`);}
    else fs.writeFileSync(target,output);
  }
  if (process.argv.includes('--png')) {
    let playwright;
    try {playwright=require('playwright');}
    catch {
      // Reuse the project's installed test runtime; never install dependencies here.
      const resolveFrom=require('node:module').createRequire;
      try {playwright=resolveFrom(path.join(root,'webui/package.json'))('@playwright/test');}
      catch {playwright=resolveFrom(path.join(root,'prototypes/make-bilingual/package.json'))('@playwright/test');}
    }
    const browser=await playwright.chromium.launch({channel:'chrome',headless:true});
    try {
      const page=await browser.newPage({deviceScaleFactor:2});
      for (const f of data.figures) {
        await page.setViewportSize({width:f.width,height:f.height});
        await page.goto(pathToFileURL(path.join(dir,`${f.id}.svg`)).href);
        await page.evaluate(()=>document.fonts.ready);
        const errors=await page.evaluate(()=>[...document.querySelectorAll('g[data-node]')].flatMap(g=>{
          const frame=g.querySelector('rect[data-frame]').getBBox();
          return [...g.querySelectorAll('text')].filter(t=>{const b=t.getBBox();return b.x<frame.x+8||b.y<frame.y+8||b.x+b.width>frame.x+frame.width-8||b.y+b.height>frame.y+frame.height-8;}).map(t=>({node:g.id,text:t.textContent}));
        }));
        if(errors.length) throw new Error(`${f.id}: ${JSON.stringify(errors)}`);
        await page.screenshot({path:path.join(dir,`${f.id}.png`)});
      }
    } finally {await browser.close();}
  }
  console.log(`Reference figures: ${data.figures.length} SVG ${check?'checked':'generated'}${process.argv.includes('--png')?', PNG rendered at 2x':''}`);
}
if(require.main===module) main().catch(e=>{console.error(e);process.exitCode=1;});
module.exports={roundedRoute,svg,data};
