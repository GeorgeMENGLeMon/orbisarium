import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  ClipboardPaste,
  GitCompare,
  Lock,
  RotateCw,
  Rss,
  Search,
  ThumbsDown,
  ThumbsUp,
  X,
} from "lucide-react";
import { RequestError } from "../../api/workbench";
import { publicSourceUrl } from "../reader/sourceMarkupPolicy";
import {
  getInteractionsV2,
  getSourcesV2,
  getV2Documents,
  recordInteractionV2,
  refreshSourcesV2,
  type ChannelStatusV2,
  type InteractionsSummaryV2,
  type RefreshReceiptV2,
  type RefreshableChannelKind,
  type SourceChannelV2,
  type SourcesV2Response,
  type StreamTrackV2,
  type V2DocumentItem,
  type V2FtsMatch,
} from "./collectorV2Client";
import LocalClipModal from "./LocalClipModal";
import "./StreamSourcesView.css";

const statusLabels: Record<ChannelStatusV2, string> = {
  verified: "已验证 verified",
  unverified: "未验证 unverified",
  blocked: "受限 / 限流 blocked",
};

const kindLabels: Record<string, string> = {
  all: "全部通道",
  rss: "RSS / Atom",
  arxiv: "arXiv",
  github_release: "GitHub Releases",
  openalex: "OpenAlex",
  clip_origin: "本地私有剪藏",
  scholar: "Scholar（限流参考）",
};

const trackLabels: Record<StreamTrackV2 | "all", string> = {
  all: "全部轨道",
  trusted_primary: "信任圈一手动态",
  breaking_cross_source: "突发与跨源事件",
  learning_course: "Learning Course 深度教程",
  exploration_counterexample: "探索与反例槽",
};

const REFRESHABLE_SET = new Set<string>(["rss", "atom", "arxiv", "github_release", "openalex"]);

