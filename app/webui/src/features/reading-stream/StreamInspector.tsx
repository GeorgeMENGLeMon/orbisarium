import { useId, useRef, useState, type ReactNode } from "react";
import { ArrowDownLeft, ArrowUpRight, BookOpen, Building2, ChevronDown, FileCheck2, FileText, GraduationCap, Lightbulb, Link2, ListTree, Network, Newspaper, PencilLine, Quote, Save, Star, Undo2, X } from "lucide-react";
import { requestReadingStreamContext, type ReadingStreamContext, type ReadingStreamPageRef, type StreamAction, type StreamCitation, type StreamData, type StreamItem } from "./client";
import "./StreamInspector.css";
import IonWorkspace from "./IonWorkspace";
import { SourceMarkup } from "../reader/SourceMarkup";
import { publicSourceUrl } from "../reader/sourceMarkupPolicy";

type UtilityTab = "outline" | "graph";
type Props = {
  tab: UtilityTab | "agent"; item: StreamItem; data: StreamData;
  onTabChange?: (tab: UtilityTab) => void;
  onTop?: () => void;
  otherOpen: (ReadingStreamPageRef & {title: string})[];
  onAction: (action: StreamAction) => Promise<void>;
  onJump: (id: string, sectionId?: string, versionId?: string, quote?: string) => void;
  onOpenEntityGraph?: (centerId: string) => void;
  onClose: () => void;
  libraryOnly?: boolean;
  recall?: ReactNode; note?: ReactNode;
  noteDrafts?: Map<string,string>;
};
const kinds = {
  original: ["原文", Newspaper], paper: ["论文", GraduationCap], report: ["报告", FileText],
  idea: ["编辑假设", Lightbulb], publisher: ["发布方", Building2],
} as const;

function NodeKind({ kind, avatarUrl, iconOnly = false }: { kind: string; avatarUrl?:string|null; iconOnly?: boolean }) {
  const [label, Icon] = Object.hasOwn(kinds, kind) ? kinds[kind as keyof typeof kinds] : [kind, FileText] as const;
  const [failed,setFailed]=useState<string>();
  const logo=avatarUrl && /^\/api\/v1\/workbench\/reading-stream\/logos\/[\w-]+$/.test(avatarUrl) && avatarUrl!==failed ? avatarUrl : null;
  const icon = logo ? <img className="si-node-avatar" src={logo} alt="" referrerPolicy="no-referrer" onError={()=>setFailed(logo)}/>
    : <Icon size={14} aria-hidden="true" />;
  return iconOnly ? icon : <small className="si-meta">{icon}{label}</small>;
}

function Citation({ cite, onJump }: { cite: StreamCitation; onJump: Props["onJump"] }) {
  return <button type="button" className="si-citation" onClick={() => onJump(cite.itemId, cite.sectionId, cite.versionId, cite.quote)}>
    <Quote size={14} aria-hidden="true" /><span><b>{cite.label}</b><q>{cite.quote}</q></span>
  </button>;
}

function Source({ item }: { item: StreamItem }) {
  const [failed, setFailed] = useState("");
  const logo = item.avatarUrl;
  // Only the backend's captured logo route is a display asset.
  const local = logo && /^\/api\/v1\/workbench\/reading-stream\/logos\/[\w-]+$/.test(logo) && logo !== failed;
  return <div className="si-source">
    <div className="si-byline"><span className="rs-avatar" aria-hidden="true">
      {local ? <img src={logo} alt="" onError={() => setFailed(logo)} /> : Array.from(item.publisher)[0]}
    </span><span>{item.publisher}</span><NodeKind kind={item.kind} /></div>
  </div>;
}

function CoReadingSource({item}: {item: StreamItem}) {
  return <details className="colleague-source" aria-label="正在共读">
    <summary title={item.title}>
      <span className="colleague-byline"><BookOpen size={14} aria-hidden="true"/>正在共读<span>{item.publisher}</span></span>
      <strong>{item.title}</strong><ChevronDown className="colleague-disclosure" size={15} aria-hidden="true"/>
    </summary>
    <div className="colleague-version">{item.versionLabel ?? "版本"} <code>{item.versionId}</code></div>
  </details>;
}

