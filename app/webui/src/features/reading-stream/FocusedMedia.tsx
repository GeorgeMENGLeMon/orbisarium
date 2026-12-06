import { createElement, Fragment, memo, useState, type ReactNode } from "react";
import { SourceMarkup } from "../reader/SourceMarkup";
import { publicSourceUrl } from "../reader/sourceMarkupPolicy";
import type { FocusedDiagramNode, FocusedImage, StreamItem } from "./client";
import "./FocusedMedia.css";

const assetPrefix = "/api/v1/workbench/reading-stream/asset/";
const tags = new Set(["figure", "div", "span", "ol", "li", "dl", "dt", "dd", "p"]);

function printed(text: string, quote?: string) {
  const i = quote ? text.indexOf(quote) : -1;
  return i < 0 || !quote ? text : <>{text.slice(0, i)}<mark data-testid="reader-handoff-quote">{quote}</mark>{text.slice(i + quote.length)}</>;
}

function diagramText(node: FocusedDiagramNode, quote: string): boolean {
  return node.children.some(c => typeof c === "string" ? c.includes(quote) : diagramText(c, quote));
}

function diagram(node: FocusedDiagramNode, label: string, quote?: string, index = 0): ReactNode {
  if (!tags.has(node.tag)) return null;
  const root = node.tag === "figure";
  return createElement(node.tag, {key: index, "data-rs-diagram": "", className: node.classes.join(" "),
    "aria-label": root ? label : undefined, "aria-hidden": node.classes.includes("step-number") || undefined},
    root && <figcaption>{printed(label, quote)}</figcaption>,
    ...node.children.map((c, i) => typeof c === "string" ? <Fragment key={i}>{printed(c, quote)}</Fragment> : diagram(c, label, quote, i)));
}

function ImageSlot({ image, version, cover }: { image: FocusedImage; version: string; cover?: boolean }) {
  const [failed, setFailed] = useState(false);
  const base = assetPrefix + encodeURIComponent(version);
  const src = image.assetId === "cover" ? base : image.assetId && /^[0-9a-f]{64}$/.test(image.assetId)
    ? base + "?media=" + image.assetId : null;
  const source = publicSourceUrl(image.sourceUrl, null);
  const variant = publicSourceUrl(image.variantUrl, null);
  return <>
    {src && !failed ? <img className={cover ? "rs-source-cover" : undefined} src={src} alt={image.alt}
      decoding="async" referrerPolicy="no-referrer" onError={() => setFailed(true)}/> :
      <div className="rs-media-reference">{image.alt && <span>{image.alt} · </span>}
        {failed ? "本地图像无法显示" : "本地未保存图片"}{source && <> · <a href={source} target="_blank" rel="noreferrer">查看原图</a></>}</div>}
    {variant && src && !failed && <small className="rs-media-variant"><a href={variant} target="_blank" rel="noreferrer">发布方提供的尺寸版本</a></small>}
  </>;
}

export const FocusedMedia = memo(function FocusedMedia({ item, section, sourceUrl, citationQuote }: {
  item: StreamItem; section: StreamItem["sections"][number]; sourceUrl: string | null; citationQuote?: string;
}) {
  const markup = (body: string, quote?: string) => <SourceMarkup body={body} title={section.heading} sourceUrl={sourceUrl} citationQuote={quote}/>;
  const plain = () => markup(section.body, citationQuote);
  const media = item.focusedMedia;
  const blocks = media?.versionId === item.versionId ? media.sections[section.id] : undefined;
  if (!blocks?.length) return plain();
  const lines = section.body.split("\n");
  const result: ReactNode[] = [];
  let pos = 0, located = !citationQuote;
  function slice(start: number, end: number) {
    const text = lines.slice(start, end).join("\n");
    const quote = citationQuote && text.includes(citationQuote) ? citationQuote : undefined;
    if (quote) located = true;
    // Leading blank lines keep SourceMarkup's original line:N annotatable block IDs.
    return text.trim() ? markup("\n".repeat(start) + text, quote) : null;
  }
  for (const b of blocks) {
    if (!Number.isInteger(b.start) || !Number.isInteger(b.end) || b.start < pos || b.end < b.start || b.end > lines.length) return plain();
    const key = item.versionId + ":" + section.id + ":" + b.start;
    result.push(<Fragment key={"before:" + key}>{slice(pos, b.start)}</Fragment>);
    if (b.kind === "diagram") {
      const quote = citationQuote && lines.slice(b.start, b.end).join("\n").includes(citationQuote)
        && (b.label.includes(citationQuote) || diagramText(b.tree, citationQuote)) ? citationQuote : undefined;
      if (quote) located = true;
      result.push(<div key={key} className="rs-focused-diagram">{diagram(b.tree, b.label, quote)}</div>);
    } else {
      if (b.captionLine !== undefined && (b.captionLine < b.start || b.captionLine !== b.end - 1)) return plain();
      result.push(<figure key={key} className="rs-focused-figure">
        {b.kind === "textFigure" ? slice(b.start, b.captionLine) :
          b.images.map((im, i) => <ImageSlot key={im.sourceUrl + ":" + i} image={im} version={item.versionId} cover={b.cover}/>)}
        {b.captionLine !== undefined && <figcaption>{slice(b.captionLine, b.end)}</figcaption>}
      </figure>);
    }
    pos = b.end;
  }
  result.push(<Fragment key="tail">{slice(pos, lines.length)}</Fragment>);
  // A quote spanning a media boundary still resolves to the original, unsplit text.
  return located ? <>{result}</> : plain();
});
