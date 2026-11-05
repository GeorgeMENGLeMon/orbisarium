import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Check, Download, ExternalLink, PanelRight, Play, Square, X } from "lucide-react";
import Markdown from "react-markdown";
import { dateLabel, type Job } from "../../api/workbench";
import { handoffUrl, type DiscoveryClient, type Investigation, type InvestigationInput, type ResearchMaterial, type MaterialPage } from "../../api/discovery";
import { safeExternalUrl, type ResearchClient, type EvidenceReference } from "../../api/research";

const active = (status: string) => ["queued", "running"].includes(status);
const statusLabel = (status: string) => ({queued: "Queued", running: "Investigating", success: "Draft ready", partial: "Partial draft", failed: "Failed", interrupted: "Interrupted"})[status] || status;

export function useInvestigation(client: DiscoveryClient, id: string | null) {
  const [state, setState] = useState<{id: string; data?: Investigation; error?: string} | null>(null);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const data = await client.get(id!);
        if (cancelled) return;
        setState({id: id!, data});
        if (active(data.status)) timer = setTimeout(() => void poll(), 2000);
      } catch (e) {
        if (!cancelled) setState({id: id!, error: String((e as Error).message)});
      }
    }
    void poll();
    return () => {cancelled = true; clearTimeout(timer);};
  }, [id, client, revision]);
  return {run: state?.id === id ? state.data : undefined,
    error: state?.id === id ? state.error : undefined,
    refresh: () => setRevision((v) => v + 1)};
}

export function InvestigationActivity({client, jobs, parent, onOpen, onStarted, readOnly = false}: {
  client: DiscoveryClient; jobs: Job[]; parent: Investigation | null;
  readOnly?: boolean;
  onOpen: (id: string) => void; onStarted: () => void;
}) {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  useEffect(() => {
    if (readOnly) return;
    let cancelled = false;
    client.capabilities().then((c) => {if (!cancelled) setEnabled(c.enabled);},
      () => {if (!cancelled) setEnabled(false);});
    return () => {cancelled = true;};
  }, [client, readOnly]);
  useEffect(() => {if (parent) setQuestion(parent.payload.question);}, [parent]);
  const running = jobs.some((j) => j.kind === "investigation" && active(j.status));
  async function start() {
    setPending(true); setError("");
    try {
      const input: InvestigationInput = {question: question.trim(), windowDays: 30, previousRunId: parent?.id ?? null};
      const job = await client.create(input);
      onStarted(); onOpen(job.id);
    } catch (e) {setError(String((e as Error).message));}
    finally {setPending(false);}
  }
  return <>
    {!readOnly && enabled && <form className="investigation-form context-section" onSubmit={(e) => {e.preventDefault(); void start();}}>
      <label htmlFor="investigation-question">{parent ? "Continue investigation" : "Research question"}</label>
      <textarea id="investigation-question" aria-label="Research question" value={question}
        onChange={(e) => setQuestion(e.target.value)} required minLength={6} maxLength={6000} rows={4}/>
      {parent && <small className="muted">Continues task {parent.id.slice(0, 8)}</small>}
      <button className="command-button" type="submit" disabled={pending || running || question.trim().length < 6}>
        <Play size={14}/> Start investigation
      </button>
      {error && <p role="alert" className="status-note">{error}</p>}
    </form>}
    {enabled === false && <p className="status-note">Manual discovery is not enabled in this local workspace.</p>}
    {jobs.filter((j) => j.kind === "investigation").map((job) => <section className="job-row" key={job.id}>
      <h3>{job.payload.question || "Research investigation"}</h3>
      <span className={`job-status ${job.status}`}>{statusLabel(job.status)}</span>
      <small className="muted">{dateLabel(job.updated_at)}</small>
      <button className="text-button" aria-label="Open investigation" onClick={() => onOpen(job.id)}>Open investigation</button>
    </section>)}
  </>;
}

