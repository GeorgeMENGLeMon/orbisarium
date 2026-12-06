import { act as flush, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useRef, useState } from "react";
import ReadingStream from "./ReadingStream";
import ReadingRecall, { type RecallChoices, type OpenedRecall } from "./ReadingRecall";
import { act, getLibrary, getStream, getToolCatalog, requestReadingStreamContext, type StreamData, type StreamItem } from "./client";
import { askReadingArticle, converseWithIon, openReadingVersion, runReadingAgent, searchReadingLibrary, type ReadingOpenIntent, type ReadingSearchHit, type ReadingSearchResult } from "./readingToolHarness";
import { describeReadingHit } from "./readingInstructions";

vi.mock("./client", () => ({act:vi.fn(),getLibrary:vi.fn(),getStream:vi.fn(),getToolCatalog:vi.fn(),requestReadingStreamContext:vi.fn()}));
vi.mock("./readingToolHarness", () => ({askReadingArticle:vi.fn(),converseWithIon:vi.fn(),searchReadingLibrary:vi.fn(),openReadingVersion:vi.fn(),runReadingAgent:vi.fn()}));

// Synthetic reader with two local editions; opening an item ID alone is deliberately insufficient.
const paper = (id:string,versionId:string,title:string): StreamItem => ({
  id, versionId, title, publisher:"样例来源", kind:"paper", avatarUrl:null, author:null, url:null,
  publishedAt:"2026-12-02", sections:[{id:"summary",heading:"摘要",body:"此段文字来自指定版本。"}], citations:[]
});
const initial = paper("start","a","正在读的文章"), old = paper("related","b1","材料旧版"), latest = paper("related","b2","材料新版");
const hit = (i:StreamItem): ReadingSearchHit => ({itemId:i.id,versionId:i.versionId,title:i.title,publisher:i.publisher,excerpt:i.sections[0].body,reason:"标题词匹配"});
const receipt = (i:StreamItem): ReadingOpenIntent => ({action:"open_in_reader",...hit(i),example:null});
const transcript = () => screen.getByTestId("ion-transcript");
const plus = () => screen.getByRole("button",{name:"Composer options"});
function openOptions() {
  fireEvent.click(plus());
  return screen.getByRole("dialog",{name:"Composer options"});
}
function openActions() {
  const actions = screen.queryByRole("dialog",{name:"操作"});
  if (actions) return actions;
  const options = screen.queryByRole("dialog",{name:"Composer options"}) ?? openOptions();
  fireEvent.click(within(options).getByRole("button",{name:/操作/}));
  return screen.getByRole("dialog",{name:"操作"});
}
function selectProfile(value: "evidence" | "explain") {
  fireEvent.change(within(openActions()).getByTestId("stream-recall-profile"),{target:{value}});
}
const submit = (query:string) => {
  fireEvent.change(screen.getByRole("searchbox"),{target:{value:query}});
  fireEvent.click(screen.getByTestId("stream-recall-submit"));
};
let db: StreamData;
afterEach(() => vi.unstubAllGlobals());
beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class {observe() {} disconnect() {}});
  vi.resetAllMocks();
  vi.mocked(askReadingArticle).mockResolvedValue({status:"not_handled"});
  db = {items:[initial,latest,old],state:{revealedIds:["start","related"],readIds:["start","related"],savedIds:[],
    bookmarks:[], notes:[],hand:"right"},graph:{edges:[],nodes:[]}};
  vi.mocked(getStream).mockImplementation(async () => structuredClone(db));
  vi.mocked(openReadingVersion).mockImplementation(async ref => receipt(db.items.find(i => i.id === ref.itemId && i.versionId === ref.versionId)!));
});
async function start() {
  render(<ReadingStream/>);
  await screen.findByRole("heading",{name:initial.title});
  const button = screen.getByTestId("stream-agent");
  button.focus();
  fireEvent.keyDown(window,{key:"k",ctrlKey:true});
  expect(screen.getByRole("searchbox")).toHaveFocus();
}

it("continues natural conversation from an Idea without searching its wording as an article title", async () => {
  db.items[0] = {...initial,kind:"idea"};
  db.assistedSearchAvailable = true;
  db.assistedSearchProvider = "openai";
  const active = {itemId:initial.id,versionId:initial.versionId};
  vi.mocked(converseWithIon).mockResolvedValueOnce({kind:"reply",active,documentKind:"idea",answer:"你好，我可以陪你读。",citation:null})
    .mockResolvedValueOnce({kind:"grounded",active,documentKind:"idea",answer:"这是一个待检验的假设。",
      citation:{sectionId:"summary",quote:"此段文字来自指定版本。"}});
  await start();
  fireEvent.click(screen.getByRole("button",{name:"开启 OpenAI 对话"}));
  expect(converseWithIon).not.toHaveBeenCalled();
  submit("你好");
  await screen.findByText("你好，我可以陪你读。");
  submit("那你怎么看它的这个假设？");
  await screen.findByText("这是一个待检验的假设。");
  expect(converseWithIon).toHaveBeenLastCalledWith("那你怎么看它的这个假设？",active,
    [{question:"你好",answer:"你好，我可以陪你读。"}],expect.any(AbortSignal));
  expect(runReadingAgent).not.toHaveBeenCalled();
  expect(searchReadingLibrary).not.toHaveBeenCalled();
  expect(act).not.toHaveBeenCalled();
});

it("reads a saved Library profile without a model call or changing the Reader version", async () => {
  vi.mocked(getLibrary).mockResolvedValue({candidates:[],profiles:[{id:"lilian",name:"Lilian Weng",kind:"person",
    origin:"observatory",checkedOn:"2026-12-05",channels:[],activity:[{title:"Scaling Laws, Carefully",
      url:"https://example.org/post",publishedAt:"2026-06-24",channelId:"blog",sourceUrl:"https://example.org/feed"}]}]});
  await start();
  submit("找 Lilian Weng 的档案");
  await screen.findByRole("button",{name:"打开 Lilian Weng 的档案"});
  expect(screen.getByText(/Scaling Laws, Carefully/)).toBeVisible();
  expect(screen.getByRole("heading",{name:initial.title})).toBeVisible();
  expect(getLibrary).toHaveBeenCalledOnce();
  expect(runReadingAgent).not.toHaveBeenCalled();
  expect(openReadingVersion).not.toHaveBeenCalled();
});

