const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const { chromium, expect } = require("../../prototypes/make-bilingual/node_modules/@playwright/test");

const base = new URL(process.argv[2] ?? "http://127.0.0.1:5211").origin;
assert.equal(new URL(base).hostname, "127.0.0.1");
const old = "http://127.0.0.1:5209";
const id = "norm_wb_e97319d8730a2e8019549014";
const endpoint = "/api/v1/workbench/events/" + id;
const output = process.argv[3] ?? path.resolve(__dirname, "../../artifacts/runs/2026-11-11/unified-reader/semantics");
const digest = body => crypto.createHash("sha256").update(body).digest("hex");
const source = async url => { const response = await fetch(url + endpoint); assert(response.ok); return response.json(); };

function contrast(fg, bg) {
  const luminance = color => color.match(/[\d.]+/g).slice(0, 3).map(Number).map(value => {
    const x = value / 255;
    return x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4;
  }).reduce((sum, x, i) => sum + x * [.2126, .7152, .0722][i], 0);
  const a = luminance(fg), b = luminance(bg);
  return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
}

async function checkColors(page, selectors) {
  const data = await page.evaluate(selectors => Object.fromEntries(selectors.map(selector => {
    const text = document.querySelector(selector);
    if (!text) throw Error("Missing " + selector);
    let node = text;
    while (node && getComputedStyle(node).backgroundColor === "rgba(0, 0, 0, 0)") node = node.parentElement;
    return [selector, [getComputedStyle(text).color, getComputedStyle(node).backgroundColor]];
  })), selectors);
  return Object.fromEntries(Object.entries(data).map(([selector, [fg, bg]]) => {
    const ratio = contrast(fg, bg);
    assert.ok(ratio >= 4.5, selector + " contrast is " + ratio);
    return [selector, Number(ratio.toFixed(2))];
  }));
}

