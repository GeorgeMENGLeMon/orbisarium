// Real built WebUI against the task-owned copy only; never run on a daily workspace.
const { chromium, expect } = require("@playwright/test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const base = new URL(process.argv[2]);
const output = process.argv[3];
assert.equal(base.origin, "http://127.0.0.1:5220", "Only the disposable acceptance copy is allowed");
assert(output);
const id = "norm_wb_e97319d8730a2e8019549014";
const endpoint = "/api/v1/workbench/events/" + id;
const hash = value => createHash("sha256").update(value).digest("hex");
function contrast(a,b) {
  const luminance = color => color.match(/\d+/g).slice(0,3).map(Number).map(v => {
    const x=v/255; return x<=.04045?x/12.92:((x+.055)/1.055)**2.4;
  }).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0);
  const x=luminance(a),y=luminance(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);
}

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({ channel: "chrome" });
  const errors = [], external = [], resources = [], created = [];
  let page;
  try {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 },
      colorScheme: "dark", reducedMotion: "reduce" });
    await context.route("**/*", route => {
      if (new URL(route.request().url()).origin === base.origin) return route.continue();
      external.push(route.request().url());
      return route.abort();
    });
    page = await context.newPage();
    page.on("pageerror", e => errors.push(e.message));
    page.on("response", response => {
      if (["script", "stylesheet"].includes(response.request().resourceType()))
        resources.push(response.body().then(body => ({url: response.url(), sha256: hash(body)})));
    });
    await page.goto(new URL("?event=" + id, base).href);
    const body = page.getByRole("article", { name: "Article body" });
    await expect(body).toHaveAttribute("data-reading-ready", "true");
    const stored = await page.evaluate(async endpoint => (await fetch(endpoint)).json(), endpoint);
    assert(stored.body.includes("October 27, 2026"));
    assert.equal(await body.locator(".prose p").filter({hasText: /^October 27, 2026$/}).count(), 0);
    await expect(body.locator(".document-meta time")).toHaveText("2026-10-27");
    await expect(body.locator(".prose img")).toHaveCount(0);
    await expect(body.getByRole("link", {name: "View image"}).first()).toHaveAttribute("rel", "noreferrer");
    await expect(body.getByRole("link", {name: "View image"}).first()).toHaveAttribute("target", "_blank");
    assert.deepEqual(external, [], "No image request may happen merely by opening the article");
    await page.screenshot({ path: path.join(output, "formal-390-dark-metadata.png") });

    // An existing date annotation takes precedence over display deduplication.
    const seeded = await page.evaluate(async ({endpoint, stored}) => {
      const session = await (await fetch("/api/v1/workbench/session")).json();
      const response = await fetch(endpoint + "/annotations", {method:"POST",
        headers: {"Content-Type":"application/json", "X-Workbench-Token":session.token},
        body: JSON.stringify({ versionId:stored.versionId, bodyHash:stored.bodyHash,
          blockId:"line:5", startOffset:0, endOffset:7, quoteText:"October", note:"Acceptance-only date note" })});
      if (!response.ok) throw Error("Date annotation rejected: " + response.status);
      return response.json();
    }, { endpoint, stored });
    created.push(seeded.id);
    await page.reload();
    await expect(body).toHaveAttribute("data-reading-ready", "true");
    await expect(body.locator('[data-annotation-block="line:5"]')).toHaveText("October 27, 2026");
    await expect(body.locator(".annotation-highlight")).not.toHaveCount(0);

    const paragraph = body.locator("[data-annotation-block]").filter({hasText:/^We introduce a sleep phase/});
    await paragraph.scrollIntoViewIfNeeded();
    const selection = await paragraph.evaluate(el => {
      const node = el.firstChild, range = document.createRange();
      range.setStart(node, 0); range.setEnd(node, 12);
      window.getSelection().removeAllRanges(); window.getSelection().addRange(range);
      el.dispatchEvent(new MouseEvent("mouseup", { bubbles:true }));
      return { block:el.dataset.annotationBlock, text:range.toString() };
    });
    await page.getByRole("button", {name:"Add note to selection"}).click();
    await page.getByRole("textbox", {name:"Note text"}).fill("Acceptance-only reading note");
    await page.getByRole("button", {name:"Save",exact:true}).click();
    await expect(page.getByRole("region", {name:"My notes"}).getByText("Acceptance-only reading note")).toBeVisible();
    const notes = await page.evaluate(async endpoint => (await fetch(endpoint+"/annotations")).json(), endpoint);
    const note = notes.active.find(n=>n.note==="Acceptance-only reading note");
    assert(note); created.push(note.id);
    assert.equal(note.blockId, selection.block);
    assert.equal(note.quoteText, selection.text);
    assert.equal(note.bodyHash, stored.bodyHash);
    assert.equal(note.versionId, stored.versionId);
    await page.reload();
    await expect(body).toHaveAttribute("data-reading-ready", "true");
    await expect(body.locator(".annotation-highlight")).toHaveCount(2);
    const highlightLayers = await body.locator(".annotation-surface").evaluate(el => ({
      prose: getComputedStyle(el.querySelector(".prose")).zIndex,
      highlight: getComputedStyle(el.querySelector(".annotation-highlight-layer")).zIndex,
      blend: getComputedStyle(el.querySelector(".annotation-highlight")).mixBlendMode,
    }));
    assert(Number(highlightLayers.prose) > Number(highlightLayers.highlight), "Highlight must paint beneath readable text");
    assert.equal(highlightLayers.blend, "normal");
    const highlightContrast = {};
    for (const colorScheme of ["dark","light"]) {
      await page.emulateMedia({colorScheme});
      const colors = await body.evaluate(el => ({
        text:getComputedStyle(el.querySelector(".prose")).color,
        highlight:getComputedStyle(el.querySelector(".annotation-highlight")).backgroundColor,
      }));
      highlightContrast[colorScheme]=contrast(colors.text,colors.highlight);
      assert(highlightContrast[colorScheme]>=4.5, JSON.stringify(colors));
    }
    await page.emulateMedia({colorScheme:"dark"});
    await body.locator('[data-annotation-block="'+selection.block+'"]').scrollIntoViewIfNeeded();
    await page.screenshot({path:path.join(output,"formal-390-dark-annotations.png")});
    // Layout/zoom equivalent reflow: retain the quote and recompute highlight geometry.
    await page.setViewportSize({width:700,height:844});
    await expect(body.locator(".annotation-highlight")).toHaveCount(2);
    const same = await page.evaluate(async endpoint => (await fetch(endpoint)).json(),endpoint);
    assert.equal(same.versionId,stored.versionId);assert.equal(same.bodyHash,stored.bodyHash);
    assert.equal(hash(same.body),hash(stored.body));
    assert.deepEqual(errors,[]); assert.deepEqual(external,[]);
    fs.writeFileSync(path.join(output,"validation.json"),JSON.stringify({
      surface:"actual built webui (not prototype)",url:page.url(),sourceVersion:stored.versionId,
      bodyHash:stored.bodyHash,sourceBytesUnchanged:true,metadataOmittedOnlyWithoutAnnotation:true,
      existingAnnotationRestored:true,newAnnotationSurvivedReload:true,selection,
      highlightLayers,
      highlightContrast,
      images:"explicit no-referrer outbound links only; remote image loads not executed",
      resources:await Promise.all(resources),errors,external
    },null,2));
  } finally {
    if(page && created.length) await page.evaluate(async ids=>{
      const {token}=await(await fetch("/api/v1/workbench/session")).json();
      for(const id of ids) {
        const response=await fetch("/api/v1/workbench/annotations/"+encodeURIComponent(id),
          {method:"DELETE",headers:{"X-Workbench-Token":token}});
        if(!response.ok)throw Error("Acceptance annotation cleanup failed: "+response.status);
      }
    },created).finally(()=>browser.close());
    else await browser.close();
  }
  console.log("Formal Reader metadata + persisted annotation compatibility passed; task-owned notes removed.");
}
main().catch(e=>{console.error(e);process.exitCode=1;});