describe("local recall in the reader", () => {
  it("keeps the preview local, leaves IME confirmation and newlines to the editor, and submits plain Enter", async () => {
    vi.mocked(searchReadingLibrary).mockResolvedValue({status:"not_found", candidates:[]});
    await start();
    const field = screen.getByRole("searchbox");
    expect(field.tagName).toBe("TEXTAREA");
    expect(field).toHaveAttribute("rows","1");
    expect(transcript()).not.toContainElement(field);
    expect(transcript()).not.toContainElement(screen.getByTestId("stream-recall-submit"));
    expect(screen.queryByRole("combobox",{name:"检索模式"})).toBeNull();
    expect(screen.queryByText(/OpenAI/)).toBeNull();
    fireEvent.change(field,{target:{value:"论文里的例子"}});
    fireEvent.keyDown(field,{key:"Enter",isComposing:true});
    fireEvent.keyDown(field,{key:"Enter",keyCode:229});
    fireEvent.keyDown(field,{key:"Enter",shiftKey:true});
    expect(searchReadingLibrary).not.toHaveBeenCalled();
    fireEvent.keyDown(field,{key:"Enter"});
    await screen.findByTestId("stream-recall-response");
    expect(searchReadingLibrary).toHaveBeenCalledOnce();
    expect(runReadingAgent).not.toHaveBeenCalled();
  });

  it.each(["search","open"])("cancels a pending %s without losing the draft or navigating on a late response", async stage => {
    let finish!: () => void;
    const found: ReadingSearchResult = {status:"found",candidates:[hit(old)]};
    if (stage === "search") vi.mocked(searchReadingLibrary).mockImplementation(() => new Promise(resolve => {finish=()=>resolve(found);}));
    else {
      vi.mocked(searchReadingLibrary).mockResolvedValue(found);
      vi.mocked(openReadingVersion).mockImplementation(() => new Promise(resolve => {finish=()=>resolve(receipt(old));}));
    }
    await start(); submit("旧版");
    await waitFor(() => expect(finish).toBeTypeOf("function"));
    expect(within(transcript()).getByTestId("stream-recall-response")).toHaveTextContent(stage === "open" ? "正在打开这个版本" : "正在查找");
    fireEvent.click(screen.getByRole("button",{name:"Stop"}));
    expect(vi.mocked(searchReadingLibrary).mock.calls[0][2]?.aborted).toBe(true);
    await flush(async () => finish());
    expect(screen.getByRole("searchbox")).toHaveValue("旧版");
    expect(screen.getByRole("searchbox")).toHaveFocus();
    expect(screen.getByRole("heading",{name:initial.title})).toBeVisible();
    expect(screen.getByTestId("stream-recall-submit")).toBeEnabled();
    if (stage === "search") expect(openReadingVersion).not.toHaveBeenCalled();
  });

  it("lets the reader decline the candidate list without opening or clearing the question", async () => {
    vi.mocked(searchReadingLibrary).mockResolvedValue({status:"ambiguous",candidates:[hit(latest),hit(old)]});
    await start(); submit("同名材料");
    const options = await screen.findAllByTestId("stream-recall-choice");
    expect(transcript()).toContainElement(options[0]);
    expect(within(transcript()).getAllByText("同名材料")).toHaveLength(1);
    expect(options[0]).toHaveTextContent(latest.versionId);
    fireEvent.click(screen.getByRole("button",{name:"取消选择"}));
    expect(screen.queryByTestId("stream-recall-choice")).toBeNull();
    expect(screen.getByRole("searchbox")).toHaveValue("同名材料");
    expect(openReadingVersion).not.toHaveBeenCalled();
  });

  it("retains a pasted passage over the tool limit and accepts 512 Unicode characters", async () => {
    await start();
    const field = screen.getByRole("searchbox");
    const query = "𠮷".repeat(512);
    fireEvent.change(field,{target:{value:query+"文"}});
    expect(field).toHaveValue(query+"文");
    expect(field).toHaveAttribute("aria-invalid","true");
    expect(screen.getByRole("alert")).toHaveTextContent("512");
    fireEvent.keyDown(field,{key:"Enter"});
    expect(searchReadingLibrary).not.toHaveBeenCalled();
    fireEvent.change(field,{target:{value:query}});
    expect(screen.getByTestId("stream-recall-submit")).toBeEnabled();
  });
  it("opens through the typed tool, renders the selected profile and reselects a single real tab per version", async () => {
    vi.mocked(searchReadingLibrary).mockResolvedValue({status:"found",candidates:[hit(old)]});
    await start();
    selectProfile("evidence");
    submit("帮我找上次提到的文章");
    await screen.findByRole("heading",{name:old.title});
    expect(searchReadingLibrary).toHaveBeenCalledWith("帮我找上次提到的文章",expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),expect.any(AbortSignal));
    expect(openReadingVersion).toHaveBeenCalledWith({itemId:old.id,versionId:old.versionId},expect.any(AbortSignal));
    expect(window.location.search).toContain("version=b1");
    const response = screen.getByTestId("stream-recall-response");
    expect(response.textContent).toContain(describeReadingHit("evidence",hit(old)));
    selectProfile("explain");
    expect(response.textContent).toContain(describeReadingHit("explain",hit(old)));
    expect(searchReadingLibrary).toHaveBeenCalledTimes(1);
    expect(runReadingAgent).not.toHaveBeenCalled();
    expect(response).not.toHaveTextContent("帮我找上次提到的文章");
    const tab = screen.getByRole("tab",{name:/材料旧版/});
    fireEvent.keyDown(tab,{key:"Home"});
    expect(screen.getByRole("heading",{name:initial.title})).toBeVisible();
    fireEvent.click(tab);
    submit("再找一次");
    await waitFor(() => expect(openReadingVersion).toHaveBeenCalledTimes(2));
    expect(screen.getAllByRole("tab")).toHaveLength(2);
    expect(tab).toHaveAttribute("aria-selected","true");
    expect(act).not.toHaveBeenCalled();
  });

  it("waits for the user's choice, keeps a 409 on the original page, and never substitutes the newest version", async () => {
    vi.mocked(searchReadingLibrary).mockResolvedValue({status:"ambiguous",candidates:[hit(latest),hit(old)]});
    vi.mocked(openReadingVersion).mockRejectedValueOnce(Object.assign(new Error("Stale"),{status:409}));
    await start(); submit("哪一版");
    const choices = await screen.findAllByTestId("stream-recall-choice");
    expect(openReadingVersion).not.toHaveBeenCalled();
    fireEvent.click(choices[1]);
    expect(await screen.findByRole("alert")).toHaveTextContent("这个版本已不可用");
    expect(screen.getByRole("heading",{name:initial.title})).toBeVisible();
    submit("再核对一次");
    fireEvent.click((await screen.findAllByTestId("stream-recall-choice"))[1]);
    await screen.findByRole("heading",{name:old.title});
    expect(window.location.search).toContain("version=b1");
    fireEvent.click(screen.getByRole("tab",{name:/正在读的文章/}));
    expect(screen.getByRole("searchbox")).toHaveValue("再核对一次");
    fireEvent.click(screen.getAllByTestId("stream-recall-choice")[0]);
    await screen.findByRole("heading",{name:latest.title});
    expect(searchReadingLibrary).toHaveBeenCalledTimes(2);
    expect(screen.getAllByRole("tab")).toHaveLength(3);
    fireEvent.click(screen.getByRole("tab",{name:/正在读的文章/}));
    fireEvent.change(screen.getByRole("searchbox"),{target:{value:"新的问题"}});
    expect(screen.queryAllByTestId("stream-recall-choice")).toHaveLength(0);
  });

  it("opens an unread exact version without writes and jumps only to a supplied example on request", async () => {
    db.state.readIds = ["start"];
    const example = {sectionId:"summary",quote:old.sections[0].body};
    vi.mocked(searchReadingLibrary).mockResolvedValue({status:"found",candidates:[hit(old)]});
    vi.mocked(openReadingVersion).mockResolvedValue({...receipt(old),example});
    await start();
    selectProfile("explain");
    submit("材料");
    await screen.findByRole("heading",{name:old.title});
    expect(act).not.toHaveBeenCalled();
    expect(screen.getByTestId("stream-recall-response")).toHaveTextContent(example.quote);
    vi.mocked(act).mockResolvedValue({state:{...db.state,readIds:["start","related"]}});
    fireEvent.click(screen.getByRole("button",{name:"定位原文例子"}));
    expect(screen.getByTestId("reader-handoff-quote")).toHaveTextContent(example.quote);
    expect(window.location.hash).toBe("#summary");
    expect(window.location.search).toContain("version=b1");
  });

  it("displays the backend's bounded no-match reason without a guessed source or open", async () => {
    const message = "没有阅读时间记录，不能按阅读日期查找。";
    vi.mocked(searchReadingLibrary).mockResolvedValue({status:"not_found", candidates:[], message});
    await start(); submit("三天前读过的 AstraPick");
    expect(await screen.findByText(message)).toBeVisible();
    expect(openReadingVersion).not.toHaveBeenCalled();
  });

  it("keeps completed turns while composing, across panel close, and apart from other versions", async () => {
    vi.mocked(searchReadingLibrary)
      .mockResolvedValueOnce({status:"not_found",candidates:[],message:"没有标题匹配。"})
      .mockResolvedValueOnce({status:"not_found",candidates:[],message:"也没有来源匹配。"});
    await start();
    submit("找标题");
    expect(await screen.findByText("没有标题匹配。")).toBeVisible();
    expect(screen.getByRole("searchbox")).toHaveValue("");
    fireEvent.change(screen.getByRole("searchbox"),{target:{value:"再找来源"}});
    expect(screen.getByText("没有标题匹配。")).toBeVisible();
    fireEvent.keyDown(screen.getByRole("searchbox"),{key:"Enter"});
    expect(await screen.findByText("也没有来源匹配。")).toBeVisible();
    fireEvent.keyDown(window,{key:"Escape"});
    fireEvent.click(screen.getByTestId("stream-agent"));
    expect(within(transcript()).getByText("再找来源")).toBeVisible();
    expect(within(transcript()).getByText("找标题")).toBeVisible();
    expect(within(transcript()).getByText("没有标题匹配。")).toBeVisible();
    fireEvent.click(screen.getAllByTestId("stream-item-related")[0]);
    expect(screen.queryByText("再找来源")).toBeNull();
    expect(runReadingAgent).not.toHaveBeenCalled();
    expect(act).not.toHaveBeenCalled();
  });

  it("keeps the earlier question on the destination when a second recall reopens that edition", async () => {
    vi.mocked(searchReadingLibrary).mockResolvedValue({status:"found",candidates:[hit(old)]});
    await start(); submit("先按标题找");
    await screen.findByRole("heading",{name:old.title});
    fireEvent.click(screen.getByRole("tab",{name:/正在读的文章/}));
    submit("再按来源找");
    await screen.findByRole("heading",{name:old.title});
    expect(within(transcript()).getByText("再按来源找")).toBeVisible();
    expect(within(transcript()).getByText("先按标题找")).toBeVisible();
  });

  it("preserves both local drafts on close, restores keyboard focus and ignores late search work", async () => {
    let finish!: (r:ReadingSearchResult) => void;
    vi.mocked(searchReadingLibrary).mockImplementationOnce(() => new Promise(resolve => {finish=resolve;}));
    await start(); submit("还没找完的问题");
    await waitFor(() => expect(searchReadingLibrary).toHaveBeenCalledOnce());
    fireEvent.click(screen.getByRole("button",{name:"研究工具"}));
    fireEvent.click(screen.getByText("版本草稿与资料核对"));
    fireEvent.change(screen.getByRole("textbox",{name:"调查问题或草稿"}),{target:{value:"未保存的私人草稿"}});
    fireEvent.keyDown(window,{key:"Escape"});
    // jsdom has no layout boxes; supply the visible return control's geometry.
    const opener = screen.getByTestId("stream-agent");
    const geometry = vi.spyOn(opener,"getClientRects").mockReturnValue({length:1} as DOMRectList);
    await waitFor(() => expect(opener).toHaveFocus());
    geometry.mockRestore();
    fireEvent.click(screen.getByTestId("stream-agent"));
    expect(screen.getByRole("searchbox")).toHaveValue("还没找完的问题");
    fireEvent.click(screen.getByRole("button",{name:"研究工具"}));
    fireEvent.click(screen.getByText("版本草稿与资料核对"));
    expect(screen.getByRole("textbox",{name:"调查问题或草稿"})).toHaveValue("未保存的私人草稿");
    await flush(async () => finish({status:"found",candidates:[hit(old)]}));
    expect(openReadingVersion).not.toHaveBeenCalled();
    expect(act).not.toHaveBeenCalled();
  });

  it.each(["another article","removed destination","new input"])("ignores a late open after %s", async reason => {
    let finish!: (r:ReadingOpenIntent) => void;
    vi.mocked(searchReadingLibrary).mockResolvedValue({status:"found",candidates:[hit(old)]});
    vi.mocked(openReadingVersion).mockImplementationOnce(() => new Promise(resolve => {finish=resolve;}));
    await start(); submit("旧版");
    await waitFor(() => expect(openReadingVersion).toHaveBeenCalledOnce());
    if (reason === "another article") fireEvent.click(screen.getAllByTestId("stream-item-related")[0]);
    if (reason === "removed destination") {
      db.items = [initial,latest];
      await flush(async () => window.dispatchEvent(new Event("focus")));
    }
    if (reason === "new input") fireEvent.change(screen.getByRole("searchbox"),{target:{value:"改问别的"}});
    await flush(async () => finish(receipt(old)));
    expect(screen.queryByRole("tab",{name:/材料旧版/})).toBeNull();
    expect(screen.queryByRole("heading",{name:old.title})).toBeNull();
    expect(window.location.search).not.toContain("version=b1");
  });
});