const fixture = [
  '<style>body {display:none} p {color:black !important}</style>',
  '<script>window.untrustedRan=true</script>',
  '<h1 style="color:black">Renderer test specimen</h1>',
  '<p style="color:black;background:white" onclick="window.untrustedRan=true">A <strong>styled</strong> HTML paragraph and an <a href="https://example.invalid/article" style="color:black">external link</a>.</p>',
  '<h2 class="external dark-mode" id="foreign-heading" color="#000000">HTML subsection</h2>',
  '<ul><li>List item</li></ul>',
  '<blockquote><p>Quoted words</p></blockquote>',
  '<figure><img alt="Unfetched figure" src="https://example.invalid/figure.svg" width="500"><figcaption>Figure caption</figcaption></figure>',
  '## Markdown subsection',
  'Formula notation: `E = mc^2` and a long link: <https://example.invalid/' + 'long-segment'.repeat(18) + '>',
  '<math display="block" style="color:red"><mrow><msup><mi>x</mi><mn>2</mn></msup><mo>+</mo><mtext>' + 'formula term '.repeat(55) + '</mtext></mrow></math>',
  '<iframe src="/api/v1/workbench/timeline"></iframe>',
  '<p><a href="javascript:alert(1)">Unsafe link text</a></p>',
  '',
  '```js\nconst message = "A long code line: ' + 'segment '.repeat(20) + '";\n```',
  '',
  '| Field | Value |\n| :--- | :--- |\n| Table | Preserved |',
].join("\n\n");

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const [before, stored] = await Promise.all([source(old), source(base)]);
  assert.equal(before.versionId, stored.versionId);
  assert.equal(digest(before.body), digest(stored.body));
  const browser = await chromium.launch({ channel: "chrome" });
  const errors = [], blocked = [], metrics = {};
  const open = async (options, testBody = false) => {
    const page = await browser.newPage(options);
    page.on("pageerror", error => errors.push(String(error)));
    await page.route("**/*", route => {
      const request = route.request();
      if (!request.url().startsWith(base + "/") || request.method() !== "GET") {
        blocked.push(request.method() + " " + request.url());
        return route.abort();
      }
      return testBody && request.url() === base + endpoint
        ? route.fulfill({ json: { ...stored, body: fixture, title: "Renderer test specimen", sourceLabel: "Synthetic render fixture", sourceUrl: null } })
        : route.continue();
    });
    await page.goto(base + "/?event=" + id);
    await page.locator(".kg-source-prose p").first().waitFor();
    return page;
  };
  try {
    const page = await open({ viewport: { width: 1440, height: 960 }, colorScheme: "dark" });
    const reader = page.getByRole("main", { name: "Article Reader" });
    const body = page.locator(".kg-source-prose");
    await expect(page.locator(".kg-article h1")).toHaveCount(1);
    assert.ok(await reader.evaluate(el => el.scrollHeight > el.clientHeight * 3));
    const content = [".kg-article > h1", ".kg-source-prose p", ".kg-source-prose h2", ".kg-source-prose a", ".kg-image-reference", ".kg-article-meta .kg-byline"];
    metrics.dark = await checkColors(page, content);
    await page.screenshot({ path: path.join(output, "graph-dark.png"), animations: "disabled" });
    await reader.evaluate(el => { el.scrollTop = 760; });
    assert.ok(Math.abs((await page.locator(".kg-article-toolbar").boundingBox()).y - (await reader.boundingBox()).y) <= 1);
    await page.screenshot({ path: path.join(output, "graph-dark-body.png"), animations: "disabled" });
    await reader.evaluate(el => { el.scrollTop = 0; });
    await page.getByRole("button", { name: "Light appearance" }).click();
    metrics.light = await checkColors(page, content);
    await page.screenshot({ path: path.join(output, "graph-light.png"), animations: "disabled" });
    const version = await reader.getAttribute("data-reader-version");
    await reader.evaluate(el => { el.scrollTop = 650; });
    const button = page.getByRole("button", { name: "Local Graph", exact: true });
    await button.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("dialog", { name: "Local Graph" }).getByText("No stored relations")).toBeVisible();
    await page.screenshot({ path: path.join(output, "graph-local-empty.png"), animations: "disabled" });
    await page.keyboard.press("Escape");
    await expect(button).toBeFocused();
    assert.equal(await reader.evaluate(el => el.scrollTop), 650);
    assert.equal(await reader.getAttribute("data-reader-version"), version);
    const second = page.locator('.kg-stream-row:not([aria-current="true"])').first();
    await second.click();
    await expect(reader).not.toHaveAttribute("data-reader-version", version);
    await expect(body).toBeVisible();
    await page.getByRole("button", { name: /The sleep framework/ }).click();
    await expect(reader).toHaveAttribute("data-reader-version", version);
    assert.equal(await reader.evaluate(el => el.scrollTop), 650);
    await page.close();

    for (const colorScheme of ["dark", "light"]) {
      const narrow = await open({ viewport: { width: 320, height: 720 }, hasTouch: true, isMobile: true, colorScheme, reducedMotion: "reduce" }, true);
      const prose = narrow.locator(".kg-source-prose");
      await expect(narrow.locator(".kg-article h1")).toHaveCount(1);
      await expect(prose.locator("strong")).toHaveText("styled");
      await expect(prose.locator("figcaption")).toHaveText("Figure caption");
      await expect(prose.locator("pre code")).toContainText("const message");
      await expect(prose.getByRole("heading", { name: "Markdown subsection" })).toBeVisible();
      await expect(prose.getByText("E = mc^2", { exact: true })).toBeVisible();
      await expect(prose.locator("math msup")).toHaveText("x2");
      assert.equal(await prose.locator(".kg-math-scroll").evaluate(el => el.scrollWidth > el.clientWidth), true);
      await expect(prose.locator("ul li")).toHaveText("List item");
      await expect(prose.getByRole("table")).toBeVisible();
      assert.deepEqual(await prose.locator("[style], [onclick], [color], #foreign-heading, .external, img, script, iframe, style").evaluateAll(nodes =>
        nodes.map(node => [node.tagName, node.getAttribute("style")])), []);
      assert.equal(await prose.getByRole("link", { name: "Unsafe link text" }).count(), 0);
      assert.equal(await narrow.evaluate(() => document.documentElement.scrollWidth <= innerWidth && !window.untrustedRan), true);
      assert.equal(await narrow.locator(".kg-reader").evaluate(el => el.scrollWidth <= el.clientWidth + 1), true);
      assert.equal(await prose.locator("pre").evaluate(el => el.scrollWidth > el.clientWidth), true);
      metrics["html-" + colorScheme] = await checkColors(narrow, [".kg-source-prose p", ".kg-source-prose strong", ".kg-source-prose h2", ".kg-source-prose a", ".kg-source-prose blockquote", ".kg-source-prose pre code", ".kg-source-prose td", ".kg-source-prose figcaption"]);
      await narrow.screenshot({ path: path.join(output, "graph-html-320-" + colorScheme + ".png"), animations: "disabled" });
      await narrow.close();
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(blocked, []);
    const result = { metrics, exactBodyRetained: true, graphReturnScroll: 650, versionId: stored.versionId, errors, blocked };
    fs.writeFileSync(path.join(output, "metrics.json"), JSON.stringify(result, null, 2));
    console.log(JSON.stringify(result));
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
