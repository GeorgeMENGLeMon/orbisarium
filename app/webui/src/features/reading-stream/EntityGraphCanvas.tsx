import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight, BookOpen, Building2, ChevronRight, CircleDot, Crosshair, FileText, GraduationCap, Lightbulb, Network, UserRound } from "lucide-react";
import { layoutEntityGraph } from "./entityGraphLayout";
import { publicSourceUrl } from "../reader/sourceMarkupPolicy";
import { getEntityGraph, type EntityGraphEdge, type EntityGraphPayload, type StreamItem } from "./client";
import EntityGraphViewport, {type GraphSelection} from "./EntityGraphViewport";
import "./EntityGraphCanvas.css";

type Props = {
  initialCenterId?: string;
  items: StreamItem[];
  profileIds: ReadonlySet<string>;
  onOpenProfile: (id: string) => void;
  onOpenArticle: (itemId: string, sectionId?: string, versionId?: string, quote?: string) => void;
};

const epistemicLabels: Record<EntityGraphEdge["epistemic"], string> = {
  supported: "Source-backed",
  inference: "Inference / Contrast",
  semantic: "Reported link",
  candidate: "Candidate",
  hypothesis: "Hypothesis",
};
const relationTypeLabels: Record<string, string> = {
  thematic_contrast: "主题对照（非合作）",
  talk_host: "讲座主持人（非共同作者）",
  homonym_distinction: "同名消歧（非同一人）",
  official_source: "官方归属 / 一手来源",
  source_lineage: "来源分工对照",
  co_author: "共同署名",
};
const captureStatusLabels: Record<string, string> = {
  unverified: "抓取未验证",
  rss_verified: "RSS/Atom 已测通",
  rate_limited: "限流 / 拒绝抓取",
  manual_only: "仅人工核阅",
};
const verificationStatusLabels: Record<string, string> = {
  verified_identity: "身份已核对",
  unverified: "身份未核验",
  snapshot_only: "仅历史截面",
};
const kindLabels: Record<string, string> = {
  person: "Person", organization: "Organization", original: "Original article", paper: "Paper",
  report: "Editorial report", idea: "Editorial hypothesis", concept: "Concept", technology: "Technology",
};
const kindIcons = {person: UserRound, organization: Building2, original: FileText, paper: GraduationCap,
  report: FileText, idea: Lightbulb, technology: CircleDot, concept: Network};
const perspectiveLabels: Record<string, string> = {
  all: "All", knowledge: "Knowledge", evidence: "Evidence", progress: "Research", attention: "Following",
};

function SourceLink({url, label}: {url: string | null | undefined; label?: string}) {
  const href = publicSourceUrl(url ?? undefined, null);
  if (!href) return null;
  return <a className="eg-link" href={href} target="_blank" rel="noreferrer">{label ?? new URL(href).hostname}<ArrowUpRight size={13}/></a>;
}