const mode = () => screen.getByRole("combobox",{name:"检索模式"});
const selectMode = (value: "local" | "openai") => {
  openActions();
  fireEvent.change(mode(),{target:{value}});
};
// A separate, explicitly enabled host exercises the adapter contract; the reader preview never enables it.
function OptionalHost({activeRef, onJump = vi.fn(), fieldRef, library, acceptOpen = true}: {activeRef?:{itemId:string;versionId:string}; onJump?:() => void; fieldRef?:{current: HTMLTextAreaElement | null}; library?: StreamItem[]; acceptOpen?: boolean} = {}) {
  const input = useRef<HTMLTextAreaElement>(null);
  const [draft,onDraft] = useState("");
  const [choices,onChoices] = useState<RecallChoices>();
  const [opened,setOpened] = useState<OpenedRecall>();
  return <><h1>{opened?.hit.title ?? initial.title}</h1><ReadingRecall allowAssistedSearch activeRef={activeRef} library={library} draft={draft}
    onDraft={onDraft} input={fieldRef ?? input} profile="brief" onProfile={() => {}} opened={opened} onClear={()=>setOpened(undefined)}
    choices={choices} onChoices={onChoices} onOpen={(_,reply)=>{if (!acceptOpen) return false; setOpened(reply);return true;}} onJump={onJump}/></>;
}

