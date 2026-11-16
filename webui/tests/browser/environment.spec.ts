import { expect, test } from "@playwright/test";

test("Figma geometry and anchored focus preserve reading context", async ({
  page,
}, testInfo) => {
  await page.goto("/");
  const mobile = page.viewportSize()!.width <= 980;
  await expect(page.locator(".timeline-item").first()).toBeAttached();
  if (
    mobile &&
    (await page.getByRole("button", { name: "Back to Stream" }).isVisible())
  ) {
    await page.getByRole("button", { name: "Back to Stream" }).click();
  }
  await page
    .getByRole("button", { name: "测试资料 2: Research reading fixture" })
    .click();
  await expect(
    page.getByRole("heading", { name: "测试资料 2: Research reading fixture" }),
  ).toBeVisible();
  await page.locator(".reader-scroll").evaluate((e) => {
    e.scrollTop = 0;
  });
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: testInfo.outputPath("workbench-top.png"),
    fullPage: true,
  });
  if (testInfo.project.name === "desktop") {
    const rail = await page.locator(".nav-rail").boundingBox();
    const timeline = await page.locator(".timeline").boundingBox();
    const context = await page.locator(".context-rail").boundingBox();
    const reader = await page.locator(".reader-main").boundingBox();
    expect(rail?.width).toBe(64);
    expect(timeline?.width).toBe(340);
    expect(context?.width).toBe(220);
    expect(context!.x - reader!.x - reader!.width).toBe(24);
    expect(context!.y).toBe(32);
    expect(
      await page
        .locator(".prose")
        .evaluate((e) => getComputedStyle(e).fontFamily),
    ).toContain("Geist Variable");
    expect(
      await page.evaluate(() => document.fonts.check('14px "Geist Variable"')),
    ).toBe(true);
  } else {
    await expect(page.locator(".context-rail")).toHaveCount(0);
  }
  await page.locator(".reader-scroll").evaluate((e) => {
    e.scrollTop = 350;
  });
  await expect
    .poll(() => page.locator(".reader-scroll").evaluate((e) => e.scrollTop))
    .toBe(350);
  if (mobile) await page.getByRole("button", { name: "Back to Stream" }).click();
  const trigger = page.getByRole("button", { name: "Choose people and labs" });
  await trigger.click();
  const popover = page.getByRole("dialog", { name: "Focus Timeline" });
  await expect(popover).toBeVisible();
  const box = await popover.boundingBox();
  await popover
    .getByRole("textbox", { name: "Search people and labs" })
    .fill("Fixture Lab 1");
  await expect(popover.getByRole("checkbox")).toHaveCount(1);
  expect((await popover.boundingBox())!.height).toBe(box!.height);
  await popover.getByRole("textbox", { name: "Search people and labs" }).fill("");
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  expect(box!.y + box!.height).toBeLessThanOrEqual(page.viewportSize()!.height);
  await popover.getByRole("checkbox", { name: "Fixture Lab 1" }).check();
  await popover.getByRole("checkbox", { name: "Fixture Lab 3" }).check();
  await page.screenshot({
    path: testInfo.outputPath("focus-selector.png"),
    fullPage: true,
  });
  await popover.getByRole("button", { name: "Apply Focus" }).click();
  await expect(page.locator(".timeline-item")).toHaveCount(2);
  if (!mobile) {
    await expect(
      page.getByRole("heading", {
        name: "测试资料 2: Research reading fixture",
      }),
    ).toBeVisible();
    expect(
      await page.locator(".reader-scroll").evaluate((e) => e.scrollTop),
    ).toBe(350);
  }
  await trigger.click();
  await page.keyboard.press("Escape");
  await expect(popover).toHaveCount(0);
  await expect(trigger).toBeFocused();
  const previousPosition = await page.locator(".reader-scroll").evaluate((e) => e.scrollTop);
  await page.getByRole("button", { name: "View Fixture Lab 1 profile" }).click();
  await expect(
    page.getByRole("heading", { name: "Fixture Lab 1" }),
  ).toBeVisible();
  await expect(page.getByText("No linked local events. This directory has not started collection.")).toHaveCount(0);
  await page.getByRole("button", { name: "Back to article" }).click();
  await expect(
    page.getByRole("heading", { name: "测试资料 2: Research reading fixture" }),
  ).toBeVisible();
  expect(
    await page.locator(".reader-scroll").evaluate((e) => e.scrollTop),
  ).toBe(previousPosition);
  await page.getByRole("button", { name: "View evidence" }).click();
  await expect(page.getByRole("complementary", { name: "Evidence Inspector" })).toBeVisible();
  await expect(page.getByText("No verifiable evidence yet")).toBeVisible();
  await expect(page.getByRole("heading", { name: "测试资料 2: Research reading fixture" })).toBeVisible();
  expect(await page.locator(".reader-scroll").evaluate((e) => e.scrollTop)).toBe(previousPosition);
  await page.screenshot({
    path: testInfo.outputPath("evidence-context.png"),
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});

