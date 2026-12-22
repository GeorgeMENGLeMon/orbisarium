import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { ArrowUpRight, Bookmark, BookOpen, ChevronLeft, Compass, FileText, GraduationCap, House, Library, Lightbulb, ListTree, Lock, Newspaper, PanelLeftClose, PanelLeftOpen, PanelsTopLeft, Rss, Search, Settings, Star, X } from "lucide-react";
import StreamViews, {kindNames, scopeNames, type StreamKind, type StreamScope} from "./StreamViews";
import { FocusedMedia } from "./FocusedMedia";
import { EditorialEditor } from "./EditorialEditor";
import { StreamHighlights } from "./StreamHighlights";
import { publicSourceUrl, publicationDay } from "../reader/sourceMarkupPolicy";
import { act, getStream, getStreamItem, type ReadingStreamPageRef, type StreamAction, type StreamData, type StreamItem } from "./client";
import StreamInspector from "./StreamInspector";
import StreamLibrary from "./StreamLibrary";
import StreamSourcesView from "./StreamSourcesView";
import { ColleagueMark } from "./ColleagueMark";
import { ArrivalList } from "./ArrivalList";
import StreamSettings, {type Appearance} from "./StreamSettings";
import ReadingRecall, {ReadingReply, type IonConversationTurn, type OpenedRecall, type ReadingSynthesis, type RecallChoices} from "./ReadingRecall";
import RecallNote from "./RecallNote";
import ReadingTabs, {versionKey} from "./ReadingTabs";
import { PublisherFrame, snapshotUrl } from "./PublisherLayout";
import { useReadingWidth } from "./useReadingWidth";
import PaneResize, {paneBounds,usePaneSizes} from "./PaneResize";
import type { ReadingProfileId } from "./readingInstructions";
import "./ReadingStream.css";

type Tab = "outline" | "agent" | "graph";
type Target = { id: string; section?: string; version?: string; quote?: string; recalled?: boolean };
const kinds = {
  original: ["原文", Newspaper], paper: ["论文", GraduationCap],
  report: ["Report", FileText], idea: ["Idea", Lightbulb],
} as const;
const themeKey = "orbisarium.reading-stream.theme";
const pinsKey = "orbisarium.reading-stream.pinned-versions";
const fontKey = "orbisarium.reading-stream.font-size";
const retainVersion = (refs: ReadingStreamPageRef[], ref: ReadingStreamPageRef) =>
  refs.some(r => r.itemId === ref.itemId && r.versionId === ref.versionId) ? refs : [...refs,ref];

function readPins(): ReadingStreamPageRef[] {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(pinsKey) ?? "[]");
    return Array.isArray(raw) ? raw.reduce<ReadingStreamPageRef[]>((refs, ref) =>
      typeof ref?.itemId === "string" && typeof ref?.versionId === "string"
        ? retainVersion(refs,{itemId:ref.itemId,versionId:ref.versionId}) : refs, []) : [];
  } catch { return []; }
}

function fromUrl(): Target {
  const url = new URL(window.location.href);
  let section: string | undefined;
  try { section = decodeURIComponent(url.hash.slice(1)) || undefined; } catch { /* Ignore malformed fragments. */ }
  return { id: url.searchParams.get("item") || "", section, version: url.searchParams.get("version") || undefined };
}

