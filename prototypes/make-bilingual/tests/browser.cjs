const { chromium } = require('@playwright/test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const url = process.argv.slice(2).find(arg => arg !== '--') || 'http://127.0.0.1:5182/';
if (new URL(url).hostname !== '127.0.0.1') throw new Error('Local prototype only');
const output = path.resolve(__dirname, '../../../artifacts/runs/2026-11-06/prototype-bilingual');
fs.mkdirSync(output, { recursive: true });

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  const checks = [];
  const errors = [];
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1024 }, timezoneId: 'Asia/Shanghai' });
    await context.route('**/*', r => new URL(r.request().url()).origin === new URL(url).origin ? r.continue() : r.abort());
    const page = await context.newPage();
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(url);
    await page.getByRole('heading', { name: 'Stream', exact: true }).waitFor();
    assert.equal(await page.locator('html').getAttribute('lang'), 'en');
    const source = await page.locator('[data-source-excerpt]').innerText();
    const title = await page.locator('main h1').innerText();
    const geometry = async () => page.evaluate(() => {
      const nav = document.querySelector('nav').getBoundingClientRect();
      const aside = document.querySelector('aside').getBoundingClientRect();
      return { nav: nav.width, aside: aside.width };
    });
    const before = await geometry();
    await page.getByRole('button', { name: 'Saved', exact: true }).click();
    await page.getByRole('button', { name: 'Switch interface to Chinese' }).focus();
    await page.keyboard.press('Enter');
    await page.getByRole('heading', { name: '动态', exact: true }).waitFor();
    assert.equal(await page.locator('html').getAttribute('lang'), 'zh-CN');
    assert.equal(await page.getByRole('button', { name: '收藏', exact: true }).getAttribute('aria-pressed'), 'true');
    assert.equal(await page.locator('main h1').innerText(), title);
    assert.equal(await page.locator('[data-source-excerpt]').innerText(), source);
    assert.deepEqual(await geometry(), before);
    await page.screenshot({ path: path.join(output, 'desktop-zh-stream.png') });
    checks.push('Keyboard switch preserves article, original excerpt, filter and pane widths');
    await page.getByRole('button', { name: '全部', exact: true }).click();

    await page.locator('[data-source-excerpt]').evaluate(p => {
      const node = p.firstChild;
      const range = document.createRange();
      range.setStart(node, 0); range.setEnd(node, Math.min(35, node.textContent.length));
      const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
      document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
    });
    page.once('dialog', dialog => dialog.accept('Bilingual prototype regression note'));
    await page.getByRole('button', { name: '添加笔记', exact: true }).click();
    await page.getByText('1 条批注', { exact: true }).waitFor();
    await page.getByRole('button', { name: '切换界面为英文' }).click();
    await page.getByText('1 saved annotation', { exact: true }).waitFor();
    assert.equal(await page.locator('[data-source-excerpt]').innerText(), source);
    checks.push('Annotation and source quotation survive round-trip language changes');

    await page.getByRole('button', { name: 'Library', exact: true }).click();
    await page.getByRole('heading', { name: 'Tri Dao', exact: true }).waitFor();
    const urls = await page.locator('main a').evaluateAll(a => a.map(x => x.href));
    await page.setViewportSize({ width: 1440, height: 700 });
    const scroll = await page.locator('main').evaluate(node => { node.scrollTop = 150; return node.scrollTop; });
    await page.getByRole('button', { name: 'Switch interface to Chinese' }).click();
    assert.equal(await page.locator('main').evaluate(node => node.scrollTop), scroll);
    assert.deepEqual(await page.locator('main a').evaluateAll(a => a.map(x => x.href)), urls);
    await page.getByRole('heading', { name: 'Tri Dao', exact: true }).waitFor();
    await page.getByRole('heading', { name: '资料库', exact: true }).waitFor();
    checks.push('Profile identity, outbound links and reading scroll are retained');

    await page.getByRole('button', { name: '搜索对象', exact: true }).click();
    await page.getByRole('textbox', { name: '搜索对象' }).fill('ReAct');
    for (const name of ['直接匹配', '相关对象', '提及位置']) await page.getByRole('heading', { name, exact: true }).waitFor();
    const snippets = await page.locator('aside .line-clamp-3').allTextContents();
    await page.screenshot({ path: path.join(output, 'desktop-zh-search.png') });
    await page.getByRole('button', { name: '切换界面为英文' }).click();
    assert.equal(await page.getByRole('textbox', { name: 'Search entities' }).inputValue(), 'ReAct');
    for (const name of ['Matches', 'Related', 'Mentioned in']) await page.getByRole('heading', { name, exact: true }).waitFor();
    assert.deepEqual(await page.locator('aside .line-clamp-3').allTextContents(), snippets);
    const match = page.locator('aside section').filter({ has: page.getByRole('heading', { name: 'Matches', exact: true }) });
    await match.getByRole('button').first().click();
    await page.locator('main').getByRole('heading', { name: 'ReAct', exact: true }).waitFor();
    checks.push('All three search groups translate while snippets and exact object navigation remain intact');

    await page.getByRole('button', { name: 'Switch interface to Chinese' }).click();
    await page.reload();
    await page.getByRole('heading', { name: '动态', exact: true }).waitFor();
    assert.equal(await page.locator('html').getAttribute('lang'), 'zh-CN');
    await page.getByRole('button', { name: '查看证据', exact: true }).click();
    await page.getByRole('heading', { name: '证据状态', exact: true }).waitFor();
    await page.getByRole('button', { name: '返回上下文', exact: true }).click();
    await page.getByRole('button', { name: '运行信息', exact: true }).click();
    await page.getByRole('heading', { name: '离线样例', exact: true }).waitFor();
    await page.getByRole('button', { name: '关闭运行信息', exact: true }).click();
    checks.push('Preference survives reload; Chinese evidence and operations surfaces work');

    await page.setViewportSize({ width: 876, height: 820 });
    await page.screenshot({ path: path.join(output, 'compact-zh.png') });
    const toggle = page.getByRole('button', { name: '切换界面为英文' });
    assert.ok(await toggle.isVisible());
    const overflow = await toggle.evaluate(button => button.scrollWidth > button.clientWidth || [...button.children].some(child => child.scrollWidth > child.clientWidth));
    assert.equal(overflow, false);
    await toggle.focus(); await page.keyboard.press('Space');
    await page.getByRole('heading', { name: 'Stream', exact: true }).waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole('button', { name: 'Switch interface to Chinese' }).click();
    await page.screenshot({ path: path.join(output, 'phone-zh-existing-layout.png') });
    checks.push('Compact labels fit; language control remains reachable at phone width (original multi-pane layout retained)');

    const restricted = await browser.newContext({ viewport: { width: 1440, height: 1024 } });
    await restricted.addInitScript(() => Object.defineProperty(window, 'localStorage', { get() { throw new Error('disabled') } }));
    await restricted.route('**/*', r => new URL(r.request().url()).origin === new URL(url).origin ? r.continue() : r.abort());
    const denied = await restricted.newPage();
    denied.on('pageerror', error => errors.push(error.message));
    await denied.goto(url);
    await denied.getByRole('button', { name: 'Switch interface to Chinese' }).click();
    await denied.getByRole('heading', { name: '动态', exact: true }).waitFor();
    await restricted.close();
    checks.push('Disabled local storage does not prevent switching');
    assert.deepEqual(errors, []);
    fs.writeFileSync(path.join(output, 'browser-check.json'), JSON.stringify({ url, checks, errors, externalNetwork: 'blocked during checks' }, null, 2));
    console.log(JSON.stringify({ checks, errors }, null, 2));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
