const { chromium } = require('@playwright/test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const base = process.argv.slice(2).find(arg => arg !== '--') || 'http://127.0.0.1:5186/';
if (new URL(base).hostname !== '127.0.0.1') throw new Error('Loopback only');
const output = path.resolve(__dirname, '../../../artifacts/runs/2026-11-06/local-workpad');
fs.mkdirSync(output, { recursive: true });

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  const checks = [], errors = [], writes = [];
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1024 }, acceptDownloads: true });
    await context.route('**/*', route => {
      const req = route.request();
      if (req.method() !== 'GET') writes.push(new URL(req.url()).pathname);
      return new URL(req.url()).origin === new URL(base).origin ? route.continue() : route.abort();
    });
    const page = await context.newPage();
    page.on('pageerror', value => errors.push(value.message));
    await page.goto(base + '?mode=local');
    await page.locator('[data-local-source]').waitFor();
    const originalTitle = await page.locator('main h1').first().innerText();
    const originalText = await page.locator('[data-local-source]').innerText();
    assert.ok(originalText.length > 1000);
    await page.getByRole('button', { name: 'Open research partner', exact: true }).click();
    await page.getByRole('button', { name: 'Create research note', exact: true }).click();
    const title = `Local acceptance check ${Date.now()}`;
    const firstText = 'Manual acceptance note, not a research finding.\n\nQuestion: which statements are supported by this exact stored version?';
    await page.getByRole('textbox', { name: 'Note title', exact: true }).fill(title);
    await page.getByRole('textbox', { name: 'Your question and working notes', exact: true }).fill(firstText);
    await page.getByRole('button', { name: 'Save research note', exact: true }).click();
    await page.locator('[data-research-note]').waitFor();
    assert.ok((await page.locator('[data-research-note]').innerText()).includes('Manual acceptance note'));
    const noteId = new URL(page.url()).searchParams.get('note');
    assert.ok(noteId.startsWith('note_'));
    checks.push('Real stored source -> manual private note -> SQLite-backed saved note in Reader');

    await page.reload();
    await page.locator('[data-research-note]').waitFor();
    assert.equal(await page.locator('main h1').first().innerText(), title);
    await page.getByRole('button', { name: 'Edit research note', exact: true }).click();
    const secondText = firstText + '\n\nSecond pass: retain uncertainty; no canonical claim was created.';
    await page.getByRole('textbox', { name: 'Your question and working notes', exact: true }).fill(secondText);
    await page.getByRole('button', { name: 'Save research note', exact: true }).click();
    await page.getByText('Revision 2', { exact: false }).first().waitFor();
    await page.getByRole('button', { name: 'Open previous revision', exact: true }).click();
    await page.getByText('Revision 1', { exact: false }).first().waitFor();
    assert.ok(!(await page.locator('[data-research-note]').innerText()).includes('Second pass'));
    await page.reload();
    await page.locator('[data-research-note]').waitFor();
    assert.ok((await page.locator('[data-research-note]').innerText()).includes('Second pass'));
    checks.push('Reload restores saved note; edit appends revision 2 and revision 1 remains readable');

    await page.getByRole('button', { name: 'Edit research note', exact: true }).click();
    await page.getByRole('button', { name: 'Open research partner', exact: true }).click();
    const partner = page.getByRole('dialog', { name: 'Research partner', exact: true });
    await partner.getByRole('textbox', { name: 'Search local materials', exact: true }).fill('OpenAI');
    const additionalSource = partner.locator('.gi-local-search-results button').filter({ hasText: 'OpenAI', hasNotText: originalTitle }).first();
    const additionalTitle = await additionalSource.locator('span').innerText();
    await additionalSource.click();
    await page.locator('.gi-local-title-row h1').filter({ hasText: additionalTitle }).waitFor();
    await page.getByRole('button', { name: 'Open research partner', exact: true }).click();
    await partner.getByRole('button', { name: 'Attach current source version', exact: true }).click();
    await partner.getByRole('button', { name: 'Continue unsaved draft', exact: true }).click();
    await page.getByRole('textbox', { name: 'Note title', exact: true }).click();
    assert.equal(await page.locator('main .gi-local-citations li').count(), 2);
    await page.getByRole('button', { name: 'Save research note', exact: true }).click();
    await page.getByText('Revision 3', { exact: false }).first().waitFor();
    checks.push('Local title/source search adds a second exact source version to the same retained note draft');

    await page.locator('main .gi-local-citations button').first().click();
    await page.locator('[data-local-source]').waitFor();
    assert.equal(await page.locator('main h1').first().innerText(), originalTitle);
    assert.equal(await page.locator('[data-local-source]').innerText(), originalText);
    if (await page.getByRole('button', { name: 'Save article', exact: true }).count()) await page.getByRole('button', { name: 'Save article', exact: true }).click();
    await page.getByRole('button', { name: 'Remove from saved', exact: true }).waitFor();
    await page.reload();
    await page.getByRole('button', { name: 'Remove from saved', exact: true }).waitFor();
    checks.push('Citation opens the exact stored version; original text is unchanged and bookmarking persists');

    await page.goto(base + '?mode=local&note=' + encodeURIComponent(noteId));
    await page.locator('[data-research-note]').waitFor();
    const downloadPromise = page.waitForEvent('download');
    await page.getByRole('button', { name: 'Export Markdown', exact: true }).click();
    await (await downloadPromise).saveAs(path.join(output, 'acceptance-note.private.md'));
    const exported = fs.readFileSync(path.join(output, 'acceptance-note.private.md'), 'utf8');
    assert.ok(exported.includes(secondText)); assert.ok(exported.includes('SHA-256:'));
    assert.ok(exported.includes('Representation SHA-256:'));

    await page.getByRole('button', { name: 'Edit research note', exact: true }).click();
    const unsaved = secondText + '\n\n    Unsaved indented text must survive a conflict.\n';
    await page.getByRole('textbox', { name: 'Your question and working notes', exact: true }).fill(unsaved);
    const session = await page.request.get(base + 'api/v1/workbench/session').then(r => r.json());
    const latest = await page.request.get(base + 'api/v1/workbench/workpad/notes/' + noteId).then(r => r.json());
    const concurrent = await page.request.post(base + 'api/v1/workbench/workpad/notes', {
      headers: { origin: new URL(base).origin, 'x-workbench-token': session.token },
      data: { commandId: crypto.randomUUID(), noteId, baseRevision: latest.revision, title, text: 'Concurrent acceptance editor; not a research finding.', sources: latest.sources.map(({ eventId, versionId, contentHash, representationId, representationHash }) => ({ eventId, versionId, contentHash, representationId, representationHash })) },
    });
    assert.equal(concurrent.ok(), true);
    writes.push('/api/v1/workbench/workpad/notes');
    await page.getByRole('button', { name: 'Save research note', exact: true }).click();
    await page.getByText('A newer revision exists. Your unsaved text is retained.', { exact: true }).waitFor();
    assert.equal(await page.getByRole('textbox', { name: 'Your question and working notes', exact: true }).inputValue(), unsaved);
    await page.getByRole('button', { name: 'Read latest saved revision', exact: true }).click();
    await page.locator('[data-research-note]').filter({ hasText: 'Concurrent acceptance editor' }).waitFor();
    await page.getByRole('button', { name: 'Continue unsaved draft', exact: true }).click();
    await page.getByRole('button', { name: 'Save as a new research note', exact: true }).click();
    await page.getByRole('textbox', { name: 'Note title', exact: true }).fill(title + ' fork');
    await page.getByRole('button', { name: 'Save research note', exact: true }).click();
    await page.locator('[data-research-note]').filter({ hasText: 'Unsaved indented text' }).waitFor();
    const forkId = new URL(page.url()).searchParams.get('note');
    assert.notEqual(forkId, noteId);
    const original = await page.request.get(base + 'api/v1/workbench/workpad/notes/' + noteId).then(r => r.json());
    assert.equal(original.text, 'Concurrent acceptance editor; not a research finding.');
    const forked = await page.request.get(base + 'api/v1/workbench/workpad/notes/' + forkId).then(r => r.json());
    assert.equal(forked.text, unsaved);
    checks.push('Concurrent revision conflict retains exact draft text and can fork without overwriting the original');

    await page.getByRole('button', { name: 'Switch interface to Chinese', exact: true }).click();
    await page.getByRole('button', { name: '编辑研究笺', exact: true }).waitFor();
    assert.ok((await page.locator('[data-research-note]').innerText()).includes('Second pass'));
    await page.screenshot({ path: path.join(output, 'desktop-zh-note.png'), animations: 'disabled' });
    await page.getByRole('button', { name: '打开研究伙伴', exact: true }).click();
    await page.getByRole('tab', { name: /^研究笺/ }).click();
    await page.getByRole('button', { name: title, exact: false }).first().waitFor();
    await page.screenshot({ path: path.join(output, 'desktop-zh-partner.png'), animations: 'disabled' });
    await page.keyboard.press('Escape');
    checks.push('Markdown export retains notes and source hashes; bilingual UI and saved-note window work');

    await page.setViewportSize({ width: 876, height: 844 });
    await page.screenshot({ path: path.join(output, 'compact-zh-note.png'), animations: 'disabled' });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator('[data-research-note]').waitFor({ state: 'visible' });
    await page.screenshot({ path: path.join(output, 'phone-zh-note.png'), animations: 'disabled' });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    await page.getByRole('button', { name: '返回列表', exact: true }).click();
    await page.locator('.gi-local-list').waitFor({ state: 'visible' });
    await page.screenshot({ path: path.join(output, 'phone-zh-list.png'), animations: 'disabled' });
    await page.locator('.gi-local-event').first().click();
    await page.locator('[data-local-source]').waitFor({ state: 'visible' });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    checks.push('Phone list/reader navigation retains actual materials without horizontal page overflow');

    await page.goto(base + '?mode=local&source=not-a-real-id');
    await page.getByRole('alert').waitFor();
    assert.equal(await page.locator('[data-source-excerpt]').count(), 0);
    assert.equal(await page.locator('[data-local-source]').count(), 0);
    checks.push('Missing real source is explicit; no fixture or cached article substitutes for it');
    const offline = await browser.newContext();
    await offline.route('**/*', route => new URL(route.request().url()).origin === 'http://127.0.0.1:5176' ? route.continue() : route.abort());
    const denied = await offline.newPage();
    await denied.goto('http://127.0.0.1:5176/?mode=local');
    await denied.getByRole('heading', { name: 'Local backend unavailable', exact: true }).waitFor();
    assert.equal(await denied.locator('[data-source-excerpt]').count(), 0);
    await offline.close();
    checks.push('Local mode on a static-only server reports backend unavailable, never fixture fallback');
    assert.ok(writes.every(url => url === '/api/v1/workbench/workpad/notes' || /^\/api\/v1\/workbench\/events\/[^/]+\/state$/.test(url)));
    assert.deepEqual(errors, []);
    fs.writeFileSync(path.join(output, 'browser-check.private.json'), JSON.stringify({ base, noteId, checks, errors, writes, network: 'external blocked', modelCalls: false }, null, 2));
    console.log(JSON.stringify({ noteId, checks, errors, writes: writes.length }, null, 2));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
