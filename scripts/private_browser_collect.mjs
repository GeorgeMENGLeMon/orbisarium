#!/usr/bin/env node
import { chromium } from "playwright-core";
import fs from "node:fs/promises";
import path from "node:path";

function parseArgs(argv) {
  const args = {
    browser: "chrome",
    headless: true,
    profileDir: ".secrets/browser-profiles/private-browser",
    platform: "web",
    sourceKind: "private_feed",
    url: "",
    output: "",
    limit: 20,
    detailLimit: 8,
    timeoutMs: 30000,
    scrolls: 5,
    holdSeconds: 0,
    login: false,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--headed") args.headless = false;
    else if (arg === "--headless") args.headless = true;
    else if (arg === "--browser") args.browser = argv[++i];
    else if (arg === "--profile-dir") args.profileDir = argv[++i];
    else if (arg === "--platform") args.platform = argv[++i];
    else if (arg === "--source-kind") args.sourceKind = argv[++i];
    else if (arg === "--url") args.url = argv[++i];
    else if (arg === "--output") args.output = argv[++i];
    else if (arg === "--limit") args.limit = Number(argv[++i]);
    else if (arg === "--detail-limit") args.detailLimit = Number(argv[++i]);
    else if (arg === "--timeout-ms") args.timeoutMs = Number(argv[++i]);
    else if (arg === "--scrolls") args.scrolls = Number(argv[++i]);
    else if (arg === "--hold-seconds") args.holdSeconds = Number(argv[++i]);
    else if (arg === "--login") args.login = true;
    else if (arg === "--help" || arg === "-h") {
      console.log(`Usage:
  node scripts/private_browser_collect.mjs --platform zhihu --url https://www.zhihu.com/collection/... --profile-dir .secrets/browser-profiles/zhihu --output out.json
  node scripts/private_browser_collect.mjs --platform x --url https://x.com/i/bookmarks --profile-dir .secrets/browser-profiles/x --output out.json
`);
      process.exit(0);
    }
  }
  if (!args.url) throw new Error("--url is required");
  if (!args.output) throw new Error("--output is required");
  return args;
}

function clean(value) {
  return String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
}

function dedupeByUrl(items) {
  const seen = new Set();
  const out = [];
  for (const item of items) {
    const key = item.url || `${item.title}:${item.author_name}:${item.excerpt}`;
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push(item);
  }
  return out;
}

async function settle(page, scrolls) {
  await page.waitForLoadState("domcontentloaded", { timeout: 15000 }).catch(() => {});
  await page.waitForLoadState("networkidle", { timeout: 10000 }).catch(() => {});
  for (let i = 0; i < scrolls; i += 1) {
    await page.evaluate(() => window.scrollBy(0, Math.max(700, window.innerHeight * 0.8)));
    await page.waitForTimeout(600);
  }
}

