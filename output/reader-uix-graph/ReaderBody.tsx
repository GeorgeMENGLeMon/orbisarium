import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeRaw from "rehype-raw";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";

const sourceSchema = {
  ...defaultSchema,
  tagNames: [...(defaultSchema.tagNames ?? []), "figure", "figcaption",
    "math", "mrow", "mi", "mn", "mo", "mtext", "msub", "msup", "msubsup", "mfrac", "msqrt", "mroot",
    "mover", "munder", "munderover", "mtable", "mtr", "mtd", "mspace", "semantics"],
  // Keep content semantics, not source presentation (including legacy HTML attributes).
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
  strip: ["script", "style", "iframe", "object", "embed", "form", "template", "svg", "annotation", "annotation-xml", "noscript"],
};

type Node = { type: string; value?: string; tagName?: string; children?: Node[] };
const textOf = (node: Node): string => node.value ?? (node.children ?? []).map(textOf).join("");
const titleKey = (value: string) => value.normalize("NFC").trim().replace(/\s+/g, " ");
const isBlank = (node: Node) => node.type === "text" && !node.value?.trim();
const isLeadingMedia = (node: Node): boolean =>
  node.tagName === "img" || node.tagName === "figure" ||
  (["p", "a"].includes(node.tagName ?? "") && Boolean(node.children?.length) &&
    node.children!.every(child => isBlank(child) || isLeadingMedia(child)));

function omitDuplicateTitle(title: string) {
  return () => (tree: Node) => {
    const index = tree.children?.findIndex(node => !isBlank(node) && !isLeadingMedia(node)) ?? -1;
    const first = tree.children?.[index];
    if (first?.tagName === "h1" && titleKey(textOf(first)) === titleKey(title)) tree.children!.splice(index, 1);
  };
}

function publicUrl(value: string | undefined, sourceUrl: string | null) {
  if (!value) return null;
  try {
    const url = sourceUrl ? new URL(value, sourceUrl) : new URL(value);
    return /^https?:$/.test(url.protocol) && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}

export function ReaderBody({ body, title, sourceUrl }: { body: string; title: string; sourceUrl: string | null }) {
  const components: Components = {
    a: ({ children, href }) => {
      const url = publicUrl(href, sourceUrl);
      return url ? <a href={url} target="_blank" rel="noreferrer">{children}</a> : <span>{children}</span>;
    },
    img: ({ alt, src }) => {
      const url = publicUrl(src, sourceUrl);
      return <span className="kg-image-reference">{alt || "Source illustration"}
        {url && <> · <a href={url} target="_blank" rel="noreferrer">View image</a></>}
      </span>;
    },
    table: ({ children }) => <div className="kg-table-scroll" role="region" aria-label="Source table" tabIndex={0}>
      <table>{children}</table>
    </div>,
    pre: ({ children }) => <pre tabIndex={0}>{children}</pre>,
    math: ({ children, display }) => <span className="kg-math-scroll" data-display={display} tabIndex={0}>
      <math display={display}>{children}</math>
    </span>,
  };
  return <div className="kg-source-prose">
    <Markdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeRaw, [rehypeSanitize, sourceSchema], omitDuplicateTitle(title)]}
      components={components}>{body}</Markdown>
  </div>;
}
