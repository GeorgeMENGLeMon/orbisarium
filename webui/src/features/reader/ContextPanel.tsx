import { useEffect, useState } from "react";
import { ExternalLink, X } from "lucide-react";
import {
  dateLabel,
  type Entity,
  type ReaderEntry,
  type WorkbenchClient,
} from "../../api/workbench";

export function ContextPanel({
  entry,
  client,
  target,
  onTargetChange,
  onClose,
}: {
  entry: ReaderEntry;
  client: WorkbenchClient;
  target: Entity | null;
  onTargetChange: (entity: Entity | null) => void;
  onClose: () => void;
}) {
  const [detail, setDetail] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    setDetail(null);
    setError("");
    const path = target
      ? `profiles/${target.kind === "person" ? "people" : "organizations"}/${encodeURIComponent(target.id)}`
      : `sources/documents/${encodeURIComponent(entry.documentId)}`;
    client
      .detail(path)
      .then((result) => {
        if (!cancelled)
          setDetail((result.data ?? result) as Record<string, unknown>);
      })
      .catch((e) => {
        if (!cancelled) setError(String(e.message));
      });
    return () => {
      cancelled = true;
    };
  }, [target, entry.documentId, client]);
  const identity = detail?.identity as { canonical_url?: string } | undefined;
  const topics = detail?.research_topics as string[] | undefined;
  const channels = detail?.channels as
    | { url?: string; platform?: string }[]
    | undefined;
  return (
    <aside className="context-panel context-rail" aria-label="来源与目标">
      <div className="panel-heading">
        <h2>{target ? "目标档案" : "CONTEXT"}</h2>
        <button
          className="icon-button"
          title="关闭上下文"
          aria-label="关闭上下文"
          onClick={onClose}
        >
          <X size={16} />
        </button>
      </div>
      {target ? (
        <>
          <button className="text-button" onClick={() => onTargetChange(null)}>
            返回来源
          </button>
          <h3>{target.name}</h3>
          <p className="muted">{target.kind}</p>
          {identity?.canonical_url && (
            <a href={identity.canonical_url} target="_blank" rel="noreferrer">
              身份入口 <ExternalLink size={12} />
            </a>
          )}
          {topics?.length ? (
            <p>{topics.join(" · ")}</p>
          ) : (
            <p className="muted">当前资料未提供研究方向。</p>
          )}
          {channels
            ?.filter((c) => c.url?.startsWith("https://"))
            .map((c, i) => (
              <a key={i} href={c.url} target="_blank" rel="noreferrer">
                {c.platform || "公开渠道"} <ExternalLink size={12} />
              </a>
            ))}
        </>
      ) : (
        <>
          <section className="context-section">
            <h3 className="eyebrow">TARGET</h3>
            {entry.entities.length ? (
              entry.entities.map((entity) => (
                <button
                  className="entity-button"
                  key={entity.id}
                  onClick={() => onTargetChange(entity)}
                >
                  <span className="avatar">{entity.name.slice(0, 1)}</span>
                  <span>
                    {entity.name}
                    <small>
                      {entity.kind === "person"
                        ? "Researcher"
                        : entity.kind === "organization"
                          ? "Lab / Organization"
                          : entity.kind}
                    </small>
                  </span>
                </button>
              ))
            ) : (
              <p className="muted">尚未绑定人物或 Lab</p>
            )}
          </section>
          <section className="context-section">
            <span className="eyebrow">SOURCE</span>
            <h3>{entry.sourceLabel}</h3>
            {entry.sourceUrl && (
              <a href={entry.sourceUrl} target="_blank" rel="noreferrer">
                打开原始来源 <ExternalLink size={12} />
              </a>
            )}
            <dl>
              <dt>获取日期</dt>
              <dd>{dateLabel(entry.capturedAt)}</dd>
              <dt>正文状态</dt>
              <dd>
                {entry.bodyStatus === "available" ? "本地正文可读" : "正文缺失"}
              </dd>
            </dl>
          </section>
          <section className="context-section">
            <h3 className="eyebrow">ANALYSIS</h3>
            <p>{entry.analysis ? "已有与本版原文关联的分析" : "未分析"}</p>
          </section>
          <details className="source-details">
            <summary>来源记录</summary>
            <dl>
              <dt>内容指纹</dt>
              <dd className="hash">{entry.contentHash || "不可用"}</dd>
            </dl>
          </details>
        </>
      )}
      {error && <p className="status-note">详情暂不可用：{error}</p>}
    </aside>
  );
}
