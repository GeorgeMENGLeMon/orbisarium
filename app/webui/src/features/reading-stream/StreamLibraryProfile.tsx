import { useId, useRef, useState, type ReactNode } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  AtSign,
  BookOpen,
  FileText,
  GitBranch,
  Globe,
  GraduationCap,
  Link2,
  Network,
  Plus,
  RotateCcw,
  RotateCw,
  Rss,
  Unlink2,
} from "lucide-react";
import { RequestError } from "../../api/workbench";
import { publicationDay, publicSourceUrl } from "../reader/sourceMarkupPolicy";
import {
  addLibraryChannel,
  refreshLibraryProfile,
  removeLibraryChannel,
  resetLibraryReplay,
  type LibraryCaptureStatus,
  type LibraryChannelKind,
  type LibraryProfile,
  type LibraryRefresh,
  type LibraryVerificationStatus,
} from "./client";
import { updateLibraryReadingProgress } from "./observatoryClient";

const channelLabels: Record<LibraryChannelKind, string> = {
  website: "Website", blog: "Blog", x: "X", scholar: "Google Scholar", github: "GitHub", rss: "RSS", other: "Other",
};
const channelIcons = {
  website: Globe, blog: BookOpen, x: AtSign, scholar: GraduationCap, github: GitBranch, rss: Rss, other: Link2,
};
const captureLabels: Record<LibraryCaptureStatus, string> = {
  unverified: "抓取未验证",
  rss_verified: "RSS/Atom 已测通",
  rate_limited: "限流 / 拒绝抓取",
  manual_only: "仅人工核阅",
};
const verificationLabels: Record<LibraryVerificationStatus, string> = {
  verified_identity: "身份已核对",
  unverified: "身份未核验",
  snapshot_only: "仅历史截面",
};
const affiliationStatusLabels: Record<string, string> = {
  current_reported: "当前报道",
  historical: "历史经历",
  parallel_unconfirmed: "并列保留",
};
const relationTypeLabels: Record<string, string> = {
  thematic_contrast: "主题对照（非合作）",
  talk_host: "讲座主持人（非共同作者）",
  homonym_distinction: "同名消歧（非同一人）",
  official_source: "官方归属",
  source_lineage: "来源分工对照",
  co_author: "共同署名",
};
const localDay = new Intl.DateTimeFormat("en-CA", {year: "numeric", month: "2-digit", day: "2-digit"});

function SourceLink({url, label, accessibleName}: {url: string; label: string; accessibleName?: string}) {
  const href = publicSourceUrl(url, null);
  return href ? <a className="rs-library-link" href={href} target="_blank" rel="noreferrer" aria-label={accessibleName}>
    <span>{label}</span><ArrowUpRight size={14} aria-hidden="true"/>
  </a> : <span>{label}</span>;
}

function focusOnMount(element: HTMLElement | null) { element?.focus(); }

