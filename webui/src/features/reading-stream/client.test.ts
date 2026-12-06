import { afterEach, expect, it, vi } from "vitest";
import { requestReadingStreamContext } from "./client";

afterEach(() => vi.unstubAllGlobals());

it("sends only the explicitly selected page identities to the local session endpoint", async () => {
  const active = { itemId: "one", versionId: "v1", notes: "private" };
  const other = { itemId: "two", versionId: "v2", body: "not requested" };
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ token: "fixture" }))
    .mockResolvedValueOnce(Response.json({ detail: "Stale version" }, { status: 409 }));
  vi.stubGlobal("fetch", fetch);
  await expect(requestReadingStreamContext({ active, open: [other], includeOpen: true }))
    .rejects.toMatchObject({ status: 409 });
  expect(fetch).toHaveBeenCalledTimes(2);
  const [path, init] = fetch.mock.calls[1];
  expect(path).toBe("/api/v1/workbench/reading-stream/context");
  expect(init.method).toBe("POST");
  expect(init.headers["X-Workbench-Token"]).toBe("fixture");
  expect(JSON.parse(init.body)).toEqual({
    active: { itemId: "one", versionId: "v1" }, open: [{ itemId: "two", versionId: "v2" }], includeOpen: true,
  });
});

it("does not transmit other page references without consent", async () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  const page = { itemId: "one", versionId: "v1" };
  await expect(requestReadingStreamContext({ active: page, open: [page], includeOpen: false }))
    .rejects.toMatchObject({ status: 422 });
  expect(fetch).not.toHaveBeenCalled();
});
