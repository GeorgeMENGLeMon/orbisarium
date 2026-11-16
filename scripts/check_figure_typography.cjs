/* Bounded documentation QA. Never reads product data or changes figure sources. */
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {createRequire} = require('node:module');
const crypto = require('node:crypto');
const root = path.resolve(__dirname, '..');
const architecture = require('../docs/architecture/figures/reading/model.cjs');
const reference = require('../docs/context/figures/reference-book/figures.json');
const families = [
  ['docs/architecture/figures/reading', architecture.figures],
  ['docs/context/figures/reference-book', reference.figures],
];
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');

function auditMeasurements(m) {
  const errors = [];
  for (const n of m.nodes) {
    if (Math.min(n.right, n.top, n.bottom) < 12) errors.push({kind:'node-padding', id:n.id});
    if (n.iconGap < 10) errors.push({kind:'icon-gap', id:n.id});
    if (n.centerError > 7) errors.push({kind:'node-centering', id:n.id});
  }
  for (const l of m.labels) {
    if (Math.min(l.left,l.right) < 4 || Math.min(l.top,l.bottom) < 2)
      errors.push({kind:'label-backing', id:l.id});
  }
  for (const t of m.texts) if (t.outside) errors.push({kind:'canvas-overflow', text:t.text});
  for (const p of m.textOverlaps || []) errors.push({kind:'text-overlap', ...p});
  return errors;
}

function fontFindings(texts, fonts) {
  return texts.flatMap((t,i)=>{
    const required=(t.text.match(/[A-Za-z0-9]/g)||[]).length;
    const actual=(fonts[i]||[]).filter(f=>f.familyName==='Chalkboard SE').reduce((sum,f)=>sum+f.glyphCount,0);
    return required>actual?[{kind:'rendered-font',text:t.text,expected:'Chalkboard SE'}]:[];
  });
}

function measure() {
  const box = el => {const b=el.getBBox();return {x:b.x,y:b.y,w:b.width,h:b.height};};
  const union = bs => ({x:Math.min(...bs.map(b=>b.x)),y:Math.min(...bs.map(b=>b.y)),
    right:Math.max(...bs.map(b=>b.x+b.w)),bottom:Math.max(...bs.map(b=>b.y+b.h))});
  const canvas = document.documentElement.viewBox.baseVal;
  const texts = [...document.querySelectorAll('text')].map(t=>{
    const b=box(t),s=getComputedStyle(t);
    return {text:t.textContent,class:t.getAttribute('class'),owner:t.closest('[data-node]')?.id,
      ...b,font:s.fontFamily,size:s.fontSize,weight:s.fontWeight,
      outside:b.x<0||b.y<0||b.x+b.w>canvas.width||b.y+b.h>canvas.height};
  });
  return {
    texts,
    textOverlaps:texts.flatMap((a,i)=>texts.slice(i+1).filter(b=>
      Math.min(a.x+a.w,b.x+b.w)-Math.max(a.x,b.x)>1 &&
      Math.min(a.y+a.h,b.y+b.h)-Math.max(a.y,b.y)>1
    ).map(b=>({a:a.text,b:b.text}))),
    nodes:[...document.querySelectorAll('[data-node]')].map(g=>{
      const r=box(g.querySelector('[data-frame]'));
      const b=union([...g.querySelectorAll('text')].map(box));
      const icon=g.querySelector('[data-icon]');
      const ix=+icon.getAttribute('x'),iy=+icon.getAttribute('y'),iw=+icon.getAttribute('width'),ih=+icon.getAttribute('height');
      const stacked=['stacked','foundation'].includes(g.dataset.kind);
      return {id:g.id,right:r.x+r.w-b.right,top:Math.min(b.y,iy)-r.y,bottom:r.y+r.h-Math.max(b.bottom,iy+ih),
        iconGap:stacked?b.y-iy-ih:b.x-ix-iw,
        centerError:Math.abs((Math.min(b.y,iy)+Math.max(b.bottom,iy+ih))/2-(r.y+r.h/2))};
    }),
    labels:[...document.querySelectorAll('[data-edge-label]')].map(g=>{
      const r=box(g.querySelector('rect')), b=box(g.querySelector('text'));
      return {id:g.dataset.edgeLabel,left:b.x-r.x,right:r.x+r.w-b.x-b.w,top:b.y-r.y,bottom:r.y+r.h-b.y-b.h};
    }),
  };
}

