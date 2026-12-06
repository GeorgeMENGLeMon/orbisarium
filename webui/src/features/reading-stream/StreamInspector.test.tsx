import { act as flush, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import StreamInspector from "./StreamInspector";
import type { StreamData, StreamItem } from "./client";
import { requestReadingStreamContext } from "./client";

vi.mock("./client", () => ({ requestReadingStreamContext: vi.fn() }));

// Synthetic fixture: evidence lives in the story, not at the paper endpoint.
const story: StreamItem = {
  id: "story", versionId: "v1", kind: "original", title: "报道标题", publisher: "示例编辑部",
  url: null, publishedAt: null, avatarUrl: "https://example.invalid/logo.png", author: null,
  sections: [{ id: "intro", heading: "导语", body: "A" }, { id: "link", heading: "原始论文", body: "B" }], citations: [],
};
const citation = { itemId: "story", versionId: "v1", sectionId: "link", label: "文章中的链接", quote: "原文摘录" };
const paper: StreamItem = { ...story, id: "paper", versionId: "p1", title: "论文标题", kind: "paper" };
const report: StreamItem = { ...story, id: "report", versionId: "r1", title: "编辑报告", kind: "report", citations: [citation] };
const idea: StreamItem = { ...story, id: "idea", title: "编辑猜想", kind: "idea" };
const items = [story, paper, report, idea];
const data: StreamData = {
  items, state: { revealedIds: [], savedIds: [], readIds: [], bookmarks: [], notes: [], hand: "right" },
  graph: { nodes: [...items.map(i => ({ id: i.id, kind: i.kind, label: i.title })),
    { id: "pub", kind: "publisher", label: "发布方节点" }],
    edges: [
      { source: "pub", target: "story", kind: "published", label: "发布", citation: null },
      { source: "story", target: "paper", kind: "source_link", label: "报道链接论文", citation },
      { source: "report", target: "story", kind: "cites", label: "引用原文", citation },
      { source: "idea", target: "story", kind: "hypothesis", label: "假设依据", citation },
    ] },
};
function mount(tab: "outline" | "agent" | "graph", item = story, source = data) {
  const props = { tab, item, data: source, otherOpen: [{itemId: paper.id, versionId: paper.versionId, title: paper.title}],
    onClose: vi.fn(), onJump: vi.fn(), onAction: vi.fn(async () => {}) };
  const inspector = render(<StreamInspector {...props} />);
  if (tab === "agent") {
    fireEvent.click(screen.getByRole("button",{name:"研究工具"}));
    fireEvent.click(screen.getByText("版本草稿与资料核对"));
  }
  return { ...inspector, props, user: userEvent.setup() };
}
describe("contextual stream inspector", () => {
  it("shows icon-led full graph titles without repeating node roles", () => {
    const title = "DeepSeek: Exploring the Limits of Reasoning with Long Context and Verifiable Evidence";
    const active = {...story, title};
    const {container} = mount("graph", active);
    const map = screen.getByRole("group", {name:"一跳关系图"});
    expect(map.querySelector(".si-hub")).toHaveTextContent(title);
    expect(map.querySelector(".si-hub svg")).not.toBeNull();
    expect(within(map).queryByText("本文")).not.toBeInTheDocument();
    expect(within(map).queryByText("发布方")).not.toBeInTheDocument();
    expect(container.querySelector(".si-graph .si-meta")).toBeNull();
    const article = within(map).getByRole("button", {name:"打开文档：论文标题"});
    expect(article.textContent).toBe("论文标题");
    expect(article.querySelector("svg")).not.toBeNull();
  });
  it("shows a captured organization avatar and official address without inventing follow state", () => {
    const logo="/api/v1/workbench/reading-stream/logos/publisher-example";
    const source:StreamData={...data,graph:{...data.graph,nodes:data.graph.nodes.map(n=>n.id==="pub"
      ? {...n,entityType:"organization",avatarUrl:logo,url:"https://example.org/"} : n)}};
    const {container}=mount("graph",story,source);
    expect(container.querySelectorAll(`img[src="${logo}"]`)).toHaveLength(2);
    for (const avatar of container.querySelectorAll(`img[src="${logo}"]`)) {
      expect(avatar.nextElementSibling).toHaveTextContent("发布方节点");
      expect(avatar.parentElement?.textContent).toBe("发布方节点");
    }
    expect(screen.getByRole("link",{name:"example.org"})).toHaveAttribute("href","https://example.org/");
    expect(screen.queryByText("已关注")).not.toBeInTheDocument();
    fireEvent.error(container.querySelector(`img[src="${logo}"]`)!);
    expect(container.querySelectorAll(`img[src="${logo}"]`)).toHaveLength(1);
  });
  it("keeps section navigation distinct from switching the inspector tab or returning to the article title", async () => {
    const {props,user,rerender} = mount("outline");
    const onTabChange = vi.fn(), onTop = vi.fn();
    rerender(<StreamInspector {...props} onTabChange={onTabChange} onTop={onTop}/>);
    await user.click(screen.getByTitle("返回文章顶部"));
    expect(onTop).toHaveBeenCalledOnce();
    screen.getByRole("tab",{name:"大纲"}).focus();
    await user.keyboard("{ArrowRight}");
    expect(onTabChange).toHaveBeenCalledWith("graph");
    expect(screen.getByRole("tab",{name:"关系图"})).toHaveFocus();
    expect(props.onJump).not.toHaveBeenCalled();
    expect(props.onAction).not.toHaveBeenCalled();
  });
  it("keeps search available but unmounts all article tools when returning to the library list", async () => {
    const {props,rerender,user} = mount("agent");
    const slots = {recall: <input type="search" aria-label="找回文章"/>, note: <button>新建资料笺</button>};
    rerender(<StreamInspector {...props} {...slots} libraryOnly/>);
    const search = screen.getByRole("searchbox",{name:"找回文章"});
    await user.type(search,"本地文章");
    expect(search).toHaveValue("本地文章");
    expect(screen.queryByRole("group",{name:"正在共读"})).not.toBeInTheDocument();
    expect(screen.queryByText(story.title)).not.toBeInTheDocument();
    expect(screen.queryByLabelText("调查问题或草稿")).not.toBeInTheDocument();
    expect(screen.queryByText("核对所选资料")).not.toBeInTheDocument();
    expect(screen.queryByText("新建资料笺")).not.toBeInTheDocument();
    expect(props.onAction).not.toHaveBeenCalled();

    rerender(<StreamInspector {...props} {...slots} item={paper} libraryOnly={false}/>);
    await user.click(screen.getByLabelText("当前阅读资料"));
    expect(within(screen.getByRole("group",{name:"正在共读"})).getByText(paper.title)).toBeVisible();
    expect(screen.getByRole("button",{name:"新建资料笺"})).toBeVisible();
  });
  it("reveals the source and its exact version on demand, and discards only unsaved edits", async () => {
    const saved = {...data,state:{...data.state,notes:[{itemId:story.id,versionId:story.versionId,text:"已保存的问题"}]}};
    const {user,props} = mount("agent", story, saved);
    await user.click(screen.getByLabelText("当前阅读资料"));
    const source = screen.getByRole("group",{name:"正在共读"});
    expect(within(source).getByText(story.title)).toBeVisible();
    expect(within(source).getByText(story.publisher)).toBeVisible();
    await user.click(within(source).getByText(story.title));
    expect(within(source).getByText(story.versionId)).toBeVisible();
    const editor = screen.getByRole("textbox",{name:"调查问题或草稿"});
    await user.type(editor,"，还有一处");
    await user.click(screen.getByRole("button",{name:"撤销未保存的修改"}));
    expect(editor).toHaveValue("已保存的问题");
    expect(props.onAction).not.toHaveBeenCalled();
  });
  it("submits only exact version references on request; inclusion is a one-time opt-in", async () => {
    const request = vi.mocked(requestReadingStreamContext);
    const active = {itemId: story.id, versionId: story.versionId};
    const extra = {itemId: paper.id, versionId: paper.versionId};
    const page = { ...active, title: story.title, kind: story.kind, publisher: story.publisher, url: null };
    request.mockReset().mockRejectedValueOnce(new Error("unavailable")).mockResolvedValue({
      active: page, open: [{...page,...extra,title:paper.title}], includeOpen: true,
    });
    const {user} = mount("agent");
    const submit = screen.getByRole("button", {name:"核对所选资料"});
    const scope = screen.getByText("资料范围：仅当前版本");
    expect(screen.getByRole("textbox").compareDocumentPosition(submit) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByLabelText(/包含其他打开的版本/)).not.toBeVisible();
    expect(request).not.toHaveBeenCalled();
    await user.click(submit);
    expect(request).toHaveBeenLastCalledWith({active,open:[],includeOpen:false});
    expect(await screen.findByRole("alert")).toHaveTextContent("未能核对");
    await user.click(scope);
    const include = screen.getByRole("checkbox", {name:/其他打开的版本/});
    expect(include).not.toBeChecked();
    await user.click(include);
    expect(request).toHaveBeenCalledTimes(1);
    await user.click(submit);
    expect(request).toHaveBeenLastCalledWith({active,open:[extra],includeOpen:true});
    expect(await screen.findByText("已核对 2 个版本")).toBeVisible();
    expect(include).not.toBeChecked();
  });
  it("does not show a late receipt on a different version of the same article", async () => {
    let finish!: () => void;
    vi.mocked(requestReadingStreamContext).mockReset().mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve({active:{itemId:story.id,versionId:"v1",title:story.title,kind:story.kind,publisher:story.publisher,url:null}, open:[],includeOpen:false});
    }));
    const {user,props,rerender} = mount("agent");
    await user.click(screen.getByRole("button",{name:"核对所选资料"}));
    rerender(<StreamInspector {...props} item={{...story,versionId:"v2"}}/>);
    await flush(async () => finish());
    expect(screen.queryByText(/已核对/)).toBeNull();
    expect(screen.getByRole("button",{name:"核对所选资料"})).toBeEnabled();
  });
  it("jumps to the exact section and toggles only its version's bookmark", async () => {
    const mark = { itemId: "story", versionId: "v0", sectionId: "intro" };
    const { props, user, rerender } = mount("outline", story, { ...data, state: { ...data.state, bookmarks: [mark] } });
    await user.click(screen.getByRole("button", { name: "导语" }));
    expect(props.onJump).toHaveBeenCalledWith("story", "intro", "v1");
    const action = { type: "bookmark", ...mark, versionId: "v1", value: true };
    await user.click(screen.getByRole("button", { name: "添加星标：导语" }));
    expect(props.onAction).toHaveBeenCalledWith(action);
    rerender(<StreamInspector {...props} data={{ ...data, state: { ...data.state, bookmarks: [{ ...mark, versionId: "v1" }] } }} />);
    await user.click(screen.getByRole("button", { name: "移除星标：导语" }));
    expect(props.onAction).toHaveBeenLastCalledWith({ ...action, value: false });
  });

  it("keeps icon-only tabs named and supports Home and End keyboard navigation", async () => {
    const {props, rerender, user} = mount("outline");
    const onTabChange = vi.fn();
    rerender(<StreamInspector {...props} onTabChange={onTabChange}/>);
    const outline = screen.getByRole("tab", {name:"大纲"});
    const graph = screen.getByRole("tab", {name:"关系图"});
    for (const tab of [outline, graph]) {
      expect(tab.textContent).toBe("");
      expect(tab).toHaveAttribute("title", tab.getAttribute("aria-label"));
    }
    outline.focus();
    await user.keyboard("{End}");
    expect(graph).toHaveFocus();
    expect(onTabChange).toHaveBeenLastCalledWith("graph");
    await user.keyboard("{Home}");
    expect(outline).toHaveFocus();
    expect(onTabChange).toHaveBeenLastCalledWith("outline");
    expect(props.onAction).not.toHaveBeenCalled();
  });

  it("starts with all sections despite existing stars and filters only the current version on demand", async () => {
    const bookmarks = [
      {itemId:"story", versionId:"v1", sectionId:"intro"},
      {itemId:"story", versionId:"v0", sectionId:"link"},
    ];
    const {user, props, rerender} = mount("outline", story, {...data, state:{...data.state, bookmarks}});
    const filter = screen.getByRole("button", {name:"只看星标"});
    expect(filter).toHaveAttribute("aria-pressed", "false");
    expect(filter.textContent).toBe("");
    expect(screen.queryByText(/个段落/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", {name:"原始论文"})).toBeVisible();
    await user.click(filter);
    expect(filter).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", {name:"导语"})).toBeVisible();
    expect(screen.queryByRole("button", {name:"原始论文"})).not.toBeInTheDocument();
    await user.click(filter);
    expect(screen.getByRole("button", {name:"原始论文"})).toBeVisible();
    await user.click(filter);
    rerender(<StreamInspector {...props} item={{...story, versionId:"v2"}}/>);
    expect(screen.getByRole("button", {name:"只看星标"})).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", {name:"原始论文"})).toBeVisible();
    expect(props.onAction).not.toHaveBeenCalled();
  });

  it("expands actual section content independently from exact-version heading navigation", async () => {
    const item = {...story, sections:[
      {id:"intro", heading:"开篇", body:"Actual **opening** body."},
      {id:"link", heading:"原始论文", body:"Actual second paragraph."},
    ]};
    const {user, props, rerender} = mount("outline", item);
    const preview = screen.getByRole("button", {name:"展开正文：开篇"});
    expect(preview).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("opening")).not.toBeInTheDocument();
    preview.focus();
    await user.keyboard("{Enter}");
    expect(preview).toHaveAttribute("aria-expanded", "true");
    const body = document.getElementById(preview.getAttribute("aria-controls")!);
    expect(body).toHaveTextContent("Actual opening body.");
    expect(body?.querySelector("strong")).toHaveTextContent("opening");
    expect(props.onJump).not.toHaveBeenCalled();
    expect(props.onAction).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", {name:"开篇"}));
    expect(props.onJump).toHaveBeenLastCalledWith("story", "intro", "v1");
    expect(preview).toHaveAttribute("aria-expanded", "true");
    await user.click(screen.getByRole("button", {name:"收起正文：开篇"}));
    expect(screen.queryByText("opening")).not.toBeInTheDocument();
    await user.click(preview);
    rerender(<StreamInspector {...props} item={{...item, versionId:"v2"}}/>);
    expect(screen.getByRole("button", {name:"展开正文：开篇"})).toHaveAttribute("aria-expanded", "false");
  });

  it("reports star save failures without changing the mark and permits retry", async () => {
    const {user, props} = mount("outline");
    props.onAction.mockRejectedValueOnce(new Error("offline"));
    const star = screen.getByRole("button", {name:"添加星标：导语"});
    await user.click(star);
    expect(await screen.findByRole("alert")).toHaveTextContent("星标未保存");
    expect(star).toHaveAttribute("aria-pressed", "false");
    expect(star).toBeEnabled();
    await user.click(star);
    expect(props.onAction).toHaveBeenLastCalledWith({type:"bookmark", itemId:"story", versionId:"v1", sectionId:"intro", value:true});
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows only real empty states for a missing section body, absent stars, and no sections", async () => {
    const {user, props, rerender} = mount("outline", {...story, sections:[{id:"intro", heading:"导语", body:""}]});
    await user.click(screen.getByRole("button", {name:"展开正文：导语"}));
    expect(screen.getByText("此节暂无正文。")).toBeVisible();
    await user.click(screen.getByRole("button", {name:"只看星标"}));
    expect(screen.getByText("此版本暂无星标。")).toBeVisible();
    expect(screen.queryByRole("button", {name:"导语"})).not.toBeInTheDocument();
    rerender(<StreamInspector {...props} item={{...story, versionId:"v2", sections:[]}}/>);
    expect(screen.getByText("此版本没有分节。")).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(props.onAction).not.toHaveBeenCalled();
  });

  it("keeps failed drafts editable and never carries them into a different version", async () => {
    const { props, user, rerender, container } = mount("agent");
    const editor = screen.getByRole("textbox", { name: "调查问题或草稿" });
    await user.type(editor, "需要核对哪一段？");
    props.onAction.mockRejectedValueOnce(new Error("offline"));
    await user.click(screen.getByRole("button", { name: "保存草稿" }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(editor).toHaveValue("需要核对哪一段？");
    await user.click(screen.getByRole("button", { name: "保存草稿" }));
    expect(props.onAction).toHaveBeenLastCalledWith({ type: "note", itemId: "story", versionId: "v1", value: "需要核对哪一段？" });
    expect(container.querySelector("img")).toBeNull();
    rerender(<StreamInspector {...props} item={{ ...story, versionId: "v2" }} />);
    expect(screen.getByRole("textbox")).toHaveValue("");
  });

  it("opens related reports and exact citations without creating an agent response", async () => {
    const { props, user, rerender } = mount("agent");
    await user.click(screen.getByText("关联材料"));
    await user.click(screen.getByRole("button", { name: /编辑报告/ }));
    expect(props.onJump).toHaveBeenCalledWith("report", undefined, "r1");
    rerender(<StreamInspector {...props} item={report} />);
    await user.click(screen.getByRole("button", { name: /文章中的链接/ }));
    expect(props.onJump).toHaveBeenLastCalledWith("story", "link", "v1", citation.quote);
    expect(props.onAction).not.toHaveBeenCalled();
  });

  it("keeps link direction and citation destination distinct for keyboard users", async () => {
    const { user, props } = mount("graph", paper);
    expect(screen.getByText(/不代表独立复现/)).toBeVisible();
    expect(screen.queryByText("假设依据")).not.toBeInTheDocument();
    expect(screen.queryByText("编辑报告")).not.toBeInTheDocument();
    const edge = within(screen.getByRole("listitem"));
    const link = edge.getByRole("button", { name: /文章中的链接/ });
    link.focus(); await user.keyboard("{Enter}");
    expect(props.onJump).toHaveBeenCalledWith("story", "link", "v1", citation.quote);
    await user.click(edge.getByRole("button", { name: /报道标题/ }));
    expect(props.onJump).toHaveBeenLastCalledWith("story", undefined, "v1");
  });

  it("draws one titled connector per edge and one native button per neighbor", async () => {
    const { user, props } = mount("graph");
    const map = screen.getByRole("group", { name: "一跳关系图" });
    expect(map.querySelectorAll("svg > g[data-edge] > path")).toHaveLength(4);
    expect(map.querySelector("g[data-edge=source_link] title")).toHaveTextContent("报道链接论文");
    expect(map.querySelector("g[data-edge=hypothesis] title")).toHaveTextContent("假设依据");
    expect(within(map).getAllByRole("button")).toHaveLength(4);
    const pub = within(map).getByRole("button", { name: "查看关系：发布方节点" });
    pub.focus(); await user.keyboard("{Enter}");
    expect(document.activeElement).toHaveTextContent("发布方节点");
    await user.click(within(map).getByRole("button", { name: "打开文档：论文标题" }));
    expect(props.onJump).toHaveBeenCalledWith("paper", undefined, "p1");
  });

  it("renders only supplied edges and shows no source-link legend for an idea", async () => {
    const { rerender, props, user } = mount("graph", idea);
    expect(within(screen.getByRole("list")).getByText("假设依据")).toBeVisible();
    expect(screen.queryByText(/独立复现/)).not.toBeInTheDocument();
    rerender(<StreamInspector {...props} data={{ ...data, graph: { ...data.graph, edges: [] } }} />);
    expect(screen.queryByRole("listitem")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "关闭面板" }));
    expect(props.onClose).toHaveBeenCalledOnce();
  });
});
