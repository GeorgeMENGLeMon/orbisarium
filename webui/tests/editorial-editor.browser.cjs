// Real Reader bundle, protected endpoints and an empty synthetic edition; never use an existing port or database.
const {chromium, expect} = require("@playwright/test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const {once} = require("node:events");
const {spawn} = require("node:child_process");
const {createInterface} = require("node:readline");
const root = path.resolve(__dirname, "../..");
const temp = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),"editorial-reader-")));
const launch = `
import sys, socket
from pathlib import Path
def offline(event, args):
    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1"):
        raise AssertionError("Fixture attempted outbound connection")
sys.addaudithook(offline)
import uvicorn, pytest
from tests.test_reading_stream_demo import edition
from scripts.serve_reading_stream import build_app
home = Path.home()
with pytest.MonkeyPatch.context() as patch:
    edition.__wrapped__(home, patch)
    app = build_app(home/"bundle")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        print(sock.getsockname()[1], flush=True)
        uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=[sock])
`;

async function run() {
  const {build} = await import("vite");
  const web = path.join(root,"webui");
  await build({root:web, envDir:false, build:{outDir:path.join(temp,"bundle"),
    rolldownOptions:{input:path.join(web,"reading-stream.html")}}});
  const server = spawn(process.env.PYTHON || "python3", ["-c",launch], {cwd:root,
    env:{PATH:process.env.PATH,HOME:temp,PYTHONPATH:root + path.delimiter + path.join(root,"src")},
    stdio:["ignore","pipe","inherit"]});
  const exited = once(server,"exit");
  let browser;
  try {
    const port = await Promise.race([once(createInterface({input:server.stdout}),"line").then(([n])=>Number(n)),
      exited.then(()=>{throw Error("Fixture failed to start");})]);
    assert.ok(port > 0 && ![5253,5254].includes(port));
    const origin = "http://127.0.0.1:" + port;
    const prefix = "/api/v1/workbench/reading-stream";
    const published = await (await fetch(origin + prefix)).json();
    assert.equal(published.assistedSearchAvailable,false);
    const report = published.items.find(i=>i.kind === "report");
    const idea = published.items.find(i=>i.kind === "idea");
    const link = i=>origin + "/?item=" + i.id + "&version=" + i.versionId;
    const ref = report.citations[0], open = {itemId:report.id,versionId:report.versionId};
    for (const endpoint of ["/editorial/read","/editorial/save"]) {
      assert.equal((await fetch(origin+prefix+endpoint,{method:"POST",body:JSON.stringify(open),
        headers:{"content-type":"application/json",origin}})).status,403);
      assert.equal((await fetch(origin+prefix+endpoint)).status,403);
    }
    browser = await chromium.launch({channel:"chrome"});
    const context = await browser.newContext({viewport:{width:1360,height:900},serviceWorkers:"block"});
    context.setDefaultTimeout(7000);
    const external=[], errors=[], writes=[], reads=[];
    await context.route(/^https?:/,r=>{
      if (new URL(r.request().url()).origin !== origin) {external.push(r.request().url()); return r.abort();}
      return r.continue();
    });
    context.on("page",p=>p.on("pageerror",e=>errors.push(e.message)));
    context.on("request",r=>{
      if (r.url() === origin+prefix+"/editorial/save") writes.push(r.postDataJSON());
      if (r.url() === origin+prefix+"/editorial/read") reads.push(r.postDataJSON());
    });
    const page = await context.newPage();
    const button = (p,name)=>p.getByRole("button",{name,exact:true});
    const field = p=>p.getByRole("textbox",{name:"第 1 节正文"});
    let releaseRead;
    const heldRead = new Promise(resolve => { releaseRead = resolve; });
    await page.route(origin+prefix+"/editorial/read", async route => {
      await heldRead;
      await route.continue();
    }, {times:1});
    await page.goto(link(report));
    try {
      await expect(field(page)).toHaveValue(report.sections[0].body);
      await expect(field(page)).toBeDisabled();
      await expect(button(page,"保存本地稿")).toBeDisabled();
    } finally {
      releaseRead();
    }
    await expect(field(page)).toBeEnabled();
    await expect(button(page,"编辑本地稿")).toHaveCount(0);
    const working = "第一句。第二句。第一句。第二句。";
    await field(page).fill(working);
    await field(page).press("ControlOrMeta+a");
    await expect(button(page,"请求修改选区")).toHaveCount(0);
    const readCount = reads.length;
    await page.getByTestId("stream-citation-0").click();
    await expect(page.getByTestId("reader-handoff-quote")).toHaveText(ref.quote);
    await expect(field(page)).toHaveCount(0);
    assert.equal(new URL(page.url()).searchParams.get("version"),ref.versionId);
    assert.equal(new URL(page.url()).hash,"#"+ref.sectionId);
    await page.goBack();
    await expect(field(page)).toHaveValue(working);
    assert.equal(reads.length,readCount);
    assert.equal(writes.length,0);
    const changed = "第一句。第二句。已核对。";
    const heading = page.getByRole("textbox",{name:"第 1 节标题"});
    const changedHeading = "已核对的标题";
    await field(page).fill(changed);
    await heading.fill(changedHeading);
    const other = await context.newPage();
    await other.goto(link(report));
    await field(other).fill("另一份未保存的文字");
    await button(page,"保存本地稿").click();
    await expect(page.locator(".rs-ed-tools [role=status]")).toHaveText("本地稿 · 第 1 版");
    await expect(field(page)).toHaveValue(changed);
    await expect(field(page)).toBeEnabled();
    await button(other,"保存本地稿").click();
    await expect(other.getByRole("alert")).toContainText("已有新版");
    await expect(field(other)).toHaveValue("另一份未保存的文字");
    await expect(button(other,"保存本地稿")).toBeDisabled();
    await button(other,"放弃当前修改并载入新版").click();
    await expect(field(other)).toHaveValue(changed);
    await page.reload();
    await expect(field(page)).toHaveValue(changed);
    await expect(heading).toHaveValue(changedHeading);
    await button(page,"查看发布版").click();
    await expect(field(page)).toHaveCount(0);
    await expect(page.getByTestId("stream-section-s1")).toContainText(report.sections[0].body);
    await button(page,"返回本地稿").click();
    await expect(field(page)).toHaveValue(changed);
    assert.deepEqual(writes[0],{...open,baseRevision:0,sections:[{...report.sections[0],heading:changedHeading,body:changed}]});
    await page.goto(link(report)+"#s1");
    await expect(page.getByTestId("stream-section-s1")).toContainText(report.sections[0].body);
    await expect(field(page)).toHaveCount(0);
    await page.setViewportSize({width:390,height:844});
    await page.goto(link(idea));
    await field(page).fill("先核对。再比较。");
    for (const locator of [field(page),page.locator(".rs-ed-tools")]) {
      const bounds = await locator.boundingBox();
      assert.ok(bounds && bounds.x >= 0 && bounds.x+bounds.width <= 391);
    }
    if (process.argv[2]) await page.getByTestId("stream-reader").screenshot({path:process.argv[2]});
    await button(page,"放弃修改").click();
    await expect(field(page)).toHaveValue(idea.sections[0].body);
    assert.equal(writes.length,2);
    const longDraft = "核对".repeat(16384);
    assert.equal(Buffer.byteLength(longDraft), 96 * 1024);
    await field(page).fill(longDraft);
    await button(page,"保存本地稿").click();
    await expect(button(page,"保存本地稿")).toBeDisabled();
    await expect(page.locator(".rs-ed-tools [role=status]")).toHaveText("本地稿 · 第 1 版");
    await page.reload();
    await expect(field(page)).toBeEnabled();
    assert.ok((await field(page).inputValue()) === longDraft, "Long draft must reload without truncation");
    const after = await (await fetch(origin+prefix)).json();
    assert.deepEqual(after.items,published.items);
    assert.deepEqual(after.graph,published.graph);
    assert.deepEqual(external,[]); assert.deepEqual(errors,[]);
    console.log("PASS: direct editing after load, explicit save, citation/back retention, immutable edition and graph, two-tab conflict, mobile discard, 96 KiB draft round trip, zero outbound");
  } finally {
    try {await browser?.close();} finally {server.kill(); await exited;}
  }
}
run().finally(()=>fs.rmSync(temp,{recursive:true,force:true})).catch(e=>{console.error(e);process.exitCode=1;});
