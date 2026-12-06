import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { RequestError, workbenchCommand } from "../../api/workbench";
import type { StreamItem } from "./client";
import { EditorialEditor } from "./EditorialEditor";

vi.mock("../../api/workbench", async original => ({...await original<typeof import("../../api/workbench")>(), workbenchCommand: vi.fn()}));

const post = vi.mocked(workbenchCommand);
const item: StreamItem = {id:"editorial-report", versionId:"v1", kind:"report", publisher:"Orbisarium",
  title:"测试", author:null, avatarUrl:null, publishedAt:null, url:null, citations:[],
  sections:[{id:"s1", heading:"观察", body:"发布段落"}, {id:"s2", heading:"判断", body:"第二节"}]};
const initial = {itemId:item.id, versionId:item.versionId, revision:0, sections:item.sections};
const button = (name:string) => screen.getByRole("button", {name});
const body = () => screen.getByRole("textbox", {name:"第 1 节正文"});
const heading = () => screen.getByRole("textbox", {name:"第 1 节标题"});
const saves = () => post.mock.calls.filter(([path]) => path.endsWith("/save"));
const show = (page:StreamItem = item, publishedSection?:string) => (
  <EditorialEditor item={page} publishedSection={publishedSection}><p>发布正文</p></EditorialEditor>
);

function copy(text:string, title = item.sections[0].heading, revision = 1) {
  return {...initial, revision, sections:[{...item.sections[0], heading:title, body:text}, item.sections[1]]};
}

function deferredCopy() {
  let resolve!: (copy: typeof initial) => void;
  const promise = new Promise<typeof initial>(res => { resolve = res; });
  post.mockReturnValueOnce(promise);
  return resolve;
}

async function ready() {
  await waitFor(() => expect(body()).toBeEnabled());
}

beforeEach(() => { post.mockReset().mockResolvedValue(initial); });

it("shows the article fields immediately but disables them until the private revision loads", async () => {
  const resolve = deferredCopy();
  render(show());
  expect(body()).toHaveValue("发布段落");
  expect(body()).toBeDisabled();
  expect(heading()).toBeDisabled();
  expect(button("保存本地稿")).toBeDisabled();
  await act(async () => resolve(copy("实际保存的版本", "本地标题", 2)));
  expect(body()).toBeEnabled();
  expect(body()).toHaveValue("实际保存的版本");
  expect(heading()).toHaveValue("本地标题");
  expect(screen.getByRole("status")).toHaveTextContent("第 2 版");
  expect(button("保存本地稿")).toBeDisabled();
});

it("edits in place and only writes the changed working copy on explicit save", async () => {
  const user = userEvent.setup();
  render(show());
  await ready();
  expect(screen.queryByRole("button", {name:"编辑本地稿"})).not.toBeInTheDocument();
  expect(screen.queryByText("发布正文")).not.toBeInTheDocument();
  fireEvent.change(heading(), {target:{value:"工作标题"}});
  fireEvent.change(body(), {target:{value:"本地正文"}});
  fireEvent.blur(body());
  expect(saves()).toHaveLength(0);
  expect(screen.queryByRole("button", {name:"请求修改选区"})).not.toBeInTheDocument();
  const saved = copy("本地正文", "工作标题");
  post.mockResolvedValueOnce(saved);
  await user.click(button("保存本地稿"));
  expect(saves()).toEqual([["/reading-stream/editorial/save", "POST",
    {itemId:item.id, versionId:item.versionId, baseRevision:0, sections:saved.sections}, undefined, false]]);
  expect(body()).toHaveValue("本地正文");
  expect(body()).toBeEnabled();
  expect(button("保存本地稿")).toBeDisabled();
  expect(screen.getByRole("status")).toHaveTextContent("第 1 版");
  expect(item.sections[0]).toEqual({id:"s1", heading:"观察", body:"发布段落"});
});

it("fails closed on draft load errors and offers an explicit retry", async () => {
  post.mockRejectedValueOnce(new Error("读取失败"));
  const user = userEvent.setup();
  render(show());
  expect(await screen.findByRole("alert")).toHaveTextContent("读取失败");
  expect(body()).toBeDisabled();
  expect(button("保存本地稿")).toBeDisabled();
  await user.click(button("重试读取本地稿"));
  await ready();
  fireEvent.change(body(), {target:{value:"  "}});
  expect(button("保存本地稿")).toBeDisabled();
  await user.click(button("放弃修改"));
  expect(body()).toHaveValue("发布段落");
  expect(saves()).toHaveLength(0);
});

