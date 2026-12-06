import { act as flush, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ReadingStream from "./ReadingStream";
import { act, getStream, type StreamData, type StreamItem } from "./client";

vi.mock("./client", () => ({ act: vi.fn(), getStream: vi.fn() }));
vi.mock("./StreamInspector", () => ({ default: ({ tab, item, onJump, onClose }: {
  tab: string; item: StreamItem; onJump: (id: string, section: string, version: string) => void; onClose: () => void;
}) => <div><span>{tab}</span><button onClick={() => onJump(item.id, "second", item.versionId)}>跳到第二节</button>
  <button onClick={() => onJump(item.id, "second", "old")}>旧版本</button><button onClick={onClose}>关闭面板</button></div> }));

const makeItem = (id: string, kind: StreamItem["kind"]): StreamItem => ({
  id, versionId: id + "-v1", kind, publisher: id === "4" ? "来源 3" : "来源 " + id, title: "长标题 " + id,
  author: "作者", avatarUrl: null, publishedAt: "2026-12-05", url: "https://example.org/" + id,
  sections: [{ id: "first", heading: "第一节", body: "正文 **加粗** <script>alert(1)</script>" },
    { id: "second", heading: "第二节", body: "最后一段完整保留。" }], citations: [],
});
let db: StreamData;
beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class {observe() {} disconnect() {}});
  // jsdom does not implement the native dialog methods.
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open",""); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute("open"); };
  localStorage.clear();
  vi.clearAllMocks();
  db = { items: [makeItem("1", "original"), makeItem("2", "report"), makeItem("3", "paper"),
    makeItem("4", "idea"), makeItem("5", "idea"), makeItem("6", "original"), makeItem("7", "paper")],
    state: { hand: "right", revealedIds: ["1","2"], savedIds: [], bookmarks: [], notes: [], readIds: ["1"] },
    graph: { nodes: [], edges: [] } };
  vi.mocked(getStream).mockImplementation(async () => structuredClone(db));
  vi.mocked(act).mockImplementation(async a => {
    if (a.type === "reveal") db.state.revealedIds = db.items.map(i => i.id);
    if (a.type === "read") db.state.readIds.push(a.itemId!);
    if (a.type === "save") db.state.savedIds = a.value ? [a.itemId!] : [];
    if (a.type === "hand") db.state.hand = a.value === "left" ? "left" : "right";
    if (a.type === "bookmark") db.state.bookmarks = a.value ? [{ itemId: a.itemId!, versionId: a.versionId!, sectionId: a.sectionId! }] : [];
    return { state: structuredClone(db.state) };
  });
});
afterEach(() => vi.unstubAllGlobals());

