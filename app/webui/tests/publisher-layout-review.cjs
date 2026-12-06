// QA against an isolated prepared preview. Outbound destinations are intercepted, not fetched.
const { chromium, expect } = require("@playwright/test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

async function previewPage(browser, origin, viewport, colorScheme) {
  const page = await browser.newPage({viewport, colorScheme});
  const external = [];
  let deliberate;
  await page.context().route(/^https?:/, async route => {
    const request = route.request();
    if (new URL(request.url()).origin === origin) return route.continue();
    external.push({url:request.url(), referer:await request.headerValue("referer")});
    if (request.url() === deliberate && request.isNavigationRequest()) {
      return route.fulfill({contentType:"text/html",body:"<title>External destination fixture</title>"});
    }
    return route.abort();
  });
  async function openLink(link, url, activate) {
    assert.deepEqual(external, []);
    await expect(link).toHaveAttribute("href",url);
    const original = page.url();
    deliberate = url;
    const [popup] = await Promise.all([page.waitForEvent("popup"), activate(link)]);
    await expect(popup).toHaveTitle("External destination fixture");
    assert.equal(popup.url(),url);
    assert.deepEqual(await popup.evaluate(()=>[window.opener,document.referrer]),[null,""]);
    assert.deepEqual(external.splice(0),[{url,referer:null}]);
    assert.equal(page.url(),original,"The saved edition must remain open");
    await popup.close();
    deliberate = undefined;
  }
  return {page,external,openLink};
}

(async () => {
  const origin = process.env.PUBLISHER_REVIEW_ORIGIN || "http://127.0.0.1:5253";
  assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/,"Use a local preview");
  assert.notEqual(origin,"http://127.0.0.1:5254","Never test against the active Reader");
  const edition = await (await fetch(origin + "/api/v1/workbench/reading-stream")).json();
  const item = edition.items.find(i => i.publisher === "OpenAI Developers" && i.publisherPresentation?.snapshotUrl);
  assert.ok(item, "Prepare the publisher layout in the isolated preview first");
  assert.equal(item.publisherPresentation.snapshotUrl,
    "/api/v1/workbench/reading-stream/publisher-layout/" + encodeURIComponent(item.versionId));
  const missing = await fetch(origin + item.publisherPresentation.snapshotUrl.replace(/[0-9a-f]{32}$/, "0".repeat(32)));
  assert.equal(missing.status,404,"Do not substitute a different edition");
  const start = origin + "/?" + new URLSearchParams({item:item.id,version:item.versionId,layout:"publisher"});
  const output = process.argv.slice(2).find(arg => !arg.startsWith("--"));
  if (output) fs.mkdirSync(output,{recursive:true});
  const browser = await chromium.launch({channel:"chrome"});
  try {
    for (const [width,theme] of [[1740,"dark"],[1280,"light"],[680,"dark"],[390,"light"],[320,"dark"]]) {
      const {page,external,openLink} = await previewPage(browser,origin,{width,height:900},theme);
      const errors = [];
      page.on("pageerror",err => errors.push(err.message));
      const snapshot = page.waitForResponse(response=>response.url()===origin+item.publisherPresentation.snapshotUrl+"?theme="+theme);
      await page.goto(start);
      const headers = (await snapshot).headers();
      assert.equal(headers["x-dns-prefetch-control"],"off");
      assert.equal(headers["referrer-policy"],"no-referrer");
      assert.match(headers["content-security-policy"],/^default-src 'none'; .*; sandbox allow-popups allow-popups-to-escape-sandbox$/);
      const iframe = page.locator("iframe.rs-publisher-frame");
      await expect(iframe).toHaveAttribute("sandbox","allow-popups allow-popups-to-escape-sandbox");
      assert.equal(await iframe.evaluate(el=>el.contentDocument),null,"The publisher frame must have an opaque origin");
      const frame = page.frameLocator("iframe.rs-publisher-frame");
      const heading = frame.getByRole("heading",{level:1,name:item.title,exact:true});
      await expect(heading).toBeVisible();
      await expect(frame.locator("script,iframe,form,button,link,[ping],[download],[onclick],[http-equiv]")).toHaveCount(0);
      await expect(frame.getByText("Copy Page",{exact:true})).toHaveCount(0);
      const hero = frame.locator("main picture img");
      await expect.poll(()=>hero.evaluate(el=>el.naturalWidth)).toBe(2048);
      assert.equal(await hero.evaluate(el=>el.naturalHeight),768);
      assert.equal(await heading.evaluate(el=>el.ownerDocument.documentElement.dataset.theme),theme);
      assert.ok(await heading.evaluate(el=>el.ownerDocument.documentElement.scrollWidth <= el.ownerDocument.documentElement.clientWidth+1));
      const article = frame.locator("main article");
      await expect(article.locator("figure")).toHaveCount(2);
      if (output) await page.screenshot({path:path.join(output,`publisher-${width}-${theme}.png`)});
      const compactToc = frame.locator(".publisher-toc > summary");
      if (await compactToc.isVisible()) {
        await compactToc.focus();
        await page.keyboard.press("Space");
        await expect(frame.locator(".publisher-toc")).toHaveAttribute("open","");
      }
      const toc = frame.getByRole("navigation",{name:"On this page"});
      const first = toc.getByRole("link",{name:"Incorporating Codex",exact:true});
      await expect(toc.getByRole("link")).toHaveCount(5);
      await expect(first).toBeVisible();
      if (output && width===390) await page.screenshot({path:path.join(output,"publisher-390-toc.png")});
      const target = frame.locator("#incorporating-codex");
      if (width===390) await first.click();
      else await first.press("Enter");
      await expect(target).toBeInViewport();
      await expect(target).toBeFocused();
      await expect.poll(()=>target.evaluate(el=>el.getBoundingClientRect().top >=
        el.ownerDocument.querySelector("#header").getBoundingClientRect().bottom)).toBe(true);
      assert.equal(await target.evaluate(el=>el.ownerDocument.location.hash),"#incorporating-codex");
      assert.equal(await target.evaluate(el=>el.ownerDocument.location.search),"?theme="+theme);
      assert.equal(page.url(),start);
      if (width===1740) await openLink(article.getByRole("link",{name:"Codex skill",exact:true}),
        "https://developers.openai.com/codex/build-skills",link=>link.press("Enter"));
      if (width===390) {
        const menu = frame.locator("header#header details > summary");
        await menu.focus();
        await page.keyboard.press("Enter");
        await page.keyboard.press("Tab");
        const home = frame.getByRole("navigation",{name:"Publisher"}).getByRole("link",{name:"Home",exact:true});
        await expect(home).toBeFocused();
        if (output) await page.screenshot({path:path.join(output,"publisher-390-menu.png")});
        await menu.press("Space");
        await expect(home).toBeHidden();
        await openLink(article.getByRole("link",{name:/Watch on YouTube/}),
          "https://www.youtube.com/watch?v=RQfg-zo4R-g",link=>link.click());
      }
      await page.getByRole("button",{name:"专注阅读"}).click();
      await expect(page.locator(".rs-paper h1")).toHaveText(item.title);
      await expect.poll(()=>page.locator(".rs-source-cover").evaluate(el=>el.naturalWidth)).toBe(2048);
      assert.equal(new URL(page.url()).searchParams.get("version"),item.versionId);
      assert.deepEqual(external,[]);assert.deepEqual(errors,[]);
      await page.close();
      console.log(width,theme,"edition, images, keyboard TOC, layout switch and offline boundary OK");
    }
    if (process.argv.includes("--azure")) {
      const articles = edition.items.filter(i => i.publisher === "Microsoft Azure Blog");
      assert.equal(articles.length,2);
      for (const article of articles) for (const width of [1280,390,320]) {
        assert.ok(article.publisherPresentation?.snapshotUrl,"Prepare both reviewed Azure editions");
        const {page,external,openLink} = await previewPage(browser,origin,{width,height:900},"light");
        await page.goto(origin+"/?"+new URLSearchParams({item:article.id,version:article.versionId,layout:"publisher"}));
        const frame = page.frameLocator("iframe.rs-publisher-frame");
        const heading = frame.locator("h1");
        await expect(heading).toHaveText(article.title);
        await expect(heading).toBeVisible();
        await expect(frame.locator(".card-block__byline")).toContainText("By");
        await expect(frame.locator(".entry-content p").first()).toBeVisible();
        assert.ok(await heading.evaluate(h=>{
          const doc=h.ownerDocument;
          return doc.querySelector(".entry-content p").getBoundingClientRect().top <
            doc.querySelector("aside .taxonomy-list").getBoundingClientRect().top;
        }),"Collapsed taxonomy must not precede the article");
        const imgs = frame.locator("main img");
        await expect(imgs).toHaveCount(4);
        await expect.poll(()=>imgs.evaluateAll(els=>els.every(el=>el.complete && el.naturalWidth>0))).toBe(true);
        const fits = () => heading.evaluate(h=>h.ownerDocument.documentElement.scrollWidth <= h.ownerDocument.documentElement.clientWidth+1);
        assert.ok(await fits(),article.title+" overflows at "+width);
        if (output && width !== 320) await page.screenshot({path:path.join(output,`azure-${article.id}-${width}.png`)});
        if (article.title.includes("Cobalt")) {
          const details = frame.locator(".entry-content details").first();
          const summary = details.locator("summary");
          const open = await details.evaluate(d=>d.open);
          if (open) await summary.press("Space");
          await expect(details).not.toHaveAttribute("open","");
          await summary.press("Enter");
          await expect(details).toHaveAttribute("open","");
          await expect(frame.locator(".entry-content table")).toHaveCount(2);
          assert.ok(await fits(),"Open specs overflow the Reader");
        }
        if (width===390) {
          const [label,url] = article.title.includes("Cobalt") ?
            ["Explore Cobalt 200 VM sizes and deployment guidance","https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/cobalt-overview"] :
            ["Read blogs from Microsoft Ignite","https://azure.microsoft.com/en-us/blog/tag/microsoft-ignite/"];
          await openLink(frame.getByRole("link",{name:label,exact:true}),url,link=>link.click());
        }
        await page.getByRole("button",{name:"专注阅读"}).click();
        await expect(page.locator(".rs-paper h1")).toHaveText(article.title);
        assert.equal(new URL(page.url()).searchParams.get("version"),article.versionId);
        assert.deepEqual(external,[]);
        await page.close();
        console.log(width,article.title,"original images, body, same-version switch and offline boundary OK");
      }
    }
  } finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
