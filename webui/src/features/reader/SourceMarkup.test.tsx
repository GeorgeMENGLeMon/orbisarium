import { createHash } from "node:crypto";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fixtureClient } from "../../test/fixtureClient";
import { AnnotatedSource } from "./AnnotatedSource";

afterEach(() => {
  window.getSelection()?.removeAllRanges();
  vi.restoreAllMocks();
});

async function source(body: string, title = "Source title") {
  const client = fixtureClient();
  const { items } = await client.timeline(new URLSearchParams());
  const entry = Object.freeze({
    ...await client.reader(items[0].id), body, title,
    sourceUrl: "https://source.example/articles/current",
    bodyHash: createHash("sha256").update(body).digest("hex"),
  });
  const onError = vi.fn();
  return { entry, client, onError };
}

function select(node: Node, start: number, end: number) {
  const range = document.createRange();
  range.setStart(node, start);
  range.setEnd(node, end);
  window.getSelection()?.removeAllRanges();
  window.getSelection()?.addRange(range);
  fireEvent.mouseUp(node.parentElement!);
}

describe("safe source rendering in the formal Reader", () => {
  it("renders HTML semantics, GFM and native MathML without source presentation or executables", async () => {
    const body = [
      '<style>body{display:none}</style><script>window.untrustedRan=true</script>',
      '<h1>Source title</h1>',
      '<h2 id="foreign" class="external" style="color:red" color="red">HTML section</h2>',
      '<p onclick="alert(1)" data-annotation-block="line:99">A <strong>strong</strong> and <em>emphasized</em> paragraph.</p>',
      '<ul><li>Item</li></ul><blockquote><p>Quotation</p></blockquote>',
      '<figure><img src="https://images.example/x.svg" srcset="https://images.example/y 2x" alt="Figure alt"><figcaption>Caption</figcaption></figure>',
      '<table width="9999"><tbody><tr><td colspan="2" style="color:red">HTML cell</td></tr></tbody></table>',
      '<math display="block" style="color:red"><mrow><msup><mi>x</mi><mn>2</mn></msup><mo>+</mo><mfrac><mn>1</mn><mi>y</mi></mfrac></mrow><annotation-xml encoding="text/html"><img src="/evil"></annotation-xml></math>',
      '<iframe src="/fetch"></iframe><object data="/fetch"></object><embed src="/fetch"><form><input autofocus><button>Submit</button></form><svg><a href="/fetch">SVG</a></svg>',
      '<link rel="stylesheet" href="/source.css"><video poster="/poster"><source src="/movie"></video><audio src="/audio"></audio>',
      '## Markdown section',
      '- [x] Completed\n- [ ] Pending',
      '```js\nconst value = "' + 'long'.repeat(80) + '";\n```',
      '| Field | Value |\n| --- | --- |\n| Preserved | Table |',
    ].join("\n\n");
    const props = await source(body);
    const { container } = render(<AnnotatedSource {...props} />);
    const prose = container.querySelector(".prose")!;
    expect(prose.querySelector("strong")).toHaveTextContent("strong");
    expect(prose.querySelector("em")).toHaveTextContent("emphasized");
    expect(prose.querySelector("blockquote p")).toHaveTextContent("Quotation");
    expect(prose.querySelector("figcaption")).toHaveTextContent("Caption");
    expect(prose.querySelector("math msup")).toHaveTextContent("x2");
    expect(prose.querySelector("math mfrac")).toHaveTextContent("1y");
    expect(prose.querySelector('td[colspan="2"]')).toHaveTextContent("HTML cell");
    expect(screen.getByRole("heading", { name: "Markdown section" })).toBeVisible();
    expect(prose.querySelector("pre code.language-js")).toHaveTextContent("const value");
    expect(prose.querySelectorAll("table")).toHaveLength(2);
    expect(screen.getAllByRole("checkbox")).toHaveLength(2);
    for (const checkbox of screen.getAllByRole("checkbox")) expect(checkbox).toBeDisabled();
    expect(prose.querySelector('script, style, iframe, object, embed, form, button, svg, annotation-xml, img, link, video, audio, source, [style], [onclick], [color], [width], [id], .external, [srcset], [autofocus]')).toBeNull();
    expect(prose).not.toHaveTextContent("window.untrustedRan");
    expect(prose.querySelector('[data-annotation-block="line:99"]')).toBeNull();
    expect(prose.querySelector(".image-reference")).toHaveTextContent("Figure alt");
    expect(props.entry.body).toBe(body);
    expect(props.entry.bodyHash).toBe(createHash("sha256").update(body).digest("hex"));
  });

  it("uses focusable overflow hooks for code, tables and MathML", async () => {
    const props = await source('```text\n' + 'x'.repeat(600) + '\n```\n\n| A | B |\n| --- | --- |\n| x | y |\n\n<math display="block"><mtext>' + 'x'.repeat(600) + '</mtext></math>');
    const { container } = render(<AnnotatedSource {...props} />);
    expect(container.querySelector("pre.source-code-scroll")).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("region", { name: "Source table" })).toHaveClass("source-table-scroll");
    expect(screen.getByRole("region", { name: "Source table" })).toHaveAttribute("tabindex", "0");
    expect(container.querySelector(".source-math-scroll math")?.getAttribute("display")).toBe("block");
    expect(container.querySelector(".source-math-scroll")).toHaveAttribute("tabindex", "0");
  });

  it.each([
    ['# Source title\n\nBody\n\n# Source title', 1],
    ['<figure><img src="/lead" alt="Lead"></figure>\n\n<h1>Source title</h1>\n\nBody', 0],
    ['# **Source** title\n\nBody', 0],
    ['Intro\n\n# Source title', 1],
    ['# Source Title\n\nBody', 1],
    ['# Source  title\n\nBody', 1],
    ['# Source title: subtitle\n\nBody', 1],
  ])("omits only an exact leading duplicate H1: %s", async (body, count) => {
    const props = await source(body);
    const { container } = render(<AnnotatedSource {...props} />);
    expect(container.querySelectorAll(".prose h1")).toHaveLength(count);
    expect(props.entry.body).toBe(body);
  });

  it("allows public source-relative links and explicit image links, never automatic image loads", async () => {
    const props = await source('[Relative](../other)\n\n![Remote](https://images.example/x.png)\n\n<img alt="Relative figure" src="../figure.png">\n\n<a href="https://user:password@example.com/">Credentials</a>\n\n<a href="java&#x73;cript:alert(1)">Script</a>\n\n[Data](data:text/html,evil)\n\n[Local](file:///etc/passwd)\n\n<a href="vbscript:evil">VB</a>');
    const { container } = render(<AnnotatedSource {...props} />);
    expect(screen.getByRole("link", { name: "Relative" })).toHaveAttribute("href", "https://source.example/other");
    expect(screen.getAllByRole("link", { name: "View image" }).map(a => a.getAttribute("href"))).toEqual([
      "https://images.example/x.png", "https://source.example/figure.png",
    ]);
    for (const name of ["Credentials", "Script", "Data", "Local", "VB"]) {
      expect(screen.getByText(name)).toBeVisible();
      expect(screen.queryByRole("link", { name })).not.toBeInTheDocument();
    }
    expect(container.querySelector("img, [src], [srcset]")).toBeNull();
    for (const link of screen.getAllByRole("link")) {
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noreferrer");
    }
  });

  it("retains event navigation and ordinary modified-click behavior", async () => {
    const props = await source('[Related](?event=event_123)\n\n<a href="?event=event_html">HTML related</a>');
    const onOpenEvent = vi.fn();
    const { container, rerender } = render(<AnnotatedSource {...props} onOpenEvent={onOpenEvent} />);
    fireEvent.click(screen.getByRole("link", { name: "Related" }));
    expect(onOpenEvent).toHaveBeenCalledWith("event_123");
    onOpenEvent.mockClear();
    let prevented = true;
    container.addEventListener("click", event => {
      prevented = event.defaultPrevented;
      event.preventDefault(); // Suppress jsdom navigation after checking the Reader handler.
    }, { once: true });
    fireEvent.click(screen.getByRole("link", { name: "Related" }), { ctrlKey: true });
    expect(prevented).toBe(false);
    expect(onOpenEvent).not.toHaveBeenCalled();
    const updated = vi.fn();
    rerender(<AnnotatedSource {...props} onOpenEvent={updated} />);
    fireEvent.click(screen.getByRole("link", { name: "HTML related" }));
    expect(updated).toHaveBeenCalledWith("event_html");
  });
});

