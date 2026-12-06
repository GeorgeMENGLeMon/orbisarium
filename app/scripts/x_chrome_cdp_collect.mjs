#!/usr/bin/env node
import { chromium } from "playwright-core";
import fs from "node:fs/promises";
import path from "node:path";

function parseArgs(argv) {
  const args = {
    cdpUrl: "http://127.0.0.1:9223",
    outputDir: "artifacts/personal-feeds/x-cdp",
    routes: ["home", "bookmarks"],
    limit: 80,
    detailLimit: 0,
    scrolls: 8,
    waitMs: 900,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--cdp-url") args.cdpUrl = argv[++i];
    else if (arg === "--output-dir") args.outputDir = argv[++i];
    else if (arg === "--routes") args.routes = argv[++i].split(",").map((v) => v.trim()).filter(Boolean);
    else if (arg === "--limit") args.limit = Number(argv[++i]);
    else if (arg === "--detail-limit") args.detailLimit = Number(argv[++i]);
    else if (arg === "--scrolls") args.scrolls = Number(argv[++i]);
    else if (arg === "--wait-ms") args.waitMs = Number(argv[++i]);
    else if (arg === "--help" || arg === "-h") {
      console.log(`Usage:
  node scripts/x_chrome_cdp_collect.mjs --cdp-url http://127.0.0.1:9223 --routes home,bookmarks --output-dir artifacts/personal-feeds/account-pools/2026-06-22

This script attaches to a user-opened Chrome via CDP and reads visible X pages.
It does not export cookies, send posts, like, follow, or mutate account state.
`);
      process.exit(0);
    }
  }
  return args;
}

function routeUrl(route) {
  if (route === "home") return "https://x.com/home";
  if (route === "bookmarks") return "https://x.com/i/bookmarks";
  if (route === "following") return "https://x.com/home";
  if (route.startsWith("http")) return route;
  return `https://x.com/${route.replace(/^@/, "")}`;
}

async function settle(page, scrolls, waitMs) {
  await page.waitForLoadState("domcontentloaded", { timeout: 20000 }).catch(() => {});
  await page.waitForTimeout(waitMs);
  for (let i = 0; i < scrolls; i += 1) {
    await page.evaluate(() => window.scrollBy(0, Math.max(900, window.innerHeight * 0.9))).catch(() => {});
    await page.waitForTimeout(waitMs);
  }
}

