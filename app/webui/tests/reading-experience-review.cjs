// node webui/tests/reading-experience-review.cjs [--screenshots]
// Review the compiled 5253 assets on a private server. Never POST to the preview.
const { chromium, expect } = require("@playwright/test");
const { createHash } = require("node:crypto");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const readline = require("node:readline");
const assert = require("node:assert/strict");

const root = fs.realpathSync(path.resolve(__dirname, "../.."));
const output = path.join(root, "artifacts/runs/2026-12-05/reading-experience-review");
const build = path.join(os.homedir(), "Library/Application Support/Orbisarium/DemoBuilds/reading-stream-v1-5253");
const python = process.env.REVIEW_PYTHON || "/Library/Frameworks/Python.framework/Versions/3.12/bin/python3";
const api = "/api/v1/workbench/reading-stream";
const stateFailures = [];
function check(label, ok, evidence) {
  console.log(ok ? "PASS" : "FAIL", label, JSON.stringify(evidence));
  if (!ok) stateFailures.push(label);
}
const prepare = `
import shutil, socket, sqlite3, sys
from pathlib import Path
def offline(event, args):
    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1"):
        raise RuntimeError("External connections disabled for UX review")
sys.addaudithook(offline)
import uvicorn
from serve_reading_stream import build_app
home = Path.home()
build = Path(sys.argv[1])
rel = Path("Library/Application Support/Orbisarium/Demos/reading-stream-v1")
src, dst = build / "public-review-home" / rel, home / rel
dst.mkdir(parents=True)
for name in ["logos", "originals", "publisher-layouts", "data/source-objects"]:
    shutil.copytree(src/name, dst/name)
if (src/"focused-pngs").is_dir():
    shutil.copytree(src/"focused-pngs", dst/"focused-pngs")
shutil.copyfile(src/"stream-sources.json", dst/"stream-sources.json")
with sqlite3.connect((src/"data/runtime.sqlite").as_uri()+"?mode=ro", uri=True) as source, sqlite3.connect(dst/"data/runtime.sqlite") as copy:
    source.backup(copy)
    copy.execute("DELETE FROM wb_stream_view")
assets = home / "served"
shutil.copytree(build/"webui", assets)
app = build_app(assets)
sock = socket.socket()
sock.bind(("127.0.0.1", 0))
sock.listen(128)
print(sock.getsockname()[1], flush=True)
uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="error")).run(sockets=[sock])
`;
async function fingerprint(origin) {
  const res = await fetch(origin);
  assert.equal(res.status, 200);
  const html = await res.text();
  const assets = [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+\.(?:css|js))"/g)].map(m => m[1]);
  assert.ok(assets.some(x => x.endsWith(".js")) && assets.some(x => x.endsWith(".css")));
  return Promise.all(assets.map(async url => {
    const response = await fetch(origin + url);
    assert.equal(response.status, 200);
    return [url, createHash("sha256").update(Buffer.from(await response.arrayBuffer())).digest("hex")];
  }));
}
const focus = page => page.evaluate(() => {
  const el = document.activeElement;
  return [el.tagName, el.getAttribute("aria-label") || el.getAttribute("name") || el.textContent.trim().slice(0,45)];
});
function coveredLines(panel) {
  const article=document.querySelector(".rs-reader"), workspace=article.closest(".rs-workspace");
  const clip=article.getBoundingClientRect(), box=panel.getBoundingClientRect();
  const work=workspace.getBoundingClientRect(), footer=workspace.querySelector("footer").getBoundingClientRect();
  const rect=b=>[b.x,b.y,b.width,b.height].map(Math.round);
  const inView=b=>b.width>0 && b.height>0 && b.left>=-1 && b.top>=-1 && b.bottom<=innerHeight+1 && b.right<=innerWidth+1;
  const result={box:rect(box),reader:rect(clip),
    bottom:workspace.contains(panel) && box.top>=clip.bottom-1 && box.bottom<=footer.top+1 &&
      box.left>=work.left-1 && box.right<=work.right+1,
    inView:[clip,box,footer].every(inView)};
  for(const [name,sel] of [["title",".rs-paper h1"],["body",".rs-body p"]]) {
    const visible=new Set(), covered=new Set();
    for(const el of document.querySelectorAll(sel)) {
      const nodes=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
      while(nodes.nextNode()) {
        const range=document.createRange(); range.selectNodeContents(nodes.currentNode);
        for(const line of range.getClientRects()) {
          const y=(line.top+line.bottom)/2;
          if(!line.width || y<clip.top || y>=clip.bottom) continue;
          const x=(Math.max(line.left,clip.left)+Math.min(line.right,clip.right))/2;
          if(!el.contains(document.elementFromPoint(x,y))) covered.add(Math.round(y));
          visible.add(Math.round(y));
          const left=Math.max(line.left,box.left),right=Math.min(line.right,box.right);
          if(left<right && y>=box.top && y<box.bottom) covered.add(Math.round(y));
        }
      }
    }
    result[name]=[covered.size,visible.size];
  }
  return result;
}
const paint = p=>p.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
async function reviewTabPill(p, tab, shot, width) {
  const pill=tab.locator("..");
  await p.mouse.move(0,0);
  const bounds=await pill.boundingBox(), before=await pill.screenshot();
  await tab.hover();
  const after=await pill.screenshot();
  const pixels=await p.evaluate(async encoded=>{
    const images=await Promise.all(encoded.map(async value=>{
      const bytes=Uint8Array.from(atob(value),c=>c.charCodeAt(0));
      const bitmap=await createImageBitmap(new Blob([bytes],{type:"image/png"}));
      const canvas=new OffscreenCanvas(bitmap.width,bitmap.height), ctx=canvas.getContext("2d");
      ctx.drawImage(bitmap,0,0);bitmap.close();
      return ctx.getImageData(0,0,canvas.width,canvas.height);
    }));
    const delta=(x,y)=>{
      const pos=4*(Math.floor(x)+Math.floor(y)*images[0].width);
      return Math.max(...[0,1,2].map(i=>Math.abs(images[0].data[pos+i]-images[1].data[pos+i])));
    };
    const {width:w,height:h}=images[0];
    // Both ends of the pill should fill, not just the rectangular title button.
    return {title:delta(w*.35,3),closeEnd:delta(w*.88,h*.25),corners:[delta(1,1),delta(w-2,1)]};
  },[before,after].map(buf=>buf.toString("base64")));
  check(width+" hover paints one rounded article tab",pixels.title>3 && pixels.closeEnd>3 &&
    pixels.corners.every(n=>n<=2),pixels);
  assert.deepEqual(await pill.boundingBox(),bounds,"Hover must not move or resize the article tab");
  await expect(tab).toHaveAttribute("aria-selected","false");
  await shot(p,width+"-tab-hover");await p.mouse.move(0,0);
}
const preview="http://127.0.0.1:5253";
async function checkLiveAzure(browser, items) {
  const azure=items.filter(i=>i.publisher==="Microsoft Azure Blog");
  check("5253 has both Azure editions",azure.length===2,azure.map(i=>i.title));
  const c=await browser.newContext({viewport:{width:1280,height:900}});
  try {
    const external=[];
    await c.route("**/*",route=>{
      const q=route.request(),url=new URL(q.url());
      if(q.headers()["service-worker"]==="script") return route.abort();
      if(url.origin!==preview) external.push(url.origin);
      return url.origin===preview && ["GET","HEAD"].includes(q.method()) ? route.continue() : route.abort();
    });
    for(const i of azure) {
      const p=await c.newPage();
      const href=preview+"/?"+new URLSearchParams({item:i.id,version:i.versionId});
      await p.goto(href);
      await p.getByRole("heading",{name:i.title,exact:true,level:1}).waitFor();
      const offered=await p.getByRole("button",{name:"官网排版",exact:true}).isVisible();
      await p.goto(href+"&layout=publisher");
      const title=p.frameLocator("iframe.rs-publisher-frame").getByRole("heading",{name:i.title,level:1,exact:true});
      const visible=await title.waitFor({timeout:4000}).then(()=>true,e=>{if(e.name==="TimeoutError") return false; throw e;});
      let images=[];
      if(visible) images=await title.evaluate(async h=>{
        const imgs=[...h.ownerDocument.querySelectorAll("main img")];
        for(const i of imgs) { i.scrollIntoView({behavior:"instant"}); await i.decode().catch(()=>{}); }
        return imgs.map(i=>i.naturalWidth);
      });
      check("5253 actual publisher Reader: "+i.title,offered && visible && images.length>0 && images.every(Boolean),{offered,visible,images});
      await p.close();
    }
    check("5253 Azure no external loading",!external.length,external);
  } finally {await c.close();}
}
async function main() {
  fs.mkdirSync(output, {recursive:true});
  const home = fs.mkdtempSync(path.join(output, ".copy-"));
  const child = spawn(python, ["-B", "-c", prepare, build], {cwd: root, env: {
    HOME:home, PATH:"/opt/homebrew/bin:/usr/bin:/bin", PYTHONPATH:["src", "scripts", path.join(build,"python-deps")].join(":")
  }, stdio:["ignore","pipe","inherit"]});
  const ended = once(child,"exit");
  let browser;
  try {
    const lines = readline.createInterface({input:child.stdout});
    const [port] = await Promise.race([once(lines,"line"),ended.then(() => {throw Error("Private server did not start");})]);
    assert.match(port,/^\d+$/);
    assert.ok(![5251,5252,5253,5254].includes(+port));
    const origin = "http://127.0.0.1:" + port;
    const identity = await fingerprint(origin);
    assert.deepEqual(identity,await fingerprint("http://127.0.0.1:5253"));
    console.log("Compiled identity",identity);
    const capture = process.argv.includes("--screenshots") ? fs.mkdtempSync(path.join(output,"review-"+identity[0][1].slice(0,10)+"-")) : null;
    const shot = (p,name) => capture && p.screenshot({path:path.join(capture,name+".png")});
    const stream = async () => (await fetch(origin+api)).json();
    const data = await stream();
    const served = await (await fetch("http://127.0.0.1:5253"+api)).json();
    for(const i of data.items.filter(i=>["OpenAI Developers","Microsoft Azure Blog"].includes(i.publisher))) {
      const live=served.items.find(j=>j.id===i.id && j.versionId===i.versionId);
      check("live and copy both expose saved layout: "+i.title,!!live?.publisherPresentation?.snapshotUrl && !!i.publisherPresentation?.snapshotUrl,
        {live:!!live?.publisherPresentation?.snapshotUrl,copy:!!i.publisherPresentation?.snapshotUrl});
    }
    const doc = data.items.find(i => i.publisher === "OpenAI Developers");
    const report = data.items.find(i => i.kind === "report");
    const external=[], denied=[], errors=[], bad=[];
    browser = await chromium.launch({channel:"chrome"});
    await checkLiveAzure(browser,served.items);
    for (const [width,height,theme,motion] of [[1920,1080,"light","no-preference"],[1440,900,"light","no-preference"],[1280,900,"light","no-preference"],[901,640,"light","no-preference"],[900,640,"light","no-preference"],[700,900,"light","no-preference"],[680,900,"dark","reduce"],[390,844,"light","no-preference"],[320,568,"dark","reduce"]]) {
      const c = await browser.newContext({viewport:{width,height},colorScheme:theme,reducedMotion:motion});
      try {
        await c.route("**/*",route => {
          const q=route.request(), u=new URL(q.url());
          if(q.headers()["service-worker"]==="script"){denied.push([width,"service worker",u.pathname]);return route.abort();}
          if (u.origin !== origin) {external.push([width,u.origin,q.resourceType()]); return route.abort();}
          if (["GET","HEAD"].includes(q.method())) return route.continue();
          if (q.method()==="POST" && u.pathname===api+"/highlights") {
            const body=q.postDataJSON();
            if(body?.op==="list" && Object.keys(body).length===3 &&
              data.items.some(i=>i.id===body.itemId && i.versionId===body.versionId)) return route.continue();
          }
          if (q.method()==="POST" && u.pathname===api+"/editorial/read") {
            const body=q.postDataJSON();
            if(body && Object.keys(body).length===2 && data.items.some(i=>["report","idea"].includes(i.kind) &&
              i.id===body.itemId && i.versionId===body.versionId)) return route.continue();
          }
          if (q.method()==="POST" && u.pathname===api+"/actions" && ["read","hand","reveal"].includes(q.postDataJSON()?.type)) return route.continue();
          denied.push([width,q.method(),u.pathname]); return route.abort();
        });
        const p = await c.newPage();
        await p.addInitScript(() => {
          window.reviewMotion = [];
          for (const event of ["animationstart","transitionstart"])
            document.addEventListener(event,e=>window.reviewMotion.push([e.type,e.animationName || e.propertyName]),true);
        });
        p.setDefaultTimeout(4000);
        p.on("pageerror", e => errors.push([width,e.message]));
        p.on("response", r => {if (r.status()>=400) bad.push([width,r.status(),new URL(r.url()).pathname]);});
        await p.goto(origin);
        const byItem = i => p.getByTestId("stream-item-"+i.id);
        const reader = p.getByTestId("stream-reader");
        const h1 = reader.getByRole("heading",{level:1});
        const choose = async i => {
          if (!await byItem(i).isVisible()) await p.getByRole("button",{name:"列表",exact:true}).click();
          await byItem(i).click();
          await h1.filter({hasText:i.title}).waitFor();
        };
        await byItem(doc).waitFor();
        await shot(p,width+"-entry");
        const views = p.getByRole("button",{name:"切换阅读视图"}).filter({visible:true});
        await views.click();
        const picker=p.getByRole("dialog",{name:"阅读视图"});
        const pickerBounds=await picker.boundingBox();
        check(width+" view selector fits",pickerBounds.x>=0 && pickerBounds.y>=0 &&
          pickerBounds.x+pickerBounds.width<=width+1 && pickerBounds.y+pickerBounds.height<=height+1,pickerBounds);
        await p.keyboard.press("Escape");
        check(width+" views keyboard returns",await views.evaluate(el=>el===document.activeElement),await focus(p));
        if (width===390) {
          await p.setViewportSize({width:568,height:320});
          await views.click();
          const landscape=await picker.boundingBox();
          await picker.getByRole("button",{name:"Idea",exact:true}).scrollIntoViewIfNeeded();
          check("landscape: last view choice reachable",landscape.y>=0 && landscape.y+landscape.height<=320 &&
            await picker.getByRole("button",{name:"Idea",exact:true}).evaluate(el=>{
              const b=el.getBoundingClientRect();return el.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2));
            }),landscape);
          await p.keyboard.press("Escape");
          await p.setViewportSize({width,height});
        }
        if(!await reader.isVisible()) {
          const old=(await stream()).state.readIds;
          const fromList=p.getByRole("navigation",{name:"阅读导航"}).getByTestId("stream-agent");
          if(await fromList.isVisible() && await fromList.isEnabled()) await fromList.click();
          else await p.keyboard.press("Control+k");
          await paint(p);
          const scope=p.locator(".colleague-source:visible");
          const source=await scope.allInnerTexts();
          const wrong=source.some(s=>data.items.some(i=>s.includes(i.title))) ||
            await p.getByText("正在共读",{exact:true}).filter({visible:true}).count()>0;
          const current=(await stream()).state.readIds;
          const librarySearch=await p.getByRole("search",{name:"查找阅读库文章"}).isVisible();
          const versionTools=await p.getByText("版本草稿与资料核对",{exact:true}).filter({visible:true}).count();
          check(width+" list does not imply a reading context",librarySearch && !wrong && !versionTools && !await reader.isVisible() && JSON.stringify(old)===JSON.stringify(current),{source,librarySearch,versionTools});
          await p.keyboard.press("Escape");
        }
        await choose(doc);
        await p.locator(".rs-source-cover").evaluate(img => img.decode());
        await shot(p,width+"-reading");
        const bar = await p.getByTestId("stream-actions").evaluate(el => {
          const tools = el.querySelector(".rs-tools"), reader = el.parentElement.querySelector(".rs-reader");
          const css = getComputedStyle(tools), bounds = el.getBoundingClientRect();
          return {shadow:css.boxShadow, radius:css.borderRadius, blur:getComputedStyle(el).backdropFilter,
            width:bounds.width, readerWidth:reader.getBoundingClientRect().width,
            overlaps:reader.getBoundingClientRect().bottom>bounds.top+1};
        });
        check(width+" one flat bar outside the article",bar.shadow==="none" && bar.radius==="0px" &&
          bar.blur==="none" && !bar.overlaps && Math.abs(bar.width-bar.readerWidth)<=1,bar);
        await expect(p.getByRole("searchbox")).toHaveCount(0);
        if (width===390 || width===1440) {
          const active = p.getByTestId("stream-actions").getByTestId("stream-outline");
          await active.click();
          const graph = p.getByRole("tab",{name:"关系图",exact:true});
          await graph.click();
          await expect(graph).toHaveAttribute("aria-selected","true");
          const chrome = await p.evaluate(() => {
            const panel = document.querySelector(".rs-inspector,.rs-sheet");
            return {filter:getComputedStyle(panel).backdropFilter,
              animations:panel.getAnimations({subtree:true}).length,
              radius:getComputedStyle(document.querySelector(".rs-tools button")).borderRadius};
          });
          check(width+" static panel tabs and rounded-rectangle buttons",
            chrome.filter==="none" && chrome.animations===0 && chrome.radius==="8px",chrome);
          await shot(p,width+"-graph");
          await p.keyboard.press("Escape");
          await expect(active).toBeFocused();
        }
        const measure = () => reader.evaluate(el => ({
          title:el.querySelector("h1").textContent, scroll:el.scrollTop, width:Math.round(el.querySelector("h1").getBoundingClientRect().width),
          over:Math.max(el.scrollWidth-el.clientWidth, document.documentElement.scrollWidth-innerWidth)
        }));
        const initial = await measure();
        check(width+" reader fits",initial.over<=1,initial);
        const gear = p.getByRole("button",{name:"设置",exact:true});
        await gear.focus(); await p.keyboard.press("Enter");
        const dialog = p.getByRole("dialog",{name:"设置"});
        await dialog.waitFor();
        await shot(p,width+"-settings");
        const first = await focus(p);
        await p.keyboard.press("Tab");
        check(width+" settings keyboard reaches options",await dialog.evaluate(d=>d.contains(document.activeElement)),await focus(p));
        const direction=dialog.getByRole("region",{name:"外观",exact:true}).getByRole("group",{name:"布局方向",exact:true});
        const hand=direction.getByRole("radio",{name:"Left",exact:true});
        await hand.click();
        await p.waitForFunction(() => document.querySelector(".rs-app")?.dataset.hand==="left");
        await expect(hand).toBeChecked();
        await direction.getByRole("radio",{name:"Right",exact:true}).click();
        await p.waitForFunction(() => document.querySelector(".rs-app")?.dataset.hand==="right");
        await paint(p);
        const afterHand=await focus(p);
        await p.keyboard.press("Escape");
        await dialog.waitFor({state:"hidden"});
        const stillOpen=await dialog.isVisible();
        check(width+" Escape after changing hand",!stillOpen && await gear.evaluate(e=>e===document.activeElement),{first,afterHand,stillOpen,afterEscape:await focus(p)});
        if(stillOpen) await dialog.getByRole("button",{name:"关闭设置"}).click();
        const agent=p.getByTestId("stream-actions").getByTestId("stream-agent");
        const listState=()=>p.getByTestId("stream-list").evaluate(el=>({
          visible:!!el.getBoundingClientRect().width,scroll:el.querySelector(".rs-list-scroll").scrollTop,
          current:el.querySelector(".rs-row[aria-current=true]")?.dataset.testid,
          rows:[...el.querySelectorAll(".rs-row")].map(e=>e.dataset.testid)
        }));
        const beforeList=await listState();
        await agent.focus(); await p.keyboard.press("Control+k");
        const panel=p.getByRole("dialog",{name:"Ion 工作窗",exact:true});
        await panel.waitFor();
        await expect(panel.getByRole("searchbox",{name:/与 Ion 共读|找回文章/})).toBeFocused();
        const identity = await panel.getByRole("heading",{name:"Ion",exact:true}).boundingBox();
        const ionFrame = await panel.boundingBox();
        check(width+" Ion identity centered",Math.abs(identity.x+identity.width/2-ionFrame.x-ionFrame.width/2)<2,identity);
        await shot(p,width+"-colleague");
        console.log(width,"colleague",await focus(p),await measure(),(await panel.innerText()).slice(0,250));
        {
          const top=await panel.evaluate(coveredLines);
          check(width+" dock inside workspace, below article and above footer",top.inView && top.bottom,top);
          if(width>900) {
            await expect(byItem(doc)).toBeInViewport();
            const rowHit=await byItem(doc).evaluate(row=>{
              const r=row.getBoundingClientRect();
              return row.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
            });
            check(width+" stream stays visible and reachable while Ion is open",rowHit && (await listState()).current===beforeList.current,beforeList);
          }
          check(width+" title unobstructed",top.title[1]>0 && !top.title[0],top);
          await reader.evaluate(el=>{el.scrollTop=650;});
          const mid=await panel.evaluate(coveredLines);
          await shot(p,width+"-colleague-mid");
          check(width+" paragraph unobstructed",mid.body[1]>=2 && !mid.body[0],mid);
          if(width===320) {
            await p.setViewportSize({width,height:330});
            await shot(p,"320-short-viewport");
            const short=await panel.evaluate(panel =>
              [...panel.querySelectorAll("#rs-recall-input,.ion-send,header button")].map(el=>{
                const b=el.getBoundingClientRect();
                return [el.ariaLabel || el.id, el.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2))];
              }));
            const clipped=await panel.evaluate(coveredLines);
            check("320x330 viewport: close, composer and send remain reachable",short.length>=3 &&
              short.every(([,hit])=>hit) && clipped.bottom && clipped.inView,{short,clipped});
            await p.setViewportSize({width,height});
          }
        }
        await p.keyboard.press("Escape");
        await paint(p);
        check(width+" colleague focus return",await agent.evaluate(e=>e===document.activeElement),await focus(p));
        const afterList=await listState();
        if(width>900) check(width+" restore list",afterList.visible && afterList.current===beforeList.current && Math.abs(beforeList.scroll-afterList.scroll)<=2 && JSON.stringify(afterList.rows)===JSON.stringify(beforeList.rows),{beforeList,afterList});
        const start=await reader.evaluate(el => (el.scrollTop=650,el.scrollTop));
        await choose(report); await choose(doc);
        const end=await measure();
        check(width+" list A-B-A resumes",start>=600 && Math.abs(end.scroll-start)<=2 && new URL(p.url()).searchParams.get("version")===doc.versionId,{start,end});
        const tabStart=await reader.evaluate(el=>(el.scrollTop=850,el.scrollTop));
        const tabFor=i=>p.getByRole("tab",{name:i.title+"（"+i.versionId+"）",exact:true});
        if(width>900) await reviewTabPill(p,tabFor(report),shot,width);
        await tabFor(report).click(); await h1.filter({hasText:report.title}).waitFor();
        await tabFor(doc).click(); await h1.filter({hasText:doc.title}).waitFor();
        await paint(p);
        const tabEnd=await measure();
        check(width+" reader tabs A-B-A resume",tabStart>=800 && Math.abs(tabEnd.scroll-tabStart)<=2 && new URL(p.url()).searchParams.get("version")===doc.versionId,{tabStart,tabEnd});
        await tabFor(doc).press("ArrowRight");
        await expect(tabFor(report)).toBeFocused();await expect(tabFor(report)).toHaveAttribute("aria-selected","true");
        await h1.filter({hasText:report.title}).waitFor();
        const ring=await tabFor(report).evaluate(b=>{
          const s=getComputedStyle(b);
          return b.matches(":focus-visible") && s.outlineStyle!=="none" && parseFloat(s.outlineWidth)>0;
        });
        check(width+" keyboard-selected article has a visible focus ring",ring,await focus(p));
        await shot(p,width+"-tab-focus");
        await tabFor(report).press("ArrowLeft");await expect(tabFor(doc)).toBeFocused();
        await h1.filter({hasText:doc.title}).waitFor();
        if(width===390 || width===1440) {
          const tabList=p.getByRole("tablist",{name:"打开的文章"});
          await tabFor(report).click();
          await tabList.getByRole("button",{name:"固定标签："+report.title,exact:true}).click();
          await expect(tabList.getByRole("tab").first()).toHaveAccessibleName(report.title+"（"+report.versionId+"）");
          await expect(tabFor(report).locator("img,.rs-avatar")).toBeVisible();
          check(width+" pinned tab uses the compact left slot",await tabFor(report).evaluate(e=>
            e.closest(".rs-tab").dataset.pinned==="true" && !e.querySelector(".rs-tab-title")));
          await tabFor(doc).click();
          await h1.filter({hasText:doc.title}).waitFor();
          await expect(tabFor(report)).toBeInViewport({ratio:0.95});
          await expect(tabFor(doc)).toBeInViewport({ratio:0.95});
          await shot(p,width+"-pinned-tabs");
          await p.reload();
          await expect(tabList.getByRole("tab").first()).toHaveAccessibleName(report.title+"（"+report.versionId+"）");
          await tabFor(report).click();
          await tabList.getByRole("button",{name:"取消固定标签："+report.title,exact:true}).click();
          await expect(tabFor(report)).toHaveAttribute("aria-selected","true");
          await tabFor(doc).click();
          await h1.filter({hasText:doc.title}).waitFor();
        }
        if(motion==="reduce") {
          const events=await p.evaluate(()=>window.reviewMotion);
          check(width+" reduced spatial motion", !events.some(([,name])=>/transform|scale|translate|height|slide/.test(name)),events.slice(0,20));
        }
        if(width===1440) {
          await reader.evaluate(el=>{el.scrollTop=650;});
          const before=await measure(), old=await stream(), beforeUrl=p.url();
          const pending=old.items.map(i=>i.id).filter(id=>!old.state.revealedIds.includes(id)).sort();
          assert.ok(pending.length,"Arrival review needs unrevealed editions");
          const arrival=p.getByTestId("stream-arrivals");
          await shot(p,"before-arrival");
          const readActions=[];
          const watchRead=q=>{
            if(q.method()==="POST" && q.url()===origin+api+"/actions" && q.postDataJSON()?.type==="read")
              readActions.push(q.postDataJSON().itemId);
          };
          p.on("request",watchRead);
          await arrival.focus(); await p.keyboard.press("Enter");
          await p.waitForFunction(n => document.querySelectorAll(".rs-row").length>n,old.state.revealedIds.length);
          const after=await measure(), current=await stream();
          const added=current.state.revealedIds.filter(id=>!old.state.revealedIds.includes(id)).sort();
          const readBefore=[...new Set(old.state.readIds)].sort(),readAfter=[...new Set(current.state.readIds)].sort();
          await shot(p,"after-arrival");
          p.off("request",watchRead);
          check("reveal does not open or read a new item",p.url()===beforeUrl && before.title===after.title &&
            Math.abs(before.scroll-after.scroll)<=2 && JSON.stringify(added)===JSON.stringify(pending) &&
            !readActions.length && JSON.stringify(readBefore)===JSON.stringify(readAfter),{before,after,added,readBefore,readAfter,readActions,focus:await focus(p)});
        }
        for(const item of data.items.filter(i=>["OpenAI Developers","Microsoft Azure Blog"].includes(i.publisher))) {
          if(!item.publisherPresentation?.snapshotUrl) {
            await p.goto(origin+"/?"+new URLSearchParams({item:item.id,version:item.versionId}));
            await h1.filter({hasText:item.title}).waitFor();
            check(width+" saved publisher view "+item.title,await p.getByRole("button",{name:"官网排版",exact:true}).isVisible(),"missing published layout route in edition");
            continue;
          }
          await p.goto(origin+"/?"+new URLSearchParams({item:item.id,version:item.versionId,layout:"publisher"}));
          const docFrame=p.frameLocator("iframe.rs-publisher-frame");
          const title=docFrame.locator("h1").filter({hasText:item.title});
          await title.waitFor();
          const metrics=await title.evaluate(async el=>{
            const d=el.ownerDocument;
            const imgs=[...d.querySelectorAll("main img")].filter(i=>i.currentSrc||i.getAttribute("src"));
            for(const i of imgs) { i.scrollIntoView({behavior:"instant"}); await i.decode().catch(()=>{}); }
            d.defaultView.scrollTo({top:0,behavior:"instant"});
            return {images:imgs.length,broken:imgs.filter(i=>!i.naturalWidth).length,over:d.documentElement.scrollWidth-d.documentElement.clientWidth};
          });
          check(width+" saved layout "+item.publisher,!metrics.broken && metrics.images>0 && metrics.over<=1,metrics);
          if(item===doc) await shot(p,width+"-publisher");
        }
        if(width===320 || width===1440) {
          for(const item of data.items.filter(i=>i.focusedMedia)) {
            await p.goto(origin+"/?"+new URLSearchParams({item:item.id,version:item.versionId}));
            await h1.filter({hasText:item.title}).waitFor();
            const media=await reader.evaluate(async el=>{
              const imgs=[...el.querySelectorAll("img")];
              for(const img of imgs) { img.scrollIntoView({behavior:"instant"}); await img.decode().catch(()=>{}); }
              const wide=[...el.querySelectorAll("figure,table,pre")].filter(e=>e.getBoundingClientRect().right>el.getBoundingClientRect().right+1);
              return {images:imgs.length,broken:imgs.filter(i=>!i.naturalWidth).length,overflow:el.scrollWidth-el.clientWidth,wide:wide.length};
            });
            check(width+" focused media "+item.title,!media.broken && media.overflow<=1,media);
          }
        }
        assert.equal(c.serviceWorkers().length,0);
      } finally {await c.close();}
    }
    check("no external requests or unexpected writes/errors",![...external,...denied,...errors,...bad].length,{external,denied,errors,bad});
    assert.deepEqual(identity,await fingerprint("http://127.0.0.1:5253"),"Live assets changed during comparison");
    console.log(capture ? "Screenshots: "+capture : "Metrics only; no screenshots written.",stateFailures.length+" failures");
    if(stateFailures.length) process.exitCode=1;
  } finally {
    if(browser) await browser.close();
    child.kill("SIGTERM");
    await ended;
    fs.rmSync(home,{force:true,recursive:true});
  }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
