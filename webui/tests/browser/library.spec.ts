import { expect, test } from "@playwright/test";

test("compact English Stream and Library exploration preserve both contexts", async ({
  page,
}, testInfo) => {
  const mobile = testInfo.project.name === "narrow";
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  await page.locator(".reader-document > h1").waitFor({state:"attached"});
  if(page.viewportSize()!.width <= 980 && await page.getByRole("button",{name:"Back to Stream"}).isVisible())
    await page.getByRole("button",{name:"Back to Stream"}).click();
  await page.getByRole("button", { name: "Stream", exact: true }).click();
  await expect(page.locator(".timeline-item").first()).toBeVisible();
  const first = await page.locator(".timeline-list").boundingBox();
  expect(first!.y).toBeLessThanOrEqual(144);
  expect(await page.locator("html").getAttribute("lang")).toBe("en");
  await page.getByRole("button", { name: "Search Stream" }).click();
  await page
    .getByRole("textbox", { name: "Search articles" })
    .fill("Research reading fixture");
  expect((await page.locator(".timeline-list").boundingBox())!.y).toBe(
    first!.y,
  );
  await page
    .getByRole("button", { name: "测试资料 2: Research reading fixture" })
    .click();
  await expect(
    page.getByRole("heading", { name: "测试资料 2: Research reading fixture" }),
  ).toBeVisible();
  await page.locator(".reader-scroll").evaluate((element) => {
    element.scrollTop = 350;
  });
  if(page.viewportSize()!.width <= 980)
    await page.getByRole("button",{name:"Back to Stream"}).click();
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await page.getByRole("button", { name: "Directory", exact: true }).click();
  const index = page.getByRole("region", { name: "Library index" });
  await expect(
    index.getByRole("button", { name: /Fixture Researcher/ }),
  ).toBeVisible();
  await index.getByRole("button", { name: "People", exact: true }).click();
  await index
    .getByRole("textbox", { name: "Search Library" })
    .fill("Fixture Researcher");
  await expect(index.getByText("1 entry", { exact: true })).toBeVisible();
  await index.getByRole("button", { name: /Fixture Researcher/ }).click();
  const detail = page.getByLabel("Library detail", { exact: true });
  await expect(
    detail.getByRole("heading", { name: "Fixture Researcher", exact: true }),
  ).toBeVisible();
  await expect(detail.getByText("Automated capture: unverified")).toBeVisible();
  await detail.getByRole("button", { name: "AI infra", exact: true }).click();
  await expect(
    detail.getByRole("heading", { name: "AI infra", exact: true }),
  ).toBeVisible();
  await expect(
    detail.getByRole("button", { name: "Fixture Institute", exact: true }),
  ).toBeVisible();
  await detail
    .getByRole("button", { name: "Fixture method", exact: true })
    .click();
  await expect(
    detail.getByRole("heading", { name: "Fixture method", exact: true }),
  ).toBeVisible();
  await expect(
    detail.getByRole("link", { name: "External original" }),
  ).toHaveAttribute("href", "https://example.com/test-0");
  await detail.getByRole("button", { name: "Read local article" }).click();
  await expect(
    page.getByRole("heading", { name: "测试资料 1: Research reading fixture" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Back to Library", exact: true })
    .click();
  await expect(
    detail.getByRole("heading", { name: "Fixture method", exact: true }),
  ).toBeVisible();
  await detail.getByRole("button", { name: "Back to Library" }).click();
  await expect(
    detail.getByRole("heading", { name: "AI infra", exact: true }),
  ).toBeVisible();
  await detail
    .getByRole("button", { name: "Fixture Researcher", exact: true })
    .click();
  await expect(
    detail.getByRole("heading", { name: "Fixture Researcher", exact: true }),
  ).toBeVisible();
  const libraryPosition = await detail.evaluate((element) => {
    element.scrollTop = 350;
    return element.scrollTop;
  });
  expect(libraryPosition).toBeGreaterThan(0);
  await expect
    .poll(() => detail.evaluate((e) => e.scrollTop))
    .toBe(libraryPosition);
  await page.screenshot({
    path: testInfo.outputPath("library-profile.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "Stream", exact: true }).click();
  expect(
    await page.getByRole("textbox", { name: "Search articles" }).inputValue(),
  ).toBe("Research reading fixture");
  await page
    .getByRole("button", { name: "测试资料 2: Research reading fixture" })
    .click();
  await expect
    .poll(() => page.locator(".reader-scroll").evaluate((e) => e.scrollTop))
    .toBe(350);
  if(page.viewportSize()!.width <= 980)
    await page.getByRole("button",{name:"Back to Stream"}).click();
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await expect
    .poll(() => detail.evaluate((e) => e.scrollTop))
    .toBe(libraryPosition);
  await detail.getByRole("button", { name: "Back to Library" }).click();
  await detail.getByRole("button", { name: "Back to Library" }).click();
  await expect(
    detail.getByRole("heading", { name: "Fixture Researcher", exact: true }),
  ).toBeVisible();
  await detail.getByRole("button", { name: "Back to Library" }).click();
  await index.getByRole("textbox", { name: "Search Library" }).fill("");
  await index.getByRole("button", { name: "Concepts", exact: true }).click();
  await index.getByRole("button", { name: /^AI infra/ }).click();
  await detail
    .getByRole("button", { name: "Fixture Institute", exact: true })
    .click();
  await expect(
    detail.getByRole("heading", { name: "Fixture Institute", exact: true }),
  ).toBeVisible();
  await expect(
    detail.getByText(
      "No linked local events. This directory has not started collection.",
    ),
  ).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath("library-concept-path.png"),
    fullPage: true,
  });
  await detail.getByRole("button", { name: "Back to Library" }).click();
  await detail.getByRole("button", { name: "Back to Library" }).click();
  await index.getByRole("button", { name: "All", exact: true }).click();
  await index
    .getByRole("combobox", { name: "Object type" })
    .selectOption("seminar");
  await index.getByRole("button", { name: /Fixture Seminar/ }).click();
  await expect(
    detail.getByRole("heading", { name: "Fixture Seminar" }),
  ).toBeVisible();
  await expect(
    detail.getByText("No confirmed channels recorded."),
  ).toBeVisible();
  await detail.getByRole("button", { name: "Back to Library" }).click();
  await index.getByRole("combobox", { name: "Object type" }).selectOption("");
  await index.getByRole("button", { name: "Load more entries" }).click();
  await expect(
    index.getByRole("button", { name: /Z Directory Fixture 109/ }),
  ).toBeVisible();
  const loadedEntries = await index.locator(".library-item").count();
  const list = index.locator(".library-list");
  const listPosition = await list.evaluate((element) => {
    element.scrollTop = element.scrollHeight;
    return element.scrollTop;
  });
  expect(listPosition).toBeGreaterThan(0);
  await page.getByRole("button", { name: "Stream", exact: true }).click();
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await expect(list).toHaveAttribute("aria-busy", "false");
  await expect(index.locator(".library-item")).toHaveCount(loadedEntries);
  await expect
    .poll(() => list.evaluate((element) => element.scrollTop))
    .toBe(listPosition);
  await page.screenshot({
    path: testInfo.outputPath("library-index.png"),
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  expect(errors).toEqual([]);
  if (mobile) await expect(detail).not.toBeVisible();
});