async function extractXPage(page, route, limit) {
  return await page.evaluate(
    ({ routeName, itemLimit }) => {
      const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
      const absolute = (href) => {
        try {
          return new URL(href, location.href).href;
        } catch {
          return "";
        }
      };
      const reserved = new Set([
        "home", "explore", "notifications", "messages", "i", "settings", "compose",
        "search", "tos", "privacy", "login", "signup", "download",
      ]);
      const accountFromHref = (href) => {
        try {
          const url = new URL(href, location.href);
          if (!["x.com", "www.x.com", "twitter.com", "www.twitter.com"].includes(url.hostname)) return "";
          const part = url.pathname.split("/").filter(Boolean)[0] || "";
          if (!part || reserved.has(part) || part.length > 32) return "";
          return part;
        } catch {
          return "";
        }
      };
      const pageText = clean(document.body?.innerText || "");
      const articles = Array.from(document.querySelectorAll('article[data-testid="tweet"], article'));
      const items = articles.map((node, index) => {
        const statusUrl = Array.from(node.querySelectorAll('a[href*="/status/"], a[href*="/i/status/"]'))
          .map((a) => absolute(a.getAttribute("href") || ""))
          .find(Boolean) || "";
        const userNameText = clean(Array.from(node.querySelectorAll('[data-testid="User-Name"]'))
          .map((el) => el.innerText || el.textContent || "")
          .join(" "));
        const rawArticleText = clean(node.innerText || node.textContent || "");
        const tweetTextNodeText = clean(Array.from(node.querySelectorAll('[data-testid="tweetText"]'))
          .map((el) => el.innerText || el.textContent || "")
          .join("\n"));
        const tweetText = tweetTextNodeText || rawArticleText;
        const allLinks = Array.from(node.querySelectorAll("a[href]")).map((a) => {
          const href = absolute(a.getAttribute("href") || "");
          return {
            text: clean(a.innerText || a.textContent || ""),
            href,
            account_handle: accountFromHref(href),
          };
        });
        const authorHandle =
          (userNameText.match(/@([A-Za-z0-9_]{1,32})/) || [])[1]
          || allLinks.map((link) => link.account_handle).find(Boolean)
          || "";
        const authorUrl = authorHandle ? `https://x.com/${authorHandle}` : "";
        const postId = (statusUrl.match(/status\/(\d+)/) || [])[1] || "";
        const media = Array.from(node.querySelectorAll('img[src], video')).map((el) => ({
          src: el.currentSrc || el.src || "",
          poster: el.poster || "",
          alt: clean(el.alt || el.getAttribute("aria-label") || ""),
          width: Number(el.naturalWidth || el.videoWidth || el.width || 0),
          height: Number(el.naturalHeight || el.videoHeight || el.height || 0),
          kind: el.tagName.toLowerCase(),
        }));
        const externalLinks = allLinks.filter((link) => {
          if (!link.href) return false;
          try {
            const url = new URL(link.href);
            return !["x.com", "www.x.com", "twitter.com", "www.twitter.com"].includes(url.hostname);
          } catch {
            return false;
          }
        });
        return {
          route: routeName,
          item_index: index,
          platform: "x",
          url: statusUrl,
          post_id: postId,
          author_handle: authorHandle,
          author_name: userNameText,
          author_url: authorUrl,
          title: tweetText ? tweetText.slice(0, 140) : userNameText || statusUrl,
          body_text: tweetText,
          links: allLinks,
          external_links: externalLinks,
          media_assets: media,
          source_mode: "chrome_cdp_logged_in_profile",
          privacy_level: routeName === "bookmarks" ? "private_personalized" : "personalized_timeline",
          provenance_json: {
            source_mode: "chrome_cdp_logged_in_profile",
            route: routeName,
            x_only: true,
            private_personalized: routeName === "bookmarks",
          },
        };
      }).filter((item) => item.url || item.body_text || item.author_handle);
      const accountCounts = new Map();
      for (const link of Array.from(document.querySelectorAll('a[href^="/"], a[href^="https://x.com/"], a[href^="https://twitter.com/"]'))) {
        const href = absolute(link.getAttribute("href") || "");
        const handle = accountFromHref(href);
        if (!handle) continue;
        const text = clean(link.innerText || link.textContent || "");
        const prev = accountCounts.get(handle) || { handle, url: `https://x.com/${handle}`, text_samples: [], count: 0 };
        prev.count += 1;
        if (text && prev.text_samples.length < 5 && !prev.text_samples.includes(text)) prev.text_samples.push(text);
        accountCounts.set(handle, prev);
      }
      const loginUrlLikely = /\/i\/jf\/onboarding\/web|\/login|\/flow\/login/.test(location.href);
      return {
        route: routeName,
        actual_url: location.href,
        title: document.title,
        collected_at: new Date().toISOString(),
        page_text_length: pageText.length,
        blocked_login_required: loginUrlLikely || (/Log in|Sign in|登录|注册/.test(pageText) && !items.length),
        blocked_verification: /captcha|unusual activity|unusual traffic|稍后重试|安全验证|验证/.test(pageText),
        items: items.slice(0, itemLimit),
        account_hints: Array.from(accountCounts.values()).sort((a, b) => b.count - a.count).slice(0, itemLimit),
      };
    },
    { routeName: route, itemLimit: limit },
  );
}

