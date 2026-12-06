import { chromium } from '@playwright/test';
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';

const url = process.argv[2] ?? 'http://127.0.0.1:5176/';
const output = path.resolve(process.argv[3] ?? '../artifacts/runs/2026-10-09/make-engineering-handoff');
if (new URL(url).hostname !== '127.0.0.1') throw new Error('Local recovered export only');
await mkdir(output, { recursive: true });

const receipt = { scope: 'Exact recovered Make export, not integrated product acceptance', url, viewports: [], interactions: {}, findings: [] };
const browser = await chromium.launch({ channel: 'chrome', headless: true });
try {
  for (const [name, width, height] of [['desktop', 1440, 1024], ['tablet', 1024, 768], ['compact', 876, 820], ['phone', 390, 844]]) {
    const context = await browser.newContext({ viewport: { width, height }, timezoneId: 'Asia/Shanghai' });
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    const pageErrors = [], consoleErrors = [], failedResponses = [], externalRequests = [];
    page.on('pageerror', error => pageErrors.push(error.message));
    page.on('console', message => { if (message.type() === 'error') consoleErrors.push(message.text()); });
    page.on('response', response => { if (response.status() >= 400) failedResponses.push({ url: response.url(), status: response.status() }); });
    await page.route('**/*', async route => {
      if (new URL(route.request().url()).origin !== new URL(url).origin) externalRequests.push(route.request().url());
      await route.continue();
    });
    await page.goto(url, { waitUntil: 'networkidle' });
    await page.locator('main h1').waitFor({ state: 'attached' });
    assert.equal(await page.getByRole('navigation', { name: 'Primary' }).isVisible(), true);
    const initialTitle = await page.locator('main h1').innerText();
    const readerTitleVisible = await page.locator('main h1').isVisible();
    assert.ok(initialTitle.trim());
    const geometry = async () => page.evaluate(() => {
      const main = document.querySelector('main');
      const article = document.querySelector('main article');
      const rail = document.querySelector('.gi-context-rail');
      const rect = element => {
        const r = element?.getBoundingClientRect();
        return r ? { x: r.x, width: r.width, right: r.right } : null;
      };
      return { viewport: innerWidth, documentWidth: document.documentElement.scrollWidth, main: rect(main), article: rect(article), context: rect(rail) };
    });
    const streamGeometry = await geometry();
    await page.screenshot({ path: path.join(output, `${name}-make-stream.png`), fullPage: true });
    const events = page.locator('button.group');
    const eventCount = await events.count();
    assert.ok(eventCount >= 2);
    if (name === 'desktop') {
      await events.nth(1).click();
      assert.notEqual(await page.locator('main h1').innerText(), initialTitle);
      receipt.interactions.eventSelection = 'PASS';
      await events.first().click();
      const before = await page.locator('main article').innerText();
      await page.getByRole('button', { name: 'Open evidence', exact: true }).click();
      assert.equal(await page.locator('main article').innerText(), before);
      receipt.interactions.evidencePreservesReaderContent = 'PASS';
    }
    await page.getByRole('button', { name: 'Library', exact: true }).click();
    await page.getByRole('heading', { name: 'Tri Dao', exact: true }).waitFor({ state: 'attached' });
    const libraryGeometry = await geometry();
    await page.screenshot({ path: path.join(output, `${name}-make-library.png`), fullPage: true });
    if (name === 'desktop') {
      const profile = page.locator('main');
      await profile.evaluate(element => { element.scrollTop = 200; });
      const beforeScroll = await profile.evaluate(element => element.scrollTop);
      await page.getByRole('button', { name: 'Stream', exact: true }).click();
      await page.getByRole('button', { name: 'Library', exact: true }).click();
      const afterScroll = await page.locator('main').evaluate(element => element.scrollTop);
      receipt.interactions.workspaceScroll = { beforeScroll, afterScroll, restored: beforeScroll === afterScroll };
      await page.getByRole('button', { name: 'Search entities', exact: true }).click();
      await page.getByRole('textbox', { name: 'Search entities' }).fill('ReAct');
      const sections = page.locator('aside section').filter({ has: page.locator('h3') });
      const groups = {};
      for (const label of ['Matches', 'Related', 'Mentioned in']) {
        const section = sections.filter({ has: page.getByRole('heading', { name: label, exact: true }) });
        groups[label] = await section.locator('button').count();
        assert.equal(groups[label], 2);
      }
      receipt.interactions.searchGroups = groups;
      await page.screenshot({ path: path.join(output, 'desktop-make-react-search.png'), fullPage: true });
      await sections.filter({ has: page.getByRole('heading', { name: 'Matches', exact: true }) }).locator('button').first().click();
      await page.locator('main').getByRole('heading', { name: 'ReAct', exact: true }).waitFor();
      await page.locator('main').getByRole('button', { name: /Describes method/ }).click();
      await page.getByText('Inspect source and verification', { exact: true }).click();
      await page.getByRole('button', { name: 'Open fixture_evidence_react_method', exact: true }).click();
      await page.getByRole('button', { name: 'Read excerpt', exact: true }).click();
      await page.locator('main').getByText('generate both reasoning traces', { exact: false }).waitFor();
      await page.screenshot({ path: path.join(output, 'desktop-make-evidence-excerpt.png'), fullPage: true });
      await page.getByRole('button', { name: 'Back to Library', exact: true }).click();
      await page.locator('main').getByRole('heading', { name: 'ReAct', exact: true }).waitFor();
      receipt.interactions.relationEvidenceExcerptBack = 'PASS';
      await page.keyboard.press('Escape');
      receipt.interactions.escapeWhileOperationsClosed = { openedDrawer: await page.getByRole('heading', { name: 'Operations', exact: true }).isVisible() };
      if (receipt.interactions.escapeWhileOperationsClosed.openedDrawer) {
        receipt.findings.push('Escape opens Operations while it is closed; global toggle handler conflicts with search dismissal.');
        await page.getByRole('button', { name: 'Close operations', exact: true }).click();
      }
    }
    receipt.viewports.push({ name, width, height, eventCount, initialTitle, readerTitleVisible, streamGeometry, libraryGeometry, pageErrors, consoleErrors, failedResponses, externalRequests: [...new Set(externalRequests)] });
    assert.deepEqual(pageErrors, []);
    await context.close();
  }
  if (receipt.viewports.some(row => row.streamGeometry.article?.width < 280)) receipt.findings.push('At least one viewport compresses the Reader below a usable measure despite body-level overflow being hidden.');
  if (receipt.interactions.workspaceScroll.restored === false) receipt.findings.push('Switching Stream/Library loses profile scroll position.');
  receipt.recovery = 'PASS';
  receipt.productReadiness = receipt.findings.length ? 'NOT_READY' : 'NOT_ASSESSED';
} catch (error) {
  receipt.recovery = 'FAIL';
  receipt.error = String(error);
  throw error;
} finally {
  await browser.close();
  await writeFile(path.join(output, 'make-browser-recovery.json'), JSON.stringify(receipt, null, 2) + '\n');
  console.log(JSON.stringify(receipt));
}
