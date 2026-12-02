import { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { ArrowLeft, BookOpen, BookOpenText, ExternalLink, FlaskConical, Moon, Sun } from "lucide-react";
import { createResearchClient, researchApi, type EntitySnapshot } from "../../webui/src/api/research";
import { AnnotatedSource } from "../../webui/src/features/reader/AnnotatedSource";
import { ResearchLibraryWorkspace } from "../../webui/src/features/library/ResearchLibraryWorkspace";
import { workbenchApi, type ReaderEntry, type Timeline } from "../../webui/src/api/workbench";
import "../../webui/src/styles/tokens.css";
import "../../webui/src/styles/global.css";
import "../../webui/src/styles/workbench.css";
import { GraphButton, GraphEntries, paperSource, type GraphEntry } from "./entry-context";
import { GraphModal, type GraphMemory } from "./graph";
import "./styles.css";

// Only stored source text is exposed in this preview. The renderer never receives write credentials.
const disabled = async (): Promise<never> => { throw new Error("This preview is read-only"); };
const readerClient = {
  ...workbenchApi,
  collection: undefined,
  annotations: async () => ({ active: [], stale: [], staleCount: 0 }),
  createAnnotation: disabled, updateAnnotation: disabled, deleteAnnotation: disabled,
  state: disabled, importUrl: disabled, refresh: disabled, retry: disabled,
};
// The extra base prefix is provided by the isolated build adapter.
const localClient = (createResearchClient as (dataset: "grounded", prefix: string) => typeof researchApi)("grounded", "/local");

function App() {
  const [page, setPage] = useState<"reader" | "library">("reader");
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [article, setArticle] = useState<ReaderEntry | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<GraphEntry | null>(null);
  const [paper, setPaper] = useState<EntitySnapshot | null>(null);
  const [paused, setPaused] = useState<{ entry: GraphEntry; paper: EntitySnapshot | null } | null>(null);
  const [dark, setDark] = useState(() => matchMedia("(prefers-color-scheme: dark)").matches);
  const memories = useRef(new Map<string, GraphMemory>());
  const scroll = useRef<HTMLElement>(null);
  const positions = useRef(new Map<string, number>());
  const trigger = useRef<HTMLElement | null>(null);
  const paperHeading = useRef<HTMLHeadingElement>(null);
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
    if (paper && !open) paperHeading.current?.focus({ preventScroll: true });
  }, [paper, open]);
  useEffect(() => { document.documentElement.dataset.kgTheme = dark ? "dark" : "light"; }, [dark]);
  useEffect(() => {
    let active = true;
    workbenchApi.timeline(new URLSearchParams()).then(value => {
      if (!active) return;
      setTimeline(value);
      const requested = new URLSearchParams(location.search).get("event");
      setSelected(value.items.find(i => i.id === requested)?.id ?? value.selectedId ?? value.items[0]?.id ?? null);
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
  useEffect(() => {
    if (!paper && article && scroll.current) scroll.current.scrollTop = positions.current.get(article.versionId) ?? article.state.position ?? 0;
  }, [article?.versionId, page, paper]);
  const openDocument = (id: string) => {
    const entry = timeline?.items.find(item => item.documentId === id);
    if (!entry) return false;
    setSelected(entry.id); setPage("reader");
    return true;
  };
  const source = paper && paperSource(paper);
  const versionSuffix = source?.version?.match(/v\d+$/)?.[0];
  return <GraphEntries open={openGraph}>
    <div className="kg-app">
      <header className="kg-top">
        <div className="kg-wordmark">Orbisarium</div>
        <span className="kg-study">Knowledge Graph · Read-only preview</span>
        <div className="kg-top-actions">
          <button className="kg-icon" title="Synthetic layout test" aria-label="Synthetic layout test" onClick={() =>
            openGraph({ scope: "stress", label: "Layout stress test", center: { id: "stress-0", kind: "concept" }, client: researchApi })}><FlaskConical size={17} /></button>
          <button className="kg-icon" aria-label={dark ? "Light appearance" : "Dark appearance"} title={dark ? "Light appearance" : "Dark appearance"} onClick={() => setDark(!dark)}>{dark ? <Sun size={17} /> : <Moon size={17} />}</button>
        </div>
      </header>
      <div className="kg-workspace" hidden={Boolean(source)}>
        <nav className="kg-nav" aria-label="Workspace">
          <button className="kg-icon" aria-label="Reader" title="Reader" aria-pressed={page === "reader"} onClick={() => setPage("reader")}><BookOpen size={19} /></button>
          <button className="kg-icon" aria-label="Library" title="Library" aria-pressed={page === "library"} onClick={() => setPage("library")}><BookOpenText size={19} /></button>
        </nav>
        <section className="kg-reading" hidden={page !== "reader"}>
          <aside className="kg-stream" aria-label="Timeline">
            <header><h2>Stream</h2><small>{timeline?.total ?? ""} local articles</small></header>
            {timeline?.items.map(item => <button key={item.id} className="kg-stream-row" aria-current={selected === item.id} onClick={() => setSelected(item.id)}>
              <small>{item.sourceLabel}</small><span>{item.title}</span><small>{item.publishedAt?.slice(0, 10) || item.capturedAt?.slice(0, 10)}</small>
            </button>)}
          </aside>
          <main ref={scroll} className="reader-scroll kg-reader" data-reader-version={article?.versionId}
            onScroll={event => { if (!paper && article && page === "reader") positions.current.set(article.versionId, event.currentTarget.scrollTop); }}>
            {error && <p role="alert">{error}</p>}
            {article ? <article className="kg-article">
              <div className="kg-article-toolbar"><span className="kg-overline">{article.sourceLabel}</span>
                <GraphButton entry={{ center: { id: article.documentId, kind: "document" }, label: article.title, client: localClient, scope: "local", onDocument: openDocument }} />
              </div>
              <h1>{article.title}</h1>
              <p className="kg-byline">{article.author || "Author not supplied"} · {article.publishedAt?.slice(0, 10) || "Publication date unknown"}</p>
              {article.sourceUrl && <a href={article.sourceUrl} target="_blank" rel="noreferrer">Original source <ExternalLink size={13} /></a>}
              <hr />
              {article.body ? <AnnotatedSource entry={article} client={readerClient} onError={onError} /> : <p>Source text unavailable.</p>}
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