async function extractFeedItems(page, platform) {
  return await page.evaluate((platformName) => {
    const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
    const absolute = (href) => {
      try {
        return new URL(href, location.href).href;
      } catch {
        return "";
      }
    };
    if (platformName === "x") {
      const tweets = Array.from(document.querySelectorAll('article[data-testid="tweet"], article'));
      return tweets.map((node) => {
        const linkCandidates = Array.from(node.querySelectorAll('a[href*="/status/"], a[href*="/i/status/"]'));
        const statusLink = linkCandidates.map((a) => absolute(a.getAttribute("href") || "")).find(Boolean) || "";
        const userLink = Array.from(node.querySelectorAll('a[href^="/"], a[href^="https://x.com/"]'))
          .map((a) => absolute(a.getAttribute("href") || ""))
          .find((href) => href && !href.includes("/status/") && !href.includes("/i/")) || "";
        const authorText = clean(Array.from(node.querySelectorAll('[data-testid="User-Name"], a[role="link"]')).map((el) => el.innerText || el.textContent || "").join(" "));
        const tweetText = clean(Array.from(node.querySelectorAll('[data-testid="tweetText"]')).map((el) => el.innerText || el.textContent || "").join("\n"));
        const images = Array.from(node.querySelectorAll('img[src]')).map((img) => ({
          src: img.currentSrc || img.src,
          alt: clean(img.alt || img.getAttribute("aria-label") || ""),
          width: Number(img.naturalWidth || img.width || 0),
          height: Number(img.naturalHeight || img.height || 0),
        }));
        const links = Array.from(node.querySelectorAll("a[href]")).map((a) => ({
          text: clean(a.innerText || a.textContent || ""),
          href: absolute(a.getAttribute("href") || ""),
        }));
        const handleMatch = authorText.match(/@([A-Za-z0-9_]{2,32})/);
        const postMatch = statusLink.match(/status\/(\d+)/);
        return {
          platform: "x",
          url: statusLink,
          title: tweetText ? tweetText.slice(0, 120) : authorText || statusLink,
          author_name: authorText,
          author_url: userLink,
          author_handle: handleMatch ? handleMatch[1] : "",
          post_id: postMatch ? postMatch[1] : "",
          excerpt: tweetText,
          body_text: tweetText,
          comments: [],
          links,
          images,
          diagnostics: { selector: "article[data-testid=tweet]", text_length: tweetText.length },
        };
      }).filter((item) => item.url || item.body_text);
    }
    const selectors = [
      ".CollectionDetailPageItem",
      ".ContentItem",
      ".List-item",
      ".AnswerItem",
      "article",
    ];
    const nodes = selectors.flatMap((selector) => Array.from(document.querySelectorAll(selector)));
    const uniqueNodes = Array.from(new Set(nodes));
    return uniqueNodes.map((node) => {
      const anchors = Array.from(node.querySelectorAll("a[href]"));
      const answerLink = anchors
        .map((a) => absolute(a.getAttribute("href") || ""))
        .find((href) => href.includes("zhihu.com") && (href.includes("/answer/") || href.includes("/p/") || href.includes("/question/"))) || "";
      const authorLink = anchors
        .map((a) => absolute(a.getAttribute("href") || ""))
        .find((href) => href.includes("zhihu.com/people/") || href.includes("zhihu.com/org/")) || "";
      const heading = clean(Array.from(node.querySelectorAll("h1,h2,h3,.ContentItem-title,.QuestionItem-title")).map((el) => el.innerText || el.textContent || "").join(" "));
      const text = clean(node.innerText || node.textContent || "");
      const author = clean(Array.from(node.querySelectorAll(".AuthorInfo-name, .UserLink, [class*=AuthorInfo] a")).map((el) => el.innerText || el.textContent || "").find(Boolean) || "");
      const images = Array.from(node.querySelectorAll('img[src]')).map((img) => ({
        src: img.currentSrc || img.src,
        alt: clean(img.alt || img.getAttribute("aria-label") || ""),
        width: Number(img.naturalWidth || img.width || 0),
        height: Number(img.naturalHeight || img.height || 0),
      }));
      const links = anchors.map((a) => ({ text: clean(a.innerText || a.textContent || ""), href: absolute(a.getAttribute("href") || "") }));
      return {
        platform: "zhihu",
        url: answerLink,
        title: heading || text.slice(0, 120),
        author_name: author,
        author_url: authorLink,
        excerpt: text.slice(0, 1000),
        body_text: "",
        comments: [],
        links,
        images,
        diagnostics: { selector: "zhihu-feed-item", text_length: text.length },
      };
    }).filter((item) => item.url || item.title || item.excerpt);
  }, platform);
}

async function autoExpand(page) {
  const labels = ["阅读全文", "展开阅读全文", "显示全部", "展开全部", "Show more", "Read more", "More"];
  for (const label of labels) {
    for (let i = 0; i < 2; i += 1) {
      const locator = page.getByText(label, { exact: false }).first();
      try {
        if (!(await locator.isVisible({ timeout: 500 }))) break;
        await locator.click({ timeout: 1000 });
        await page.waitForTimeout(500);
      } catch {
        break;
      }
    }
  }
}

