// Usage: PYTHON=... node tests/stream-highlights.browser.cjs /path/to/public/originals [screenshot-dir]
// Only HTML/XML from the named offline public edition is used. Never accept a running Reader URL.
const { chromium, expect } = require("@playwright/test");
const assert = require("node:assert/strict");
const { spawn, execFileSync } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const fs = require("node:fs"), os = require("node:os"), path = require("node:path");
const repo = path.resolve(__dirname, "../..");
const api = "/api/v1/workbench/reading-stream";

async function competingEditors(page, origin) {
  const other = await page.context().newPage();
  const endpoint = origin + api + "/highlights";
  const btn = (p, name) => p.getByRole("button",{name,exact:true});
  const input = p => p.getByLabel("段落批注");
  try {
    await other.goto(origin);
    await other.locator(".rs-passage-book summary").click();
    await btn(page,"编辑批注").click();
    await input(page).fill("my unsaved draft");
    await btn(other,"编辑批注").click();
    await input(other).fill("saved in another tab");
    await btn(other,"保存批注").click();
    await expect(other.locator(".rs-passage-book li")).toContainText("saved in another tab");

    const conflict = () => page.waitForResponse(r => r.url() === endpoint && r.status() === 409);
    await Promise.all([conflict(),btn(page,"移除高亮").click()]);
    await expect(page.locator(".rs-passage-popup").getByRole("status")).toContainText("本次操作未执行");
    await expect(input(page)).toHaveValue("my unsaved draft");
    await btn(page,"对照最新批注").click();
    await expect(page.locator(".rs-passage-comparison")).toContainText("saved in another tab");

    // Let the real API commit. Hold only the response while the same annotation is reopened.
    let release, held;
    const pause = new Promise(resolve => {release=resolve;});
    const responseHeld = new Promise(resolve => {held=resolve;});
    await page.route(endpoint, async route => {
      const response = await route.fetch();
      held(response.status()); await pause; await route.fulfill({response});
    }, {times:1});
    try {
      await btn(page,"保存我的草稿").click();
      assert.equal(await responseHeld,200);
      await expect(input(page)).toBeDisabled();
      await btn(page,"关闭高亮工具").click();
      await btn(page,"编辑批注").click();
      await expect(input(page)).toBeEnabled();
      await input(page).fill("draft in reopened popup");
    } finally { release(); }
    await expect(page.locator(".rs-passage-book li")).toContainText("my unsaved draft");
    await expect(input(page)).toHaveValue("draft in reopened popup");
    await Promise.all([conflict(),btn(page,"保存批注").click()]);
    await expect(input(page)).toHaveValue("draft in reopened popup");
    await btn(page,"对照最新批注").click();
    await expect(page.locator(".rs-passage-comparison")).toContainText("my unsaved draft");
    await btn(page,"保存我的草稿").click();
    await expect(page.locator(".rs-passage-book li")).toContainText("draft in reopened popup");
    await expect(input(page)).toHaveCount(0);
  } finally { await other.close(); }
}

