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
    <aside
      className="context-panel context-rail"
      aria-label="Sources and targets"
    >
      <div className="panel-heading">
        <h2>{target ? "Target profile" : "CONTEXT"}</h2>
        <button
          className="icon-button"
          title="Close context"
          aria-label="Close context"
          onClick={onClose}
        >
          <X size={16} />
        </button>
      </div>
      {target ? (
        <>
          <button className="text-button" onClick={() => onTargetChange(null)}>
            Back to source
          </button>
          <h3>{target.name}</h3>
          <p className="muted">{target.kind}</p>
          {identity?.canonical_url && (
            <a href={identity.canonical_url} target="_blank" rel="noreferrer">
              Identity page <ExternalLink size={12} />
            </a>
          )}
          {topics?.length ? (
            <p>{topics.join(" · ")}</p>
          ) : (
            <p className="muted">No research directions are provided.</p>
          )}
          {channels
            ?.filter((c) => c.url?.startsWith("https://"))
            .map((c, i) => (
              <a key={i} href={c.url} target="_blank" rel="noreferrer">
                {c.platform || "Public channel"} <ExternalLink size={12} />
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
              <p className="muted">No person or lab linked</p>
            )}
          </section>
          <section className="context-section">
            <span className="eyebrow">SOURCE</span>
            <h3>{entry.sourceLabel}</h3>
            {entry.sourceUrl && (
              <a href={entry.sourceUrl} target="_blank" rel="noreferrer">
                Open original source <ExternalLink size={12} />
              </a>
            )}
            <dl>
              <dt>Captured</dt>
              <dd>{dateLabel(entry.capturedAt)}</dd>
              <dt>Source body</dt>
              <dd>
                {entry.bodyStatus === "available"
                  ? "Local body available"
                  : "Body missing"}
              </dd>
            </dl>
          </section>
          <section className="context-section">
            <h3 className="eyebrow">ANALYSIS</h3>
            <p>
              {entry.analysis
                ? "Analysis linked to this source version"
                : "Not analyzed"}
            </p>
          </section>
          <details className="source-details">
            <summary>Source record</summary>
            <dl>
              <dt>Content fingerprint</dt>
              <dd className="hash">{entry.contentHash || "Unavailable"}</dd>
            </dl>
          </details>
        </>
      )}
      {error && <p className="status-note">Details unavailable: {error}</p>}
    </aside>
  );
}
