// Scoped rendered-font regression, not a general typography or semantic checker.
import {createRequire} from 'node:module';
import {mkdir,mkdtemp,rm,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
const require=createRequire(import.meta.url),{chromium}=require(process.env.VISUAL_PLAYWRIGHT_MODULE||'playwright');
const root=fileURLToPath(new URL('..',import.meta.url));
const out=process.env.VISUAL_QA_DIR?resolve(process.env.VISUAL_QA_DIR):await mkdtemp(join(tmpdir(),'visual-typography-'));
await mkdir(out,{recursive:true});
const scratch=await mkdtemp(join(tmpdir(),'visual-typography-export-'));
const browser=await chromium.launch({headless:true,...(process.env.VISUAL_BROWSER_EXECUTABLE?{executablePath:process.env.VISUAL_BROWSER_EXECUTABLE}:{})});
const roles=['title','node-title','copy','field','edge','subtitle','legend','caption','note'];
const baseline='"Chalkboard SE", Arial, "PingFang SC", sans-serif';
try{
 const page=await browser.newPage({viewport:{width:1440,height:950}}),errors=[],remote=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(/^https?:/.test(r.url()))remote.push(r.url())});
 await page.route(/^https?:/,r=>r.abort());
 await page.goto(pathToFileURL(join(root,'examples/08-type-roles.svg')).href);
 await page.evaluate(()=>document.fonts.ready);
 const declared=await page.locator('text').evaluateAll(es=>es.map(e=>({id:e.id,role:e.dataset.fontRole,exception:e.dataset.fontException,reason:e.dataset.fontReason})));
 assert(roles.every(r=>declared.some(t=>t.role===r)),`Missing typography roles: ${roles.filter(r=>!declared.some(t=>t.role===r)).join(', ')}`);
 assert(declared.every(t=>t.id&&t.role),'Every visible text belongs to the fixture font contract');
 assert(declared.filter(t=>t.exception).every(t=>t.reason),'Exceptions state a purpose');
 const cdp=await page.context().newCDPSession(page);await cdp.send('DOM.enable');await cdp.send('CSS.enable');
 const fonts=async selector=>{
  const d=await cdp.send('DOM.getDocument');const n=await cdp.send('DOM.querySelector',{nodeId:d.root.nodeId,selector});
  assert(n.nodeId,`No rendered node for ${selector}`);
  return (await cdp.send('CSS.getPlatformFontsForNode',{nodeId:n.nodeId})).fonts.filter(f=>f.glyphCount>0);
 };
 // Independent probes resolve the intended stack on this host. Expectations do
 // not come from the font currently inherited by any node under inspection.
 const probe=async(family,text)=>{
  await page.evaluate(async({family,text})=>{const p=document.createElementNS('http://www.w3.org/2000/svg','text');p.id='font-probe';p.setAttribute('x','24');p.setAttribute('y','30');p.style.fontFamily=family;p.textContent=text;document.documentElement.append(p);p.getBBox();await new Promise(requestAnimationFrame)},{family,text});
  const result=await fonts('#font-probe');await page.locator('#font-probe').evaluate(e=>e.remove());return result.map(f=>f.familyName);
 };
 const expected={baseline:await probe(baseline,'Agent Loop field status result'),code:await probe('"Courier New", monospace','if (ok) run();'),math:await probe('"Times New Roman", serif','t = S / R'),cjk:await probe('"PingFang SC", sans-serif','字段说明')};
 const inspect=async(baseFamilies=expected.baseline)=>{
  const rows=await page.locator('text[data-font-role]').evaluateAll(es=>es.map(e=>{const b=e.getBBox(),s=getComputedStyle(e);return {id:e.id,role:e.dataset.fontRole,exception:e.dataset.fontException||null,declared:s.fontFamily,size:s.fontSize,weight:s.fontWeight,box:{x:b.x,y:b.y,width:b.width,height:b.height}}}));
  const findings=[];
  for(const row of rows){row.fonts=await fonts('#'+row.id);const allowed=row.exception?expected[row.exception]:baseFamilies;assert(allowed,'Unknown explicit exception');if(!row.fonts.length||row.fonts.some(f=>!allowed.includes(f.familyName)))findings.push({id:row.id,role:row.role,expected:allowed,actual:row.fonts});}
  return {rows,findings};
 };
 const normal=await inspect();assert.deepEqual(normal.findings,[]);assert.equal(normal.rows.filter(x=>x.exception).length,3);
 const inside=rows=>rows.every(t=>t.box.x>=0&&t.box.y>=0&&t.box.x+t.box.width<=960&&t.box.y+t.box.height<=740);
 assert(inside(normal.rows),'Normal labels fit the source canvas');
 await page.locator('svg').screenshot({path:join(out,'typography-after.png')});
 // Reproduce the real failure pattern: title stays correct, other roles inherit
 // another installed font. Both before/after still fit, so geometry cannot pass it.
 const alternate=normal.rows.find(r=>!r.exception).fonts[0].familyName==='Arial'?'"Times New Roman", serif':'Arial, sans-serif';
 const brokenRoles=['copy','field','edge','subtitle','note'];
 await page.evaluate(({alternate,brokenRoles})=>{for(const t of document.querySelectorAll('text[data-font-role]'))if(brokenRoles.includes(t.dataset.fontRole)&&!t.dataset.fontException)t.style.fontFamily=alternate},{alternate,brokenRoles});
 const broken=await inspect();assert(inside(broken.rows),'Wrong-font labels deliberately remain in bounds');
 assert.deepEqual([...new Set(broken.findings.map(x=>x.role))].sort(),[...brokenRoles].sort());
 assert(!broken.findings.some(x=>x.role==='title'),'Correct title cannot hide inconsistent smaller roles');
 await page.locator('svg').screenshot({path:join(out,'typography-before-injected.png')});
 await page.evaluate(()=>document.querySelectorAll('text[data-font-role]').forEach(t=>t.style.removeProperty('font-family')));
 assert.deepEqual((await inspect()).findings,[]);
 // A real code face is accepted only in its explicitly declared role.
 await page.locator('#code-sample').evaluate(e=>e.removeAttribute('data-font-exception'));
 assert((await inspect()).findings.some(x=>x.id==='code-sample'));
 await page.locator('#code-sample').evaluate(e=>e.dataset.fontException='code');
 // Exercise the declared fallback without changing explicit math/code/CJK roles.
 await page.locator('#type-system').evaluate(e=>e.setAttribute('font-family','"Visual Authoring Missing Face", Arial, "PingFang SC", sans-serif'));
 const fallback=await inspect(await probe('Arial, "PingFang SC", sans-serif','Agent Loop field status result'));
 assert.deepEqual(fallback.findings,[]);assert(inside(fallback.rows));
 await page.locator('svg').screenshot({path:join(out,'typography-fallback.png')});
 await page.locator('#type-system').evaluate((e,b)=>e.setAttribute('font-family',b),baseline);
 const xml=await page.locator('svg').evaluate(e=>new XMLSerializer().serializeToString(e));
 const exported=join(scratch,'type-roles.svg');await writeFile(exported,xml);
 await page.goto(pathToFileURL(exported).href);assert.deepEqual((await inspect()).findings,[]);
 await page.locator('svg').screenshot({path:join(out,'typography-export.png')});
 const sizes=[];
 for(const width of [1440,640,360]){
  await page.setViewportSize({width,height:950});const result=await inspect();assert.deepEqual(result.findings,[]);
  const node=result.rows.find(t=>t.id==='loop-title');assert.equal(node.size,'26px');
  sizes.push({viewport:width,figureWidth:await page.locator('svg').evaluate(e=>e.getBoundingClientRect().width),nodeFontPx:node.size});
 }
 // A host may overwrite a correct source when importing it. Recheck the gallery
 // and its downloaded SVG, not just this standalone document.
 await page.setViewportSize({width:1440,height:950});
 await page.goto(pathToFileURL(join(root,'examples/index.html')).href+'?case=type-roles');
 const embedded=await inspect();assert.equal(embedded.findings.length,0,'Gallery must preserve source font roles: '+JSON.stringify(embedded.findings.slice(0,1)));
 const gallerySizes=[];
 for(const width of [1440,640,360]){
  await page.setViewportSize({width,height:950});
  assert.equal((await inspect()).findings.length,0);
  const layout=await page.locator('#stage').evaluate(e=>({width:e.clientWidth,scrollWidth:e.scrollWidth,pageWidth:document.documentElement.scrollWidth,viewport:innerWidth}));
  assert.equal(layout.pageWidth,width);if(width<960)assert(layout.scrollWidth>layout.width);
  assert.equal(await page.locator('#loop-title').evaluate(e=>getComputedStyle(e).fontSize),'26px');
  await page.locator('#stage').evaluate(e=>e.scrollLeft=0);
  await page.screenshot({path:join(out,`typography-gallery-${width}.png`),fullPage:true});
  if(width<960){await page.locator('#tools-title').evaluate(e=>e.scrollIntoView({block:'nearest',inline:'center'}));assert(await page.locator('#tools-title').evaluate(e=>{const a=e.getBoundingClientRect(),s=document.querySelector('#stage').getBoundingClientRect();return a.left>=s.left&&a.right<=s.right}),'Right-hand node remains reachable');}
  gallerySizes.push(layout);
 }
 const downloading=page.waitForEvent('download');await page.locator('#font-export').click();const download=await downloading;
 const galleryExport=join(scratch,'gallery-type-roles.svg');await download.saveAs(galleryExport);
 await page.goto(pathToFileURL(galleryExport).href);assert.equal((await inspect()).findings.length,0,'Gallery SVG export preserves all roles and exceptions');
 await cdp.detach();assert.deepEqual(errors,[]);assert.deepEqual(remote,[]);
 await writeFile(join(out,'typography-checks.json'),JSON.stringify({expected,normal,broken,fallback,sizes,embedded,gallerySizes,gallerySvgExport:true,independentSvg:true,png:true,errors,remote,limits:'Synthetic role regression in Chromium on this host; no native-editor, ChatGPT-host, phone or teaching-effect acceptance.'},null,2)+'\n');
 console.log('Typography: nine baseline roles, five in-bounds wrong-font roles, three declared exceptions, actual glyph suppliers, fallback and independent SVG/PNG passed.');
}finally{await browser.close();await rm(scratch,{recursive:true,force:true});if(!process.env.VISUAL_QA_DIR)await rm(out,{recursive:true,force:true})}