export default function StreamLibraryProfile({
  profile,
  editing,
  replay,
  graphAvatar,
  onOpenNote,
  onSelectProfile,
  onOpenInGraph,
  onEdit,
  onRefresh,
}: {
  profile: LibraryProfile;
  editing: boolean;
  replay: boolean;
  graphAvatar?: ReactNode;
  onOpenNote?: (itemId: string) => unknown;
  onSelectProfile?: (profileId: string) => void;
  onOpenInGraph?: (centerId: string) => void;
  onEdit: (request: () => Promise<LibraryProfile>) => Promise<void>;
  onRefresh: (profile: LibraryProfile) => void;
}) {
  const group = useId();
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState<"refresh" | "reset" | null>(null);
  const [receipt, setReceipt] = useState<LibraryRefresh | null>(null);
  const [refreshError, setRefreshError] = useState("");
  const [progressBusyId, setProgressBusyId] = useState<string | null>(null);
  const [progressError, setProgressError] = useState("");
  const locked = editing || pending !== null;
  const add = useRef<HTMLButtonElement>(null);
  const channelName = (id: string) => {
    const channel = profile.channels.find(candidate => candidate.id === id);
    return channel ? channelLabels[channel.kind] : "Channel unavailable";
  };
  const activity = [...profile.activity].sort((a, b) => b.publishedAt.localeCompare(a.publishedAt));
  const fresh = new Set(receipt?.newUrls);
  const focusRow = (id: string) => document.getElementById(id)?.focus();
  const dossier = profile.dossier ?? null;
  const readingOrder = dossier?.readingOrder ?? [];
  const completedSteps = readingOrder.filter(step => step.completed).length;

  function closeForm() {
    setAdding(false);
    setError("");
    add.current?.focus();
  }

  async function linkChannel(kind: LibraryChannelKind, url: string) {
    if (!publicSourceUrl(url, null)) {setError("Enter an HTTP or HTTPS URL without credentials."); return;}
    setError("");
    try {
      await onEdit(() => addLibraryChannel(profile.id, {kind, url}));
      closeForm();
    } catch (error) {
      setError(error instanceof RequestError && error.status === 409 ? error.message
        : error instanceof RequestError && error.status === 422 ? `Check the ${channelLabels[kind]} URL.`
        : "Could not link this channel. Try again.");
    }
  }

  async function unlinkChannel(id: string) {
    setError("");
    try {
      await onEdit(() => removeLibraryChannel(profile.id, id));
      add.current?.focus();
    } catch {
      setError("Could not unlink this channel. Try again.");
    }
  }

  async function toggleReadingStep(stepId: string, nextCompleted: boolean) {
    setProgressBusyId(stepId);
    setProgressError("");
    try {
      const res = await updateLibraryReadingProgress(profile.id, stepId, nextCompleted);
      onRefresh(res.profile);
    } catch {
      setProgressError("阅读进度保存失败，请重试。");
    } finally {
      setProgressBusyId(null);
    }
  }

  const isLilian = profile.id === "person_lilian_weng";
  const feedLabel = isLilian ? "Lil'Log RSS" : `${profile.name} RSS`;

  async function refresh() {
    setPending("refresh");
    setRefreshError("");
    try {
      const result = await refreshLibraryProfile(profile.id);
      onRefresh(result.profile);
      setReceipt(result);
    } catch (error) {
      setRefreshError(error instanceof RequestError && (error.status === 502 || error.status === 409) ? error.message
        : `Could not check ${feedLabel}. Saved activity is unchanged.`);
    } finally {
      setPending(null);
    }
  }

  async function resetReplay() {
    setPending("reset");
    setRefreshError("");
    try {
      onRefresh(await resetLibraryReplay());
      setReceipt(null);
    } catch {
      setRefreshError("Could not reset the replay. Saved activity is unchanged.");
    } finally {
      setPending(null);
    }
  }

  return <div className="rs-library-profile-content">
    <div className="rs-library-profile-records">
    {(profile.why || profile.linkedNoteItemId || profile.autoCapture === "unverified" || (profile.topics?.length ?? 0) > 0 || dossier?.identityBoundary || dossier?.disambiguation || dossier?.scholarId || dossier?.checkedOn) && (
      <section className="rs-library-section rs-library-atlas-summary" aria-label="Source Atlas summary">
        {profile.why && <p className="rs-dossier-why">{profile.why}</p>}
        {dossier?.identityBoundary && <p className="rs-dossier-boundary">{dossier.identityBoundary}</p>}
        <div className="rs-library-meta">
          {profile.status && <span>Status: {profile.status}</span>}
          {profile.autoCapture && <span>Auto-capture: {profile.autoCapture}</span>}
          {dossier?.scholarId && <span>Scholar ID: <code>{dossier.scholarId}</code></span>}
          {dossier?.checkedOn && <span>核查日期：{dossier.checkedOn}</span>}
          {(profile.topics?.length ?? 0) > 0 && <span>Topics: {profile.topics!.join(", ")}</span>}
        </div>
        {(dossier?.disambiguation || (dossier?.distinguishedFrom?.length ?? 0) > 0) && (
          <div className="rs-dossier-disambiguation" data-testid="dossier-disambiguation">
            <div className="rs-dossier-disambiguation-head">
              <AlertTriangle size={14} aria-hidden="true" />
              <strong>身份消歧边界</strong>
            </div>
            {dossier?.disambiguation && <p>{dossier.disambiguation}</p>}
            {(dossier?.distinguishedFrom?.length ?? 0) > 0 && <ul className="rs-dossier-dist-list">
              {dossier!.distinguishedFrom.map(item => <li key={item.profileId}>
                <span>{item.reason}</span>
                {onSelectProfile && <button type="button" className="rs-library-link" onClick={() => onSelectProfile(item.profileId)}>
                  查看 {item.name}<ArrowUpRight size={13} aria-hidden="true"/>
                </button>}
              </li>)}
            </ul>}
          </div>
        )}
        <div className="rs-library-actions">
          {profile.linkedNoteItemId && onOpenNote && <button type="button" className="rs-library-action" data-testid="open-atlas-note"
            onClick={() => onOpenNote(profile.linkedNoteItemId!)}>
            <BookOpen size={15} aria-hidden="true" />阅读 Source Atlas 深研档案
          </button>}
          {onOpenInGraph && <button type="button" className="rs-library-action" onClick={() => onOpenInGraph(profile.id)}>
            <Network size={15} aria-hidden="true" />在关系图中查看
          </button>}
        </div>
      </section>
    )}

    {dossier && dossier.affiliations.length > 0 && (
      <section className="rs-library-section" aria-labelledby={group + "affiliations"}>
        <h4 id={group + "affiliations"}>机构与任职记录 <span className="rs-library-count">{dossier.affiliations.length}</span></h4>
        <ul className="rs-dossier-list" aria-label="机构与任职记录">
          {dossier.affiliations.map((aff, idx) => <li key={`${aff.institution}-${idx}`} className="rs-dossier-item">
            <div className="rs-dossier-item-head">
              <strong>{aff.institution}</strong>
              <span className="rs-status-chip" data-tone={aff.status}>{affiliationStatusLabels[aff.status] ?? aff.status}</span>
            </div>
            <p className="rs-dossier-role">{aff.role}</p>
            <div className="rs-library-meta">
              {aff.asOfDate && <span>来源标注时间：{aff.asOfDate}</span>}
              {aff.checkedOn && <span>核查日：{aff.checkedOn}</span>}
              <SourceLink url={aff.sourceUrl} label="来源依据" accessibleName={`来源依据：${aff.institution}`}/>
            </div>
            {aff.note && <p className="rs-dossier-note">{aff.note}</p>}
          </li>)}
        </ul>
      </section>
    )}

    {dossier && dossier.researchThreads.length > 0 && (
      <section className="rs-library-section" aria-labelledby={group + "threads"}>
        <h4 id={group + "threads"}>研究主线</h4>
        <ul className="rs-dossier-list">
          {dossier.researchThreads.map((thread, idx) => <li key={idx} className="rs-dossier-item">
            <div className="rs-dossier-item-head">
              <strong>{thread.title}</strong>
              <span className="rs-library-meta">{thread.period}</span>
            </div>
            <p className="rs-dossier-note">{thread.summary}</p>
            {thread.links.length > 0 && <div className="rs-dossier-links">
              {thread.links.map(link => <SourceLink key={link.url} url={link.url} label={link.label}/>)}
            </div>}
          </li>)}
        </ul>
      </section>
    )}

    {readingOrder.length > 0 && (
      <section className="rs-library-section" aria-labelledby={group + "reading-order"}>
        <div className="rs-library-section-bar">
          <h4 id={group + "reading-order"}>
            推荐阅读顺序 <span className="rs-library-count" data-testid="reading-order-count">{completedSteps}/{readingOrder.length} 已读</span>
          </h4>
        </div>
        {progressError && <p className="rs-library-error" role="alert">{progressError}</p>}
        <ol className="rs-reading-order-list" aria-label="推荐阅读顺序">
          {readingOrder.map(step => <li key={step.id} className="rs-reading-step" data-completed={step.completed}>
            <label className="rs-reading-step-check">
              <input
                type="checkbox"
                checked={step.completed}
                disabled={progressBusyId === step.id}
                aria-label={`标记已读：${step.title}`}
                onChange={event => void toggleReadingStep(step.id, event.target.checked)}
              />
              <span className="rs-reading-step-num">{step.order}.</span>
            </label>
            <div className="rs-reading-step-body">
              <div className="rs-reading-step-title">
                {step.url ? <SourceLink url={step.url} label={step.title}/> : <strong>{step.title}</strong>}
              </div>
              {step.why && <p className="rs-dossier-note">{step.why}</p>}
              {step.scopeNote && <p className="rs-dossier-scope">边界：{step.scopeNote}</p>}
            </div>
          </li>)}
        </ol>
      </section>
    )}

    {dossier?.citationSnapshot && (
      <section className="rs-library-section" aria-labelledby={group + "citation-snapshot"}>
        <h4 id={group + "citation-snapshot"}>
          Scholar 历史截面 <span className="rs-status-chip" data-tone="snapshot_only">仅历史截面 · {dossier.citationSnapshot.capturedOn}</span>
        </h4>
        <p className="rs-dossier-note">{dossier.citationSnapshot.note}</p>
        <ul className="rs-dossier-list">
          {dossier.citationSnapshot.entries.map(entry => <li key={entry.title} className="rs-dossier-item">
            <div className="rs-dossier-item-head">
              <strong>{entry.title}</strong>
              <span className="rs-library-count">{entry.citations.toLocaleString()} (截屏值)</span>
            </div>
            <p className="rs-dossier-note">{entry.note}</p>
          </li>)}
        </ul>
      </section>
    )}

    <section className="rs-library-section" aria-labelledby={group + "channels"}>
      <div className="rs-library-section-bar">
        <h4 id={group + "channels"}>Channels</h4>
        <button ref={add} type="button" className="rs-library-action" aria-disabled={locked} aria-expanded={adding}
          onClick={() => {
            if (locked) return;
            if (adding) closeForm();
            else {setError(""); setAdding(true);}
          }}><Plus size={16} aria-hidden="true"/>Add channel</button>
      </div>
      {adding && <form className="rs-library-form rs-library-channel-form" onKeyDown={event => {
        if (event.key !== "Escape" || event.nativeEvent.isComposing) return;
        event.preventDefault(); event.stopPropagation();
        if (!editing) closeForm();
      }} onSubmit={event => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        void linkChannel(values.get("kind") as LibraryChannelKind, String(values.get("url") ?? "").trim());
      }}>
        <label>Channel type<select ref={focusOnMount} name="kind" disabled={editing}>
          {Object.entries(channelLabels).map(([kind, label]) => <option key={kind} value={kind}>{label}</option>)}
        </select></label>
        <label>Channel URL<input name="url" type="url" placeholder="https://" required disabled={editing}/></label>
        <div className="rs-library-actions">
          <button type="submit" className="rs-library-action" disabled={editing}><Link2 size={16} aria-hidden="true"/>Link channel</button>
          <button type="button" className="rs-library-action" disabled={editing} onClick={closeForm}>Cancel</button>
        </div>
      </form>}
      {editing && <p className="rs-library-empty" role="status">Updating channels...</p>}
      {error && <p className="rs-library-error" role="alert">{error}</p>}
      {profile.channels.length ? <ul className="rs-library-profile-rows" aria-label="Channels">
        {profile.channels.map((channel, index) => {
          const label = channelLabels[channel.kind];
          const Icon = channelIcons[channel.kind];
          const unlinkLabel = profile.channels.filter(other => other.kind === channel.kind && other.evidenceUrl === null).length > 1
            ? `Unlink ${label}: ${channel.url}` : `Unlink ${label}`;
          const hasThreeAxes = Boolean(channel.sourceRole || channel.captureStatus || channel.verificationStatus);
          return <li key={channel.id} id={group + "channel-" + index} tabIndex={-1} className="rs-library-channel-row">
            <Icon size={17} aria-hidden="true"/>
            <div>
              <div className="rs-library-channel-links">
                <SourceLink url={channel.url} label={label}/>
                {channel.evidenceUrl !== null &&
                  <SourceLink url={channel.evidenceUrl} label="Evidence" accessibleName={`Evidence for ${label}`}/>}
              </div>
              <p className="rs-library-meta">{channel.url}</p>
              {hasThreeAxes && <div className="rs-channel-axes" data-testid={`channel-axes-${channel.id}`}>
                {channel.sourceRoleLabel && <span className="rs-status-chip" data-axis="role">{channel.sourceRoleLabel}</span>}
                {channel.captureStatus && <span className="rs-status-chip" data-axis="capture" data-tone={channel.captureStatus}>
                  {captureLabels[channel.captureStatus] ?? channel.captureStatus}
                </span>}
                {channel.verificationStatus && <span className="rs-status-chip" data-axis="verification" data-tone={channel.verificationStatus}>
                  {verificationLabels[channel.verificationStatus] ?? channel.verificationStatus}
                </span>}
              </div>}
              {channel.note && <p className="rs-dossier-note">{channel.note}</p>}
              {channel.evidenceUrl === null && <p className="rs-library-meta">User-linked</p>}
            </div>
            {channel.evidenceUrl === null && <button type="button" className="rs-library-action rs-library-icon-action" disabled={locked}
              onClick={() => void unlinkChannel(channel.id)} aria-label={unlinkLabel} title={unlinkLabel}>
              <Unlink2 size={17} aria-hidden="true"/>
            </button>}
          </li>;
        })}
      </ul> : <p className="rs-library-empty">No linked channels.</p>}
    </section>

    {dossier && (dossier.openQuestions.length > 0 || dossier.watchSignals.length > 0) && (
      <section className="rs-library-section" aria-labelledby={group + "signals"}>
        <h4 id={group + "signals"}>开放问题与值得跟踪信号</h4>
        {dossier.openQuestions.length > 0 && <div className="rs-dossier-subblock">
          <h5>开放问题</h5>
          <ul className="rs-dossier-bullets">{dossier.openQuestions.map((q, idx) => <li key={idx}>{q}</li>)}</ul>
        </div>}
        {dossier.watchSignals.length > 0 && <div className="rs-dossier-subblock">
          <h5>值得跟踪信号</h5>
          <ul className="rs-dossier-bullets">{dossier.watchSignals.map((sig, idx) => <li key={idx}>{sig}</li>)}</ul>
        </div>}
      </section>
    )}

    {dossier && dossier.relations.length > 0 && (
      <section className="rs-library-section" aria-labelledby={group + "obs-relations"}>
        <h4 id={group + "obs-relations"}>可解释跨对象关系 <span className="rs-library-count">{dossier.relations.length}</span></h4>
        <ul className="rs-dossier-list" aria-label="可解释跨对象关系">
          {dossier.relations.map(rel => <li key={rel.id} className="rs-dossier-item">
            <div className="rs-dossier-item-head">
              <strong>{rel.label}</strong>
              <span className="rs-status-chip" data-tone={rel.epistemic}>
                {rel.epistemic === "inference" ? "研究推断" : "已核验依据"}
              </span>
              <span className="rs-status-chip">{relationTypeLabels[rel.relationType] ?? rel.relationType}</span>
            </div>
            <p className="rs-dossier-note">{rel.note}</p>
            <div className="rs-library-meta">
              {rel.checkedOn && <span>核查日：{rel.checkedOn}</span>}
              {rel.sourceUrl && <SourceLink url={rel.sourceUrl} label="原文出处"/>}
              {onSelectProfile && <button type="button" className="rs-library-link" onClick={() => onSelectProfile(rel.otherProfileId)}>
                查看 {rel.otherName}<ArrowUpRight size={13} aria-hidden="true"/>
              </button>}
              {onOpenInGraph && <button type="button" className="rs-library-link" onClick={() => onOpenInGraph(profile.id)}>
                关系图谱<ArrowUpRight size={13} aria-hidden="true"/>
              </button>}
            </div>
          </li>)}
        </ul>
      </section>
    )}

    <section className="rs-library-section" aria-labelledby={group + "activity"}>
      <div className="rs-library-section-bar">
        <h4 id={group + "activity"}>Indexed activity</h4>
        {profile.refreshFeedUrl && <div className="rs-library-refresh-actions">
          {replay && <button type="button" className="rs-library-action rs-library-icon-action"
            aria-label="Reset replay" title="Reset replay" aria-disabled={locked || adding}
            onClick={() => {if (!locked && !adding) void resetReplay();}}><RotateCcw size={16} aria-hidden="true"/></button>}
          <button type="button" className="rs-library-action"
            aria-label={`Refresh ${feedLabel}`} title={profile.refreshFeedUrl} aria-disabled={locked || adding}
            onClick={() => {if (!locked && !adding) void refresh();}}><RotateCw size={16} aria-hidden="true"/>Refresh RSS</button>
        </div>}
      </div>
      {refreshError ? <p role="alert" className="rs-library-error">{refreshError}</p>
        : (pending || receipt) && <p role="status" className="rs-library-meta">
          {pending === "reset" ? "Resetting replay..." : pending === "refresh" ? `Checking ${feedLabel}...`
            : receipt?.status === "unchanged" ? "No new posts."
            : `${fresh.size} new ${fresh.size === 1 ? "post" : "posts"}.`}
        </p>}
      {activity.length ? <ul className="rs-library-profile-rows" aria-label="Indexed activity">
        {activity.map((item, index) => <li key={item.url} id={group + "activity-" + index} tabIndex={-1} className="rs-library-activity-row">
          <div className="rs-library-meta">
            {publicationDay(item.publishedAt) && <time dateTime={item.publishedAt}>{publicationDay(item.publishedAt)}</time>}
            <span>{channelName(item.channelId)}</span>
            {fresh.has(item.url) ? <strong className="rs-library-new">New</strong>
              : item.discoveredAt && <span>{replay ? "Replayed" : "Added"}{" "}
                <time dateTime={item.discoveredAt}>{localDay.format(new Date(item.discoveredAt))}</time></span>}
          </div>
          <div className="rs-library-activity-links">
            <SourceLink url={item.url} label={item.title}/>
            <SourceLink url={item.sourceUrl} label="Source" accessibleName={`Source for ${item.title}`}/>
          </div>
        </li>)}
      </ul> : <p className="rs-library-empty">No indexed activity.</p>}
    </section>
    </div>
    <section className="rs-library-section" aria-labelledby={group + "graph"}>
      <h4 id={group + "graph"}>Relationship graph</h4>
      {profile.channels.length ? <div className="rs-library-graph">
        <strong className="rs-library-graph-root">{graphAvatar}{profile.name}</strong>
        <ul aria-label={`Connected channels for ${profile.name}`}>
          {profile.channels.map((channel, index) => {
            const label = channelLabels[channel.kind];
            const Icon = channelIcons[channel.kind];
            const matches = activity.flatMap((item, itemIndex) => item.channelId === channel.id ? [{item, itemIndex}] : []);
            return <li key={channel.id}>
              <button type="button" className="rs-library-graph-node" aria-label={`View channel: ${label}`}
                onClick={() => focusRow(group + "channel-" + index)}>
                <Icon size={16} aria-hidden="true"/><span>{label}<small>{publicSourceUrl(channel.url, null) && new URL(channel.url).hostname}</small></span>
              </button>
              {matches.length > 0 && <ul aria-label={`Indexed activity from ${label}`}>
                {matches.map(({item, itemIndex}) => <li key={itemIndex}>
                  <button type="button" className="rs-library-graph-node" aria-label={`View activity: ${item.title}`}
                    onClick={() => focusRow(group + "activity-" + itemIndex)}>
                    <FileText size={16} aria-hidden="true"/><span>{item.title}</span>
                  </button>
                </li>)}
              </ul>}
            </li>;
          })}
        </ul>
      </div> : <p className="rs-library-empty">No connected channels.</p>}
    </section>
  </div>;
}
