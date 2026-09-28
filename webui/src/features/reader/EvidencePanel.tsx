import { useEffect, useState } from "react";
import { ArrowLeft, ExternalLink, X } from "lucide-react";
import {
  dateLabel,
  type EvidenceReport,
  type ReaderEntry,
  type WorkbenchClient,
} from "../../api/workbench";

export function EvidencePanel({
  entry,
  client,
  onBack,
  onClose,
}: {
  entry: ReaderEntry;
  client: WorkbenchClient;
  onBack: () => void;
  onClose: () => void;
}) {
  const [report, setReport] = useState<EvidenceReport | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    setReport(null);
    setError("");
    client
      .evidence(entry.id)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((reason) => {
        if (!cancelled) setError(String(reason));
      });
    return () => {
      cancelled = true;
    };
  }, [client, entry.id, entry.versionId]);
  return (
    <aside
      className="context-panel context-rail evidence-panel"
      aria-label="Evidence Inspector"
    >
      <div className="panel-heading">
        <h2>Evidence Inspector</h2>
        <button
          className="icon-button"
          aria-label="Close evidence"
          title="Close evidence"
          onClick={onClose}
        >
          <X size={16} />
        </button>
      </div>
      <button className="text-button back-to-context" onClick={onBack}>
        <ArrowLeft size={14} /> Back to context
      </button>
      {error && <p className="status-note">Evidence unavailable: {error}</p>}
      {!error && !report && (
        <p className="status-note">Loading evidence records…</p>
      )}
      {report && (
        <>
          <section className="context-section">
            <h3 className="eyebrow">Original source</h3>
            <p>{report.sourceLabel}</p>
            {report.sourceUrl && (
              <a href={report.sourceUrl} target="_blank" rel="noreferrer">
                Open original source <ExternalLink size={12} />
              </a>
            )}
            <dl>
              <dt>Captured</dt>
              <dd>{dateLabel(report.capturedAt)}</dd>
              <dt>Source body</dt>
              <dd>
                {report.bodyStatus === "available"
                  ? "Local body available"
                  : "Body missing"}
              </dd>
            </dl>
          </section>
          {report.claims.length ? (
            report.claims.map((claim) => (
              <section
                className="context-section evidence-claim"
                key={claim.id}
              >
                <h3 className="eyebrow">Source-bound claims</h3>
                <p>{claim.claimText}</p>
                {claim.quoteText && <blockquote>{claim.quoteText}</blockquote>}
                <p className="muted">
                  Linked to this source version; not independently corroborated.
                </p>
              </section>
            ))
          ) : (
            <section className="context-section">
              <h3>No verifiable evidence yet</h3>
              <p className="muted">
                No claims or evidence excerpts have been checked against this
                version. The source is available for inspection, not
                independently verified.
              </p>
              {report.excerpt && (
                <details className="source-details">
                  <summary>Read source excerpt</summary>
                  <p>{report.excerpt}</p>
                </details>
              )}
            </section>
          )}
          <details className="source-details">
            <summary>Version details</summary>
            <dl>
              <dt>Source version</dt>
              <dd className="hash">{report.versionId}</dd>
              <dt>Content fingerprint</dt>
              <dd className="hash">{report.contentHash || "Unavailable"}</dd>
            </dl>
          </details>
        </>
      )}
    </aside>
  );
}
