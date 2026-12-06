// Explicit local-only smoke check. Never clicks acquisition or external links.
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright";

const base = new URL(process.env.WORKBENCH_URL || "http://127.0.0.1:5175");
assert(["127.0.0.1", "localhost"].includes(base.hostname), "Local URL required");
const output = resolve("../output/workbench-library-qa");
await mkdir(output, { recursive: true });
const report = { url: base.href, at: new Date().toISOString(), views: [], errors: [] };
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  for (const [name, width, height] of [["desktop", 1440, 1024], ["compact", 876, 820], ["mobile", 390, 844]]) {
    const page = await browser.newPage({ viewport: { width, height } });
    page.on("pageerror", (error) => report.errors.push(error.message));
    await page.route("**/*", (route) => new URL(route.request().url()).origin === base.origin ? route.continue() : route.abort());
    await page.goto(base.href);
    await page.locator(".timeline-item").first().waitFor({ state: "attached" });
    await page.getByRole("button", { name: "Stream", exact: true }).click();
    await page.locator(".timeline-item").first().waitFor({ state: "visible" });
    const streamY = (await page.locator(".timeline-list").boundingBox()).y;
    assert(streamY <= 144, `Stream header too tall: ${streamY}`);
    await page.screenshot({ path: `${output}/${name}-stream.png` });
    await page.getByRole("button", { name: "Library", exact: true }).click();
    const index = page.getByRole("region", { name: "Library index" });
    await index.getByRole("textbox", { name: "Search Library" }).fill("Tri Dao");
    await index.getByRole("button", { name: /^Tri Dao/ }).click();
    const detail = page.locator(".library-detail");
    await detail.getByRole("heading", { name: "Tri Dao", exact: true }).waitFor();
    await page.screenshot({ path: `${output}/${name}-profile.png` });
    await detail.getByRole("button", { name: "AI infra", exact: true }).click();
    await detail.getByRole("heading", { name: "AI infra", exact: true }).waitFor();
    await detail.getByRole("heading", { name: "People, labs & organizations" }).waitFor();
    await page.screenshot({ path: `${output}/${name}-concept.png` });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const api = await page.request.get(new URL("/api/v1/workbench/library?category=works", base).href);
    assert(api.ok());
    report.views.push({ name, width, height, streamY, works: (await api.json()).total, overflow: false });
    await page.close();
  }
  assert.deepEqual(report.errors, []);
  await writeFile(`${output}/receipt.json`, JSON.stringify(report, null, 2));
  console.log(JSON.stringify({ ...report, output }, null, 2));
} finally {
  await browser.close();
}
