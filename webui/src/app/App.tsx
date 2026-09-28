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
  workbenchApi,
  type Job,
  type ReaderEntry,
  type Source,
  type StatePatch,
  type Timeline,
  type WorkbenchClient,
} from "../api/workbench";
import { TimelineItem } from "../features/timeline/TimelineItem";
import { ContextPanel } from "../features/reader/ContextPanel";
import { EvidencePanel } from "../features/reader/EvidencePanel";
import { AnnotatedSource } from "../features/reader/AnnotatedSource";
import { TargetProfile } from "../features/targets/TargetProfile";
import { FocusLens } from "../features/timeline/FocusLens";
import type { Entity } from "../api/workbench";

const empty: Timeline = {
  items: [],
  total: 0,
  selectedId: null,
  nextOffset: null,
  entities: [],
};
const statuses: Record<string, string> = {
  queued: "等待获取",
  running: "获取中",
  success: "完成",
  partial: "部分失败",
  failed: "失败",
  interrupted: "已中断",
  never: "尚未获取",
};
export function App({ client = workbenchApi }: { client?: WorkbenchClient }) {
  const [timeline, setTimeline] = useState<Timeline>(empty);
  const [selected, setSelected] = useState<string | null>(null);
  const [reader, setReader] = useState<ReaderEntry | null>(null);
  const [query, setQuery] = useState("");
  const [view, setView] = useState("all");
  const [entities, setEntities] = useState<string[]>([]);
  const [target, setTarget] = useState<Entity | null>(null);
  const [revision, setRevision] = useState(0);
  const [readerRetry, setReaderRetry] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState("");
  const [mobileReader, setMobileReader] = useState(false);
  const [panel, setPanel] = useState<"context" | "evidence" | "sources" | "jobs" | null>(
    () =>
      window.matchMedia?.("(min-width: 1151px)").matches ? "context" : null,
  );
  const [sources, setSources] = useState<Source[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [importUrl, setImportUrl] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [dialogError, setDialogError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const scroll = useRef<HTMLElement>(null);
  const current = useRef<ReaderEntry | null>(null);
  const pendingRestore = useRef<ReaderEntry | null>(null);
  const profileReturnPosition = useRef<number | null>(null);
  const scrollTimer = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );
  const initialized = useRef(false);
  const jobSnapshot = useRef("");
  const queryGeneration = useRef(0);
  const selectedVersion =
    timeline.items.find((item) => item.id === selected)?.versionId ??
    (reader?.id === selected ? reader.versionId : null);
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
      if (patch.read !== undefined || patch.saved !== undefined)
        setRevision((v) => v + 1);
      return state;
    },
    [client],
  );
  const persistPosition = useCallback(() => {
    clearTimeout(scrollTimer.current);
    const item = current.current;
    if (item && scroll.current && scroll.current.clientHeight > 0) {
      void client
        .state(item.id, {
          position: scroll.current.scrollTop,
          versionId: item.versionId,
        })
        .catch(reportError);
    }
  }, [client, reportError]);

  useEffect(() => {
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
          setTimeline(result);
          setError("");
          if (!initialized.current) {
            initialized.current = true;
            setSelected(result.selectedId || result.items[0]?.id || null);
            setMobileReader(Boolean(result.selectedId));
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
  }, [client, query, view, entities, revision, reportError]);
  useEffect(() => {
    let cancelled = false;
    if (!selected) {
      setReader(null);
      return;
    }
    setReading(true);
    current.current = null;
    pendingRestore.current = null;
    client
      .reader(selected)
      .then((item) => {
        if (cancelled) return;
        pendingRestore.current = item;
        setReader(item);
        void updateState(item.id, { selected: true, read: true }).catch(
          reportError,
        );
      })
      .catch((e) => {
        if (!cancelled) {
          setReader(null);
          current.current = null;
          reportError(e);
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
      scroll.current &&
      scroll.current.clientHeight > 0
    ) {
      // Restore only after the article exists; a pre-commit animation frame can clamp to zero.
      scroll.current.scrollTop = item.state.position;
      current.current = item;
      pendingRestore.current = null;
    }
  }, [reading, reader?.id, reader?.versionId, mobileReader]);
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
  }, [client]);
  useEffect(() => {
    if (panel === "sources")
      client
        .sources()
        .then((r) => setSources(r.items))
        .catch(reportError);
    if (panel === "jobs")
      client
        .jobs()
        .then((r) => setJobs(r.items))
        .catch(reportError);
  }, [panel, client, revision, reportError]);

  function select(id: string) {
    if (target && id !== selected) profileReturnPosition.current = null;
    setTarget(null);
    setPanel((previous) => previous === "evidence" ? "context" : previous);
    if (id !== selected) {
      persistPosition();
      current.current = null;
      setSelected(id);
    }
    setMobileReader(true);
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
    <div className={`workbench ${mobileReader ? "show-reader" : ""}`}>
      <nav className="nav-rail" aria-label="Workspace">
        <div
          className="brand-mark"
          title="GetInformation"
          aria-label="GetInformation"
        >
          GI
        </div>
        <div className="nav-divider" />
        <button
          className={`icon-button ${view === "all" ? "active" : ""}`}
          title="全部资料"
          aria-label="全部资料"
          onClick={() => {
            setView("all");
            setQuery("");
            setEntities([]);
            setMobileReader(false);
          }}
        >
          <Inbox size={20} />
        </button>
        <button
          className={`icon-button ${view === "saved" ? "active" : ""}`}
          title="收藏"
          aria-label="收藏"
          onClick={() => {
            setView("saved");
            setMobileReader(false);
          }}
        >
          <Bookmark size={20} />
        </button>
        <button
          className="icon-button"
          title="关注来源"
          aria-label="关注来源"
          onClick={() => {
            setPanel("sources");
            setMobileReader(true);
          }}
        >
          <Rss size={20} />
        </button>
        <button
          className="icon-button"
          title="获取任务"
          aria-label="获取任务"
          onClick={() => {
            setPanel("jobs");
            setMobileReader(true);
          }}
        >
          <ListChecks size={20} />
          {busy && <span className="activity-dot" />}
        </button>
        <div className="nav-bottom">
          <span className="local-indicator" title="仅本机运行" />
          <span>LOCAL</span>
        </div>
      </nav>
      <section className="timeline" aria-label="研究动态">
        <header className="timeline-header">
          <div>
            <h1>Research Stream</h1>
            <p className="muted">{isDemo ? "示例数据" : "本地研究资料库"}</p>
          </div>
          <button
            className="icon-button"
            title="添加文章链接"
            aria-label="添加文章链接"
            onClick={() => {
              setDialogError("");
              dialog.current?.showModal();
            }}
          >
            <Plus size={19} />
          </button>
        </header>
        <FocusLens
          entities={timeline.entities}
          selected={entities}
          onChange={setEntities}
        />
        <label className="search-field">
          <Search size={15} />
          <input
            aria-label="搜索资料"
            placeholder="搜索标题、作者、来源"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <div className="view-tabs" role="group" aria-label="阅读筛选">
          {[
            ["all", "全部"],
            ["unread", "未读"],
            ["saved", "收藏"],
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
          <span className="dataset-count">{timeline.total} 条</span>
        </div>
        <div className="timeline-list" aria-busy={loading}>
          {loading && !timeline.items.length && (
            <p className="empty-state">正在加载资料…</p>
          )}
          {!loading && !timeline.items.length && (
            <p className="empty-state">
              {error ? "资料暂不可用" : "没有符合条件的资料"}
            </p>
          )}
          {timeline.items.map((item) => (
            <TimelineItem
              key={item.id}
              item={item}
              selected={selected === item.id}
              onSelect={select}
              onTarget={(next, shift) => {
                if (shift) {
                  if (!entities.includes(next.id) && entities.length >= 50) {
                    setError("一次最多关注 50 个目标。请先移除一个目标。");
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
              {loadingMore ? "加载中…" : "加载更多"}
            </button>
          )}
        </div>
        <footer className="timeline-footer">
          <span>GetInformation</span>
          <button
            className="icon-button"
            title="刷新关注来源"
            aria-label="刷新关注来源"
            disabled={submitting || busy}
            onClick={() => void command(() => client.refresh())}
          >
            <RefreshCw size={15} className={busy ? "spinning" : ""} />
          </button>
        </footer>
      </section>
      <main className="reader" aria-label="Reader">
        <div className={`reader-workspace ${panel && !target ? "with-panel" : ""}`}>
          <div className="reader-main">
            {target ? <TargetProfile
              entityId={target.id}
              client={client}
              onReturn={() => setTarget(null)}
              onSelectEvent={select}
            /> : <>
            <header className="reader-toolbar">
              <div className="breadcrumb">
                <button
                  className="icon-button back-button"
                  title="返回时间线"
                  aria-label="返回时间线"
                  onClick={() => {
                    persistPosition();
                    setMobileReader(false);
                  }}
                >
                  <ArrowLeft size={18} />
                </button>
                <span>Workspace</span>
                <span>/</span>
                <strong>{reader?.entities[0]?.name || "Library"}</strong>
              </div>
              <div className="reader-actions">
                {reader && (
                  <>
                    <button
                      className={`icon-button ${reader.state.saved ? "active" : ""}`}
                      aria-label={
                        reader.state.saved ? "取消收藏文章" : "收藏文章"
                      }
                      title={reader.state.saved ? "取消收藏文章" : "收藏文章"}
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
                      aria-label={reader.state.read ? "标为未读" : "标为已读"}
                      title={reader.state.read ? "标为未读" : "标为已读"}
                      onClick={() =>
                        void updateState(reader.id, {
                          read: !reader.state.read,
                        }).catch(reportError)
                      }
                    >
                      <Check size={17} />
                    </button>
                    <button
                      className="icon-button"
                      title="查看证据"
                      aria-label="查看证据"
                      aria-pressed={panel === "evidence"}
                      onClick={() => setPanel(panel === "evidence" ? "context" : "evidence")}
                    ><FileSearch size={17} /></button>
                    <button
                      className="icon-button"
                      title="来源与目标"
                      aria-label="来源与目标"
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
                  重试
                </button>
              </div>
            )}
            <article
              className="reader-scroll"
              ref={scroll}
              onScroll={() => {
                clearTimeout(scrollTimer.current);
                scrollTimer.current = setTimeout(persistPosition, 350);
              }}
              aria-busy={reading}
            >
              {reading || (selected && reader?.id !== selected) ? (
                <p className="empty-state">正在打开原文…</p>
              ) : reader && reader.id === selected ? (
                <div className="reader-document">
                  <h1>{reader.title}</h1>
                  <div className="document-meta">
                    <span>
                      <span className="meta-label">作者 / 来源</span>{" "}
                      {reader.author || reader.sourceLabel}
                    </span>
                    <span>
                      <span className="meta-label">
                        {reader.publishedAt ? "发布于" : "获取于"}
                      </span>{" "}
                      {dateLabel(reader.publishedAt || reader.capturedAt)}
                    </span>
                    <span>
                      {reader.origin === "archive"
                        ? "历史资料"
                        : reader.dataKind === "demo"
                          ? "示例数据"
                          : "公开来源"}
                    </span>
                    <span>{reader.analysis ? "已有分析" : "未分析"}</span>
                  </div>
                  {reader.sourceUrl && (
                    <a
                      className="original-link"
                      href={reader.sourceUrl}
                      target="_blank"
                      rel="noreferrer"
                    >
                      原始来源 <ExternalLink size={13} />
                    </a>
                  )}
                  <div className="document-rule" />
                  <h2 className="section-label">原文</h2>
                  {reader.bodyStatus === "available" ? (
                    <AnnotatedSource entry={reader} client={client} onError={reportError} />
                  ) : (
                    <p className="status-note">
                      本地正文缺失或校验失败。原始来源链接仍可使用。
                    </p>
                  )}
                  <button className="reader-evidence" onClick={() => setPanel("evidence")}
                    aria-label="检查当前资料的证据记录">
                    <FileSearch size={17} /><span><strong>证据与来源</strong><small>查看原文版本、可核对的论断与缺口</small></span>
                  </button>
                  {reader.analysis && (
                    <section className="analysis-section">
                      <h2 className="section-label">已有分析</h2>
                      <Markdown>{reader.analysis.text}</Markdown>
                    </section>
                  )}
                </div>
              ) : (
                <div className="empty-state">
                  <Inbox size={28} />
                  <h2>尚未选择事件</h2>
                </div>
              )}
            </article>
            </>}
          </div>
          {panel === "context" && reader && reader.id === selected && !target && (
            <ContextPanel
              entry={reader}
              client={client}
              target={null}
              onTargetChange={(next) => { if (next) openTarget(next); }}
              onClose={() => setPanel(null)}
            />
          )}
          {panel === "evidence" && reader && reader.id === selected && !target && <EvidencePanel entry={reader} client={client}
            onBack={() => setPanel("context")} onClose={() => setPanel(null)} />}
          {(panel === "sources" || panel === "jobs") && (
            <aside
              className="context-panel"
              aria-label={panel === "sources" ? "关注来源列表" : "任务列表"}
            >
              <div className="panel-heading">
                <h2>{panel === "sources" ? "关注来源" : "获取任务"}</h2>
                <button
                  className="icon-button"
                  title="关闭面板"
                  aria-label="关闭面板"
                  onClick={() => setPanel(null)}
                >
                  <X size={16} />
                </button>
              </div>
              {panel === "sources" ? (
                <>
                  <button
                    className="command-button"
                    disabled={busy || submitting}
                    onClick={() => void command(() => client.refresh())}
                  >
                    <RefreshCw size={14} />
                    刷新三个来源
                  </button>
                  {sources.map((source) => (
                    <section className="source-row" key={source.id}>
                      <a href={source.url} target="_blank" rel="noreferrer">
                        {source.name}
                      </a>
                      <p>{statuses[source.status] || source.status}</p>
                      <small>最近成功：{dateLabel(source.last_success)}</small>
                    </section>
                  ))}
                </>
              ) : (
                <>
                  {!jobs.length && <p className="muted">尚无获取任务</p>}
                  {jobs.map((job) => (
                    <section className="job-row" key={job.id}>
                      <h3>
                        {job.kind === "import" ? "导入链接" : "刷新关注来源"}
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
                          原链接 <ExternalLink size={12} />
                        </a>
                      )}
                      {job.results.map((result, i) => (
                        <div key={i}>
                          <strong>{result.name}</strong>
                          {result.added !== undefined && (
                            <p>
                              新增 {result.added} · 更新 {result.updated} · 重复{" "}
                              {result.duplicate} · 失败 {result.failed}
                            </p>
                          )}
                          {result.outcome && (
                            <p>
                              {
                                (
                                  {
                                    added: "已加入资料库",
                                    updated: "已保存新版本",
                                    duplicate: "已有相同内容",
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
                              阅读文章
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
                          重试任务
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
      <dialog ref={dialog} className="import-dialog">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void command(() => client.importUrl(importUrl));
          }}
        >
          <div className="panel-heading">
            <h2>添加文章链接</h2>
            <button
              type="button"
              className="icon-button"
              title="关闭"
              aria-label="关闭"
              onClick={() => dialog.current?.close()}
            >
              <X size={18} />
            </button>
          </div>
          <label htmlFor="article-url">公开文章 URL</label>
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
            支持公开 HTML 文章；暂不处理登录内容、PDF 和音视频。
          </p>
          {dialogError && <p role="alert">{dialogError}</p>}
          <button className="command-button" disabled={submitting}>
            <Link2 size={16} />
            {submitting ? "提交中…" : "获取文章"}
          </button>
        </form>
      </dialog>
    </div>
  );
}
