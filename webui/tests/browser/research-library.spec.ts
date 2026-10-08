import { expect, test, type Page } from "@playwright/test";

async function closeContext(page: Page) {
  const button = page.getByRole("button", { name: "Close research context" });
  if (await button.isVisible()) await button.click();
}
async function backToResults(page: Page) {
  await closeContext(page);
  await page.getByRole("button", { name: "Back to results" }).click();
}
async function search(page: Page, value: string) {
  await page
    .getByRole("textbox", {
      name: /Search research Library|Find in Library graph/,
    })
    .fill(value);
  await expect(
    page.getByRole("region", { name: "Matches", exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Searching Library…")).not.toBeVisible();
}

test("real read APIs: ReAct -> snapshot -> filtered relation -> evidence, repository excerpt and Signal", async ({
  page,
}, info) => {
  const errors: string[] = [];
  const external: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/*", (route) => {
    if (!route.request().url().startsWith("http://127.0.0.1:")) {
      external.push(route.request().url());
      return route.abort();
    }
    return route.continue();
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await expect(
    page.getByText(/GROUNDED · Prepared public records/),
  ).toBeVisible();
  await search(page, "ReAct");
  for (const label of ["Matches", "Related", "Mentioned in"]) {
    const group = page.getByRole("region", { name: label, exact: true });
    await expect(group.locator(".research-result")).toHaveCount(2);
  }
  await page.screenshot({
    path: info.outputPath("research-search.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "ReAct", exact: true }).click();
  await expect(page.locator(".research-snapshot h1")).toHaveText("ReAct");
  await expect(page.locator(".research-freshness")).toContainText("As of");
  if (
    !(await page
      .getByRole("complementary", { name: "Research context" })
      .isVisible())
  )
    await page.getByRole("button", { name: "Target context" }).click();
  const context = page.getByRole("complementary", { name: "Research context" });
  for (const layer of ["Core", "Network", "Context", "History"])
    await expect(
      context.getByRole("heading", { name: layer, exact: true }),
    ).toBeVisible();
  await context
    .getByRole("button", { name: "Inspect relation", exact: true })
    .first()
    .click();
  await expect(context).toContainText("factual");
  await context
    .getByRole("button", { name: "Inspect evidence", exact: true })
    .click();
  await expect(context).toContainText("generate both reasoning traces");
  await expect(
    context.getByRole("link", { name: "Open original source" }),
  ).toHaveAttribute("href", /arxiv.org/);
  await expect(context).toContainText("not a captured local document version");
  await page.screenshot({
    path: info.outputPath("research-evidence.png"),
    fullPage: true,
  });
  await backToResults(page);
  await page
    .getByRole("button", {
      name: "docs/research/topics/research-agents.md",
      exact: true,
    })
    .click();
  const source = page.getByLabel("Research source reader");
  await expect(source).toContainText("Audited excerpt only");
  await expect(source).toContainText("ReAct 研究将推理与行动");
  await page.screenshot({
    path: info.outputPath("research-repository.png"),
    fullPage: true,
  });
  await source.getByRole("button", { name: "Back to results" }).click();
  await search(page, "Anthropic");
  await page.getByRole("button", { name: "Anthropic", exact: true }).click();
  const profile = page.getByLabel("Entity profile");
  await expect(
    profile.getByRole("heading", { name: "Recent signals" }),
  ).toBeVisible();
  const signal = profile
    .locator(".profile-section")
    .filter({
      has: page.getByRole("heading", { name: "Recent signals", exact: true }),
    })
    .getByRole("button")
    .first();
  await signal.click();
  await expect(source).toContainText("Audited excerpt only");
  await expect(
    source.getByRole("link", { name: "Open original source" }),
  ).toHaveAttribute("href", /anthropic.com/);
  await expect(source.locator(".research-source-text")).not.toBeEmpty();
  await source.getByRole("button", { name: "Back to entity" }).click();
  await expect(profile.locator("h1")).toHaveText("Anthropic");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  expect(errors).toEqual([]);
  expect(external).toEqual([]);
});

test("graph locator is non-destructive; sparse profiles, keyboard, scroll and unavailable reads", async ({
  page,
}, info) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await search(page, "ReAct");
  await page.getByRole("button", { name: "ReAct", exact: true }).click();
  await closeContext(page);
  if (info.project.name === "narrow") {
    // The phone intentionally has one reading surface, not compressed parallel panes.
    await expect(page.getByLabel("Research Library index")).not.toBeVisible();
    await expect(page.getByLabel("Entity profile")).toBeVisible();
    await backToResults(page);
  } else {
    await page.getByRole("button", { name: "Graph", exact: true }).click();
    const graph = page.getByLabel("Local graph preview");
    await expect(graph).toBeVisible();
    const nodes = await graph.getAttribute("data-node-ids");
    let projections = 0;
    page.on("request", (r) => {
      if (r.url().includes("/neighborhood")) projections++;
    });
    await search(page, "Tri");
    await expect(graph).toHaveAttribute("data-node-ids", nodes!);
    expect(projections).toBe(0);
    await backToResults(page);
    await page.getByRole("button", { name: "List", exact: true }).click();
  }
  await search(page, "Tri Dao");
  const tri = page.getByRole("button", { name: "Tri Dao", exact: true });
  await tri.focus();
  await page.keyboard.press("Enter");
  const profile = page.getByLabel("Entity profile");
  await expect(profile.locator("h1")).toHaveText("Tri Dao");
  await closeContext(page);
  const position = await profile.evaluate((e) => {
    e.scrollTop = 400;
    return e.scrollTop;
  });
  expect(position).toBeGreaterThan(0);
  await page.getByRole("button", { name: "Target context" }).click();
  await closeContext(page);
  expect(await profile.evaluate((e) => e.scrollTop)).toBe(position);
  await page.getByRole("button", { name: "Stream", exact: true }).click();
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await expect.poll(() => profile.evaluate((e) => e.scrollTop)).toBe(position);
  await page.screenshot({
    path: info.outputPath("research-rich-profile.png"),
    fullPage: true,
  });
  await backToResults(page);
  await search(page, "Lilian Weng");
  await page.getByRole("button", { name: "Lilian Weng", exact: true }).click();
  await expect(profile).toContainText("No confirmed current facts");
  await expect(profile).toContainText("No entity-bound signals");
  await closeContext(page);
  await page.screenshot({
    path: info.outputPath("research-sparse-profile.png"),
    fullPage: true,
  });
  await backToResults(page);
  await page.route("**/api/v1/research/grounded/search?**", (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({
        error: { message: "Prepared research store unavailable" },
      }),
    }),
  );
  await page
    .getByRole("textbox", { name: "Search research Library" })
    .fill("missing");
  await expect(page.getByRole("alert")).toContainText(
    "Prepared research store unavailable",
  );
  await page.unroute("**/api/v1/research/grounded/search?**");
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByText("No matches.")).toBeVisible();
  await page.getByRole("textbox", { name: "Search research Library" }).focus();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("textbox", { name: "Search research Library" }),
  ).toHaveValue("");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText(/SYNTHETIC/)).toHaveCount(0);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});