it("focuses the editor on mount without taking focus back from tools on rerender", () => {
  const {rerender} = render(<OptionalHost fieldRef={{current:null}}/>);
  expect(screen.getByRole("searchbox")).toHaveFocus();
  const options = within(openActions()).getByTestId("stream-recall-profile");
  options.focus();
  rerender(<OptionalHost fieldRef={{current:null}}/>);
  expect(options).toHaveFocus();
});

it("keeps secondary commands off the composer until the plus is opened", () => {
  render(<OptionalHost activeRef={{itemId:old.id,versionId:old.versionId}}/>);
  const form = within(screen.getByRole("search"));
  expect(form.queryByRole("combobox")).toBeNull();
  for (const name of ["本文目录","Browse local catalog","操作"]) expect(form.queryByRole("button",{name})).toBeNull();
  const options = within(openOptions());
  expect(options.getByRole("button",{name:"文件"})).toHaveFocus();
  expect(form.getByRole("button",{name:"Dictate"})).toBeVisible();
  const actions = within(openActions());
  expect(actions.getByRole("button",{name:"本文目录"})).toBeVisible();
  expect(actions.getByTestId("stream-recall-profile")).toBeVisible();
  expect(actions.getByRole("combobox",{name:"检索模式"})).toHaveValue("local");
  fireEvent.keyDown(actions.getByRole("button",{name:"本文目录"}),{key:"Escape"});
  expect(form.queryByRole("dialog")).toBeNull();
  expect(plus()).toHaveFocus();
});

