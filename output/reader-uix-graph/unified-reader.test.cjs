const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium, expect } = require("../../prototypes/make-bilingual/node_modules/@playwright/test");

const [url, output, mode] = process.argv.slice(2);
const base = new URL(url);
assert.equal(base.hostname, "127.0.0.1");
const baseline = mode === "baseline";
const article = "norm_wb_e97319d8730a2e8019549014";
const title = /The sleep framework/;
const widths = [320, 390, 600, 700, 800, 900, 1024, 1440];
const y = locator => locator.evaluate(el => el.scrollTop);
const setY = (locator, n) => locator.evaluate((el, n) => { el.scrollTop = n; return el.scrollTop; }, n);

async function main() {
  const browser = await chromium.launch({ channel: "chrome" });
  const measurements = [], errors = [], blocked = [];
  fs.mkdirSync(output, { recursive: true });
  try {
    for (const colorScheme of ["dark", "light"]) {
      for (const width of widths) {
        const page = await browser.newPage({ viewport: { width, height: width === 1440 ? 1024 : 820 },
          colorScheme, reducedMotion: "reduce", isMobile: width < 400, hasTouch: width < 400 });
        page.on("pageerror", error => errors.push(String(error)));
        await page.route("**/*", route => {
          if (new URL(route.request().url()).origin === base.origin && route.request().method() === "GET") return route.continue();
          blocked.push(route.request().url());
          return route.abort();
        });
        await page.goto(new URL("?event=" + article, base).href);
        const reader = page.getByRole("main", { name: "Article Reader" });
        const heading = reader.getByRole("heading", { name: title, level: 1 });
        await expect(heading).toBeVisible();
        const metrics = await heading.evaluate(el => {
          const reader = el.closest("main");
          const stream = document.querySelector(".kg-stream");
          const style = getComputedStyle(el);
          return {
            readingWidth: Math.round(el.getBoundingClientRect().width),
            headingLines: Math.round(el.getBoundingClientRect().height / parseFloat(style.lineHeight)),
            bodyStart: Math.round(reader.querySelector(".kg-source-prose p").getBoundingClientRect().top),
            readerOverflow: reader.scrollWidth - reader.clientWidth,
            pageOverflow: document.documentElement.scrollWidth - innerWidth,
            streamVisible: Boolean(stream.getClientRects().length),
            canvas: getComputedStyle(document.body).backgroundColor,
          };
        });
        measurements.push({ width, colorScheme, ...metrics });
        if ([320, 600, 700, 800, 1024, 1440].includes(width)) await page.screenshot({ path: path.join(output, width + "-" + colorScheme + ".png"), animations: "disabled" });
        if (width === 700) {
          assert.equal(await setY(reader, 650), 650);
          await page.screenshot({ path: path.join(output, "700-" + colorScheme + "-body.png"), animations: "disabled" });
        }
        if (!baseline) {
          assert.ok(metrics.pageOverflow <= 0 && metrics.readerOverflow <= 1, JSON.stringify(metrics));
          assert.equal(metrics.streamVisible, width > 900, "Stream competes with Reader at " + width);
          assert.ok(metrics.readingWidth >= Math.min(width - 40, width > 900 ? 525 : 620), JSON.stringify(metrics));
          if (colorScheme === "dark") assert.equal(new Set(metrics.canvas.match(/\d+/g)).size, 1, "Dark canvas must be neutral");
          if (width === 700 && colorScheme === "dark") {
            const graph = reader.getByRole("button", { name: "Local Graph" });
            await graph.focus();
            await page.keyboard.press("Enter");
            const dialog = page.getByRole("dialog", { name: "Local Graph" });
            await expect(dialog.getByText("No stored relations")).toBeVisible();
            await page.keyboard.press("Escape");
            await expect(graph).toBeFocused();
            assert.equal(await y(reader), 650);
            const version = await reader.getAttribute("data-reader-version");
            const back = reader.getByRole("button", { name: "Back to Stream" });
            await back.click();
            const stream = page.getByRole("complementary", { name: "Timeline" });
            const a = stream.getByRole("button", { name: title });
            await expect(a).toBeFocused();
            const before = await y(stream);
            const b = stream.getByRole("button", { name: /Agentic Cheminformatics/ });
            await b.evaluate(el => el.focus({ preventScroll: true }));
            await page.keyboard.press("Enter");
            await expect(reader.getByRole("heading", { name: /Agentic Cheminformatics/ })).toBeVisible();
            assert.notEqual(await reader.getAttribute("data-reader-version"), version);
            await expect(reader).toBeFocused();
            await back.click();
            await expect(b).toBeFocused();
            assert.equal(await y(stream), before);
            await a.focus();
            await page.keyboard.press("Enter");
            await expect(heading).toBeVisible();
            await expect(reader).toHaveAttribute("data-reader-version", version);
            assert.equal(await y(reader), 650);

            // The real local articles have no stored edge. Switch workspaces
            // explicitly to exercise the separate reviewed graph, then return.
            await back.click();
            await page.getByRole("button", { name: "Library", exact: true }).click();
            await page.getByRole("textbox", { name: "Search research Library" }).fill("ReAct");
            await page.getByRole("region", { name: "Matches", exact: true }).getByRole("button", { name: "ReAct", exact: true }).click();
            await page.getByRole("button", { name: "Relations", exact: true }).click();
            const edge = dialog.locator('[data-edge-id="relation_fixture_assertion_react_describes_method_r1"]');
            await edge.focus();
            await page.keyboard.press("Enter");
            const inspector = dialog.getByRole("complementary", { name: "Relationship inspector" });
            await expect(inspector.getByRole("heading", { name: "Relationship", exact: true })).toBeFocused();
            await inspector.getByRole("button", { name: "Inspect evidence", exact: true }).click();
            await expect(inspector.getByRole("link", { name: "Open original source" })).toHaveAttribute("href", "https://arxiv.org/abs/2210.03629v3");
            await expect(inspector.getByText("External primary source; not a captured local document version.")).toBeVisible();
            assert.equal(await inspector.locator(".source-details summary").evaluate(el => getComputedStyle(el).color), "rgb(185, 185, 185)");
            await page.screenshot({ path: path.join(output, "700-dark-evidence.png"), animations: "disabled" });
            await inspector.getByRole("button", { name: "Back to graph canvas" }).click();
            await expect(dialog.getByRole("group", { name: "Relationship canvas" })).toBeFocused();
            await dialog.getByRole("button", { name: "Close graph" }).click();
            await expect(page.getByRole("button", { name: "Relations", exact: true })).toBeFocused();
            await page.getByRole("button", { name: "Reader", exact: true }).click();
            await a.click();
            await expect(reader).toHaveAttribute("data-reader-version", version);
            assert.equal(await y(reader), 650);
          }
        }
        await page.close();
      }
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(blocked, []);
    if (!baseline) {
      const timelineResponse = await fetch(new URL("/api/v1/workbench/timeline", base));
      assert.ok(timelineResponse.ok);
      const { items } = await timelineResponse.json();
      const coverage = [];
      for (const item of items) {
        const response = await fetch(new URL("/local/api/v1/research/grounded/entities/" + encodeURIComponent(item.documentId) + "/neighborhood", base));
        assert.ok(response.ok, "Local neighborhood unavailable for " + item.id);
        const result = await response.json();
        coverage.push({ article: item.id, document: item.documentId, nodes: result.nodes.length, relations: result.relationIds.length });
      }
      fs.writeFileSync(path.join(output, "local-graph-coverage.json"), JSON.stringify(coverage, null, 2));
    }
    fs.writeFileSync(path.join(output, "metrics.json"), JSON.stringify(measurements, null, 2));
    console.log(JSON.stringify(measurements));
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