export default function EntityGraphCanvas({initialCenterId, items, profileIds, onOpenProfile, onOpenArticle}: Props) {
  const [payload, setPayload] = useState<EntityGraphPayload | null>(null);
  const [failure, setFailure] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [centerId, setCenterId] = useState(initialCenterId ?? "");
  const [perspective, setPerspective] = useState("all");
  const [exploratory, setExploratory] = useState(true);
  const [full, setFull] = useState(false);
  const [selection, setSelection] = useState<GraphSelection | null>(null);
  const inspector = useRef<HTMLElement>(null);
  useEffect(() => {
    let current = true;
    setFailure(false);
    (initialCenterId ? getEntityGraph(initialCenterId) : getEntityGraph()).then(data => { if (current) setPayload(data); }, () => { if (current) setFailure(true); });
    return () => {current = false;};
  }, [attempt, initialCenterId]);

  const byId = useMemo(() => new Map(payload?.nodes.map(node => [node.id, node])), [payload]);
  const center = byId.has(centerId) ? centerId : (payload?.defaultCenterId && byId.has(payload.defaultCenterId)
    ? payload.defaultCenterId : payload?.nodes[0]?.id ?? "");
  const eligible = useMemo(() => (payload?.edges ?? []).filter(e => byId.has(e.source) && byId.has(e.target) &&
    (exploratory || (e.epistemic !== "candidate" && e.epistemic !== "hypothesis" && e.epistemic !== "inference")) &&
    (perspective === "all" || e.perspectives.includes(perspective))), [payload, byId, exploratory, perspective]);
  const neighborhood = useMemo(() => {
    const ids = new Set(center ? [center] : []);
    const nearby = eligible.filter(e => full || e.source === center || e.target === center);
    nearby.forEach(e => {ids.add(e.source); ids.add(e.target);});
    if (full && perspective === "all") byId.forEach(n => ids.add(n.id));
    const visible = new Set(Array.from(ids).slice(0, 20));
    const nodes = Array.from(visible, id => byId.get(id)!);
    const edges = nearby.filter(e => visible.has(e.source) && visible.has(e.target));
    const positions = layoutEntityGraph(nodes, edges, center);
    return {nodes, edges, positions, truncated:ids.size > visible.size};
  }, [center, full, eligible, byId, perspective]);
  const edge = selection?.type === "edge" ? eligible.find(e => e.id === selection.id) : undefined;
  const node = byId.get(selection?.type === "node" ? selection.id : center);
  const currentSelection: GraphSelection | null = edge ? {type:"edge", id:edge.id} : node ? {type:"node", id:node.id} : null;
  useEffect(() => { if (inspector.current) inspector.current.scrollTop = 0; }, [currentSelection?.type, currentSelection?.id]);
  function focusGraph(id: string) {setCenterId(id); setSelection({type:"node", id});}
  function followNode(id: string) {
    if (neighborhood.nodes.some(n => n.id === id)) setSelection({type:"node", id});
    else focusGraph(id);
  }
  if (failure) return <div className="eg-empty" role="alert"><p>Couldn’t load the entity graph.</p>
    <button type="button" className="eg-btn" onClick={() => setAttempt(n => n + 1)}>Retry</button></div>;
  if (!payload) return <div className="eg-empty" role="status">Loading graph…</div>;
  if (!payload.nodes.length) return <div className="eg-empty">No entities recorded.</div>;

  const related = node ? eligible.filter(e => e.source === node.id || e.target === node.id) : [];
  const item = node?.versionId ? items.find(i => i.id === node.id && i.versionId === node.versionId) : undefined;
  const score = node && payload.kernelScores.items.find(s => s.itemId === node.id && s.versionId === node.versionId);
  const Icon = kindIcons[node?.kind as keyof typeof kindIcons] ?? CircleDot;
  const directory = payload.nodes.filter(n => ["person", "organization", "concept", "technology"].includes(n.kind));
  const scope = `${full ? "All entities" : "1-hop neighborhood"} · ${neighborhood.nodes.length} nodes · ${neighborhood.edges.length} links` +
    (neighborhood.truncated ? " · first 20 nodes" : "");
  const nameFor = (id: string) => byId.get(id)?.label ?? id;

  return <div className="eg-root" data-testid="entity-graph-canvas">
    <div className="eg-toolbar">
      <div className="eg-perspectives" role="group" aria-label="Graph perspective">
        {payload.perspectives.map(p => <button key={p.id} type="button" className="eg-pill" aria-pressed={perspective===p.id}
          onClick={() => {setPerspective(p.id); setSelection(null);}}>{perspectiveLabels[p.id] ?? p.label}</button>)}
      </div>
      <div className="eg-controls">
        <label className="eg-toggle"><input type="checkbox" checked={exploratory} onChange={e => {setExploratory(e.target.checked); setSelection(null);}}/>Include exploratory links</label>
        <label className="eg-toggle"><input type="checkbox" checked={full} onChange={e => {setFull(e.target.checked); setSelection(null);}}/>Full graph</label>
      </div>
    </div>
    <div className="eg-body"><div className="eg-stage-wrap">
      <EntityGraphViewport key={JSON.stringify([center, full, perspective, exploratory])} {...neighborhood} center={center}
        selected={currentSelection} onSelect={setSelection} onCenter={focusGraph} scope={scope}/>
    </div>
    <aside className="eg-inspector" aria-label="Graph details" ref={inspector}>
      {edge ? <article className="eg-card" key={edge.id}>
        <header className="eg-identity"><span className="eg-emblem"><Network size={22}/></span>
          <small>{epistemicLabels[edge.epistemic]}{edge.relationType ? ` · ${relationTypeLabels[edge.relationType] ?? edge.relationType}` : ""}</small>
          <h3>{edge.label}</h3></header>
        {(edge.relationType || edge.checkedOn || edge.isCollaboration === false) && <dl className="eg-facts">
          {edge.relationType && <div><dt>Relation</dt><dd><code>{edge.relationType}</code></dd></div>}
          <div><dt>Epistemic</dt><dd>{edge.epistemic === "inference" ? "推断 / 主题对照（非已证合作）" : epistemicLabels[edge.epistemic]}</dd></div>
          {edge.checkedOn && <div><dt>Checked</dt><dd>{edge.checkedOn}</dd></div>}
        </dl>}
        <div className="eg-route">
          {[["From", edge.source], ["To", edge.target]].map(([label, id]) => <div key={label}><small>{label}</small>
            <button type="button" onClick={() => followNode(id)}>{nameFor(id)}<ChevronRight size={14}/></button></div>)}
        </div>
        {edge.note && <p className="eg-sub">{edge.note}</p>}
        {edge.sourceUrl && <section className="eg-section"><h4>Source reference</h4>
          <SourceLink url={edge.sourceUrl}/></section>}
        {edge.citation && <section className="eg-section"><h4>Evidence</h4>
          <blockquote>{edge.citation.quote}</blockquote>
          <small className="eg-source-key">{edge.citation.versionId} · {edge.citation.sectionId}</small>
          <button type="button" className="eg-btn" onClick={() => {
            const c = edge.citation!;
            onOpenArticle(c.itemId, c.sectionId, c.versionId, c.quote);
          }}><BookOpen size={15}/>Open cited passage</button></section>}
      </article> : node && <article className="eg-card" key={node.id}>
        <header className="eg-identity">
          <span className="eg-emblem" data-kind={node.kind}>{node.avatarUrl && /^\/api\/v1\/workbench\/reading-stream\/logos\/[\w-]+$/.test(node.avatarUrl)
            ? <img src={node.avatarUrl} alt=""/> : <Icon size={24}/>}</span>
          <small>{kindLabels[node.kind] ?? node.kind}</small><h3>{node.label}</h3>
          {node.subtitle && <p className="eg-sub">{node.subtitle}</p>}
        </header>
        <div className="eg-actions">
          {profileIds.has(node.id) && <button type="button" className="eg-btn" onClick={() => onOpenProfile(node.id)}><BookOpen size={14}/>Open profile</button>}
          {node.versionId && <button type="button" className="eg-btn" onClick={() => onOpenArticle(node.id, undefined, node.versionId)}><BookOpen size={14}/>Open saved version</button>}
          {node.id !== center && <button type="button" className="eg-btn" onClick={() => focusGraph(node.id)}><Crosshair size={14}/>Explore from here</button>}
          <SourceLink url={node.url} label="Original source"/>
        </div>
        {(node.origin || node.checkedOn || item?.author || node.versionId) && <dl className="eg-facts">
          {node.origin && <div><dt>Record source</dt><dd>{node.origin}</dd></div>}
          {node.checkedOn && <div><dt>Checked</dt><dd>{node.checkedOn}</dd></div>}
          {item?.author && <div><dt>Author</dt><dd>{item.author}</dd></div>}
          {node.versionId && <div><dt>Version</dt><dd><code>{node.versionId}</code></dd></div>}
        </dl>}
        {related.length > 0 && <section className="eg-section"><h4>Relationships <small>{related.length}</small></h4>
          <ul className="eg-relations">{related.map(relation => {
            const other = relation.source === node.id ? relation.target : relation.source;
            return <li key={relation.id}><button type="button" onClick={() => setSelection({type:"edge", id:relation.id})}>
              <span><small>{relation.label} · {epistemicLabels[relation.epistemic]}</small><strong>{nameFor(other)}</strong></span><ChevronRight size={15}/>
            </button></li>;
          })}</ul></section>}
        {!!node.citations?.length && <section className="eg-section"><h4>Cited passages</h4>
          {node.citations.map(c => <div className="eg-passage" key={JSON.stringify([c.itemId,c.versionId,c.sectionId,c.quote])}>
            <blockquote>{c.quote}</blockquote><button type="button" className="eg-btn" onClick={() => onOpenArticle(c.itemId,c.sectionId,c.versionId,c.quote)}>
              <BookOpen size={14}/>{c.label}</button>
          </div>)}</section>}
        {!!node.channels?.length && <section className="eg-section"><h4>Sources</h4><ul className="eg-sources">
          {node.channels.map((ch, i) => <li key={ch.id ?? i}><small>{ch.sourceRoleLabel ?? ch.kind}</small>
            <SourceLink url={ch.url}/>
            {(ch.captureStatus || ch.verificationStatus) && <small className="eg-channel-axes">
              {ch.captureStatus ? captureStatusLabels[ch.captureStatus] ?? ch.captureStatus : ""}
              {ch.captureStatus && ch.verificationStatus ? " · " : ""}
              {ch.verificationStatus ? verificationStatusLabels[ch.verificationStatus] ?? ch.verificationStatus : ""}
            </small>}
            {ch.evidenceUrl && ch.evidenceUrl !== ch.url && <SourceLink url={ch.evidenceUrl} label="Ownership evidence"/>}</li>)}
        </ul></section>}
        {!!node.activity?.length && <section className="eg-section"><h4>Recent activity</h4><ul className="eg-sources">
          {node.activity.map((a, i) => <li key={i}><small>{a.publishedAt}</small><SourceLink url={a.url} label={a.title}/></li>)}
        </ul></section>}
        {!!node.missingChannels?.length && <details className="eg-section"><summary>Coverage gaps</summary>
          <ul>{node.missingChannels.map(m => <li key={m}>{m}</li>)}</ul></details>}
        {score && <details className="eg-section"><summary>Kernel score · {score.probability.toFixed(2)} · {score.tier}</summary>
          <dl className="eg-facts">{Object.entries(score.dimensions).map(([key, value]) =>
            <div key={key}><dt>{key}</dt><dd>{value.toFixed(2)}</dd></div>)}</dl></details>}
      </article>}
      {(directory.length > 0 || !currentSelection) && <label className="eg-jump">Center on
        <select value={center} onChange={e => focusGraph(e.target.value)}>
          {!directory.some(n => n.id === center) && <option value={center}>{nameFor(center)}</option>}
          {directory.map(n => <option key={n.id} value={n.id}>{n.label}</option>)}
        </select></label>}
    </aside></div>
  </div>;
}
