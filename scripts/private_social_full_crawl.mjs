#!/usr/bin/env node
import { chromium } from "playwright-core";
import fs from "node:fs/promises";
import path from "node:path";

function parseArgs(argv) {
  const args = {
    platform: "x",
    output: "",
    profileDir: ".secrets/browser-profiles/zhihu",
    cdpUrl: "http://127.0.0.1:9223",
    browserChannel: "chrome",
    collectionUrl: "https://www.zhihu.com/collection/747285069",
    maxItems: 500,
    detailLimit: 80,
    detailOffset: 0,
    detailSource: "collection",
    detailInput: "",
    detailTimeoutMs: 45000,
    maxScrolls: 80,
    stableRounds: 8,
    waitMs: 900,
    headless: true,
    includeComments: false,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--platform") args.platform = argv[++i];
    else if (arg === "--output") args.output = argv[++i];
    else if (arg === "--profile-dir") args.profileDir = argv[++i];
    else if (arg === "--cdp-url") args.cdpUrl = argv[++i];
    else if (arg === "--collection-url") args.collectionUrl = argv[++i];
    else if (arg === "--browser-channel") args.browserChannel = argv[++i];
    else if (arg === "--max-items") args.maxItems = Number(argv[++i]);
    else if (arg === "--detail-limit") args.detailLimit = Number(argv[++i]);
    else if (arg === "--detail-offset") args.detailOffset = Number(argv[++i]);
    else if (arg === "--detail-source") args.detailSource = argv[++i];
    else if (arg === "--detail-input") args.detailInput = argv[++i];
    else if (arg === "--detail-timeout-ms") args.detailTimeoutMs = Number(argv[++i]);
    else if (arg === "--max-scrolls") args.maxScrolls = Number(argv[++i]);
    else if (arg === "--stable-rounds") args.stableRounds = Number(argv[++i]);
    else if (arg === "--wait-ms") args.waitMs = Number(argv[++i]);
    else if (arg === "--headed") args.headless = false;
    else if (arg === "--headless") args.headless = true;
    else if (arg === "--include-comments") args.includeComments = true;
    else if (arg === "--help" || arg === "-h") {
      console.log(`Usage:
  node scripts/private_social_full_crawl.mjs --platform x --profile-dir .secrets/browser-profiles/x --output out.json
  node scripts/private_social_full_crawl.mjs --platform zhihu --profile-dir .secrets/browser-profiles/zhihu --collection-url https://www.zhihu.com/collection/747285069 --output out.json

Reads logged-in pages through a dedicated local browser profile. It does not export cookies
and does not mutate account state.
`);
      process.exit(0);
    }
  }
  if (!args.output) throw new Error("--output is required");
  return args;
}

function resolveBrowserChannel(rawChannel) {
  const value = String(rawChannel || "").trim().toLowerCase();
  if (!value || value === "default" || value === "bundled" || value === "playwright" || value === "chromium") {
    return undefined;
  }
  return rawChannel;
}

const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const withTimeout = async (promise, ms, fallback) => {
  let timer;
  try {
    return await Promise.race([
      promise,
      new Promise((resolve) => {
        timer = setTimeout(() => resolve(fallback), ms);
      }),
    ]);
  } finally {
    if (timer) clearTimeout(timer);
  }
};