export function InvestigationReader({run, error, refresh, client, onBack, onContinue, onContext, onList, source, onSourceBack}: {
  run?: Investigation; error?: string; refresh: () => void; client: DiscoveryClient;
  onBack: () => void; onContinue?: (run: Investigation) => void; onContext: () => void; onList: () => void;
  source: ResearchMaterial | null; onSourceBack: () => void;
}) {
  const [pending, setPending] = useState(false);
  const [commandError, setCommandError] = useState("");
  const scroll = useRef<HTMLElement>(null);
  const key = run ? `gi-investigation-position:${run.id}:${run.draft?.id ?? "pending"}` : null;
  useEffect(() => {
    if (!key || !scroll.current) return;
    try {scroll.current.scrollTop = Number(sessionStorage.getItem(key) || "0");} catch { /* local storage may be unavailable */ }
  }, [key]);
  async function cancel() {
    if (!run) return;
    setPending(true); setCommandError("");
    try {await client.cancel(run.id); refresh();}
    catch (e) {setCommandError(String((e as Error).message));}
    finally {setPending(false);}
  }
  const completion = run?.events.find((e) => e.type === "completion");
  return <>
    <header className="reader-toolbar">
      <div className="breadcrumb">
        <button className="icon-button" title={source ? "Back to investigation" : "Back to article"} aria-label={source ? "Back to investigation" : "Back to article"} onClick={source ? onSourceBack : onBack}><ArrowLeft size={17}/></button>
        <button className="text-button" onClick={onList}>Activity</button><span>/</span><strong>Investigation</strong>
      </div>
      <button className="icon-button" aria-label="Investigation context" title="Investigation context" onClick={onContext}><PanelRight size={17}/></button>
    </header>
    <article className="reader-scroll" ref={scroll} onScroll={() => {if (key && scroll.current) try {sessionStorage.setItem(key, String(scroll.current.scrollTop));} catch { /* best effort */ }}}>
      {source && run ? <CapturedSource key={source.documentVersionId} client={client} runId={run.id} source={source}/> : error ? <div className="empty-state" role="alert"><p>{error}</p><button onClick={refresh}>Retry</button></div> : !run ?
        <p className="empty-state" role="status">Opening investigation…</p> : <div className="prose investigation-prose">
          <p className="section-label">{statusLabel(run.status)}</p>
          {run.draft ? <details className="source-details"><summary>Investigation goal</summary><p>{run.payload.question}</p></details> : <h1>{run.payload.question}</h1>}
          <p className="document-meta">{dateLabel(run.created_at)} · {run.businessCallCount} tool calls · {run.materials.length} source versions</p>
          <div className="investigation-actions">
            {onContinue && (active(run.status) ? <button className="text-button" disabled={pending || run.cancelRequested} onClick={() => void cancel()} aria-label="Cancel investigation"><Square size={14}/> {run.cancelRequested ? "Cancellation requested" : "Cancel"}</button> :
              <button className="text-button" onClick={() => onContinue(run)} aria-label="Continue investigation"><Play size={14}/> Continue</button>)}
            {run.draft && <a className="text-button" href={handoffUrl(run.id)} download><Download size={14}/> ChatGPT handoff</a>}
          </div>
          {commandError && <p className="status-note" role="alert">{commandError}</p>}
          {run.draft ? <><p className="status-note">Research draft · model interpretation, not verified domain facts</p><Markdown>{run.draft.draft.text}</Markdown></> :
            <p className="status-note">No saved draft yet</p>}
          {!active(run.status) && run.status !== "success" && <p className="status-note">This run did not complete. Saved sources and drafts remain available for continuation.</p>}
          {completion && <details className="source-details"><summary>Runtime receipt</summary>
            <p>Codex SDK · no provider fallback · reported usage: {JSON.stringify(completion.value.usage ?? "unavailable")}</p><p>Cost: unknown</p>
          </details>}
        </div>}
    </article>
  </>;
}