test("real API reading, keyboard, saved state, import and source refresh", async ({
  page,
}, testInfo) => {
  const errors: string[] = [];
  const externalRequests: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.hostname !== "127.0.0.1") {
      externalRequests.push(url.origin);
      await route.abort();
    } else {
      await route.continue();
    }
  });
  await page.goto("/");
  if (page.viewportSize()!.width <= 980) {
    await expect(page.locator(".timeline-item").first()).toBeAttached();
    await page.locator(".reader-document > h1").waitFor({state:"attached"});
    if (await page.getByRole("button", { name: "Back to Stream" }).isVisible())
      await page.getByRole("button", { name: "Back to Stream" }).click();
  }
  await expect(page.getByText("GetInformation")).toBeVisible();
  await expect(page.getByRole("button", { name: "Stream", exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Research stream" })).toBeVisible();
  const entry = page.getByRole("button", {
    name: "测试资料 2: Research reading fixture",
  });
  await entry.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main", { name: "Reader" })).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "测试资料 2: Research reading fixture" }),
  ).toBeVisible();
  if (await page.getByRole("button", { name: "Save article", exact: true }).count())
    await page.getByRole("button", { name: "Save article", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Unsave article" }),
  ).toBeVisible();
  await page.locator(".reader-scroll").evaluate((element) => {
    element.scrollTop = 350;
  });
  await expect
    .poll(async () =>
      page.evaluate(async () => {
        const timeline = await (
          await fetch("/api/v1/workbench/timeline")
        ).json();
        return timeline.items.find(
          (i: { title: string }) =>
            i.title === "测试资料 2: Research reading fixture",
        ).state.position;
      }),
    )
    .toBeGreaterThan(300);
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "测试资料 2: Research reading fixture" }),
  ).toBeAttached();
  await expect(
    page.getByRole("button", { name: "Unsave article" }),
  ).toBeVisible();
  await expect
    .poll(() => page.locator(".reader-scroll").evaluate((e) => e.scrollTop))
    .toBeGreaterThan(300);
  await page.screenshot({
    path: testInfo.outputPath("reading.png"),
    fullPage: true,
  });
  if (page.viewportSize()!.width <= 980)
    await page.getByRole("button", { name: "Back to Stream" }).click();
  await page.getByRole("button", { name: "Add article link" }).click();
  await page
    .getByRole("textbox", { name: "Public article URL" })
    .fill("https://example.com/new-" + testInfo.project.name);
  await page.getByRole("button", { name: "Fetch article", exact: true }).click();
  await expect(
    page
      .getByRole("complementary", { name: "Activity" })
      .getByText("Added to library")
      .first(),
  ).toBeVisible({ timeout: 15000 });
  await page.getByRole("button", { name: "Read article" }).first().click();
  await expect(
    page.getByRole("heading", { name: "测试导入: Public article fixture" }),
  ).toBeVisible();
  if(page.viewportSize()!.width <= 980)
    await page.getByRole("button",{name:"Back to Stream"}).click();
  await page.getByRole("button", { name: "Sources", exact: true }).click();
  await page.getByRole("button", { name: "Refresh three sources" }).click();
  await expect(page.getByText("fixture_source_failure").first()).toBeVisible({
    timeout: 15000,
  });
  await expect(
    page.getByRole("button", { name: "Retry task" }).first(),
  ).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath("tasks.png"),
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  expect(externalRequests).toEqual([]);
  expect(errors).toEqual([]);
});

test("source annotation persists and stays anchored to selected text", async ({ page }, testInfo) => {
  await page.goto("/");
  if (page.viewportSize()!.width <= 980) {
    await expect(page.locator(".timeline-item").first()).toBeAttached();
    await page.locator(".reader-document > h1").waitFor({state:"attached"});
    if (await page.getByRole("button", { name: "Back to Stream" }).isVisible())
      await page.getByRole("button", { name: "Back to Stream" }).click();
  }
  await page.getByRole("button", { name: "测试资料 1: Research reading fixture" }).click();
  await expect(page.getByRole("heading", { name: "测试资料 1: Research reading fixture" })).toBeVisible();
  const paragraph = page.locator(".annotation-surface [data-annotation-block]").first();
  await expect(paragraph).toBeVisible();
  const selectionState = await paragraph.evaluate((element) => {
    const text = element.firstChild;
    if (!text || text.nodeType !== Node.TEXT_NODE) throw new Error("fixture text node missing");
    const range = document.createRange();
    range.setStart(text, 0);
    range.setEnd(text, 7);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
    element.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
    return { text: selection?.toString(), block: element.getAttribute("data-annotation-block"),
      inSurface: element.closest(".annotation-surface")?.contains(range.commonAncestorContainer) };
  });
  expect(selectionState).toEqual({ text: "Section", block: "line:1", inSurface: true });
  await page.getByRole("button", { name: "Add note to selection" }).click();
  await page.getByRole("textbox", { name: "Note text" }).fill("Read this source again");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("region", { name: "My notes" }).getByText("Read this source again").first()).toBeVisible();
  await expect(page.locator(".annotation-highlight")).not.toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("annotation.png"), fullPage: true });
  await page.reload();
  await expect(page.getByRole("region", { name: "My notes" }).getByText("Read this source again").first()).toBeVisible();
  await expect(page.locator(".annotation-highlight")).not.toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