describe("composer catalog", () => {
  const browse = () => fireEvent.click(within(openOptions()).getByRole("button",{name:"Browse local catalog"}));
  it("keeps Ask anything fixed and searches every supplied edition's title, publisher, and body without a tool call", () => {
    const hidden = {...paper("hidden","h1","Hidden article"),publisher:"Independent Press"};
    render(<OptionalHost activeRef={{itemId:old.id,versionId:old.versionId}} library={[initial,latest,old,hidden]}/>);
    expect(screen.getByRole("searchbox")).toHaveAttribute("placeholder","Ask anything, @ to mention, / for actions");
    fireEvent.change(screen.getByRole("searchbox"),{target:{value:"keep this draft"}});
    browse();
    const picker = screen.getByRole("dialog",{name:"Local catalog"});
    expect(screen.getByRole("search")).toContainElement(picker);
    const filter = within(picker).getByRole("textbox",{name:"Search local content"});
    expect(filter).toHaveFocus();
    expect(within(picker).getAllByTestId("recall-catalog-item")).toHaveLength(4);
    fireEvent.change(filter,{target:{value:" independent PRESS "}});
    expect(within(picker).getAllByTestId("recall-catalog-item")).toHaveLength(1);
    expect(within(picker).getByText(hidden.title)).toBeVisible();
    fireEvent.change(filter,{target:{value:"材料"}});
    expect(within(picker).getAllByTestId("recall-catalog-item")).toHaveLength(2);
    fireEvent.change(filter,{target:{value:old.sections[0].body}});
    expect(within(picker).getAllByTestId("recall-catalog-item")).toHaveLength(4);
    fireEvent.change(filter,{target:{value:"no such content"}});
    expect(within(picker).getByText("No matching articles.")).toBeVisible();
    fireEvent.keyDown(filter,{key:"Escape"});
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(plus()).toHaveFocus();
    expect(screen.getByRole("searchbox")).toHaveValue("keep this draft");
    expect(searchReadingLibrary).not.toHaveBeenCalled();
    expect(askReadingArticle).not.toHaveBeenCalled();
    expect(runReadingAgent).not.toHaveBeenCalled();
    expect(openReadingVersion).not.toHaveBeenCalled();
  });

  it("uses the exact open receipt, preserves the draft, and never expands source context", async () => {
    const onJump = vi.fn();
    vi.mocked(openReadingVersion).mockResolvedValue({...receipt(old),title:"Receipt title",example:null});
    render(<OptionalHost library={[latest,old]} onJump={onJump}/>);
    fireEvent.change(screen.getByRole("searchbox"),{target:{value:"unsent question"}});
    browse();
    fireEvent.click(screen.getAllByTestId("recall-catalog-item")[1]);
    await screen.findByRole("heading",{name:"Receipt title"});
    expect(openReadingVersion).toHaveBeenCalledExactlyOnceWith({itemId:old.id,versionId:old.versionId},expect.any(AbortSignal));
    expect(screen.getByTestId("stream-recall-response")).toHaveTextContent("已打开此版本");
    expect(screen.getByTestId("stream-recall-response")).not.toHaveTextContent(old.sections[0].body);
    expect(screen.getByRole("searchbox")).toHaveValue("unsent question");
    expect(screen.getByRole("searchbox")).toHaveAttribute("placeholder","Ask anything, @ to mention, / for actions");
    expect(onJump).not.toHaveBeenCalled();
    expect(requestReadingStreamContext).not.toHaveBeenCalled();
    expect(runReadingAgent).not.toHaveBeenCalled();
    expect(searchReadingLibrary).not.toHaveBeenCalled();
    expect(act).not.toHaveBeenCalled();
  });

  it.each([404,409,"declined"])("does not claim a successful catalog open when %s", async reason => {
    if (typeof reason === "number") vi.mocked(openReadingVersion).mockRejectedValue(Object.assign(new Error("stale"),{status:reason}));
    render(<OptionalHost library={[old]} acceptOpen={reason !== "declined"}/>);
    browse(); fireEvent.click(screen.getByTestId("recall-catalog-item"));
    expect(await screen.findByRole("alert")).toHaveTextContent("这个版本已不可用");
    expect(screen.getByRole("heading",{name:initial.title})).toBeVisible();
    expect(screen.queryByText("已打开此版本")).toBeNull();
  });

  it("cancels a catalog open and ignores its late receipt", async () => {
    let finish!: (value:ReadingOpenIntent) => void;
    vi.mocked(openReadingVersion).mockImplementation(() => new Promise(resolve => {finish=resolve;}));
    render(<OptionalHost library={[old]}/>);
    browse(); fireEvent.click(screen.getByTestId("recall-catalog-item"));
    fireEvent.click(screen.getByRole("button",{name:"Stop"}));
    expect(vi.mocked(openReadingVersion).mock.calls[0][1]?.aborted).toBe(true);
    await flush(async () => finish(receipt(old)));
    expect(screen.getByRole("heading",{name:initial.title})).toBeVisible();
  });

  it.each([undefined,[]])("has an honest empty state without catalog data (%s)", library => {
    render(<OptionalHost library={library}/>); browse();
    expect(screen.getByText(library ? "No stored articles." : "Local catalog is not available.")).toBeVisible();
    expect(screen.queryAllByTestId("recall-catalog-item")).toHaveLength(0);
  });
});