export default function StreamSourcesView({
  onClose,
  onOpenEntity,
  onDraftPublicUrl,
}: {
  onClose: () => void;
  onOpenEntity?: (entityId: string) => void;
  onDraftPublicUrl?: (url: string) => void;
}) {
  const [sources, setSources] = useState<SourcesV2Response | null>(null);
  const [docs, setDocs] = useState<V2DocumentItem[]>([]);
  const [ftsMatches, setFtsMatches] = useState<V2FtsMatch[] | null>(null);
  const [interactions, setInteractions] = useState<InteractionsSummaryV2 | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [kindFilter, setKindFilter] = useState<string>("all");
  const [trackFilter, setTrackFilter] = useState<StreamTrackV2 | "all">("all");
  const [ftsQuery, setFtsQuery] = useState("");
  const [refreshBusyId, setRefreshBusyId] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<RefreshReceiptV2 | null>(null);
  const [actionError, setActionError] = useState("");
  const [clipOpen, setClipOpen] = useState(false);
  const [feedbackNotice, setFeedbackNotice] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const [srcRes, docsRes, intRes] = await Promise.all([
        getSourcesV2(),
        getV2Documents({ includePrivate: true, limit: 100 }),
        getInteractionsV2(),
      ]);
      setSources(srcRes);
      setDocs(docsRes.documents ?? []);
      setFtsMatches(null);
      setInteractions(intRes);
    } catch {
      setLoadError("无法加载 Collector V2 信源与文档列表。");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function runRefresh(options: { channelIds?: string[]; kinds?: RefreshableChannelKind[]; key: string }) {
    setRefreshBusyId(options.key);
    setActionError("");
    try {
      const res = await refreshSourcesV2({
        channelIds: options.channelIds,
        kinds: options.kinds,
        maxPerChannel: 5,
      });
      setReceipt(res);
      await loadAll();
    } catch (err) {
      setActionError(err instanceof RequestError ? err.message : "手动刷新失败，已存只读资料未受影响。");
    } finally {
      setRefreshBusyId(null);
    }
  }

  async function runFtsSearch(event: React.FormEvent) {
    event.preventDefault();
    const cleaned = ftsQuery.trim();
    if (!cleaned) {
      setFtsMatches(null);
      return;
    }
    setActionError("");
    try {
      const res = await getV2Documents({ q: cleaned, includePrivate: true, limit: 30 });
      setFtsMatches(res.matches ?? []);
    } catch {
      setActionError("FTS5 全文检索失败，请重试。");
    }
  }

  async function sendFeedback(doc: V2DocumentItem, action: "boost" | "mute") {
    setActionError("");
    try {
      const res = await recordInteractionV2({
        action,
        documentId: doc.documentId,
        versionId: doc.versionId,
        context: { track: doc.track, sourceKind: doc.sourceKind },
      });
      setInteractions(prev =>
        prev
          ? {
              ...prev,
              totalInteractions: res.totalInteractions,
              rerankerReady: res.rerankerReady,
            }
          : {
              totalInteractions: res.totalInteractions,
              rerankerReadyThreshold: res.rerankerReadyThreshold,
              rerankerReady: res.rerankerReady,
              byAction: { [action]: 1 },
              recent: [],
            },
      );
      setFeedbackNotice(
        `已记录「${action === "boost" ? "提升信号" : "降噪折叠"}」（累计反馈 ${res.totalInteractions}/${res.rerankerReadyThreshold}，供后续轻量 Reranker 训练）。`,
      );
    } catch {
      setActionError("记录反馈失败。");
    }
  }

  const visibleChannels: SourceChannelV2[] = (sources?.channels ?? []).filter(ch => {
    if (kindFilter === "all") return true;
    if (kindFilter === "rss") return ch.channelKind === "rss" || ch.channelKind === "atom";
    return ch.channelKind === kindFilter;
  });

  const visibleDocs = docs.filter(d => trackFilter === "all" || d.track === trackFilter);

  return (
    <section
      className="rs-v2-sources"
      aria-label="Collector V2 信源与剪藏控制台"
      data-testid="stream-sources-view"
    >
      <header className="rs-library-header">
        <h2>
          <Rss size={18} aria-hidden="true" />
          信源与本地剪藏（Collector V2）
        </h2>
        {sources && (
          <span className="rs-library-count" role="status">
            Schema {sources.schemaVersion} · {sources.counts.total} 通道（已验证 {sources.counts.verified} / 未验证{" "}
            {sources.counts.unverified} / 受限 {sources.counts.blocked}）
          </span>
        )}
        <button
          type="button"
          className="rs-library-action"
          data-testid="open-local-clip-btn"
          onClick={() => setClipOpen(v => !v)}
        >
          <ClipboardPaste size={15} aria-hidden="true" />
          + 本地私有剪藏
        </button>
        <button
          type="button"
          className="rs-library-close"
          aria-label="关闭信源控制台"
          title="关闭信源控制台"
          onClick={onClose}
        >
          <X size={20} />
        </button>
      </header>

      <div className="rs-v2-sources-body">
        {interactions && (
          <div className="rs-v2-telemetry-bar" data-testid="v2-interaction-progress">
            <span>
              Kernel 反馈账本：<strong>{interactions.totalInteractions}</strong> / {interactions.rerankerReadyThreshold} 条真实交互
              {interactions.rerankerReady ? "（已达轻量 Reranker 训练门槛）" : "（攒够 300 条前保持透明启发式打分，不硬训黑盒模型）"}
            </span>
            <span>零后台定时器 · 所有公开拉取均需人工触发</span>
          </div>
        )}

        {clipOpen && (
          <LocalClipModal
            onClose={() => setClipOpen(false)}
            onClipped={() => {
              void loadAll();
            }}
            onDraftPublicUrl={onDraftPublicUrl}
            onOpenEntity={onOpenEntity}
          />
        )}

        {loadError && (
          <div role="alert" className="rs-library-error">
            {loadError}
          </div>
        )}
        {actionError && (
          <div role="alert" className="rs-library-error">
            {actionError}
          </div>
        )}
        {feedbackNotice && (
          <div role="status" className="rs-v2-feedback-notice">
            {feedbackNotice}
          </div>
        )}

        {receipt && (
          <section className="rs-v2-receipt-card" data-testid="v2-refresh-receipt" aria-label="本次手动刷新回执">
            <div className="rs-dossier-item-head">
              <strong>
                刷新回执 · 新增 {receipt.newDocuments} 篇 · 换版 {receipt.updatedVersions.length} 篇 · 未变更{" "}
                {receipt.skippedUnchanged} 篇 · 候选提案 +{receipt.proposalsCreated}
              </strong>
              <span className="rs-library-meta">{receipt.checkedAt}</span>
            </div>
            {receipt.updatedVersions.length > 0 && (
              <ul className="rs-v2-revision-list" aria-label="V1 到 V2 换版摘要">
                {receipt.updatedVersions.map(rev => (
                  <li key={rev.versionId}>
                    <GitCompare size={14} aria-hidden="true" />
                    <strong>
                      {rev.title}（v{rev.fromVersion} → v{rev.toVersion}）
                    </strong>
                    <span>{rev.diffSummary}</span>
                  </li>
                ))}
              </ul>
            )}
            {receipt.channelResults.some(c => c.status === "rate_limited" || c.status === "blocked" || c.status === "error") && (
              <ul className="rs-v2-error-list">
                {receipt.channelResults
                  .filter(c => c.error)
                  .map(c => (
                    <li key={c.channelId}>
                      <AlertTriangle size={13} aria-hidden="true" />
                      <code>{c.channelId}</code>（{c.status}）：{c.error}
                    </li>
                  ))}
              </ul>
            )}
          </section>
        )}

        <section className="rs-v2-section" aria-label="公开与本地信源矩阵">
          <div className="rs-v2-toolbar">
            <div className="rs-v2-pills" role="group" aria-label="按通道类型筛选">
              {Object.entries(kindLabels).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  className="rs-v2-pill"
                  aria-pressed={kindFilter === key}
                  onClick={() => setKindFilter(key)}
                >
                  {label}
                </button>
              ))}
            </div>
            <button
              type="button"
              className="rs-library-action"
              disabled={refreshBusyId !== null}
              data-testid="refresh-filtered-sources-btn"
              onClick={() => {
                const refreshIds = visibleChannels
                  .filter(c => REFRESHABLE_SET.has(c.channelKind))
                  .map(c => c.id);
                if (refreshIds.length) {
                  void runRefresh({ channelIds: refreshIds, key: "__filtered__" });
                }
              }}
            >
              <RotateCw size={14} aria-hidden="true" />
              {refreshBusyId === "__filtered__" ? "正在刷新…" : "手动刷新当前筛选通道"}
            </button>
          </div>

          {loading ? (
            <p className="rs-library-empty" role="status">
              正在加载 V2 信源矩阵…
            </p>
          ) : (
            <ul className="rs-v2-channel-grid" aria-label="Collector V2 通道列表">
              {visibleChannels.map(ch => {
                const canFetch = REFRESHABLE_SET.has(ch.channelKind);
                return (
                  <li key={ch.id} className="rs-v2-channel-card" data-testid={`v2-channel-${ch.id}`}>
                    <div className="rs-dossier-item-head">
                      <strong>{ch.entityName}</strong>
                      <span className="rs-status-chip" data-tone={ch.channelStatus}>
                        {statusLabels[ch.channelStatus]}
                      </span>
                    </div>
                    <p className="rs-library-meta">{ch.url}</p>
                    <div className="rs-channel-axes">
                      <span className="rs-status-chip">{ch.channelKind}</span>
                      <span className="rs-status-chip">{ch.captureMode}</span>
                      <span className="rs-status-chip">{ch.verificationStatus}</span>
                      <span className="rs-library-count">{ch.documentCount} 篇入库</span>
                    </div>
                    {ch.note && <p className="rs-dossier-note">{ch.note}</p>}
                    {ch.lastError && (
                      <p className="rs-v2-channel-error">
                        <AlertTriangle size={13} aria-hidden="true" />
                        {ch.lastError}
                      </p>
                    )}
                    <div className="rs-library-actions">
                      {canFetch && (
                        <button
                          type="button"
                          className="rs-library-action"
                          disabled={refreshBusyId !== null}
                          onClick={() => void runRefresh({ channelIds: [ch.id], key: ch.id })}
                        >
                          <RotateCw size={13} aria-hidden="true" />
                          {refreshBusyId === ch.id ? "检查中…" : "手动检查"}
                        </button>
                      )}
                      {ch.channelKind === "clip_origin" && (
                        <button
                          type="button"
                          className="rs-library-action"
                          onClick={() => setClipOpen(true)}
                        >
                          <ClipboardPaste size={13} aria-hidden="true" />
                          粘贴新剪藏
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section className="rs-v2-section" aria-label="4 轨道 V2 文档流与 FTS5 检索">
          <div className="rs-v2-toolbar">
            <div className="rs-v2-pills" role="group" aria-label="按 4 轨道筛选">
              {(Object.keys(trackLabels) as (StreamTrackV2 | "all")[]).map(track => (
                <button
                  key={track}
                  type="button"
                  className="rs-v2-pill"
                  aria-pressed={trackFilter === track}
                  data-testid={`track-filter-${track}`}
                  onClick={() => setTrackFilter(track)}
                >
                  {trackLabels[track]}
                </button>
              ))}
            </div>
            <form className="rs-v2-fts-form" onSubmit={e => void runFtsSearch(e)}>
              <Search size={14} aria-hidden="true" />
              <input
                type="search"
                value={ftsQuery}
                onChange={e => {
                  setFtsQuery(e.target.value);
                  if (!e.target.value.trim()) setFtsMatches(null);
                }}
                placeholder="SQLite FTS5 本地全文检索..."
                aria-label="FTS5 全文检索"
              />
              <button type="submit" className="rs-library-action">
                检索
              </button>
            </form>
          </div>

          {ftsMatches !== null ? (
            <div data-testid="v2-fts-results">
              <p className="rs-library-meta">FTS5 命中 {ftsMatches.length} 条记录：</p>
              {ftsMatches.length ? (
                <ul className="rs-dossier-list">
                  {ftsMatches.map(hit => (
                    <li key={hit.versionId} className="rs-dossier-item">
                      <div className="rs-dossier-item-head">
                        <strong>{hit.title}</strong>
                        {hit.privacyScope === "private" && (
                          <span className="rs-status-chip" data-tone="rate_limited">
                            <Lock size={11} aria-hidden="true" /> 仅本地
                          </span>
                        )}
                      </div>
                      <p className="rs-dossier-note">{hit.snippet}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rs-library-empty">未在 V2 本地库命中匹配条目。</p>
              )}
            </div>
          ) : visibleDocs.length > 0 ? (
            <ul className="rs-v2-doc-list" aria-label="V2 入库文档列表">
              {visibleDocs.map(doc => (
                <li key={doc.versionId} className="rs-v2-doc-card" data-testid={`v2-doc-${doc.documentId}`}>
                  <div className="rs-dossier-item-head">
                    <strong>{doc.title}</strong>
                    <div className="rs-channel-axes">
                      <span className="rs-status-chip">{trackLabels[doc.track]}</span>
                      <span className="rs-status-chip">{doc.sourceKind}</span>
                      {doc.versionNum > 1 && (
                        <span className="rs-status-chip" data-tone="rss_verified" data-testid="v2-revised-badge">
                          <GitCompare size={11} aria-hidden="true" /> v{doc.versionNum} 已换版
                        </span>
                      )}
                      {doc.privacyScope === "private" && (
                        <span className="rs-status-chip" data-tone="rate_limited">
                          <Lock size={11} aria-hidden="true" /> 仅本地 private
                        </span>
                      )}
                    </div>
                  </div>
                  {doc.diffSummary && (
                    <p className="rs-v2-diff-banner">
                      <GitCompare size={13} aria-hidden="true" />
                      换版差异：{doc.diffSummary}
                    </p>
                  )}
                  <p className="rs-dossier-note">{doc.body.slice(0, 220)}</p>
                  <div className="rs-v2-doc-footer">
                    <div className="rs-library-meta">
                      {doc.author && <span>{doc.author}</span>}
                      {publicSourceUrl(doc.canonicalUrl, null) && (
                        <a
                          className="rs-library-link"
                          href={publicSourceUrl(doc.canonicalUrl, null)!}
                          target="_blank"
                          rel="noreferrer"
                        >
                          原始链接 <ArrowUpRight size={12} aria-hidden="true" />
                        </a>
                      )}
                    </div>
                    <div className="rs-v2-feedback-actions">
                      <button
                        type="button"
                        className="rs-library-action"
                        aria-label={`提升信号：${doc.title}`}
                        onClick={() => void sendFeedback(doc, "boost")}
                      >
                        <ThumbsUp size={13} aria-hidden="true" />
                        提升
                      </button>
                      <button
                        type="button"
                        className="rs-library-action"
                        aria-label={`降噪折叠：${doc.title}`}
                        onClick={() => void sendFeedback(doc, "mute")}
                      >
                        <ThumbsDown size={13} aria-hidden="true" />
                        降噪
                      </button>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="rs-library-empty">
              当前轨道暂无 V2 入库文档。点击上方「手动刷新」或「+ 本地私有剪藏」开始积累。
            </p>
          )}
        </section>
      </div>
    </section>
  );
}
