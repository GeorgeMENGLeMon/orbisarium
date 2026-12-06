import {createRequire} from 'node:module';
import {readFile,mkdir,mkdtemp,rm,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
const require=createRequire(import.meta.url),{chromium}=require(process.env.VISUAL_PLAYWRIGHT_MODULE||'playwright');
const root=fileURLToPath(new URL('..',import.meta.url));
const out=process.env.VISUAL_QA_DIR?resolve(process.env.VISUAL_QA_DIR):await mkdtemp(join(tmpdir(),'visual-examples-'));
await mkdir(out,{recursive:true});
const browser=await chromium.launch({headless:true,...(process.env.VISUAL_BROWSER_EXECUTABLE?{executablePath:process.env.VISUAL_BROWSER_EXECUTABLE}:{})});
try{
 const page=await browser.newPage({viewport:{width:1280,height:940},deviceScaleFactor:1}),errors=[],remote=[],checks=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(/^https?:/.test(r.url()))remote.push(r.url());});
 await page.route(/^https?:/,r=>r.abort());
 const cases=JSON.parse(await readFile(join(root,'examples/cases.json'),'utf8')).cases;
 for(const c of cases.filter(c=>c.kind==='svg')){
  await page.goto(pathToFileURL(join(root,'examples',c.file)).href);await page.evaluate(()=>document.fonts.ready);
  const lineIcons=await page.locator('[data-icon]:not([data-icon="hammer-wrench"])').evaluateAll(items=>items.map(g=>({stroke:getComputedStyle(g).stroke,fill:getComputedStyle(g).fill})));
  assert(lineIcons.every(icon=>icon.stroke!=='none'&&icon.fill==='none'),'Line icons must retain their original root paint attributes');
  await page.locator('svg').screenshot({path:join(out,c.id+'.png')});
 }
 for(const width of [1280,760,640,390,360]){
  await page.setViewportSize({width,height:940});await page.goto(pathToFileURL(join(root,'examples/fixtures.html')).href);
  for(let i=0;i<cases.length;i++){
   await page.getByRole('tab').nth(i).click();
   await page.waitForTimeout(60);
   const size=await page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth,stage:document.querySelector('#stage').clientWidth,scroll:document.querySelector('#stage').scrollWidth}));
   assert.equal(size.document,width,'No page-wide overflow for '+cases[i].id+' at '+width);
   if(cases[i].kind==='html'){
    const inner=await page.frameLocator('iframe').locator('body').evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));
    assert.equal(inner.scroll,inner.width,'Embedded content must use local overflow for '+cases[i].id+' at '+width);
   }
   if(cases[i].kind==='svg'&&width<=640){assert(size.scroll>size.stage);await page.locator('#stage').evaluate(e=>e.scrollLeft=200);}
   if([760,360].includes(width))await page.screenshot({path:join(out,cases[i].id+'-'+width+'.png')});
   checks.push({case:cases[i].id,width,...size});
  }
 }
 await page.setViewportSize({width:760,height:940});await page.goto(pathToFileURL(join(root,'examples/fixtures.html')).href);
 await page.getByRole('tab').nth(4).click();
 const rich=page.frameLocator('iframe');await rich.locator('#table').waitFor();
 const before=await rich.locator('#table').innerText();await rich.locator('#style').selectOption('three');assert.equal(await rich.locator('#table').innerText(),before);assert.equal(await rich.locator('#table').getAttribute('class'),'three');
 assert(await rich.locator('math').isVisible());assert((await rich.locator('figcaption').innerText()).includes('Figure 1'));
 await page.getByRole('tab').nth(5).click();const interactive=page.frameLocator('iframe');await interactive.locator('#output').waitFor();assert.equal(await interactive.locator('#output').innerText(),'O1 = (1.000, 0.000)');
 await interactive.locator('#query').selectOption({value:'2'});assert.equal(await interactive.locator('#output').innerText(),'O3 = (1.759, 1.000)');
 const offline=await browser.newContext({javaScriptEnabled:false,viewport:{width:640,height:850}});
 try {
  const still=await offline.newPage();
  await still.goto(pathToFileURL(join(root,'examples/06-interactive.html')).href);
  assert.equal(await still.locator('#rows tr').count(),3);
  assert.deepEqual(await still.locator('#rows tr:first-child td').allTextContents(),['Key 1','0.707','1.000','(1, 0)']);
  assert.equal(await still.locator('#output').innerText(),'O1 = (1.000, 0.000)');
  assert(await still.locator('#next').isHidden());
 } finally {await offline.close()}
 const data=await interactive.locator('body').evaluate(()=>window.attentionFixture);assert(Math.abs(data.weights.reduce((a,b)=>a+b,0)-1)<1e-12);assert(Math.abs(data.output[1]-1)<1e-12);
 await interactive.locator('#reset').focus();await page.keyboard.press('Enter');assert.equal(await interactive.locator('#query').inputValue(),'0');
 await interactive.locator('#mask').uncheck();assert(!(await interactive.locator('#rows').innerText()).includes('masked'));await page.keyboard.press('Escape');assert(await interactive.locator('#mask').isChecked());
 await page.getByRole('tab').nth(0).click();const native=await page.locator('#stage svg').evaluate(i=>i.getBoundingClientRect().width);await page.locator('#fit').click();const fit=await page.locator('#stage svg').evaluate(i=>i.getBoundingClientRect().width);assert(fit<native);
 assert.deepEqual(errors,[]);assert.deepEqual(remote,[]);
 await writeFile(join(out,'examples-checks.json'),JSON.stringify({checks,tableContentPreserved:true,attentionFixtures:true,keyboard:true,remoteRequests:remote,errors,limits:'Desktop browser rendering and interaction only. No physical touch, native editor or learning-effect validation.'},null,2)+'\n');
 console.log('Eight example families: wide/narrow, local scrolling, two table styles, math, exact attention fixture, keyboard and offline checks passed.');
}finally{await browser.close();if(!process.env.VISUAL_QA_DIR)await rm(out,{recursive:true,force:true});}