type MockSpeechResult = {resultIndex:number; results: {isFinal:boolean; 0:{transcript:string}}[]};
class MockRecognition {
  static instances: MockRecognition[] = [];
  lang = ""; continuous = false; interimResults = false;
  onstart: (() => void) | null = null;
  onend: (() => void) | null = null;
  onerror: ((event:{error:string}) => void) | null = null;
  onresult: ((event:MockSpeechResult) => void) | null = null;
  start = vi.fn(); stop = vi.fn(); abort = vi.fn();
  constructor() { MockRecognition.instances.push(this); }
}
const mic = () => screen.getByRole("button",{name:"Dictate"});
function consentToDictation() {
  fireEvent.click(mic());
  fireEvent.click(screen.getByRole("button",{name:"Agree and start"}));
  return MockRecognition.instances.at(-1)!;
}
describe("browser dictation", () => {
  beforeEach(() => {
    MockRecognition.instances = [];
    vi.stubGlobal("SpeechRecognition",MockRecognition);
    vi.stubGlobal("webkitSpeechRecognition",undefined);
  });
  it("never starts recognition before explicit consent to external browser speech processing", () => {
    render(<OptionalHost/>);
    fireEvent.click(mic());
    const consent = screen.getByRole("dialog",{name:"Browser dictation"});
    expect(consent).toHaveTextContent(/may send audio.*external/i);
    expect(MockRecognition.instances).toHaveLength(0);
    fireEvent.click(screen.getByRole("button",{name:"Not now"}));
    expect(MockRecognition.instances).toHaveLength(0);
    const recognition = consentToDictation();
    expect(recognition.start).toHaveBeenCalledOnce();
    expect(screen.getByRole("status")).toHaveTextContent("Starting microphone");
    flush(() => recognition.onstart?.());
    expect(screen.getByRole("status")).toHaveTextContent("Listening");
    expect(runReadingAgent).not.toHaveBeenCalled();
  });
  it("appends only final results once to the latest draft and never submits them", () => {
    render(<OptionalHost/>);
    fireEvent.change(screen.getByRole("searchbox"),{target:{value:"Existing"}});
    const recognition = consentToDictation();
    flush(() => recognition.onstart?.());
    const interim: MockSpeechResult = {resultIndex:0,results:[{isFinal:false,0:{transcript:"preview"}}]};
    flush(() => recognition.onresult?.(interim));
    expect(screen.getByRole("searchbox")).toHaveValue("Existing");
    fireEvent.change(screen.getByRole("searchbox"),{target:{value:"Edited"}});
    const final: MockSpeechResult = {resultIndex:0,results:[{isFinal:true,0:{transcript:"spoken words"}}]};
    flush(() => { recognition.onresult?.(final); recognition.onresult?.(final); });
    expect(screen.getByRole("searchbox")).toHaveValue("Edited spoken words");
    expect(screen.getByTestId("stream-recall-submit")).toBeDisabled();
    fireEvent.keyDown(screen.getByRole("searchbox"),{key:"Enter"});
    fireEvent.click(screen.getByRole("button",{name:"Stop dictation"}));
    expect(recognition.stop).toHaveBeenCalledOnce();
    expect(screen.getByRole("searchbox")).toHaveFocus();
    flush(() => recognition.onend?.());
    expect(screen.getByRole("searchbox")).toHaveValue("Edited spoken words");
    expect(searchReadingLibrary).not.toHaveBeenCalled();
    expect(runReadingAgent).not.toHaveBeenCalled();
  });
  it("supports webkitSpeechRecognition and aborts on unmount without accepting late results", () => {
    vi.stubGlobal("SpeechRecognition",undefined);
    vi.stubGlobal("webkitSpeechRecognition",MockRecognition);
    const onDraft = vi.fn();
    const {unmount} = render(<ReadingRecall draft="" onDraft={onDraft} input={{current:null}} profile="brief"
      onProfile={vi.fn()} onClear={vi.fn()} onChoices={vi.fn()} onOpen={vi.fn()} onJump={vi.fn()}/>);
    const recognition = consentToDictation();
    const late = recognition.onresult;
    unmount();
    expect(recognition.abort).toHaveBeenCalledOnce();
    flush(() => late?.({resultIndex:0,results:[{isFinal:true,0:{transcript:"late"}}]}));
    expect(onDraft).not.toHaveBeenCalled();
  });
  it("disables unsupported dictation with a truthful tooltip", () => {
    vi.stubGlobal("SpeechRecognition",undefined);
    render(<OptionalHost/>);
    const dictate = mic();
    expect(dictate).toBeDisabled();
    expect(dictate).toHaveAttribute("title","Browser dictation is not supported in this browser.");
    fireEvent.click(dictate);
    expect(screen.queryByRole("dialog",{name:"Browser dictation"})).toBeNull();
  });
  it.each(["not-allowed","network","no-speech"])("reports %s without discarding the draft or retrying", error => {
    render(<OptionalHost/>);
    fireEvent.change(screen.getByRole("searchbox"),{target:{value:"Private draft"}});
    const recognition = consentToDictation();
    flush(() => {recognition.onerror?.({error}); recognition.onend?.();});
    expect(screen.getByRole("alert")).toHaveTextContent(error);
    expect(screen.getByRole("searchbox")).toHaveValue("Private draft");
    expect(recognition.start).toHaveBeenCalledOnce();
    expect(runReadingAgent).not.toHaveBeenCalled();
    expect(mic()).toBeEnabled();
  });
  it("reports a synchronous start failure instead of pretending to listen", () => {
    class BlockedRecognition extends MockRecognition {
      start = vi.fn(() => {throw new Error("Microphone blocked");});
    }
    vi.stubGlobal("SpeechRecognition",BlockedRecognition);
    render(<OptionalHost/>); consentToDictation();
    expect(screen.getByRole("alert")).toHaveTextContent("Microphone blocked");
    expect(screen.queryByText("Listening...")).toBeNull();
    expect(mic()).toBeEnabled();
  });
});