function Outline({ item, data, onAction, onJump, onTop }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const marked = new Set(data.state.bookmarks.filter(b => b.itemId === item.id && b.versionId === item.versionId).map(b => b.sectionId));
  const [onlyMarked, setOnlyMarked] = useState(false);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const group = useId();
  async function toggle(sectionId: string) {
    setBusy(true); setError("");
    try { await onAction({ type: "bookmark", itemId: item.id, versionId: item.versionId, sectionId, value: !marked.has(sectionId) }); }
    catch { setError("星标未保存，请重试。"); }
    finally { setBusy(false); }
  }
  function bookmark(id: string, label: string) {
    const name = (marked.has(id) ? "移除星标：" : "添加星标：") + label;
    return <button type="button" className="rs-tool si-mark" disabled={busy} aria-pressed={marked.has(id)}
      title={name} aria-label={name} onClick={() => void toggle(id)}><Star size={16} aria-hidden="true"/></button>;
  }
  return <section className="si-outline-section">
    <div className="si-outline-tools">
      <button type="button" className="si-section-jump si-top" title="返回文章顶部"
        onClick={() => onTop ? onTop() : onJump(item.id, undefined, item.versionId)}>
        <BookOpen size={16} aria-hidden="true"/>{item.title}</button>
      <button type="button" className="si-filter" aria-label="只看星标" title="只看星标" aria-pressed={onlyMarked}
        onClick={() => setOnlyMarked(!onlyMarked)}><Star size={16} aria-hidden="true"/></button></div>
    <ol className="si-outline">
      {item.sections.map((s, i) => {
        if (onlyMarked && !marked.has(s.id)) return null;
        const open = expanded.has(s.id), previewId = group + "preview" + i;
        const label = (open ? "收起正文：" : "展开正文：") + s.heading;
        return <li key={s.id}>
          <div className="si-outline-row">
            <button type="button" className="rs-tool si-expand" aria-label={label} title={label}
              aria-expanded={open} aria-controls={previewId} onClick={() => setExpanded(previous => {
                const next = new Set(previous);
                if (next.has(s.id)) next.delete(s.id); else next.add(s.id);
                return next;
              })}><ChevronDown size={15} aria-hidden="true"/></button>
            <button type="button" className="si-section-jump" onClick={() => onJump(item.id, s.id, item.versionId)}>
              {s.heading}</button>
            {bookmark(s.id, s.heading)}
          </div>
          <div id={previewId} className="si-section-preview" hidden={!open}>
            {open && (s.body.trim() ? <SourceMarkup body={s.body} title={s.heading} sourceUrl={item.url}/> :
              <p className="si-muted">此节暂无正文。</p>)}
          </div>
        </li>;
      })}</ol>
    {(onlyMarked ? !item.sections.some(s => marked.has(s.id)) : !item.sections.length) &&
      <p className="si-muted">{onlyMarked ? "此版本暂无星标。" : "此版本没有分节。"}</p>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

function Context({item, otherOpen}: Pick<Props, "item" | "otherOpen">) {
  const [include, setInclude] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState<ReadingStreamContext | null>(null);
  async function submit() {
    setBusy(true); setError(""); setReceipt(null);
    try {
      setReceipt(await requestReadingStreamContext({
        active: {itemId: item.id, versionId: item.versionId},
        open: include ? otherOpen.map(({itemId,versionId}) => ({itemId,versionId})) : [], includeOpen: include,
      }));
    } catch (e) {
      const status = e && typeof e === "object" && "status" in e ? e.status : undefined;
      setError(status === 404 || status === 409 ? "未能核对：文章版本已不可用。" : "未能核对所选资料，请重试。");
    } finally { setBusy(false); setInclude(false); }
  }
  return <section className="si-context" aria-label="资料核对">
    {otherOpen.length ? <details className="si-scope">
      <summary>资料范围：{include ? `当前及其他 ${otherOpen.length} 个版本` : "仅当前版本"}</summary>
      <label className="si-consent"><input type="checkbox" checked={include} disabled={busy}
        onChange={e => {setInclude(e.target.checked); setReceipt(null); setError("");}}/>包含其他打开的版本（{otherOpen.length}）</label>
      <ul className="si-versions">{otherOpen.map(d => <li key={JSON.stringify([d.itemId,d.versionId])}>{d.title} · {d.versionId}</li>)}</ul>
    </details> : <small>仅当前版本</small>}
    <div className="si-save"><button type="button" disabled={busy} onClick={() => void submit()}><FileCheck2 size={14}/>{busy ? "核对中…" : "核对所选资料"}</button></div>
    {receipt && <details className="si-receipt"><summary>已核对 {1 + receipt.open.length} 个版本</summary>
      <ul className="si-versions">{[receipt.active,...receipt.open].map(d => <li key={JSON.stringify([d.itemId,d.versionId])}>{d.title} · {d.versionId}</li>)}</ul>
    </details>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

function Agent({ item, data, otherOpen, onAction, onJump, noteDrafts }: Props) {
  const saved = data.state.notes.find(n => n.itemId === item.id && n.versionId === item.versionId)?.text ?? "";
  const version = JSON.stringify([item.id,item.versionId]);
  const [edit, setEdit] = useState<string | null>(() => noteDrafts?.get(version) ?? null);
  const [status, setStatus] = useState<"idle" | "busy" | "error">("idle");
  const id = useId();
  const draft = edit ?? saved;
  const reports = data.items.filter(r => r.kind === "report" && r.id !== item.id &&
    r.citations.some(c => c.itemId === item.id && c.versionId === item.versionId));
  const refs = [...item.citations, ...data.graph.edges.flatMap(e => (e.source === item.id || e.target === item.id) &&
    e.citation?.itemId === item.id && e.citation.versionId === item.versionId ? [e.citation] : [])];
  const citations = Array.from(new Map(refs.map(c => [JSON.stringify([c.itemId,c.versionId,c.sectionId,c.quote,c.label]), c])).values());
  async function save() {
    setStatus("busy");
    try {
      await onAction({ type: "note", itemId: item.id, versionId: item.versionId, value: draft });
      if (noteDrafts?.get(version) === draft) noteDrafts.delete(version);
      setEdit(null); setStatus("idle");
    } catch { setStatus("error"); }
  }
  return <>
    <section className="si-draft"><div className="si-heading"><h3><label htmlFor={id}>调查问题或草稿</label></h3></div>
      <textarea id={id} rows={4} value={draft} disabled={status === "busy"}
        onChange={e => { noteDrafts?.set(version,e.target.value); setEdit(e.target.value); setStatus("idle"); }} placeholder="这篇材料里，哪一处还需要核实？" />
      <div className="si-save"><small role="status">{status === "busy" ? "保存中…" : draft !== saved ? "尚未保存" : saved ? "已保存到此版本" : "仅保存到此版本"}</small>
      <span className="colleague-draft-actions">{draft !== saved && <button type="button" disabled={status === "busy"} title="撤销未保存的修改"
        aria-label="撤销未保存的修改" onClick={() => {noteDrafts?.delete(version); setEdit(null); setStatus("idle"); document.getElementById(id)?.focus();}}>
        <Undo2 size={15} aria-hidden="true"/></button>}
      <button type="button" disabled={status === "busy" || draft === saved || Array.from(draft).length > 4000} onClick={() => void save()}><Save size={14} />保存草稿</button></span></div>
      {Array.from(draft).length > 4000 && <p role="alert">草稿最多 4000 字。</p>}
      {status === "error" && <p role="alert">未能保存，草稿仍在这里。</p>}
    </section>
    <Context key={JSON.stringify(otherOpen.map(d => [d.itemId,d.versionId]))} item={item} otherOpen={otherOpen}/>
    {(reports.length > 0 || citations.length > 0) && <details className="si-related"><summary>关联材料</summary>
      {reports.map(r => <button key={r.versionId} type="button" className="si-open" onClick={() => onJump(r.id, undefined, r.versionId)}>
        <FileText size={15} /><span>打开报告：{r.title}</span><ArrowUpRight size={14} /></button>)}
      {citations.map((c, i) => <Citation key={i} cite={c} onJump={onJump} />)}
    </details>}
  </>;
}

type Edge = StreamData["graph"]["edges"][number];

function Neighborhood({ item, data, edges, onJump, group }: Pick<Props, "item" | "data" | "onJump"> & { edges: Edge[]; group: string }) {
  const neighbors = [...new Set(edges.map(e => e.source === item.id ? e.target : e.source))];
  return <div className="si-map" role="group" aria-label="一跳关系图">
    <div className="si-hub" title={item.title} aria-label={item.title}><NodeKind kind={item.kind} iconOnly/><strong>{item.title}</strong></div>
    {neighbors.map(id => {
      const node = data.graph.nodes.find(n => n.id === id);
      const dest = data.items.find(d => d.id === id);
      const label = node?.label ?? dest?.title ?? id;
      const edgeIndex = edges.findIndex(e => e.source === id || e.target === id);
      const relations = edges.filter(e => e.source === id || e.target === id);
      return <div className="si-branch" key={id}>
        <svg aria-hidden="true" viewBox="0 0 44 58" preserveAspectRatio="none">
          {relations.map((edge, i) => {
            const outgoing = edge.source === item.id;
            const x = 9 + i * 5;
            return <g key={i} data-edge={edge.kind}>
              <title>{edge.label}</title>
              <path d={`M ${x} 0 V 21 Q ${x} 29 ${x+8} 29 H 40`}/>
              <polygon points={outgoing ? "40,29 35,26 35,32" : `${x},1 ${x-3},6 ${x+3},6`}/>
            </g>;
          })}
        </svg>
        <button type="button" className="si-neighbor"
        title={label} aria-label={(dest ? "打开文档：" : "查看关系：") + label}
        onClick={() => dest ? onJump(dest.id, undefined, dest.versionId) : document.getElementById(group + edgeIndex)?.focus()}>
        <NodeKind kind={node?.kind ?? dest?.kind ?? "未知节点"} avatarUrl={node?.avatarUrl ?? dest?.avatarUrl} iconOnly/><strong>{label}</strong>
        </button>
      </div>;
    })}
  </div>;
}

function Graph({ item, data, onJump, onOpenEntityGraph }: Props) {
  const group = useId();
  const nodes = new Map(data.graph.nodes.map(n => [n.id, n]));
  const edges = data.graph.edges.filter(e => e.source === item.id || e.target === item.id);
  return <section>
    <div className="si-heading"><h3>直接关系</h3><small>{edges.length} 条</small>
      {onOpenEntityGraph && <button type="button" className="rs-example" data-testid="inspector-open-entity-graph"
        onClick={() => onOpenEntityGraph(item.id)}>交互图谱<ArrowUpRight size={13} aria-hidden="true"/></button>}
    </div>
    {!edges.length && <p className="si-muted">未记录与本文直接相连的关系。</p>}
    {!!edges.length && <Neighborhood item={item} data={data} edges={edges} onJump={onJump} group={group} />}
    <ul className="si-graph" aria-label="本文的一跳关系">{edges.map((edge, i) => {
      const out = edge.source === item.id;
      const otherId = out ? edge.target : edge.source;
      const node = nodes.get(otherId);
      const dest = data.items.find(row => row.id === otherId);
      const Arrow = out ? ArrowUpRight : ArrowDownLeft;
      const body = <><NodeKind kind={node?.kind ?? dest?.kind ?? "未知节点"} avatarUrl={node?.avatarUrl ?? dest?.avatarUrl} iconOnly/><strong>{node?.label ?? dest?.title ?? otherId}</strong></>;
      const homepage=publicSourceUrl(node?.url,null);
      return <li key={i} id={group + i} tabIndex={-1} data-edge={edge.kind}>
        <div className="si-edge"><Arrow size={14} aria-hidden="true" /><span>{out ? "本文 → 对方" : "对方 → 本文"}</span><b>{edge.label}</b></div>
        {dest ? <button type="button" className="si-node" onClick={() => onJump(dest.id, undefined, dest.versionId)}>{body}<ArrowUpRight size={14} /></button>
          : <div className="si-node">{body}</div>}
        {homepage && <a className="si-organization-link" href={homepage} target="_blank" rel="noreferrer">{new URL(homepage).hostname}<ArrowUpRight size={14}/></a>}
        {edge.citation && <Citation cite={edge.citation} onJump={onJump} />}
      </li>;
    })}</ul>
    {edges.some(e => e.kind === "source_link") && <p className="si-legend"><Link2 size={15} />报道中的链接指向论文，不代表独立复现。</p>}
    {edges.some(e => e.kind === "hypothesis") && <p className="si-legend"><Lightbulb size={15} />虚线表示编辑假设；引文是提出问题的依据，不是验证结果。</p>}
  </section>;
}

function InspectorBody(props: Props) {
  const { tab, item, onClose, libraryOnly } = props;
  const fallbackDrafts = useRef(new Map<string,string>());
  const group = useId();
  if (tab === "agent") return <IonWorkspace title={libraryOnly ? "Library" : item.title} scope={JSON.stringify([item.id,item.versionId,libraryOnly])}
    source={!libraryOnly && <CoReadingSource key={JSON.stringify([item.id,item.versionId])} item={item}/>}
    dialogue={props.recall} onClose={onClose}
    tools={!libraryOnly && <div className="colleague-tools">
      <details className="si-version-tools"><summary><PencilLine size={16} aria-hidden="true"/>版本草稿与资料核对</summary>
        <Agent key={JSON.stringify([item.id,item.versionId])} {...props} noteDrafts={props.noteDrafts ?? fallbackDrafts.current} />
      </details>
      {props.note}
    </div>}/>;
  return <div className="stream-inspect">
    <header>
      <div role="tablist" aria-label="阅读侧栏" className="si-tabs">{(["outline","graph"] as const).map((key,i) =>
        <button type="button" key={key} id={group+key} role="tab" aria-selected={tab===key} aria-controls={group+"content"}
          title={key==="outline" ? "大纲" : "关系图"} aria-label={key==="outline" ? "大纲" : "关系图"}
          tabIndex={tab===key ? 0 : -1} onClick={()=>props.onTabChange?.(key)}
          onKeyDown={e=>{
            if (!["ArrowLeft","ArrowRight","Home","End"].includes(e.key)) return;
            e.preventDefault();
            const next = e.key === "Home" ? "outline" : e.key === "End" ? "graph" : i ? "outline" : "graph";
            props.onTabChange?.(next); document.getElementById(group+next)?.focus();
          }}>{key==="outline" ? <ListTree size={16} aria-hidden="true"/> : <Network size={16} aria-hidden="true"/>}</button>)}</div>
      <button type="button" className="rs-tool" onClick={onClose} title="关闭面板" aria-label="关闭面板"><X size={16} /></button>
    </header>
    <div className="si-content" id={group+"content"} role="tabpanel" aria-labelledby={group+tab}>{tab === "graph" && <Source item={item} />}
      {tab === "outline" && <Outline key={JSON.stringify([item.id,item.versionId])} {...props} />}
      {tab === "graph" && <Graph key={JSON.stringify([item.id,item.versionId])} {...props} />}
    </div>
  </div>;
}

export default function StreamInspector(props: Props) {
  return <InspectorBody {...props} />;
}
