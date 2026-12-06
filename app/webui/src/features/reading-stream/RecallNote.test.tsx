import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { workbenchCommand } from "../../api/workbench";
import RecallNote from "./RecallNote";

vi.mock("../../api/workbench", () => ({ workbenchCommand: vi.fn() }));
const command = vi.mocked(workbenchCommand);
const active = {itemId: "a", versionId: "a1", title: "当前文章"};
const other = {itemId: "b", versionId: "b1", title: "对照文章"};
const third = {itemId: "c", versionId: "c1", title: "不选的文章"};
const props = {active, open: [active, other, third], onJump: vi.fn()};
const doc = {id: "e52f1f88-b71f-45ae-a12d-8beb17b71ad5", title: "资料笺：当前文章 / 对照文章",
  kind:"reading_extract", creationMode:"local_excerpt", modelUsed:false, createdAt:"2026-12-05T06:00:00+00:00",
  excerpts: [active, other].map((p,i) => ({...p, sectionId: "s" + (i+1), heading: "发现", quote: "原句 " + i}))};
beforeEach(() => { localStorage.clear(); vi.resetAllMocks(); });
afterEach(() => vi.unstubAllGlobals());

it("creates only on explicit submission of two identities; each citation opens its exact version and quote", async () => {
  const user = userEvent.setup();
  command.mockResolvedValue(doc);
  render(<RecallNote {...props}/>);
  expect(screen.getByText("整理成资料笺").closest("details")).not.toHaveAttribute("open");
  await user.click(screen.getByText("整理成资料笺"));
  const submit = screen.getByRole("button", {name:"新建资料笺"});
  const select = screen.getByRole("combobox", {name:"第二份资料"});
  expect(submit).toBeDisabled();
  await user.selectOptions(select, screen.getByRole("option", {name:/对照文章/}));
  expect(command).not.toHaveBeenCalled();
  await user.click(submit);
  expect(command).toHaveBeenCalledExactlyOnceWith("/reading-stream/tools/note", "POST", {
    requestId: expect.any(String), active: {itemId:"a", versionId:"a1"}, other: {itemId:"b", versionId:"b1"},
  });
  for (const e of doc.excerpts) {
    await user.click(await screen.findByRole("button", {name:new RegExp(e.quote)}));
    expect(props.onJump).toHaveBeenLastCalledWith(e.itemId, e.sectionId, e.versionId, e.quote);
  }
  expect(submit).toBeDisabled();
});

it("reuses the request ID on retry and reopens only the chosen document after remount", async () => {
  const user = userEvent.setup();
  command.mockRejectedValueOnce(new Error("lost response")).mockResolvedValue(doc);
  const {unmount} = render(<RecallNote {...props}/>);
  await user.click(screen.getByText("整理成资料笺"));
  await user.selectOptions(screen.getByRole("combobox", {name:"第二份资料"}), screen.getByRole("option", {name:/对照文章/}));
  const submit = screen.getByRole("button", {name:"新建资料笺"});
  await user.click(submit);
  expect(await screen.findByRole("alert")).toBeVisible();
  await user.click(submit);
  expect(command.mock.calls[0]).toEqual(command.mock.calls[1]);
  expect(await screen.findByText(doc.title)).toBeVisible();
  const storage = JSON.stringify(localStorage);
  expect(storage).toContain(doc.id);
  expect(storage).not.toMatch(/当前文章|原句|不选的文章/);
  unmount();
  command.mockClear();
  render(<RecallNote {...props} open={[]}/>);
  await user.click(screen.getByText("整理成资料笺"));
  expect(command).not.toHaveBeenCalled();
  await user.selectOptions(screen.getByRole("combobox", {name:"已存资料笺"}), doc.id);
  expect(command).toHaveBeenCalledExactlyOnceWith("/reading-stream/notes/" + doc.id, "GET");
  expect(await screen.findByText(doc.title)).toBeVisible();
});

it("drops consent when selected open version changes or active page changes", async () => {
  const user = userEvent.setup();
  const {rerender} = render(<RecallNote {...props}/>);
  await user.click(screen.getByText("整理成资料笺"));
  const choose = () => user.selectOptions(screen.getByRole("combobox", {name:"第二份资料"}), screen.getByRole("option", {name:/对照文章/}));
  await choose();
  rerender(<RecallNote {...props} open={[active, {...other,versionId:"b2"}, third]}/>);
  expect(screen.getByRole("button", {name:"新建资料笺"})).toBeDisabled();
  await choose();
  rerender(<RecallNote {...props} active={third}/>);
  expect(screen.getByRole("button", {name:"新建资料笺"})).toBeDisabled();
  expect(command).not.toHaveBeenCalled();
});

it("authenticates a bodyless GET after refresh and preserves an older source reference", async () => {
  const real = await vi.importActual<typeof import("../../api/workbench")>("../../api/workbench");
  command.mockImplementation(real.workbenchCommand);
  localStorage.setItem("orbisarium.reading-stream.extract-ids.v1", JSON.stringify([doc.id]));
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({token:"demo-token"})).mockResolvedValueOnce(Response.json(doc));
  vi.stubGlobal("fetch", fetch);
  const user = userEvent.setup();
  render(<RecallNote {...props} active={{...active, versionId:"a2"}} open={[]}/>);
  await user.click(screen.getByText("整理成资料笺"));
  await user.selectOptions(screen.getByRole("combobox", {name:"已存资料笺"}), doc.id);
  expect(fetch.mock.calls[0][0]).toBe("/api/v1/workbench/session");
  const [path, options] = fetch.mock.calls[1];
  expect(path).toBe("/api/v1/workbench/reading-stream/notes/" + doc.id);
  expect(options.method).toBe("GET");
  expect(options.body).toBeUndefined();
  expect(options.headers["X-Workbench-Token"]).toBe("demo-token");
  await user.click(await screen.findByRole("button", {name:/原句 0/}));
  expect(props.onJump).toHaveBeenCalledWith("a", "s1", "a1", "原句 0");
});
