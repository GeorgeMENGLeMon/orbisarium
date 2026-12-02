const path = require("node:path");
const { chromium, expect } = require("../../prototypes/make-bilingual/node_modules/@playwright/test");

async function record() {
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 900 }, colorScheme: "light",
      recordVideo: { dir: path.join(__dirname, "recordings"), size: { width: 1280, height: 900 } },
    });
    const page = await context.newPage();
    const graph = page.getByRole("dialog", { name: "Local Graph" });
    const inspector = graph.getByRole("complementary", { name: "Relationship inspector" });
    const open = () => page.getByRole("button", { name: "Relations", exact: true }).click();
    const close = () => graph.getByRole("button", { name: "Close graph" }).click();
    const hold = (ms = 1300) => page.waitForTimeout(ms);
    const edge = graph.locator("[data-edge-id]").first();
    const paper = graph.locator('[data-node-id="fixture_work_arxiv_2210_03629"]');
    await page.goto("http://127.0.0.1:5206/?event=norm_wb_e97319d8730a2e8019549014");
    await expect(page.locator(".kg-article > h1")).toContainText("The sleep framework");
    await hold();
    await page.mouse.move(950, 615);
    await page.mouse.wheel(0, 650);
    await hold();
    await open();
    await expect(graph.getByText("No stored relations")).toBeVisible();
    await hold(1900);
    await close();
    await hold(1600);
    await page.getByRole("button", { name: "Library", exact: true }).click();
    await page.getByRole("textbox", { name: "Search research Library" }).pressSequentially("ReAct", { delay: 80 });
    await page.getByRole("button", { name: "ReAct", exact: true }).first().click();
    await open();
    await expect(paper).toBeVisible();
    await hold();
    await edge.focus();
    await page.keyboard.press("Enter");
    await expect(inspector.getByText("Independent corroboration: not assessed")).toBeVisible();
    await hold(2200);
    await inspector.getByRole("button", { name: "Inspect evidence", exact: true }).click();
    await expect(inspector.getByRole("link", { name: "Open original source" })).toHaveAttribute("href", "https://arxiv.org/abs/2210.03629v3");
    await hold(2600);
    await paper.locator(".kg-node-hit").click();
    await inspector.getByRole("button", { name: "Open reading record" }).click();
    await expect(page.getByRole("link", { name: "Read arXiv v3" })).toBeVisible();
    await hold(2100);
    await page.getByRole("button", { name: "Back to graph" }).click();
    await expect(paper).toHaveAttribute("aria-pressed", "true");
    await hold();
    await close();
    await hold();
    const video = page.video();
    await context.close();
    await video.saveAs(path.join(__dirname, "local-graph-walkthrough.webm"));
  } finally {
    await browser.close();
  }
}
record().catch(error => { console.error(error); process.exitCode = 1; });
