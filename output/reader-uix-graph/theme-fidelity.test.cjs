const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const { chromium, expect } = require("../../prototypes/make-bilingual/node_modules/@playwright/test");

const base = new URL(process.argv[2] ?? "http://127.0.0.1:5209");
const output = path.resolve(process.argv[3] ?? "artifacts/runs/2026-11-11/theme-fidelity-v01/after");
const baseline = process.argv.includes("baseline");
const id = "norm_wb_e97319d8730a2e8019549014";
const widths = [320, 390, 600, 700, 800, 900, 950, 980, 981, 1024, 1440];
const digest = value => crypto.createHash("sha256").update(value).digest("hex");
assert.equal(base.hostname, "127.0.0.1");

async function metrics(page) {
  return page.evaluate(() => {
    const visible = el => Boolean(el?.getClientRects().length);
    const colors = selector => {
      const el = document.querySelector(selector);
      if (!el) return null;
      const s = getComputedStyle(el);
      return { foreground: s.color, background: s.backgroundColor, border: s.borderColor };
    };
    const reading = document.querySelector(".kg-reading");
    const reader = document.querySelector(".kg-reader");
    const title = reader.querySelector("h1");
    const t = getComputedStyle(title);
    return {
      url: location.href, viewport: { width: innerWidth, clientWidth: document.documentElement.clientWidth,
        visualWidth: visualViewport.width, scale: visualViewport.scale, dpr: devicePixelRatio },
      buildId: document.querySelector('meta[name="orbisarium-preview-build"]')?.content ?? null,
      theme: document.documentElement.dataset.readerTheme ?? document.documentElement.dataset.kgTheme,
      compactQuery: matchMedia("(max-width: 980px)").matches,
      grid: getComputedStyle(reading).gridTemplateColumns,
      readerWidth: reader.clientWidth, bodyWidth: reader.querySelector(".kg-source-prose").clientWidth,
      headingFont: t.fontSize, headingLines: Math.round(title.getBoundingClientRect().height / parseFloat(t.lineHeight)),
      bodyStart: reader.querySelector(".kg-source-prose").getBoundingClientRect().top,
      streamVisible: visible(document.querySelector(".kg-stream")),
      pageOverflow: document.documentElement.scrollWidth - innerWidth,
      readerOverflow: reader.scrollWidth - reader.clientWidth,
      colors: Object.fromEntries(["body", ".kg-top", ".kg-nav", ".kg-stream", ".kg-reader", ".kg-article-toolbar",
        ".kg-source-prose", ".kg-byline", ".kg-original", '.kg-stream-row[aria-current="true"]']
        .map(selector => [selector, colors(selector)])),
      stylesheets: [...document.styleSheets].map(s => s.href).filter(Boolean),
      viewportMeta: document.querySelector('meta[name="viewport"]')?.content,
      serviceWorker: Boolean(navigator.serviceWorker?.controller),
    };
  });
}

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({ channel: "chrome" });
  const all = [], errors = [], denied = [], interactions = [];
  const source = await (await fetch(new URL("/api/v1/workbench/events/" + id, base))).json();
  const build = baseline ? null : await (await fetch(new URL("/build-info.json", base))).json();
  try {
    for (const colorScheme of ["dark", "light"]) for (const width of widths) {
      const page = await browser.newPage({ viewport: { width, height: width === 1440 ? 1024 : 820 },
        colorScheme, reducedMotion: "reduce", isMobile: width < 400, hasTouch: width < 400 });
      page.on("pageerror", error => errors.push(String(error)));
      const resources = [];
      page.on("response", response => {
        if (["script", "stylesheet"].includes(response.request().resourceType())) {
          resources.push(response.body().then(body => ({
            url: response.url(), sha256: digest(body), bytes: body.length, status: response.status(),
          })));
        }
      });
      await page.route("**/*", route => {
        const request = route.request();
        if (new URL(request.url()).origin === base.origin && request.method() === "GET") return route.continue();
        denied.push(request.method() + " " + request.url());
        return route.abort();
      });
      await page.goto(new URL("?event=" + id, base).href);
      await expect(page.locator(".kg-source-prose")).toBeVisible();
      const m = { colorScheme, ...await metrics(page), resources: await Promise.all(resources) };
      all.push(m);
      await page.screenshot({ path: path.join(output, width + "-" + colorScheme + ".png"), animations: "disabled" });
      if (!baseline) {
        assert.match(m.buildId ?? "", /^theme-[a-f0-9]{12}$/);
        assert.equal(m.buildId, build.buildId);
        assert.equal(m.colors[".kg-reader"].background, colorScheme === "dark" ? "rgb(24, 24, 24)" : "rgb(255, 255, 255)");
        assert.equal(m.colors[".kg-stream"].background, colorScheme === "dark" ? "rgb(32, 32, 32)" : "rgb(245, 245, 245)");
        assert.equal(m.streamVisible, width > 980);
        assert(m.bodyWidth >= Math.min(width - 48, width > 980 ? 580 : 620), JSON.stringify(m));
        assert(m.pageOverflow === 0 && m.readerOverflow <= 1, JSON.stringify(m));
        assert.equal(m.serviceWorker, false);
        const reader = page.getByRole("main", { name: "Article Reader" });
        const version = await reader.getAttribute("data-reader-version");
        await reader.evaluate(el => { el.scrollTop = 650; });
        await page.waitForFunction(() => document.querySelector(".kg-reader").scrollTop === 650);
        if (width <= 980) {
          const back = reader.getByRole("button", { name: "Back to Stream" });
          await back.click();
          const stream = page.getByRole("complementary", { name: "Timeline" });
          const a = stream.getByRole("button", { name: /The sleep framework/ });
          await expect(a).toBeFocused();
          const returnVisibilityError = await a.evaluate(el => {
            const row = el.getBoundingClientRect(), view = el.closest("aside").getBoundingClientRect();
            return Math.max(0, view.top - row.top, row.bottom - view.bottom);
          });
          assert(returnVisibilityError <= 1, "First return must reveal the row (1px scroll rounding tolerance): " + returnVisibilityError);
          const anchorBefore = await a.evaluate(el => el.getBoundingClientRect().top);
          await expect(stream).toBeVisible();
          await page.screenshot({ path: path.join(output, width + "-" + colorScheme + "-stream.png"), animations: "disabled" });
          const b = stream.getByRole("button", { name: /Agentic Cheminformatics/ });
          await b.evaluate(el => el.focus({ preventScroll: true }));
          await page.keyboard.press("Enter");
          await expect(reader).toBeFocused();
          await expect(reader).not.toHaveAttribute("data-reader-version", version);
          await expect(reader.locator(".kg-source-prose")).toBeVisible();
          await back.click();
          await expect(b).toBeFocused();
          await a.evaluate(el => el.focus({ preventScroll: true }));
          await page.keyboard.press("Enter");
          await expect(reader).toHaveAttribute("data-reader-version", version);
          assert.equal(await reader.evaluate(el => el.scrollTop), 650);
          await back.click();
          const anchorAfter = await a.evaluate(el => el.getBoundingClientRect().top);
          assert(Math.abs(anchorAfter - anchorBefore) <= 1, "Stream moved after A/B/A");
          await page.keyboard.press("Enter");
          await expect(reader).toBeFocused();
          await expect(reader).toHaveAttribute("data-reader-version", version);
          assert.equal(await reader.evaluate(el => el.scrollTop), 650);
          interactions.push({ width, colorScheme, returnVisibilityError, streamAnchorError: anchorAfter - anchorBefore, readerError: 0 });
        }
        if ([320, 700, 1440].includes(width)) {
          const trigger = reader.getByRole("button", { name: "Local Graph", exact: true });
          await trigger.focus(); await page.keyboard.press("Enter");
          const dialog = page.getByRole("dialog", { name: "Local Graph" });
          await expect(dialog.getByText("No stored relations")).toBeVisible();
          const graphColors = await dialog.evaluate(el => Object.fromEntries(
            [".kg-map", ".kg-inspector"].map(selector => {
              const target = el.querySelector(selector);
              return [selector, getComputedStyle(target).backgroundColor];
            })));
          if (colorScheme === "dark") for (const color of Object.values(graphColors)) {
            assert.equal(new Set(color.match(/\d+/g)).size, 1, "Graph surface is not neutral: " + color);
          }
          m.graphColors = graphColors;
          await page.screenshot({ path: path.join(output, width + "-" + colorScheme + "-graph.png"), animations: "disabled" });
          await page.keyboard.press("Escape");
          await expect(trigger).toBeFocused();
          assert.equal(await reader.evaluate(el => el.scrollTop), 650);
          await expect(reader).toHaveAttribute("data-reader-version", version);
        }
        if (width === 700) await page.screenshot({ path: path.join(output, "700-" + colorScheme + "-body.png"), animations: "disabled" });
        if (width === 700) {
          const originalTheme = colorScheme === "dark" ? "Light appearance" : "Dark appearance";
          const returnTheme = colorScheme === "dark" ? "Dark appearance" : "Light appearance";
          await page.getByRole("button", { name: originalTheme }).click();
          await expect(page.getByRole("button", { name: returnTheme })).toBeVisible();
          assert.equal(await reader.evaluate(el => el.scrollTop), 650);
          await page.getByRole("button", { name: returnTheme }).click();
          await expect(reader).toHaveAttribute("data-reader-version", version);
          assert.equal(await reader.evaluate(el => el.scrollTop), 650);
        }
      }
      await page.close();
    }
    assert.deepEqual(errors, []); assert.deepEqual(denied, []);
  } finally {
    fs.writeFileSync(path.join(output, "metrics.json"), JSON.stringify({ at: new Date().toISOString(), baseline,
      source: { id: source.id, versionId: source.versionId, bodyHash: digest(source.body) },
      build, measurements: all, interactions, errors, denied }, null, 2));
    await browser.close();
  }
  console.log(JSON.stringify({ cases: all.length, interactions: interactions.length, errors, denied }));
}
main().catch(error => { console.error(error); process.exitCode = 1; });
