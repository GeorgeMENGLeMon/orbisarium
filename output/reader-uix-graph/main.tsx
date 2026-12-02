import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { ArrowLeft, BookOpen, BookOpenText, ExternalLink, FlaskConical, Moon, Sun } from "lucide-react";
import { createResearchClient, researchApi, type EntitySnapshot } from "../../webui/src/api/research";
import { ResearchLibraryWorkspace } from "../../webui/src/features/library/ResearchLibraryWorkspace";
import { workbenchApi, type ReaderEntry, type Timeline } from "../../webui/src/api/workbench";
import "../../webui/src/styles/tokens.css";
import "../../webui/src/styles/global.css";
import "../../webui/src/styles/workbench.css";
import "../../webui/src/styles/reader-preview-tokens.css";
import { GraphButton, GraphEntries, paperSource, type GraphEntry } from "./entry-context";
import { GraphModal, type GraphMemory } from "./graph";
import { ReaderBody } from "./ReaderBody";
import "./styles.css";

// The extra base prefix is provided by the isolated build adapter.
const localClient = (createResearchClient as (dataset: "grounded", prefix: string) => typeof researchApi)("grounded", "/local");
const requestedEvent = new URLSearchParams(location.search).get("event");
const compactReader = () => matchMedia("(max-width: 980px)").matches;

