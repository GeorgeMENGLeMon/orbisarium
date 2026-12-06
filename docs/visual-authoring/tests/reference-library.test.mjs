import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';

const require = createRequire(import.meta.url);
const {chromium} = require(process.env.VISUAL_PLAYWRIGHT_MODULE || 'playwright');
const index = new URL('../examples/index.html', import.meta.url).href;
const catalog = JSON.parse(await readFile(fileURLToPath(new URL('../examples/reference-library.json',import.meta.url))));
const browser = await chromium.launch({
  headless:true,
  ...(process.env.VISUAL_BROWSER_EXECUTABLE ? {executablePath:process.env.VISUAL_BROWSER_EXECUTABLE} : {})
});
try {
  const context = await browser.newContext({offline:true});
  const page = await context.newPage();
  const errors = [], uploads = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => {if (/^https?:/.test(r.url())) uploads.push(r.url());});
  await page.goto(index);
  assert.equal(await page.locator('.work:visible').count(),catalog.featured.length);
  for (const width of [1280,640,360]) {
    await page.setViewportSize({width,height:900});
    for (const group of catalog.collections) {
      await page.locator('nav a[href="#'+group.id+'"]').click();
      for (const s of group.scenes) {
        await page.locator('h3 a[href="#'+s.id+'"]').click();
        assert.equal(await page.locator('.work:visible').count(),s.works.length);
        assert(await page.evaluate(()=>document.documentElement.scrollWidth===innerWidth));
      }
    }
  }
  await page.locator('nav a[href="#compare"]').click();
  await page.locator('.pane input').first().focus();
  await page.keyboard.press('ArrowRight');
  assert.deepEqual(await page.locator('.pane output').allInnerTexts(),['125%','100%']);
  await page.locator('.version-picker select').last().selectOption('reference-media/studyos-cachesmith-architecture.svg');
  assert.equal(await page.locator('.pane h3').last().innerText(),'StudyOS · 经典论文色改绘');
  assert.deepEqual(await page.locator('.pane output').allInnerTexts(),['125%','100%']);
  await page.locator('nav a[href="#all"]').click();
  await page.locator('#find').fill('justfont'); assert.equal(await page.locator('.work:visible').count(),1);
  await page.goBack(); assert(await page.locator('#pair').isVisible());
  await page.goto(index+'?case=rich'); await page.waitForURL(/fixtures\.html\?case=rich/);
  assert.deepEqual(errors,[]); assert.deepEqual(uploads,[]);
  const plain = await browser.newContext({javaScriptEnabled:false,offline:true});
  const p = await plain.newPage(); await p.goto(index);
  assert.equal(await p.locator('.work:visible').count(),catalog.works.length);
  console.log('Reference museum: every reader task at three widths, search, zoom, keyboard, return, old gallery and offline fallback passed.');
} finally {
  await browser.close();
}
