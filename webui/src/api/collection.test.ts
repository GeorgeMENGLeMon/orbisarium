import { afterEach, expect, it, vi } from "vitest";
import { workbenchApi } from "./workbench";

const api = workbenchApi.collection!;
afterEach(() => vi.unstubAllGlobals());

it("only treats an HTTP 404 as the legacy Workbench", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(null, {status: 404}))
    .mockResolvedValueOnce(new Response(null, {status: 503}))
    .mockResolvedValueOnce(new Response("<html>not an API</html>"));
  vi.stubGlobal("fetch", fetcher);
  await expect(api.get()).resolves.toBeNull();
  await expect(api.get()).rejects.toThrow("503");
  await expect(api.get()).rejects.toThrow("Invalid collection");
});
it("uses same-origin workbench commands and the existing session token", async () => {
  const fetcher = vi.fn(async (path: string, _init?: RequestInit) =>
    Response.json(path.endsWith("/session") ? {token: "fixture-token"} : {}));
  vi.stubGlobal("fetch", fetcher);
  await api.refresh();
  await api.cancel();
  await api.toggle("cross/list", false);
  const base = "/api/v1/workbench";
  expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
    base + "/session", base + "/collection/refresh", base + "/collection/cancel", base + "/collection/presets/cross%2Flist",
  ]);
  for (const [, init] of fetcher.mock.calls.slice(1)) expect(init).toMatchObject({
    method: "POST", headers: {"X-Workbench-Token": "fixture-token"},
  });
  expect(fetcher.mock.calls.at(-1)?.[1]?.body).toBe('{"enabled":false}');
});