function App() {
  const [page, setPage] = useState<"reader" | "library">("reader");
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [compactPane, setCompactPane] = useState<"stream" | "reader">(requestedEvent ? "reader" : "stream");
  const [article, setArticle] = useState<ReaderEntry | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<GraphEntry | null>(null);
  const [paper, setPaper] = useState<EntitySnapshot | null>(null);
  const [paused, setPaused] = useState<{ entry: GraphEntry; paper: EntitySnapshot | null } | null>(null);
  const [theme, setTheme] = useState<"system" | "dark" | "light">("system");
  const [systemDark, setSystemDark] = useState(() => matchMedia("(prefers-color-scheme: dark)").matches);
  const dark = theme === "dark" || (theme === "system" && systemDark);
  const memories = useRef(new Map<string, GraphMemory>());
  const scroll = useRef<HTMLElement>(null);
  const stream = useRef<HTMLElement>(null);
  const streamScroll = useRef<number | null>(null);
  const focusReader = useRef(false);
  const focusStream = useRef(false);
  const positions = useRef(new Map<string, number>());
  const trigger = useRef<HTMLElement | null>(null);
  const paperHeading = useRef<HTMLHeadingElement>(null);
  const readingKey = article ? JSON.stringify([article.id, article.versionId, article.bodyHash]) : null;
  const onError = useCallback((value: unknown) => setError(String(value)), []);
  const openGraph = useCallback((entry: GraphEntry) => {
    trigger.current = document.activeElement as HTMLElement;
    performance.mark("kg-open-request");
    setOpen(entry);
  }, []);
  const closeGraph = useCallback(() => {
    setOpen(null);
    trigger.current?.focus({ preventScroll: true });
  }, []);
  const openPaper = (snapshot: EntitySnapshot) => {
    if (!open || !paperSource(snapshot)) return;
    setPaused({ entry: open, paper });
    setPaper(snapshot);
    setOpen(null);
  };
  const resumeGraph = () => {
    if (!paused) return;
    setPaper(paused.paper);
    setPaused(null);
    performance.mark("kg-open-request");
    setOpen(paused.entry);
  };
  useEffect(() => {
    const work = new URLSearchParams(location.search).get("work");
    if (!work) return;
    const request = new AbortController();
    researchApi.snapshot(work, request.signal).then(snapshot => {
      if (paperSource(snapshot)) setPaper(snapshot);
    }).catch(value => { if (!request.signal.aborted) onError(value); });
    return () => request.abort();
  }, [onError]);
  useEffect(() => {
    if (paper) paperHeading.current?.focus({ preventScroll: true });
  }, [paper]);
  useLayoutEffect(() => { document.documentElement.dataset.readerTheme = theme; }, [theme]);
  useEffect(() => {
    const system = matchMedia("(prefers-color-scheme: dark)");
    const update = () => setSystemDark(system.matches);
    system.addEventListener("change", update);
    return () => system.removeEventListener("change", update);
  }, []);
  useEffect(() => {
    let active = true;
    workbenchApi.timeline(new URLSearchParams()).then(value => {
      if (!active) return;
      setTimeline(value);
      setSelected(value.items.find(i => i.id === requestedEvent)?.id ?? value.selectedId ?? value.items[0]?.id ?? null);
    }).catch(onError);
    return () => { active = false; };
  }, [onError]);
  useEffect(() => {
    if (!selected) return;
    let active = true;
    setArticle(null); setError("");
    workbenchApi.reader(selected).then(value => { if (active) setArticle(value); }).catch(value => { if (active) onError(value); });
    return () => { active = false; };
  }, [selected, onError]);
  useLayoutEffect(() => {
    if (!paper && readingKey && page === "reader" && scroll.current && (!compactReader() || compactPane === "reader")) {
      scroll.current.scrollTop = positions.current.get(readingKey) ?? article?.state.position ?? 0;
      if (focusReader.current) scroll.current.focus({ preventScroll: true });
      focusReader.current = false;
    }
    if (focusStream.current && compactPane === "stream" && stream.current) {
      const row = stream.current.querySelector<HTMLElement>('[aria-current="true"]');
      if (streamScroll.current !== null) stream.current.scrollTop = streamScroll.current;
      else if (row) {
        // A deep link has no previous list position. Reveal its row on first return only.
        const item = row.getBoundingClientRect(), view = stream.current.getBoundingClientRect();
        if (item.top < view.top) stream.current.scrollTop += item.top - view.top;
        else if (item.bottom > view.bottom) stream.current.scrollTop += item.bottom - view.bottom;
      }
      (row ?? stream.current).focus({ preventScroll: true });
      focusStream.current = false;
    }
  }, [readingKey, page, paper, compactPane, article?.state.position]);
  const selectArticle = (id: string) => {
    if (compactReader()) {
      streamScroll.current = stream.current?.scrollTop ?? 0;
      focusReader.current = true;
    }
    setSelected(id);
    setCompactPane("reader");
  };
  const backToStream = () => {
    if (readingKey && scroll.current) positions.current.set(readingKey, scroll.current.scrollTop);
    focusStream.current = true;
    setCompactPane("stream");
  };
  const openDocument = (id: string) => {
    const entry = timeline?.items.find(item => item.documentId === id);
    if (!entry) return false;
    selectArticle(entry.id); setPage("reader");
    return true;
  };
  const source = paper && paperSource(paper);
  const versionSuffix = source?.version?.match(/v\d+$/)?.[0];
  return <GraphEntries open={openGraph}>
    <div className="kg-app">
      <header className="kg-top">
        <div className="kg-wordmark">Orbisarium</div>
        <span className="kg-study">{source ? "Paper record" : page === "reader" ? "Reader" : "Library"} · Read-only preview</span>
        <div className="kg-top-actions">
          <button className="kg-icon" title="Synthetic layout test" aria-label="Synthetic layout test" onClick={() =>
            openGraph({ scope: "stress", label: "Layout stress test", center: { id: "stress-0", kind: "concept" }, client: researchApi })}><FlaskConical size={17} /></button>
          <button className="kg-icon" aria-label={dark ? "Light appearance" : "Dark appearance"} title={dark ? "Light appearance" : "Dark appearance"} onClick={() => setTheme(dark ? "light" : "dark")}>{dark ? <Sun size={17} /> : <Moon size={17} />}</button>
        </div>
      </header>
      <div className="kg-workspace" hidden={Boolean(source)}>
        <nav className="kg-nav" aria-label="Workspace">
          <button className="kg-icon" aria-label="Reader" title="Reader" aria-pressed={page === "reader"} onClick={() => setPage("reader")}><BookOpen size={19} /></button>
          <button className="kg-icon" aria-label="Library" title="Library" aria-pressed={page === "library"} onClick={() => setPage("library")}><BookOpenText size={19} /></button>
        </nav>
        <section className="kg-reading" data-compact-pane={compactPane} hidden={page !== "reader"}>
          <aside ref={stream} className="kg-stream" aria-label="Timeline" tabIndex={-1}
            onScroll={event => { if (event.currentTarget.clientHeight) streamScroll.current = event.currentTarget.scrollTop; }}>
            <header><h2>Stream</h2><small>{timeline?.total ?? ""} local articles</small></header>
            {timeline?.items.map(item => <button key={item.id} className="kg-stream-row" aria-current={selected === item.id} onClick={() => selectArticle(item.id)}>
              <small>{item.sourceLabel}</small><span>{item.title}</span>
              <small>{item.publishedAt?.slice(0, 10) || (item.capturedAt ? "Captured " + item.capturedAt.slice(0, 10) : "Date unknown")}</small>
            </button>)}
          </aside>
          <main ref={scroll} className="kg-reader" aria-label="Article Reader" tabIndex={0} data-reader-version={article?.versionId}
            onScroll={event => { if (!paper && readingKey && page === "reader") positions.current.set(readingKey, event.currentTarget.scrollTop); }}>
            {error && <p role="alert">{error}</p>}
            {article ? <article className="kg-article">
              <div className="kg-article-toolbar"><button className="kg-button kg-stream-back" onClick={backToStream}><ArrowLeft size={16} aria-hidden="true" />Back to Stream</button>
                <GraphButton label="Local Graph" entry={{ center: { id: article.documentId, kind: "document" }, label: article.title, client: localClient, scope: "local", onDocument: openDocument }} />
              </div>
              <p className="kg-overline">{article.sourceLabel}</p>
              <h1>{article.title}</h1>
              <div className="kg-article-meta">
                <p className="kg-byline">{article.author && <>{article.author} · </>}{article.publishedAt ? "Published " + article.publishedAt.slice(0, 10) : "Publication date unknown"}</p>
                {article.sourceUrl && <a className="kg-original" href={article.sourceUrl} target="_blank" rel="noreferrer">Original source <ExternalLink size={13} aria-hidden="true" /></a>}
              </div>
              {article.body ? <ReaderBody body={article.body} title={article.title} sourceUrl={article.sourceUrl} /> : <p>Source text unavailable.</p>}
            </article> : <p className="kg-placeholder" role="status">Loading local Reader…</p>}
          </main>
        </section>
        <div className="kg-library" hidden={page !== "library"}>
          <ResearchLibraryWorkspace active={page === "library"} client={researchApi} onDirectory={() => setPage("reader")} />
        </div>
      </div>
      {paper && source && <main className="kg-paper kg-reader">
        <article className="kg-article">
          <div className="kg-article-toolbar">
            <button className="kg-button" onClick={paused ? resumeGraph : () => setPaper(null)}><ArrowLeft size={16} />{paused ? "Back to graph" : "Back to Reader"}</button>
            {!paused && <GraphButton entry={{ center: paper.ref, label: paper.displayName, client: researchApi, scope: "reviewed" }} />}
          </div>
          <p className="kg-overline">Paper record{source.version ? ` · ${source.version}` : ""}</p>
          <h1 ref={paperHeading} tabIndex={-1}>{paper.displayName}</h1>
          <p className="kg-byline">{paper.workMetadata?.authorNames?.join(", ")}</p>
          <hr />
          <p>This reading record links to the original paper. The full text is not shown in this preview.</p>
          <a className="kg-button kg-read-source" href={source.url} target="_blank" rel="noreferrer">
            {versionSuffix ? `Read arXiv ${versionSuffix}` : "Read original paper"} <ExternalLink size={15} />
          </a>
        </article>
      </main>}
    </div>
    {open && <GraphModal entry={open} memories={memories.current} onClose={closeGraph} onPaper={openPaper} />}
  </GraphEntries>;
}

createRoot(document.getElementById("root")!).render(<App />);