it("keeps the draft after an unexpected save receipt", async () => {
  const user = userEvent.setup();
  render(show());
  await ready();
  fireEvent.change(body(), {target:{value:"本次改写"}});
  await user.click(button("保存本地稿"));
  expect(await screen.findByRole("alert")).toHaveTextContent("保存结果与当前修改不符");
  expect(body()).toHaveValue("本次改写");
  await user.click(button("放弃修改"));
});

it.each([{kind:"paper"}, {kind:"original"}, {id:"imported-report"}, {url:"https://example.com"}] as const)(
  "passes through ineligible sources (%j) without any draft request", (overrides) => {
    render(show({...item,...overrides}));
    expect(screen.getByText("发布正文")).toBeVisible();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  }
);

it("restores an unsaved draft only on the same item and published version", async () => {
  const user = userEvent.setup();
  const ui = render(show());
  await ready();
  fireEvent.change(body(), {target:{value:"未保存。"}});
  ui.rerender(show({...item, kind:"paper"}));
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  post.mockResolvedValueOnce({...initial, versionId:"v2"});
  ui.rerender(show({...item,versionId:"v2"}));
  await ready();
  expect(body()).toHaveValue("发布段落");
  const requests = post.mock.calls.length;
  ui.rerender(show());
  expect(body()).toHaveValue("未保存。");
  expect(post).toHaveBeenCalledTimes(requests);
  expect(window.dispatchEvent(new Event("beforeunload", {cancelable:true}))).toBe(false);
  await user.click(button("放弃修改"));
  expect(window.dispatchEvent(new Event("beforeunload", {cancelable:true}))).toBe(true);
});

it("preserves the published section view and resumes editing without losing the local draft", async () => {
  const user = userEvent.setup();
  render(show(item, "s1"));
  expect(screen.getByText("发布正文")).toBeVisible();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  await user.click(button("返回本地稿"));
  await ready();
  fireEvent.change(body(), {target:{value:"未保存的编辑"}});
  await user.click(button("查看发布版"));
  expect(screen.getByText("发布正文")).toBeVisible();
  await user.click(button("返回本地稿"));
  expect(body()).toHaveValue("未保存的编辑");
  expect(saves()).toHaveLength(0);
  await user.click(button("放弃修改"));
});

it("preserves a conflicting draft across navigation and a failed reload", async () => {
  const user = userEvent.setup();
  const ui = render(show());
  await ready();
  fireEvent.change(body(), {target:{value:"这份不会被覆盖"}});
  post.mockRejectedValueOnce(new RequestError(409, "本地稿已有新版；当前修改未保存。"));
  await user.click(button("保存本地稿"));
  expect(await screen.findByRole("alert")).toHaveTextContent("已有新版");
  ui.rerender(show(item,"s1"));
  ui.rerender(show());
  expect(body()).toHaveValue("这份不会被覆盖");
  expect(button("保存本地稿")).toBeDisabled();
  const reload = "放弃当前修改并载入新版";
  post.mockRejectedValueOnce(new Error("网络故障"));
  await user.click(button(reload));
  expect(await screen.findByRole("alert")).toHaveTextContent("网络故障");
  expect(body()).toHaveValue("这份不会被覆盖");
  post.mockResolvedValueOnce(copy("另一处已保存"));
  await user.click(button(reload));
  expect(body()).toHaveValue("另一处已保存");
  expect(saves()).toHaveLength(1);
});

it("rejoins an explicit save in flight after leaving and returning", async () => {
  const user = userEvent.setup();
  const ui = render(show());
  await ready();
  fireEvent.change(body(), {target:{value:"请求尚未结束"}});
  const resolve = deferredCopy();
  await user.click(button("保存本地稿"));
  ui.rerender(show({...item, kind:"paper"}));
  ui.rerender(show());
  expect(body()).toHaveValue("请求尚未结束");
  expect(body()).toBeDisabled();
  await act(async () => resolve(copy("请求尚未结束")));
  expect(body()).toBeEnabled();
  expect(body()).toHaveValue("请求尚未结束");
  expect(button("保存本地稿")).toBeDisabled();
  expect(post).toHaveBeenCalledTimes(2);
});