function CapturedSource({client, runId, source}: {client: DiscoveryClient; runId: string; source: ResearchMaterial}) {
  const [page, setPage] = useState<MaterialPage | null>(null), [text, setText] = useState("");
  const [error, setError] = useState(""), [loading, setLoading] = useState(true), [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setLoading(true); setError("");
    client.material(runId, source.documentVersionId).then((value) => {
      if (!cancelled) {setPage(value); setText(value.text);}
    }, (e) => {if (!cancelled) setError(String(e.message));}).finally(() => {if (!cancelled) setLoading(false);});
    return () => {cancelled = true;};
  }, [client, runId, source.documentVersionId, attempt]);
  async function more() {
    if (page?.nextOffset == null) return;
    setLoading(true); setError("");
    try {const value = await client.material(runId, source.documentVersionId, page.nextOffset); setText((previous) => previous + value.text); setPage(value);}
    catch (e) {setError(String((e as Error).message));}
    finally {setLoading(false);}
  }
  return <div className="prose investigation-prose">
    <h1>{page?.title || source.title || "Captured source"}</h1><p className="document-meta">Published {dateLabel(source.publishedAt)} · Captured {dateLabel(source.capturedAt)}</p>
    {safeExternalUrl(source.sourceUrl) && <a href={safeExternalUrl(source.sourceUrl)} target="_blank" rel="noreferrer">Original source <ExternalLink size={13}/></a>}
    <details className="source-details"><summary>Source version</summary><p className="hash">{source.documentVersionId}</p><p>{page?.contentHash}</p></details>
    {text && <Markdown>{text}</Markdown>}
    {loading && <p role="status">Loading source…</p>}
    {error && <p role="alert">{error} <button className="text-button" onClick={() => page ? void more() : setAttempt((v) => v+1)}>Retry source</button></p>}
    {page?.nextOffset != null && <button className="text-button" disabled={loading} onClick={() => void more()}>Read more source text</button>}
  </div>;
}

