import { useEffect, useState } from "react";
import { ArrowLeft, ExternalLink, RefreshCw, Square } from "lucide-react";
import type { CollectionArticle, CollectionSnapshot } from "../../api/collectionTypes";
import { countLabel, dateLabel } from "../../api/workbench";
import type { CollectionState } from "./useCollection";
import { useStreamAnchor } from "../reader/readingContinuity";

const windows = { recent: "Recent 72h", important: "Important 14d", other: "Other" };
type Window = keyof typeof windows;
function timeOf(value: string | null) {
  // Partial dates belong in Other, not on an invented first day of a year/month.
  if (!value || !/^\d{4}-\d{2}-\d{2}(?:$|T)/.test(value)) return NaN;
  const day = new Date(value.slice(0, 10));
  if (!Number.isFinite(day.getTime()) || day.toISOString().slice(0, 10) !== value.slice(0, 10)) return NaN;
  return Date.parse(value);
}
function displayDate(value: string | null) {
  return Number.isFinite(timeOf(value)) ? dateLabel(value) : value || "Unknown";
}
function activity(article: CollectionArticle, now: number) {
  // Capture is provenance, never evidence that the original was published or updated.
  return [article.updatedAt, article.publishedAt]
    .filter((value): value is string => !!value && timeOf(value) <= now)
    .sort((a, b) => Date.parse(b) - Date.parse(a))[0];
}
export function articleKey(article: CollectionArticle) {
  return JSON.stringify([article.sourceId, article.eventId, article.url, article.title]);
}
function label(value: string) { return value.toLowerCase().replaceAll("_", " "); }
function safeLink(url: string) { return /^https?:\/\//i.test(url); }

export function CollectionStream({ data, state, selected, onSelect }: {
  data: CollectionSnapshot; state: CollectionState; selected: string | null;
  onSelect: (article: CollectionArticle) => void;
}) {
  const [window, setWindow] = useState<Window>("recent");
  const [source, setSource] = useState("");
  const [quality, setQuality] = useState("");
  const [reading, setReading] = useState("");
  const [query, setQuery] = useState("");
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60000);
    return () => clearInterval(timer);
  }, []);
  const clock = Math.max(now, Date.now());
  const sources = new Map(data.presets.map(p => [p.id, p.name]));
  for (const a of data.articles) for (const id of a.sourceIds ?? [a.sourceId])
    if (!sources.has(id)) sources.set(id, id);
  const needle = query.trim().toLowerCase();
  const rows = data.articles.map(article => {
    const date = activity(article, clock);
    const time = date ? Date.parse(date) : -Infinity;
    const hours = (clock - time) / 3600000;
    const recent = hours <= 72;
    const important = !!article.importantReason?.trim() && hours <= 14 * 24;
    return { article, date, time, recent, important, other: !recent && !important };
  }).filter(({article: a, ...row}) => row[window] && (!source || (a.sourceIds ?? [a.sourceId]).includes(source))
    && (!quality || a.quality === quality)
    && (!reading || (reading === "saved" ? a.saved : a.read === false))
    && (!needle || [a.title, a.author, a.excerpt, a.reason, a.importantReason].some(text => text?.toLowerCase().includes(needle))))
    .sort((a, b) => b.time - a.time);
  const anchor = useStreamAnchor(JSON.stringify([window, source, quality, reading, query]), rows.map(row => articleKey(row.article)).join("|"));
  return <>
    <header className="timeline-header"><h1>Collection</h1>
      {state.active ? <button className="icon-button" disabled={state.pending || ["cancelling", "cancel_requested"].includes(data.job!.status)}
        title="Cancel refresh" aria-label="Cancel refresh" onClick={() => void state.command(api => api.cancel())}><Square size={16}/></button>
        : <button className="icon-button" disabled={state.pending || !data.presets.some(p => p.enabled)}
          title="Refresh collection" aria-label="Refresh collection" onClick={() => void state.command(api => api.refresh())}><RefreshCw size={16}/></button>}
    </header>
    <div className="view-tabs" role="group" aria-label="Collection period">
      {(Object.keys(windows) as Window[]).map(key => <button key={key} className={key === window ? "current" : ""}
        aria-pressed={key === window} onClick={() => setWindow(key)}>{windows[key]}</button>)}
    </div>
    <div className="collection-filters">
      <input type="search" placeholder="Search articles" aria-label="Search collection" value={query} onChange={e => setQuery(e.target.value)}/>
      <select aria-label="Reading state" value={reading} onChange={e => setReading(e.target.value)}>
        <option value="">All reading states</option><option value="unread">Unread</option><option value="saved">Saved</option>
      </select>
      <select aria-label="Filter by source" value={source} onChange={e => setSource(e.target.value)}>
        <option value="">All sources</option>{[...sources].map(([id, name]) => <option key={id} value={id}>{name}</option>)}
      </select>
      <select aria-label="Filter by content quality" value={quality} onChange={e => setQuality(e.target.value)}>
        <option value="">All qualities</option>{[...new Set(data.articles.map(a => a.quality))].sort().map(q => <option key={q} value={q}>{label(q)}</option>)}
      </select>
    </div>
    {state.error && <div role="alert" className="error-banner">{state.error} <button onClick={() => void state.reload()}>Retry</button></div>}
    {data.job && <p role="status" className="status-note">Refresh: {label(data.job.status)} · {data.job.processed}/{data.job.total}{data.job.error && ` · ${data.job.error}`}</p>}
    <div className="timeline-list" ref={anchor.ref} onScroll={anchor.onScroll} tabIndex={-1}>
      {!rows.length && <p className="empty-state">No matching articles</p>}
      {rows.map(({article: a, date}) => <article data-stream-entry={a.eventId ?? articleKey(a)} key={articleKey(a)} className={`timeline-item ${selected === articleKey(a) ? "selected" : ""}`}>
        <div className="item-meta"><span className="entity-name">{a.author || sources.get(a.sourceId)}</span>
          <span className="item-time">{date ? (date === a.updatedAt ? "Updated " : "Published ") + dateLabel(date) : "No eligible date"}</span></div>
        <button className="item-select" aria-label={a.title} aria-pressed={selected === articleKey(a)} onClick={() => onSelect(a)}>
          <span className="item-title">{a.title}</span>
          <span className="item-footer"><span className="item-source">{(a.sourceIds ?? [a.sourceId]).map(id => sources.get(id) ?? id).join(" · ")}</span><span>{label(a.quality)}</span></span>
        </button>
        {a.importantReason && <small className="muted">Important: {a.importantReason}</small>}
      </article>)}
    </div>
    <footer className="timeline-footer">GetInformation <span>{countLabel(rows.length, "item")}</span></footer>
  </>;
}

