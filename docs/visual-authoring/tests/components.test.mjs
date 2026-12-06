import {createRequire} from 'node:module';
import {readFile,mkdir,mkdtemp,rm,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
const require=createRequire(import.meta.url),{chromium}=require(process.env.VISUAL_PLAYWRIGHT_MODULE||'playwright');
const root=fileURLToPath(new URL('..',import.meta.url));
const out=process.env.VISUAL_QA_DIR?resolve(process.env.VISUAL_QA_DIR):await mkdtemp(join(tmpdir(),'visual-components-'));
await mkdir(out,{recursive:true});
const browser=await chromium.launch({headless:true,...(process.env.VISUAL_BROWSER_EXECUTABLE?{executablePath:process.env.VISUAL_BROWSER_EXECUTABLE}:{})});
const near=(a,b)=>assert(Math.abs(a-b)<1e-9,`${a} != ${b}`);
try{
 const page=await browser.newPage({viewport:{width:1280,height:1000}}),errors=[],remote=[],checks=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(/^https?:/.test(r.url()))remote.push(r.url())});
 await page.route(/^https?:/,r=>r.abort());
 await page.goto(pathToFileURL(join(root,'examples/07-components.html')).href);
 assert(await page.locator('#mechanism [data-icon]').evaluateAll(es=>es.length===3&&es.every(e=>e.getBBox().width>0&&e.getBBox().height>0)),'Inline icons must be visibly rendered, not just retain paint attributes');
 const state=()=>page.evaluate(()=>window.componentFixture);
 near((await state()).timeMs,5.24288);
 await page.locator('#size').fill('128');near((await state()).timeMs,10.48576);
 await page.locator('#rate').fill('200');near((await state()).timeMs,5.24288);
 for(const [size,rate,expected] of [[1,200,.04096],[1024,10,838.8608]]){
  await page.locator('#size').fill(String(size));await page.locator('#rate').fill(String(rate));near((await state()).timeMs,expected);
 }
 const last=await state();await page.locator('#size').fill('0');assert.equal((await state()).sizeKiB,last.sizeKiB);assert(await page.locator('#input-error').isVisible());
 await page.locator('#size').fill('1.5');assert(await page.locator('#input-error').isVisible());
 await page.locator('#reset').click();near((await state()).timeMs,5.24288);
 await page.locator('[data-focus="link"]').click();await page.locator('#next').click();assert.equal((await state()).focus,'link');assert.equal((await state()).step,1);
 await page.locator('#mechanism [data-part="receiver"]').focus();await page.keyboard.press('Enter');assert.equal((await state()).focus,'receiver');assert.equal((await state()).step,1);
 await page.keyboard.press('Escape');assert.equal((await state()).focus,'all');
 await page.locator('[data-focus="all"]').focus();await page.keyboard.press('ArrowRight');assert.equal((await state()).focus,'source');
 await page.locator('#rate').focus();await page.keyboard.press('End');assert.equal((await state()).rateMbps,200);await page.keyboard.press('Home');assert.equal((await state()).rateMbps,10);
 for(const width of [1440,760,640,390,360])for(const dark of [false,true]){
  await page.setViewportSize({width,height:1000});await page.locator('#dark').evaluate((b,d)=>{if((b.getAttribute('aria-pressed')==='true')!==d)b.click()},dark);
  await page.waitForFunction(()=>{const svg=document.querySelector('#curve');return svg.viewBox.baseVal.width<=document.querySelector('#curve-box').clientWidth+1||svg.viewBox.baseVal.width===300});
  const metrics=await page.evaluate(()=>{
   const svg=document.querySelector('#curve'),vb=svg.viewBox.baseVal;
   const outside=[...svg.querySelectorAll('text')].filter(t=>{const b=t.getBBox();return b.x<0||b.y<0||b.x+b.width>vb.width+.1||b.y+b.height>vb.height+.1}).map(t=>t.textContent);
   return {viewport:innerWidth,body:document.documentElement.scrollWidth,curveWidth:vb.width,outside,fontPx:getComputedStyle(svg.querySelector('text')).fontSize};
  });
  assert.equal(metrics.body,width);assert.deepEqual(metrics.outside,[]);assert.equal(metrics.fontPx,'18px');
  if(width<=390){
   const first=await page.locator('#size').boundingBox(),second=await page.locator('#rate').boundingBox();assert(second.y>first.y+first.height,'Narrow parameters use separate readable rows');
   assert(await page.locator('.checks label').evaluateAll(es=>es.every(e=>e.getBoundingClientRect().width>250)),'Narrow check labels retain a readable line width');
   await page.locator('[data-focus="receiver"]').click();assert(await page.locator('#mechanism [data-part="receiver"]').evaluate(e=>{const b=e.getBoundingClientRect(),v=document.querySelector('#mechanism-box').getBoundingClientRect();return b.left>=v.left&&b.right<=v.right}),'Selected receiver reachable');
  }
  checks.push({width,dark,...metrics});
  if([1440,360].includes(width)&&!dark)await page.screenshot({path:join(out,`components-${width}.png`),fullPage:true});
 }
 await page.setViewportSize({width:900,height:1000});await page.locator('#reset').click();
 await page.locator('[data-check="units"]').check();await page.locator('[data-check="scaling"]').check();assert.equal(await page.locator('#check-count').textContent(),'2 / 3');
 const download=async(selector,name)=>{const event=page.waitForEvent('download');await page.locator(selector).click();const d=await event;const path=join(out,name);await d.saveAs(path);return path};
 const csv=await download('#csv','curve.csv');const lines=(await readFile(csv,'utf8')).trim().split('\n');assert.equal(lines.length,21);assert.equal(lines[10].split(',')[1],'100');near(Number(lines[10].split(',')[2]),5.24288);
 const json=await download('#save-state','state.json');assert.deepEqual(JSON.parse(await readFile(json,'utf8')).checked,['units','scaling']);
 const xml=await download('[data-export="curve"]','curve.svg');const content=await readFile(xml,'utf8');assert(content.includes('S = 64 KiB'));assert(content.includes('current-point'));
 const mechanism=await download('[data-export="mechanism"]','mechanism.svg');
 const exported=await browser.newPage();try{await exported.goto(pathToFileURL(mechanism).href);assert(await exported.locator('[data-icon]').evaluateAll(es=>es.length===3&&es.every(e=>e.getBBox().width>0)));await exported.locator('svg').screenshot({path:join(out,'mechanism-export.png')})}finally{await exported.close()}
 const png=await download('#png','curve.png');const image=await readFile(png);assert.equal(image.subarray(1,4).toString(),'PNG');assert.equal(image.readUInt32BE(16),2*(await page.locator('#curve').evaluate(s=>s.viewBox.baseVal.width)));assert.equal(image.readUInt32BE(20),680);
 await page.locator('#reset').click();assert.equal(await page.locator('#check-count').textContent(),'0 / 3');
 const staticContext=await browser.newContext({javaScriptEnabled:false,viewport:{width:360,height:1000}});
 try{const p=await staticContext.newPage();await p.goto(pathToFileURL(join(root,'examples/07-components.html')).href);assert(await p.locator('#result').textContent().then(t=>t.includes('5.243')));assert(await p.locator('#next').isHidden());assert.equal(await p.locator('svg').count(),2)}finally{await staticContext.close()}
 // All-role font inheritance and actual glyphs are exercised by typography.test.mjs.
 assert.deepEqual(errors,[]);assert.deepEqual(remote,[]);
 await writeFile(join(out,'components-checks.json'),JSON.stringify({checks,formula:true,invalidInput:true,keyboard:true,downloads:true,staticFallback:true,errors,remote,limits:'Browser on this host; physical touch, native editors and learning outcomes unverified.'},null,2)+'\n');
 console.log('Components: formula boundaries, focus/step identity, five widths, exports and offline fallback passed.');
}finally{await browser.close();if(!process.env.VISUAL_QA_DIR)await rm(out,{recursive:true,force:true})}
