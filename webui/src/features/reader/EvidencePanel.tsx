import { useEffect, useState } from "react";
import { ArrowLeft, ExternalLink, X } from "lucide-react";
import {
  dateLabel,
  type EvidenceReport,
  type ReaderEntry,
  type WorkbenchClient,
} from "../../api/workbench";

export function EvidencePanel({ entry, client, onBack, onClose }: {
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
    client.evidence(entry.id).then((result) => {
      if (!cancelled) setReport(result);
    }).catch((reason) => {
      if (!cancelled) setError(String(reason));
    });
    return () => { cancelled = true; };
  }, [client, entry.id, entry.versionId]);
  return (
    <aside className="context-panel context-rail evidence-panel" aria-label="证据检查">
      <div className="panel-heading">
        <h2>证据检查</h2>
        <button className="icon-button" aria-label="关闭证据检查" title="关闭证据检查" onClick={onClose}><X size={16} /></button>
      </div>
      <button className="text-button back-to-context" onClick={onBack}><ArrowLeft size={14} /> 返回上下文</button>
      {error && <p className="status-note">证据暂不可用：{error}</p>}
      {!error && !report && <p className="status-note">正在核对证据记录…</p>}
      {report && (
        <>
          <section className="context-section">
            <h3 className="eyebrow">原始出处</h3>
            <p>{report.sourceLabel}</p>
            {report.sourceUrl && <a href={report.sourceUrl} target="_blank" rel="noreferrer">打开原始来源 <ExternalLink size={12} /></a>}
            <dl><dt>获取日期</dt><dd>{dateLabel(report.capturedAt)}</dd><dt>原文状态</dt><dd>{report.bodyStatus === "available" ? "本地原文可读" : "原文缺失"}</dd></dl>
          </section>
          {report.claims.length ? report.claims.map((claim) => (
            <section className="context-section evidence-claim" key={claim.id}>
              <h3 className="eyebrow">来源绑定的论断</h3>
              <p>{claim.claimText}</p>
              {claim.quoteText && <blockquote>{claim.quoteText}</blockquote>}
              <p className="muted">仅表示与本版原文关联，非独立复核。</p>
            </section>
          )) : (
            <section className="context-section">
              <h3>尚无可核验证据</h3>
              <p className="muted">当前资料没有与本版原文核对过的论断和证据片段。原文可供自行检查，不能据此标为已核验。</p>
              {report.excerpt && <details className="source-details"><summary>查看原文开头</summary><p>{report.excerpt}</p></details>}
            </section>
          )}
          <details className="source-details"><summary>版本信息</summary><dl><dt>原文版本</dt><dd className="hash">{report.versionId}</dd><dt>内容指纹</dt><dd className="hash">{report.contentHash || "不可用"}</dd></dl></details>
        </>
      )}
    </aside>
  );
}
