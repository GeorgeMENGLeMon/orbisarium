import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FocusedMedia } from "./FocusedMedia";
import type { FocusedBlock, StreamItem } from "./client";

const hash = "5".repeat(64);
const original = "https://publisher.example/board.jpg";
const body = "Before.\n\n![Board](" + original + ")\n\nBoard caption.\n\nAfter.";
const image: FocusedBlock = {kind:"images", start:2, end:5, captionLine:4,
  images:[{assetId:hash, alt:"Board", sourceUrl:original}]};

function show(block: FocusedBlock = image, quote?: string, versionId = "v1", text = body) {
  const section = {id:"s12", heading:"Machines", body:text};
  const item: StreamItem = {id:"doc", versionId:"v1", kind:"original", url:original, title:"Article", publisher:"Source",
    publishedAt:null, author:null, avatarUrl:null, citations:[], sections:[section],
    focusedMedia:{versionId, sections:{s12:[block]}}};
  return render(<section id={section.id}><FocusedMedia item={item} section={section} sourceUrl={item.url} citationQuote={quote}/></section>);
}

describe("versioned focused media", () => {
  it("keeps the section, original block locators and caption in source order", () => {
    const {container} = show(image, "caption");
    const section = container.querySelector("section")!;
    expect([...section.children].map(e => e.tagName)).toEqual(["P", "FIGURE", "P"]);
    expect(section.firstElementChild).toHaveAttribute("data-annotation-block", "line:1");
    expect(section.lastElementChild).toHaveAttribute("data-annotation-block", "line:7");
    expect(screen.getByTestId("reader-handoff-quote").closest("figcaption")?.textContent).toBe("Board caption.");
    expect(screen.getByRole("img")).toHaveAttribute("src", "/api/v1/workbench/reading-stream/asset/v1?media=" + hash);
  });
  it("keeps a quote crossing the media boundary searchable as exact stored text", () => {
    const quote = "Board caption.\n\nAfter.";
    show(image, quote);
    expect(screen.getByTestId("reader-handoff-quote").textContent).toBe(quote);
  });
  it("never loads an untrusted URL, a stale edition or a broken-slot replacement", () => {
    const {unmount} = show({...image, images:[{...image.images[0], assetId:original}]});
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByRole("link")).toHaveAttribute("href", original);
    unmount();
    const stale = show(image, undefined, "v0");
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByText("After.")).toBeInTheDocument();
    stale.unmount();
    show();
    fireEvent.error(screen.getByRole("img"));
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByText(/本地图像无法显示/)).toBeInTheDocument();
  });
  it("marks a genuine figure label without reprinting its Markdown transcript", () => {
    const block: FocusedBlock = {start:2, end:5, kind:"diagram", label:"Loop", tree:{
      tag:"figure", classes:["monitoring-diagram"], children:[{tag:"p", classes:["item-title"], children:["Verify"]}]}};
    const {container} = show(block, "Verify", "v1", "Before.\n\nLoop\n\nVerify\n\nAfter.");
    expect(screen.getAllByText("Verify")).toHaveLength(1);
    expect(screen.getByTestId("reader-handoff-quote").closest("figure")).not.toBeNull();
    expect(container.querySelector("figcaption")).toHaveTextContent("Loop");
  });
});
