import { expect, test } from "@playwright/test";

test("versioned Reader and graph survive article switches and keyboard returns", async ({ page }) => {
  const compact = page.viewportSize()!.width <= 980;
  await page.goto("/");
  const body = page.getByRole("article", {name:"Article body"});
  const back = page.getByRole("button", {name:"Back to Stream",exact:true});
  await page.locator(".reader-document > h1").waitFor({state:"attached"});
  if(compact && await back.isVisible()) await back.click();
  const a = page.getByRole("button",{name:"测试资料 1: Research reading fixture",exact:true});
  await a.click();
  await expect(body.getByRole("heading",{name:"测试资料 1: Research reading fixture"})).toBeVisible();
  const version = await body.getAttribute("data-reader-version");
  await body.evaluate(el=>{el.scrollTop=400;});
  const anchor=()=>body.evaluate(el=>{
    const top=el.getBoundingClientRect().top;
    const block=[...el.querySelectorAll<HTMLElement>("[data-annotation-block]")].find(b=>b.getBoundingClientRect().bottom>top);
    return {id:block!.dataset.annotationBlock,offset:block!.getBoundingClientRect().top-top};
  });
  const originalAnchor=await anchor();
  await page.getByRole("button",{name:"Local Graph",exact:true}).press("Enter");
  const graph=page.getByRole("dialog",{name:"Local Graph"});
  await expect(graph.getByText("No stored relations")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button",{name:"Local Graph",exact:true})).toBeFocused();
  expect(await body.evaluate(el=>el.scrollTop)).toBe(400);
  if(compact){await back.press("Enter");await expect(a).toBeFocused();}
  await page.getByRole("button",{name:"测试资料 2: Research reading fixture",exact:true}).click();
  await expect(body).not.toHaveAttribute("data-reader-version",version!);
  if(compact)await back.click();
  await a.click();
  await expect(body).toHaveAttribute("data-reader-version",version!);
  // Closing an auxiliary panel can reflow the article at 1024px. The same
  // semantic line and relative offset are authoritative, not old pixels.
  await expect.poll(async()=> (await anchor()).id).toBe(originalAnchor.id);
  expect(Math.abs((await anchor()).offset-originalAnchor.offset)).toBeLessThanOrEqual(1);
});

test("new list entries preserve the visible row rather than absolute scroll pixels",async({page})=>{
  let inserted = false;
  await page.route("**/api/v1/workbench/timeline?*",async route=>{
    const response=await route.fetch();const result=await response.json();
    const originals = result.items;
    const rows=Array.from({length:28},(_,i)=>({...originals[0],id:"ui-only-row-"+i,title:"Synthetic anchor row "+i}));
    const incoming=inserted?[{...originals[0],id:"ui-only-new",title:"Synthetic arrival"}]:[];
    await route.fulfill({response,json:{...result,items:[...incoming,...rows,...originals],total:rows.length+originals.length+incoming.length}});
  });
  await page.goto("/");
  const back=page.getByRole("button",{name:"Back to Stream",exact:true});
  await page.locator(".reader-document > h1").waitFor({state:"attached"});
  if(page.viewportSize()!.width<=980&&await back.isVisible())await back.click();
  const list=page.locator(".timeline-list");
  await expect(page.getByRole("button",{name:"Synthetic anchor row 20",exact:true})).toBeAttached();
  await list.evaluate(el=>{el.scrollTop=700;});
  const capture=()=>list.evaluate(el=>{
    const bounds=el.getBoundingClientRect();
    const row=[...el.querySelectorAll<HTMLElement>("[data-stream-entry]")].find(row=>row.getBoundingClientRect().bottom>bounds.top);
    return {id:row!.dataset.streamEntry,offset:row!.getBoundingClientRect().top-bounds.top};
  });
  const before=await capture();inserted=true;
  // Trigger the normal same-scope refresh after a state command. The compact
  // Reader stays hidden: this is transport injection, not an arrival UI.
  await page.locator('.reader-actions button[aria-label$="save article"], .reader-actions button[aria-label="Save article"]').first().evaluate((el:HTMLButtonElement)=>el.click());
  await expect(page.getByRole("button",{name:"Synthetic arrival",exact:true})).toBeAttached();
  const after=await capture();
  expect(after.id).toBe(before.id);expect(Math.abs(after.offset-before.offset)).toBeLessThanOrEqual(1);
});

test("late annotation loading does not override intentional user scrolling",async({page})=>{
  let release!:()=>void;
  const gate=new Promise<void>(resolve=>{release=resolve;});
  let waiting=false;
  await page.route("**/api/v1/workbench/events/*/annotations*",async route=>{
    waiting=true;
    await gate;
    await route.continue();
  });
  await page.goto("/");
  const body=page.getByRole("article",{name:"Article body"});
  await page.locator(".reader-document > h1").waitFor({state:"attached"});
  if(page.viewportSize()!.width<=980 && await page.getByRole("button",{name:"Back to Stream"}).isVisible())
    await page.getByRole("button",{name:"Back to Stream"}).click();
  if(page.viewportSize()!.width<=980)
    await page.getByRole("button",{name:"测试资料 1: Research reading fixture",exact:true}).click();
  await expect(body).toBeVisible();
  await expect.poll(()=>waiting).toBe(true);
  await body.focus();
  await page.keyboard.press("PageDown");
  await expect.poll(()=>body.evaluate(el=>el.scrollTop)).toBeGreaterThan(100);
  await body.evaluate(el => new Promise<void>(resolve => {
    let last=el.scrollTop, stable=0;
    const tick=()=>{
      const now=el.scrollTop;
      stable=Math.abs(now-last)<0.1?stable+1:0;
      last=now;
      if(stable>=4)resolve();else requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }));
  const userPosition=await body.evaluate(el=>el.scrollTop);
  release();
  await expect.poll(()=>body.evaluate(el=>el.scrollTop)).toBe(userPosition);
});