function useNarrow(query: string) {
  const [matches, set] = useState(() => window.matchMedia?.(query).matches ?? false);
  useEffect(() => {
    const media = window.matchMedia?.(query);
    if (!media) return;
    const sync = () => set(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, [query]);
  return matches;
}

function Kind({ item }: { item: StreamItem }) {
  const [name, Icon] = kinds[item.kind];
  return <span className="rs-kind"><Icon size={14} aria-hidden="true" />{name}</span>;
}

function BrandMark() {
  return <span className="rs-mark" title="Orbisarium"><svg role="img" aria-label="Orbisarium" viewBox="0 0 36 36" width="34" height="34">
    <rect width="36" height="36" rx="11" fill="var(--rs-ink)"/><g fill="none" stroke="var(--rs-page)" strokeWidth="2.15">
      <circle cx="18" cy="18" r="8.1"/><path d="M6 21c2 3 10 2 17-2 5-2.8 8-6.2 6.8-8.1M6 21c-.6-1.2.2-3 2.3-5"/></g></svg></span>;
}

function publishedTime(item: StreamItem) {
  const time = Date.parse(item.publishedAt ?? "");
  return Number.isFinite(time) ? time : -Infinity;
}

function Avatar({ item }: { item: StreamItem }) {
  const src = item.avatarUrl && /^\/api\/v1\/workbench\/reading-stream\/logos\/[\w-]+$/.test(item.avatarUrl) ? item.avatarUrl : null;
  const [failed, setFailed] = useState("");
  if (!src && item.publisher==="Orbisarium" && (item.kind==="idea" || item.kind==="report")) {
    return <span className="rs-avatar rs-publisher-mark" aria-hidden="true"><BrandMark/></span>;
  }
  return <span className="rs-avatar" aria-hidden="true">{src && src !== failed
    ? <img src={src} alt="" referrerPolicy="no-referrer" onError={() => setFailed(src)} />
    : Array.from(item.publisher.trim())[0]?.toUpperCase() || <Newspaper size={15} />}</span>;
}

function Tool({ label, children, onClick, pressed, testid, disabled, shortcut }: {
  label: string; children: ReactNode; onClick: () => void; pressed?: boolean; testid?: string; disabled?: boolean; shortcut?: string;
}) {
  return <button type="button" className="rs-tool" aria-label={label} title={shortcut ? label + " (Ctrl / ⌘ + K)" : label} aria-keyshortcuts={shortcut}
    aria-pressed={pressed} data-testid={testid} onClick={onClick} disabled={disabled}>{children}</button>;
}

function Sheet({ children, onClose }: { children: ReactNode; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = dialog.current;
    el?.showModal();
    el?.querySelector<HTMLInputElement>("#rs-recall-input")?.focus({preventScroll:true});
    return () => el?.close();
  }, []);
  return <dialog ref={dialog} id="rs-reading-inspector" aria-label="阅读面板" className="rs-sheet"
    onCancel={e => { e.preventDefault(); onClose(); }}
    onClick={e => { if (e.target === dialog.current) {
      const box = dialog.current.getBoundingClientRect();
      if (e.clientY < box.top || e.clientX < box.left || e.clientX > box.right || e.clientY > box.bottom) onClose();
    } }}>{children}</dialog>;
}

function ColleagueWindow({children, onClose}: {children:ReactNode; onClose:()=>void}) {
  return <dialog open id="rs-colleague-window" className="rs-colleague-window"
    aria-label="Geo 工作窗" data-testid="stream-inspector" onCancel={e=>{e.preventDefault();onClose();}}>{children}</dialog>;
}

export default function ReadingStream() {
  const {sizes,viewport,change:changePane} = usePaneSizes();
  const [fontSize,setFontSize] = useState(() => {
    const size=Number(localStorage.getItem(fontKey));
    return Number.isInteger(size) && size>=12 && size<=24 ? size : 16;
  });
  const scale = fontSize / 16;
  const [feedCollapsed,setFeedCollapsed] = useState(false);
  const [ionFeedCollapsed,setIonFeedCollapsed] = useState(true);
  const [listMotion,setListMotion] = useState(false);
  const [libraryOpen,setLibraryOpen] = useState(() => {
    const viewParam = new URLSearchParams(location.search).get("view");
    return viewParam === "library" || viewParam === "observatory";
  });
  const [sourcesOpen,setSourcesOpen] = useState(() => new URLSearchParams(location.search).get("view") === "sources");
  const [libraryProfileId,setLibraryProfileId] = useState<string>();
  const [libraryViewMode,setLibraryViewMode] = useState<"directory" | "graph" | "brief">(() =>
    new URLSearchParams(location.search).get("view") === "observatory" ? "brief" : "directory",
  );
  const [libraryGraphCenterId,setLibraryGraphCenterId] = useState<string>();
  const changeScale = useCallback((value:number) => {
    setFontSize(value); localStorage.setItem(fontKey,String(value));
  }, []);
  useEffect(() => {
    const zoom = (event:KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.altKey || event.isComposing) return;
      if (!["+","=","-","0"].includes(event.key)) return;
      event.preventDefault();
      changeScale(event.key === "0" ? 16 : Math.max(12,Math.min(24,fontSize+(event.key === "-" ? -2 : 2))));
    };
    window.addEventListener("keydown",zoom);
    return () => window.removeEventListener("keydown",zoom);
  }, [fontSize,changeScale]);
  const [sourceStage,setSourceStage] = useState(0);
  const sourcePublisher = useRef<HTMLDivElement>(null);
  const sourceDate = useRef<HTMLDivElement>(null);
  const sourceLink = useRef<HTMLAnchorElement>(null);
  const [data, setData] = useState<StreamData | null>(null);
  const [target, setTarget] = useState<Target>(fromUrl);
  const [layout, setLayout] = useState(() => new URL(location.href).searchParams.get("layout") === "publisher");
  const systemDark = useNarrow("(prefers-color-scheme: dark)");
  const [view, setView] = useState<"list" | "reader">(() => fromUrl().id ? "reader" : "list");
  const [filter, setFilter] = useState<StreamScope>("all");
  const [kindFilter, setKindFilter] = useState<StreamKind>("all");
  const [listQuery, setListQuery] = useState("");
  const [showPrivate, setShowPrivate] = useState(true);
  const [loadingBodyId, setLoadingBodyId] = useState<string | null>(null);
  const loadingItems = useRef(new Set<string>());
  const [tab, setTab] = useState<Tab | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const settingsTrigger = useRef<HTMLButtonElement>(null);
  const [openVersions, setOpenVersions] = useState<ReadingStreamPageRef[]>([]);
  const [pinnedVersions, setPinnedVersions] = useState(readPins);
  const recallInput = useRef<HTMLInputElement | HTMLTextAreaElement>(null);
  const [cloudSelected,setCloudSelected] = useState(false);
  const [selectedModel,setSelectedModel] = useState<string>();
  const [synthesis,setSynthesis] = useState<ReadingSynthesis>();
  const [conversation,setConversation] = useState<IonConversationTurn[]>([]);
  const noteDrafts = useRef(new Map<string,string>());
  const [queries, setQueries] = useState<Record<string,string>>({});
  const [profile, setProfile] = useState<ReadingProfileId>("brief");
  const [replies, setReplies] = useState<Record<string,OpenedRecall | undefined>>({});
  const [choices, setChoices] = useState<Record<string,RecallChoices | undefined>>({});
  const focusReturn = useRef<HTMLElement | null>(null);
  const focusRestoreFrame = useRef(0);
  const [theme, setTheme] = useState<Appearance>(() => {
    const v = localStorage.getItem(themeKey);
    return v === "light" || v === "dark" ? v : "system";
  });
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const serial = useRef<Promise<unknown>>(Promise.resolve());
  const revision = useRef(0);
  const reader = useRef<HTMLElement>(null);
  const textWidth = useReadingWidth(reader);
  const selectedRow = useRef<HTMLButtonElement>(null);
  const narrow = useNarrow("(max-width: 900px)");
  const positions = useRef(new Map<string,number>());
  const sheet = useNarrow("(max-width: 1199px)");
  const rightKind = tab === "agent" ? "agent" : "inspector";
  const listCollapsed = tab === "agent" ? ionFeedCollapsed : feedCollapsed;
  const setListCollapsed = tab === "agent" ? setIonFeedCollapsed : setFeedCollapsed;
  const listVisible = !listCollapsed && viewport>900 && !(tab==="agent" && viewport<1240);
  const available = viewport/scale - (tab === "agent" && viewport < 1240 ? 52 : 56)
    - (listVisible ? sizes.list : 0);
  const rightMax = Math.max(paneBounds[rightKind][0],Math.min(paneBounds[rightKind][1],
    available-420));
  const preferredRight = rightKind === "agent" ? sizes.agent ?? Math.round(available / 2) : sizes.inspector;
  const rightSize = Math.max(paneBounds[rightKind][0], Math.min(preferredRight,rightMax));
  const listMax = Math.max(220,Math.min(360,viewport/scale-56-(tab && (tab==="agent" || !sheet) ? rightSize : 0)-420));
  const listSize = Math.min(sizes.list,listMax);
  const paneStyle = {"--rs-list-width":(listCollapsed ? 0 : listSize)+"px","--rs-list-expanded":listSize+"px","--rs-right-width":rightSize+"px",
    "--rs-reading-size":"16px","--rs-text-width":textWidth+"px","--rs-scale":scale,zoom:scale} as CSSProperties;
  const rightHandle = <PaneResize label={tab==="agent" ? "Geo 面板宽度" : "阅读面板宽度"}
    controls={tab==="agent" ? "rs-colleague-window" : "rs-reading-inspector"}
    value={rightSize} min={paneBounds[rightKind][0]} max={rightMax} edge="left" onChange={value=>changePane(rightKind,value)}/>;

  useEffect(() => {
    let alive = true;
    let request = 0;
    async function load() {
      const seq = ++request;
      await serial.current;
      const rev = revision.current;
      try {
        const next = await getStream();
        if (alive && seq === request && revision.current === rev) {
          setData(prev => {
            if (!prev) return next;
            const loadedByKey = new Map(
              prev.items
                .filter(i => i.sectionsLoaded !== false && i.sections.length > 0)
                .map(i => [`${i.id}::${i.versionId}`, i.sections]),
            );
            return {
              ...next,
              items: next.items.map(i => {
                if (i.sectionsLoaded !== false) return i;
                const cached = loadedByKey.get(`${i.id}::${i.versionId}`);
                return cached ? { ...i, sections: cached, sectionsLoaded: true } : i;
              }),
            };
          });
          setSelectedModel(prev => prev ?? next.defaultAgentModel);
          setTarget(prev => {
            if (!prev.id) return { id: next.items.find(i => next.state.revealedIds.includes(i.id))?.id || "" };
            if (prev.version && !next.items.some(i => i.id === prev.id && i.versionId === prev.version)) {
              const updated = next.items.find(i => i.id === prev.id);
              if (updated) return { id: updated.id, version: updated.versionId };
            }
            return prev;
          });
          setError("");
        }
      } catch { if (alive && seq === request) setError("无法载入动态，请重试。"); }
    }
    void load();
    window.addEventListener("focus", load);
    return () => { alive = false; window.removeEventListener("focus", load); };
  }, [attempt]);

  const mutate = useCallback((action: StreamAction) => {
    ++revision.current;
    setBusy(true);
    const job = serial.current.then(async () => {
      const result = await act(action);
      ++revision.current;
      setData(prev => prev ? { ...prev, state: result.state } : prev);
      setError("");
      return result.state;
    });
    const tail = job.then(() => {}, () => { setError("更改未保存，请重试。"); });
    serial.current = tail;
    void tail.then(() => { if (serial.current === tail) setBusy(false); });
    return job;
  }, []);
  const onAction = useCallback(async (action: StreamAction) => { await mutate(action); }, [mutate]);
  const send = (action: StreamAction) => { void mutate(action).catch(() => {}); };

  const ensureItemLoaded = useCallback(async (itemId: string, versionId?: string) => {
    const key = `${itemId}::${versionId ?? ""}`;
    if (loadingItems.current.has(key)) return;
    loadingItems.current.add(key);
    setLoadingBodyId(itemId);
    try {
      const full = await getStreamItem(itemId, versionId);
      setData(prev => prev ? {
        ...prev,
        items: prev.items.map(existing =>
          existing.id === full.id && existing.versionId === full.versionId
            ? { ...existing, sections: full.sections, citations: full.citations, sectionsLoaded: true }
            : existing,
        ),
      } : prev);
    } catch {
      setError("无法载入该版本正文，请重试。");
    } finally {
      loadingItems.current.delete(key);
      setLoadingBodyId(current => current === itemId ? null : current);
    }
  }, []);

  const item = data?.items.find(i => i.id === target.id && (!target.version || i.versionId === target.version));
  useEffect(() => {
    if (item && item.sectionsLoaded === false) {
      void ensureItemLoaded(item.id, item.versionId);
    }
  }, [item, ensureItemLoaded]);
  const active = item && {itemId:item.id,versionId:item.versionId,title:item.title};
  const activeKey = active ? versionKey(active) : "";
  useLayoutEffect(() => {setSourceStage(0);},[activeKey]);
  const listOnly = narrow && view === "list";
  const queryScope = listOnly ? "library" : activeKey;
  const snapshot = snapshotUrl(item);
  const publishedLayout = !!snapshot && layout && !target.section;
  function selectLayout(on:boolean) {
    const u = new URL(location.href);
    if (on) {
      u.searchParams.set("layout","publisher");
      if (target.section) { u.hash = ""; setTarget(t => ({...t,section:undefined,quote:undefined})); }
    } else u.searchParams.delete("layout");
    window.history.replaceState(null,"",u);
    setLayout(on);
  }
  const activeReply = replies[activeKey];
  const visibleItemId = (!narrow || view === "reader") ? item?.id : undefined;
  const visibleVersionId = visibleItemId ? item?.versionId : undefined;
  useEffect(() => {
    if (!visibleItemId || !visibleVersionId) return;
    setOpenVersions(refs => retainVersion(refs,{itemId:visibleItemId,versionId:visibleVersionId}));
  }, [visibleItemId, visibleVersionId]);
  const pins = new Set(pinnedVersions.map(versionKey));
  const pages = [...pinnedVersions, ...openVersions.filter(ref => !pins.has(versionKey(ref)))].flatMap(ref => {
    const doc = data?.items.find(i => i.id === ref.itemId && i.versionId === ref.versionId);
    return doc ? [{...ref, title: doc.title, icon:<Avatar item={doc}/>, pinned:pins.has(versionKey(ref))}] : [];
  });
  function togglePin({itemId, versionId}: ReadingStreamPageRef) {
    const ref = {itemId,versionId};
    const next = pins.has(versionKey(ref)) ? pinnedVersions.filter(pin => versionKey(pin) !== versionKey(ref)) : [...pinnedVersions,ref];
    setOpenVersions(refs => retainVersion(refs,ref));
    setPinnedVersions(next);
    localStorage.setItem(pinsKey,JSON.stringify(next));
  }
  const otherOpen = pages.filter(ref => versionKey(ref) !== activeKey);
  const navigate = (id: string, section?: string, version?: string, quote?: string, recalled = false) => {
    const dest = data?.items.find(i => i.id === id && (!version || i.versionId === version));
    if (!dest || (section && dest.sectionsLoaded !== false && !dest.sections.some(s => s.id === section))) {
      setError("未找到对应版本或段落。"); return false;
    }
    if (dest.sectionsLoaded === false) void ensureItemLoaded(dest.id, dest.versionId);
    setLibraryOpen(false);
    if (reader.current && activeKey && !listOnly && !publishedLayout) positions.current.set(activeKey,reader.current.scrollTop);
    const url = new URL(window.location.href);
    url.searchParams.set("item", id);
    url.searchParams.set("version", dest.versionId);
    url.searchParams.delete("layout");
    setLayout(false);
    url.hash = section ? encodeURIComponent(section) : "";
    if (url.href !== window.location.href) window.history.pushState(null, "", url);
    setOpenVersions(refs => retainVersion(refs,{itemId:id,versionId:dest.versionId}));
    setTarget({ id, section, version: dest.versionId, quote, recalled }); setView("reader"); setError("");
    if ((tab === "agent" ? narrow : sheet) && !recalled) setTab(null);
    return true;
  };

  function togglePanel(next: Tab) {
    setLibraryOpen(false);
    if (next === tab) {closePanel(); return;}
    focusReturn.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setTab(next);
  }
  const closePanel = useCallback(() => {
    setTab(null);
    cancelAnimationFrame(focusRestoreFrame.current);
    focusRestoreFrame.current = requestAnimationFrame(() => {
      const previous = focusReturn.current;
      // An exact-version lookup can unmount the link that originally opened Geo.
      const target = previous?.isConnected && previous.getClientRects().length ? previous
        : [...document.querySelectorAll<HTMLElement>('[data-testid="stream-agent"]')].find(el => el.getClientRects().length);
      target?.focus({preventScroll:true});
    });
  }, []);
  useLayoutEffect(() => {
    // Reopening a panel revokes the previous close's deferred focus restoration.
    if (tab) cancelAnimationFrame(focusRestoreFrame.current);
  }, [tab]);
  useEffect(() => () => cancelAnimationFrame(focusRestoreFrame.current), []);
  useEffect(() => {
    if (!settingsOpen) return;
    let frame = 0;
    // A click inside the sandboxed publisher page doesn't bubble to the workspace.
    function inspectFocus() {
      frame = requestAnimationFrame(() => {
        if (!document.activeElement?.matches(".rs-publisher-frame")) return;
        setSettingsOpen(false);
      });
    }
    window.addEventListener("blur",inspectFocus);
    return () => { window.removeEventListener("blur",inspectFocus); cancelAnimationFrame(frame); };
  }, [settingsOpen]);
  useLayoutEffect(() => {
    function keys(e: KeyboardEvent) {
      if (settingsOpen || libraryOpen || e.defaultPrevented || e.isComposing) return;
      if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k" && item) {
        e.preventDefault();
        if (tab === "agent") recallInput.current?.focus();
        else {
          focusReturn.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
          setTab("agent");
        }
      } else if (e.key === "Escape" && tab) { e.preventDefault(); closePanel(); }
    }
    window.addEventListener("keydown",keys);
    return () => window.removeEventListener("keydown",keys);
  }, [tab,item,closePanel,settingsOpen,libraryOpen]);

  useEffect(() => {
    const back = () => {
      const loc = fromUrl();
      setLayout(new URL(location.href).searchParams.get("layout") === "publisher");
      setTarget(loc.id ? loc : { id: data?.items.find(i => data.state.revealedIds.includes(i.id))?.id || "" });
      setView(loc.id ? "reader" : "list"); setTab(null);
    };
    window.addEventListener("popstate", back);
    window.addEventListener("hashchange", back);
    return () => { window.removeEventListener("popstate", back); window.removeEventListener("hashchange", back); };
  }, [data]);

  useLayoutEffect(() => {
    if (!item || !reader.current || (narrow && view === "list")) return;
    if (!narrow) selectedRow.current?.scrollIntoView?.({ block: "nearest" });
    const section = target.section ? document.getElementById(target.section) : null;
    if (section && reader.current.contains(section)) {
      (section.querySelector("mark[data-testid='reader-handoff-quote']") || section).scrollIntoView?.({ block: "start" });
    }
    else reader.current.scrollTop = positions.current.get(activeKey) ?? 0;
  }, [target, item?.versionId, narrow, view]);

  const lastRead = useRef("");
  useEffect(() => {
    if (!item || !data || target.recalled || (narrow && view === "list")) return;
    const key = item.id + "/" + item.versionId;
    if (data.state.readIds.includes(item.id) || lastRead.current === key) return;
    lastRead.current = key;
    void mutate({ type: "read", itemId: item.id, versionId: item.versionId, value: true })
      .catch(() => { lastRead.current = ""; });
  }, [item, data, narrow, view, mutate, target.recalled]);

  const isWorkspace = data?.workspace?.mode === "workspace";
  const listTerms = listQuery.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const revealed = data?.items.filter(i => data.state.revealedIds.includes(i.id)) ?? [];
  const pending = data?.items.filter(i => !data.state.revealedIds.includes(i.id)) ?? [];
  const list = (filter === "saved" ? data?.items.filter(i => data.state.savedIds.includes(i.id)) ?? [] : revealed)
    .filter(i => (filter !== "unread" || !data!.state.readIds.includes(i.id)) && (kindFilter === "all" || i.kind === kindFilter))
    .filter(i => !isWorkspace || showPrivate || i.privacyScope !== "private")
    .filter(i => !listTerms.length || listTerms.every(t => `${i.title} ${i.publisher} ${i.author ?? ""}`.toLocaleLowerCase().includes(t)))
    .sort((a,b) => {
      const at = publishedTime(a), bt = publishedTime(b);
      return at === bt ? 0 : bt > at ? 1 : -1;
    });
  function openList(next: StreamScope, kind:StreamKind = "all") {
    setLibraryOpen(false); setSourcesOpen(false); setFeedCollapsed(false);
    setFilter(next); setKindFilter(kind); setView("list"); setTab(null);
    if (narrow && view==="reader") requestAnimationFrame(() => {
      const el = selectedRow.current ?? document.querySelector<HTMLElement>(".rs-arrival-list");
      el?.focus({preventScroll:true});
    });
  }
  const isArticleSaved = (id: string) => data?.state.savedIds.includes(id) ?? false;
  const saved = !!item && isArticleSaved(item.id);
  const toggleArticleSaved = (article: StreamItem) =>
    send({type:"save",itemId:article.id,versionId:article.versionId,value:!isArticleSaved(article.id)});
  const openingTitle = item?.sections[0]?.heading.trim() === item?.title.trim() ? item?.sections[0] : undefined;
  function sectionBookmark(section: StreamItem["sections"][number]) {
    if (!item || !data) return null;
    const marked = data.state.bookmarks.some(b => b.itemId === item.id && b.versionId === item.versionId && b.sectionId === section.id);
    return <Tool label={`${marked ? "移除" : "添加"}书签：${section.heading}`} pressed={marked} disabled={busy}
      onClick={() => send({type:"bookmark",itemId:item.id,versionId:item.versionId,sectionId:section.id,value:!marked})}><Star/></Tool>;
  }
  const url = publicSourceUrl(item?.url ?? undefined, null);
  const saveArticle = (testid: string) => <Tool label={saved ? "取消收藏" : "收藏文章"} pressed={saved} testid={testid} disabled={!item || busy}
    onClick={() => item && toggleArticleSaved(item)}><Bookmark/></Tool>;
  const layoutToggle = snapshot && <Tool label={publishedLayout ? "专注阅读" : "官网排版"} pressed={publishedLayout} testid="stream-layout-toggle"
    onClick={() => selectLayout(!publishedLayout)}>{publishedLayout ? <BookOpen/> : <PanelsTopLeft/>}</Tool>;
  const sourceDock = item && <div className="rs-source-summary">
    <div><Avatar item={item}/><strong>{item.publisher}</strong>
      {item.publishedAt && <time dateTime={item.publishedAt}>{publicationDay(item.publishedAt)}</time>}</div>
    <div className="rs-source-static-row">{url && <a href={url} title={url} target="_blank" rel="noreferrer"><ArrowUpRight size={13}/><span>{url}</span></a>}
      <div className="rs-source-static-tools">{saveArticle("stream-source-save")}{layoutToggle}</div></div>
  </div>;
  const mobileReader = narrow && view === "reader";
  const home = <Tool label="全部文章" testid="nav-stream" pressed={!libraryOpen && !sourcesOpen && filter === "all" && kindFilter==="all" && tab!=="agent"} onClick={() => {openList("all");}}><House /></Tool>;
  const dockColleague = <Tool label="Geo · 研究同事" pressed={tab==="agent"} testid="stream-agent" disabled={!item}
    shortcut="Meta+k Control+k" onClick={()=>togglePanel("agent")}><ColleagueMark/></Tool>;
  const libraryButton = <Tool label="Library" testid="nav-library" pressed={libraryOpen && libraryViewMode !== "brief"} onClick={()=>{
    if (libraryOpen && libraryViewMode !== "brief") {
      setLibraryOpen(false);
    } else {
      setSourcesOpen(false);
      setLibraryProfileId(undefined);
      setLibraryViewMode("directory");
      setLibraryGraphCenterId(undefined);
      setLibraryOpen(true);
      setTab(null);
    }
  }}><Library/></Tool>;
  const observatoryButton = <Tool label="Observatory 观察简报" testid="nav-observatory" pressed={libraryOpen && libraryViewMode === "brief"} onClick={()=>{
    if (libraryOpen && libraryViewMode === "brief") {
      setLibraryOpen(false);
    } else {
      setSourcesOpen(false);
      setLibraryProfileId(undefined);
      setLibraryGraphCenterId(undefined);
      setLibraryViewMode("brief");
      setLibraryOpen(true);
      setTab(null);
    }
  }}><Compass/></Tool>;
  const sourcesButton = <Tool label="信源与剪藏" testid="nav-sources" pressed={sourcesOpen} onClick={()=>{
    if (sourcesOpen) {
      setSourcesOpen(false);
    } else {
      setLibraryOpen(false);
      setSourcesOpen(true);
      setTab(null);
    }
  }}><Rss/></Tool>;
  const settingsButton = <button key="settings" ref={settingsTrigger} type="button" className="rs-tool" aria-label="设置" title="设置"
    aria-haspopup="dialog" aria-expanded={settingsOpen} onClick={() => setSettingsOpen(value => !value)}><Settings /></button>;
  const panel = tab && item && data ? <StreamInspector tab={tab} item={item} data={data} otherOpen={otherOpen} libraryOnly={listOnly}
    onAction={onAction} onJump={navigate} onClose={closePanel} noteDrafts={noteDrafts.current}
    onOpenEntityGraph={centerId => {
      setSourcesOpen(false);
      setLibraryProfileId(undefined);
      setLibraryGraphCenterId(centerId);
      setLibraryViewMode("graph");
      setLibraryOpen(true);
      setTab(null);
    }}
    onTabChange={setTab} onTop={() => {
      if (navigate(item.id, undefined, item.versionId)) {
        positions.current.set(activeKey,0);
        if (reader.current) reader.current.scrollTop = 0;
      }
    }}
    recall={tab === "agent" && <ReadingRecall key={queryScope} activeRef={listOnly || !item ? undefined : {itemId:item.id,versionId:item.versionId}} draft={queries[queryScope] ?? ""} input={recallInput} allowAssistedSearch={data.assistedSearchAvailable === true}
      assistedSearchProvider={data.assistedSearchProvider} cloudSelected={cloudSelected} onCloudSelected={setCloudSelected}
      agentModels={data.agentModels} selectedModel={selectedModel} onSelectedModel={setSelectedModel}
      library={data.items} onDraft={text => setQueries(prev => ({...prev,[queryScope]:text}))}
      profile={profile} onProfile={setProfile} opened={listOnly ? undefined : activeReply} onJump={navigate}
      synthesis={synthesis} onSynthesis={setSynthesis}
      conversation={conversation} onConversation={turn => setConversation(previous => [...previous.slice(-19),turn])}
      hasSynthesisLink={data.graph.edges.some(e => e.kind === "source_link" && (e.source === item.id || e.target === item.id))}
      onOpenProfile={id => {setSourcesOpen(false);setLibraryProfileId(id);setLibraryViewMode("directory");setLibraryGraphCenterId(undefined);setLibraryOpen(true);setTab(null);}}
      onClear={() => setReplies(prev => ({...prev,[queryScope]:undefined}))} choices={choices[queryScope]}
      onChoices={value => setChoices(prev => ({...prev,[queryScope]:value}))}
      onOpen={(ref,response) => {
        if (!data.items.some(i => i.id === ref.itemId && i.versionId === ref.versionId)) return false;
        if (!navigate(ref.itemId,undefined,ref.versionId,undefined,true)) return false;
        setReplies(prev => ({...prev,[versionKey(ref)]:response}));
        return true;
      }}/>}
    note={tab === "agent" && active && <RecallNote key={activeKey} active={active} open={otherOpen} onJump={navigate}/>} /> : null;
  const colleaguePanel = tab === "agent" && panel ? <ColleagueWindow onClose={closePanel}>{rightHandle}{panel}</ColleagueWindow> : null;
  return <main className="rs-app" lang="zh-CN" data-testid="reading-stream" data-theme={theme}
    style={paneStyle}
    data-list-collapsed={listCollapsed} data-list-motion={listMotion} data-library={libraryOpen || sourcesOpen}
    onTransitionEnd={event => {if (event.target === event.currentTarget && event.propertyName === "grid-template-columns") setListMotion(false);}}
    data-hand={data?.state.hand ?? "right"} data-view={view} data-agent={!!colleaguePanel} data-panel={!!panel && !sheet && tab !== "agent"}>
    <nav className="rs-rail" aria-label="阅读导航">
      {!narrow && <BrandMark/>}
      {!narrow && <div className="rs-rail-switch">{home}
        <Tool label="我的收藏" testid="nav-saved" pressed={filter === "saved" && !libraryOpen && !sourcesOpen} onClick={() => openList("saved")}><Bookmark /></Tool>
        {libraryButton}
        {observatoryButton}
        {sourcesButton}
      </div>}
      {(listOnly || (narrow && (libraryOpen || sourcesOpen))) && <div className="rs-mobile-switch">{home}{dockColleague}{libraryButton}{observatoryButton}{sourcesButton}</div>}
      <div className="rs-rail-end">
        {!mobileReader && settingsButton}
      </div>
    </nav>
    <section className="rs-list" id="rs-stream-list" aria-label="文章列表" data-testid="stream-list" inert={listCollapsed && !narrow}>
      <PaneResize label="动态列表宽度" controls="rs-stream-list" value={listSize} min={220} max={listMax}
        edge={data?.state.hand==="left" && viewport>=1200 ? "left" : "right"} onChange={value=>changePane("list",value)}/>
      <header className="rs-head rs-feed-head">{listOnly && <BrandMark/>}
        <StreamViews scope={filter} kind={kindFilter} onChange={openList} title={kindFilter === "all" ? (filter === "all" ? "动态" : scopeNames[filter]) : kindNames[kindFilter]}/>
        {!narrow && <Tool label="收起动态" onClick={()=>{setListMotion(true);setListCollapsed(true);}}><PanelLeftClose/></Tool>}</header>
      {isWorkspace && <div className="rs-list-filter" data-testid="workspace-list-filter">
        <label className="rs-list-search"><Search size={14} aria-hidden="true" />
          <input type="search" value={listQuery} onChange={e => setListQuery(e.target.value)}
            aria-label="筛选个人资料库文章" placeholder={`筛选 ${data?.workspace?.totalItems ?? list.length} 篇标题或来源…`} />
        </label>
        <div className="rs-list-filter-bar">
          <span>显示 {list.length} 篇 · 只读投影</span>
          {(data?.workspace?.privateItems ?? 0) > 0 && <button type="button" className="rs-list-filter-toggle"
            aria-pressed={showPrivate} onClick={() => setShowPrivate(v => !v)}>
            <Lock size={11} aria-hidden="true" />含仅本地 ({data?.workspace?.privateItems})
          </button>}
        </div>
      </div>}
      <ArrivalList pending={filter === "all" && kindFilter === "all" ? pending : null} busy={busy} onReveal={() => mutate({type:"reveal"})}>
        {list.map(i => {
          const day = publicationDay(i.publishedAt);
          const isSaved = isArticleSaved(i.id);
          const current = i.id === item?.id && i.versionId === item.versionId;
          return <div key={versionKey({itemId:i.id,versionId:i.versionId})} className="rs-entry" data-arrival-id={i.id} data-current={current}>
            <button className="rs-row" ref={current ? selectedRow : undefined} data-testid={`stream-item-${i.id}`} aria-current={current ? "true" : undefined} onClick={() => navigate(i.id, undefined, i.versionId)}>
              <span className="rs-row-avatar"><Avatar item={i} />
                {!data?.state.readIds.includes(i.id) && <span role="img" className="rs-unread" aria-label="未读" />}</span>
              <span className="rs-row-text"><span className="rs-row-meta"><span className="rs-publisher">{i.publisher}</span>
                {day ? <time dateTime={i.publishedAt!} title={day}>{day}</time> : <span>日期未提供</span>}</span>
                <strong>{i.title}</strong><span className="rs-kind-row"><Kind item={i} />{i.privacyScope === "private" && <span className="rs-private-badge"><Lock size={11} aria-hidden="true" />仅本地</span>}</span></span>
            </button>
            <div className="rs-row-end">
              <button className="rs-tool rs-row-bookmark" data-testid={`stream-favorite-${i.id}`} type="button"
              title={isSaved ? "取消收藏" : "收藏文章"} aria-label={`${isSaved ? "取消收藏" : "收藏"}：${i.title}`}
              aria-pressed={isSaved} disabled={busy} onClick={() => toggleArticleSaved(i)}>
                <Bookmark size={15} /></button></div></div>;
        })}
        {data && !list.length && <p className="rs-empty">{kindFilter!=="all" ? "当前视图没有这个类型的文章。" : filter==="unread" ? "没有未读文章。" : filter === "saved" ? "还没有收藏的文章。" : "暂无已展开的文章。"}</p>}
      </ArrivalList>
    </section>
    <div className="rs-workspace">
      <header className="rs-head rs-reader-head">
        {listCollapsed && !narrow && (tab !== "agent" || viewport >= 1240) && <Tool label="展开动态" onClick={()=>{setListMotion(true);setListCollapsed(false);}}><PanelLeftOpen/></Tool>}
        <button className="rs-back" onClick={() => openList(filter,kindFilter)}><ChevronLeft size={17} />列表</button>
        {pages.length ? <ReadingTabs pages={pages} active={active} onPin={togglePin}
          onSelect={doc => {if (versionKey(doc) !== activeKey) navigate(doc.itemId,undefined,doc.versionId);}}
          onClose={doc => {
            if (versionKey(doc) === activeKey) {
              const index = pages.findIndex(p => versionKey(p) === activeKey);
              const next = pages[index-1] ?? pages[index+1];
              if (!next || !navigate(next.itemId,undefined,next.versionId)) return;
            }
            setOpenVersions(refs => refs.filter(r => versionKey(r) !== versionKey(doc)));
          }}/> : <span>阅读器</span>}
        {mobileReader && settingsButton}
      </header>
      {publishedLayout && <div className="rs-source-static">{sourceDock}</div>}
      {snapshot && item && <div className="rs-publisher-host" hidden={!publishedLayout}>
        <PublisherFrame url={snapshot} title={item.title} dark={theme === "dark" || (theme === "system" && systemDark)}/>
      </div>}
      <article ref={reader} onScroll={e => {
        if (activeKey && !publishedLayout && !listOnly) positions.current.set(activeKey,e.currentTarget.scrollTop);
        const top=e.currentTarget.getBoundingClientRect().top;
        setSourceStage(sourceLink.current && sourceLink.current.getBoundingClientRect().top <= top+36.5*scale ? 3
          : sourceDate.current && sourceDate.current.getBoundingClientRect().top <= top+8.5*scale ? 2
          : sourcePublisher.current && sourcePublisher.current.getBoundingClientRect().top <= top+.5 ? 1 : 0);
      }}
        hidden={publishedLayout} id="rs-reader-page" tabIndex={-1} className="rs-reader" data-testid="stream-reader" aria-label="文章正文">
        {item && data ? <div className="rs-paper" data-source-stage={sourceStage} key={item.id + item.versionId}>
          <div ref={sourcePublisher} className="rs-byline rs-sticky-publisher"><Avatar item={item} /><strong title={item.publisher}>{item.publisher}</strong></div>
          <div className="rs-title"><h1>{item.title}</h1></div>
          {sheet && activeReply && tab !== "agent" && <ReadingReply opened={activeReply} profile={profile} onJump={navigate}/>}
          <div className="rs-metadata">{item.author && <span>{item.author}</span>}
            {item.versionLabel && <span>{item.versionLabel}</span>}
            {item.privacyScope === "private" && <span className="rs-private-badge" data-testid="reader-private-badge"><Lock size={11} aria-hidden="true" />仅本地 · 禁止外发模型</span>}</div>
          <div ref={sourceDate} className="rs-sticky-date">
            {item.publishedAt ? <time dateTime={item.publishedAt} title={item.publishedAt}>{publicationDay(item.publishedAt) || item.publishedAt}</time> : <span>日期未提供</span>}
          </div>
          <div className="rs-source-actions" data-testid="stream-source-actions">{saveArticle("stream-source-save")}{layoutToggle}</div>
          {url && <a ref={sourceLink} className="rs-origin rs-sticky-link" href={url} title={url} target="_blank" rel="noreferrer"><ArrowUpRight size={14} /><span>{url}</span></a>}
          {!item.focusedMedia && item.publisherPresentation?.heroUrl === "/api/v1/workbench/reading-stream/asset/" + encodeURIComponent(item.versionId) &&
            <img className="rs-source-cover" src={item.publisherPresentation.heroUrl} alt={item.publisherPresentation.heroAlt || ""} referrerPolicy="no-referrer"/>}
          <EditorialEditor item={item} publishedSection={target.section} renderSectionAction={sectionBookmark}><StreamHighlights item={item}>
          <div className="rs-body">{item.sectionsLoaded === false && !item.sections.length
            ? <p className="rs-empty" role="status">{loadingBodyId === item.id ? "正在按精确版本载入正文…" : "正在准备正文…"}</p>
            : item.sections.map((s, index) => {
            const opening = index === 0 && (s === openingTitle || ((item.kind === "original" || item.kind === "paper") && /^(开篇|正文)$/.test(s.heading)));
            const quote = target.section === s.id && target.version === item.versionId ? target.quote : undefined;
            const highlight = quote && s.body.includes(quote) && s.body.indexOf(quote) === s.body.lastIndexOf(quote) ? quote : undefined;
            return <section key={s.id} id={s.id} className={opening ? "rs-opening" : undefined} aria-label={s.heading} data-testid={`stream-section-${s.id}`}>
              {!opening && <header><h2>{s.heading}</h2>{sectionBookmark(s)}</header>}
              <FocusedMedia item={item} section={s} sourceUrl={url} citationQuote={highlight} />
            </section>;
          })}</div>
          </StreamHighlights></EditorialEditor>
          {item.citations.length > 0 && <section className="rs-citations" aria-label="引用来源"><h2>引用来源</h2><ol>
            {item.citations.map((c, index) => {
              const source = data.items.find(i => i.id === c.itemId && i.versionId === c.versionId);
              const section = source?.sections.find(s => s.id === c.sectionId);
              return <li key={index}><button type="button" data-testid={`stream-citation-${index}`}
                onClick={() => navigate(c.itemId, c.sectionId, c.versionId, c.quote)}>
                <strong>{c.label}</strong><ArrowUpRight size={15} />
                <span>{source?.title ?? "来源版本未载入"}{section && ` · ${section.heading}`}</span>
              </button>{c.quote && <blockquote>{c.quote}</blockquote>}</li>;
            })}</ol></section>}
        </div> : <p className="rs-empty">{!data ? error ? "动态未载入。" : "正在载入…" : target.id ? "未找到对应的文章版本。" : "请选择一篇文章。"}</p>}
      </article>
      <footer className="rs-bottom" aria-label="阅读工具" data-testid="stream-actions">
        <div className="rs-tools">{saveArticle("stream-save")}
          {dockColleague}
          <Tool label="目录、书签与关系图" pressed={tab==="outline" || tab==="graph"} testid="stream-outline" disabled={!item}
            onClick={() => tab==="graph" ? closePanel() : togglePanel("outline")}><ListTree/></Tool>
        </div>
      </footer>
    </div>
    {libraryOpen && data && <div className="rs-library-host"><StreamLibrary
      key={`${libraryProfileId ?? ""}:${libraryViewMode}:${libraryGraphCenterId ?? ""}`}
      data={data}
      initialProfileId={libraryProfileId}
      initialViewMode={libraryViewMode}
      initialGraphCenterId={libraryGraphCenterId}
      onOpen={navigate}
      onClose={()=>{
        setLibraryOpen(false);
        setLibraryProfileId(undefined);
        setLibraryViewMode("directory");
        setLibraryGraphCenterId(undefined);
        requestAnimationFrame(()=>document.querySelector<HTMLElement>('[data-testid="nav-library"]')?.focus({preventScroll:true}));
      }}/></div>}
    {sourcesOpen && <div className="rs-library-host"><StreamSourcesView
      onOpenEntity={entityId => {
        setSourcesOpen(false);
        setLibraryProfileId(entityId);
        setLibraryViewMode("directory");
        setLibraryGraphCenterId(undefined);
        setLibraryOpen(true);
      }}
      onDraftPublicUrl={() => {
        setSourcesOpen(false);
        setLibraryProfileId(undefined);
        setLibraryViewMode("directory");
        setLibraryOpen(true);
      }}
      onClose={() => {
        setSourcesOpen(false);
        requestAnimationFrame(()=>document.querySelector<HTMLElement>('[data-testid="nav-sources"]')?.focus({preventScroll:true}));
      }}
    /></div>}
    {error && <div className="rs-alert" role="alert">{error}{!data && <button onClick={() => { setError(""); setAttempt(n => n+1); }}>重试</button>}
      <Tool label="关闭提示" onClick={() => setError("")}><X /></Tool></div>}
    {colleaguePanel}
    {panel && tab !== "agent" && (sheet ? <Sheet onClose={closePanel}>{rightHandle}{panel}</Sheet> :
      <aside className="rs-inspector" id="rs-reading-inspector" aria-label="阅读面板" data-testid="stream-inspector">{rightHandle}{panel}</aside>)}
    {settingsOpen && <StreamSettings opener={settingsTrigger} theme={theme} hand={data?.state.hand} disabled={!data}
      fontSize={fontSize} onFontSize={changeScale}
      kernelScores={data?.kernelScores}
      workspace={data?.workspace}
      onStreamRefreshed={() => setAttempt(n => n + 1)}
      onTheme={value => {setTheme(value); localStorage.setItem(themeKey,value);}}
      onHand={value => send({type:"hand",value})} onClose={() => setSettingsOpen(false)} />}
  </main>;
}