export function InvestigationContext({run, client, researchClient, onRefresh, onSource, onClose, onObject}: {
  run?: Investigation; client: DiscoveryClient; researchClient: ResearchClient;
  onRefresh: () => void; onSource: (source: ResearchMaterial) => void; onClose: () => void;
  onObject: (id: string) => void;
}) {
  const [pending, setPending] = useState(false), [error, setError] = useState("");
  const [evidence, setEvidence] = useState<EvidenceReference | null>(null);
  const [related, setRelated] = useState<{id: string; name: string}[]>([]);
  const relatedKey = JSON.stringify(run?.draft?.draft.objectRefs ?? []);
  useEffect(() => {
    let cancelled = false;
    setRelated([]);
    const refs = run?.draft?.draft.objectRefs ?? [];
    void Promise.all(refs.filter((ref) => ref.kind !== "document").slice(0, 12).map(async (ref) => {
      try {const entity = await researchClient.snapshot(ref.id); return {id: ref.id, name: entity.displayName};}
      catch {return null;}
    })).then((values) => {if (!cancelled) setRelated(values.filter((v) => v !== null));});
    return () => {cancelled = true;};
  }, [relatedKey, researchClient]);
  const selectedRun = useRef(run?.id); selectedRun.current = run?.id;
  useEffect(() => {setEvidence(null); setError("");}, [run?.id]);
  async function inspect(id: string) {
    const owner = run?.id;
    try {const value = await researchClient.evidence(id); if (selectedRun.current === owner) setEvidence(value);}
    catch (e) {if (selectedRun.current === owner) setError(String((e as Error).message));}
  }
  async function decide(id: string, hash: string, decision: "approve" | "reject") {
    setPending(true); setError("");
    try {await client.decide(id, decision, hash); onRefresh();}
    catch (e) {setError(String((e as Error).message));}
    finally {setPending(false);}
  }
  return <aside className="context-panel context-rail" aria-label="Investigation context">
    <div className="panel-heading"><h2>CONTEXT</h2><button className="icon-button" aria-label="Close context" title="Close context" onClick={onClose}><X size={16}/></button></div>
    {error && <p className="status-note" role="alert">{error}</p>}
    {evidence && <section className="context-section">
      <h3>Source-bound evidence</h3><blockquote>{evidence.quote}</blockquote><p>{evidence.scope}</p>
      <small className="hash">{evidence.id}</small>
      {evidence.source.kind === "document_version" && run?.materials.filter((m) =>
        evidence.source.kind === "document_version" && m.documentVersionId === evidence.source.versionId).map((m) =>
        <button key={m.id} className="text-button" onClick={() => onSource(m)}>Open cited source version</button>)}
      {evidence.limitations.map((text, i) => <p key={i} className="muted">{text}</p>)}
    </section>}
    <section className="context-section"><h3 className="eyebrow">SOURCES</h3>
      {run?.materials.map((m) => <div key={m.id} className="investigation-source">
        <button className="text-button" aria-label="Read captured source" onClick={() => onSource(m)}>{m.title || "Read captured source"}</button>
        {safeExternalUrl(m.sourceUrl) && <a href={safeExternalUrl(m.sourceUrl)} target="_blank" rel="noreferrer">{new URL(m.sourceUrl).hostname} <ExternalLink size={12}/></a>}
        <small>Captured {dateLabel(m.capturedAt)} · Published {dateLabel(m.publishedAt)}</small>
        {m.inheritedFromRunId && <small className="muted">Reused from an earlier investigation</small>}
        <details className="source-details"><summary>Exact version</summary><span className="hash">{m.documentVersionId}</span></details>
      </div>)}
      {!run?.materials.length && <p className="muted">No captured source versions</p>}
      {run?.draft?.draft.evidenceIds.map((id, i) => <button className="text-button" key={id} onClick={() => void inspect(id)}>Evidence {i + 1}</button>)}
    </section>
    {related.length > 0 && <section className="context-section"><h3 className="eyebrow">RELATED OBJECTS</h3>
      {related.map((o) => <button className="text-button" aria-label={`Open ${o.name} in Library`} key={o.id} onClick={() => onObject(o.id)}>{o.name}</button>)}
    </section>}
    <section className="context-section"><h3 className="eyebrow">PROPOSALS</h3>
      {run?.proposals.map((p) => <div key={p.id} className="investigation-proposal">
        <small className="muted">{p.kind.replaceAll("_", " ")}</small><h3>{p.draft.text}</h3><p>{p.draft.rationale}</p>
        {p.draft.falsification && <p><strong>Falsifier</strong> {p.draft.falsification}</p>}
        {p.draft.nextInvestigation && <p>{p.draft.nextInvestigation}</p>}
        {p.decision ? <p role="status">{p.decision.state === "kept_as_candidate" ? "Kept as candidate · not a verified fact" : p.decision.state === "rejected" ? "Rejected · history preserved" : "Approved through domain policy"}</p> : <>
          <p className="muted">{["research_connection", "tracking_source"].includes(p.kind) ? "Approval keeps a candidate, not a verified fact or active subscription." : "Approval may save a formal record through the existing review policy."}</p>
          {run.canonicalApprovalDeferred && !["research_connection", "tracking_source"].includes(p.kind) && <p className="muted">Formal approval is available after the active investigation finishes.</p>}
          <div className="investigation-actions"><button className="text-button" disabled={pending || (run.canonicalApprovalDeferred && !["research_connection", "tracking_source"].includes(p.kind))} aria-label="Approve proposal" onClick={() => void decide(p.id, p.reviewHash, "approve")}><Check size={14}/> Approve</button>
            <button className="text-button" disabled={pending} aria-label="Reject proposal" onClick={() => void decide(p.id, p.reviewHash, "reject")}><X size={14}/> Reject</button></div>
        </>}
      </div>)}
      {!run?.proposals.length && <p className="muted">No proposals saved</p>}
    </section>
  </aside>;
}