async function extractXDetail(page, url, waitMs) {
  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
  await settle(page, 1, waitMs);
  return await page.evaluate(() => {
    const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
    const absolute = (href) => {
      try {
        return new URL(href, location.href).href;
      } catch {
        return "";
      }
    };
    const extractArticle = (node, index) => {
      const statusUrl = Array.from(node.querySelectorAll('a[href*="/status/"], a[href*="/i/status/"]'))
        .map((a) => absolute(a.getAttribute("href") || ""))
        .find(Boolean) || "";
      const userNameText = clean(Array.from(node.querySelectorAll('[data-testid="User-Name"]'))
        .map((el) => el.innerText || el.textContent || "")
        .join(" "));
      const rawArticleText = clean(node.innerText || node.textContent || "");
      const tweetTextNodeText = clean(Array.from(node.querySelectorAll('[data-testid="tweetText"]'))
        .map((el) => el.innerText || el.textContent || "")
        .join("\n"));
      const tweetText = tweetTextNodeText || rawArticleText;
      const allLinks = Array.from(node.querySelectorAll("a[href]")).map((a) => ({
        text: clean(a.innerText || a.textContent || ""),
        href: absolute(a.getAttribute("href") || ""),
      }));
      const authorHandle = (userNameText.match(/@([A-Za-z0-9_]{1,32})/) || [])[1] || "";
      const postId = (statusUrl.match(/status\/(\d+)/) || [])[1] || "";
      const media = Array.from(node.querySelectorAll('img[src], video')).map((el) => ({
        src: el.currentSrc || el.src || "",
        poster: el.poster || "",
        alt: clean(el.alt || el.getAttribute("aria-label") || ""),
        width: Number(el.naturalWidth || el.videoWidth || el.width || 0),
        height: Number(el.naturalHeight || el.videoHeight || el.height || 0),
        kind: el.tagName.toLowerCase(),
      }));
      return {
        item_index: index,
        url: statusUrl,
        post_id: postId,
        author_name: userNameText,
        author_handle: authorHandle,
        author_url: authorHandle ? `https://x.com/${authorHandle}` : "",
        text: tweetText,
        links: allLinks,
        media_assets: media,
      };
    };
    const pageText = clean(document.body?.innerText || "");
    const articles = Array.from(document.querySelectorAll('article[data-testid="tweet"], article'))
      .map(extractArticle)
      .filter((item) => item.url || item.text || item.author_handle);
    const main = articles.find((item) => location.href.includes(item.post_id)) || articles[0] || {};
    return {
      actual_url: location.href,
      title: document.title,
      body_text: main.text || "",
      main,
      replies: articles.filter((item) => item !== main).slice(0, 12).map((item) => ({
        url: item.url,
        post_id: item.post_id,
        author_name: item.author_name,
        author_handle: item.author_handle,
        author_url: item.author_url,
        text: item.text,
        links: item.links,
        media_assets: item.media_assets,
      })),
      links: main.links || [],
      images: main.media_assets || [],
      diagnostics: {
        page_text_length: pageText.length,
        article_count: articles.length,
        blocked_login_required: /\/i\/jf\/onboarding\/web|\/login|\/flow\/login/.test(location.href) || (/Log in|Sign in|登录|注册/.test(pageText) && !articles.length),
        blocked_verification: /captcha|unusual activity|unusual traffic|稍后重试|安全验证|验证/.test(pageText),
      },
    };
  });
}

async function enrichXItemsWithDetails(page, payload, detailLimit, waitMs) {
  if (!detailLimit || detailLimit <= 0) return payload;
  const enriched = [];
  const seen = new Set();
  for (const item of payload.items || []) {
    if (!item.url || seen.has(item.url) || enriched.length >= detailLimit) {
      enriched.push(item);
      continue;
    }
    seen.add(item.url);
    const detail = await extractXDetail(page, item.url, waitMs).catch((error) => ({
      actual_url: item.url,
      body_text: "",
      replies: [],
      links: [],
      images: [],
      diagnostics: { failed: true, error: String(error?.message || error) },
    }));
    enriched.push({
      ...item,
      title: detail.body_text ? detail.body_text.slice(0, 140) : item.title,
      body_text: detail.body_text || item.body_text || "",
      detail,
      reply_items: detail.replies || [],
      links: detail.links?.length ? detail.links : item.links,
      media_assets: detail.images?.length ? detail.images : item.media_assets,
    });
  }
  for (const item of (payload.items || []).slice(enriched.length)) {
    enriched.push(item);
  }
  return { ...payload, items: enriched };
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  await fs.mkdir(args.outputDir, { recursive: true });
  const browser = await chromium.connectOverCDP(args.cdpUrl);
  const context = browser.contexts()[0] || await browser.newContext();
  const page = context.pages().find((p) => p.url().includes("x.com")) || await context.newPage();
  const summary = {
    cdp_url: args.cdpUrl,
    output_dir: args.outputDir,
    collected_at: new Date().toISOString(),
    routes: [],
  };
  for (const route of args.routes) {
    const url = routeUrl(route);
    const routeName = route.replace(/^https?:\/\//, "").replace(/[^A-Za-z0-9_-]+/g, "_");
    await page.goto(url, { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
    await settle(page, args.scrolls, args.waitMs);
    let payload = await extractXPage(page, routeName, args.limit);
    payload = await enrichXItemsWithDetails(page, payload, args.detailLimit, args.waitMs);
    const outPath = path.join(args.outputDir, `x-cdp-${routeName}.json`);
    await fs.writeFile(outPath, JSON.stringify(payload, null, 2));
    summary.routes.push({
      route: routeName,
      url,
      actual_url: payload.actual_url,
      status: payload.blocked_login_required ? "blocked_login_required" : payload.blocked_verification ? "blocked_verification" : "ok",
      items: payload.items.length,
      account_hints: payload.account_hints.length,
      output: outPath,
    });
  }
  const summaryPath = path.join(args.outputDir, "x-cdp-summary.json");
  await fs.writeFile(summaryPath, JSON.stringify(summary, null, 2));
  console.log(JSON.stringify(summary, null, 2));
  process.exit(0);
}

main().catch((error) => {
  console.error(JSON.stringify({ status: "failed", error: String(error?.stack || error) }, null, 2));
  process.exit(1);
});