async function platformFonts(page) {
  const c=await page.context().newCDPSession(page);
  try {
    await c.send('DOM.enable'); await c.send('CSS.enable');
    const {root:doc}=await c.send('DOM.getDocument');
    const {nodeIds}=await c.send('DOM.querySelectorAll',{nodeId:doc.nodeId,selector:'text'});
    const fonts=[];
    for (const nodeId of nodeIds) fonts.push((await c.send('CSS.getPlatformFontsForNode',{nodeId})).fonts);
    return fonts;
  } finally {await c.detach();}
}

async function capture(page, file) {
  const c=await page.context().newCDPSession(page);
  let timeout;
  try {
    const viewport=page.viewportSize();
    const r=await Promise.race([c.send('Page.captureScreenshot',{format:'png',captureBeyondViewport:true,
      clip:{x:0,y:0,width:viewport.width,height:viewport.height,scale:1}}),
      new Promise((_,reject)=>{timeout=setTimeout(()=>reject(Error('Screenshot timeout: '+file)),15000);})]);
    const bytes=Buffer.from(r.data,'base64');
    if(bytes.readUInt32BE(16)!==viewport.width||bytes.readUInt32BE(20)!==viewport.height)
      throw Error('Screenshot dimensions do not match viewport: '+file);
    fs.writeFileSync(file,bytes);
  } finally {clearTimeout(timeout);await c.detach();}
}

async function inspectRaster(page, file, width, height) {
  const bytes=fs.readFileSync(file);
  const stats=await page.evaluate(async url=>{
    const img=new Image();img.src=url;await img.decode();
    const canvas=document.createElementNS('http://www.w3.org/1999/xhtml','canvas');canvas.width=img.width;canvas.height=img.height;
    const ctx=canvas.getContext('2d');ctx.drawImage(img,0,0);
    const pixels=ctx.getImageData(0,0,img.width,img.height).data;
    let nonwhite=0;
    for(let i=0;i<pixels.length;i+=16) if(Math.min(pixels[i],pixels[i+1],pixels[i+2])<235) nonwhite++;
    return {width:img.width,height:img.height,nonwhiteSamples:nonwhite};
  },'data:image/png;base64,'+bytes.toString('base64'));
  if(stats.width!==width*2||stats.height!==height*2||stats.nonwhiteSamples<500)
    throw Error('Blank or invalid DPR2 export: '+file);
  return {...stats,sha256:hash(bytes)};
}

function comparison(out, before) {
  const esc=s=>s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;');
  const sections=families.flatMap(([dir,figures])=>figures.map(f=>`<section id="${f.id}"><h2>${esc(f.title)}</h2><div class="pair">${[
    ['After',path.join(root,dir,f.id)],['Before',path.join(before,dir,f.id)],
  ].map(([label,file])=>`<div><h3>${label}</h3><div class="scroll" tabindex="0"><img src="${pathToFileURL(file+'.png').href}" width="${f.width}" height="${f.height}" alt="${label}: ${esc(f.title)}"></div><a href="${pathToFileURL(file+'.svg').href}">SVG</a> · <a href="${pathToFileURL(file+'.png').href}">PNG</a></div>`).join('')}</div></section>`));
  fs.writeFileSync(path.join(out,'review.html'),`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Orbisarium · Figure Typography Review</title>
<style>body{margin:24px;color:#111;background:#fff;font:16px/1.6 -apple-system,"PingFang SC",sans-serif}h1{font-size:28px}h2{font-size:22px}h3{font-size:17px}a{color:#245b7e}section{border-top:1px solid #ddd;padding:20px 0}.pair{display:grid;grid-template-columns:minmax(0,1fr);gap:24px}.scroll{overflow:auto;max-width:100%}img{display:block}#fit:checked~section img{width:100%;max-width:1200px;height:auto}.scroll:focus-visible{outline:2px solid #245b7e}label{margin-right:20px}@media(max-width:800px){body{margin:16px}}</style>
<h1>Orbisarium · 图中文字与留白对照</h1><p>After 是当前导出，Before 是本轮修订前的保留源；标题、说明小字、字段和箭头标签的英文均使用 Chalkboard SE，中文保留系统回退。这里用 DPR2 PNG 按图的原生尺寸展示，固定实际字形，不依赖宿主安装字体；可编辑 SVG 仍可独立打开。默认单栏、100% 原生字号，可在图内横向滚动；整图缩略仅辅助看构图，不能代替小字检验。无产品数据或外部资源请求。</p>
<input id="native" name="size" type="radio" checked><label for="native">100% 原生字号</label><input id="fit" name="size" type="radio"><label for="fit">整图缩略</label>
${sections.join('\n')}<p>本机 Chromium 复验；未宣称其他系统的 SVG 字体、GitHub Markdown 或当前 ChatGPT 宿主已通过。<a href="${pathToFileURL(path.join(out,'measurements.json')).href}">实际测量与平台字形记录</a></p></html>`);
}

