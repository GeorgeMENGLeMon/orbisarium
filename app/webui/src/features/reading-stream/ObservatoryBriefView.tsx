import { useEffect, useState } from "react";
import { AlertCircle, ArrowUpRight, CalendarClock, FileWarning, RotateCw, ShieldAlert } from "lucide-react";
import { publicSourceUrl } from "../reader/sourceMarkupPolicy";
import {
  getObservatoryIssues,
  type ClaimEvidenceTag,
  type ObservatoryIssueBrief,
} from "./observatoryClient";

const evidenceTagLabels: Record<ClaimEvidenceTag, string> = {
  vendor_claim: "发布方自述",
  independent_user: "独立使用者记录",
  prior_counterexample: "已有研究反例",
  unverified: "待独立核验",
};

function ExternalLink({ url, label }: { url: string | null | undefined; label: string }) {
  const href = publicSourceUrl(url ?? undefined, null);
  if (!href) return <span>{label}</span>;
  return (
    <a className="rs-library-link" href={href} target="_blank" rel="noreferrer">
      <span>{label}</span>
      <ArrowUpRight size={13} aria-hidden="true" />
    </a>
  );
}

export default function ObservatoryBriefView() {
  const [issues, setIssues] = useState<ObservatoryIssueBrief[] | "loading" | "failed">("loading");
  const [selectedId, setSelectedId] = useState<string>("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    setIssues("loading");
    getObservatoryIssues().then(
      res => {
        if (!alive) return;
        setIssues(res.issues);
        if (res.issues.length && !selectedId) setSelectedId(res.issues[0].id);
      },
      () => {
        if (alive) setIssues("failed");
      },
    );
    return () => {
      alive = false;
    };
  }, [attempt]);

  if (issues === "loading") {
    return <p className="rs-library-empty rs-obs-brief-state" role="status">正在载入 Observatory 观察简报…</p>;
  }
  if (issues === "failed") {
    return (
      <div className="rs-obs-brief-state" role="alert">
        <p className="rs-library-empty">无法载入 Observatory 观察简报。</p>
        <button type="button" className="rs-library-action" onClick={() => setAttempt(n => n + 1)}>
          <RotateCw size={15} aria-hidden="true" />重试
        </button>
      </div>
    );
  }
  const issue = issues.find(item => item.id === selectedId) ?? issues[0];
  if (!issue) {
    return <p className="rs-library-empty rs-obs-brief-state">暂无观察简报。</p>;
  }

  const inv = issue.deepInvestigation;
  const exp = inv.proposedExperiment;

  return (
    <div className="rs-obs-brief" data-testid="observatory-brief-view">
      <header className="rs-obs-brief-header">
        <div className="rs-library-meta">
          <span>固定验收参考样本</span>
          <span>观察窗口：{issue.windowStart} — {issue.windowEnd} ({issue.windowTimezone})</span>
          <span>公开来源核查截至：{issue.verifiedDate}</span>
        </div>
        <h3>{issue.title} · {issue.subtitle}</h3>
        <blockquote className="rs-obs-brief-thesis">{issue.thesis}</blockquote>
        <p className="rs-dossier-note">
          来源：<code>{issue.provenance.sourcePath}</code> · {issue.provenance.note}
        </p>
      </header>

      <section className="rs-obs-brief-section" aria-labelledby="obs-brief-events">
        <div className="rs-library-section-bar">
          <h4 id="obs-brief-events">
            按事件去重的索引（E1–E{issue.events.length}）
            <span className="rs-library-count">{issue.events.length} 个独立事件 · 非转载计数器</span>
          </h4>
        </div>

        <ul className="rs-obs-event-list" aria-label="按事件去重的索引">
          {issue.events.map(ev => (
            <li key={ev.id} className="rs-obs-event-card" data-testid={`obs-event-${ev.id}`}>
              <div className="rs-obs-event-head">
                <span className="rs-obs-event-code">{ev.id}</span>
                <strong>{ev.title}</strong>
                <span className="rs-status-chip">{ev.category}</span>
                <span className="rs-library-count">独立证据 = {ev.independentEvidenceCount}</span>
                {ev.inheritsPriorVersionMetrics === false && ev.id === "E1" && (
                  <span className="rs-status-chip" data-tone="rate_limited">不继承 v1 降本数据</span>
                )}
              </div>

              <div className="rs-obs-date-strip">
                <span><CalendarClock size={13} aria-hidden="true" />事件日：{ev.eventDate}</span>
                {ev.photoCapturedDate && <span>拍摄日：{ev.photoCapturedDate}</span>}
                <span>首发公告日：{ev.publishedDate}</span>
                <span>复核日：{ev.verifiedDate}</span>
              </div>

              <p className="rs-obs-event-summary">{ev.summary}</p>
              <p className="rs-dossier-scope">本期计入边界：{ev.versionScope}</p>
              {ev.dateDivergenceNote && (
                <p className="rs-obs-date-note">
                  <AlertCircle size={13} aria-hidden="true" />
                  <span>日期与口径提示：{ev.dateDivergenceNote}</span>
                </p>
              )}

              {ev.claims.length > 0 && (
                <ul className="rs-obs-claim-list">
                  {ev.claims.map(claim => (
                    <li key={claim.id}>
                      <span className="rs-status-chip" data-tone={claim.evidenceTag}>
                        {evidenceTagLabels[claim.evidenceTag]}
                      </span>
                      <span>{claim.text}</span>
                      <small className="rs-library-meta">{claim.scopeNote}</small>
                    </li>
                  ))}
                </ul>
              )}

              <div className="rs-library-meta">
                <ExternalLink url={ev.primaryUrl} label="原始发布稿 / 公告" />
                {ev.mergedSourceNotes?.map((note, idx) => <span key={idx}>{note}</span>)}
              </div>
            </li>
          ))}
        </ul>

        {issue.deduplicationRules.length > 0 && (
          <div className="rs-obs-dedup-box">
            <strong>去重与独立证据口径</strong>
            <ul className="rs-dossier-bullets">
              {issue.deduplicationRules.map((rule, idx) => <li key={idx}>{rule}</li>)}
            </ul>
          </div>
        )}
      </section>

      <section className="rs-obs-brief-section" aria-labelledby="obs-brief-investigation">
        <div className="rs-library-section-bar">
          <h4 id="obs-brief-investigation">
            本期核心追查问题（关联 {inv.linkedEventId}）
          </h4>
        </div>
        <div className="rs-obs-investigation-head">
          <h5>{inv.title}</h5>
          <p className="rs-obs-question">{inv.question}</p>
        </div>

        <div className="rs-obs-evidence-grid" aria-label="多方证据与反例对照">
          {inv.evidenceItems.map(item => (
            <article key={item.id} className="rs-obs-evidence-card" data-evidence-tag={item.evidenceTag}>
              <div className="rs-dossier-item-head">
                <strong>{item.roleLabel}</strong>
                <span className="rs-status-chip" data-tone={item.evidenceTag}>
                  {evidenceTagLabels[item.evidenceTag]}
                </span>
              </div>
              <p className="rs-obs-event-summary">{item.summary}</p>
              <p className="rs-dossier-scope">局限与边界：{item.limitation}</p>
              <div className="rs-library-meta">
                <ExternalLink url={item.sourceUrl} label={item.sourceTitle} />
                {item.secondaryUrl && <ExternalLink url={item.secondaryUrl} label="产品职责说明" />}
              </div>
            </article>
          ))}
        </div>

        <div className="rs-obs-verdict-box">
          <strong>本期判断：{inv.verdict}</strong>
          <p className="rs-dossier-note">{inv.verdictBoundary}</p>
          <p className="rs-dossier-note"><strong>最可能改变判断的材料：</strong>{inv.whatWouldChangeVerdict}</p>
        </div>

        <div className="rs-obs-experiment-box" data-testid="obs-proposed-experiment" data-status={exp.status}>
          <div className="rs-dossier-item-head">
            <strong>
              <ShieldAlert size={15} aria-hidden="true" />
              {exp.title}
            </strong>
            <span className="rs-status-chip" data-tone="not_executed">
              {exp.statusLabel} ({exp.status})
            </span>
          </div>
          <p className="rs-dossier-note">{exp.note}</p>
          <div className="rs-obs-pr-categories">
            {exp.prCategories.map(cat => <span key={cat} className="rs-status-chip">{cat}</span>)}
          </div>
        </div>
      </section>

      <section className="rs-obs-brief-section" aria-labelledby="obs-brief-gaps">
        <h4 id="obs-brief-gaps">
          <FileWarning size={15} aria-hidden="true" />
          覆盖盲区与未决项 <span className="rs-library-count">{issue.coverageGaps.length}</span>
        </h4>
        <ul className="rs-dossier-list" aria-label="覆盖盲区与未决项">
          {issue.coverageGaps.map(gap => (
            <li key={gap.id} className="rs-dossier-item">
              <strong>{gap.title}</strong>
              <p className="rs-dossier-note">{gap.detail}</p>
              {gap.url && <ExternalLink url={gap.url} label="核查原始日期链接" />}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
