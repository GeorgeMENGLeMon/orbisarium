import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { workbenchApi, type ReaderEntry } from "../api/workbench";
import { fixtureClient } from "../test/fixtureClient";

const base = "/api/v1/workbench";
async function scenario(capabilities: object | 404 = {enabled: false, readerHandoff: true}) {
  const client = fixtureClient();
  const items = (await client.timeline(new URLSearchParams())).items.slice(0, 3);
  const sources = new Map<string, ReaderEntry>();
  const citations = items.map((item, index) => {
    const quote = "Exact sentence " + index + ".";
    sources.set(item.id, {...item, dataKind: "real", bodyStatus: "available", bodyHash: "hash", contentHash: "hash",
      body: "Intro.\n\nBefore. " + quote + " After.\n\nEnd."});
    return {eventId: item.id, documentId: item.documentId, versionId: item.versionId, title: item.title, quote};
  });
  const run = {id: "saved-run", status: "ready_no_model", documentVersionId: items[0].versionId, citations};
  const posts: RequestInit[] = [];
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") posts.push(init);
    if (url === base + "/session") return Response.json({token: "fixture-session"});
    if (url === base + "/investigations/capabilities") return Response.json(capabilities, {status: capabilities === 404 ? 404 : 200});
    if (url === base + "/investigations" && init?.method === "POST") return Response.json(run, {status: 201});
    if (url === base + "/investigations/" + run.id) return Response.json(run);
    const entry = sources.get(url.slice((base + "/events/").length));
    if (url.startsWith(base + "/events/") && entry) return Response.json(entry);
    return Response.json({error: {message: "Not found"}}, {status: 404});
  });
  vi.stubGlobal("fetch", fetcher);
  client.reader = workbenchApi.reader;
  const writeState = vi.spyOn(client, "state");
  history.replaceState(null, "", "/?workspace=unified&event=" + items[0].id);
  return {client, run, sources, posts, fetcher, writeState};
}
afterEach(() => {vi.unstubAllGlobals(); vi.restoreAllMocks();});

it("opens the current real version, saves one protected command, reloads the receipt and returns from each exact quote", async () => {
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(600);
  const s = await scenario();
  const first = render(<App client={s.client}/>);
  const start = await screen.findByTestId("reader-handoff-start");
  const article = screen.getByRole("article", {name: "Article body"});
  article.scrollTop = 360;
  fireEvent.scroll(article);
  window.dispatchEvent(new Event("pagehide"));
  expect(s.writeState).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", {name: "Save article"})).not.toBeInTheDocument();
  fireEvent.click(start);
  expect(await screen.findByTestId("reader-handoff-status")).toHaveTextContent("材料已就绪 · 未运行模型");
  expect(screen.getByText("人工预置引文")).toBeVisible();
  expect(s.posts).toHaveLength(1);
  expect(s.posts[0].headers).toMatchObject({"X-Workbench-Token": "fixture-session"});
  expect(JSON.parse(String(s.posts[0].body))).toEqual({documentVersionId: s.run.documentVersionId});
  expect(new URL(location.href).searchParams.get("investigation")).toBe(s.run.id);
  first.unmount();
  s.fetcher.mockClear();
  render(<App client={s.client}/>);
  await screen.findByTestId("reader-handoff-status");
  expect(s.fetcher.mock.calls.some(([url]) => url === base + "/investigations/" + s.run.id)).toBe(true);
  for (const [i, citation] of s.run.citations.entries()) {
    fireEvent.click(screen.getAllByTestId("reader-handoff-citation")[i]);
    const mark = await screen.findByTestId("reader-handoff-quote");
    expect(mark).toHaveTextContent(citation.quote);
    expect(mark.closest("[data-reader-version]")).toHaveAttribute("data-reader-version", citation.versionId);
    expect(mark.parentElement).toHaveTextContent("Before. " + citation.quote + " After.");
    fireEvent.click(screen.getByTestId("reader-handoff-materials"));
  }
  fireEvent.click(screen.getByTestId("reader-handoff-return"));
  await screen.findByTestId("reader-handoff-start");
  expect(screen.getByRole("article", {name:"Article body"})).toHaveAttribute("data-reader-version", s.run.documentVersionId);
  expect(s.posts).toHaveLength(1);
  expect(s.writeState).not.toHaveBeenCalled();
});

it("refuses changed and missing citation sources without showing a newer body", async () => {
  const s = await scenario();
  history.replaceState(null, "", location.search + "&investigation=" + s.run.id);
  render(<App client={s.client}/>);
  const [, citation] = s.run.citations;
  const item = s.sources.get(citation.eventId)!;
  s.sources.set(item.id, {...item, versionId: "replacement", body: "Never render replacement"});
  fireEvent.click((await screen.findAllByTestId("reader-handoff-citation"))[1]);
  expect(await screen.findByRole("alert")).toHaveTextContent("版本");
  expect(screen.queryByText("Never render replacement")).not.toBeInTheDocument();
  fireEvent.click(screen.getByTestId("reader-handoff-materials"));
  s.sources.delete(item.id);
  fireEvent.click(screen.getAllByTestId("reader-handoff-citation")[1]);
  expect(await screen.findByRole("alert")).toHaveTextContent("原文不存在");
});

it("distinguishes an unknown receipt from a missing citation without creating a replacement", async () => {
  const s = await scenario();
  history.replaceState(null, "", location.search + "&investigation=unknown");
  render(<App client={s.client}/>);
  expect(await screen.findByRole("alert")).toHaveTextContent("交接记录不存在");
  expect(s.posts).toHaveLength(0);
});

it("never returns to a newer origin, even with a saved run after reload", async () => {
  const s = await scenario();
  const origin = s.run.citations[0];
  const old = s.sources.get(origin.eventId)!;
  s.sources.set(old.id, {...old, versionId: "new-version", body: "Unexpected latest version"});
  history.replaceState(null, "", location.search + "&investigation=" + s.run.id);
  render(<App client={s.client}/>);
  await screen.findByTestId("reader-handoff-status");
  fireEvent.click(screen.getByTestId("reader-handoff-return"));
  expect(await screen.findByRole("alert")).toHaveTextContent("原文章版本已变化");
  expect(screen.queryByText("Unexpected latest version")).not.toBeInTheDocument();
  expect(s.writeState).not.toHaveBeenCalled();
});

it.each([409, 410])("reports a saved receipt's integrity or removal failure (%i), not a missing receipt", async status => {
  const s = await scenario();
  const handle = s.fetcher.getMockImplementation()!;
  s.fetcher.mockImplementation((url, init) => url === base + "/investigations/" + s.run.id ?
    Promise.resolve(Response.json({detail:"Binding failed"}, {status})) : handle(url, init));
  history.replaceState(null, "", location.search + "&investigation=" + s.run.id);
  render(<App client={s.client}/>);
  expect(await screen.findByRole("alert")).toHaveTextContent(status === 409 ? "引文已变化（409）" : "材料已移除（410）");
  expect(screen.queryByTestId("reader-handoff-citation")).not.toBeInTheDocument();
  expect(s.posts).toHaveLength(0);
});

it.each([{enabled: true, readerHandoff: true}, {enabled: false}, 404 as const])("leaves ordinary Reading alone for %o", async caps => {
  const s = await scenario(caps);
  render(<App client={s.client}/>);
  await waitFor(() => expect(s.writeState).toHaveBeenCalled());
  expect(screen.getByRole("button", {name: "Save article"})).toBeVisible();
  expect(screen.queryByTestId("reader-handoff-start")).not.toBeInTheDocument();
});