async function main(args=process.argv.slice(2)) {
  const option=(key,fallback)=>{const i=args.indexOf(key);return i<0?fallback:args[i+1];};
  const date=new Date().toISOString().slice(0,10);
  const out=path.resolve(root,option('--out',`artifacts/runs/${date}/figure-typography`));
  const base=path.resolve(root,option('--baseline','.'));
  fs.mkdirSync(out,{recursive:true});
  const {chromium}=createRequire(path.join(root,'webui/package.json'))('@playwright/test');
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const report={scope:'Seven current editable figures; not historical appendices or Mermaid.',
    limits:'Chromium on this Mac; no embedded fonts, teaching effectiveness and other hosts unverified.',figures:[],embeddings:[]};
  try {
    report.browser=browser.version();
    const page=await browser.newPage();
    for (const [dir,figures] of families) for (const f of figures) {
      const file=path.join(base,dir,f.id+'.svg');
      await page.setViewportSize({width:f.width,height:f.height});
      await page.goto(pathToFileURL(file).href); await page.evaluate(()=>document.fonts.ready);
      const measurements=await page.evaluate(measure);
      const fonts=await platformFonts(page);
      const errors=[...auditMeasurements(measurements),...fontFindings(measurements.texts,fonts)];
      const png=await inspectRaster(page,path.join(base,dir,f.id+'.png'),f.width,f.height);
      report.figures.push({id:f.id,source:path.relative(root,file),svgSha256:hash(fs.readFileSync(file)),measurements,fonts,png,errors});
      if (args.includes('--screenshots')) await capture(page,path.join(out,f.id+'-native.png'));
      // A missing optional face must not clip labels. This simulates one fallback,
      // not all operating systems or every possible destination font.
      await page.evaluate(()=>{
        const s=document.createElementNS('http://www.w3.org/2000/svg','style');
        s.textContent='text,.title,.node-title{font-family:Arial,sans-serif}';
        document.documentElement.appendChild(s);
      });
      await page.evaluate(()=>document.fonts.ready);
      const fallbackErrors=auditMeasurements(await page.evaluate(measure));
      report.figures.at(-1).fallbackErrors=fallbackErrors;
      if(fallbackErrors.length) errors.push(...fallbackErrors.map(e=>({...e,mode:'Arial fallback'})));
      console.log(`${f.id}: ${errors.length} typography/clearance findings`);
    }
    // Verify the actual image-embedding mode separately from SVG DOM measurement.
    for (const width of [390,700,1440]) {
      await page.setViewportSize({width,height:1000});
      const imgs=families.flatMap(([dir,figures])=>figures.map(f=>`<section><h2>${f.id}</h2><div class="scroll" tabindex="0"><img src="${pathToFileURL(path.join(base,dir,f.id+'.svg')).href}" alt="${f.title}"></div></section>`)).join('');
      const html=`<!doctype html><html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>body{margin:0;padding:16px;font:16px system-ui}section{margin-bottom:32px}h2{font-size:19px}.scroll{overflow:auto;width:100%}img{display:block;max-width:none}</style>${imgs}</html>`;
      const host=path.join(out,'embed-'+width+'.html');fs.writeFileSync(host,html);
      await page.goto(pathToFileURL(host).href);
      await page.locator('img').evaluateAll(imgs=>Promise.all(imgs.map(i=>i.decode())));
      const embedding=await page.evaluate(()=>({overflow:document.documentElement.scrollWidth>innerWidth,
        images:[...document.images].map(i=>({loaded:i.complete&&i.naturalWidth>0,native:i.clientWidth===i.naturalWidth,
          scrollable:i.parentElement.scrollWidth>i.parentElement.clientWidth}))}));
      report.embeddings.push({width,...embedding});
      if (embedding.overflow||embedding.images.some(i=>!i.loaded||!i.native)) throw Error('Broken image embedding: '+width);
      if (args.includes('--screenshots')) await capture(page,path.join(out,'embed-'+width+'.png'));
    }
  } finally {await browser.close();report.browserClosed=!browser.isConnected();
    fs.writeFileSync(path.join(out,'measurements.json'),JSON.stringify(report,null,2)+'\n');}
  const failures=report.figures.reduce((sum,f)=>sum+f.errors.length,0);
  const before=option('--compare-before',null);
  if (before) comparison(out,path.resolve(root,before));
  console.log(`${report.figures.length} figures; ${failures} findings; browser closed: ${report.browserClosed}`);
  if (failures) process.exitCode=1;
}
if(require.main===module) main().catch(e=>{console.error(e);process.exitCode=1;});
module.exports={auditMeasurements,fontFindings,measure,comparison};
