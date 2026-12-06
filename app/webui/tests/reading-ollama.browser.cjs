// Live checks against the isolated demo only. --paid opts into real metered requests.
const assert = require("node:assert/strict");
const { chromium, expect } = require("@playwright/test");

const paid = process.argv.includes("--paid");
const screenshot = process.argv.slice(2).find(arg => !arg.startsWith("--"));
const origin = "http://127.0.0.1:" + (paid ? 5257 : 5256);
const api = origin + "/api/v1/workbench/reading-stream";

async function run() {
  const view = await (await fetch(api)).json();
  assert.equal(view.assistedSearchProvider, paid ? "openai" : "ollama");
  const mit = view.items.find(item => item.publisher === "MIT News");
  assert.ok(mit && mit.sections.length > 1);
  const browser = await chromium.launch({channel:"chrome"});
  try {
    const page = await browser.newPage({viewport:{width:1514,height:900},colorScheme:"dark",timezoneId:"Asia/Shanghai"});
    await page.route(/^https?:/,route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
    const id = name => page.getByTestId("stream-" + name);
    const enabled = async () => {
      await page.getByRole("button",{name:"Composer options"}).click();
      await page.getByRole("button",{name:/操作/}).click();
      const picker = page.getByRole("combobox",{name:"检索模式"});
      await expect(picker).toHaveValue("local");
    await picker.selectOption(paid ? "openai" : "ollama");
    };
    const submit = async query => {
      await page.getByRole("searchbox").fill(query);
      await id("recall-submit").click();
    };
    const modelReply = () => page.waitForResponse(res => res.url() === api + "/tools/agent", {timeout:80_000});
    await page.goto(origin);
    const prior = await page.getByRole("tab",{selected:true}).textContent();
    await id("agent").click();
    await enabled();
    const lookup = modelReply();
    await submit("帮我打开 " + mit.title);
    const reply = await lookup;
    const body = await reply.json();
    assert.equal(reply.status(),200,JSON.stringify(body));
    assert.equal(body.intent?.versionId,mit.versionId,JSON.stringify(body));
    await expect(page.getByRole("tab",{selected:true})).toHaveText(mit.title);
    assert.notEqual(prior,mit.title);
    await expect(page.getByRole("tab",{name:prior})).toBeVisible();
    await expect(id("recall-response")).toContainText(paid ? "OpenAI 检索" : "本机模型");

    if (paid) {
      const answer = page.waitForResponse(res => res.url() === api + "/tools/answer", {timeout:60_000});
      await submit("根据原文：Workspace Models 在机器人抓放立方体的实验中，成功率是多少？");
      const response = await answer;
      const cited = await response.json();
      assert.equal(response.status(),200,JSON.stringify(cited));
      assert.equal(cited.status,"answered",JSON.stringify(cited));
      assert.equal(cited.active.versionId,mit.versionId);
      assert.match(cited.answer,/92/);
      assert.ok(mit.sections.some(s => s.id === cited.citation.sectionId && s.body.includes(cited.citation.quote)));
      await expect(page.getByTestId("recall-grounded-answer")).toContainText("92");
      if (screenshot) await page.screenshot({path:screenshot});
      await page.getByRole("button",{name:"定位原文依据"}).click();
      await expect(page.locator("mark.rs-citation").or(page.locator("mark").filter({hasText:/92 percent/})).first()).toBeVisible();
    } else {
      if (screenshot) await page.screenshot({path:screenshot});
      await submit("这篇文章有哪些章节？");
      await expect(page.getByTestId("recall-article-outline")).toContainText(mit.sections[1].heading);
      await enabled();
      const miss = modelReply();
      await submit("打开 1990-01-01 发布的 MIT News 文章");
      assert.equal((await (await miss).json()).search?.status,"not_found");
      await expect(page.getByRole("tab",{selected:true})).toHaveText(mit.title);
    }

    // Seed the real, reviewed Library preset only in this isolated preview.
    const {profiles} = await (await page.request.get(api + "/library")).json();
    let lilian = profiles.find(profile => profile.id === "person_lilian_weng");
    if (!lilian) {
      const {token} = await (await page.request.get(origin + "/api/v1/workbench/session")).json();
      const res = await page.request.post(api + "/library", {headers:{origin,"x-workbench-token":token},
        data:{candidateId:"person_lilian_weng"}});
      assert.equal(res.status(),200,await res.text());
      lilian = await res.json();
    }
    await submit("找 Lilian Weng 的档案");
    await expect(id("recall-response")).toContainText(lilian.activity[0].title);
    await page.getByRole("button",{name:"打开 Lilian Weng 的档案"}).click();
    await expect(page.getByRole("heading",{name:"Lilian Weng",exact:true})).toBeVisible();
    await expect(page.getByRole("link",{name:"Google Scholar",exact:true})).toBeVisible();
    if (screenshot) await page.screenshot({path:screenshot.replace(/\.png$/, "-library.png")});
    await page.getByRole("button",{name:"Close Library"}).click();
    await expect(page.getByRole("tab",{selected:true})).toHaveText(mit.title);
    console.log(paid ? "Paid model, exact-version tab, cited source answer, and Library profile passed."
      : "Actual local inference, exact-version tab, outline, no match, and Library profile passed.");
  } finally {
    await browser.close();
  }
}
run().catch(error => {console.error(error); process.exitCode=1;});