export function CollectionHealth({data, state}: {data: CollectionSnapshot; state: CollectionState}) {
  return <><h3 className="section-label">Source health</h3>
    {data.presets.length === 0 && <p className="muted">No source presets</p>}
    {data.presets.map(p => <section key={p.id} className="source-row">
      <label><input type="checkbox" checked={p.enabled} disabled={state.pending || state.active}
        onChange={e => void state.command(api => api.toggle(p.id, e.target.checked))}/> {p.name}</label>
      {safeLink(p.url) && <a className="original-link" href={p.url} target="_blank" rel="noreferrer">Source <ExternalLink size={12}/></a>}
      <p>Health: {label(p.status)}</p>
      <small>Last checked: {dateLabel(p.lastChecked)} · Last success: {dateLabel(p.lastSuccess)}</small>
      <p>{Object.entries(p.counts ?? {}).map(([key, n]) => `${label(key)}: ${n}`).join(" · ")}</p>
      {p.error && <p className="status-note">{p.error}</p>}
    </section>)}
  </>;
}

export function CollectionMetadata({article: a, onBack}: {article: CollectionArticle; onBack: () => void}) {
  return <>
    <header className="reader-toolbar"><button className="icon-button" title="Back to Stream" aria-label="Back to Stream" onClick={onBack}><ArrowLeft size={18}/></button></header>
    <article className="reader-scroll"><div className="reader-document">
      <h1>{a.title}</h1>
      <div className="document-meta"><span>{a.author || a.sourceId}</span>
        <span>Published: {displayDate(a.publishedAt)}</span><span>Updated: {displayDate(a.updatedAt)}</span>
        <span>Captured: {displayDate(a.capturedAt)}</span></div>
      {safeLink(a.url) && <a className="original-link" href={a.url} target="_blank" rel="noreferrer">Original source <ExternalLink size={13}/></a>}
      {a.pdfUrl && safeLink(a.pdfUrl) && <a className="original-link" href={a.pdfUrl} target="_blank" rel="noreferrer">PDF <ExternalLink size={13}/></a>}
      {a.htmlUrl && safeLink(a.htmlUrl) && <a className="original-link" href={a.htmlUrl} target="_blank" rel="noreferrer">HTML <ExternalLink size={13}/></a>}
      {a.detailError && <p className="status-note">Article details: {a.detailError}</p>}
      <div className="document-rule"/><h2 className="section-label">Content quality</h2>
      <p>{label(a.quality)}</p>{a.reason && <p className="status-note">{a.reason}</p>}
      {a.importantReason && <p>Important: {a.importantReason}</p>}
      {a.excerpt && <><h2 className="section-label">Excerpt</h2><p>{a.excerpt}</p></>}
    </div></article>
  </>;
}
