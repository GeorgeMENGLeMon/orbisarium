import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowLeft, BookOpen, FileSearch } from "lucide-react";
import { createReaderHandoff, getReaderHandoff, type ReaderCitation, type ReaderHandoff } from "../../api/discovery";
import { RequestError, type ReaderEntry, type WorkbenchClient } from "../../api/workbench";
import { SourceMarkup } from "./SourceMarkup";

function failure(error: unknown, missing: string) {
  if (error instanceof RequestError) {
    if (error.status === 404) return missing + "（404）";
    if (error.status === 409) return "材料、版本或引文已变化（409）：" + error.message;
    if (error.status === 410) return "保存的材料已移除（410）：" + error.message;
  }
  return error instanceof Error ? error.message : String(error);
}

export function StartReaderHandoff({entry, onCreated}: {entry: ReaderEntry; onCreated: (run: ReaderHandoff) => void}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const live = useRef(false);
  useLayoutEffect(() => {live.current = true; return () => {live.current = false;};}, []);
  async function start() {
    setPending(true); setError("");
    try {
      const run = await createReaderHandoff(entry.versionId);
      if (live.current) onCreated(run);
    } catch (e) {
      if (live.current) setError(failure(e, "交接入口或指定版本不存在"));
    } finally { if (live.current) setPending(false); }
  }
  return <>
    <button type="button" className="command-button" data-testid="reader-handoff-start" disabled={pending} onClick={() => void start()}>
      <FileSearch size={15}/>{pending ? "正在准备材料…" : "准备研究材料"}
    </button>
    {error && <p className="status-note" role="alert">{error}</p>}
  </>;
}

function CitationSource({client, citation, runId}: {client: WorkbenchClient; citation: ReaderCitation; runId: string}) {
  const [entry, setEntry] = useState<ReaderEntry | null>(null);
  const [error, setError] = useState("");
  const root = useRef<HTMLElement>(null);
  useEffect(() => {
    let live = true;
    async function load() {
      const source = await client.reader(citation.eventId);
      if (source.id !== citation.eventId || source.documentId !== citation.documentId || source.versionId !== citation.versionId)
        throw new Error("引文版本与保存记录不符，未打开其他版本。");
      if (source.bodyStatus !== "available" || !source.body?.includes(citation.quote))
        throw new Error("指定版本中无法定位这条引文。");
      // The receipt endpoint also verifies the stored representation and original bytes.
      await getReaderHandoff(runId).catch(e => {throw new Error(failure(e, "交接记录不存在"));});
      if (live) setEntry(source);
    }
    void load().catch(e => {if (live) setError(failure(e, "引文原文不存在"));});
    return () => {live = false;};
  }, [citation, client, runId]);
  useLayoutEffect(() => {
    const mark = root.current?.querySelector("mark[data-testid='reader-handoff-quote']");
    if (mark instanceof HTMLElement) {
      mark.tabIndex = -1;
      mark.focus({preventScroll: true});
      mark.scrollIntoView?.({block: "center"});
    }
  }, [entry]);
  return <article ref={root} className="reader-scroll" aria-label="引文原文" data-reader-version={entry?.versionId}
    data-event-id={entry?.id} data-document-id={entry?.documentId}>
    {error ? <p role="alert" className="status-note">{error}</p> : !entry ? <p className="empty-state">正在打开引文原文…</p> :
      <div className="reader-document"><h1>{entry.title}</h1>
        <div className="document-meta">{entry.sourceLabel}</div><div className="document-rule"/>
        <div className="prose"><SourceMarkup body={entry.body} title={entry.title} sourceUrl={entry.sourceUrl}
          citationQuote={citation.quote} metadata={{publishedAt:entry.publishedAt, author:entry.author}}/></div>
      </div>}
  </article>;
}

export function ReaderHandoffView({id, initial, client, onReturn}: {
  id: string; initial: ReaderHandoff | null; client: WorkbenchClient; onReturn: (run: ReaderHandoff | null) => void;
}) {
  const [run, setRun] = useState(initial);
  const [error, setError] = useState("");
  const [citation, setCitation] = useState<ReaderCitation | null>(null);
  useEffect(() => {
    if (initial) return;
    let live = true;
    getReaderHandoff(id).then(data => {if (live) setRun(data);},
      e => {if (live) setError(failure(e, "交接记录不存在"));});
    return () => {live = false;};
  }, [id, initial]);
  return <>
    <header className="reader-toolbar"><div className="breadcrumb">
      <button className="text-button" data-testid="reader-handoff-return" onClick={() => onReturn(run)}>
        <ArrowLeft size={16}/>返回原文章</button>
    </div>{citation && <button className="text-button" data-testid="reader-handoff-materials" onClick={() => setCitation(null)}>
      <FileSearch size={15}/>返回材料</button>}</header>
    {citation ? <CitationSource client={client} citation={citation} runId={id}/> :
      <article className="reader-scroll" aria-label="研究材料" data-run-id={id}>
        <div className="reader-document">
          {error ? <p role="alert" className="status-note">{error}</p> : !run ? <p role="status">正在读取交接记录…</p> : <>
            <h1 data-testid="reader-handoff-status">材料已就绪 · 未运行模型</h1>
            <h2 className="section-label">人工预置引文</h2>
            {run.citations.map((item, i) => <button key={i} className="reader-evidence" data-testid="reader-handoff-citation"
              data-event-id={item.eventId} data-document-id={item.documentId} data-version-id={item.versionId}
              onClick={() => setCitation(item)}><BookOpen size={17}/><span><strong>{item.title}</strong><small>{item.quote}</small></span></button>)}
          </>}
        </div>
      </article>}
  </>;
}
