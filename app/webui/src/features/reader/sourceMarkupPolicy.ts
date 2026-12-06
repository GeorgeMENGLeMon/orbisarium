import type { Element, Nodes, Root } from "hast";
import { defaultUrlTransform } from "react-markdown";
import rehypeRaw from "rehype-raw";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import type { PluggableList } from "unified";

// The tested ReaderBody allowlist: preserve semantics, never source presentation.
const sourceSchema = {
  ...defaultSchema,
  tagNames: [...(defaultSchema.tagNames ?? []).filter(tag => tag !== "source"), "figure", "figcaption",
    "math", "mrow", "mi", "mn", "mo", "mtext", "msub", "msup", "msubsup", "mfrac", "msqrt", "mroot",
    "mover", "munder", "munderover", "mtable", "mtr", "mtd", "mspace", "semantics"],
  attributes: {
    "*": ["lang", "title", ["dir", "ltr", "rtl", "auto"]],
    a: ["href"],
    img: ["src", "alt"],
    code: [["className", /^language-/]],
    ol: ["start"],
    ul: [["className", "contains-task-list"]],
    li: [["className", "task-list-item"]],
    input: [["type", "checkbox"], "checked", "disabled"],
    th: ["scope", "colSpan", "rowSpan"],
    td: ["colSpan", "rowSpan", "headers"],
    time: ["dateTime"],
    math: [["display", "inline", "block"]],
  },
  strip: ["script", "style", "iframe", "object", "embed", "form", "template", "svg", "annotation", "annotation-xml", "noscript", "source", "video", "audio"],
};

export const unavailableAnnotation =
  "Annotations are unavailable for this source block because its original text locator cannot be preserved.";

export function publicSourceUrl(value: string | undefined, sourceUrl: string | null) {
  if (!value) return null;
  try {
    const url = sourceUrl ? new URL(value, sourceUrl) : new URL(value);
    return /^https?:$/.test(url.protocol) && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}

function walk(node: Nodes, visit: (node: Element) => void) {
  if (node.type === "element") visit(node);
  if ("children" in node) for (const child of node.children) walk(child, visit);
}

function hasRaw(node: Nodes): boolean {
  return node.type === "raw" || ("children" in node && node.children.some(hasRaw));
}

function textOf(node: Nodes): string {
  return node.type === "text" ? node.value : "children" in node ? node.children.map(textOf).join("") : "";
}

function displayedText(node: Nodes, legacy: boolean, sourceUrl: string | null): string {
  if (node.type === "element" && node.tagName === "img") {
    const src = defaultUrlTransform(String(node.properties.src ?? ""));
    const linked = legacy ? src.startsWith("http") : Boolean(publicSourceUrl(src, sourceUrl));
    return String(node.properties.alt || "Source illustration") + (linked ? " · View image" : "");
  }
  return node.type === "text" ? node.value : "children" in node
    ? node.children.map(child => displayedText(child, legacy, sourceUrl)).join("") : "";
}

const isBlank = (node: Nodes) => node.type === "text" && !node.value.trim();
function isLeadingMedia(node: Nodes): boolean {
  return node.type === "element" && (node.tagName === "img" || node.tagName === "figure" ||
    (["p", "a"].includes(node.tagName) && node.children.length > 0 &&
      node.children.every(child => isBlank(child) || isLeadingMedia(child))));
}

function locator(node: Element) {
  const start = node.position?.start.offset;
  const end = node.position?.end.offset;
  return start === undefined || end === undefined ? null : `${node.tagName}:${start}:${end}`;
}

const canAnnotate = (node: Element) => ["p", "h2", "h3"].includes(node.tagName);

export type SourceMetadata = {
  publishedAt?: string | null;
  author?: string | null;
  protectedBlocks?: ReadonlySet<string>;
};

export function publicationDay(value: string | null | undefined): string | null {
  const day = value?.match(/^(\d{4})-(\d{2})-(\d{2})(?:T|$)/);
  if (!day) return null;
  const iso = day.slice(1).join("-");
  const date = new Date(Date.UTC(Number(day[1]), Number(day[2]) - 1, Number(day[3])));
  return date.toISOString().slice(0, 10) === iso ? iso : null;
}

function exactMetadataValues(metadata: SourceMetadata): Set<string> {
  const values = new Set<string>();
  if (metadata.author?.trim()) values.add(metadata.author.trim());
  const day = publicationDay(metadata.publishedAt);
  if (day) {
    values.add(day);
    values.add(new Date(day + "T00:00:00Z").toLocaleDateString("en-US",
      { timeZone: "UTC", month: "long", day: "numeric", year: "numeric" }));
  }
  return values;
}

export function sourceMarkupPlugins(title: string, sourceUrl: string | null, metadata: SourceMetadata = {}): PluggableList {
  const originals = new Map<string, { line: number; text: string }>();
  const markdownElements = new Set<string>();
  return [
    () => (tree: Root) => {
      originals.clear();
      markdownElements.clear();
      walk(tree, node => {
        const key = locator(node);
        if (key) markdownElements.add(key);
        if (canAnnotate(node) && key && !hasRaw(node)) {
          originals.set(key, { line: node.position!.start.line, text: displayedText(node, true, sourceUrl) });
        }
      });
    },
    rehypeRaw,
    [rehypeSanitize, sourceSchema],
    () => (tree: Root) => {
      const first = tree.children.findIndex(node => !isBlank(node) && !isLeadingMedia(node));
      const heading = tree.children[first];
      if (heading?.type === "element" && heading.tagName === "h1" && textOf(heading) === title) {
        tree.children.splice(first, 1);
      }
      const duplicates = exactMetadataValues(metadata);
      // Only the opening metadata run may be omitted. Never renumber or rewrite source spans.
      for (let index = 0; index < tree.children.length;) {
        const node = tree.children[index];
        if (isBlank(node) || isLeadingMedia(node)) { index++; continue; }
        if (node.type !== "element" || node.tagName !== "p" ||
          node.children.some(child => child.type !== "text") || !duplicates.has(textOf(node).trim())) break;
        const original = originals.get(locator(node) ?? "");
        if (original && metadata.protectedBlocks?.has(`line:${original.line}`)) index++;
        else tree.children.splice(index, 1);
      }
      // Only trusted original Markdown spans can mint anchors after sanitization.
      // Text equality also protects legacy UTF-16 offsets when image labels change.
      walk(tree, node => {
        const key = locator(node);
        if (!canAnnotate(node) && key && markdownElements.has(key)) return;
        const original = key ? originals.get(key) : undefined;
        if (original && original.text === displayedText(node, false, sourceUrl)) {
          node.properties.dataAnnotationBlock = `line:${original.line}`;
        } else {
          node.properties.dataAnnotationDisabled = "unstable-source";
          node.properties.title = unavailableAnnotation;
        }
      });
    },
  ];
}
