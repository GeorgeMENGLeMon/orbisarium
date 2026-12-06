// Exercise the built UI against a real API without changing the demo the reader opens.
const { chromium, expect } = require("@playwright/test");
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { createInterface } = require("node:readline");
const repo = path.resolve(__dirname, "../..");
const temp = fs.mkdtempSync(path.join(os.tmpdir(), "orbisarium-reading-"));
const evidence = process.argv[2];
const launch = `
import os, shutil, socket, sqlite3, sys
from pathlib import Path
def offline(event, args):
    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1"):
        raise RuntimeError("External connections disabled for the reading journey")
sys.addaudithook(offline)
import uvicorn
from scripts.serve_reading_stream import build_app
from getinfo.workbench import reading_library
suffix = Path("Library/Application Support/Orbisarium")
owner = Path.home()/suffix
source = owner/"DemoBuilds/reading-stream-v1-5253/public-review-home"/suffix/"Demos/reading-stream-v1"
os.environ["HOME"] = sys.argv[1]
dest = Path.home()/suffix/"Demos/reading-stream-v1"
(dest/"data").mkdir(parents=True)
for name in ("data/source-objects","logos","originals","focused-pngs","publisher-layouts","chinese-source-captures-v1"):
    if (source/name).is_dir(): shutil.copytree(source/name, dest/name)
shutil.copyfile(source/"stream-sources.json", dest/"stream-sources.json")
with sqlite3.connect((source/"data/runtime.sqlite").as_uri()+"?mode=ro",uri=True) as a, sqlite3.connect(dest/"data/runtime.sqlite") as b:
    a.backup(b)
    b.execute("DROP TABLE IF EXISTS wb_stream_view")
    b.execute("DROP TABLE IF EXISTS wb_stream_library_feed_activity")
    b.execute("DROP TABLE IF EXISTS wb_stream_library_feed_captures")
    b.execute("DROP TABLE IF EXISTS wb_stream_library_channels")
    b.execute("DROP TABLE IF EXISTS wb_stream_library_profiles")
fixture_rss = b"""<rss><channel><item>
  <title>Synthetic refresh fixture</title>
  <link>https://lilianweng.github.io/posts/test-only-refresh/</link>
  <pubDate>Thu, 03 Dec 2026 00:00:00 +0000</pubDate>
  </item></channel></rss>"""
refresh_attempts = iter([fixture_rss, fixture_rss, b"<html></html>"])
def fixture_feed(url):
    assert url == reading_library.FEED_URL
    return next(refresh_attempts)
reading_library.fetch_reviewed_feed = fixture_feed
app = build_app(Path(sys.argv[1])/"webui")
sock=socket.socket()
sock.bind(("127.0.0.1", 0))
print(sock.getsockname()[1],flush=True)
uvicorn.Server(uvicorn.Config(app,log_level="warning")).run(sockets=[sock])
`;