describe("original Markdown annotation compatibility", () => {
  const body = '# Source title\n\n## Section\n\nA \u{1f9e0} **bold** &amp; [link](https://example.com) tail.\n\n### Detail\n\nLast paragraph.';

  it("keeps original line IDs and UTF-16 offsets through title omission, save and remount", async () => {
    const props = await source(body);
    const { container, unmount } = render(<AnnotatedSource {...props} />);
    expect([...container.querySelectorAll(".prose [data-annotation-block]")].map(el => el.getAttribute("data-annotation-block"))).toEqual(["line:3", "line:5", "line:7", "line:9"]);
    const paragraph = container.querySelector('[data-annotation-block="line:5"]')!;
    expect(paragraph.textContent).toBe("A \u{1f9e0} bold & link tail.");
    const bold = paragraph.querySelector("strong")!.firstChild!;
    select(bold, 0, 4);
    const button = await screen.findByRole("button", { name: "Highlight selection" });
    expect(container.querySelector('[data-annotation-block="line:5"]')).toBe(paragraph);
    expect(window.getSelection()?.toString()).toBe("bold");
    fireEvent.click(button);
    await screen.findByText("1 saved highlights");
    const saved = (await props.client.annotations(props.entry.id)).active[0];
    expect(saved).toMatchObject({ blockId: "line:5", startOffset: 5, endOffset: 9, quoteText: "bold", versionId: props.entry.versionId, bodyHash: props.entry.bodyHash });
    unmount();
    const restored = render(<AnnotatedSource {...props} />);
    await screen.findByText("1 saved highlights");
    expect(restored.container.querySelector('[data-annotation-block="line:5"]')).toHaveTextContent("A \u{1f9e0} bold & link tail.");
    expect(props.onError).not.toHaveBeenCalled();
  });

  it("restores a pre-existing annotation only at its original offsets and quote", async () => {
    const props = await source(body);
    await props.client.createAnnotation(props.entry.id, { versionId: props.entry.versionId, bodyHash: props.entry.bodyHash, blockId: "line:5", startOffset: 5, endOffset: 9, quoteText: "bold", note: "Existing note" });
    await props.client.createAnnotation(props.entry.id, { versionId: props.entry.versionId, bodyHash: props.entry.bodyHash, blockId: "line:5", startOffset: 5, endOffset: 9, quoteText: "link", note: null });
    const original = document.createRange.bind(document);
    const measured: string[] = [];
    vi.spyOn(document, "createRange").mockImplementation(() => {
      const range = original();
      Object.defineProperty(range, "getClientRects", { value: () => {
        measured.push(range.toString());
        return [new DOMRect(5, 10, 30, 14)];
      } });
      return range;
    });
    const { container } = render(<AnnotatedSource {...props} />);
    await waitFor(() => expect(container.querySelectorAll(".annotation-highlight")).toHaveLength(1));
    expect(measured).toContain("bold");
    expect(screen.getByText("Existing note")).toBeVisible();
  });

  it("disables raw and mixed HTML rather than rebinding old offsets to newly rendered text", async () => {
    const props = await source('# Source title\n\n<p data-annotation-block="line:99">Raw paragraph</p>\n\nbefore <strong>changed</strong> after\n\nSafe paragraph');
    await props.client.createAnnotation(props.entry.id, { versionId: props.entry.versionId, bodyHash: props.entry.bodyHash, blockId: "line:5", startOffset: 0, endOffset: 6, quoteText: "before", note: "Do not rebind" });
    const { container } = render(<AnnotatedSource {...props} />);
    await screen.findByText("1 saved highlights");
    const prose = container.querySelector(".prose")!;
    const raw = screen.getByText("Raw paragraph");
    expect(raw).not.toHaveAttribute("data-annotation-block");
    expect(raw).toHaveAttribute("data-annotation-disabled");
    const mixed = prose.querySelector("strong")!.parentElement!;
    expect(mixed.textContent).toBe("before changed after");
    expect(mixed).not.toHaveAttribute("data-annotation-block");
    expect(prose.querySelector('[data-annotation-block="line:7"]')).toHaveTextContent("Safe paragraph");
    expect(container.querySelector(".annotation-highlight")).toBeNull();
    select(mixed.firstChild!, 0, 6);
    expect(screen.queryByRole("toolbar", { name: "Text annotations" })).not.toBeInTheDocument();
    expect(screen.getByText(/original text locator cannot be preserved/)).toBeVisible();
    expect((await props.client.annotations(props.entry.id)).active).toHaveLength(1);
  });

  it("redraws saved highlights when an unsupported-selection warning moves the source text", async () => {
    const props = await source('Safe **bold** text.\n\n<p>Raw paragraph</p>');
    await props.client.createAnnotation(props.entry.id, { versionId: props.entry.versionId, bodyHash: props.entry.bodyHash, blockId: "line:1", startOffset: 5, endOffset: 9, quoteText: "bold", note: null });
    const original = document.createRange.bind(document);
    vi.spyOn(document, "createRange").mockImplementation(() => {
      const range = original();
      Object.defineProperty(range, "getClientRects", { value: () => [new DOMRect(5,
        document.querySelector(".annotation-status")?.textContent?.includes("locator") ? 60 : 20, 30, 14)] });
      return range;
    });
    const { container } = render(<AnnotatedSource {...props} />);
    await waitFor(() => expect(container.querySelector<HTMLElement>(".annotation-highlight")?.style.top).toBe("20px"));
    select(screen.getByText("Raw paragraph").firstChild!, 0, 3);
    await waitFor(() => expect(container.querySelector<HTMLElement>(".annotation-highlight")?.style.top).toBe("60px"));
  });

  it("does not shift offsets when source-relative image references gain visible links", async () => {
    const props = await source('Before ![diagram](../diagram.png) after.');
    const { container } = render(<AnnotatedSource {...props} />);
    expect(container.querySelector(".prose p")).not.toHaveAttribute("data-annotation-block");
    expect(container.querySelector(".prose p")).toHaveAttribute("data-annotation-disabled");
  });

  it.each(["div", "h4", "pre"])("explicitly disables selection in raw HTML %s nodes", async tag => {
    const props = await source(`<${tag}>Raw text</${tag}>`);
    render(<AnnotatedSource {...props} />);
    const raw = screen.getByText("Raw text");
    expect(raw).toHaveAttribute("data-annotation-disabled");
    select(raw.firstChild!, 0, 3);
    expect(screen.queryByRole("toolbar", { name: "Text annotations" })).not.toBeInTheDocument();
    expect(screen.getByText(/original text locator cannot be preserved/)).toBeVisible();
  });

  it("preserves legacy text and anchors around absolute image references", async () => {
    const props = await source('Before ![diagram](https://images.example/diagram.png) after.');
    const { container } = render(<AnnotatedSource {...props} />);
    const paragraph = container.querySelector(".prose p")!;
    expect(paragraph.textContent).toBe("Before diagram · View image after.");
    expect(paragraph).toHaveAttribute("data-annotation-block", "line:1");
  });
});
