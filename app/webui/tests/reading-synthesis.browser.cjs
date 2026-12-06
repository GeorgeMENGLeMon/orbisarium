// Live isolated smoke. Requires an explicit opt-in; exactly one model request.
const assert = require("node:assert/strict");
const { chromium, expect } = require("@playwright/test");

const origin = "http://127.0.0.1:5258";
const api = origin + "/api/v1/workbench/reading-stream";

async function run() {
  assert.ok(process.argv.includes("--paid"), "Pass --paid to run the metered isolated smoke.");
  const screenshot = process.argv.slice(2).find(arg => !arg.startsWith("--"));
  const view = await (await fetch(api)).json();
  assert.equal(view.assistedSearchProvider, "openai");
  const link = view.graph.edges.find(edge => edge.kind === "source_link");
  const report = view.items.find(item => item.id === link?.source && item.publisher === "MIT News");
  const paper = view.items.find(item => item.id === link?.target && item.url.endsWith("2609.20820v3"));
  assert.ok(report && paper && link.citation.versionId === report.versionId);
  const browser = await chromium.launch({channel:"chrome"});
  try {
    const page = await browser.newPage({viewport:{width:1514,height:900},colorScheme:"dark",timezoneId:"Asia/Shanghai"});
    let calls = 0;
    await page.route(/^https?:/,route => {
      const url = route.request().url();
      if (new URL(url).origin !== origin || ["/tools/agent","/tools/answer"].some(path => url === api + path)) return route.abort();
      if (url === api + "/tools/synthesize" && ++calls > 1) return route.abort();
      return route.continue();
    });
    await page.goto(origin + "/?" + new URLSearchParams({item:report.id,version:report.versionId}));
    await expect(page.getByRole("heading",{name:report.title,exact:true})).toBeVisible();
    await page.getByTestId("stream-agent").click();
    const options = page.getByRole("button",{name:"Composer options"});
    await options.click();
    await page.getByRole("button",{name:/操作/}).click();
    await page.getByRole("combobox",{name:"检索模式"}).selectOption("openai");
    await options.click();
    await page.getByRole("button",{name:/操作/}).click();
    await page.getByRole("button",{name:"跨文章综合",exact:true}).click();
    const prompt = page.getByRole("searchbox");
    await expect(prompt).toHaveValue(/^综合这篇报道和它引用的论文/);
    await prompt.fill("综合这篇报道和它引用的论文：分别说明各自提供的数字，核对约 92% 与 91.5% 的统计口径，能不能把两者当作独立验证？");
    const pending = page.waitForResponse(res => res.url() === api + "/tools/synthesize", {timeout:45_000});
    await page.getByTestId("stream-recall-submit").click();
    const response = await pending;
    const result = await response.json();
    assert.equal(response.status(),200,JSON.stringify(result));
    assert.equal(result.status,"synthesized",JSON.stringify(result));
    const [a,b,c] = result.claims;
    assert.match(a.text,/92/);
    assert.match(b.text,/91\.5/);
    assert.match(b.text,/四项|4\s*项|跨任务|四个/);
    assert.match(c.text,/口径|跨任务|平均|单项/);
    assert.deepEqual(c.citations.map(ref => ref.versionId),[report.versionId,paper.versionId]);
    const panel = page.getByTestId("ion-synthesis");
    await expect(panel).toContainText("不能算作独立复现");
    await expect(panel.getByRole("button",{name:"论文原文",exact:true})).toHaveCount(2);
    if (screenshot) await page.screenshot({path:screenshot});
    for (const [claim, refs] of [[a,a.citations],[b,b.citations],[c,c.citations]]) {
      const label = {report_fact:"报道所述",paper_fact:"论文所述",inference:"联合推断"}[claim.kind];
      for (const ref of refs) {
        const item = view.items.find(i => i.id === ref.itemId && i.versionId === ref.versionId);
        assert.ok(item?.sections.some(s => s.id === ref.sectionId && s.body.includes(ref.quote)));
        await panel.getByRole("region",{name:label}).getByRole("button",{name:ref.source === "report" ? "报道原文" : "论文原文"}).click();
        await expect(page.getByRole("tab",{selected:true})).toHaveText(item.title);
        assert.equal(new URL(page.url()).searchParams.get("version"),ref.versionId);
        assert.equal(new URL(page.url()).hash,"#" + ref.sectionId);
        await expect(page.getByTestId("reader-handoff-quote")).toHaveText(ref.quote);
        await expect(panel).toBeVisible();
      }
    }
    await expect(page.getByRole("tab",{name:report.title})).toBeVisible();
    assert.equal(calls,1);
    if (screenshot) await page.screenshot({path:screenshot.replace(/\.png$/, "-citation.png")});
    console.log(JSON.stringify(result.claims.map(({kind,text,citations})=>({kind,text,sections:citations.map(c=>c.sectionId)}))));
    console.log("Exact two-source synthesis, four evidence jumps and one metered request passed.");
  } finally {
    await browser.close();
  }
}
run().catch(error => {console.error(error); process.exitCode=1;});
