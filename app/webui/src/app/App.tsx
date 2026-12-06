import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  ArrowLeft,
  Bookmark,
  Check,
  ExternalLink,
  FileSearch,
  Inbox,
  Link2,
  Library,
  BookOpen,
  Languages,
  ListChecks,
  PanelRight,
  Plus,
  RefreshCw,
  Rss,
  Search,
  X,
} from "lucide-react";
import Markdown from "react-markdown";
import {
  dateLabel,
  countLabel,
  RequestError,
  workbenchApi,
  type Job,
  type ReaderEntry,
  type Source,
  type StatePatch,
  type Timeline,
  type WorkbenchClient,
  type ConceptRef,
} from "../api/workbench";
import { TimelineItem } from "../features/timeline/TimelineItem";
import { joinHead } from "../features/timeline/incoming";
import { ResearchDesk } from "../features/research-desk/ResearchDesk";
import { notesEnabled } from "../features/research-desk/service";
import { CollectionHealth, CollectionMetadata, CollectionStream, articleKey } from "../features/collection/CollectionPanels";
import { useCollection, type CollectionState } from "../features/collection/useCollection";
import type { CollectionArticle } from "../api/collectionTypes";
import { ContextPanel } from "../features/reader/ContextPanel";
import { EvidencePanel } from "../features/reader/EvidencePanel";
import { AnnotatedSource } from "../features/reader/AnnotatedSource";
import { ReaderHandoffView, StartReaderHandoff } from "../features/reader/ReaderHandoff";
import { SourceMarkup } from "../features/reader/SourceMarkup";
import { Appearance } from "../features/reader/Appearance";
import { publicationDay } from "../features/reader/sourceMarkupPolicy";
import { captureAnchor, restoreAnchor, readerKey, useStreamAnchor, type ReadingAnchor } from "../features/reader/readingContinuity";
import { GraphEntries, GraphButton, type GraphEntry } from "../features/graph/entry-context";
import { GraphModal, type GraphMemory } from "../features/graph/GraphModal";
import { TargetProfile } from "../features/targets/TargetProfile";
import { FocusLens } from "../features/timeline/FocusLens";
import { LibraryWorkspace } from "../features/library/LibraryWorkspace";
import type { Entity } from "../api/workbench";
import { researchApi, localResearchApi, resolveLocalArticle, type ResearchClient } from "../api/research";
import { ResearchLibraryWorkspace } from "../features/library/ResearchLibraryWorkspace";
import { discoveryApi, type DiscoveryClient, type Investigation, type ReaderHandoff, type ResearchMaterial } from "../api/discovery";
import { InvestigationActivity, InvestigationContext, InvestigationReader, useInvestigation } from "../features/discovery/InvestigationPanels";

