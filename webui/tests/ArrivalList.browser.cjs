// Test the integrated, freshly built Reader, without writing to any server or demo.
const { chromium, expect } = require("@playwright/test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const root = path.resolve(__dirname, "..");
const demo = path.join(os.homedir(), "Library/Application Support/Orbisarium/Demos/reading-stream-v1");
const api = "/api/v1/workbench/reading-stream";
const evidence = process.argv[2];

async function main() {
  const { build } = await import("vite");
  const result = await build({ root, logLevel: "error", build: {
    write: false, rolldownOptions: { input: path.join(root, "reading-stream.html") },
  } });
  const assets = new Map(result.output.map(a => ["/" + a.fileName, a.type === "chunk" ? a.code : a.source]));
  const manifest = JSON.parse(fs.readFileSync(path.join(demo, "stream-sources.json")));
  const articles = manifest.sources.map(s => ({ ...s, id: s.eventId, citations: [],
    avatarUrl: api + "/logos/" + s.key,
    sections: s.sections.map((section, index) => ({ ...section, id: "section-" + index })) }));
  // Only the long scroll tail is synthetic. Never assign publication dates to those rows.
  const tail = Array.from({ length: 32 }, (_, i) => ({ ...articles[0], id: "fixture-" + i,
    publishedAt: null, title: "Scroll fixture " + i, sections: [] }));
  const head = articles[0];
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    for (const mode of ["desktop", "scrolled", "mobile", "mobile-reduced"]) {
      const mobile = mode.startsWith("mobile"), reduced = mode === "mobile-reduced";
      const scrollTail = mode === "scrolled" ? tail : [];
      const initial = [head, ...scrollTail].map(i => i.id);
      const all = [...articles, ...scrollTail];
      const page = await browser.newPage({ viewport: mobile ? { width: 360, height: 740 } : { width: 1360, height: 820 },
        hasTouch: mobile, reducedMotion: reduced ? "reduce" : "no-preference" });
      const errors = [];
      page.on("pageerror", e => errors.push(e.message));
      let resolve, calls = 0;
      const gate = new Promise(done => { resolve = done; });
      const state = { revealedIds: [...initial], readIds: [...initial], savedIds: [], notes: [], bookmarks: [], hand: "right" };
      await page.route("**/*", async route => {
        const url = new URL(route.request().url()), p = url.pathname;
        assert.equal(url.origin, "http://arrival.test");
        if (p === api) return route.fulfill({ json: { items: all, state, graph: { nodes: [], edges: [] } } });
        if (p === "/api/v1/workbench/session") return route.fulfill({ json: { token: "browser-fixture" } });
        if (p === api + "/actions") {
          assert.equal(route.request().postDataJSON().type, "reveal");
          calls++;
          await gate;
          state.revealedIds = all.map(i => i.id);
          return route.fulfill({ json: { state } });
        }
        if (p.startsWith(api + "/logos/")) {
          const source = manifest.sources.find(s => p === api + "/logos/" + s.key);
          assert.ok(source);
          return route.fulfill({ path: path.join(demo, "logos", source.key + ".png"), contentType: "image/png" });
        }
        const asset = assets.get(p);
        if (asset === undefined) return route.fulfill({ status: 404, body: "" });
        return route.fulfill({ body: typeof asset === "string" ? asset : Buffer.from(asset),
          contentType: p.endsWith(".js") ? "text/javascript" : p.endsWith(".css") ? "text/css" :
            p.endsWith(".html") ? "text/html" : "application/octet-stream" });
      });
      await page.goto("http://arrival.test/reading-stream.html");
      const notice = page.getByTestId("stream-arrivals"), list = page.locator(".rs-arrival-list");
      const reader = page.getByTestId("stream-reader"), tab = page.getByRole("tab", { selected: true });
      await expect(notice).toHaveAccessibleName("展开 " + (articles.length - 1) + " 篇");
      const circles = notice.locator(".rs-arrival-circle");
      const first = await circles.nth(0).boundingBox(), second = await circles.nth(1).boundingBox();
      assert.ok(first.x < second.x && first.x + first.width > second.x && first.y === second.y);
      await expect.poll(() => notice.locator("img").evaluateAll(imgs => imgs.length > 0 && imgs.every(i => i.naturalWidth > 0))).toBe(true);
      const label = mobile ? null : await tab.getAttribute("aria-label");
      const readerScroll = mobile ? 0 : await reader.evaluate(el => { el.scrollTop = 275; el.focus({ preventScroll: true }); return el.scrollTop; });
      if (!mobile) assert.ok(readerScroll > 0);
      if (evidence) {
        fs.mkdirSync(evidence, { recursive: true });
        await page.screenshot({ path: path.join(evidence, mode + "-before.png") });
      }
      await page.evaluate(() => {
        window.entered = [];
        document.addEventListener("animationstart", e => {
          if (e.animationName !== "rs-arrival-drop" && e.animationName !== "rs-arrival-shift") return;
          const animation = e.target.getAnimations().find(a => a.animationName === e.animationName);
          const start = animation.startTime;
          animation.pause();
          animation.currentTime = 84;
          if (e.animationName === "rs-arrival-drop") window.entered.push({ id: e.target.dataset.arrivalId, start,
            y: new DOMMatrix(getComputedStyle(e.target).transform).m42 });
        });
      });
      if (mobile) {
        assert.ok((await notice.boundingBox()).height >= 44);
        await notice.tap();
      } else await notice.click();
      await expect(notice).toHaveAttribute("aria-busy", "true");
      let anchor;
      if (mode === "scrolled") anchor = await list.evaluate(el => {
        el.scrollTop = 720;
        const bounds = el.getBoundingClientRect();
        const row = [...el.children].find(r => r.getBoundingClientRect().bottom > bounds.top);
        row.querySelector("button").focus({ preventScroll: true });
        return { id: row.dataset.arrivalId, top: row.getBoundingClientRect().top };
      });
      resolve();
      await expect(notice).toHaveCount(0);
      await expect(list.locator("[data-arrival-id]")).toHaveCount(all.length);
      await expect(page.getByRole("status")).toContainText("已展开 " + (articles.length - 1) + " 篇");
      if (!reduced) {
        await expect.poll(() => page.evaluate(() => window.entered.length)).toBe(articles.length - 1);
        const entries = await page.evaluate(() => window.entered);
        assert.deepEqual(new Set(entries.map(e => e.id)), new Set(articles.slice(1).map(i => i.id)));
        assert.equal(new Set(entries.map(e => e.start)).size, 1);
        assert.ok(entries.every(e => e.y < -1));
        if (!mobile) {
          await expect(tab).toHaveAttribute("aria-label", label);
          assert.equal(await reader.evaluate(el => el.scrollTop), readerScroll);
        }
        if (anchor) {
          const row = list.locator('[data-arrival-id="' + anchor.id + '"]');
          assert.ok(Math.abs((await row.boundingBox()).y - anchor.top) < 1);
          await expect(row.locator("button").first()).toBeFocused();
        } else if (!mobile) await expect(reader).toBeFocused();
        console.log(mode, { simultaneousRows: entries.length, quarterFrameOffsets: entries.map(e => e.y),
          readerScroll, anchorDelta: anchor ? (await list.locator('[data-arrival-id="' + anchor.id + '"]').boundingBox()).y - anchor.top : null });
      } else {
        assert.equal(await page.evaluate(() => document.getAnimations().filter(a => a.animationName?.startsWith("rs-arrival")).length), 0);
        console.log(mode, { revealed: articles.length - 1, animations: 0 });
      }
      if (mobile) {
        assert.equal(await page.locator("[data-view]").getAttribute("data-view"), "list");
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
      }
      assert.equal(calls, 1);
      assert.deepEqual(errors, []);
      if (evidence && !reduced) await page.screenshot({ path: path.join(evidence, mode + "-motion.png") });
      await page.evaluate(async () => {
        const moving = document.getAnimations().filter(a => a.animationName?.startsWith("rs-arrival"));
        moving.forEach(a => a.play());
        await Promise.all(moving.map(a => a.finished));
      });
      await expect(list.locator("[data-arrival-motion]")).toHaveCount(0);
      if (evidence) await page.screenshot({ path: path.join(evidence, mode + "-revealed.png") });
      await page.close();
    }
  } finally { await browser.close(); }
}
main().catch(e => { console.error(e); process.exitCode = 1; });
