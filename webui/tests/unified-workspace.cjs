// Explicitly opt in to writes only on the caller's isolated acceptance copy.
const {chromium, expect} = require("@playwright/test");
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const base = new URL(process.argv[2]), root = fs.realpathSync(process.argv[3]);
assert.equal(base.hostname,"127.0.0.1");
assert.ok(root.includes("/artifacts/runs/") && root.endsWith("/acceptance"));
const output = path.join(path.dirname(root),"unified-browser");
const api = "/api/v1/workbench", id = "norm_wb_e97319d8730a2e8019549014";
async function main() {
  const caps = await (await fetch(new URL(api+"/workpad/capabilities",base))).json();
  assert.equal(caps.workspaceId,createHash("sha256").update(root).digest("hex").slice(0,24));
  fs.mkdirSync(output,{recursive:true});
  const browser = await chromium.launch({channel:"chrome"});
  const errors=[];
  try {
    for (const width of [320,700,980,1024,1440]) for(const dark of [false,true]) for(const zh of [false,true]) {
      const page = await browser.newPage({viewport:{width,height:820},colorScheme:dark?"dark":"light",reducedMotion:"reduce"});
      page.on("pageerror",e=>errors.push(e.message));
      if(zh) await page.addInitScript(()=>localStorage.setItem("orbi:reading-language","zh"));
      await page.goto(new URL("?event="+id,base).href);
      const article=page.getByRole("article",{name:"Article body"}), btn=name=>page.getByRole("button",{name,exact:true});
      await expect(article).toHaveAttribute("data-reading-ready","true");
      const version=await article.getAttribute("data-reader-version");
      assert.equal(await article.evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);
      await article.evaluate(el=>{el.scrollTop=400;});
      await btn("Local Graph").click();
      await expect(page.getByText("No stored relations")).toBeVisible();
      await page.keyboard.press("Escape");
      assert.equal(await article.evaluate(el=>el.scrollTop),400);
      if(width<=980) await btn(zh?"返回动态":"Back to Stream").click();
      const first=page.locator('[data-stream-entry="'+id+'"] .item-select');
      if(width<=980) await expect(first).toBeFocused();
      await page.locator('[data-stream-entry]:not([data-stream-entry="'+id+'"]) .item-select').first().click();
      await expect(article).not.toHaveAttribute("data-reader-version",version);
      if(width<=980) await btn(zh?"返回动态":"Back to Stream").click();
      await first.click(); await expect(article).toHaveAttribute("data-reading-ready","true");
      await expect(article).toHaveAttribute("data-reader-version",version);
      await expect.poll(()=>article.evaluate(el=>el.scrollTop)).toBe(400);
      await btn(zh?"打开研究列表":"Open research desk").click();
      await expect(btn(zh?"为当前文章写研究笺":"Write note on current article")).toBeEnabled();
      await page.keyboard.press("Escape");
      if(zh && dark && [320,700,1440].includes(width)) await page.screenshot({path:path.join(output,`${width}-dark-zh.png`)});
      await page.close();
    }
    const page=await browser.newPage({viewport:{width:1440,height:900}});
    const btn=name=>page.getByRole("button",{name,exact:true});
    await page.goto(new URL("?event="+id,base).href);
    await expect(page.getByRole("article",{name:"Article body"})).toHaveAttribute("data-reading-ready","true");
    await btn("Open research desk").click(); await btn("Write note on current article").click();
    const title="Acceptance "+Date.now();
    await page.getByLabel("Title",{exact:true}).fill(title);
    await page.getByLabel("Private reading note").fill("Isolated UI acceptance.");
    await btn("Save revision").click(); await expect(page.getByText("Private draft · v1")).toBeVisible();
    await btn("Edit note").click(); await page.getByLabel("Private reading note").fill("Second revision.");
    await btn("Save revision").click(); await expect(page.getByText("Private draft · v2")).toBeVisible();
    await page.reload(); await btn("Open research desk").click(); await btn(title+" · v2").click();
    await expect(page.getByText("Second revision.",{exact:true})).toBeVisible();
    await page.locator(".research-desk .desk-row").first().click();
    await expect(btn("Back to note")).toBeVisible(); await expect(page.locator(".research-desk .prose p").first()).toBeVisible();
    await page.keyboard.press("Escape");
    // Synthetic arrival injected only into this browser response; never stored.
    await page.route("**/timeline?**",async route=>{
      const real=await route.fetch(), data=await real.json();
      data.items.unshift({...data.items[0],id:"test-transient",title:"Isolated UI arrival"});data.total++;
      await route.fulfill({response:real,json:data});
    });
    await btn("Check stored updates").click(); await expect(btn("Show 1 new")).toBeVisible();
    await expect(btn("Isolated UI arrival")).toHaveCount(0);
    await btn("Show 1 new").click(); await expect(btn("Isolated UI arrival")).toBeVisible();
    await expect(page.getByRole("heading",{level:1,name:/The sleep framework/})).toBeVisible();
    await page.unroute("**/timeline?**");
    let notesReads=0;
    await page.route("**/workpad/capabilities",r=>r.fulfill({status:404,json:{}}));
    await page.route("**/workpad/notes",r=>{notesReads++;return r.abort();});
    await page.reload();await btn("Open research desk").click();
    await expect(btn("Write note on current article")).toHaveCount(0);
    assert.equal(notesReads,0);assert.deepEqual(errors,[]);
    console.log("20 width/theme/language combinations; A/B/A, empty graph, note revision and exact citation, staged arrival, permission-off checks passed");
  }finally{await browser.close();}
}
main().catch(err=>{console.error(err);process.exitCode=1;});
