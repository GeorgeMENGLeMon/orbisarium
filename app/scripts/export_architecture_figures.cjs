/* Documentation exporter/checker, not an architecture inference engine. */
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {pathToFileURL} = require('node:url');
const {createRequire} = require('node:module');
const {execFileSync} = require('node:child_process');
const root = path.resolve(__dirname, '..');
const dir = path.join(root, 'docs/architecture/figures/reading');
const modelPath = path.join(dir, 'model.cjs');
const sharedPath = path.join(root, 'docs/context/figures/reference-book/figures.json');
const shared = require('./export_reference_figures.cjs');
const model = require(modelPath);
const hash = value => crypto.createHash('sha256').update(value).digest('hex');
const stable = value => JSON.stringify(value, null, 2) + '\n';
const relative = p => path.relative(root, p).split(path.sep).join('/');

function validate(value = model) {
  const ids = new Set();
  const checkRefs = (refs, label) => {
    if (!refs?.length || refs.some(r=>!value.sources[r])) throw Error(`Unbound source: ${label}`);
  };
  for (const [key, ref] of Object.entries(value.sources)) {
    const file = path.resolve(root,ref.path);
    if (!file.startsWith(root+path.sep) || !fs.existsSync(file)) throw Error(`Missing source: ${key}`);
    const text = fs.readFileSync(file,'utf8');
    if (!ref.anchors.length || ref.anchors.some(a=>!text.includes(a))) throw Error(`Changed source anchor: ${key}`);
  }
  for (const f of value.figures) {
    if (ids.has(f.id)) throw Error(`Duplicate figure: ${f.id}`);
    ids.add(f.id);
    if (!['Current Implementation','Validated Prototype','Adopted Design','Proposed Future Architecture'].includes(f.status)) throw Error(`Missing status: ${f.id}`);
    checkRefs(f.sourceRefs,f.id);
    const nodes = new Map(f.nodes.map(n=>[n.id,n]));
    if (nodes.size!==f.nodes.length) throw Error(`Duplicate node: ${f.id}`);
    for (const n of f.nodes) checkRefs(n.sourceRefs,`${f.id}/${n.id}`);
    if([...f.nodes,...f.edges].some(n=>n.sourceRefs.some(ref=>!f.sourceRefs.includes(ref)))) throw Error(`Incomplete dependency map: ${f.id}`);
    for (const e of f.edges) {
      if (!nodes.has(e.from)||!nodes.has(e.to)) throw Error(`Dangling edge: ${f.id}/${e.id}`);
      checkRefs(e.sourceRefs,`${f.id}/${e.id}`);
      if (e.relationType && (Boolean(e.dashed) === (e.relationType==='sql_fk'))) throw Error(`FK/ref notation mismatch: ${e.id}`);
      const first=e.points[0],last=e.points.at(-1);
      for (const [p,n] of [[first,nodes.get(e.from)],[last,nodes.get(e.to)]]) {
        const onFrame = ((p[0]===n.x||p[0]===n.x+n.w)&&p[1]>=n.y&&p[1]<=n.y+n.h)
          ||((p[1]===n.y||p[1]===n.y+n.h)&&p[0]>=n.x&&p[0]<=n.x+n.w);
        // Sequence messages connect named lifelines, not the participant's card.
        const onLifeline = f.guides?.some(g=>g.id===n.id && g.points[0][0]===p[0] && p[1]>=g.points[0][1] && p[1]<=g.points.at(-1)[1]);
        if (!onFrame&&!onLifeline) throw Error(`Unbound port: ${f.id}/${e.id}`);
      }
    }
  }
  return true;
}
function affected(changed, value=model) {
  return value.figures.filter(f=>f.sourceRefs.some(key=>changed.includes(value.sources[key].path))).map(f=>f.id);
}
function generated() {
  const source = fs.readFileSync(modelPath,'utf8');
  const view = {...model, style:shared.data.style};
  const outputs = Object.fromEntries(model.figures.map(f=>[`${f.id}.svg`,shared.svg(f,view,source)]));
  const manifest = {
    kind:'DOCUMENTATION_EXPORT_NOT_RUNTIME_ACCEPTANCE', schemaVersion:1,
    source:relative(modelPath), modelSha256:hash(source),
    styleSource:relative(sharedPath), styleSha256:hash(stable(shared.data.style)),
    renderer:'scripts/export_reference_figures.cjs',
    rendererSha256:hash(fs.readFileSync(path.join(root,'scripts/export_reference_figures.cjs'))),
    iconsSha256:hash(fs.readFileSync(path.resolve(path.dirname(sharedPath),shared.data.iconSource))),
    document:'docs/architecture/reading-architecture.md',
    documentSha256:hash(fs.readFileSync(path.join(root,'docs/architecture/reading-architecture.md'))),
    scope:'Lexical bindings and reproducible SVG; manual semantic/rendering review is still required.',
    figures:model.figures.map(f=>({id:f.id,status:f.status,chapter:f.chapter,
      sourceKeys:f.sourceRefs, editable:relative(modelPath),
      svg:`${f.id}.svg`,svgSha256:hash(outputs[`${f.id}.svg`]),png:`${f.id}.png`})),
    sources:model.sources,
  };
  return {outputs,manifest};
}
async function renderPng() {
  const {chromium} = createRequire(path.join(root,'webui/package.json'))('@playwright/test');
  const browser = await chromium.launch({channel:'chrome',headless:true});
  try {
    const page = await browser.newPage({deviceScaleFactor:2});
    for (const f of model.figures) {
      await page.setViewportSize({width:f.width,height:f.height});
      await page.goto(pathToFileURL(path.join(dir,f.id+'.svg')).href);
      await page.evaluate(()=>document.fonts.ready);
      const faults = await page.evaluate(()=>[...document.querySelectorAll('g[data-node]')].flatMap(g=>{
        const r=g.querySelector('[data-frame]').getBBox();
        return [...g.querySelectorAll('text')].flatMap(t=>{const b=t.getBBox();
          return b.x<r.x+7||b.y<r.y+7||b.x+b.width>r.x+r.width-7||b.y+b.height>r.y+r.height-7
            ?[g.id+': '+t.textContent]:[];});
      }));
      if(faults.length) throw Error(`${f.id}: overflowing text ${faults.join(', ')}`);
      await page.screenshot({path:path.join(dir,f.id+'.png')});
    }
  } finally {await browser.close();}
  const exports=model.figures.map(f=>({id:f.id,svgSha256:hash(fs.readFileSync(path.join(dir,f.id+'.svg'))),
    pngSha256:hash(fs.readFileSync(path.join(dir,f.id+'.png'))),width:f.width*2,height:f.height*2}));
  fs.writeFileSync(path.join(dir,'png-exports.json'),stable({schemaVersion:1,renderer:'Chromium / DPR 2',exports}));
}
function verifyPng(receipt=JSON.parse(fs.readFileSync(path.join(dir,'png-exports.json'),'utf8'))) {
  for(const f of model.figures) {
    const r=receipt.exports.find(r=>r.id===f.id);
    const png=fs.readFileSync(path.join(dir,f.id+'.png'));
    if(!r||r.svgSha256!==hash(fs.readFileSync(path.join(dir,f.id+'.svg')))||r.pngSha256!==hash(png)) throw Error(`Stale PNG: ${f.id}`);
    if(png.toString('hex',0,8)!=='89504e470d0a1a0a'||png.readUInt32BE(16)!==f.width*2||png.readUInt32BE(20)!==f.height*2) throw Error(`Invalid PNG dimensions: ${f.id}`);
  }
  return true;
}
function localReference(doc, url) {
  return /^[a-z]+:/i.test(url) ? url : new URL(url,pathToFileURL(doc)).href;
}
function preview() {
  const doc=path.join(root,'docs/architecture/reading-architecture.md');
  let html=execFileSync('python3',['-c','from markdown_it import MarkdownIt; import sys; print(MarkdownIt("commonmark", {"html":True}).enable("table").render(sys.stdin.read()))'],
    {input:fs.readFileSync(doc,'utf8'),encoding:'utf8'});
  html=html.replace(/(src|href)="([^"#]+)"/g,(m,attr,url)=>{
    return `${attr}="${localReference(doc,url)}"`;
  });
  html=html.replace(/<img ([^>]+)>/g,(m,attrs)=>`<div class="figure-scroll" tabindex="0" role="group" aria-label="Architecture figure; scroll horizontally at narrow widths"><img ${attrs}></div>`);
  const folder=path.join(root,'artifacts/runs/2026-11-12/architecture-figures-v01');
  fs.mkdirSync(folder,{recursive:true});
  const file=path.join(folder,'reading-architecture.html');
  fs.writeFileSync(file,`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Orbisarium · 当前阅读与证据架构</title>
<style>body{margin:0;background:#fff;color:#111;font:17px/1.75 -apple-system,"PingFang SC",sans-serif}main{max-width:1260px;margin:32px auto;padding:0 20px}p,h1,h2,h3,ul,ol,pre{max-width:860px;margin-left:auto;margin-right:auto}h1{font-size:30px;line-height:1.35}h2{font-size:24px;margin-top:40px}a{color:#245b7e;overflow-wrap:anywhere}p,td,th{overflow-wrap:anywhere}table{border-collapse:collapse;max-width:100%;display:block;overflow:auto}td,th{border-bottom:1px solid #ddd;padding:10px;text-align:left;min-width:130px}pre{overflow:auto;background:#f5f5f5;padding:16px;box-sizing:border-box}code{font-family:ui-monospace,monospace;font-size:.9em}.figure-scroll{overflow:auto;max-width:100%;margin:24px 0}.figure-scroll img{display:block;max-width:none}.figure-scroll:focus-visible{outline:2px solid #245b7e;outline-offset:2px}@media(max-width:600px){main{padding:0 16px}h1{font-size:25px}body{font-size:16px}}</style><main>${html}</main></html>`);
  console.log(`Document preview: ${relative(file)}`);
}
async function main(args=process.argv.slice(2)) {
  validate();
  const {outputs,manifest}=generated();
  outputs['manifest.json']=stable(manifest);
  const check=args.includes('--check');
  for(const [name,body] of Object.entries(outputs)) {
    const file=path.join(dir,name);
    if(check) {if(!fs.existsSync(file)||fs.readFileSync(file,'utf8')!==body) throw Error(`Stale export: ${name}`);}
    else if(!fs.existsSync(file)||fs.readFileSync(file,'utf8')!==body) fs.writeFileSync(file,body);
  }
  const i=args.indexOf('--changed-since');
  if(i>=0) {
    if(!args[i+1]) throw Error('Provide a Git revision after --changed-since');
    const changed=execFileSync('git',['diff','--name-only',args[i+1],'--'],{cwd:root,encoding:'utf8'}).trim().split('\n');
    const review=affected(changed);
    console.log(JSON.stringify({reviewRequired:review,reason:'Dependency changed; lexical matches do not certify semantic fidelity.'}));
  }
  if(args.includes('--png')) await renderPng();
  if(check||args.includes('--png')) verifyPng();
  if(args.includes('--preview')) preview();
  console.log(`Architecture figures: ${model.figures.length} ${check?'checked':'exported'}; ${Object.keys(model.sources).length} source bindings checked.`);
}
if(require.main===module) main().catch(e=>{console.error(e.message);process.exitCode=1;});
module.exports={validate,verifyPng,localReference,affected,generated,model};
