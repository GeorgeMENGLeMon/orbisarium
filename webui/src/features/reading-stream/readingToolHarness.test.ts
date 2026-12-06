import { beforeEach, expect, it, vi } from "vitest";
import { workbenchCommand } from "../../api/workbench";
import { openReadingVersion, runReadingAgent, searchReadingLibrary } from "./readingToolHarness";
import { describeReadingHit, readingProfiles } from "./readingInstructions";

vi.mock("../../api/workbench", () => ({workbenchCommand: vi.fn()}));
const post = vi.mocked(workbenchCommand);
const ref = {itemId: "article", versionId: "version-2"};
const hit = {...ref, title: "Experiment", publisher: "Source", excerpt: "The authors compared two runs.", reason: "标题匹配"};
beforeEach(() => vi.resetAllMocks());

const search = {status:"found",candidates:[hit]};
const intent = {...ref,action:"open_in_reader",title:hit.title,publisher:hit.publisher,example:null};
it("sends only query and reference date through the existing workbench session", async () => {
  post.mockResolvedValueOnce({search,intent});
  const signal = new AbortController().signal;
  await expect(runReadingAgent("查找文章","2026-12-05",signal)).resolves.toEqual({search,intent});
  expect(post).toHaveBeenCalledExactlyOnceWith("/reading-stream/tools/agent","POST",{query:"查找文章",referenceDate:"2026-12-05"},signal);
});

it("reuses the local command session and preserves the disabled response without retries", async () => {
  const real = await vi.importActual<typeof import("../../api/workbench")>("../../api/workbench");
  post.mockImplementation(real.workbenchCommand);
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({token:"synthetic-session"}))
    .mockResolvedValueOnce(Response.json(search))
    .mockResolvedValueOnce(Response.json({detail:"reading_agent_disabled"},{status:503}));
  vi.stubGlobal("fetch",fetch);
  try {
    await searchReadingLibrary("材料","2026-12-05");
    await expect(runReadingAgent("材料","2026-12-05")).rejects.toMatchObject({status:503,message:"reading_agent_disabled"});
    expect(fetch.mock.calls.map(([path]) => path)).toEqual([
      "/api/v1/workbench/session","/api/v1/workbench/reading-stream/tools/search","/api/v1/workbench/reading-stream/tools/agent"
    ]);
    for (const [,options] of fetch.mock.calls.slice(1)) {
      expect(options.method).toBe("POST");
      expect(options.headers["X-Workbench-Token"]).toBe("synthetic-session");
      expect(JSON.parse(options.body)).toEqual({query:"材料",referenceDate:"2026-12-05"});
    }
  } finally { vi.unstubAllGlobals(); }
});

it.each([
  {search,intent:null},
  {search,intent:{...intent,action:"navigate"}},
  {search,intent:{...intent,itemId:"other"}},
  {search,intent:{...intent,versionId:"newest"}},
  {search:{status:"ambiguous",candidates:[hit]},intent},
  {search:{status:"not_found",candidates:[]},intent},
  {search:{status:"found",candidates:[hit,hit]},intent},
  {search:{status:"ambiguous",candidates:[{...hit,versionId:""}]},intent:null},
])("rejects inconsistent agent replies before navigation", async response => {
  post.mockResolvedValueOnce(response);
  await expect(runReadingAgent("材料","2026-12-05")).rejects.toThrow();
  expect(post).toHaveBeenCalledTimes(1);
});

it("only transmits the query or exact reference, never source text or the other open tabs", async () => {
  post.mockResolvedValueOnce({status: "found", candidates: [hit]});
  await searchReadingLibrary("Experiment", "2026-12-05");
  expect(post).toHaveBeenNthCalledWith(1, "/reading-stream/tools/search", "POST", {query:"Experiment", referenceDate:"2026-12-05"}, undefined);
  post.mockResolvedValueOnce({...ref, action:"open_in_reader"});
  await openReadingVersion(hit);
  expect(post).toHaveBeenNthCalledWith(2, "/reading-stream/tools/open", "POST", ref, undefined);
});

it("does not dispatch a swapped version even when the reply claims success", async () => {
  post.mockResolvedValueOnce({...ref, versionId:"different", action:"open_in_reader"});
  await expect(openReadingVersion(ref)).rejects.toThrow("不符");
});

it("changes the reading lens without inventing content for a missing passage", () => {
  const answers = readingProfiles.map(p => describeReadingHit(p.id, hit));
  expect(new Set(answers).size).toBe(3);
  for (const p of readingProfiles) {
    expect(describeReadingHit(p.id,hit)).toContain(hit.excerpt);
    expect(describeReadingHit(p.id,{...hit,excerpt:""})).toContain("没有可展示的摘录");
  }
});