describe("current article follow-up", () => {
  const activeRef = {itemId:old.id,versionId:old.versionId};
  it.each(["typed","shortcut"])("shows only the returned outline (%s), then jumps to a heading in the exact version", async entry => {
    const onJump = vi.fn();
    vi.mocked(askReadingArticle).mockResolvedValue({status:"outline",active:activeRef,title:old.title,
      sections:[{sectionId:"summary",heading:"摘要"}]});
    render(<OptionalHost activeRef={activeRef} onJump={onJump}/>);
    if (entry === "shortcut") fireEvent.click(within(openActions()).getByRole("button",{name:"本文目录"}));
    else submit("这篇文章有哪些章节？");
    expect(await screen.findByTestId("recall-article-outline")).toHaveTextContent(old.title);
    expect(askReadingArticle).toHaveBeenCalledWith("这篇文章有哪些章节？",activeRef,expect.any(AbortSignal));
    expect(onJump).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button",{name:"摘要"}));
    expect(onJump).toHaveBeenCalledExactlyOnceWith(old.id,"summary",old.versionId);
    expect(searchReadingLibrary).not.toHaveBeenCalled();
    expect(runReadingAgent).not.toHaveBeenCalled();
  });
  it.each([404,409])("does not turn a stale article (%i) into a library or paid search", async status => {
    vi.mocked(askReadingArticle).mockRejectedValue(Object.assign(new Error("stale"),{status}));
    render(<OptionalHost activeRef={activeRef}/>);
    submit("有哪些章节？");
    expect(await screen.findByRole("alert")).toHaveTextContent("版本已不可用");
    expect(searchReadingLibrary).not.toHaveBeenCalled();
    expect(runReadingAgent).not.toHaveBeenCalled();
  });
  it("never starts a library search for a late not_handled after cancellation", async () => {
    let finish!: () => void;
    vi.mocked(askReadingArticle).mockImplementation(() => new Promise(resolve => {
      finish = () => resolve({status:"not_handled"});
    }));
    render(<OptionalHost activeRef={activeRef}/>);
    submit("下一篇");
    fireEvent.click(screen.getByRole("button",{name:"Stop"}));
    await flush(async () => finish());
    expect(screen.getByRole("searchbox")).toHaveValue("下一篇");
    expect(searchReadingLibrary).not.toHaveBeenCalled();
  });
  it("keeps earlier outline links in the transcript after a new question and sends no old turns", async () => {
    vi.mocked(askReadingArticle).mockResolvedValueOnce({status:"outline",active:activeRef,title:old.title,
      sections:[{sectionId:"summary",heading:"摘要"}]});
    vi.mocked(searchReadingLibrary).mockResolvedValue({status:"not_found",candidates:[],message:"没有找到。"});
    render(<OptionalHost activeRef={activeRef}/>);
    submit("目录");
    await screen.findByTestId("recall-article-outline");
    submit("找另外一篇");
    expect(await screen.findByText("没有找到。")).toBeVisible();
    expect(screen.queryByTestId("recall-article-outline")).toBeNull();
    expect(askReadingArticle).toHaveBeenLastCalledWith("找另外一篇",activeRef,expect.any(AbortSignal));
    expect(within(transcript()).getByRole("button",{name:"摘要"})).toBeVisible();
  });
  it("searches the library directly when there is no active reference", async () => {
    vi.mocked(searchReadingLibrary).mockResolvedValue({status:"not_found",candidates:[],message:"没有找到。"});
    render(<OptionalHost/>);
    submit("有哪些章节？");
    expect(await screen.findByText("没有找到。")).toBeVisible();
    expect(askReadingArticle).not.toHaveBeenCalled();
    expect(runReadingAgent).not.toHaveBeenCalled();
  });
});
describe("opt-in OpenAI recall in the same assistant", () => {
  it("discloses the transfer before submit and opens only the returned version without another tool call", async () => {
    vi.mocked(runReadingAgent).mockResolvedValue({search:{status:"found",candidates:[hit(old)]},intent:receipt(old)});
    render(<OptionalHost activeRef={{itemId:old.id,versionId:old.versionId}}/>);
    openActions();
    expect(mode()).toHaveValue("local");
    selectMode("openai");
    expect(screen.getByRole("button",{name:/OpenAI.*公开资料可能外发并计费/})).toBeVisible();
    expect(runReadingAgent).not.toHaveBeenCalled();
    submit(" 材料 ");
    await screen.findByRole("heading",{name:old.title});
    expect(runReadingAgent).toHaveBeenCalledWith("材料",expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),expect.any(AbortSignal));
    expect(askReadingArticle).not.toHaveBeenCalled();
    expect(openReadingVersion).not.toHaveBeenCalled();
    expect(searchReadingLibrary).not.toHaveBeenCalled();
    expect(act).not.toHaveBeenCalled();
  });

  it("keeps the disabled model distinct from a successful local lookup", async () => {
    vi.mocked(runReadingAgent).mockRejectedValue(Object.assign(new Error("reading_agent_disabled"),{status:503}));
    vi.mocked(searchReadingLibrary).mockResolvedValue({status:"not_found",candidates:[],message:"本地无匹配"});
    render(<OptionalHost/>); selectMode("openai"); submit("材料");
    expect(await screen.findByRole("alert")).toHaveTextContent(/未启用|未配置/);
    openActions();
    expect(mode()).toHaveValue("openai");
    expect(screen.getByTestId("stream-recall-submit")).toBeDisabled();
    expect(searchReadingLibrary).not.toHaveBeenCalled();
    expect(openReadingVersion).not.toHaveBeenCalled();
    selectMode("local"); submit("材料");
    expect(await screen.findByText("本地无匹配")).toBeVisible();
    expect(runReadingAgent).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["reading_agent_budget_unavailable",503,"预算"],
    ["reading_agent_price_unreviewed",503,"价格"],
    ["reading_agent_unverified_response",502,"回执"],
  ])("explains %s without retrying, switching tabs or silently falling back", async (code,status,reason) => {
    vi.mocked(runReadingAgent).mockRejectedValue(Object.assign(new Error(String(code)),{status}));
    render(<OptionalHost/>); selectMode("openai"); submit("材料");
    expect(await screen.findByRole("alert")).toHaveTextContent(String(reason));
    expect(screen.getByRole("heading",{name:initial.title})).toBeVisible();
    expect(runReadingAgent).toHaveBeenCalledTimes(1);
    expect(searchReadingLibrary).not.toHaveBeenCalled();
    expect(openReadingVersion).not.toHaveBeenCalled();
  });

  it("displays the agent's no-match without running local search or open", async () => {
    vi.mocked(runReadingAgent).mockResolvedValue({search:{status:"not_found",candidates:[],message:"公开资料里没有这篇文章。"},intent:null});
    render(<OptionalHost/>); selectMode("openai"); submit("不存在的文章");
    expect(await screen.findByText("公开资料里没有这篇文章。")).toBeVisible();
    expect(screen.getByRole("heading",{name:initial.title})).toBeVisible();
    expect(searchReadingLibrary).not.toHaveBeenCalled();
    expect(openReadingVersion).not.toHaveBeenCalled();
  });

  it("asks which version and resolves the user's pick locally", async () => {
    vi.mocked(runReadingAgent).mockResolvedValue({search:{status:"ambiguous",candidates:[hit(latest),hit(old)]},intent:null});
    render(<OptionalHost/>); selectMode("openai"); submit("材料");
    const choices = await screen.findAllByTestId("stream-recall-choice");
    expect(openReadingVersion).not.toHaveBeenCalled();
    fireEvent.click(choices[1]);
    await screen.findByRole("heading",{name:old.title});
    expect(openReadingVersion).toHaveBeenCalledWith({itemId:old.id,versionId:old.versionId},expect.any(AbortSignal));
    expect(runReadingAgent).toHaveBeenCalledTimes(1);
  });

  it("revokes pending navigation when returning to local mode", async () => {
    let finish!: (value: Awaited<ReturnType<typeof runReadingAgent>>) => void;
    vi.mocked(runReadingAgent).mockImplementation(() => new Promise(resolve => {finish=resolve;}));
    render(<OptionalHost/>); selectMode("openai"); submit("材料"); selectMode("local");
    expect(vi.mocked(runReadingAgent).mock.calls[0][2]?.aborted).toBe(true);
    await flush(async () => finish({search:{status:"found",candidates:[hit(old)]},intent:receipt(old)}));
    expect(screen.getByRole("heading",{name:initial.title})).toBeVisible();
    expect(openReadingVersion).not.toHaveBeenCalled();
  });
});

