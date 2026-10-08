import { chromium } from "@playwright/test";
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const url = process.argv[2] ?? "http://127.0.0.1:5177/";
const output = path.resolve(
  process.argv[3] ??
    "../artifacts/runs/2026-10-09/library-integration-v01/visual",
);
const origin = new URL(url).origin;
if (new URL(url).hostname !== "127.0.0.1")
  throw new Error("Isolated local preview only");
await mkdir(output, { recursive: true });

const receipt = {
  scope:
    "Prepared GROUNDED API integration; not live collection or final graph-design approval",
  url,
  viewports: [],
};
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  for (const [name, width, height] of [
    ["desktop", 1440, 1024],
    ["tablet", 1024, 768],
    ["compact", 876, 820],
    ["phone", 390, 844],
  ]) {
    const context = await browser.newContext({
      viewport: { width, height },
      timezoneId: "Asia/Shanghai",
    });
    const page = await context.newPage();
    page.setDefaultTimeout(12000);
    const errors = [],
      external = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route("**/*", (route) => {
      if (new URL(route.request().url()).origin !== origin) {
        external.push(route.request().url());
        return route.abort();
      }
      return route.continue();
    });
    const screenshot = (state) =>
      page.screenshot({
        path: path.join(output, `${name}-${state}.png`),
        fullPage: true,
      });
    const search = async (value) => {
      await page
        .getByRole("textbox", {
          name: /Search research Library|Find in Library graph/,
        })
        .fill(value);
      await page
        .getByRole("region", { name: "Matches", exact: true })
        .waitFor();
      await page.getByText("Searching Library…").waitFor({ state: "hidden" });
    };
    const closeContext = async () => {
      const close = page.getByRole("button", {
        name: "Close research context",
      });
      if (await close.isVisible()) await close.click();
    };
    const back = async () => {
      await closeContext();
      await page.getByRole("button", { name: "Back to results" }).click();
    };
    const geometry = () =>
      page.evaluate(() => {
        const box = (selector) => {
          const element = document.querySelector(selector);
          if (!element?.getClientRects().length) return null;
          const r = element.getBoundingClientRect();
          return {
            x: r.x,
            width: r.width,
            right: r.right,
            scrollWidth: element.scrollWidth,
            clientWidth: element.clientWidth,
          };
        };
        return {
          viewport: innerWidth,
          documentWidth: document.documentElement.scrollWidth,
          rail: box(".nav-rail"),
          index: box(".research-library .library-index"),
          main: box(".research-main"),
          context: box(".research-context:not([hidden])"),
        };
      });
    await page.goto(url, { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Library", exact: true }).click();
    await search("ReAct");
    const groups = {};
    for (const label of ["Matches", "Related", "Mentioned in"]) {
      groups[label] = await page
        .getByRole("region", { name: label, exact: true })
        .locator(".research-result")
        .count();
      assert.equal(groups[label], 2);
    }
    await screenshot("search");
    await page.getByRole("button", { name: "ReAct", exact: true }).click();
    await page
      .locator(".research-snapshot h1")
      .filter({ hasText: /^ReAct$/ })
      .waitFor();
    const profileGeometry = await geometry();
    assert.ok(
      profileGeometry.main.width >= 320,
      "Reader/profile must not be squeezed below a usable measure",
    );
    assert.ok(profileGeometry.documentWidth <= width);
    if (width >= 1300) {
      assert.equal(profileGeometry.index.width, 340);
      assert.equal(profileGeometry.context.width, 320);
    }
    await screenshot("entity");
    if (
      !(await page
        .getByRole("complementary", { name: "Research context" })
        .isVisible())
    )
      await page.getByRole("button", { name: "Target context" }).click();
    const inspector = page.getByRole("complementary", {
      name: "Research context",
    });
    for (const layer of ["Core", "Network", "Context", "History"])
      assert.equal(
        await inspector
          .getByRole("heading", { name: layer, exact: true })
          .isVisible(),
        true,
      );
    await inspector
      .getByRole("button", { name: "Inspect relation", exact: true })
      .first()
      .click();
    await inspector
      .getByRole("button", { name: "Inspect evidence", exact: true })
      .click();
    await inspector
      .getByText("generate both reasoning traces", { exact: true })
      .waitFor();
    await screenshot("evidence");
    await closeContext();
    if (width > 760) {
      await page.getByRole("button", { name: "Graph", exact: true }).click();
      const graph = page.getByLabel("Local graph preview");
      await graph.waitFor();
      await graph
        .locator("[data-relation-id]")
        .first()
        .waitFor({ state: "attached" });
      const topology = async () => ({
        nodes: await graph.getAttribute("data-node-ids"),
        edges: await graph
          .locator("[data-relation-id]")
          .evaluateAll((edges) =>
            edges.map((e) => e.getAttribute("data-relation-id")),
          ),
      });
      const before = await topology();
      await search("Tri");
      assert.deepEqual(
        await topology(),
        before,
        "Find must not reproject graph",
      );
      await graph.scrollIntoViewIfNeeded();
      const labelsFit = await graph.locator("svg text").evaluateAll((labels) =>
        labels.every((label) => {
          const box = label.getBBox();
          return box.x >= 0 && box.x + box.width <= 280;
        }),
      );
      assert.equal(labelsFit, true);
      await screenshot("graph-locator");
      await back();
      await page.getByRole("button", { name: "List", exact: true }).click();
    } else await back();
    await search("ReAct");
    await page
      .getByRole("button", {
        name: "docs/research/topics/research-agents.md",
        exact: true,
      })
      .click();
    const source = page.getByLabel("Research source reader");
    await source.getByText(/ReAct 研究将推理与行动/).waitFor();
    assert.match(await source.innerText(), /Audited excerpt only/);
    await screenshot("source");
    await source.getByRole("button", { name: "Back to results" }).click();
    await search("Tri Dao");
    await page.getByRole("button", { name: "Tri Dao", exact: true }).click();
    const profile = page.getByLabel("Entity profile", { exact: true });
    await profile
      .getByRole("heading", { name: "Profiles & source channels" })
      .waitFor();
    await profile.getByRole("button", { name: "FlashAttention-3", exact: true }).waitFor({ state: "attached" });
    await profile.getByText("No entity-bound signals in this prepared dataset.").waitFor({ state: "attached" });
    await closeContext();
    await profile.evaluate((e) => {
      e.scrollTop = 0;
    });
    await screenshot("rich-profile");
    const beforeScroll = await profile.evaluate((e) => {
      e.scrollTop = 300;
      return e.scrollTop;
    });
    await page.getByRole("button", { name: "Target context" }).click();
    await closeContext();
    await page.getByRole("button", { name: "Stream", exact: true }).click();
    await page.getByRole("button", { name: "Library", exact: true }).click();
    const afterScroll = await profile.evaluate((e) => e.scrollTop);
    assert.equal(beforeScroll, afterScroll);
    await back();
    await search("Lilian Weng");
    await page
      .getByRole("button", { name: "Lilian Weng", exact: true })
      .click();
    await profile
      .getByText("No confirmed current facts in this snapshot.")
      .waitFor();
    await closeContext();
    await screenshot("sparse-profile");
    assert.equal(await page.getByText(/SYNTHETIC/).count(), 0);
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
    receipt.viewports.push({
      name,
      width,
      height,
      groups,
      profileGeometry,
      scroll: { beforeScroll, afterScroll },
      errors,
      external,
    });
    await context.close();
  }
  receipt.result = "PASS";
} catch (error) {
  receipt.result = "FAIL";
  receipt.error = String(error);
  throw error;
} finally {
  await browser.close();
  await writeFile(
    path.join(output, "library-integration-visual.json"),
    JSON.stringify(receipt, null, 2) + "\n",
  );
  console.log(JSON.stringify(receipt));
}