const empty: Timeline = {
  items: [],
  total: 0,
  selectedId: null,
  nextOffset: null,
  entities: [],
};
const statuses: Record<string, string> = {
  queued: "Queued",
  running: "Fetching",
  success: "Completed",
  partial: "Partially failed",
  failed: "Failed",
  interrupted: "Interrupted",
  never: "Not fetched",
};
type AppClients = { client?: WorkbenchClient; researchClient?: ResearchClient; discoveryClient?: DiscoveryClient };
export function App({client = workbenchApi, discoveryClient = discoveryApi, ...props}: AppClients) {
  const collection = useCollection(client.collection);
  const [probe] = useState(() => new URLSearchParams(location.search).get("workspace") === "unified");
  const [readerHandoff, setReaderHandoff] = useState<boolean | null>(probe ? null : false);
  const [profileError, setProfileError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!probe) return;
    let live = true;
    discoveryClient.capabilities().then(c => {
      if (live) setReaderHandoff(c?.readerHandoff === true && c.enabled === false);
    }, e => {
      if (!live) return;
      if (e instanceof RequestError && e.status === 404) setReaderHandoff(false);
      else setProfileError(e instanceof Error ? e.message : String(e));
    });
    return () => {live = false;};
  }, [probe, discoveryClient, attempt]);
  if (profileError) return <main className="empty-state" role="alert">{profileError}
    <button onClick={() => {setProfileError(""); setAttempt(n => n + 1);}}>Retry</button></main>;
  if (collection.snapshot === undefined || readerHandoff === null) return <main className="empty-state">
    {collection.error ? <div role="alert">{collection.error} <button onClick={() => void collection.reload()}>Retry</button></div> : "Opening Workbench…"}
  </main>;
  return <Workbench client={client} collection={collection} discoveryClient={discoveryClient} readerHandoff={readerHandoff} {...props}/>;
}
function Workbench({ client = workbenchApi, researchClient = researchApi, discoveryClient = discoveryApi, collection, readerHandoff }: AppClients & {collection: CollectionState; readerHandoff: boolean}) {
  const [unified] = useState(() => {
    const params = new URLSearchParams(location.search);
    return params.get("workspace") === "unified" || params.get("mode") === "local";
  });
  const [legacyStream, setLegacyStream] = useState(unified);
  const [linkedDesk] = useState(() => !readerHandoff && unified && ["note","source"].some(key => new URLSearchParams(location.search).has(key)));
  const [desk, setDesk] = useState(linkedDesk);
  const [canNote, setCanNote] = useState(false);
  const manualProfile = readerHandoff || canNote || new URLSearchParams(location.search).get("mode") === "local";
  const [zh, setZh] = useState(() => {try {return localStorage.getItem("orbi:reading-language")==="zh";} catch {return false;}});
  const tr = (en:string, cn:string) => unified && zh ? cn : en;
  useEffect(() => {
    if (!unified || readerHandoff) return;
    let live = true;
    notesEnabled().then(ok => {if (live) setCanNote(ok);}).catch(() => {});
    return () => {live = false;};
  }, [unified, readerHandoff]);
  const mvp = !!collection.snapshot && !legacyStream;
  const reloadCollection = collection.snapshot ? collection.reload : null;
  const [picked, setPicked] = useState<CollectionArticle | null>(null);
  const pickedArticle = picked && (collection.snapshot?.articles.find(a => articleKey(a) === articleKey(picked)) ?? picked);
  const [metadata, setMetadata] = useState(false);
  const [timeline, setTimeline] = useState<Timeline>(empty);
  const requestedEvent = useRef<string | null>((() => {
    const value = new URLSearchParams(window.location.search).get("event");
    return value && /^[A-Za-z0-9_-]{1,128}$/.test(value) ? value : null;
  })());
  const [selected, setSelected] = useState<string | null>(mvp ? requestedEvent.current ?? collection.snapshot?.selectedId ?? null : null);
  const [reader, setReader] = useState<ReaderEntry | null>(null);
  const [pinnedVersion, setPinnedVersion] = useState(() => readerHandoff ? new URLSearchParams(location.search).get("readerVersion") : null);
  const [pinnedError, setPinnedError] = useState("");
  const [createdHandoff, setCreatedHandoff] = useState<ReaderHandoff | null>(null);
  const [annotationReady, setAnnotationReady] = useState<string | null>(null);
  const sourceReady = useCallback((entry: ReaderEntry) => setAnnotationReady(readerKey(entry)), []);
  const positions = useRef(new Map<string, ReadingAnchor>());
  const graphMemories = useRef(new Map<string, GraphMemory>());
  const [graphEntry, setGraphEntry] = useState<GraphEntry | null>(null);
  const [pausedGraph, setPausedGraph] = useState<GraphEntry | null>(null);
  const graphTrigger = useRef<HTMLElement | null>(null);
  const returnFocus = useRef(false);
  const readerFocus = useRef(false);
  const [query, setQuery] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const searchInput = useRef<HTMLInputElement>(null);
  const searchTrigger = useRef<HTMLButtonElement>(null);
  const searchWasOpen = useRef(false);
  const [workspace, setWorkspace] = useState<"stream" | "library">("stream");
  const [libraryOrigin, setLibraryOrigin] = useState(false);
  const [libraryConcept, setLibraryConcept] = useState<ConceptRef | null>(null);
  const [libraryScope, setLibraryScope] = useState<"research" | "directory">("research");
  const streamPosition = useRef(0);
  const [view, setView] = useState("all");
  const [incoming, setIncoming] = useState<Timeline | null>(null);
  const appliedHead = useRef<{scope:string;id:string | undefined} | null>(null);
  const [entities, setEntities] = useState<string[]>([]);
  const [target, setTarget] = useState<Entity | null>(null);
  const [revision, setRevision] = useState(0);
  const [readerRetry, setReaderRetry] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState("");
  const [mobileReader, setMobileReader] = useState(mvp && !!requestedEvent.current);
  const [panel, setPanel] = useState<
    "context" | "evidence" | "sources" | "jobs" | null
  >(() =>
    !unified && window.matchMedia?.("(min-width: 1151px)").matches ? "context" : null,
  );
  const [sources, setSources] = useState<Source[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const pollJobs = (!unified && !mvp) || panel === "jobs";
  const [investigationId, setInvestigationId] = useState<string | null>(() => {
    const id = new URLSearchParams(window.location.search).get("investigation");
    return id && /^[a-zA-Z0-9_-]{1,128}$/.test(id) ? id : null;
  });
  const [libraryObject, setLibraryObject] = useState<{id: string; sequence: number} | null>(null);
  const [researchSource, setResearchSource] = useState<ResearchMaterial | null>(null);
  const [continueFrom, setContinueFrom] = useState<Investigation | null>(null);
  const demoRun = readerHandoff ? investigationId : null;
  const investigation = useInvestigation(discoveryClient, demoRun ? null : investigationId);
  useEffect(() => {
    const url = new URL(window.location.href);
    if (investigationId) url.searchParams.set("investigation", investigationId);
    else url.searchParams.delete("investigation");
    window.history.replaceState(null, "", url);
  }, [investigationId]);
  const [importUrl, setImportUrl] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [dialogError, setDialogError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const scroll = useRef<HTMLElement>(null);
  const current = useRef<ReaderEntry | null>(null);
  const pendingRestore = useRef<ReaderEntry | null>(null);
  const investigationReturn = useRef<ReaderEntry | null>(null);
  const profileReturnPosition = useRef<number | null>(null);
  const scrollTimer = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );
  const initialized = useRef(false);
  const navigationChosen = useRef(false);
  const jobSnapshot = useRef("");
  const queryGeneration = useRef(0);
  const selectedVersion =
    timeline.items.find((item) => item.id === selected)?.versionId ??
    (reader?.id === selected ? reader.versionId : null);
  const listAnchor = useStreamAnchor(JSON.stringify([query, view, entities]), timeline.items.map(item => item.id).join("|"));
  const reportError = useCallback(
    (e: unknown) => setError(e instanceof Error ? e.message : String(e)),
    [],
  );
  const updateState = useCallback(
    async (id: string, patch: StatePatch) => {
      const state = await client.state(id, patch);
      setReader((previous) =>
        previous?.id === id ? { ...previous, state } : previous,
      );
      setTimeline((previous) => ({
        ...previous,
        items: previous.items.map((item) =>
          item.id === id ? { ...item, state } : item,
        ),
      }));
      if (patch.read !== undefined || patch.saved !== undefined) {
        setRevision((v) => v + 1);
        if (reloadCollection) void reloadCollection();
      }
      return state;
    },
    [client, reloadCollection],
  );
  const persistPosition = useCallback(() => {
    clearTimeout(scrollTimer.current);
    const item = current.current;
    if (item && scroll.current && scroll.current.clientHeight > 0) {
      positions.current.set(readerKey(item), captureAnchor(scroll.current));
      if (readerHandoff) return;
      void client
        .state(item.id, {
          position: scroll.current.scrollTop,
          versionId: item.versionId,
        })
        .catch(reportError);
    }
  }, [client, reportError, readerHandoff]);

  useEffect(() => {
    if (mvp) return;
    let cancelled = false;
    queryGeneration.current += 1;
    setLoading(true);
    const timer = setTimeout(() => {
      const params = new URLSearchParams({ q: query, view });
      entities.forEach((id) => params.append("entity_id", id));
      client
        .timeline(params)
        .then((result) => {
          if (cancelled) return;
          const scope = JSON.stringify([query, view, entities]);
          const head = appliedHead.current;
          const previousIndex = result.items.findIndex(i => i.id === head?.id);
          if (unified && view === "all" && head?.scope === scope && result.items.length && result.items[0].id !== head.id) {
            setIncoming(result);
          } else {
            setIncoming(null);
            appliedHead.current = {scope,id:result.items[0]?.id};
            setTimeline(old => unified && view === "all" && head?.scope === scope && previousIndex === 0 ? joinHead(old,result) : result);
          }
          setError("");
          if (!initialized.current) {
            initialized.current = true;
            setSelected(linkedDesk ? null : requestedEvent.current || result.selectedId || result.items[0]?.id || null);
            if (!navigationChosen.current)
              setMobileReader(Boolean(requestedEvent.current || demoRun || (!unified && result.selectedId)));
          }
        })
        .catch((e) => {
          if (!cancelled) reportError(e);
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, 150);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [client, query, view, entities, revision, reportError, mvp, unified]);
  useEffect(() => {
    let cancelled = false;
    if (!selected || demoRun) {
      setReader(null);
      setReading(false);
      return;
    }
    setReading(true);
    setPinnedError("");
    current.current = null;
    pendingRestore.current = null;
    client
      .reader(selected)
      .then((item) => {
        if (cancelled) return;
        if (readerHandoff && (item.id !== selected || (pinnedVersion && item.versionId !== pinnedVersion)))
          throw new Error("原文章版本已变化，未打开其他版本。");
        pendingRestore.current = item;
        setReader(item);
        if (!readerHandoff) void updateState(item.id, { selected: true, read: true }).catch(
          reportError,
        );
      })
      .catch((e) => {
        if (!cancelled) {
          setReader(null);
          current.current = null;
          if (readerHandoff) setPinnedError(e instanceof RequestError && e.status === 404 ? "原文章不存在（404）" : String(e instanceof Error ? e.message : e));
          else reportError(e);
        }
      })
      .finally(() => {
        if (!cancelled) setReading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [
    client,
    selected,
    selectedVersion,
    demoRun, readerHandoff, pinnedVersion,
    readerRetry,
    updateState,
    reportError,
  ]);
  useLayoutEffect(() => {
    const item = pendingRestore.current;
    if (
      !reading &&
      item &&
      item.id === reader?.id &&
      item.versionId === reader?.versionId &&
      (readerHandoff || item.bodyStatus !== "available" || annotationReady === readerKey(item)) &&
      scroll.current &&
      scroll.current.clientHeight > 0
    ) {
      // Restore only after the article exists; a pre-commit animation frame can clamp to zero.
      restoreAnchor(scroll.current, positions.current.get(readerKey(item)) ?? {top: item.state.position});
      current.current = item;
      pendingRestore.current = null;
      if (readerFocus.current) scroll.current.focus({preventScroll: true});
      readerFocus.current = false;
    }
  }, [reading, reader?.id, reader?.versionId, mobileReader, workspace, investigationId, annotationReady]);
  useLayoutEffect(() => {
    if (!mobileReader && workspace === "stream" && returnFocus.current) {
      const list = document.querySelector<HTMLElement>(".timeline-list");
      const row = [...(list?.querySelectorAll<HTMLElement>("[data-stream-entry]") ?? [])].find(el => el.dataset.streamEntry === selected);
      (row?.querySelector<HTMLElement>(".item-select") ?? list)?.focus({preventScroll: true});
      returnFocus.current = false;
    }
  }, [mobileReader, workspace, selected]);
  useLayoutEffect(() => {
    if (
      workspace === "stream" &&
      scroll.current &&
      !pendingRestore.current &&
      current.current
    ) {
      restoreAnchor(scroll.current, positions.current.get(readerKey(current.current)) ?? {top: streamPosition.current});
    }
  }, [workspace]);
  useLayoutEffect(() => {
    if (searchOpen) searchInput.current?.focus();
    else if (searchWasOpen.current) searchTrigger.current?.focus();
    searchWasOpen.current = searchOpen;
  }, [searchOpen]);
  useLayoutEffect(() => {
    if (!target && profileReturnPosition.current !== null && scroll.current) {
      scroll.current.scrollTop = profileReturnPosition.current;
      profileReturnPosition.current = null;
    }
  }, [target]);
  useEffect(() => {
    window.addEventListener("pagehide", persistPosition);
    return () => {
      window.removeEventListener("pagehide", persistPosition);
      clearTimeout(scrollTimer.current);
    };
  }, [persistPosition]);
  useEffect(() => {
    if (!pollJobs) return;
    let cancelled = false;
    async function poll() {
      try {
        const result = await client.jobs();
        if (cancelled) return;
        setJobs(result.items);
        const snapshot = JSON.stringify(
          result.items.map((j) => [j.id, j.status, j.updated_at]),
        );
        if (jobSnapshot.current && snapshot !== jobSnapshot.current)
          setRevision((v) => v + 1);
        jobSnapshot.current = snapshot;
      } catch {
        /* Reading remains usable; the task panel reports its own fetch errors. */
      }
    }
    void poll();
    const interval = setInterval(() => void poll(), 2500);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [client, pollJobs]);
  useEffect(() => {
    if (!mvp && panel === "sources")
      client
        .sources()
        .then((r) => setSources(r.items))
        .catch(reportError);
    if (panel === "jobs")
      client
        .jobs()
        .then((r) => setJobs(r.items))
        .catch(reportError);
  }, [panel, client, revision, reportError, mvp]);

  function select(id: string, version?: string) {
    readerFocus.current = true;
    setMetadata(false);
    setPicked(null);
    const url = new URL(window.location.href);
    url.searchParams.set("event", id);
    if (readerHandoff) {
      requestedEvent.current = id;
      setPinnedVersion(version ?? null);
      if (version) url.searchParams.set("readerVersion", version);
      else url.searchParams.delete("readerVersion");
    }
    window.history.replaceState(null, "", url);
    setInvestigationId(null);
    setWorkspace("stream");
    if (target && id !== selected) profileReturnPosition.current = null;
    setTarget(null);
    setPanel((previous) => (previous === "evidence" ? "context" : previous));
    if (id !== selected) {
      persistPosition();
      current.current = null;
      setSelected(id);
    }
    setMobileReader(true);
  }
  function backToStream() {
    persistPosition();
    returnFocus.current = true;
    setMobileReader(false);
  }
  function keepUserPosition() {
    if (pendingRestore.current && reader?.id === selected && !reading) {
      current.current = reader;
      pendingRestore.current = null;
      readerFocus.current = false;
    }
  }
  function openGraph(entry: GraphEntry) {
    persistPosition();
    graphTrigger.current = document.activeElement as HTMLElement;
    setGraphEntry(entry);
  }
  function closeGraph() {
    setGraphEntry(null);
    requestAnimationFrame(() => { if (graphTrigger.current?.isConnected) graphTrigger.current.focus({preventScroll: true}); });
  }
  function selectCollection(article: CollectionArticle) {
    setLibraryOrigin(false);
    setError("");
    if (article.eventId && article.quality === "FULL_TEXT") {
      select(article.eventId);
      setPanel(window.matchMedia?.("(min-width: 1151px)").matches ? "context" : null);
    } else {
      persistPosition();
      current.current = null;
      pendingRestore.current = null;
      setSelected(null);
      setInvestigationId(null);
      setTarget(null);
      setMetadata(true);
      setMobileReader(true);
      setPanel(null);
      const url = new URL(window.location.href);
      url.searchParams.delete("event");
      window.history.replaceState(null, "", url);
    }
    setPicked(article);
  }
  function openInvestigation(id: string) {
    if (!investigationId && reader && scroll.current) {
      investigationReturn.current = {...reader, state: {...reader.state, position: scroll.current.scrollTop}};
    }
    persistPosition();
    setTarget(null);
    setInvestigationId(id);
    setResearchSource(null);
    switchWorkspace("stream");
    setPanel("context");
    setMobileReader(true);
  }
  function returnToArticle() {
    const retained = investigationReturn.current;
    pendingRestore.current = retained?.id === reader?.id && retained?.versionId === reader?.versionId ? retained : reader;
    setInvestigationId(null);
    setPanel("context");
  }
  function switchWorkspace(next: "stream" | "library") {
    navigationChosen.current = true;
    if (workspace === "stream") {
      streamPosition.current = scroll.current?.scrollTop || 0;
      persistPosition();
    }
    setWorkspace(next);
  }
  function openConcept(concept: ConceptRef) {
    setLibraryScope("directory");
    setLibraryConcept({ ...concept });
    switchWorkspace("library");
  }
  function openTarget(next: Entity) {
    profileReturnPosition.current = scroll.current?.scrollTop ?? 0;
    persistPosition();
    setTarget(next);
    setMobileReader(true);
  }
  async function loadMore() {
    if (loadingMore || loading || timeline.nextOffset === null) return;
    const generation = queryGeneration.current;
    setLoadingMore(true);
    const params = new URLSearchParams({
      q: query,
      view,
      offset: String(timeline.nextOffset),
    });
    entities.forEach((id) => params.append("entity_id", id));
    try {
      const result = await client.timeline(params);
      if (generation === queryGeneration.current)
        setTimeline((previous) => ({
          ...result,
          items: [
            ...previous.items,
            ...result.items.filter(
              (item) => !previous.items.some((old) => old.id === item.id),
            ),
          ],
        }));
    } catch (e) {
      if (generation === queryGeneration.current) reportError(e);
    } finally {
      setLoadingMore(false);
    }
  }
  async function command(action: () => Promise<Job>) {
    setSubmitting(true);
    setDialogError("");
    try {
      await action();
      dialog.current?.close();
      setImportUrl("");
      setPanel("jobs");
      setMobileReader(true);
      setRevision((v) => v + 1);
    } catch (e) {
      setDialogError(e instanceof Error ? e.message : String(e));
      reportError(e);
    } finally {
      setSubmitting(false);
    }
  }
  const isDemo = timeline.items.some((item) => item.dataKind === "demo");
  const busy = jobs.some((job) => ["queued", "running"].includes(job.status));
  return (
    <GraphEntries open={openGraph} resume={pausedGraph ? () => {openGraph(pausedGraph); setPausedGraph(null);} : undefined}><div
      className={`workbench ${unified ? "unified-reading" : ""} ${workspace === "library" ? "library-open" : ""} ${mobileReader ? "show-reader" : ""}`}
    >
      <nav className="nav-rail" aria-label="Workspace">
        <div
          className="brand-mark"
          title="GetInformation"
          aria-label="GetInformation"
        >
          GI
        </div>
        <div className="nav-divider" />
        {collection.snapshot && <button className={`icon-button ${workspace === "stream" && mvp ? "active" : ""}`}
          title="Collection" aria-label="Collection" aria-current={workspace === "stream" && mvp ? "page" : undefined}
          onClick={() => {setLegacyStream(false); switchWorkspace("stream"); setPanel(null); setMobileReader(false);}}>
          <Rss size={20}/>
        </button>}
        <button
          className={`icon-button ${workspace === "stream" && !mvp ? "active" : ""}`}
          title="Stream"
          aria-label="Stream"
          aria-current={workspace === "stream" && !mvp ? "page" : undefined}
          onClick={() => {
            setLegacyStream(true);
            setMetadata(false);
            switchWorkspace("stream");
            setMobileReader(false);
          }}
        >
          <Inbox size={20} />
        </button>
        <button
          className={`icon-button ${workspace === "library" ? "active" : ""}`}
          title="Library"
          aria-label="Library"
          aria-current={workspace === "library" ? "page" : undefined}
          onClick={() => switchWorkspace("library")}
        >
          <Library size={20} />
        </button>
        <div className="nav-spacer" />
        {unified && <button className="icon-button" title={tr("Switch to Chinese","切换为英文")} aria-label={tr("Switch to Chinese","切换为英文")}
          onClick={() => {setZh(!zh); try {localStorage.setItem("orbi:reading-language", zh ? "en":"zh");} catch { /* optional preference */ }}}><Languages size={18}/></button>}
        <Appearance />
        {!readerHandoff && <button
          className="icon-button"
          title="Sources"
          aria-label="Sources"
          onClick={() => {
            switchWorkspace("stream");
            setTarget(null);
            setPanel("sources");
            setMobileReader(true);
          }}
        >
          <Rss size={20} />
        </button>}
        {!readerHandoff && <button
          className="icon-button"
          title="Activity"
          aria-label="Activity"
          onClick={() => {
            switchWorkspace("stream");
            setTarget(null);
            setPanel("jobs");
            setMobileReader(true);
          }}
        >
          <ListChecks size={20} />
          {busy && <span className="activity-dot" />}
        </button>}
        <div className="nav-bottom">
          <span className="local-indicator" title="Local only" />
          <span>LOCAL</span>
        </div>
      </nav>
      <section
        className="timeline"
        aria-label="Research stream"
        hidden={workspace !== "stream"}
      >
        {mvp && collection.snapshot ? <CollectionStream data={collection.snapshot} state={collection}
          selected={pickedArticle && articleKey(pickedArticle)} onSelect={selectCollection}/> : <>
        <header className="timeline-header">
          {searchOpen || query ? (
            <label className="search-field stream-search">
              <Search size={15} />
              <input
                ref={searchInput}
                aria-label="Search articles"
                placeholder="Search articles"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape" && !query) setSearchOpen(false);
                }}
              />
              <button
                className="icon-button"
                aria-label={query ? "Clear search" : "Close search"}
                title={query ? "Clear search" : "Close search"}
                onClick={() => {
                  if (query) {
                    setQuery("");
                    searchInput.current?.focus();
                  } else setSearchOpen(false);
                }}
              >
                <X size={15} />
              </button>
            </label>
          ) : (
            <>
              <h1>{tr("Stream","动态")}</h1>
              <button
                className="icon-button stream-search-trigger"
                ref={searchTrigger}
                aria-label="Search Stream"
                title="Search Stream"
                onClick={() => setSearchOpen(true)}
              >
                <Search size={18} />
              </button>
            </>
          )}
          {!manualProfile && <button
            className="icon-button"
            title="Add article link"
            aria-label="Add article link"
            onClick={() => {
              setDialogError("");
              dialog.current?.showModal();
            }}
          >
            <Plus size={19} />
          </button>}
        </header>
        {unified && !readerHandoff && <div className="desk-entry"><button onClick={() => {persistPosition();setDesk(true);}}><BookOpen size={16}/>{tr("Continue my research","继续我的研究")}</button>
          <button className="icon-button" title={tr("Check stored updates","查看本地更新")} aria-label={tr("Check stored updates","查看本地更新")} onClick={() => setRevision(n=>n+1)}><RefreshCw size={15}/></button></div>}
        {incoming && !loading && appliedHead.current?.scope === JSON.stringify([query,view,entities]) && <button className="arrival-entry" onClick={() => {
          appliedHead.current={scope:JSON.stringify([query,view,entities]),id:incoming.items[0]?.id};
          setTimeline(old => joinHead(old,incoming));setIncoming(null);
        }}>{(() => {
          const count = incoming.items.findIndex(i => i.id === appliedHead.current?.id);
          if (count <= 0) return tr("Show updated list","显示已更新列表");
          const names = [...new Set(incoming.items.slice(0,count).map(i=>i.sourceLabel))];
          return <><span className="arrival-sources" aria-hidden="true" title={names.join(", ")}>{names.slice(0,3).map(n=><span key={n}>{n.slice(0,1)}</span>)}</span>
            {tr(`Show ${count} new`,`显示 ${count} 条新动态`)}</>;
        })()}</button>}
        <FocusLens
          instant={unified}
          entities={timeline.entities}
          selected={entities}
          onChange={setEntities}
        />
        <div className="view-tabs" role="group" aria-label="Reading filters">
          {[
            ["all", tr("All","全部")],
            ["unread", tr("Unread","未读")],
            ["saved", tr("Saved","已保存")],
          ].map(([id, label]) => (
            <button
              key={id}
              className={view === id ? "current" : ""}
              aria-current={view === id ? "true" : undefined}
              onClick={() => setView(id)}
            >
              {label}
            </button>
          ))}
          <span className="dataset-count">{countLabel(timeline.total, "item")}</span>
        </div>
        <div className="timeline-list" aria-busy={loading} ref={listAnchor.ref} onScroll={listAnchor.onScroll} tabIndex={-1}>
          {loading && !timeline.items.length && (
            <p className="empty-state">Loading articles…</p>
          )}
          {!loading && !timeline.items.length && (
            <p className="empty-state">
              {error ? "Articles unavailable" : "No matching articles"}
            </p>
          )}
          {timeline.items.map((item) => (
            <TimelineItem
              key={item.id}
              item={item}
              compact={unified}
              selected={selected === item.id}
              onSelect={(id) => {
                setLibraryOrigin(false);
                select(id);
              }}
              onTarget={(next, shift) => {
                if (shift) {
                  if (!entities.includes(next.id) && entities.length >= 50) {
                    setError(
                      "You can focus on up to 50 targets. Remove one before adding another.",
                    );
                    return;
                  }
                  setEntities((ids) =>
                    ids.includes(next.id)
                      ? ids.filter((id) => id !== next.id)
                      : [...ids, next.id],
                  );
                } else {
                  openTarget(next);
                }
              }}
            />
          ))}
          {timeline.nextOffset !== null && (
            <button
              className="text-button"
              disabled={loading || loadingMore}
              onClick={() => void loadMore()}
            >
              {loadingMore ? "Loading…" : "Load more"}
            </button>
          )}
        </div>
        <footer className="timeline-footer">
          <span>
            {unified ? "Orbisarium" : "GetInformation"}
            {isDemo && <> · <span className="demo-label">Demo data</span></>}
          </span>
          {!manualProfile && <button
            className="icon-button"
            title="Refresh sources"
            aria-label="Refresh sources"
            disabled={submitting || busy}
            onClick={() => void command(() => client.refresh())}
          >
            <RefreshCw size={15} className={busy ? "spinning" : ""} />
          </button>}
        </footer></>}
      </section>
      <main
        className="reader"
        aria-label="Reader"
        hidden={workspace !== "stream"}
      >
        <div
          className={`reader-workspace ${panel && !target ? "with-panel" : ""}`}
        >
          <div className="reader-main">
            {demoRun ? (
              <ReaderHandoffView key={demoRun} id={demoRun} initial={createdHandoff?.id === demoRun ? createdHandoff : null}
                client={client} onReturn={run => {
                  const origin = run?.citations.find(c => c.versionId === run.documentVersionId);
                  const event = origin?.eventId ?? requestedEvent.current;
                  const version = run?.documentVersionId ?? pinnedVersion;
                  if (event && version) select(event, version);
                  else {setInvestigationId(null); setSelected(null); backToStream();}
                }}/>
            ) : investigationId ? (
              <InvestigationReader
                run={investigation.run} error={investigation.error} refresh={investigation.refresh}
                client={discoveryClient} onBack={returnToArticle}
                onContinue={collection.snapshot ? undefined : (run) => {setContinueFrom(run); setPanel("jobs");}}
                onContext={() => setPanel(panel === "context" ? null : "context")}
                onList={() => {setPanel("jobs"); setMobileReader(true);}}
                source={researchSource} onSourceBack={() => setResearchSource(null)}
              />
            ) : metadata && pickedArticle ? (
              <CollectionMetadata article={pickedArticle} onBack={() => setMobileReader(false)}/>
            ) : target ? (
              <TargetProfile
                entityId={target.id}
                client={client}
                onReturn={() => setTarget(null)}
                onSelectEvent={select}
                onConcept={openConcept}
              />
            ) : (
              <>
                <header className="reader-toolbar">
                  <div className="breadcrumb">
                    {libraryOrigin && (
                      <button
                        className="icon-button"
                        title="Back to Library"
                        aria-label="Back to Library"
                        onClick={() => switchWorkspace("library")}
                      >
                        <Library size={17} />
                      </button>
                    )}
                    <button
                      className="icon-button back-button"
                      title={tr("Back to Stream","返回动态")}
                      aria-label={tr("Back to Stream","返回动态")}
                      onClick={backToStream}
                    >
                      <ArrowLeft size={18} />
                    </button>
                    <span>Workspace</span>
                    <span>/</span>
                    <strong>{reader?.entities[0]?.name || "Library"}</strong>
                  </div>
                  <div className="reader-actions">
                    {unified && !readerHandoff && reader && <button className="icon-button" title={tr("Continue my research","继续我的研究")} aria-label={tr("Open research desk","打开研究列表")} onClick={() => {persistPosition();setDesk(true);}}><BookOpen size={17}/></button>}
                    {reader && (
                      <>
                        <GraphButton label="Local Graph" entry={{center: {id: reader.documentId, kind: "document"}, label: reader.title, client: localResearchApi, scope: "local",
                          onDocument: async id => {const item = await resolveLocalArticle(id); select(item.eventId); return true;}}}/>
                        {!readerHandoff && <><button
                          className={`icon-button ${reader.state.saved ? "active" : ""}`}
                          aria-label={
                            reader.state.saved
                              ? "Unsave article"
                              : "Save article"
                          }
                          title={
                            reader.state.saved
                              ? "Unsave article"
                              : "Save article"
                          }
                          onClick={() =>
                            void updateState(reader.id, {
                              saved: !reader.state.saved,
                            }).catch(reportError)
                          }
                        >
                          <Bookmark
                            size={17}
                            fill={reader.state.saved ? "currentColor" : "none"}
                          />
                        </button>
                        <button
                          className="icon-button"
                          aria-label={
                            reader.state.read ? "Mark unread" : "Mark read"
                          }
                          title={
                            reader.state.read ? "Mark unread" : "Mark read"
                          }
                          onClick={() =>
                            void updateState(reader.id, {
                              read: !reader.state.read,
                            }).catch(reportError)
                          }
                        >
                          <Check size={17} />
                        </button></>}
                        <button
                          className="icon-button"
                          title="View evidence"
                          aria-label="View evidence"
                          aria-pressed={panel === "evidence"}
                          onClick={() =>
                            setPanel(
                              panel === "evidence" ? "context" : "evidence",
                            )
                          }
                        >
                          <FileSearch size={17} />
                        </button>
                        <button
                          className="icon-button"
                          title="Sources and targets"
                          aria-label="Sources and targets"
                          aria-pressed={panel === "context"}
                          onClick={() =>
                            setPanel(panel === "context" ? null : "context")
                          }
                        >
                          <PanelRight size={17} />
                        </button>
                      </>
                    )}
                  </div>
                </header>
                {error && (
                  <div className="error-banner" role="alert">
                    <span>{error}</span>
                    <button
                      onClick={() => {
                        setError("");
                        setRevision((v) => v + 1);
                        setReaderRetry((v) => v + 1);
                      }}
                    >
                      Retry
                    </button>
                  </div>
                )}
                <article
                  className="reader-scroll"
                  ref={scroll}
                  tabIndex={0}
                  aria-label="Article body"
                  data-reader-version={reader?.versionId}
                  data-reading-ready={!reading && reader && (readerHandoff || reader.bodyStatus !== "available" || annotationReady === readerKey(reader)) ? "true" : "false"}
                  onWheel={keepUserPosition}
                  onPointerDown={keepUserPosition}
                  onKeyDown={event => {
                    if (["PageDown","PageUp","Home","End","ArrowDown","ArrowUp"," "].includes(event.key))
                      keepUserPosition();
                  }}
                  onScroll={() => {
                    const item = current.current;
                    if (item && scroll.current?.clientHeight) positions.current.set(readerKey(item), captureAnchor(scroll.current));
                    clearTimeout(scrollTimer.current);
                    scrollTimer.current = setTimeout(persistPosition, 350);
                  }}
                  aria-busy={reading}
                >
                  {readerHandoff && pinnedError ? (
                    <p className="status-note" role="alert">{pinnedError}</p>
                  ) : reading || (selected && reader?.id !== selected) ? (
                    <p className="empty-state">Opening article…</p>
                  ) : reader && reader.id === selected ? (
                    <div className="reader-document">
                      <h1>{reader.title}</h1>
                      {readerHandoff && reader.dataKind === "real" && reader.bodyStatus === "available" &&
                        <StartReaderHandoff key={readerKey(reader)} entry={reader} onCreated={run => {
                          persistPosition();
                          select(reader.id, reader.versionId);
                          setPanel(null);
                          setCreatedHandoff(run);
                          setInvestigationId(run.id);
                        }}/>}
                      <div className="document-meta">
                        <span>
                          <span className="meta-label">{tr("Source","来源")}</span>{" "}
                          {reader.sourceLabel}
                        </span>
                        {reader.author && <span><span className="meta-label">Author</span>{" "}{reader.author}</span>}
                        <span>
                          <span className="meta-label">
                            {reader.publishedAt ? tr("Published","发布") : tr("Captured","收录")}
                          </span>{" "}
                          <time dateTime={reader.publishedAt || reader.capturedAt || undefined}
                            title={reader.publishedAt || reader.capturedAt || undefined}>
                            {reader.publishedAt ? publicationDay(reader.publishedAt) || "Unknown" : dateLabel(reader.capturedAt)}
                          </time>
                        </span>
                        <span>
                          {reader.origin === "archive"
                            ? "Archive"
                            : reader.origin === "historical_recovery"
                              ? "Historical recovery / Private local"
                            : reader.dataKind === "demo"
                              ? "Demo data"
                              : "Public source"}
                        </span>
                        <span>
                          {reader.analysis
                            ? "Existing analysis"
                            : "Not analyzed"}
                        </span>
                      </div>
                      {reader.sourceUrl && (
                        <a
                          className="original-link"
                          href={reader.sourceUrl}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {tr("Original source","查看原文")} <ExternalLink size={13} />
                        </a>
                      )}
                      <div className="document-rule" />
                      <h2 className="section-label">{tr("Source text","原文")}</h2>
                      {reader.bodyStatus === "available" ? (
                        readerHandoff ? <div className="prose"><SourceMarkup body={reader.body} title={reader.title}
                          sourceUrl={reader.sourceUrl} onOpenEvent={select} metadata={{publishedAt: reader.publishedAt, author: reader.author}}/></div> : <AnnotatedSource
                          readOnly={manualProfile}
                          entry={reader}
                          client={client}
                          onOpenEvent={select}
                          onError={reportError}
                          onReady={sourceReady}
                        />
                      ) : (
                        <p className="status-note">
                          The local body is missing or failed its integrity
                          check. The original link remains available.
                        </p>
                      )}
                      <button
                        className="reader-evidence"
                        onClick={() => setPanel("evidence")}
                        aria-label="Inspect evidence for this article"
                      >
                        <FileSearch size={17} />
                        <span>
                          <strong>Evidence and sources</strong>
                          <small>Source version, linked claims and gaps</small>
                        </span>
                      </button>
                      {reader.analysis && (
                        <section className="analysis-section">
                          <h2 className="section-label">Existing analysis</h2>
                          <Markdown>{reader.analysis.text}</Markdown>
                        </section>
                      )}
                    </div>
                  ) : (
                    <div className="empty-state">
                      <Inbox size={28} />
                      <h2>No event selected</h2>
                    </div>
                  )}
                </article>
              </>
            )}
          </div>
          {!demoRun && panel === "context" && investigationId && <InvestigationContext
            run={investigation.run} client={discoveryClient} researchClient={researchClient}
            onRefresh={investigation.refresh} onSource={(source) => {
              setResearchSource(source);
              if (window.matchMedia?.("(max-width: 1150px)").matches) setPanel(null);
            }} onClose={() => setPanel(null)}
            onObject={(id) => {
              setLibraryScope("research"); setLibraryObject((old) => ({id, sequence: (old?.sequence ?? 0)+1}));
              switchWorkspace("library");
            }}
          />}
          {!investigationId && panel === "context" &&
            reader &&
            reader.id === selected &&
            !target && (
              <ContextPanel
                entry={reader}
                client={client}
                target={null}
                onTargetChange={(next) => {
                  if (next) openTarget(next);
                }}
                onClose={() => setPanel(null)}
              />
            )}
          {!investigationId && panel === "evidence" &&
            reader &&
            reader.id === selected &&
            !target && (
              <EvidencePanel
                entry={reader}
                client={client}
                onBack={() => setPanel("context")}
                onClose={() => setPanel(null)}
              />
            )}
          {(panel === "sources" || panel === "jobs") && (
            <aside
              className="context-panel"
              aria-label={panel === "sources" ? "Sources" : "Activity"}
            >
              <div className="panel-heading">
                <h2>{panel === "sources" ? "Sources" : "Activity"}</h2>
                <button
                  className="icon-button"
                  title="Close panel"
                  aria-label="Close panel"
                  onClick={() => setPanel(null)}
                >
                  <X size={16} />
                </button>
              </div>
              {panel === "sources" && mvp && collection.snapshot ? <CollectionHealth data={collection.snapshot} state={collection}/> : panel === "sources" ? (
                <>
                  <button
                    className="command-button"
                    disabled={busy || submitting}
                    onClick={() => void command(() => client.refresh())}
                  >
                    <RefreshCw size={14} />
                    Refresh three sources
                  </button>
                  {sources.map((source) => (
                    <section className="source-row" key={source.id}>
                      <a href={source.url} target="_blank" rel="noreferrer">
                        {source.name}
                      </a>
                      <p>{statuses[source.status] || source.status}</p>
                      <small>
                        Last success: {dateLabel(source.last_success)}
                      </small>
                    </section>
                  ))}
                </>
              ) : (
                <>
                  <InvestigationActivity client={discoveryClient} jobs={jobs} parent={continueFrom} readOnly={!!collection.snapshot}
                    onOpen={openInvestigation} onStarted={() => {setContinueFrom(null); setRevision((v) => v + 1);}}/>
                  {!jobs.length && (
                    <p className="muted">No acquisition tasks yet</p>
                  )}
                  {jobs.filter((job) => job.kind !== "investigation").map((job) => (
                    <section className="job-row" key={job.id}>
                      <h3>
                        {job.kind === "import"
                          ? "Import link"
                          : "Refresh sources"}
                      </h3>
                      <span className={`job-status ${job.status}`}>
                        {statuses[job.status] || job.status}
                      </span>
                      {job.payload.url && (
                        <a
                          href={job.payload.url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          Original link <ExternalLink size={12} />
                        </a>
                      )}
                      {job.results.map((result, i) => (
                        <div key={i}>
                          <strong>{result.name}</strong>
                          {result.added !== undefined && (
                            <p>
                              Added {result.added} · Updated {result.updated} ·
                              Duplicate {result.duplicate} · Failed{" "}
                              {result.failed}
                            </p>
                          )}
                          {result.outcome && (
                            <p>
                              {
                                (
                                  {
                                    added: "Added to library",
                                    updated: "New version saved",
                                    duplicate: "Content already exists",
                                  } as Record<string, string>
                                )[result.outcome]
                              }
                            </p>
                          )}
                          {result.id && (
                            <button
                              className="text-button"
                              onClick={() => {
                                select(result.id!);
                                setPanel(null);
                              }}
                            >
                              Read article
                            </button>
                          )}
                          {result.error && (
                            <p className="status-note">{result.error}</p>
                          )}
                          {result.errors?.map((error, i) => (
                            <p className="status-note" key={i}>
                              {error}
                            </p>
                          ))}
                        </div>
                      ))}
                      {["failed", "partial", "interrupted"].includes(
                        job.status,
                      ) && (
                        <button
                          className="text-button"
                          disabled={submitting}
                          onClick={() =>
                            void command(() => client.retry(job.id))
                          }
                        >
                          Retry task
                        </button>
                      )}
                    </section>
                  ))}
                </>
              )}
            </aside>
          )}
        </div>
      </main>
      <ResearchLibraryWorkspace
        client={researchClient}
        openRequest={libraryObject}
        active={workspace === "library" && libraryScope === "research"}
        onDirectory={() => setLibraryScope("directory")}
      />
      <LibraryWorkspace
        client={client}
        active={workspace === "library" && libraryScope === "directory"}
        onResearch={() => setLibraryScope("research")}
        requestedConcept={libraryConcept}
        onSelectEvent={(id) => {
          setLibraryOrigin(true);
          select(id);
        }}
      />
      <dialog ref={dialog} className="import-dialog">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void command(() => client.importUrl(importUrl));
          }}
        >
          <div className="panel-heading">
            <h2>Add article link</h2>
            <button
              type="button"
              className="icon-button"
              title="Close"
              aria-label="Close"
              onClick={() => dialog.current?.close()}
            >
              <X size={18} />
            </button>
          </div>
          <label htmlFor="article-url">Public article URL</label>
          <input
            id="article-url"
            type="url"
            required
            autoFocus
            value={importUrl}
            onChange={(event) => setImportUrl(event.target.value)}
            placeholder="https://…"
          />
          <p className="muted">
            Public HTML articles only. Login-only content, PDFs, audio and video
            are not supported yet.
          </p>
          {dialogError && <p role="alert">{dialogError}</p>}
          <button className="command-button" disabled={submitting}>
            <Link2 size={16} />
            {submitting ? "Submitting…" : "Fetch article"}
          </button>
        </form>
      </dialog>
      {desk && <ResearchDesk client={client} enabled={canNote} article={reading || reader?.id !== selected ? null : reader}
        zh={zh} onClose={() => {
          setDesk(false);
          const url = new URL(location.href);
          for (const key of ["note","source","version","representation","representationHash"]) url.searchParams.delete(key);
          history.replaceState(null,"",url);
        }} onSelect={select}/>}
    </div>
    {graphEntry && <GraphModal entry={graphEntry} memories={graphMemories.current} onClose={closeGraph} onPaper={snapshot => {
      setPausedGraph(graphEntry);
      setLibraryScope("research");
      setLibraryObject(old => ({id:snapshot.ref.id, sequence:(old?.sequence ?? 0)+1}));
      switchWorkspace("library");
      closeGraph();
    }}/>}
    </GraphEntries>
  );
}