async function journey(origin, browser) {
  const context = await browser.newContext({viewport:{width:1280,height:820}, serviceWorkers:"block"});
  const page = await context.newPage();
  const outside = [], errors = [], dialogs = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("dialog", dialog => { dialogs.push(dialog.message()); return dialog.dismiss(); });
  await page.context().route(/^https?:/, route => {
    if (new URL(route.request().url()).origin === origin) return route.continue();
    outside.push(route.request().url()); return route.abort();
  });
  const view = await (await fetch(origin + api)).json();
  assert.equal(view.assistedSearchAvailable, false);
  const [original, report] = view.items;
  const ready = () => page.waitForResponse(r => r.url() === origin + api + "/highlights" &&
    r.request().postDataJSON()?.op === "list" && r.ok());
  await Promise.all([ready(), page.goto(origin)]);
  const block = page.locator(".rs-body [data-annotation-block]").filter({hasText:"When an alert sounds"}).first();
  await block.scrollIntoViewIfNeeded();
  const pos = await block.evaluate(p => {
    const text = p.firstChild, start = text.textContent.indexOf("the night");
    if (start <= text.textContent.indexOf("the")) throw Error("Expected the second occurrence");
    const r = new Range(); r.setStart(text,start); r.setEnd(text,start+3);
    const b = r.getBoundingClientRect();
    return {x:b.x,y:b.y+b.height/2,width:b.width,start};
  });
  await page.mouse.move(pos.x + .4,pos.y); await page.mouse.down();
  await page.mouse.move(pos.x + pos.width - .4,pos.y,{steps:8}); await page.mouse.up();
  const button = name => page.getByRole("button",{name,exact:true});
  await button("高亮选区").click();
  const book = page.locator(".rs-passage-book"), row = book.locator("li");
  await expect(book).toContainText("我的高亮 · 1");
  const painted = () => page.evaluate(() => [...CSS.highlights.get("rs-saved-passage") || []]
    .map(r => [r.toString(),r.startOffset]));
  assert.deepEqual(await painted(), [["the",pos.start]]);
  async function clickSaved() {
    await block.scrollIntoViewIfNeeded();
    const point = await page.evaluate(() => {
      const rect = [...CSS.highlights.get("rs-saved-passage")][0].getBoundingClientRect();
      return {x:rect.x+rect.width/2,y:rect.y+rect.height/2};
    });
    await page.mouse.click(point.x,point.y);
    assert.ok(await page.evaluate(({x,y}) => !!document.elementFromPoint(x,y)?.closest("[data-annotation-block]"),point));
    assert.equal(await page.evaluate(() => getSelection().toString()), "");
    await expect(button("移除高亮")).toBeVisible();
    await expect(page.getByLabel("段落批注")).toHaveCount(0);
  }
  await clickSaved();
  await page.locator(".rs-passage-popup").getByRole("button", {name:"添加批注",exact:true}).click();
  await page.getByLabel("段落批注").fill("second occurrence");
  await button("保存批注").click();
  await page.getByTestId("stream-item-"+report.id).click();
  await Promise.all([ready(), button("查看发布版").click()]);
  await expect(book).toHaveCount(0);
  const editorial = page.locator(".rs-body [data-annotation-block]").first();
  await editorial.evaluate(p => {
    const text = document.createTreeWalker(p,NodeFilter.SHOW_TEXT).nextNode();
    const r = new Range(); r.setStart(text,0); r.setEnd(text,4);
    const s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
    p.dispatchEvent(new KeyboardEvent("keyup",{bubbles:true,key:"Shift"}));
  });
  await button("高亮选区").click();
  await expect(book).toContainText("我的高亮 · 1");
  assert.equal((await painted())[0][0],report.sections[0].body.slice(0,4));
  await Promise.all([ready(), page.getByTestId("stream-item-"+original.id).click()]);
  await Promise.all([ready(), page.reload()]);
  await book.locator("summary").click();
  await expect(row).toContainText("second occurrence");
  await button("定位").click();
  assert.deepEqual(await page.evaluate(() => {
    const r = getSelection().getRangeAt(0); return [r.toString(),r.startOffset];
  }), ["the",pos.start]);
  await expect(button("高亮选区")).toHaveCount(0);
  await button("编辑批注").click();
  await page.getByLabel("段落批注").fill("amended locally");
  await button("保存批注").click();
  await expect(row).toContainText("amended locally");
  await competingEditors(page,origin);
  await block.evaluate(p => { const copy = p.cloneNode(true); copy.dataset.ambiguityTest = ""; p.after(copy); });
  await expect(row).toContainText("当前正文未能精确定位");
  await expect(button("定位")).toHaveCount(0);
  assert.deepEqual(await painted(), []);
  await block.evaluate(p => {
    const r = new Range(); r.setStart(p.firstChild,0); r.setEnd(p.firstChild,4);
    const s = getSelection(); s.removeAllRanges(); s.addRange(r);
    p.dispatchEvent(new PointerEvent("pointerup",{bubbles:true}));
  });
  await expect(button("高亮选区")).toHaveCount(0);
  await block.evaluate(p => {
    const s = getSelection(), r = s.getRangeAt(0);
    r.setEnd(p.nextElementSibling.firstChild,3); s.removeAllRanges(); s.addRange(r);
    p.dispatchEvent(new PointerEvent("pointerup",{bubbles:true}));
  });
  await expect(button("高亮选区")).toHaveCount(0);
  await expect(page.locator(".rs-passage-status")).toHaveCount(0);
  await page.locator("[data-ambiguity-test]").evaluate(p => p.remove());
  await expect(button("定位")).toBeVisible();

  await clickSaved();
  const endpoint = origin + api + "/highlights";
  await page.route(endpoint, route => route.abort(), {times:1});
  await button("移除高亮").click();
  await expect(page.locator(".rs-passage-popup").getByRole("status")).toContainText("未能确认移除结果");
  assert.deepEqual(await painted(), [["the",pos.start]]);
  const [deleted] = await Promise.all([
    page.waitForResponse(r => r.url() === endpoint && r.request().postDataJSON()?.op === "delete"),
    button("移除高亮").click(),
  ]);
  assert.equal(deleted.status(),200);
  await expect(book).toHaveCount(0);
  await Promise.all([ready(), page.reload()]);
  await expect(book).toHaveCount(0);

  await page.setViewportSize({width:390,height:844});
  if (!await block.isVisible()) await page.getByTestId("stream-item-"+original.id).click();
  await block.scrollIntoViewIfNeeded();
  const focus = await block.evaluate(p => {
    const text = p.firstChild, end = Math.min(95,text.length);
    const selection = getSelection();
    // Native selection handles can change the focus without a DOM pointerup.
    selection.setBaseAndExtent(text,end,text,5);
    const r = new Range(); r.setStart(text,5); r.collapse(true);
    const {x,top,bottom} = r.getBoundingClientRect();
    return {x,top,bottom};
  });
  const toolbar = page.locator(".rs-passage-popup");
  await expect(button("高亮选区")).toBeVisible();
  const popup = await toolbar.boundingBox();
  const reader = await page.getByTestId("stream-reader").boundingBox();
  assert.ok(popup.x >= 0 && popup.x + popup.width <= 390);
  assert.ok(popup.y >= reader.y && popup.y + popup.height <= reader.y + reader.height);
  assert.ok(Math.abs(popup.x - focus.x) < 30 &&
    Math.min(Math.abs(popup.y - focus.bottom), Math.abs(popup.y + popup.height - focus.top)) < 25,
    "the toolbar should follow the backward focus, not the union of the selected lines");
  assert.ok(popup.y + popup.height <= focus.top, "place above the backward focus when there is room");
  if (process.argv[3]) {
    fs.mkdirSync(process.argv[3],{recursive:true});
    await page.screenshot({path:path.join(process.argv[3],"passage-selection-mobile.png")});
  }
  await page.getByRole("button",{name:"列表",exact:true}).click();
  await expect(toolbar).toHaveCount(0);
  await page.getByTestId("stream-item-"+original.id).click();
  await expect(toolbar).toHaveCount(0);
  assert.equal(await page.evaluate(() => getSelection().toString()), "");
  assert.deepEqual((await (await fetch(origin + api)).json()).items, view.items);
  assert.deepEqual(outside, []); assert.deepEqual(errors, []); assert.deepEqual(dialogs, []);
  console.log("PASS: exact passage, one-click removal and persistence, inline failure/retry, conflicting editors and preserved draft, backward focus and context switch; no external requests");
}