async function settle(page, waitMs = 900) {
  await page.waitForLoadState("domcontentloaded", { timeout: 20000 }).catch(() => {});
  await page.waitForLoadState("networkidle", { timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(waitMs);
}

async function closeContextSafely(context, timeoutMs = 4000) {
  await withTimeout(
    context.close().catch(() => {}),
    timeoutMs,
    null,
  );
}

function persistentContextOptions(args) {
  return {
    channel: resolveBrowserChannel(args.browserChannel),
    headless: args.headless,
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
    viewport: { width: 1365, height: 900 },
    args: [
      "--disable-blink-features=AutomationControlled",
      "--window-size=1365,900",
    ],
    ignoreDefaultArgs: ["--enable-automation"],
  };
}

async function hardenContext(context) {
  await context.addInitScript(() => {
    try {
      if (navigator.webdriver) {
        delete Object.getPrototypeOf(navigator).webdriver;
      }
    } catch {}
    try {
      Object.defineProperty(navigator, "languages", { get: () => ["zh-CN", "zh", "en-US", "en"] });
    } catch {}
    try {
      Object.defineProperty(navigator, "platform", { get: () => "MacIntel" });
    } catch {}
  });
}

async function scrollUntilStable(page, extractor, options) {
  const { maxScrolls, stableRounds, waitMs, maxItems } = options;
  const seen = new Map();
  let stable = 0;
  let lastSize = 0;
  for (let i = 0; i < maxScrolls; i += 1) {
    const batch = await extractor();
    for (const item of batch) {
      const key = item.key || item.url || item.handle || item.id || JSON.stringify(item).slice(0, 200);
      if (!key) continue;
      seen.set(key, { ...seen.get(key), ...item });
    }
    if (seen.size >= maxItems) break;
    stable = seen.size === lastSize ? stable + 1 : 0;
    lastSize = seen.size;
    if (stable >= stableRounds) break;
    await page.evaluate(() => window.scrollBy(0, Math.max(900, window.innerHeight * 0.92))).catch(() => {});
    await page.waitForTimeout(waitMs);
  }
  return Array.from(seen.values()).slice(0, maxItems);
}

async function pageDiagnostics(page, platform = "") {
  return await page.evaluate((platformName) => {
    const text = String(document.body?.innerText || "");
    const href = location.href;
    const xRootLanding =
      platformName === "x" &&
      /^https:\/\/x\.com\/?$/.test(href) &&
      text.length < 500 &&
      !document.querySelector('article[data-testid="tweet"]') &&
      !document.querySelector('a[data-testid="AppTabBar_Profile_Link"]');
    return {
      actual_url: href,
      title: document.title,
      page_text_length: text.length,
      needs_login:
        /登录|注册|Sign in|Log in/i.test(text) ||
        /\/login|\/flow\/login|\/onboarding/.test(href) ||
        xRootLanding,
      captcha_likely: /验证码|安全验证|captcha|unusual traffic|稍后重试|unusual activity/i.test(text),
      x_root_landing: xRootLanding,
    };
  }, platform);
}

async function expandZhihuOriginal(page, { includeComments = false, rounds = 5, waitMs = 350 } = {}) {
  const labels = [
    "展开原文",
    "阅读全文",
    "展开阅读全文",
    "展开全部",
    "显示全部",
    "继续阅读",
    "查看全文",
    "展开剩余",
  ];
  const commentLabels = [
    "条评论",
    "查看全部",
    "点击查看全部评论",
    "展开其他",
    "展开更多回复",
    "查看全部回复",
  ];
  let totalClicks = 0;
  for (let round = 0; round < rounds; round += 1) {
    const clicked = await page.evaluate(({ labels, commentLabels, includeComments }) => {
      const clean = (value) => String(value || "").replace(/\s+/g, " ").trim();
      const clickableSelector = [
        "button",
        "a",
        "[role=button]",
        ".ContentItem-more",
        ".RichContent-collapsedText",
        ".Button",
        ".Zi",
        "span",
        "div",
      ].join(",");
      const isVisible = (el) => {
        const style = window.getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        return style.visibility !== "hidden" && style.display !== "none" && rect.width > 0 && rect.height > 0;
      };
      const wanted = includeComments ? labels.concat(commentLabels) : labels;
      const nodes = Array.from(document.querySelectorAll(clickableSelector));
      let count = 0;
      for (const node of nodes) {
        if (count >= 24) break;
        const text = clean(node.innerText || node.textContent || node.getAttribute("aria-label") || "");
        if (!text || !isVisible(node)) continue;
        if (!wanted.some((label) => text.includes(label))) continue;
        try {
          node.scrollIntoView({ block: "center", inline: "center" });
          node.click();
          count += 1;
        } catch {}
      }
      return count;
    }, { labels, commentLabels, includeComments });
    totalClicks += clicked;
    await page.waitForTimeout(waitMs);
    await page.evaluate(() => window.scrollBy(0, Math.max(450, window.innerHeight * 0.45))).catch(() => {});
    await page.waitForTimeout(waitMs);
    if (!clicked) {
      const more = await page.evaluate(({ labels, commentLabels, includeComments }) => {
        const text = String(document.body?.innerText || "");
        const wanted = includeComments ? labels.concat(commentLabels) : labels;
        return wanted.some((label) => text.includes(label));
      }, { labels, commentLabels, includeComments });
      if (!more) break;
    }
  }
  await page.evaluate(() => window.scrollTo(0, 0)).catch(() => {});
  await page.waitForTimeout(waitMs);
  return totalClicks;
}

async function discoverXProfile(page) {
  await page.goto("https://x.com/home", { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
  await settle(page);
  return await page.evaluate(() => {
    const absolute = (href) => {
      try { return new URL(href, location.href).href; } catch { return ""; }
    };
    const reserved = new Set(["home", "explore", "notifications", "messages", "i", "settings", "compose", "search"]);
    const profile =
      document.querySelector('a[data-testid="AppTabBar_Profile_Link"]') ||
      Array.from(document.querySelectorAll('nav a[href^="/"], a[aria-label*="Profile"]')).find((a) => {
        const part = (a.getAttribute("href") || "").split("/").filter(Boolean)[0] || "";
        return part && !reserved.has(part);
      });
    const href = profile ? absolute(profile.getAttribute("href") || "") : "";
    const handle = href ? new URL(href).pathname.split("/").filter(Boolean)[0] : "";
    return { handle, url: href || (handle ? `https://x.com/${handle}` : "") };
  });
}

async function collectXFollowing(page, profile, args) {
  if (!profile?.handle) {
    return { status: "blocked_no_profile_handle", url: "", diagnostics: await pageDiagnostics(page), accounts: [] };
  }
  const url = `https://x.com/${profile.handle}/following`;
  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
  await settle(page, args.waitMs);
  const accounts = await scrollUntilStable(
    page,
    () => page.evaluate(() => {
      const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
      const absolute = (href) => {
        if (!href) return "";
        try { return new URL(href, location.href).href; } catch { return ""; }
      };
      const reserved = new Set(["home", "explore", "notifications", "messages", "i", "settings", "compose", "search"]);
      return Array.from(document.querySelectorAll('[data-testid="UserCell"], div[role="button"]')).map((node) => {
        const link = Array.from(node.querySelectorAll('a[href^="/"], a[href^="https://x.com/"]')).find((a) => {
          const href = absolute(a.getAttribute("href") || "");
          if (!href) return false;
          const part = new URL(href).pathname.split("/").filter(Boolean)[0] || "";
          return part && !reserved.has(part) && !href.includes("/status/");
        });
        const url = link ? absolute(link.getAttribute("href") || "") : "";
        const handle = url ? new URL(url).pathname.split("/").filter(Boolean)[0] : "";
        const text = clean(node.innerText || node.textContent || "");
        const lines = text.split(/\n+/).map(clean).filter(Boolean);
        return {
          key: handle || url || text.slice(0, 80),
          platform: "x",
          handle,
          url,
          display_text: text,
          name: lines.find((line) => !line.startsWith("@")) || "",
          bio: lines.slice(0, 8).join(" | "),
          source_mode: "x_following_page",
          privacy_level: "private_personalized",
        };
      }).filter((item) => item.handle || item.url);
    }),
    args,
  );
  const diagnostics = await pageDiagnostics(page, "x");
  return {
    status: diagnostics.needs_login || diagnostics.captcha_likely ? "blocked" : "pass",
    url,
    diagnostics,
    accounts,
    completeness: { reached_stable_end: accounts.length < args.maxItems, max_items: args.maxItems },
  };
}

async function extractXTweets(page, routeName, itemLimit) {
  return await page.evaluate(({ routeName, itemLimit }) => {
    const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
    const absolute = (href) => {
      try { return new URL(href, location.href).href; } catch { return ""; }
    };
    const reserved = new Set(["home", "explore", "notifications", "messages", "i", "settings", "compose", "search"]);
    const accountFromHref = (href) => {
      try {
        const url = new URL(href, location.href);
        if (!["x.com", "www.x.com", "twitter.com", "www.twitter.com"].includes(url.hostname)) return "";
        const part = url.pathname.split("/").filter(Boolean)[0] || "";
        if (!part || reserved.has(part) || part.length > 32) return "";
        return part;
      } catch { return ""; }
    };
    return Array.from(document.querySelectorAll('article[data-testid="tweet"], article')).map((node, index) => {
      const links = Array.from(node.querySelectorAll("a[href]")).map((a) => {
        const href = absolute(a.getAttribute("href") || "");
        return { text: clean(a.innerText || a.textContent || ""), href, account_handle: accountFromHref(href) };
      });
      const statusUrl = links.map((l) => l.href).find((href) => /\/status\/\d+/.test(href)) || "";
      const userNameText = clean(Array.from(node.querySelectorAll('[data-testid="User-Name"]')).map((el) => el.innerText || el.textContent || "").join(" "));
      const bodyText = clean(Array.from(node.querySelectorAll('[data-testid="tweetText"]')).map((el) => el.innerText || el.textContent || "").join("\n"));
      const authorHandle = (userNameText.match(/@([A-Za-z0-9_]{1,32})/) || [])[1] || links.map((l) => l.account_handle).find(Boolean) || "";
      const media = Array.from(node.querySelectorAll('img[src], video')).map((el) => ({
        src: el.currentSrc || el.src || "",
        poster: el.poster || "",
        alt: clean(el.alt || el.getAttribute("aria-label") || ""),
        kind: el.tagName.toLowerCase(),
      }));
      return {
        key: statusUrl || `${authorHandle}:${bodyText.slice(0, 100)}`,
        platform: "x",
        route: routeName,
        url: statusUrl,
        post_id: (statusUrl.match(/status\/(\d+)/) || [])[1] || "",
        author_handle: authorHandle,
        author_name: userNameText,
        author_url: authorHandle ? `https://x.com/${authorHandle}` : "",
        title: bodyText.slice(0, 160) || userNameText,
        body_text: bodyText,
        links,
        external_links: links.filter((link) => {
          try {
            const url = new URL(link.href);
            return !["x.com", "www.x.com", "twitter.com", "www.twitter.com"].includes(url.hostname);
          } catch { return false; }
        }),
        media_assets: media,
        privacy_level: routeName === "bookmarks" ? "private_personalized" : "personalized_timeline",
        item_index: index,
      };
    }).filter((item) => item.url || item.body_text).slice(0, itemLimit);
  }, { routeName, itemLimit });
}

async function collectXBookmarks(page, args) {
  await page.goto("https://x.com/i/bookmarks", { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
  await settle(page, args.waitMs);
  const items = await scrollUntilStable(page, () => extractXTweets(page, "bookmarks", args.maxItems), args);
  const diagnostics = await pageDiagnostics(page, "x");
  return {
    status: diagnostics.needs_login || diagnostics.captcha_likely ? "blocked" : "pass",
    url: "https://x.com/i/bookmarks",
    diagnostics,
    items,
    completeness: { reached_stable_end: items.length < args.maxItems, max_items: args.maxItems },
  };
}

async function collectXHomeFeed(page, args) {
  await page.goto("https://x.com/home", { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
  await settle(page, args.waitMs);
  const items = await scrollUntilStable(
    page,
    () => extractXTweets(page, "home_feed", Math.min(args.maxItems, 80)),
    { ...args, maxItems: Math.min(args.maxItems, 80), maxScrolls: Math.min(args.maxScrolls, 20), stableRounds: Math.min(args.stableRounds, 5) },
  );
  const diagnostics = await pageDiagnostics(page, "x");
  return {
    status: diagnostics.needs_login || diagnostics.captcha_likely ? "blocked" : "pass",
    url: "https://x.com/home",
    diagnostics,
    items,
    completeness: { reached_stable_end: items.length < Math.min(args.maxItems, 80), max_items: Math.min(args.maxItems, 80) },
  };
}

async function collectXDetail(context, item, args) {
  if (!item.url) return { ...item, detail_status: "skipped_no_url" };
  const page = await context.newPage();
  try {
    await page.goto(item.url, { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
    await settle(page, args.waitMs);
    await page.evaluate(() => window.scrollBy(0, Math.max(900, window.innerHeight * 0.9))).catch(() => {});
    await page.waitForTimeout(args.waitMs);
    const detail = await page.evaluate((expandClicks) => {
      const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
      const absolute = (href) => {
        try { return new URL(href, location.href).href; } catch { return ""; }
      };
      const articleToObj = (node, index) => {
        const links = Array.from(node.querySelectorAll("a[href]")).map((a) => ({ text: clean(a.innerText || a.textContent || ""), href: absolute(a.getAttribute("href") || "") }));
        const userNameText = clean(Array.from(node.querySelectorAll('[data-testid="User-Name"]')).map((el) => el.innerText || el.textContent || "").join(" "));
        const text = clean(Array.from(node.querySelectorAll('[data-testid="tweetText"]')).map((el) => el.innerText || el.textContent || "").join("\n")) || clean(node.innerText || node.textContent || "");
        const handle = (userNameText.match(/@([A-Za-z0-9_]{1,32})/) || [])[1] || "";
        const statusUrl = links.map((l) => l.href).find((href) => /\/status\/\d+/.test(href)) || "";
        return {
          index,
          url: statusUrl,
          author_name: userNameText,
          author_handle: handle,
          author_url: handle ? `https://x.com/${handle}` : "",
          text,
          links,
          quality_score: Math.min(100, (text.length >= 120 ? 30 : 0) + (links.length ? 20 : 0) + (handle ? 10 : 0) + Math.min(40, Math.floor(text.length / 40))),
        };
      };
      const articles = Array.from(document.querySelectorAll('article[data-testid="tweet"], article')).map(articleToObj);
      const main = articles[0] || null;
      const replies = articles.slice(1)
        .filter((reply) => reply.text.length >= 40)
        .sort((a, b) => b.quality_score - a.quality_score)
        .slice(0, 12);
      return {
        actual_url: location.href,
        title: document.title,
        main,
        replies,
        page_text_length: clean(document.body?.innerText || "").length,
      };
    });
    return { ...item, detail_status: "fetched", detail };
  } catch (error) {
    return { ...item, detail_status: "failed", detail_error: String(error?.message || error) };
  } finally {
    await page.close().catch(() => {});
  }
}

async function collectX(args) {
  await fs.mkdir(args.profileDir, { recursive: true });
  const context = await chromium.launchPersistentContext(args.profileDir, persistentContextOptions(args));
  await hardenContext(context);
  try {
    const page = context.pages().find((p) => p.url().includes("x.com")) || await context.newPage();
    const profile = await discoverXProfile(page);
    console.error(`[getinfo] x profile: ${profile?.url || profile?.handle || "unknown"}`);
    const inputBlock = await loadDetailInputBlock(args);
    let following = { accounts: [], diagnostics: { source: "skipped_for_detail_input" } };
    let homeFeed = { items: [], diagnostics: { source: "skipped_for_detail_input" } };
    let bookmarks = { items: [], diagnostics: { source: "skipped_for_detail_input" } };
    if (!inputBlock) {
      following = await collectXFollowing(page, profile, args);
      console.error(`[getinfo] x following accounts: ${following?.accounts?.length || 0}`);
      homeFeed = await collectXHomeFeed(page, args);
      console.error(`[getinfo] x home items: ${homeFeed?.items?.length || 0}`);
      bookmarks = await collectXBookmarks(page, args);
      console.error(`[getinfo] x bookmark items: ${bookmarks?.items?.length || 0}`);
    } else {
      console.error(`[getinfo] x detail input items: ${inputBlock?.items?.length || 0}`);
    }
    const detailSourceBlock = inputBlock || (args.detailSource === "home_feed" ? homeFeed : bookmarks);
    const detailItems = [];
    const detailSlice = (detailSourceBlock?.items || []).slice(args.detailOffset, args.detailOffset + args.detailLimit);
    for (let idx = 0; idx < detailSlice.length; idx += 1) {
      const item = detailSlice[idx];
      console.error(`[getinfo] x ${inputBlock ? 'detail_input' : (args.detailSource === 'home_feed' ? 'home_feed' : 'bookmarks')} detail ${args.detailOffset + idx + 1}/${args.detailOffset + detailSlice.length}: ${(item.author_handle || item.author_name || item.url || "").slice(0, 80)}`);
      detailItems.push(await withTimeout(
        collectXDetail(context, item, args),
        args.detailTimeoutMs,
        { ...item, detail_status: "failed_timeout", detail_error: `detail_timeout_${args.detailTimeoutMs}ms` },
      ));
      await sleep(350);
    }
    const detailTarget = args.detailSource === "home_feed" ? "home_feed" : "bookmarks";
    return {
      platform: "x",
      capture_mode: args.headless ? "persistent_profile_headless" : "persistent_profile_headed",
      captured_at: new Date().toISOString(),
      profile,
      following,
      home_feed: detailTarget === "home_feed" ? { ...homeFeed, detail_items: detailItems } : homeFeed,
      bookmarks: detailTarget === "bookmarks" ? { ...bookmarks, detail_items: detailItems } : bookmarks,
    };
  } finally {
    await closeContextSafely(context);
  }
}

async function safeCollect(label, fn, fallback) {
  try {
    return await fn();
  } catch (error) {
    const message = String(error?.message || error);
    if (Array.isArray(fallback)) {
      fallback.collection_error = { label, message };
      return fallback;
    }
    return {
      ...fallback,
      collection_error: { label, message },
    };
  }
}

async function discoverZhihuProfile(page) {
  await page.goto("https://www.zhihu.com/", { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
  await settle(page);
  return await page.evaluate(() => {
    const absolute = (href) => {
      try { return new URL(href, location.href).href; } catch { return ""; }
    };
    const links = Array.from(document.querySelectorAll('a[href*="/people/"]'))
      .map((a) => ({ href: absolute(a.getAttribute("href") || ""), text: (a.innerText || a.textContent || "").trim() }))
      .filter((v) => /zhihu\.com\/people\//.test(v.href));
    const own = links.find((v) => /\/people\/[^/]+$/.test(new URL(v.href).pathname)) || links[0] || {};
    return { url: own.href || "", text: own.text || "" };
  });
}

async function extractZhihuItems(page, sourceKind, itemLimit) {
  return await page.evaluate(({ sourceKind, itemLimit }) => {
    const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
    const normalizeTitle = (value) => {
      const text = clean(value);
      if (!text) return "";
      const truncated =
        text.match(/^(.{6,160}?)(?:\s+[一二三四五六七八九十]+、|\s+\d+\.\s+|\s+引言\s+|\s+Summary\s+\d+\.)/)?.[1] ||
        text;
      return truncated.slice(0, 180).trim();
    };
    const chooseTitle = (node, fallbackText) => {
      const candidates = Array.from(node.querySelectorAll("h1,h2,h3,.ContentItem-title,.QuestionItem-title"))
        .map((el) => normalizeTitle(el.innerText || el.textContent || ""))
        .filter(Boolean);
      const deduped = [];
      for (const candidate of candidates) {
        if (!deduped.includes(candidate)) deduped.push(candidate);
      }
      return deduped[0] || normalizeTitle(fallbackText).slice(0, 120);
    };
    const absolute = (href) => {
      try { return new URL(href, location.href).href; } catch { return ""; }
    };
    const nodes = Array.from(new Set([
      ...document.querySelectorAll(".CollectionDetailPageItem"),
      ...document.querySelectorAll(".ContentItem"),
      ...document.querySelectorAll(".List-item"),
      ...document.querySelectorAll(".AnswerItem"),
      ...document.querySelectorAll("article"),
    ]));
    return nodes.map((node, index) => {
      const anchors = Array.from(node.querySelectorAll("a[href]"));
      const hrefs = anchors.map((a) => absolute(a.getAttribute("href") || ""))
        .filter((href) => href.includes("zhihu.com"));
      const url =
        hrefs.find((href) => href.includes("/answer/")) ||
        hrefs.find((href) => href.includes("zhuanlan.zhihu.com/p/") || href.includes("/p/")) ||
        hrefs.find((href) => href.includes("/question/")) ||
        "";
      const authorUrl = anchors.map((a) => absolute(a.getAttribute("href") || ""))
        .find((href) => href.includes("zhihu.com/people/") || href.includes("zhihu.com/org/")) || "";
      const text = clean(node.innerText || node.textContent || "");
      const title = chooseTitle(node, text);
      const author = clean(Array.from(node.querySelectorAll(".AuthorInfo-name, .UserLink, [class*=AuthorInfo] a")).map((el) => el.innerText || el.textContent || "").find(Boolean) || "");
      return {
        key: url || `${authorUrl}:${title}:${text.slice(0, 80)}`,
        platform: "zhihu",
        source_kind: sourceKind,
        url,
        title: title || text.slice(0, 120),
        author_name: author,
        author_url: authorUrl,
        excerpt: text.slice(0, 2000),
        body_text: text,
        privacy_level: "private_personalized",
        links: anchors.map((a) => ({ text: clean(a.innerText || a.textContent || ""), href: absolute(a.getAttribute("href") || "") })),
        item_index: index,
      };
    }).filter((item) => item.url || item.title || item.author_url).slice(0, itemLimit);
  }, { sourceKind, itemLimit });
}

async function collectZhihuFollowingAccounts(page, profile, args) {
  const urls = [];
  if (profile?.url) urls.push(profile.url.replace(/\/$/, "") + "/following");
  urls.push("https://www.zhihu.com/follow");
  const results = [];
  for (const url of urls) {
    await page.goto(url, { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
    await settle(page, args.waitMs);
    const accounts = await scrollUntilStable(
      page,
      () => page.evaluate(() => {
        const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
        const absolute = (href) => {
          try { return new URL(href, location.href).href; } catch { return ""; }
        };
        const accounts = new Map();
        for (const a of Array.from(document.querySelectorAll('a[href*="/people/"], a[href*="/org/"]'))) {
          const href = absolute(a.getAttribute("href") || "").replace(/\/(answers|posts|following|followers).*$/, "");
          const text = clean(a.innerText || a.textContent || "");
          if (!href || !/zhihu\.com\/(people|org)\//.test(href)) continue;
          const prev = accounts.get(href) || { platform: "zhihu", url: href, name: "", display_text: "", source_mode: "zhihu_following_or_follow_feed", privacy_level: "private_personalized" };
          if (text && text.length > (prev.name || "").length) prev.name = text;
          prev.display_text = clean(`${prev.display_text} ${text}`.slice(0, 1000));
          accounts.set(href, prev);
        }
        return Array.from(accounts.values()).map((item) => ({ ...item, key: item.url }));
      }),
      args,
    );
    results.push({ url, diagnostics: await pageDiagnostics(page), accounts });
  }
  return results;
}

async function collectZhihuCollection(page, args) {
  let lastError = null;
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      await page.goto(args.collectionUrl, { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
      await settle(page, args.waitMs);
      const items = await scrollUntilStable(
        page,
        async () => {
          await expandZhihuOriginal(page, { includeComments: false, rounds: 3, waitMs: args.waitMs });
          return await extractZhihuItems(page, "collection", args.maxItems);
        },
        args,
      );
      return { url: args.collectionUrl, diagnostics: await pageDiagnostics(page), items };
    } catch (error) {
      lastError = error;
      if (!/Execution context was destroyed/i.test(String(error?.message || error)) || attempt === 2) {
        throw error;
      }
      await page.waitForTimeout(args.waitMs);
    }
  }
  throw lastError || new Error("zhihu collection capture failed");
}

async function collectZhihuHomeFeed(page, args) {
  let lastError = null;
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      await page.goto("https://www.zhihu.com/", { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
      await settle(page, args.waitMs);
      const items = await scrollUntilStable(
        page,
        async () => {
          await expandZhihuOriginal(page, { includeComments: false, rounds: 2, waitMs: args.waitMs });
          return await extractZhihuItems(page, "home_recommendation", Math.min(args.maxItems, 80));
        },
        { ...args, maxItems: Math.min(args.maxItems, 80), maxScrolls: Math.min(args.maxScrolls, 20), stableRounds: Math.min(args.stableRounds, 5) },
      );
      return { url: "https://www.zhihu.com/", diagnostics: await pageDiagnostics(page), items };
    } catch (error) {
      lastError = error;
      if (!/Execution context was destroyed/i.test(String(error?.message || error)) || attempt === 2) {
        throw error;
      }
      await page.waitForTimeout(args.waitMs);
    }
  }
  throw lastError || new Error("zhihu home feed capture failed");
}

async function collectZhihuDetail(context, item, args) {
  if (!item.url) return { ...item, detail_status: "skipped_no_url" };
  const page = await context.newPage();
  try {
    await page.goto(item.url, { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => {});
    await settle(page, args.waitMs);
    const expandClicks = await expandZhihuOriginal(page, { includeComments: args.includeComments, rounds: args.includeComments ? 8 : 6, waitMs: args.waitMs });
    await page.evaluate(() => window.scrollBy(0, Math.max(900, window.innerHeight * 0.9))).catch(() => {});
    await page.waitForTimeout(args.waitMs);
    if (args.includeComments) {
      await expandZhihuOriginal(page, { includeComments: true, rounds: 4, waitMs: args.waitMs });
    }
    const requestedAnswerId = (() => {
      const match = String(item.url || "").match(/\/answer\/(\d+)/);
      return match ? match[1] : "";
    })();
    const detail = await page.evaluate(({ expandClicks, targetAnswerId }) => {
      const clean = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
      const normalizeTitle = (value) => {
        const text = clean(value);
        if (!text) return "";
        const truncated =
          text.match(/^(.{6,160}?)(?:\s+[一二三四五六七八九十]+、|\s+\d+\.\s+|\s+引言\s+|\s+Summary\s+\d+\.)/)?.[1] ||
          text;
        return truncated.slice(0, 180).trim();
      };
      const stripHtml = (html) => {
        const doc = new DOMParser().parseFromString(String(html || ""), "text/html");
        return clean(doc.body?.innerText || doc.documentElement?.textContent || "");
      };
      const decodeJsonString = (raw) => {
        try {
          return JSON.parse(`"${raw}"`);
        } catch {
          return raw.replace(/\\"/g, '"').replace(/\\u003C/g, "<").replace(/\\u003E/g, ">").replace(/\\u002F/g, "/");
        }
      };
      const absolute = (href) => {
        try { return new URL(href, location.href).href; } catch { return ""; }
      };
      const extractAuthorProfile = () => {
        const authorSelectors = [
          ".AuthorInfo",
          ".Post-Author",
          ".ContentItem-meta",
          ".UserLink",
        ];
        const container = authorSelectors
          .map((selector) => document.querySelector(selector))
          .find(Boolean);
        const anchor = Array.from(
          (container || document).querySelectorAll('a[href*="/people/"], a[href*="/org/"]'),
        )[0];
        const profileText = clean(container?.innerText || container?.textContent || "");
        const lines = profileText.split(/\n+/).map(clean).filter(Boolean);
        const authorUrl = absolute(anchor?.getAttribute("href") || anchor?.href || "");
        const authorName = clean(
          anchor?.innerText ||
          anchor?.textContent ||
          document.querySelector(".AuthorInfo-name, .UserLink-link, .AuthorInfo-content .UserLink")?.innerText ||
          "",
        );
        const fallbackName = authorUrl ? authorUrl.split("/").filter(Boolean).pop() || "" : "";
        const headline = lines.find((line) => line && line !== authorName && !line.includes("赞同") && !line.includes("评论") && !line.endsWith("关注")) || "";
        const badge = lines.find((line) => /认证|博士|研究员|工程师|教授|学生|开发者|实验室|CTO|CEO/i.test(line)) || "";
        const bio = lines.slice(0, 6).join(" | ");
        return {
          author_name: authorName || fallbackName,
          author_url: authorUrl,
          author_headline: headline,
          author_badge: badge,
          author_bio: bio,
          author_profile_text: profileText,
        };
      };
      const parseCount = (text, patterns) => {
        for (const pattern of patterns) {
          const match = text.match(pattern);
          if (match) return Number(match[1] || 0);
        }
        return 0;
      };
      const stateContentCandidates = () => {
        const scripts = Array.from(document.querySelectorAll("script")).map((script) => script.textContent || "");
        const path = location.pathname;
        const ids = path.split("/").filter(Boolean).filter((part) => /^\d{6,}$/.test(part));
        const candidates = [];
        for (const script of scripts) {
          if (!script.includes('"content"') && !script.includes("\\\"content\\\"")) continue;
          const windows = [];
          for (const id of ids) {
            const pos = script.indexOf(id);
            if (pos >= 0) windows.push(script.slice(Math.max(0, pos - 50000), Math.min(script.length, pos + 50000)));
          }
          if (!windows.length) windows.push(script);
          for (const segment of windows) {
            const re = /"content":"((?:\\\\.|[^"\\\\])*)"/g;
            let match;
            while ((match = re.exec(segment))) {
              const text = stripHtml(decodeJsonString(match[1]));
              if (text.length >= 40) candidates.push(text);
            }
          }
        }
        return Array.from(new Set(candidates)).sort((a, b) => b.length - a.length);
      };
      const answerAnchor = targetAnswerId
        ? document.querySelector(`a[href*="/answer/${targetAnswerId}"]`)
        : null;
      const answerRoot =
        answerAnchor?.closest(".ContentItem.AnswerItem, .AnswerItem, .QuestionAnswer-content, .Card.AnswerCard") ||
        null;
      const article =
        answerRoot?.querySelector(".RichContent-inner, .RichText, .Post-RichTextContainer") ||
        document.querySelector(".Post-RichTextContainer") ||
        document.querySelector(".RichContent-inner") ||
        document.querySelector(".RichText") ||
        answerRoot ||
        document.querySelector(".AnswerItem") ||
        document.querySelector("article") ||
        document.querySelector("main") ||
        document.body;
      const toMarkdown = (root) => {
        const blockTags = new Set(["P", "DIV", "SECTION", "ARTICLE", "UL", "OL", "LI", "PRE", "BLOCKQUOTE", "H1", "H2", "H3", "H4", "TABLE", "IMG"]);
        const renderInline = (node) => {
          if (!node) return "";
          if (node.nodeType === Node.TEXT_NODE) return node.textContent || "";
          if (node.nodeType !== Node.ELEMENT_NODE) return "";
          const tag = node.tagName;
          if (tag === "BR") return "\n";
          if (tag === "A") {
            const text = clean(node.innerText || node.textContent || node.href || "");
            return text && node.href ? `[${text}](${node.href})` : text;
          }
          if (tag === "CODE" && clean(node.innerText || node.textContent || "").length <= 120) {
            return `\`${clean(node.innerText || node.textContent || "")}\``;
          }
          return Array.from(node.childNodes).map(renderInline).join("");
        };
        const renderBlock = (node, depth = 0) => {
          if (!node || node.nodeType !== Node.ELEMENT_NODE) return "";
          const tag = node.tagName;
          if (["SCRIPT", "STYLE", "BUTTON", "SVG"].includes(tag)) return "";
          const text = clean(node.innerText || node.textContent || "");
          if (!text && tag !== "IMG") return "";
          if (/^(H1|H2|H3|H4)$/.test(tag)) {
            const level = Math.min(4, Number(tag.slice(1)) + 1);
            return `${"#".repeat(level)} ${text}`;
          }
          if (tag === "PRE") return `\`\`\`text\n${node.innerText || node.textContent || ""}\n\`\`\``;
          if (tag === "IMG") {
            const src = node.currentSrc || node.src || "";
            const alt = clean(node.alt || node.getAttribute("aria-label") || "");
            return src ? `![${alt}](${src})` : "";
          }
          if (tag === "LI") return `- ${renderInline(node).replace(/\n+/g, " ").trim()}`;
          if (tag === "BLOCKQUOTE") return `> ${text.replace(/\n+/g, "\n> ")}`;
          const childBlocks = Array.from(node.children || []).filter((child) => blockTags.has(child.tagName));
          if (childBlocks.length && depth < 3) {
            return childBlocks.map((child) => renderBlock(child, depth + 1)).filter(Boolean).join("\n\n");
          }
          if (["P", "DIV", "SECTION", "ARTICLE"].includes(tag)) return renderInline(node).trim();
          return "";
        };
        const blocks = Array.from(root?.children || []).map((child) => renderBlock(child)).filter(Boolean);
        const markdown = blocks.length ? blocks.join("\n\n") : clean(root?.innerText || root?.textContent || "");
        return markdown.replace(/\n{3,}/g, "\n\n").trim();
      };
      const comments = Array.from(document.querySelectorAll(".CommentItem, .NestComment, [class*=CommentItem], [class*=Comment]"))
        .map((node) => {
          const text = clean(node.innerText || node.textContent || "");
          const authorAnchor = Array.from(node.querySelectorAll('a[href*="/people/"], a[href*="/org/"]'))[0];
          const authorName = clean(authorAnchor?.innerText || authorAnchor?.textContent || "");
          const authorUrl = absolute(authorAnchor?.getAttribute("href") || authorAnchor?.href || "");
          const links = Array.from(node.querySelectorAll("a[href]")).map((a) => ({ text: clean(a.innerText || a.textContent || ""), href: a.href }));
          const metaText = clean(
            Array.from(node.querySelectorAll("time, .ContentItem-time, [class*=CommentItemV2-meta], [class*=CommentItem-meta], [class*=Meta]"))
              .map((el) => el.innerText || el.textContent || "")
              .join(" "),
          );
          const likeCount = parseCount(text, [/赞同\s*(\d+)/, /喜欢\s*(\d+)/, /回复\s*(\d+)/]);
          const replyCount = parseCount(text, [/展开其他\s*(\d+)\s*条回复/, /回复\s*(\d+)/]);
          return {
            text,
            author_name: authorName,
            author_url: authorUrl,
            links,
            meta_text: metaText,
            like_count: likeCount,
            reply_count: replyCount,
            quality_score: Math.min(100, 20 + Math.floor(text.length / 20) + (/http|论文|paper|github|代码|数据|实验|模型|benchmark|kernel|cuda|mlsys/i.test(text) ? 25 : 0) + (authorUrl ? 10 : 0)),
          };
        })
        .filter((comment) => {
          if (comment.text.length < 40) return false;
          if (!comment.author_name && !comment.author_url) return false;
          if (comment.text.length > 1800) return false;
          if (!comment.author_name && !comment.author_url.includes("/people/") && !comment.author_url.includes("/org/")) return false;
          return true;
        })
        .sort((a, b) => b.quality_score - a.quality_score)
        .slice(0, 15);
      const links = Array.from(article.querySelectorAll("a[href]")).map((a) => ({ text: clean(a.innerText || a.textContent || ""), href: a.href }));
      const images = Array.from(article.querySelectorAll("img[src]")).map((img) => ({ src: img.currentSrc || img.src, alt: clean(img.alt || ""), width: img.naturalWidth || img.width || 0, height: img.naturalHeight || img.height || 0 }));
      const domText = clean(article.innerText || article.textContent || "");
      const bodyMarkdown = toMarkdown(article);
      const stateCandidates = stateContentCandidates();
      const stateText = stateCandidates.find((text) => domText.slice(0, 80) && text.includes(domText.slice(0, Math.min(80, domText.length)))) || stateCandidates[0] || "";
      const bestText = stateText.length > domText.length ? stateText : domText;
      const authorProfile = extractAuthorProfile();
      const matchedAnswerHref = targetAnswerId
        ? (
            answerAnchor?.href ||
            Array.from((answerRoot || article).querySelectorAll('a[href*="/answer/"]'))
              .map((a) => a.href)
              .find((href) => href.includes(`/answer/${targetAnswerId}`)) ||
            ""
          )
        : "";
      const pageHeading = normalizeTitle(
        document.querySelector("h1.Post-Title, h1.QuestionHeader-title, h1")?.innerText ||
        document.querySelector("title")?.textContent ||
        "",
      );
      return {
        actual_url: location.href,
        title: pageHeading || normalizeTitle(document.title),
        page_heading: pageHeading,
        body_text: bestText,
        body_markdown: bodyMarkdown,
        author_name: authorProfile.author_name,
        author_url: authorProfile.author_url,
        author_headline: authorProfile.author_headline,
        author_badge: authorProfile.author_badge,
        author_bio: authorProfile.author_bio,
        author_profile: authorProfile,
        comments,
        links,
        images,
        expand_clicks: expandClicks,
        state_text_length: stateText.length,
        dom_text_length: domText.length,
        matched_answer_href: matchedAnswerHref,
        matched_answer_id: matchedAnswerHref ? ((matchedAnswerHref.match(/\/answer\/(\d+)/) || [])[1] || "") : "",
        extracted_from_answer_root: Boolean(answerRoot),
      };
    }, { expandClicks, targetAnswerId: requestedAnswerId });
    if ((item.body_text || "").length > (detail.body_text || "").length) {
      detail.body_text = item.body_text;
      detail.extraction_note = "collection_card_expanded_text_used_because_it_is_longer_than_detail_page";
    }
    const cleanText = (value) => String(value || "").replace(/\u200b/g, " ").replace(/\s+/g, " ").trim();
    const isZhihuProfileUrl = (value) => /zhihu\.com\/(people|org)\//.test(String(value || ""));
    const looksLikeAnswerId = (value) => /^\d{8,}$/.test(cleanText(value));
    const fallbackAuthorLink = (item.links || []).find((link) => isZhihuProfileUrl(link.href || ""));
    const fallbackAuthorName = !looksLikeAnswerId(item.author_name)
      ? cleanText(item.author_name)
      : cleanText(fallbackAuthorLink?.text || "");
    const fallbackAuthorUrl = isZhihuProfileUrl(item.author_url)
      ? cleanText(item.author_url)
      : cleanText(fallbackAuthorLink?.href || "");
    const detailAuthorName = cleanText(detail.author_name);
    const detailAuthorUrl = cleanText(detail.author_url);
    const detailAuthorValid = Boolean(
      detailAuthorName &&
      !looksLikeAnswerId(detailAuthorName) &&
      isZhihuProfileUrl(detailAuthorUrl),
    );
    if (!detailAuthorValid && (fallbackAuthorName || fallbackAuthorUrl)) {
      detail.author_name = fallbackAuthorName || detail.author_name || "";
      detail.author_url = fallbackAuthorUrl || detail.author_url || "";
      detail.author_profile = {
        ...(detail.author_profile || {}),
        author_name: detail.author_name,
        author_url: detail.author_url,
        recovered_from: "list_item_fallback",
      };
      if (!detail.author_headline) detail.author_headline = cleanText(item.author_headline || "");
      if (!detail.author_badge) detail.author_badge = cleanText(item.author_badge || "");
      if (!detail.author_bio) detail.author_bio = cleanText(item.author_bio || "");
    }
    const landedAnswerId = (() => {
      const match = String(detail.actual_url || "").match(/\/answer\/(\d+)/);
      return match ? match[1] : "";
    })();
    const matchedAnswerId = clean(detail.matched_answer_id || "");
    const recoveredViaAuthorMatch = Boolean(
      requestedAnswerId &&
      requestedAnswerId !== landedAnswerId &&
      requestedAnswerId !== matchedAnswerId &&
      clean(detail.author_url || detail.author_name) &&
      clean(detail.author_url || "") === clean(item.author_url || "") &&
      clean(detail.author_name || "") === clean(item.author_name || "") &&
      String(detail.body_text || "").length >= 250
    );
    const mismatchedAnswerRoute = Boolean(
      requestedAnswerId &&
      requestedAnswerId !== landedAnswerId &&
      requestedAnswerId !== matchedAnswerId &&
      !recoveredViaAuthorMatch
    );
    if (recoveredViaAuthorMatch) {
      detail.route_recovery = {
        strategy: "question_page_author_match",
        requested_url: item.url,
        actual_url: detail.actual_url,
        requested_answer_id: requestedAnswerId,
        author_name: detail.author_name || item.author_name || "",
        author_url: detail.author_url || item.author_url || "",
      };
    }
    if (mismatchedAnswerRoute) {
      detail.route_mismatch = {
        requested_url: item.url,
        actual_url: detail.actual_url,
        requested_answer_id: requestedAnswerId,
        landed_answer_id: landedAnswerId,
        matched_answer_id: matchedAnswerId,
      };
    }
    return {
      ...item,
      author_name: detail.author_name || item.author_name,
      author_url: detail.author_url || item.author_url,
      author_headline: detail.author_headline || item.author_headline,
      author_badge: detail.author_badge || item.author_badge,
      author_bio: detail.author_bio || item.author_bio,
      detail_status: mismatchedAnswerRoute
        ? "mismatched_answer_route"
        : recoveredViaAuthorMatch
          ? "fetched_question_route_author_recovered"
          : (detail.body_text ? "fetched" : "empty"),
      detail,
    };
  } catch (error) {
    return { ...item, detail_status: "failed", detail_error: String(error?.message || error) };
  } finally {
    await page.close().catch(() => {});
  }
}

async function collectZhihuDetailSlice(context, sourceBlock, args, label) {
  const detailItems = [];
  const items = sourceBlock?.items || [];
  const detailSlice = items.slice(args.detailOffset, args.detailOffset + args.detailLimit);
  for (let idx = 0; idx < detailSlice.length; idx += 1) {
    const item = detailSlice[idx];
    console.error(`[getinfo] zhihu ${label} detail ${args.detailOffset + idx + 1}/${args.detailOffset + detailSlice.length}: ${(item.title || item.url || "").slice(0, 80)}`);
    detailItems.push(await withTimeout(
      collectZhihuDetail(context, item, args),
      args.detailTimeoutMs,
      { ...item, detail_status: "failed_timeout", detail_error: `detail_timeout_${args.detailTimeoutMs}ms` },
    ));
    await sleep(500);
  }
  return detailItems;
}

async function loadDetailInputBlock(args) {
  if (!args.detailInput) return null;
  try {
    const raw = await fs.readFile(args.detailInput, "utf8");
    const parsed = JSON.parse(raw);
    const items = Array.isArray(parsed) ? parsed : (parsed.items || parsed.targets || []);
    return { url: args.detailInput, diagnostics: { source: "detail_input" }, items };
  } catch (error) {
    return {
      url: args.detailInput,
      diagnostics: { source: "detail_input", error: String(error?.message || error) },
      items: [],
    };
  }
}

async function collectZhihu(args) {
  await fs.mkdir(args.profileDir, { recursive: true });
  const context = await chromium.launchPersistentContext(args.profileDir, persistentContextOptions(args));
  await hardenContext(context);
  try {
    const page = context.pages()[0] || await context.newPage();
    const profile = await safeCollect("zhihu_profile", () => discoverZhihuProfile(page), {});
    console.error(`[getinfo] zhihu profile: ${profile?.url || "unknown"}`);
    const inputBlock = await loadDetailInputBlock(args);
    let following = [];
    let homeFeed = { items: [], diagnostics: { source: "skipped_for_detail_input" } };
    let collection = { items: [], diagnostics: { source: "skipped_for_detail_input" } };
    if (!inputBlock) {
      following = await safeCollect("zhihu_following", () => collectZhihuFollowingAccounts(page, profile, args), []);
      console.error(`[getinfo] zhihu following sets: ${following?.length || 0}`);
      homeFeed = await safeCollect("zhihu_home_feed", () => collectZhihuHomeFeed(page, args), { items: [], error: "not_collected" });
      console.error(`[getinfo] zhihu home items: ${homeFeed?.items?.length || 0}`);
      collection = await safeCollect("zhihu_collection", () => collectZhihuCollection(page, args), { items: [], error: "not_collected" });
      console.error(`[getinfo] zhihu collection items: ${collection?.items?.length || 0}`);
    } else {
      console.error(`[getinfo] zhihu detail input items: ${inputBlock?.items?.length || 0}`);
    }
    const detailSourceBlock = inputBlock || (args.detailSource === "home_feed" ? homeFeed : collection);
    const detailItems = await collectZhihuDetailSlice(
      context,
      detailSourceBlock,
      args,
      inputBlock ? "detail_input" : (args.detailSource === "home_feed" ? "home_feed" : "collection"),
    );
    const detailTarget = args.detailSource === "home_feed" ? "home_feed" : "collection";
    return {
      platform: "zhihu",
      capture_mode: args.headless ? "persistent_profile_headless" : "persistent_profile_headed",
      captured_at: new Date().toISOString(),
      profile,
      following,
      home_feed: detailTarget === "home_feed" ? { ...homeFeed, detail_items: detailItems } : homeFeed,
      collection: detailTarget === "collection" ? { ...collection, detail_items: detailItems } : collection,
    };
  } finally {
    await closeContextSafely(context);
  }
}

async function collectZhihuCdp(args) {
  const browser = await chromium.connectOverCDP(args.cdpUrl);
  const context = browser.contexts()[0] || await browser.newContext();
  const page = context.pages().find((p) => p.url().includes("zhihu.com")) || await context.newPage();
  const profile = await safeCollect("zhihu_profile", () => discoverZhihuProfile(page), {});
  console.error(`[getinfo] zhihu profile: ${profile?.url || "unknown"}`);
  const inputBlock = await loadDetailInputBlock(args);
  let following = [];
  let homeFeed = { items: [], diagnostics: { source: "skipped_for_detail_input" } };
  let collection = { items: [], diagnostics: { source: "skipped_for_detail_input" } };
  if (!inputBlock) {
    following = await safeCollect("zhihu_following", () => collectZhihuFollowingAccounts(page, profile, args), []);
    console.error(`[getinfo] zhihu following sets: ${following?.length || 0}`);
    homeFeed = await safeCollect("zhihu_home_feed", () => collectZhihuHomeFeed(page, args), { items: [], error: "not_collected" });
    console.error(`[getinfo] zhihu home items: ${homeFeed?.items?.length || 0}`);
    collection = await safeCollect("zhihu_collection", () => collectZhihuCollection(page, args), { items: [], error: "not_collected" });
    console.error(`[getinfo] zhihu collection items: ${collection?.items?.length || 0}`);
  } else {
    console.error(`[getinfo] zhihu detail input items: ${inputBlock?.items?.length || 0}`);
  }
  const detailSourceBlock = inputBlock || (args.detailSource === "home_feed" ? homeFeed : collection);
  const detailItems = await collectZhihuDetailSlice(
    context,
    detailSourceBlock,
    args,
    inputBlock ? "detail_input" : (args.detailSource === "home_feed" ? "home_feed" : "collection"),
  );
  const detailTarget = args.detailSource === "home_feed" ? "home_feed" : "collection";
  return {
    platform: "zhihu",
    capture_mode: "chrome_cdp_clone",
    captured_at: new Date().toISOString(),
    profile,
    following,
    home_feed: detailTarget === "home_feed" ? { ...homeFeed, detail_items: detailItems } : homeFeed,
    collection: detailTarget === "collection" ? { ...collection, detail_items: detailItems } : collection,
  };
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  await fs.mkdir(path.dirname(args.output), { recursive: true });
  const payload = args.platform === "x" ? await collectX(args) : args.platform === "zhihu-cdp" ? await collectZhihuCdp(args) : await collectZhihu(args);
  await fs.writeFile(args.output, JSON.stringify(payload, null, 2), "utf8");
  const summary = args.platform === "x"
    ? {
        platform: "x",
        following_accounts: payload.following?.accounts?.length || 0,
        bookmark_items: payload.bookmarks?.items?.length || 0,
        bookmark_details: payload.bookmarks?.detail_items?.length || 0,
        output: args.output,
      }
    : {
        platform: "zhihu",
        following_sets: payload.following?.length || 0,
        following_accounts: (payload.following || []).reduce((n, part) => n + (part.accounts?.length || 0), 0),
        home_feed_items: payload.home_feed?.items?.length || 0,
        collection_items: payload.collection?.items?.length || 0,
        collection_details: payload.collection?.detail_items?.length || payload.home_feed?.detail_items?.length || 0,
        output: args.output,
      };
  console.log(JSON.stringify(summary, null, 2));
  process.exit(0);
}

main().catch((error) => {
  console.error(JSON.stringify({ status: "failed", error: String(error?.stack || error) }, null, 2));
  process.exit(1);
});