describe("独立阅读流", () => {
  it("pins an exact version on the left, restores it on reload, and unpins without closing it", async () => {
    window.history.replaceState(null,"","/reading-stream.html?item=1");
    const ui = render(<ReadingStream/>);
    await screen.findByRole("tab",{name:"长标题 1（1-v1）"});
    fireEvent.click(screen.getByTestId("stream-item-2"));
    await screen.findByRole("tab",{name:"长标题 2（2-v1）"});
    vi.mocked(act).mockClear();
    fireEvent.click(screen.getByRole("button",{name:"固定标签：长标题 2"}));
    const order = () => screen.getAllByRole("tab").map(tab => tab.getAttribute("aria-label"));
    expect(order()).toEqual(["长标题 2（2-v1）","长标题 1（1-v1）"]);
    expect(screen.getByRole("tab",{selected:true})).toHaveAccessibleName("长标题 2（2-v1）");
    expect(screen.queryByRole("button",{name:/关闭版本：长标题 2/})).not.toBeInTheDocument();
    expect(act).not.toHaveBeenCalled();
    expect(db.state.savedIds).toEqual([]);
    ui.unmount();
    window.history.replaceState(null,"","/reading-stream.html?item=1");
    render(<ReadingStream/>);
    await screen.findByRole("tab",{name:"长标题 1（1-v1）"});
    expect(order()).toEqual(["长标题 2（2-v1）","长标题 1（1-v1）"]);
    fireEvent.click(screen.getByRole("button",{name:"取消固定标签：长标题 2"}));
    expect(order()).toEqual(["长标题 1（1-v1）","长标题 2（2-v1）"]);
    expect(screen.getByRole("button",{name:/关闭版本：长标题 2/})).toBeInTheDocument();
  });

  it("changes the reading view without opening, revealing or reading a different article", async () => {
    render(<ReadingStream/>);
    await screen.findByTestId("stream-item-2");
    const views = () => fireEvent.click(screen.getByRole("button",{name:"切换阅读视图"}));
    views();
    fireEvent.click(within(screen.getByRole("dialog",{name:"阅读视图"})).getByRole("button",{name:"未读"}));
    expect(screen.queryByTestId("stream-item-1")).not.toBeInTheDocument();
    expect(screen.getByTestId("stream-item-2")).toBeVisible();
    views();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button",{name:"论文"}));
    expect(screen.getByText("当前视图没有这个类型的文章。")).toBeVisible();
    expect(within(screen.getByTestId("stream-reader")).getByRole("heading",{name:"长标题 1"})).toBeVisible();
    expect(act).not.toHaveBeenCalled();
    views();
    fireEvent.keyDown(screen.getByRole("dialog"),{key:"Escape"});
    expect(screen.getByRole("button",{name:"切换阅读视图"})).toHaveFocus();
  });
  it("reveals the complete arrival without changing the open edition, reading position or read receipt", async () => {
    render(<ReadingStream />);
    const reader = screen.getByTestId("stream-reader");
    await within(reader).findByRole("heading", { name: "长标题 1" });
    reader.scrollTop = 155;
    const avatars = screen.getByTestId("stream-arrivals").querySelector(".rs-arrival-circles")!;
    expect(avatars.children).toHaveLength(4);
    expect(avatars.lastElementChild).toHaveTextContent("+1");
    expect(avatars.getAttribute("title")?.split("、").filter(name => name === "来源 3")).toHaveLength(1);
    db.items.push(makeItem("8", "paper"));
    await flush(async () => { window.dispatchEvent(new Event("focus")); });
    expect(reader.scrollTop).toBe(155);
    expect(within(reader).getByRole("heading", { name: "长标题 1" })).toBeInTheDocument();
    expect(act).not.toHaveBeenCalled();
    expect(screen.getByTestId("stream-arrivals")).toHaveTextContent("展开 6 篇");
    fireEvent.click(screen.getByTestId("stream-arrivals"));
    await screen.findByTestId("stream-item-8");
    expect(screen.queryByTestId("stream-arrivals")).not.toBeInTheDocument();
    expect(within(reader).getByRole("heading", { name: "长标题 1" })).toBeVisible();
    expect(reader.scrollTop).toBe(155);
    expect(db.state.readIds).toEqual(["1"]);
    expect(screen.getByTestId("stream-item-4")).toHaveTextContent("Idea");
    expect(screen.getByTestId("stream-item-3")).toHaveTextContent("论文");
    expect(screen.getByTestId("stream-item-2")).toHaveTextContent("Report");
    expect(screen.getByTestId("stream-item-1")).toHaveTextContent("原文");
  });

  it("handles a last batch of one without inventing arrivals", async () => {
    db.state.revealedIds = ["1","2","3","4","5","6"];
    render(<ReadingStream />);
    const notice = await screen.findByTestId("stream-arrivals");
    expect(notice).toHaveTextContent("展开 1 篇");
    fireEvent.click(notice);
    await screen.findByTestId("stream-item-7");
    expect(screen.queryByTestId("stream-arrivals")).not.toBeInTheDocument();
  });

  it("sorts by publication independently of opening and arrival order; row favorites do not select", async () => {
    db.items[0].publishedAt = "2026-11-24";
    db.items[1].publishedAt = null;
    db.items[2].publishedAt = "2026-12-04";
    db.items[3].publishedAt = "2026-12-05";
    db.items[4].publishedAt = "2026-12-04";
    db.state.revealedIds = ["1", "2", "5"];
    render(<ReadingStream />);
    await screen.findByRole("heading", {name: "长标题 1"});
    const order = () => screen.getAllByTestId(/^stream-item-/).map(n => n.getAttribute("data-testid")!.slice(12));
    expect(order()).toEqual(["5","1","2"]);
    fireEvent.click(screen.getByTestId("stream-favorite-2"));
    await waitFor(() => expect(screen.getByTestId("stream-favorite-2")).toHaveAttribute("aria-pressed","true"));
    expect(screen.getByRole("heading", {name:"长标题 1"})).toBeVisible();
    fireEvent.click(screen.getByTestId("stream-arrivals"));
    await screen.findByTestId("stream-item-7");
    expect(order()).toEqual(["4","6","7","3","5","1","2"]);
    for (const id of ["3","5"]) {
      const entry = screen.getByTestId("stream-item-"+id).closest(".rs-entry")!;
      expect(entry.querySelector("time")).toHaveAttribute("datetime","2026-12-04");
      expect(entry.querySelector("time")).toHaveTextContent("2026-12-04");
    }
    expect(screen.getByTestId("stream-item-2").closest(".rs-entry")).toHaveTextContent("日期未提供");
  });

  it("separates article bookmarks from the colleague identity and returns to the same tab", async () => {
    render(<ReadingStream/>);
    const rowSave = await screen.findByRole("button",{name:"收藏：长标题 1"});
    for (const button of [rowSave, screen.getByTestId("nav-saved")]) {
      expect(button.querySelector(".lucide-bookmark")).not.toBeNull();
    }
    const dock = within(screen.getByTestId("stream-actions")).getAllByRole("button");
    expect(dock.map(button => button.dataset.testid)).toEqual(["stream-save","stream-agent","stream-outline"]);
    const colleague = screen.getByRole("button",{name:"Ion · 研究同事"});
    expect(colleague).toBe(dock[1]);
    expect(colleague.querySelector(".rs-colleague-mark circle")).not.toBeNull();
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    fireEvent.click(colleague);
    expect(screen.getByRole("dialog",{name:"Ion 工作窗"})).toBeVisible();
    fireEvent.pointerDown(screen.getByTestId("stream-arrivals"));
    expect(colleague).toHaveAttribute("aria-pressed","true");
    fireEvent.pointerDown(screen.getByTestId("stream-reader"));
    expect(colleague).toHaveAttribute("aria-pressed","true");
    expect(screen.getByRole("dialog",{name:"Ion 工作窗"})).toBeVisible();
    fireEvent.click(colleague);
    expect(colleague).toHaveAttribute("aria-pressed","false");
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
  });

  it("syncs the row, article header and footer bookmarks via savedIds in both directions", async () => {
    render(<ReadingStream/>);
    const row = await screen.findByTestId("stream-favorite-1");
    const header = screen.getByTestId("stream-source-save");
    const footer = screen.getByTestId("stream-save");
    const all = [row,header,footer];
    for (const button of all) expect(button.querySelector(".lucide-bookmark")).not.toBeNull();
    expect(screen.getByRole("button",{name:"添加书签：第二节"}).querySelector(".lucide-star")).not.toBeNull();
    for (const [button,value] of [[row,true],[header,false],[footer,true],[row,false]] as const) {
      fireEvent.click(button);
      await waitFor(() => all.forEach(control => expect(control).toHaveAttribute("aria-pressed",String(value))));
      expect(act).toHaveBeenLastCalledWith({type:"save",itemId:"1",versionId:"1-v1",value});
      expect(db.state.savedIds).toEqual(value ? ["1"] : []);
    }
    expect(db.state.bookmarks).toEqual([]);
  });

  it.each(["rail","mobile reader"])("restores focus to the settings opener in the %s", async surface => {
    if (surface === "mobile reader") {
      vi.stubGlobal("matchMedia",() => ({matches:true,addEventListener(){},removeEventListener(){}}));
      window.history.replaceState(null,"","/reading-stream.html?item=1");
    }
    render(<ReadingStream/>);
    await screen.findByRole("heading",{name:"长标题 1"});
    const tools = surface === "rail" ? screen.getByRole("navigation") : document.querySelector<HTMLElement>(".rs-reader-head")!;
    const trigger = within(tools).getByRole("button",{name:"设置"});
    fireEvent.click(trigger);
    const dialog = screen.getByRole("dialog",{name:"设置"});
    expect(dialog).toHaveAttribute("open");
    expect(screen.getByTestId("reading-stream")).toHaveAttribute("data-panel","false");
    expect(within(dialog).getByRole("button",{name:"关闭设置"})).toHaveFocus();
    fireEvent.keyDown(dialog,{key:"k",ctrlKey:true});
    expect(dialog).toBeVisible();
    expect(screen.getByTestId("stream-agent")).toHaveAttribute("aria-pressed","false");
    if (surface === "mobile reader") {
      fireEvent.click(within(dialog).getByRole("radio",{name:"Left"}));
      await waitFor(() => expect(screen.getByTestId("reading-stream")).toHaveAttribute("data-hand","left"));
    }
    fireEvent(dialog,new Event("cancel",{cancelable:true}));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
    fireEvent.click(trigger);
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button",{name:"关闭设置"}));
    expect(trigger).toHaveFocus();
  });

  it("loads a direct section link without revealing a batch, renders safe full text and preserves version-bound jumps", async () => {
    window.history.replaceState(null, "", "/reading-stream.html?item=3#second");
    db.items[2].url = "javascript:alert(1)";
    db.items[2].avatarUrl = "https://outside.example/tracker.png";
    render(<ReadingStream />);
    const reader = screen.getByTestId("stream-reader");
    await within(reader).findByRole("heading", { name: "长标题 3" });
    expect(reader.querySelector("script,a[href^='javascript:']")).toBeNull();
    expect(reader.querySelector("img")).toBeNull();
    expect(within(reader).getByText("最后一段完整保留。")).toBeVisible();
    expect(act).not.toHaveBeenCalledWith({ type: "reveal" });
    fireEvent.click(screen.getByTestId("stream-outline"));
    fireEvent.click(screen.getByText("旧版本"));
    expect(screen.getByRole("alert")).toHaveTextContent("未找到对应版本");
    fireEvent.click(screen.getByText("跳到第二节"));
    expect(window.location.hash).toBe("#second");
    fireEvent.click(screen.getByText("关闭面板"));
    expect(screen.queryByTestId("stream-inspector")).not.toBeInTheDocument();
  });

  it("saves articles separately from section bookmarks and places controls according to the persisted hand", async () => {
    render(<ReadingStream />);
    await screen.findByRole("heading", { name: "长标题 1" });
    fireEvent.click(screen.getByRole("button", { name: "添加书签：第二节" }));
    await screen.findByRole("button", { name: "移除书签：第二节" });
    expect(act).toHaveBeenCalledWith({ type: "bookmark", itemId: "1", versionId: "1-v1", sectionId: "second", value: true });
    expect(screen.getByTestId("stream-save")).toHaveAttribute("aria-pressed","false");
    fireEvent.click(screen.getByTestId("stream-save"));
    await waitFor(() => expect(screen.getByTestId("stream-save")).toHaveAttribute("aria-pressed","true"));
    fireEvent.click(screen.getByTestId("nav-saved"));
    expect(screen.queryByTestId("stream-item-2")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", {name:"设置"}));
    fireEvent.click(screen.getByRole("radio", {name:"Left"}));
    await waitFor(() => expect(screen.getByTestId("reading-stream")).toHaveAttribute("data-hand","left"));
    fireEvent.click(screen.getByRole("radio", {name:"浅色"}));
    expect(screen.getByTestId("reading-stream")).toHaveAttribute("data-theme","light");
  });

  it.each([
    ["引用文字只出现一次。", true],
    ["引用文字，再次引用文字。", false],
    ["没有对应的引文。", false],
  ])("opens the cited version from the article and highlights only unique quotes: %s", async (body, unique) => {
    db.items[0].sections[1].body = body;
    db.items[1].citations = [{ itemId: "1", versionId: "1-v1", sectionId: "second", label: "编辑引用", quote: "引用文字" }];
    window.history.replaceState(null, "", "/reading-stream.html?item=2");
    render(<ReadingStream />);
    fireEvent.click(await screen.findByTestId("stream-citation-0"));
    await screen.findByRole("heading", {name: "长标题 1"});
    expect(window.location.search).toContain("version=1-v1");
    expect(window.location.hash).toBe("#second");
    expect(!!screen.queryByTestId("reader-handoff-quote")).toBe(unique);
  });

  it("keeps a stale citation on its report and refuses to open a different source version", async () => {
    db.items[1].citations = [{ itemId: "1", versionId: "missing", sectionId: "first", label: "旧版本引用", quote: "正文" }];
    window.history.replaceState(null, "", "/reading-stream.html?item=2");
    render(<ReadingStream />);
    fireEvent.click(await screen.findByTestId("stream-citation-0"));
    expect(screen.getByRole("alert")).toHaveTextContent("未找到对应版本");
    expect(screen.getByRole("heading", {name:"长标题 2"})).toBeVisible();
  });

  it("keeps the opening anchor and paper revision label without repeating a synthetic heading", async () => {
    db.items[2].sections[0].heading = "开篇";
    db.items[2].versionLabel = "v3 · 2026-12-04";
    window.history.replaceState(null, "", "/reading-stream.html?item=3#first");
    render(<ReadingStream />);
    expect(await screen.findByText("v3 · 2026-12-04")).toBeVisible();
    expect(screen.getByTestId("stream-section-first")).toHaveAttribute("id", "first");
    expect(screen.queryByRole("heading", {name:"开篇"})).not.toBeInTheDocument();
  });

  it("does not mark an unseen article read in the mobile list", async () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
    db.state.readIds = [];
    render(<ReadingStream />);
    await screen.findByTestId("stream-item-1");
    expect(act).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId("stream-item-2"));
    await waitFor(() => expect(act).toHaveBeenCalledWith({ type: "read", itemId: "2", versionId: "2-v1", value: true }));
    expect(screen.getByTestId("reading-stream")).toHaveAttribute("data-view","reader");
  });

  it("omits only the leading exact title and retains the original section anchor and body", async () => {
    const paper = db.items[2];
    paper.sections[0].heading = "  " + paper.title + "  ";
    paper.sections[1].heading = paper.title + "：方法";
    window.history.replaceState(null,"","/reading-stream.html?item=3#first");
    render(<ReadingStream/>);
    await screen.findByRole("heading",{name:paper.title});
    expect(screen.getAllByRole("heading",{name:paper.title})).toHaveLength(1);
    expect(screen.getByRole("heading",{name:paper.title+"：方法"})).toBeVisible();
    expect(screen.getByTestId("stream-section-first")).toHaveTextContent("加粗");
    // Opening-section stars remain in the outline; the header bookmark saves the article.
    expect(screen.getByTestId("stream-source-save")).toHaveAccessibleName("收藏文章");
    expect(window.location.hash).toBe("#first");
  });

  it("keeps a failed reveal retryable and does not change the selected item", async () => {
    vi.mocked(act).mockRejectedValueOnce(new Error("offline"));
    render(<ReadingStream />);
    fireEvent.click(await screen.findByTestId("stream-arrivals"));
    expect(await screen.findByRole("alert")).toHaveTextContent("更改未保存");
    expect(screen.getByRole("heading", { name: "长标题 1" })).toBeVisible();
    fireEvent.click(screen.getByTestId("stream-arrivals"));
    await screen.findByTestId("stream-item-3");
    expect(screen.getByRole("heading",{name:"长标题 1"})).toBeVisible();
  });
});
