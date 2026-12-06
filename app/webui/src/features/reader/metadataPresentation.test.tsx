import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AnnotatedSource } from "./AnnotatedSource";
import { fixtureClient } from "../../test/fixtureClient";
import { publicationDay } from "./sourceMarkupPolicy";

async function entry(body: string) {
  const client = fixtureClient();
  const id = (await client.timeline(new URLSearchParams())).items[0].id;
  return { client, entry: { ...await client.reader(id), body, title: "A paper",
    author: "Recorded Author", publishedAt: "2026-10-27T17:35:00+00:00" }, onError: () => {} };
}

describe("metadata presentation preserves source identity and annotation coordinates", () => {
  it("shows the recorded publication calendar day, not a silently shifted local date", () => {
    expect(publicationDay("2026-10-27T17:35:00+00:00")).toBe("2026-10-27");
    expect(publicationDay("2026-02-30T12:00:00Z")).toBeNull();
    expect(publicationDay("10/27/26")).toBeNull();
  });
  it("omits exact leading dates and known author only, not later dates or claims", async () => {
    const body = "# A paper\n\nOctober 27, 2026\n\nRecorded Author\n\nBody paragraph.\n\nOctober 27, 2026";
    const props = await entry(body);
    const { container } = render(<AnnotatedSource {...props} />);
    await screen.findByText("Body paragraph.");
    expect(container.querySelectorAll(".prose p")).toHaveLength(2);
    expect(container.querySelector('[data-annotation-block="line:7"]')).toHaveTextContent("Body paragraph.");
    expect(props.entry.body).toBe(body);
    expect(screen.getAllByText("October 27, 2026")).toHaveLength(1);
  });
  it.each(["October 28, 2026", "10/27/26", "2026", "October 27, 2026: results improved"])(
    "does not guess ambiguous, differing or substantive metadata: %s", async value => {
      render(<AnnotatedSource {...await entry("# A paper\n\n" + value + "\n\nBody")} />);
      expect(await screen.findByText(value)).toBeVisible();
    });
  it("keeps a date carrying an existing annotation visible and at the original locator", async () => {
    const props = await entry("# A paper\n\nOctober 27, 2026\n\nBody");
    await props.client.createAnnotation(props.entry.id, { versionId: props.entry.versionId,
      bodyHash: props.entry.bodyHash!, blockId: "line:3", startOffset: 0, endOffset: 7,
      quoteText: "October", note: "Existing date note" });
    const { container } = render(<AnnotatedSource {...props} />);
    await screen.findByText("Existing date note");
    expect(container.querySelector('[data-annotation-block="line:3"]')).toHaveTextContent("October 27, 2026");
    expect((await props.client.annotations(props.entry.id)).active).toHaveLength(1);
  });
  it("preserves unknown source bylines rather than claiming an author identity", async () => {
    const props = await entry("# A paper\n\nUnresolved Author, Example Lab\n\nBody");
    render(<AnnotatedSource {...props} entry={{...props.entry, author: null}} />);
    expect(await screen.findByText("Unresolved Author, Example Lab")).toBeVisible();
  });
  it("keeps linked metadata because its outbound provenance is not duplicated by plain header text", async () => {
    render(<AnnotatedSource {...await entry("# A paper\n\n[October 27, 2026](https://source.example/release)\n\nBody")} />);
    expect(await screen.findByRole("link", {name: "October 27, 2026"})).toHaveAttribute("href", "https://source.example/release");
  });
});