it("resolves an @ mention to the exact selected version without opening a reader tab", async () => {
  render(<OptionalHost activeRef={{itemId:initial.id,versionId:initial.versionId}} library={[old,latest]}/>);
  const field = screen.getByRole("searchbox");
  fireEvent.change(field,{target:{value:"@"}});
  const picker = screen.getByRole("dialog",{name:"提及资料"});
  fireEvent.click(within(picker).getByRole("button",{name:/材料旧版/}));
  expect(screen.getByRole("button",{name:"移除提及 材料旧版"})).toBeVisible();
  expect(openReadingVersion).not.toHaveBeenCalled();
  submit("此段文字");
  await screen.findByText(/匹配段落/);
  expect(askReadingArticle).toHaveBeenCalledWith("此段文字",{itemId:old.id,versionId:old.versionId},expect.any(AbortSignal));
  expect(searchReadingLibrary).not.toHaveBeenCalled();
});

it("opens actions with a standalone slash and returns focus to the editor on Escape", () => {
  render(<OptionalHost/>);
  const field = screen.getByRole("searchbox");
  fireEvent.change(field,{target:{value:"/"}});
  const actions = screen.getByRole("dialog",{name:"操作"});
  fireEvent.keyDown(actions,{key:"Escape"});
  expect(field).toHaveFocus();
  expect(field).toHaveValue("");
  fireEvent.change(field,{target:{value:"https://example.org/a/b"}});
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("reads attached text and folders only in memory, including when a remote model had been selected", async () => {
  render(<OptionalHost/>); selectMode("openai");
  const file = new File(["First paragraph.\nTarget sentence about attention."],"example.md",{type:"text/markdown"});
  Object.defineProperty(file,"webkitRelativePath",{value:"papers/example.md"});
  fireEvent.change(screen.getByLabelText("选择本机文件夹"),{target:{files:[file]}});
  await screen.findByRole("button",{name:"移除附件 papers/example.md"});
  submit("attention");
  expect(await screen.findByText(/Target sentence about attention/)).toBeVisible();
  expect(searchReadingLibrary).not.toHaveBeenCalled();
  expect(askReadingArticle).not.toHaveBeenCalled();
  expect(converseWithIon).not.toHaveBeenCalled();
  expect(runReadingAgent).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button",{name:"移除附件 papers/example.md"}));
  expect(screen.queryByRole("button",{name:/移除附件/})).toBeNull();
});

it("accepts a pasted webpage and its passage as local context without a fetch or a model call", async () => {
  render(<OptionalHost/>);
  fireEvent.click(within(openOptions()).getByRole("button",{name:/Browser/}));
  fireEvent.change(screen.getByLabelText("网址"),{target:{value:"javascript:alert(1)"}});
  fireEvent.click(screen.getByRole("button",{name:"添加到上下文"}));
  expect(screen.getByRole("alert")).toHaveTextContent("HTTP(S)");
  fireEvent.change(screen.getByLabelText("网址"),{target:{value:"https://example.org/paper"}});
  fireEvent.change(screen.getByLabelText("所选原文（可选）"),{target:{value:"A passage about verification."}});
  fireEvent.click(screen.getByRole("button",{name:"添加到上下文"}));
  expect(screen.getByRole("link",{name:/打开网页/})).toHaveAttribute("href","https://example.org/paper");
  submit("verification");
  expect(await screen.findByText(/A passage about verification/)).toBeVisible();
  expect(searchReadingLibrary).not.toHaveBeenCalled();
  expect(runReadingAgent).not.toHaveBeenCalled();
});

it("opens the local picker for a synced Drive file after showing where it is read", () => {
  render(<OptionalHost/>);
  const input = screen.getByLabelText("选择本机文本文件");
  const click=vi.spyOn(input,"click");
  fireEvent.click(within(openOptions()).getByRole("button",{name:/Drive/}));
  expect(screen.getByRole("dialog",{name:"Drive 同步文件"})).toHaveTextContent("系统文件选择器");
  fireEvent.click(screen.getByRole("button",{name:"选择同步文件"}));
  expect(click).toHaveBeenCalledOnce();
  expect(runReadingAgent).not.toHaveBeenCalled();
});

it("uses the configured model list and reads the real demo budget only when asked", async () => {
  const select = vi.fn();
  vi.mocked(getToolCatalog).mockResolvedValue({tools:[],budget:{spentUsd:.25,limitUsd:5,remainingUsd:4.75,calls:4,pending:true,failClosedLocked:true}});
  render(<ReadingRecall draft="" input={{current:null}} onDraft={vi.fn()} profile="brief" onProfile={vi.fn()}
    onClear={vi.fn()} onChoices={vi.fn()} onOpen={vi.fn()} onJump={vi.fn()} selectedModel="offline" onSelectedModel={select}
    agentModels={[{id:"offline",label:"Local",badge:"本机",mode:"local",model:null,available:true,description:"离线"},
      {id:"remote",label:"Ion · Sol",badge:"示例",mode:"openai",model:"example",available:true,description:"公开摘录"}]}/>);
  const model = screen.getByTestId("ion-model-trigger");
  fireEvent.click(model);
  fireEvent.keyDown(screen.getByRole("dialog",{name:"选择 Agent 模型"}),{key:"Escape"});
  expect(model).toHaveFocus();
  fireEvent.click(model);
  fireEvent.click(screen.getByTestId("ion-model-remote"));
  expect(select).toHaveBeenCalledWith("remote");
  expect(getToolCatalog).not.toHaveBeenCalled();
  fireEvent.click(model);
  fireEvent.click(screen.getByRole("button",{name:"查看项目用量"}));
  expect(await screen.findByText("$4.75")).toBeVisible();
  expect(screen.getByText("待对账，已锁定")).toBeVisible();
  expect(getToolCatalog).toHaveBeenCalledOnce();
});
