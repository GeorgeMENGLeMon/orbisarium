// Real metered smoke on the isolated paid Demo only. Requires explicit opt-in.
const assert = require("node:assert/strict");
const { chromium, expect } = require("@playwright/test");

const origin = "http://127.0.0.1:5258";
const api = origin + "/api/v1/workbench/reading-stream";

async function run() {
  assert.ok(process.argv.includes("--paid"), "Use --paid for the two authorized model calls.");
  const data = await (await fetch(api)).json();
  assert.equal(data.assistedSearchProvider,"openai");
  const idea = data.items.find(item => item.kind === "idea");
  const original = data.items.find(item => item.kind === "original" && data.state.revealedIds.includes(item.id));
  assert.ok(idea && original);
  const browser = await chromium.launch({channel:"chrome"});
  try {
    const page = await browser.newPage({viewport:{width:1514,height:900},colorScheme:"dark",timezoneId:"Asia/Shanghai"});
    let calls = 0;
    await page.route(/^https?:/,route => {
      const url = route.request().url();
      if (new URL(url).origin !== origin || ["/tools/agent","/tools/answer","/tools/synthesize"].some(path => url === api + path)) return route.abort();
      if (url === api + "/tools/converse" && ++calls > 2) return route.abort();
      return route.continue();
    });
    await page.goto(origin + "/?" + new URLSearchParams({item:idea.id,version:idea.versionId}));
    await expect(page.getByRole("heading",{name:idea.title,exact:true})).toBeVisible();
    await page.getByTestId("stream-agent").click();
    const send = async query => {
      const pending = page.waitForResponse(r => r.url() === api + "/tools/converse",{timeout:45_000});
      await page.getByRole("searchbox").fill(query);
      await page.getByTestId("stream-recall-submit").click();
      const res = await pending;
      const reply = await res.json();
      assert.equal(res.status(),200,JSON.stringify(reply));
      return {reply, wire:res.request().postDataJSON()};
    };
    await page.getByRole("button",{name:"开启 OpenAI 对话",exact:true}).click();
    assert.equal(calls,0);
    const question = "我刚开始读这个 Idea。它打算用什么对照来检验自己的想法？";
    const first = await send(question);
    assert.equal(first.reply.kind,"grounded",JSON.stringify(first.reply));
    assert.equal(first.reply.documentKind,"idea");
    assert.equal(first.reply.active.versionId,idea.versionId);
    assert.match(first.reply.answer,/索引|公告|空白/);
    const second = await send("那什么结果会让我们即使更快，也放弃这个办法？");
    assert.equal(second.reply.kind,"grounded",JSON.stringify(second.reply));
    assert.equal(second.reply.active.versionId,idea.versionId);
    assert.deepEqual(second.wire.history,[{question,answer:first.reply.answer}]);
    assert.match(second.reply.answer,/反例|旧数|错误|误引|旧值/);
    for (const {reply} of [first,second])
      assert.ok(idea.sections.some(section => section.id === reply.citation.sectionId && section.body.includes(reply.citation.quote)));
    const transcript = page.getByTestId("ion-transcript");
    await expect(transcript).toContainText(first.reply.answer);
    await expect(transcript).toContainText(second.reply.answer);
    await transcript.getByRole("button",{name:"查看依据"}).last().click();
    await expect(page.getByTestId("reader-handoff-quote")).toHaveText(second.reply.citation.quote);
    await page.getByTestId("stream-item-" + original.id).click();
    await expect(page.getByRole("tab",{selected:true})).toHaveText(original.title);
    await expect(transcript).toContainText(second.reply.answer);
    assert.equal(calls,2);
    console.log(JSON.stringify([first.reply.answer,second.reply.answer]));
    console.log("Natural questions, same-edition history, exact Idea evidence and cross-tab transcript passed.");
  } finally {
    await browser.close();
  }
}
run().catch(error => {console.error(error); process.exitCode=1;});
