import { chromium } from '@playwright/test';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';

const url = process.argv[2] || 'http://127.0.0.1:5174';
const output = path.resolve(process.argv[3] || '../artifacts/runs/2026-09-27/workbench-dogfood-v01');
if (new URL(url).hostname !== '127.0.0.1') throw new Error('Local preview only');
await mkdir(output, {recursive:true});
const browser = await chromium.launch({channel:'chrome',headless:true});
const receipt = [];
try {
  for (const [name,viewport] of [['desktop',{width:1440,height:1024}],['narrow',{width:390,height:844}]]) {
    const context = await browser.newContext({viewport});
    const page = await context.newPage();
    const errors = [], external = [];
    page.on('pageerror',error => errors.push(error.message));
    await page.route('**/*',async route => {
      if (new URL(route.request().url()).origin !== new URL(url).origin) {
        external.push(route.request().url());
        await route.abort();
      } else await route.continue();
    });
    await page.goto(url);
    await page.locator('.prose').waitFor({state:'visible'});
    const title = await page.locator('.reader-document > h1').innerText();
    assert.match(title,/Building Effective (AI )?Agents/i);
    assert.equal(await page.getByRole('button',{name:'取消收藏文章'}).isVisible(),true);
    await page.locator('.reader-scroll').evaluate(element => {element.scrollTop=0;});
    await page.screenshot({path:path.join(output,`${name}-live-reading.png`),fullPage:true});
    await page.getByRole('button',{name:'来源与目标'}).click();
    await page.getByRole('complementary').waitFor({state:'visible'});
    await page.screenshot({path:path.join(output,`${name}-live-context.png`),fullPage:true});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.deepEqual(errors,[]);
    assert.deepEqual(external,[]);
    receipt.push({name,viewport,title,pageErrors:errors,externalRequests:external,overflow:false});
    await context.close();
  }
} finally {
  await browser.close();
}
await writeFile(path.join(output,'visual-live.json'),JSON.stringify(receipt,null,2));
console.log(JSON.stringify(receipt));
