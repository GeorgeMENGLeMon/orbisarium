#!/usr/bin/env node
import { chromium } from "playwright-core";
import fs from "node:fs/promises";
import path from "node:path";

function parseArgs(argv) {
  const args = {
    browser: "chrome",
    headless: true,
    holdSeconds: 0,
    profileDir: ".secrets/browser-profiles/zhihu",
    timeoutMs: 30000,
    url: "https://www.zhihu.com",
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--headed") args.headless = false;
    else if (arg === "--headless") args.headless = true;
    else if (arg === "--login") args.login = true;
    else if (arg === "--screenshot") args.screenshot = argv[++i];
    else if (arg === "--url") args.url = argv[++i];
    else if (arg === "--profile-dir") args.profileDir = argv[++i];
    else if (arg === "--browser") args.browser = argv[++i];
    else if (arg === "--timeout-ms") args.timeoutMs = Number(argv[++i]);
    else if (arg === "--hold-seconds") args.holdSeconds = Number(argv[++i]);
    else if (arg === "--help" || arg === "-h") {
      console.log(`Usage:
  node scripts/zhihu_playwright_detail.mjs --url <url> --profile-dir .secrets/browser-profiles/zhihu
  node scripts/zhihu_playwright_detail.mjs --login --headed --url https://www.zhihu.com --profile-dir .secrets/browser-profiles/zhihu

Options:
  --headed                 Show Chrome, needed for one-time login.
  --headless               Run without stealing the foreground. Default.
  --login                  Hold the browser for manual login, then save profile state.
  --hold-seconds <n>       Extra seconds to keep login window open. Default: 0.
  --screenshot <path>      Save a screenshot artifact.
  --browser chrome|chromium Use system Chrome by default.
`);
      process.exit(0);
    }
  }
  return args;
}

function clean(value) {
  return String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
}

async function autoExpand(page) {
  const labels = [
    "阅读全文",
    "展开阅读全文",
    "显示全部",
    "展开全部",
    "展开",
    "Continue reading",
    "Read more",
  ];
  for (const label of labels) {
    for (let attempt = 0; attempt < 3; attempt += 1) {
      const locator = page.getByText(label, { exact: false }).first();
      try {
        if (!(await locator.isVisible({ timeout: 800 }))) break;
        await locator.click({ timeout: 1000 });
        await page.waitForTimeout(500);
      } catch {
        break;
      }
    }
  }
}

async function settleAndScroll(page) {
  await page.waitForLoadState("domcontentloaded", { timeout: 15000 }).catch(() => {});
  await page.waitForLoadState("networkidle", { timeout: 10000 }).catch(() => {});
  await autoExpand(page);
  for (let i = 0; i < 4; i += 1) {
    await page.evaluate(() => window.scrollBy(0, Math.max(600, window.innerHeight * 0.75)));
    await page.waitForTimeout(350);
    await autoExpand(page);
  }
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(250);
}

async function extractDetail(page) {
  return await page.evaluate(() => {
    const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
    const selectorCandidates = [
      ".Question-main .RichContent-inner",
      ".Question-main .RichText",
      ".AnswerItem .RichContent-inner",
      ".AnswerItem .RichText",
      ".Post-RichTextContainer",
      ".Post-content",
      ".RichContent-inner",
      ".RichText",
      "article",
      "main",
      "body",
    ];
    const regions = selectorCandidates
      .flatMap((selector) => Array.from(document.querySelectorAll(selector)))
      .map((node) => ({
        selector: selectorCandidates.find((selector) => node.matches?.(selector)) || "",
        node,
        text: clean(node.innerText || node.textContent || ""),
      }))
      .filter((entry) => entry.text.length > 0)
      .sort((a, b) => b.text.length - a.text.length);
    const primary = regions[0]?.node || document.body;
    const primaryText = clean(primary?.innerText || primary?.textContent || "");
    const links = Array.from(primary?.querySelectorAll?.("a[href]") || []).map((link) => ({
      text: clean(link.innerText || link.textContent || ""),
      href: link.href,
    }));
    const images = Array.from(primary?.querySelectorAll?.("img[src]") || []).map((image) => ({
      src: image.currentSrc || image.src,
      alt: clean(image.alt || image.getAttribute("aria-label") || ""),
      width: Number(image.naturalWidth || image.width || 0),
      height: Number(image.naturalHeight || image.height || 0),
    }));
    const pageText = clean(document.body?.innerText || "");
    return {
      title: clean(document.querySelector("h1")?.innerText || document.title || ""),
      bodyText: primaryText,
      bodySelector: regions[0]?.selector || "body",
      url: location.href,
      links,
      images,
      diagnostics: {
        pageTextLength: pageText.length,
        primaryTextLength: primaryText.length,
        needsLogin: /登录后|注册|验证码|安全验证|Sign in/i.test(pageText),
        captchaLikely: /验证码|安全验证|captcha/i.test(pageText),
        selectedRegionCount: regions.length,
      },
    };
  });
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  await fs.mkdir(args.profileDir, { recursive: true });
  const launchOptions = {
    channel: args.browser === "chrome" ? "chrome" : undefined,
    headless: args.headless,
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    viewport: { width: 1365, height: 900 },
  };
  const context = await chromium.launchPersistentContext(args.profileDir, launchOptions);
  const page = context.pages()[0] || await context.newPage();
  try {
    await page.goto(args.url, { waitUntil: "domcontentloaded", timeout: args.timeoutMs });
    if (args.login) {
      const holdMs = Math.max(0, args.holdSeconds) * 1000;
      if (holdMs > 0) await page.waitForTimeout(holdMs);
      else await page.waitForTimeout(30000);
    }
    await settleAndScroll(page);
    const detail = await extractDetail(page);
    if (args.screenshot) {
      await fs.mkdir(path.dirname(args.screenshot), { recursive: true });
      await page.screenshot({ path: args.screenshot, fullPage: true });
      detail.screenshotPath = args.screenshot;
    }
    console.log(JSON.stringify(detail));
  } finally {
    await context.close();
  }
}

main().catch((error) => {
  console.error(error?.stack || String(error));
  process.exit(1);
});