async function main() {
  assert.ok(process.argv[2], "Pass the saved public originals directory");
  const temp = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),"rs-passages-")));
  const env = {PATH:process.env.PATH, HOME:temp, PYTHONPATH:path.join(repo,"src")};
  const python = process.env.PYTHON || "python3";
  let child, exited, browser;
  try {
    const dest = path.join(temp,"Library/Application Support/Orbisarium/Demos/reading-stream-v1/originals");
    fs.mkdirSync(dest,{recursive:true});
    for (const name of ["openai-index.html","openai-feed.xml","azure-feed.xml","mit-feed.xml","paper-index.html",
      ...["openai","azure","azure-latest","mit","paper"].map(k=>k+".html")])
      fs.copyFileSync(path.join(process.argv[2],name),path.join(dest,name));
    execFileSync(python,["scripts/prepare_stream_demo.py","--offline"],{cwd:repo,env});
    const {build} = await import("vite");
    await build({root:path.join(repo,"webui"),logLevel:"error",build:{outDir:path.join(temp,"webui"),
      rolldownOptions:{input:path.join(repo,"webui/reading-stream.html")}}});
    child = spawn(python,["-c",`
import sys, socket
from pathlib import Path
def offline(event, args):
    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] != "127.0.0.1":
        raise RuntimeError("External request in passage test")
sys.addaudithook(offline)
from scripts.serve_reading_stream import build_app
import uvicorn
app = build_app(Path.home()/"webui")
sock = socket.socket()
sock.bind(("127.0.0.1", 0))
print(sock.getsockname()[1], flush=True)
uvicorn.Server(uvicorn.Config(app,log_level="warning")).run(sockets=[sock])
`],{cwd:repo,env,stdio:["ignore","pipe","inherit"]});
    exited = once(child,"exit");
    const lines = createInterface({input:child.stdout});
    const port = await Promise.race([once(lines,"line").then(([line])=>Number(line)),
      exited.then(()=>{throw Error("Isolated Reader did not start");})]);
    assert.ok(port > 0 && port !== 5253 && port !== 5254);
    browser = await chromium.launch({channel:"chrome"});
    await journey("http://127.0.0.1:"+port,browser);
  } finally {
    await browser?.close();
    if (child) { child.kill(); await exited; }
    fs.rmSync(temp,{recursive:true,force:true});
  }
}
main().catch(e=>{console.error(e); process.exitCode=1;});
