// Validate the running Library replay and the normal Reader without writing to 5254.
const assert = require("node:assert/strict");
const { mkdirSync } = require("node:fs");
const { join } = require("node:path");
const { chromium, expect } = require("@playwright/test");

const live = "http://127.0.0.1:5254";
const replay = "http://127.0.0.1:5255";
const api = "/api/v1/workbench/reading-stream/library";
const output = process.argv[2];

async function run() {
  const browser = await chromium.launch({ channel: "chrome" });
  async function pageFor(origin, options) {
    const page = await browser.newPage(options);
    await page.route(/^https?:/, route => {
      const url = new URL(route.request().url());
      return url.origin === origin && !url.pathname.endsWith("/tools/agent") ? route.continue() : route.abort();
    });
    return page;
  }
  async function snap(page, name) {
    if (!output) return;
    mkdirSync(output, { recursive: true });
    await page.screenshot({ path: join(output, name + ".png") });
  }
  try {
    for (const [width, height, font] of [[1514,813,16], [1514,400,24], [920,560,18], [390,720,18]]) {
      const page = await pageFor(live, { viewport:{width,height}, colorScheme:"dark" });
      await page.addInitScript(size => localStorage.setItem("orbisarium.reading-stream.font-size", String(size)), font);
      await page.goto(live + "/?layout=publisher");
      if (width > 900) await expect(page.locator(".rs-publisher-frame")).toBeVisible();
      const trigger = page.getByRole("button", { name:"切换阅读视图", exact:true });
      await trigger.click();
      const menu = page.getByRole("dialog", { name:"阅读视图", exact:true });
      const list = await page.getByTestId("stream-list").boundingBox();
      const box = await menu.boundingBox();
      assert.ok(box.x >= list.x && box.x + box.width <= list.x + list.width + 1);
      assert.ok(box.y >= 0 && box.y + box.height <= height + 1, "The menu must stay within the viewport");
      const hits = locator => locator.evaluate(el => {
        const rect = el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2));
      });
      const first = menu.getByRole("button", {name:"不限状态",exact:true});
      const last = menu.getByRole("button", {name:"Idea",exact:true});
      assert.ok(await hits(first), "The visible filter label must receive pointer input");
      await last.scrollIntoViewIfNeeded();
      assert.ok(await hits(last), "The final filter must be reachable after scrolling the menu");
      if (width === 1514 && height === 813) await snap(page, "publisher-view-menu");
      await page.keyboard.press("Escape");
      await expect(menu).toHaveCount(0);
      await expect(trigger).toBeFocused();
      await page.close();
    }
    assert.notEqual((await (await fetch(live + api)).json()).replay, true);
    assert.equal((await (await fetch(replay + api)).json()).replay, true, "Never exercise replay writes against live data");

    const page = await pageFor(replay, { viewport:{width:1514,height:900}, colorScheme:"dark", timezoneId:"Asia/Shanghai" });
    await page.goto(replay + "/?view=library");
    await expect(page.getByText("RSS replay", {exact:true})).toBeVisible();
    await expect(page.getByRole("heading", {name:"Lilian Weng",exact:true})).toBeVisible();
    for (const avatar of [
      page.getByRole("button",{name:"Lilian Weng",exact:true}).locator("img"),
      page.locator(".rs-library-profile img"),
      page.locator(".rs-library-graph-root img"),
    ]) {
      await expect(avatar).toBeVisible();
      assert.ok(await avatar.evaluate(async img=>{
        await img.decode();
        const src = new URL(img.currentSrc);
        return img.naturalWidth > 0 && (src.origin === location.origin || src.protocol === "data:");
      }),"The profile avatar must load without contacting the provider");
    }
    const reset = page.getByRole("button", {name:"Reset replay",exact:true});
    const refresh = page.getByRole("button", {name:"Refresh Lil'Log RSS",exact:true});
    const activity = page.getByRole("region", {name:"Indexed activity",exact:true});
    const item = activity.getByRole("link", {name:"Harness Engineering for Self-Improvement",exact:true});
    await reset.click();
    await expect(reset).not.toHaveAttribute("aria-disabled","true");
    try {
      await expect(activity.getByRole("listitem")).toHaveCount(1);
      await refresh.click();
      await expect(activity.getByRole("status")).toHaveText("1 new post.");
      await expect(activity.getByText("New",{exact:true})).toBeVisible();
      await expect(item).toHaveAttribute("href","https://lilianweng.github.io/posts/2026-07-04-harness/");
      await expect(item.locator("..").locator("..").locator("time")).toHaveText("2026-07-04");
      await expect(activity.getByRole("link",{name:"Source for Harness Engineering for Self-Improvement"}))
        .toHaveAttribute("href","https://lilianweng.github.io/index.xml");
      await snap(page,"rss-new-post");
      await refresh.click();
      await expect(activity.getByRole("status")).toHaveText("No new posts.");
      await expect(item).toHaveCount(1);
      const replayed = activity.getByText(/^Replayed /).locator("time");
      assert.equal(await replayed.textContent(),await replayed.evaluate(el =>
        new Intl.DateTimeFormat("en-CA",{year:"numeric",month:"2-digit",day:"2-digit",timeZone:"Asia/Shanghai"}).format(new Date(el.dateTime))));
      await refresh.click();
      await expect(activity.getByRole("alert")).toContainText("Simulated fetch failure.");
      await expect(item).toBeVisible();
      await snap(page,"rss-simulated-failure");
      await page.reload();
      await expect(item).toBeVisible();
      await page.setViewportSize({width:390,height:780});
      assert.ok(await activity.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
    } finally {
      await reset.click();
      await expect(item).toHaveCount(0);
    }
    console.log("Publisher menu: four viewports. RSS replay: original links and dates, add once, no change, failure, persistence and reset passed.");
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