async function check() {
  // Build this checkout, never exercise an older preview bundle or replace its assets.
  const {build} = await import("vite");
  await build({root:path.join(repo,"webui"),build:{outDir:path.join(temp,"webui"),
    rolldownOptions:{input:path.join(repo,"webui/reading-stream.html")}}});
  const child = spawn(process.env.PYTHON || "python3", ["-c", launch, fs.realpathSync(temp)], {
    cwd: repo, stdio: ["ignore", "pipe", "inherit"] });
  const done = once(child, "exit");
  const lines = createInterface({ input: child.stdout });
  let browser;
  try {
    const port = await Promise.race([once(lines, "line").then(([s]) => Number(s)),
      done.then(() => {throw new Error("Isolated API did not start");})]);
    assert.ok(Number.isInteger(port) && port>0 && ![5251,5252,5253,5254].includes(port));
    const origin = "http://127.0.0.1:" + port, api = origin + "/api/v1/workbench/reading-stream";
    const view = await (await fetch(api)).json(), [start, report] = view.items;
    const mit = view.items.find(i => i.publisher === "MIT News");
    const paper = view.items.find(i => i.kind === "paper");
    assert.equal(view.state.revealedIds.length, 2);
    assert.equal(view.assistedSearchAvailable,false);
    assert.ok(view.graph.edges.some(e => e.source === mit.id && e.target === paper.id && e.kind === "source_link"));
    assert.equal(view.items.filter(i => i.kind === "report" || i.kind === "idea").length, 2);
    browser = await chromium.launch({channel:"chrome"});
    const page = await browser.newPage({viewport:{width:1440,height:900},reducedMotion:"reduce",serviceWorkers:"block"});
    const errors=[], external=[], submissions=[];
    page.on("pageerror",e=>errors.push(e.message));
    await page.context().route(/^https?:/,route=>{
      const url=route.request().url();
      if(url===api+"/tools/agent"){errors.push("Attempted model-assisted lookup");return route.abort();}
      if(new URL(url).origin===origin) return route.continue();
      external.push(url); return route.abort();
    });
    page.on("request",r=>{if(r.url()===api+"/context") submissions.push(r.postDataJSON());});
    const id = s => page.getByTestId("stream-"+s), close = () => page.getByRole("button",{name:"关闭面板"}).click();
    const footer = id("actions"), tools = footer.locator(".rs-tools").getByRole("button");
    const checkFooter = async () => {
      await expect(tools).toHaveCount(3);
      assert.deepEqual(await tools.evaluateAll(els=>els.map(b=>b.dataset.testid)),["stream-save","stream-agent","stream-outline"]);
      await expect(tools.nth(1)).toHaveAccessibleName(/Ion/);
      assert.ok(await tools.evaluateAll(balancedRow),"Three balanced Reader actions");
    };
    const balancedRow = els => {
      const boxes=els.map(b=>b.getBoundingClientRect());
      return boxes.length===3 && boxes.every((b,i)=>b.width>=44 && b.height>=44 && Math.abs(b.top-boxes[0].top)<=1 &&
        Math.abs(b.width-boxes[0].width)<=1 && (i===0 || b.left>=boxes[i-1].right-1));
    };
    const researchTools = page.getByRole("button",{name:"研究工具",exact:true});
    const openResearchTools = async () => {
      if (await researchTools.getAttribute("aria-expanded") !== "true") await researchTools.click();
      await expect(researchTools).toHaveAttribute("aria-expanded","true");
    };
    const versionTools = async () => {
      await openResearchTools();
      const toggle = page.locator("details.si-version-tools > summary");
      if (!await toggle.evaluate(el => el.parentElement.open)) await toggle.click();
    };
    const snap = async file => {if (evidence) {
      fs.mkdirSync(evidence, {recursive:true});
      await page.screenshot({path:path.join(evidence,file+".png")});
    }};
    await page.goto(origin);
    await expect(page.getByRole("heading",{name:start.title,exact:true})).toBeVisible();
    await expect(id("arrivals")).toBeVisible();
    const logo = page.locator(".rs-byline img");
    await expect(logo).toBeVisible();
    await logo.evaluate(e=>e.decode());
    await expect.poll(()=>logo.evaluate(e=>e.naturalWidth)).toBeGreaterThan(0);
    await checkFooter();
    const modeToggle=id("layout-toggle");
    await expect(modeToggle).toHaveAccessibleName("官网排版");
    assert.equal((await modeToggle.innerText()).trim(),"","Reading mode is icon-only");
    const paperHeader=page.locator(".rs-paper");
    await expect(paperHeader).toHaveAttribute("data-source-stage","0");
    const readerTop=(await id("reader").boundingBox()).y;
    const publisher=page.locator(".rs-sticky-publisher"), date=page.locator(".rs-sticky-date"), sourceLink=page.locator(".rs-sticky-link");
    const publisherAt=(await publisher.boundingBox()).y-readerTop;
    const dateAt=(await date.boundingBox()).y-readerTop-8;
    const linkAt=(await sourceLink.boundingBox()).y-readerTop-36;
    assert.ok(publisherAt<dateAt && dateAt<linkAt,"Source identity, date and URL dock in reading order");
    for (const [scroll,stage] of [[publisherAt+1,"1"],[dateAt+1,"2"],[linkAt+1,"3"]]) {
      await id("reader").evaluate((el,y)=>el.scrollTop=y,scroll);
      await expect(paperHeader).toHaveAttribute("data-source-stage",stage);
      assert.ok(Math.abs((await publisher.boundingBox()).y-readerTop)<1);
    }
    await expect(sourceLink).toHaveAttribute("href",start.url);
    await id("reader").evaluate(el=>el.scrollTop=600);
    assert.ok(Math.abs((await sourceLink.boundingBox()).y-readerTop-36)<1);
    await id("reader").evaluate(el=>el.scrollTop=0);
    await expect(paperHeader).toHaveAttribute("data-source-stage","0");
    await id("outline").click();
    const inspector = id("inspector"), section=start.sections[1];
    const inspectorTabs=inspector.getByRole("tablist",{name:"阅读侧栏"});
    const bookmarksTab=inspectorTabs.getByRole("tab",{name:"大纲",exact:true}), graphTab=inspectorTabs.getByRole("tab",{name:"关系图",exact:true});
    await expect(bookmarksTab).toHaveAttribute("aria-selected","true");
    const sectionToggle=inspector.getByRole("button",{name:"展开正文："+section.heading,exact:true});
    await sectionToggle.click();
    await expect(inspector.locator(".si-section-preview:not([hidden])")).toContainText(section.body.slice(0,30));
    await inspector.getByRole("button",{name:"收起正文："+section.heading,exact:true}).click();
    await inspector.getByRole("button",{name:"添加星标："+section.heading,exact:true}).click();
    await expect(inspector.getByRole("button",{name:"移除星标："+section.heading,exact:true})).toBeVisible();
    const onlyMarked=inspector.getByRole("button",{name:"只看星标",exact:true});
    await onlyMarked.click();await expect(onlyMarked).toHaveAttribute("aria-pressed","true");
    await expect(inspector.getByRole("listitem")).toHaveCount(1);
    await expect(inspector.getByRole("listitem").getByRole("button",{name:section.heading,exact:true})).toBeVisible();
    await onlyMarked.click();
    await snap("desktop-outline");
    await close();
    await page.getByRole("button",{name:"切换阅读视图"}).click();
    const views = page.getByRole("dialog",{name:"阅读视图"});
    const popBox=await views.boundingBox(), listBox=await id("list").boundingBox();
    assert.ok(popBox.x>=listBox.x && popBox.x+popBox.width<=listBox.x+listBox.width+1,
      "The Views popup is not clipped by the Stream column");
    await page.keyboard.press("Escape");
    await expect(views).toHaveCount(0);
    const sourceSave=id("source-save").filter({visible:true}), rowSave=id("favorite-"+start.id);
    await sourceSave.click();
    await expect(id("save")).toHaveAttribute("aria-pressed","true");
    await expect(rowSave).toHaveAttribute("aria-pressed","true");
    await rowSave.click();
    await expect(sourceSave).toHaveAttribute("aria-pressed","false");
    await expect(id("save")).toHaveAttribute("aria-pressed","false");
    await id("save").click();
    await expect(id("save")).toHaveAttribute("aria-pressed","true");
    await expect(sourceSave).toHaveAttribute("aria-pressed","true");
    await expect(rowSave).toHaveAttribute("aria-pressed","true");
    for (const control of [sourceSave,id("save"),rowSave]) await expect(control.locator(".lucide-bookmark")).toHaveCount(1);
    const color = control=>control.locator("svg").evaluate(el=>getComputedStyle(el).color);
    assert.equal(await color(sourceSave),await color(rowSave));
    assert.equal(await color(id("save")),await color(rowSave));
    await id("agent").click();const draft="重读时哪些证据必须重新核对？";
    await versionTools(); await page.getByRole("textbox").fill(draft);
    await close(); await id("agent").click(); await versionTools();
    await expect(page.getByRole("textbox")).toHaveValue(draft);
    await page.getByRole("button",{name:"保存草稿"}).click();
    await expect(page.getByText("已保存到此版本")).toBeVisible();
    assert.deepEqual(submissions,[]);
    await page.reload();await id("agent").click();await versionTools();await expect(page.getByRole("textbox")).toHaveValue(draft);
    const ref = item => ({itemId:item.id,versionId:item.versionId});
    const submit = page.getByRole("button",{name:"核对所选资料"});
    const scope = page.getByText("资料范围：仅当前版本",{exact:true});
    const consent = page.getByRole("checkbox",{name:/其他打开的版本/});
    const receipt = n => page.getByText("已核对 "+n+" 个版本",{exact:true});
    const settingsTrigger = page.getByRole("button",{name:"设置",exact:true});
    const settingsDialog = page.getByRole("dialog",{name:"设置",exact:true});
    const appearance=settingsDialog.getByRole("region",{name:"外观",exact:true});
    const theme=appearance.getByRole("group",{name:"主题",exact:true});
    const direction=appearance.getByRole("group",{name:"布局方向",exact:true});
    const settingsClose = settingsDialog.getByRole("button",{name:"关闭设置",exact:true});
    const settings = async () => {
      await settingsTrigger.click();
      await expect(settingsClose).toBeFocused();
      assert.ok(await settingsDialog.evaluate(el => {
        const r=el.getBoundingClientRect();
        return r.width>=Math.min(innerWidth-32,760) && r.height>=innerHeight*.7
          && r.left>=0 && r.right<=innerWidth+1;
      }));
    };
    const closeSettings = async (escape=false) => {
      if (escape) await page.keyboard.press("Escape"); else await settingsClose.click();
      await expect(settingsDialog).toHaveCount(0);
      await expect(settingsTrigger).toBeFocused();
    };
    await expect(scope).toHaveCount(0);
    await id("item-"+report.id).click();
    await versionTools();
    await expect(scope).toBeVisible();await expect(consent).not.toBeVisible();
    assert.deepEqual(submissions,[]);
    await submit.click();await expect(receipt(1)).toBeVisible();
    assert.deepEqual(submissions,[{active:ref(report),open:[],includeOpen:false}]);
    await scope.click();await consent.check();await expect(receipt(1)).toHaveCount(0);
    assert.equal(submissions.length,1);
    await submit.click();await expect(receipt(2)).toBeVisible();await expect(consent).not.toBeChecked();
    assert.deepEqual(submissions[1],{active:ref(report),open:[ref(start)],includeOpen:true});
    await snap("desktop-context");
    await page.getByRole("tablist",{name:"打开的文章"}).getByRole("button",{name:new RegExp("^关闭版本："+start.title)}).click();
    await expect(scope).toHaveCount(0);await expect(receipt(2)).toHaveCount(0);
    await submit.click();await expect(receipt(1)).toBeVisible();
    assert.deepEqual(submissions[2],{active:ref(report),open:[],includeOpen:false});
    await id("citation-0").click();
    await versionTools();
    await expect(receipt(1)).toHaveCount(0);await expect(scope).toBeVisible();await expect(consent).not.toBeVisible();
    await expect(page.getByRole("textbox")).toHaveValue(draft);
    await close();
    await expect(id("reader").locator("mark")).toHaveText(report.citations[0].quote);
    const beforeReveal=page.url();
    await id("arrivals").click();await expect.poll(async()=> (await (await fetch(api)).json()).state.revealedIds.length).toBe(view.items.length);
    assert.equal(page.url(),beforeReveal);
    await expect(id("reader").locator("mark")).toHaveText(report.citations[0].quote);
    await id("item-"+mit.id).click();await id("outline").click();
    await expect(bookmarksTab).toHaveAttribute("aria-selected","true");
    await graphTab.click();await expect(graphTab).toHaveAttribute("aria-selected","true");
    await expect(page.getByText("报道中的链接指向论文，不代表独立复现。")).toBeVisible();
    await settings();
    const font=appearance.getByRole("group",{name:"界面大小"});
    const normalRail=(await page.locator(".rs-rail").boundingBox()).width;
    await font.getByRole("radio",{name:"Large",exact:true}).check();
    assert.ok(Math.abs((await page.locator(".rs-rail").boundingBox()).width/normalRail-1.125)<.01,"Whole app scales, not just body text");
    await font.getByRole("radio",{name:"Medium",exact:true}).check();
    assert.equal(await page.locator(".rs-body").evaluate(el=>getComputedStyle(el).fontSize),"16px");
    await page.keyboard.press("Meta+=");
    await expect.poll(()=>page.getByTestId("reading-stream").evaluate(el=>Number(getComputedStyle(el).zoom))).toBe(1.125);
    await page.keyboard.press("Meta+-");
    await page.keyboard.press("Meta+0");
    await expect.poll(()=>page.getByTestId("reading-stream").evaluate(el=>Number(getComputedStyle(el).zoom))).toBe(1);
    await theme.getByRole("radio",{name:"深色"}).check();
    await expect(page.getByTestId("reading-stream")).toHaveAttribute("data-theme","dark");
    await expect(theme.getByRole("radio",{name:"深色"})).toBeChecked();
    await snap("desktop-settings");await closeSettings();
    await expect(id("outline")).toHaveAttribute("aria-pressed","true");
    const map=inspector.getByRole("group",{name:"一跳关系图"});
    await expect(map.locator("svg[viewBox]").first()).toBeVisible();
    assert.ok(await map.locator('g[data-edge="source_link"] path').first().evaluate(el=>
      el.getTotalLength()>0 && getComputedStyle(el).stroke!=="none"),"MIT source link has a painted graph edge");
    await snap("desktop-graph");await close();
    await expect(id("outline")).toBeFocused();await id("outline").press("Enter");
    await expect(bookmarksTab).toHaveAttribute("aria-selected","true");await expect(graphTab).toHaveAttribute("aria-selected","false");
    await close();const right = await id("outline").boundingBox();
    await settings();await direction.getByRole("radio",{name:"Left",exact:true}).click();
    await expect(direction.getByRole("radio",{name:"Left",exact:true})).toBeChecked();
    await expect(page.getByTestId("reading-stream")).toHaveAttribute("data-hand","left");
    await theme.getByRole("radio",{name:"跟随系统"}).check();await closeSettings(true);
    assert.ok((await id("outline").boundingBox()).x < right.x);
    await page.reload();await expect(page.getByTestId("reading-stream")).toHaveAttribute("data-hand","left");
    for(const width of [680,390,320]){
      await page.setViewportSize({width,height:820});
      await page.goto(origin);
      await expect(page.getByTestId("reading-stream")).toHaveAttribute("data-hand","left");
      const nav=page.getByRole("navigation",{name:"阅读导航"}).locator(".rs-mobile-switch").getByRole("button");
      await expect(nav).toHaveCount(3);
      assert.ok(await nav.evaluateAll(balancedRow),"Three balanced list destinations at "+width);
      const listGear=await settingsTrigger.boundingBox(),home=await nav.first().boundingBox();
      assert.ok(listGear.x+listGear.width<=home.x,"Left-hand settings clear the list destinations at "+width);
      await settings();await expect(theme.getByRole("radio",{name:"跟随系统"})).toBeChecked();
      await theme.getByRole("radio",{name:"浅色"}).check();
      await expect(page.getByTestId("reading-stream")).toHaveAttribute("data-theme","light");
      await theme.getByRole("radio",{name:"跟随系统"}).check();await closeSettings();
      await id("item-"+report.id).click();
      await checkFooter();
      const gear=page.locator(".rs-reader-head").getByRole("button",{name:"设置",exact:true});
      await expect(gear).toBeInViewport();
      const target=await gear.boundingBox();
      assert.ok(target.width>=44 && target.height>=44,"Reader header gear is a 44px touch target at "+width);
      await id("agent").click();
      await versionTools();
      await expect(scope).toHaveCount(0);
      const panel = page.getByRole("dialog");
      const fits = () => panel.evaluate(el => el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().bottom <= innerHeight + 1);
      const readerY=await id("reader").evaluate(el=>el.scrollTop);
      assert.ok(await fits());await submit.scrollIntoViewIfNeeded();await expect(submit).toBeInViewport();
      assert.equal(await id("reader").evaluate(el=>el.scrollTop),readerY,"Scrolling version tools must not move the source");
      if(width===390)await snap("mobile-context");
      await close();await id("citation-0").click();
      await id("agent").click();await versionTools();await scope.scrollIntoViewIfNeeded();await expect(scope).toBeInViewport();await expect(consent).not.toBeVisible();
      await scope.click();await expect(consent).not.toBeChecked();assert.ok(await fits());
      await expect(page.getByRole("textbox")).toHaveValue(draft);await close();
      await settings();assert.ok(await fits());await expect(direction.getByRole("radio",{name:"Left",exact:true})).toBeChecked();
      if(width===320)await snap("mobile-settings");
      await closeSettings(true);
      await expect(id("reader")).toBeVisible();await id("outline").click();
      const sheet=page.getByRole("dialog",{name:"阅读面板"});await expect(sheet).toBeVisible();
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      if(width===390)await snap("mobile-outline");
      await sheet.getByRole("button",{name:section.heading,exact:true}).click();
      await expect(sheet).not.toBeVisible();await expect(id("section-"+section.id)).toBeInViewport();
    }
    const state=(await (await fetch(api)).json()).state;
    assert.equal(state.bookmarks.length,1);assert.equal(state.notes.length,1);assert.equal(state.savedIds.length,1);
    // Use a fixed local day for relative-date recall; do not change any stored timestamps.
    await page.clock.setFixedTime(new Date("2026-12-05T12:00:00+08:00"));
    await page.setViewportSize({width:1440,height:900});await page.goto(origin);
    await id("agent").click();
    const searchName="Ask anything";
    const search = page.getByRole("searchbox",{name:searchName});
    const searchFor = async query => {await search.fill(query); await search.press("Enter");};
    const initialUrl = page.url();
    await searchFor("帮我找三天前可能是 AstraPick 的那篇文章");
    await expect(id("recall-response")).toContainText(/没|未|找不到/);
    assert.equal(page.url(),initialUrl);
    await searchFor("Azure");
    await expect(id("recall-choice").nth(1)).toBeVisible();
    assert.equal(page.url(),initialUrl);
    await snap("recall-choices");
    const azure = view.items.find(i => i.publisher === "Microsoft Azure Blog" && i.publishedAt.startsWith("2026-12-02"));
    await id("recall-choice").filter({hasText:azure.title}).click();
    await expect(id("reader").getByRole("heading",{name:azure.title,exact:true})).toBeVisible();
    await searchFor(mit.title);
    await expect(id("reader").getByRole("heading",{name:mit.title,exact:true})).toBeVisible();
    assert.equal(new URL(page.url()).searchParams.get("version"),mit.versionId);
    const composerOptions = page.getByRole("button",{name:"Composer options",exact:true});
    await composerOptions.click();
    await page.getByRole("button",{name:/操作/}).click();
    await id("recall-profile").selectOption("evidence");
    await expect(id("recall-response")).toContainText("不是独立核验");
    await expect(page.getByRole("tab",{selected:true})).toHaveText(mit.title);
    await searchFor(mit.title);
    await expect(id("recall-response")).toContainText("已打开此版本");
    await expect(page.getByRole("tab",{name:mit.title,exact:false})).toHaveCount(1);
    await snap("recall-desktop");
    await composerOptions.click();
    await page.getByRole("button",{name:/操作/}).click();
    await id("recall-profile").selectOption("explain");
    await expect(id("recall-response")).toContainText("先看原文里的例子");
    await expect(id("recall-response")).toContainText(/for (example|instance)/i);
    await id("agent").click();
    await id("reader").locator(".rs-origin").focus();
    await page.keyboard.press("Control+k");
    await expect(search).toBeFocused();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(search).toBeFocused();
    await searchFor(paper.title);
    await expect(id("reader").getByRole("heading",{name:paper.title,exact:true})).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(id("agent")).toBeFocused();
    assert.equal(new URL(page.url()).searchParams.get("version"),paper.versionId);
    await id("agent").click();
    const chapter=paper.sections[1];
    let releaseArticle;
    const articleGate=new Promise(resolve=>{releaseArticle=resolve;});
    let articleRequests=0;
    const holdArticle=async route=>{articleRequests++;await articleGate;await route.continue();};
    await page.route(api+"/tools/article",holdArticle);
    const toolReturn=page.waitForResponse(r=>r.url()===api+"/tools/article" && r.request().postDataJSON()?.query==="这篇文章有哪些章节？");
    await searchFor("这篇文章有哪些章节？");
    for (const width of [1240,1239,901,900,901]) {
      await page.setViewportSize({width,height:900});
      await expect(search).toHaveCount(1);
      await expect(search).toHaveValue("这篇文章有哪些章节？");
      await expect(id("recall-submit")).toHaveAccessibleName("Stop");
    }
    assert.equal(articleRequests,1,"Layout changes do not restart a pending request");
    releaseArticle();
    const outline=await (await toolReturn).json();
    await page.unroute(api+"/tools/article",holdArticle);
    await page.setViewportSize({width:1440,height:900});
    assert.equal(outline.status,"outline");assert.equal(outline.active.versionId,paper.versionId);
    const ion = page.getByRole("dialog",{name:"Ion 工作窗",exact:true});
    const transcript = ion.locator(".ion-transcript");
    const splitter=ion.getByRole("separator",{name:"Ion 面板宽度"});
    await splitter.focus();await splitter.press("Home");
    await expect(splitter).toHaveAttribute("aria-valuenow","300");
    await splitter.press("ArrowRight");
    await expect(splitter).toHaveAttribute("aria-valuenow","300");
    const grip=await splitter.boundingBox();
    await page.mouse.move(grip.x+3,grip.y+100);await page.mouse.down();
    await page.mouse.move(grip.x-37,grip.y+100,{steps:4});await page.mouse.up();
    await expect(splitter).toHaveAttribute("aria-valuenow","340");
    assert.equal(await page.evaluate(()=>localStorage.getItem("orbisarium.pane.agent")),"340");
    const dockBox = await ion.boundingBox();
    const readerBox = await id("reader").boundingBox();
    assert.ok(readerBox.width >= 500,"Left-hand and right-hand layouts both preserve article width");
    assert.ok(dockBox.x >= readerBox.x + readerBox.width - 1,"Ion opens beside, not below, the reader");
    assert.ok(dockBox.height > 800,"The side conversation uses the available height");
    await ion.getByRole("button",{name:"展开 Ion",exact:true}).click();
    await expect(id("reader")).not.toBeVisible();
    assert.ok((await ion.boundingBox()).width > dockBox.width);
    await expect(search).toBeInViewport();
    await snap("ion-expanded");
    await page.emulateMedia({colorScheme:"dark"});
    await snap("ion-expanded-dark");
    await page.emulateMedia({colorScheme:"light"});
    await ion.getByRole("button",{name:"缩回 Ion",exact:true}).click();
    await expect(id("reader")).toBeVisible();
    const previousHand=await page.locator(".rs-app").getAttribute("data-hand");
    await search.fill("未发送的草稿");
    for (const width of [320,390,600,700,800,1024,1440,1920]) {
      await page.setViewportSize({width,height:900});
      for (const hand of ["left","right"]) {
        await page.locator(".rs-app").evaluate((el,value)=>el.setAttribute("data-hand",value),hand);
        await expect(search).toBeInViewport();
        await expect(search).toHaveValue("未发送的草稿");
        const box=await ion.boundingBox();
        assert.ok(box.x>=0 && box.x+box.width<=width+1);
        if (width>900) {
          const article=await id("reader").boundingBox();
          assert.ok(article.width>=450,`${width}/${hand}: article remains readable`);
          assert.ok(box.x>=article.x+article.width-1);
          if (width<1240) await expect(page.getByTestId("stream-list")).toBeHidden();
        } else await expect(id("reader")).toBeHidden();
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      }
      if ([390,700,1024,1440].includes(width)) await snap("ion-side-"+width);
    }
    await page.setViewportSize({width:320,height:330});
    await expect(search).toBeInViewport();
    await expect(id("recall-submit")).toBeInViewport();
    await page.setViewportSize({width:1440,height:900});
    await page.locator(".rs-app").evaluate((el,value)=>el.setAttribute("data-hand",value),previousHand);
    await search.fill("");
    const composerY = (await search.boundingBox()).y;
    await transcript.evaluate(el => { el.scrollTop=el.scrollHeight; });
    assert.equal((await search.boundingBox()).y,composerY,"Scrolling the conversation leaves the composer in place");
    await page.getByTestId("recall-article-outline").getByRole("button").filter({hasText:chapter.heading}).first().click();
    await expect(id("section-"+chapter.id)).toBeInViewport();
    assert.equal(new URL(page.url()).searchParams.get("version"),paper.versionId);
    assert.equal(decodeURIComponent(new URL(page.url()).hash.slice(1)),chapter.id);
    for (const width of [901,1199,1200,1239,1240]) {
      await page.setViewportSize({width,height:900});
      await page.getByTestId("recall-article-outline").getByRole("button").filter({hasText:chapter.heading}).first().click();
      await expect(ion).toBeVisible();
      await expect(id("section-"+chapter.id)).toBeInViewport();
      assert.equal(new URL(page.url()).searchParams.get("version"),paper.versionId);
    }
    await page.setViewportSize({width:1440,height:900});
    const expandNote = async () => {await openResearchTools(); await page.getByText("整理成资料笺",{exact:true}).click();};
    await expandNote();
    const otherSource = page.getByLabel("第二份资料");
    const mitOption = await otherSource.locator("option").filter({hasText:mit.title}).getAttribute("value");
    assert.ok(mitOption); await otherSource.selectOption(mitOption);
    await page.getByRole("button",{name:"新建资料笺"}).click();
    const note = page.locator(".si-related article");
    await expect(note.getByRole("button")).toHaveCount(2);
    const savedNote = await page.getByLabel("已存资料笺").inputValue();
    assert.match(savedNote,/^[0-9a-f-]{36}$/);
    await page.reload(); await id("agent").click(); await expandNote();
    await page.getByLabel("已存资料笺").selectOption(savedNote);
    await note.getByRole("button").filter({hasText:mit.title}).click();
    await expect(id("reader").locator("mark")).toBeVisible();
    assert.equal(new URL(page.url()).searchParams.get("version"),mit.versionId);
    await page.setViewportSize({width:390,height:820});
    await openResearchTools();
    await expect(search).toBeHidden();
    await page.keyboard.press("Control+k");
    await expect(researchTools).toHaveAttribute("aria-expanded","false");
    await expect(search).toBeFocused();
    await expect(page.getByRole("dialog",{name:"Ion 工作窗",exact:true}).getByRole("searchbox",{name:searchName})).toBeVisible();
    await searchFor("OpenAI Codex");
    await expect(id("reader")).toBeHidden();
    await expect(id("reader").locator("h1")).toHaveText(start.title);
    await expect(ion.getByTestId("stream-recall-response")).toContainText("已打开此版本");
    await expect(search).toBeInViewport();
    await snap("recall-mobile");
    await id("agent").click();
    await expect(id("reader").getByRole("heading",{name:start.title,exact:true})).toBeVisible();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth + 1));
    await require("./reading-passage-journey.cjs")({page,origin,view,snap});
    await page.setViewportSize({width:390,height:820});
    if (!await ion.isVisible()) await id("agent").click();
    if (await researchTools.getAttribute("aria-expanded") === "true") await researchTools.click();
    await composerOptions.click();
    await page.getByRole("button",{name:"Browse local catalog",exact:true}).click();
    const catalogDialog=page.getByRole("dialog",{name:"Local catalog",exact:true});
    await catalogDialog.getByRole("textbox",{name:"Search local content"}).fill(start.title);
    const catalogHit=catalogDialog.getByTestId("recall-catalog-item").filter({hasText:start.title});
    await expect(catalogHit).toHaveCount(1);
    await catalogHit.click();
    await expect(ion.getByTestId("stream-recall-response")).toContainText("已打开此版本");
    assert.equal(new URL(page.url()).searchParams.get("version"),start.versionId);
    await composerOptions.click();
    await page.getByRole("button",{name:"Browse local catalog",exact:true}).click();
    await snap("catalog-mobile");
    await page.keyboard.press("Escape");
    await expect(catalogDialog).not.toBeVisible();
    await expect(composerOptions).toBeFocused();
    for (const organizationItem of view.items.filter(i=>i.sourceOrganizationId)) {
      const node=view.graph.nodes.find(n=>n.id===organizationItem.sourceOrganizationId);
      assert.equal(node.entityType,"organization");
      assert.equal(node.avatarUrl,organizationItem.avatarUrl);
      await page.setViewportSize({width:1440,height:900});
      await page.goto(origin+"/?item="+organizationItem.id);
      const logo=page.locator(".rs-byline img");
      await expect(logo).toBeVisible();await logo.evaluate(e=>e.decode());
      await id("outline").click();await graphTab.click();
      const avatar=inspector.getByRole("group",{name:"一跳关系图"}).locator("img");
      await expect(avatar).toHaveAttribute("src",node.avatarUrl);
      await avatar.evaluate(e=>e.decode());
      await expect(inspector.getByRole("link",{name:new URL(node.url).hostname,exact:true})).toHaveAttribute("href",node.url);
      await snap(organizationItem.sourceOrganizationId);
    }
    await close();
    const unchangedUrl=page.url();
    await page.getByTestId("nav-library").click();
    await page.getByRole("button",{name:"DeepSeek",exact:true}).click();
    await expect(page.getByRole("region",{name:"Entity details"})).toContainText("DeepSeek");
    await snap("library-entities");
    const library = page.getByRole("region",{name:"Library",exact:true});
    const details = page.getByRole("region",{name:"Entity details"});
    await library.getByRole("button",{name:"Add",exact:true}).click();
    await library.getByRole("button",{name:"Lilian Weng",exact:true}).click();
    await expect(details.getByRole("heading",{name:"Lilian Weng",exact:true})).toBeFocused();
    await expect(details.getByRole("link",{name:"X",exact:true})).toHaveAttribute("href","https://x.com/lilianweng");
    await expect(details.getByRole("link",{name:"Google Scholar",exact:true})).toHaveAttribute("href",/user=dCa-pW8AAAAJ/);
    await expect(details.getByRole("link",{name:"Evidence for X",exact:true})).toHaveAttribute("href","https://lilianweng.github.io/");
    await expect(details.getByRole("link",{name:"Source for Harness Engineering for Self-Improvement"})).toHaveAttribute("href","https://lilianweng.github.io/index.xml");
    await details.getByRole("button",{name:"View activity: Harness Engineering for Self-Improvement",exact:true}).click();
    await expect(details.getByRole("list",{name:"Indexed activity",exact:true}).getByRole("listitem").first()).toBeFocused();
    await snap("library-observatory");
    const refresh = details.getByRole("button",{name:"Refresh Lil'Log RSS",exact:true});
    const activity = details.getByRole("region",{name:"Indexed activity",exact:true});
    await refresh.click();
    await expect(activity.getByRole("status")).toHaveText("1 new post.");
    await expect(activity.getByText("New",{exact:true})).toBeVisible();
    await expect(activity.getByRole("link",{name:"Synthetic refresh fixture",exact:true})).toHaveAttribute("href",/\/posts\/test-only-refresh\/$/);
    await refresh.click();
    await expect(activity.getByRole("status")).toHaveText("No new posts.");
    await expect(activity.getByRole("link",{name:"Synthetic refresh fixture",exact:true})).toHaveCount(1);
    await refresh.click();
    await expect(activity.getByRole("alert")).toContainText("Saved activity is unchanged.");
    await expect(activity.getByRole("link",{name:"Synthetic refresh fixture",exact:true})).toBeVisible();
    await page.setViewportSize({width:390,height:844});
    assert.ok(await library.evaluate(el=>el.scrollWidth<=el.clientWidth+1),"Library fits the narrow viewport");
    await snap("library-observatory-mobile");
    await page.setViewportSize({width:1440,height:900});
    await library.getByRole("button",{name:"Add",exact:true}).click();
    await library.getByRole("button",{name:"Add manually",exact:true}).click();
    await library.getByRole("textbox",{name:"Name",exact:true}).fill("Test organization");
    await library.getByRole("combobox",{name:"Profile type"}).selectOption("organization");
    await library.getByRole("button",{name:"Save profile",exact:true}).click();
    await expect(details.getByRole("heading",{name:"Test organization",exact:true})).toBeVisible();
    await details.getByRole("button",{name:"Add channel",exact:true}).click();
    await details.getByRole("combobox",{name:"Channel type"}).selectOption("blog");
    await details.getByRole("textbox",{name:"Channel URL"}).fill("https://example.org/blog");
    await details.getByRole("button",{name:"Link channel",exact:true}).click();
    await expect(details.getByText("User-linked",{exact:true})).toBeVisible();
    await expect(details.getByText("No indexed activity.",{exact:true})).toBeVisible();
    await page.getByRole("button",{name:"Close Library"}).click();
    assert.equal(page.url(),unchangedUrl,"Library browsing retains the reading version");
    await expect(page.getByTestId("nav-library")).toBeFocused();
    await page.getByRole("button",{name:"收起动态"}).click();
    await expect(id("list")).not.toBeVisible();
    await expect(page.getByRole("button",{name:"展开动态"})).toBeVisible();
    await snap("collapsed-feed");
    await page.getByRole("button",{name:"展开动态"}).click();
    await expect(id("list")).toBeVisible();
    for (const width of [320,700,1024,1440]) {
      await page.setViewportSize({width,height:900});
      await page.getByRole("button",{name:"设置",exact:true}).click();
      for (const [name,scale] of [["Small",.875],["Large",1.125],["Medium",1]]) {
        await page.getByRole("radio",{name,exact:true}).check();
        assert.equal(await page.getByTestId("reading-stream").evaluate(el=>Number(getComputedStyle(el).zoom)),scale);
        const box=await page.getByTestId("reading-stream").boundingBox();
        assert.ok(Math.abs(box.width-width)<2 && Math.abs(box.height-900)<2,`Scaled workspace still fills ${width}px viewport`);
      }
      await page.getByRole("button",{name:"关闭设置"}).click();
    }
    await page.emulateMedia({reducedMotion:"no-preference"});
    await page.goto(origin+"/?item="+start.id);
    await expect(page.getByRole("heading",{name:start.title,exact:true})).toBeVisible();
    await page.getByRole("button",{name:"收起动态",exact:true}).click();
    await expect(page.getByTestId("reading-stream")).toHaveAttribute("data-list-motion","true");
    assert.equal(await page.getByTestId("reading-stream").evaluate(el=>getComputedStyle(el).transitionDuration),"0.5s");
    await expect(page.getByTestId("reading-stream")).toHaveAttribute("data-list-motion","false");
    await page.getByRole("button",{name:"展开动态",exact:true}).click();
    await expect(page.getByTestId("reading-stream")).toHaveAttribute("data-list-motion","false");
    await id("reader").evaluate(el=>el.scrollTop=600);
    await expect.poll(()=>page.locator(".rs-source-actions button").first().evaluate(el=>getComputedStyle(el).transform))
      .toBe("matrix(0.84, 0, 0, 0.84, -44, 0)");
    await snap("compact-source-motion");
    await id("reader").evaluate(el=>el.scrollTop=0);
    await id("outline").click();
    await page.getByRole("separator",{name:"阅读面板宽度"}).focus();
    await page.keyboard.press("Home");
    const readingWidth=()=>page.locator(".rs-paper").evaluate(el=>{
      const style=getComputedStyle(el);
      return el.getBoundingClientRect().width-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight);
    });
    const stableWidth=await readingWidth();
    await page.setViewportSize({width:1425,height:900});
    await page.waitForTimeout(100);
    assert.equal(await readingWidth(),stableWidth,"Spare margins absorb small viewport changes without reflowing text");
    await page.setViewportSize({width:1440,height:900});
    await page.keyboard.press("Meta++");
    const handle=page.getByRole("separator",{name:"阅读面板宽度"});
    const handleBox=await handle.boundingBox(), paneBefore=Number(await handle.getAttribute("aria-valuenow"));
    const dragDirection=await handle.getAttribute("data-edge")==="right" ? 1 : -1;
    await page.mouse.move(handleBox.x+handleBox.width/2,handleBox.y+100);
    await page.mouse.down();await page.mouse.move(handleBox.x+handleBox.width/2+36*dragDirection,handleBox.y+100);await page.mouse.up();
    assert.equal(Number(await handle.getAttribute("aria-valuenow"))-paneBefore,32,"Large scale converts 36 screen pixels into 32 layout pixels");
    await page.keyboard.press("Meta+0");
    await page.reload();
    await page.getByTestId("nav-library").click();
    await library.getByRole("button",{name:"Test organization",exact:true}).click();
    await expect(details.getByRole("link",{name:"Blog",exact:true})).toHaveAttribute("href","https://example.org/blog");
    await details.getByRole("button",{name:"Unlink Blog",exact:true}).click();
    await expect(details.getByText("No linked channels.",{exact:true})).toBeVisible();
    await expect(library.getByRole("button",{name:"Steph Ango",exact:true})).toHaveCount(0);
    await library.getByRole("button",{name:"Lilian Weng",exact:true}).click();
    await expect(details.getByRole("heading",{name:"Lilian Weng",exact:true})).toBeVisible();
    await expect(activity.getByRole("link",{name:"Synthetic refresh fixture",exact:true})).toBeVisible();
    assert.deepEqual(external,[]);assert.deepEqual(errors,[]);assert.equal(submissions.length,3);
    console.log("Real local API: reading continuity and Observatory Library (add, provenance, graph, manual link, reload, unlink) passed; no external browser requests.");
  } finally {
    if(browser)await browser.close();
    lines.close();
    if(child.exitCode===null && !child.signalCode){child.kill("SIGTERM");await done;}
    fs.rmSync(temp,{recursive:true,force:true});
  }
}
check().catch(e=>{console.error(e);process.exitCode=1;});
