const { chromium, expect } = require("@playwright/test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const base = new URL(process.argv[2] || "http://127.0.0.1:5213/");
const output = process.argv[3];
assert.equal(base.hostname, "127.0.0.1");
assert.ok(output, "Pass a local artifact directory");
const a = "norm_wb_e97319d8730a2e8019549014";
const title = /The sleep framework/;
const metrics = [], errors = [], unexpected = [];
const pos = r => r.evaluate(el => el.scrollTop);
async function main() {
  fs.mkdirSync(output, {recursive: true});
  const browser = await chromium.launch({channel:"chrome"});
  try {
    for (const theme of ["light","dark"]) for (const width of [320,390,700,900,1024,1440]) {
      const page = await browser.newPage({viewport:{width,height:820},colorScheme:theme,reducedMotion:"reduce"});
      page.on("pageerror", e => errors.push(e.message));
      await page.route("**/*", route => {
        if (new URL(route.request().url()).origin === base.origin) return route.continue();
        unexpected.push(route.request().url());return route.abort();
      });
      await page.goto(new URL("?event="+a,base).href);
      const body = page.getByRole("article", {name:"Article body"});
      await expect(body.getByRole("heading",{name:title,level:1})).toBeVisible();
      await expect(body).toHaveAttribute("data-reading-ready","true");
      await expect(body.locator("h1")).toHaveCount(1);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      const version = await body.getAttribute("data-reader-version");
      await body.evaluate(el=>{el.scrollTop=650;});
      assert.equal(await pos(body),650);
      await page.getByRole("button",{name:"Local Graph",exact:true}).click();
      const graph = page.getByRole("dialog",{name:"Local Graph"});
      await expect(graph.getByText("No stored relations")).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(page.getByRole("button",{name:"Local Graph",exact:true})).toBeFocused();
      assert.equal(await pos(body),650);
      await expect(body).toHaveAttribute("data-reader-version",version);
      if(width<=980) {
        await page.getByRole("button",{name:"Back to Stream",exact:true}).click();
        await expect(page.getByRole("button",{name:title})).toBeFocused();
      }
      await page.getByRole("button",{name:/Agentic Cheminformatics with Google Antigravity/}).click();
      await expect(body.getByRole("heading",{name:/Agentic Cheminformatics/})).toBeVisible();
      await expect(body).not.toHaveAttribute("data-reader-version",version);
      if(width<=980) await page.getByRole("button",{name:"Back to Stream",exact:true}).click();
      await page.getByRole("button",{name:title}).click();
      await expect(body.getByRole("heading",{name:title,level:1})).toBeVisible();
      await expect(body).toHaveAttribute("data-reading-ready","true");
      assert.equal(await pos(body),650,"A→B→A lost Reader position");
      if(width<=980) await page.getByRole("button",{name:"Back to Stream",exact:true}).click();
      await page.getByRole("button",{name:"Library",exact:true}).click();
      await page.getByRole("textbox",{name:"Search research Library"}).fill("ReAct");
      await page.getByRole("region",{name:"Matches",exact:true}).getByRole("button",{name:"ReAct",exact:true}).click();
      await page.getByRole("button",{name:"Relations",exact:true}).click();
      await expect(graph.locator("[data-edge-id]")).toHaveCount(1);
      const edge = graph.locator('[data-edge-id="relation_fixture_assertion_react_describes_method_r1"]');
      await edge.focus();await page.keyboard.press("Enter");
      const inspector = graph.getByRole("complementary",{name:"Relationship inspector"});
      await inspector.getByRole("button",{name:"Inspect evidence",exact:true}).click();
      await expect(inspector.getByRole("link",{name:"Open original source"})).toHaveAttribute("href","https://arxiv.org/abs/2210.03629v3");
      await expect(inspector.getByText("External primary source; not a captured local document version.")).toBeVisible();
      await page.screenshot({path:path.join(output,width+"-"+theme+"-evidence.png")});
      await graph.getByRole("button",{name:"Close graph"}).click();
      await page.getByRole("button",{name:"Stream",exact:true}).click();
      if(width<=980) await page.getByRole("button",{name:title}).click();
      await expect(body).toHaveAttribute("data-reader-version",version);
      assert.equal(await pos(body),650,"Library return lost Reader");
      await body.evaluate(el=>{el.scrollTop=0;});
      const geometry=await body.evaluate(el=>({
        width:el.querySelector("h1").clientWidth,
        overflow:el.scrollWidth-el.clientWidth,
        color:getComputedStyle(el.querySelector(".prose p")).color,
        background:getComputedStyle(el.closest("main")).backgroundColor,
      }));
      assert.ok(geometry.overflow<=1);
      if(width<=980) assert.ok(geometry.width>=Math.min(672,width-50),JSON.stringify({width,...geometry}));
      await page.screenshot({path:path.join(output,width+"-"+theme+"-reader.png")});
      metrics.push({viewportWidth:width,theme,version,...geometry,restoredPosition:650});
      await page.close();
    }
    assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);
    fs.writeFileSync(path.join(output,"validation.json"),JSON.stringify({metrics,errors,unexpected,realCrossArticleGraph:false},null,2));
    console.log(JSON.stringify({cases:metrics.length,metrics,errors,unexpected}));
  }finally{await browser.close();}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
