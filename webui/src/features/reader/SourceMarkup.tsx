import { createElement, useMemo, useRef, type ReactElement, type ReactNode } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { publicSourceUrl, sourceMarkupPlugins, type SourceMetadata } from "./sourceMarkupPolicy";
import { markCitation } from "./citationQuote";

type MathProps = { children?: ReactNode; display?: "block" | "inline"; node?: unknown };

const sourceComponents: Components & { math: (props: MathProps) => ReactElement } = {
  table: ({ children, node: _node, ...props }) => (
    <div className="source-table-scroll" role="region" aria-label="Source table" tabIndex={0}>
      <table {...props}>{children}</table>
    </div>
  ),
  pre: ({ children, node: _node, ...props }) => <pre {...props} className="source-code-scroll" tabIndex={0}>{children}</pre>,
  math: ({ children, display, node: _node, ...props }) => (
    <span className="source-math-scroll" data-display={display} tabIndex={0}>
      {createElement("math", { ...props, display }, children)}
    </span>
  ),
};

export function SourceMarkup({ body, title, sourceUrl, onOpenEvent, metadata, citationQuote }: {
  body: string | null;
  title: string;
  sourceUrl: string | null;
  onOpenEvent?: (id: string) => void;
  metadata?: SourceMetadata;
  citationQuote?: string;
}) {
  const openEvent = useRef(onOpenEvent);
  openEvent.current = onOpenEvent;
  // Stable identities keep a live browser selection attached during toolbar updates.
  const components = useMemo<Components>(() => ({
    ...sourceComponents,
    a: ({ href, children }) => {
      const event = /^\?event=([A-Za-z0-9_-]{1,128})$/.exec(href || "")?.[1];
      if (event) return <a href={href} onClick={e => {
        if (openEvent.current && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
          e.preventDefault();
          openEvent.current(event);
        }
      }}>{children}</a>;
      const url = publicSourceUrl(href, sourceUrl);
      return url ? <a href={url} target="_blank" rel="noreferrer">{children}</a> : <span>{children}</span>;
    },
    img: ({ alt, src }) => {
      const url = publicSourceUrl(src, sourceUrl);
      return <span className="image-reference">{alt || "Source illustration"}
        {url && <> · <a href={url} target="_blank" rel="noreferrer">View image</a></>}
      </span>;
    },
  }), [sourceUrl]);

  const plugins = sourceMarkupPlugins(title, sourceUrl, metadata);
  if (citationQuote && body) plugins.push(markCitation(body, citationQuote));
  return <Markdown remarkPlugins={[remarkGfm]} rehypePlugins={plugins}
    components={components}>{body}</Markdown>;
}
