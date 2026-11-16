import { describe, expect, it } from "vitest";
import { readerKey, captureAnchor, restoreAnchor } from "./readingContinuity";
import { fixtureClient } from "../../test/fixtureClient";

describe("versioned reading continuity", () => {
  it("never restores a different version or changed displayed body as the same document", async () => {
    const client = fixtureClient();
    const id = (await client.timeline(new URLSearchParams())).items[0].id;
    const item = await client.reader(id);
    expect(readerKey({...item, versionId: "new"})).not.toBe(readerKey(item));
    expect(readerKey({...item, bodyHash: "new"})).not.toBe(readerKey(item));
  });
  it("uses a bounded pixel fallback when a semantic anchor is absent", () => {
    const el = document.createElement("div");
    restoreAnchor(el, {top: 42, block: "missing", offset: -5});
    expect(el.scrollTop).toBe(42);
    expect(captureAnchor(el)).toEqual({top: 42});
  });
});
