import {createRequire} from 'node:module';
import {readFile,mkdir,mkdtemp,rm,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
const require=createRequire(import.meta.url),{chromium}=require(process.env.VISUAL_PLAYWRIGHT_MODULE||'playwright');
const root=fileURLToPath(new URL('..',import.meta.url));
const out=process.env.VISUAL_QA_DIR?resolve(process.env.VISUAL_QA_DIR):await mkdtemp(join(tmpdir(),'visual-gallery-'));
await mkdir(out,{recursive:true});
const browser=await chromium.launch({headless:true,...(process.env.VISUAL_BROWSER_EXECUTABLE?{executablePath:process.env.VISUAL_BROWSER_EXECUTABLE}:{})});
try {
 const page=await browser.newPage({viewport:{width:1595,height:904}}),errors=[],remote=[],fonts=[],checks=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(/^https?:/.test(r.url()))remote.push(r.url());});
 await page.route(/^https?:/,r=>r.abort());
 const url=pathToFileURL(join(root,'examples/fixtures.html')).href;
 await page.goto(url);
 const tabs=page.getByRole('tab');
 const phase=await tabs.count()?'after':'before';
 await page.screenshot({path:join(out,phase+'-1595.png')});
 await page.setViewportSize({width:360,height:904});await page.screenshot({path:join(out,phase+'-360.png')});
 const cases=JSON.parse(await readFile(join(root,'examples/cases.json'),'utf8')).cases;
 assert.equal(await tabs.count(),cases.length,'All cases are directly exposed');
 assert.equal(await page.locator('[data-font="paper"]').getAttribute('aria-pressed'),'true','Icon and colored-outline mechanism examples should prefer the approved paper-handwritten font');
 for(const width of [1595,760,640,390,360]){
  await page.setViewportSize({width,height:904});
  for(let i=0;i<cases.length;i++){
   await tabs.nth(i).click();await page.locator('#stage > *').waitFor();
   assert.equal(await page.locator('#question').innerText(),cases[i].question,'One click directly switches the case');
   const duplicateIDs=await page.locator('[id]').evaluateAll(es=>es.map(e=>e.id).filter((id,i,a)=>a.indexOf(id)!==i));assert.deepEqual(duplicateIDs,[],'UI and figure must not share IDs');
   const layout=await page.evaluate(()=>{
    const items=[...document.querySelectorAll('[role=tab],#toolbar button:not([hidden]),#toolbar a:not([hidden]),#question')].filter(e=>e.getClientRects().length);
    const overlaps=[];
    for(let i=0;i<items.length;i++)for(let j=i+1;j<items.length;j++){
     const a=items[i].getBoundingClientRect(),b=items[j].getBoundingClientRect();
     if(Math.min(a.right,b.right)-Math.max(a.left,b.left)>1&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1)overlaps.push([items[i].textContent,items[j].textContent]);
    }
    return {width:innerWidth,scroll:document.documentElement.scrollWidth,overlaps,visibleTabs:[...document.querySelectorAll('[role=tab]')].every(e=>{const r=e.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.height>=40;})};
   });
   assert.equal(layout.scroll,width);assert.deepEqual(layout.overlaps,[]);assert(layout.visibleTabs);
   checks.push({case:cases[i].id,...layout});
  }
 }
 await tabs.nth(0).focus();await page.keyboard.press('ArrowDown');assert.equal(await tabs.nth(1).getAttribute('aria-selected'),'true');
 await page.keyboard.press('End');assert.equal(await tabs.nth(cases.length-1).getAttribute('aria-selected'),'true');
 await page.keyboard.press('Home');assert.equal(await tabs.nth(0).getAttribute('aria-selected'),'true');
 await page.setViewportSize({width:1595,height:1000});await tabs.nth(1).click();
 const sizes=await page.locator('#stage svg text').evaluateAll(es=>es.map(e=>[e.textContent,e.getAttribute('font-size')]));
 const cdp=await page.context().newCDPSession(page);await cdp.send('DOM.enable');await cdp.send('CSS.enable');
 for(const name of ['system','paper','arial','avenir','georgia']){
  for(let i=0;i<3;i++){
   await tabs.nth(i).click();await page.locator(`[data-font="${name}"]`).click();
   await page.evaluate(()=>document.fonts.ready);
   const outside=await page.locator('#stage svg').evaluate(svg=>{
    const vb=svg.viewBox.baseVal;return [...svg.querySelectorAll('text')].flatMap(t=>{const r=t.getBBox();return r.x<0||r.y<0||r.x+r.width>vb.width||r.y+r.height>vb.height?[t.textContent]:[];});
   });
   assert.deepEqual(outside,[],name+' has no clipped text in '+cases[i].id);
   await page.locator('#stage svg').screenshot({path:join(out,cases[i].id+'-'+name+'.png')});
  }
  await tabs.nth(1).click();
  assert.deepEqual(await page.locator('#stage svg text').evaluateAll(es=>es.map(e=>[e.textContent,e.getAttribute('font-size')])),sizes,'Font changes retain text and size hierarchy');
  const doc=await cdp.send('DOM.getDocument');const n=await cdp.send('DOM.querySelector',{nodeId:doc.root.nodeId,selector:'#stage svg #client text'});
  const actual=await cdp.send('CSS.getPlatformFontsForNode',{nodeId:n.nodeId});fonts.push({requested:name,actual:actual.fonts});
 }
 await page.locator('[data-font="paper"]').click();
 const dl=page.waitForEvent('download');await page.locator('#font-export').click();const download=await dl;
 const saved=join(out,'font-export.svg');await download.saveAs(saved);const xml=await readFile(saved,'utf8');
 assert(xml.includes('Chalkboard SE'));assert(!xml.includes('data-ui'));
 await page.goto(pathToFileURL(saved).href);assert.equal(await page.locator('svg #client').count(),1);
 await page.goto(url);await tabs.nth(3).click();assert(await page.locator('#font-options').isHidden(),'Mechanism font choices do not restyle scientific numbers');
 await tabs.nth(5).click();const inner=page.frameLocator('iframe');await inner.locator('#query').selectOption('2');
 await tabs.nth(1).click();await page.locator('#fit').click();
 assert(await page.locator('#fit').getAttribute('aria-pressed')==='true');await page.locator('[data-font="paper"]').click();
 for(const width of [1595,360]){await page.setViewportSize({width,height:1000});await page.mouse.move(2,2);await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));await page.screenshot({path:join(out,'final-'+width+'.png'),animations:'disabled'});}
 assert.deepEqual(errors,[]);assert.deepEqual(remote,[]);
 await writeFile(join(out,'gallery-checks.json'),JSON.stringify({checks,fonts,keyboard:true,svgExport:true,remote,errors,limits:'Desktop Chrome only; installed system fonts are not redistributed. Physical touch and native-editor roundtrip untested.'},null,2)+'\n');
 console.log('Gallery: direct tabs, no overlapping controls at five widths, keyboard, five font choices, source-size preservation, font identity and SVG export passed.');
}finally{await browser.close();if(!process.env.VISUAL_QA_DIR)await rm(out,{recursive:true,force:true});}