async function extractDetail(page, platform) {
  return await page.evaluate((platformName) => {
    const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
    const bodySelectors = platformName === "x"
      ? ['article[data-testid="tweet"]', 'article', 'main']
      : [".Post-RichTextContainer", ".RichContent-inner", ".RichText", ".AnswerItem", "article", "main"];
    const regions = bodySelectors
      .flatMap((selector) => Array.from(document.querySelectorAll(selector)).map((node) => ({ selector, node })))
      .map(({ selector, node }) => ({ selector, node, text: clean(node.innerText || node.textContent || "") }))
      .filter((entry) => entry.text.length > 0)
      .sort((a, b) => b.text.length - a.text.length);
    const primary = regions[0]?.node || document.body;
    const bodyText = clean(primary?.innerText || primary?.textContent || "");
    const comments = Array.from(document.querySelectorAll('[data-testid="reply"], .CommentItem, .NestComment, [class*=Comment]'))
      .map((node) => clean(node.innerText || node.textContent || ""))
      .filter((text) => text.length >= 30)
      .slice(0, 20);
    const links = Array.from(primary?.querySelectorAll?.("a[href]") || []).map((a) => ({
      text: clean(a.innerText || a.textContent || ""),
      href: a.href,
    }));
    const images = Array.from(primary?.querySelectorAll?.("img[src]") || []).map((img) => ({
      src: img.currentSrc || img.src,
      alt: clean(img.alt || img.getAttribute("aria-label") || ""),
      width: Number(img.naturalWidth || img.width || 0),
      height: Number(img.naturalHeight || img.height || 0),
    }));
    const pageText = clean(document.body?.innerText || "");
    return {
      title: clean(document.querySelector("h1")?.innerText || document.title || ""),
      body_text: bodyText,
      comments,
      links,
      images,
      diagnostics: {
        actual_url: location.href,
        page_text_length: pageText.length,
        primary_text_length: bodyText.length,
        selected_region_count: regions.length,
        needs_login: /登录|Sign in|Log in|注册/i.test(pageText),
        captcha_likely: /验证码|安全验证|captcha|unusual traffic|稍后重试/i.test(pageText),
      },
    };
  }, platform);
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  await fs.mkdir(args.profileDir, { recursive: true });
  await fs.mkdir(path.dirname(args.output), { recursive: true });
  const context = await chromium.launchPersistentContext(args.profileDir, {
    channel: args.browser === "chrome" ? "chrome" : undefined,
    headless: args.headless,
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    viewport: { width: 1365, height: 900 },
  });
  const page = context.pages()[0] || await context.newPage();
  try {
    await page.goto(args.url, { waitUntil: "domcontentloaded", timeout: args.timeoutMs });
    if (args.login) {
      await page.waitForTimeout(Math.max(15, args.holdSeconds) * 1000);
    }
    await settle(page, args.scrolls);
    let items = dedupeByUrl(await extractFeedItems(page, args.platform)).slice(0, args.limit);
    const sourceDiagnostics = await page.evaluate(() => {
      const text = String(document.body?.innerText || "");
      return {
        actual_url: location.href,
        page_text_length: text.length,
        needs_login: /登录|Sign in|Log in|注册/i.test(text),
        captcha_likely: /验证码|安全验证|captcha|unusual traffic|稍后重试/i.test(text),
      };
    });
    const detailCount = Math.min(args.detailLimit, items.length);
    for (let i = 0; i < detailCount; i += 1) {
      const item = items[i];
      if (!item.url) continue;
      const detailPage = await context.newPage();
      try {
        await detailPage.goto(item.url, { waitUntil: "domcontentloaded", timeout: args.timeoutMs });
        await settle(detailPage, Math.min(3, args.scrolls));
        await autoExpand(detailPage);
        const detail = await extractDetail(detailPage, args.platform);
        items[i] = {
          ...item,
          title: detail.title || item.title,
          body_text: detail.body_text || item.body_text,
          comments: detail.comments || [],
          links: detail.links?.length ? detail.links : item.links,
          images: detail.images?.length ? detail.images : item.images,
          diagnostics: { ...(item.diagnostics || {}), detail: detail.diagnostics },
        };
      } catch (error) {
        items[i] = { ...item, diagnostics: { ...(item.diagnostics || {}), detail_error: String(error?.message || error) } };
      } finally {
        await detailPage.close();
      }
    }
    const payload = {
      status: sourceDiagnostics.needs_login || sourceDiagnostics.captcha_likely ? "blocked" : "pass",
      platform: args.platform,
      source_kind: args.sourceKind,
      feed_url: args.url,
      captured_at: new Date().toISOString(),
      diagnostics: sourceDiagnostics,
      items,
    };
    await fs.writeFile(args.output, JSON.stringify(payload, null, 2), "utf8");
    console.log(JSON.stringify({ status: payload.status, item_count: items.length, output: args.output }));
  } finally {
    await context.close();
  }
}

main().catch((error) => {
  console.error(error?.stack || String(error));
  process.exit(1);
});
