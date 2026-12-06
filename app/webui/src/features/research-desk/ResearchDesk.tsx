import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Bookmark, BookOpen, Download, NotebookPen, X } from "lucide-react";
import type { Entry, ReaderEntry, Timeline, WorkbenchClient } from "../../api/workbench";
import { SourceMarkup } from "../reader/SourceMarkup";
import { attachCitation, citationFor, exportNote, type NoteDraft, type ResearchNote } from "./noteModel";
import { getNote, getVersion, listNotes, saveNote, type ExactSource } from "./service";

type Props = {client: WorkbenchClient; article: ReaderEntry | null; enabled: boolean; zh: boolean;
  onSelect: (id: string) => void; onClose: () => void};
export function ResearchDesk({client,article,enabled,zh,onSelect,onClose}: Props) {
  const t = (en: string, cn: string) => zh ? cn : en;
  const dialog = useRef<HTMLDialogElement>(null);
  const [page, setPage] = useState<Timeline | null>(null);
  const [saved, setSaved] = useState<Timeline | null>(null);
  const [notes, setNotes] = useState<ResearchNote[]>([]);
  const [note, setNote] = useState<ResearchNote | null>(null);
  const [draft, setDraft] = useState<NoteDraft | null>(null);
  const [source, setSource] = useState<ExactSource | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const command = useRef({key:"", id:""});
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    let live = true;
    const fail = (err: Error) => {if (live) setError(err.message);};
    client.timeline(new URLSearchParams({view:"all"})).then(v => live && setPage(v)).catch(fail);
    client.timeline(new URLSearchParams({view:"saved"})).then(v => live && setSaved(v)).catch(fail);
    if (enabled) listNotes().then(v => live && setNotes(v.items)).catch(fail);
    const link = new URLSearchParams(location.search);
    if (enabled && link.get("note")) getNote(link.get("note")!).then(v => live && setNote(v)).catch(fail);
    else if (enabled && link.get("source")) {
      const version = link.get("version"), representationId = link.get("representation"), representationHash = link.get("representationHash");
      if (!version || !representationId || !representationHash) setError("No exact representation recorded");
      else getVersion(link.get("source")!,version,{representationId,representationHash}).then(v => live && setSource(v)).catch(fail);
    }
    return () => {live = false; el.close();};
  }, [client, enabled]);
  useEffect(() => {
    if (!draft) return;
    const guard = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [draft]);
  async function act(fn: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setError("");
    try {await fn();} catch (err) {setError(err instanceof Error ? err.message : String(err));}
    finally {setBusy(false);}
  }
  function close() {
    if (!busy && (!draft || window.confirm(t("Discard unsaved edits?", "放弃未保存的修改？")))) onClose();
  }
  async function citation() {
    if (!article) throw new Error("No readable source");
    const exact = await getVersion(article.id, article.versionId);
    if (!exact.bodyHash || exact.bodyHash !== article.bodyHash || exact.contentHash !== article.contentHash)
      throw new Error("Reader version changed; reopen before citing");
    return citationFor(exact);
  }
  async function more(data: Timeline, view: string, update: (v: Timeline) => void) {
    const next = await client.timeline(new URLSearchParams({view, offset: String(data.nextOffset)}));
    const seen = new Set(data.items.map(i => i.id));
    update({...next, items:[...data.items,...next.items.filter(i => !seen.has(i.id))]});
  }
  const list = (rows: Entry[], data: Timeline | null, view: string, update: (v: Timeline) => void) => <>
    {rows.map(i => <button key={i.id} className="desk-row" onClick={() => {onClose(); onSelect(i.id);}}>{i.title}</button>)}
    {!rows.length && <p className="muted">{data ? t("None in loaded items", "已加载的资料中暂无记录") : t("Loading…","加载中…")}</p>}
    {data && data.nextOffset !== null && <button disabled={busy} onClick={() => void act(() => more(data,view,update))}>{t("Load more","加载更多")}</button>}
  </>;
  return <dialog ref={dialog} className="research-desk" aria-label={t("Continue my research","继续我的研究")}
    onCancel={e => {e.preventDefault();close();}}>
    <header><h2>{t("Continue my research","继续我的研究")}</h2><button className="icon-button" aria-label={t("Close","关闭")} disabled={busy} onClick={close}><X size={18}/></button></header>
    {error && <p role="alert">{error}</p>}
    {source ? <><button onClick={() => setSource(null)}><ArrowLeft size={15}/>{note ? t("Back to note","返回研究笺") : t("Research desk","研究列表")}</button>
      <h3>{source.title}</h3><small>{source.versionId} · {source.representationId}</small>
      <article className="prose"><SourceMarkup body={source.body} title={source.title} sourceUrl={source.sourceUrl}/></article></>
    : draft ? <form onSubmit={e => {e.preventDefault(); void act(async () => {
      const key = JSON.stringify(draft);
      if (key !== command.current.key) command.current = {key, id:crypto.randomUUID()};
      const result = await saveNote(draft,command.current.id);
      setNotes(prev => [result,...prev.filter(n => n.id !== result.id)]); setNote(result); setDraft(null);
    });}}>
      <label>{t("Title","标题")}<input required maxLength={200} disabled={busy} value={draft.title} onChange={e => setDraft({...draft,title:e.target.value})}/></label>
      <label>{t("Private reading note","私人研究笺")}<textarea autoFocus required maxLength={30000} disabled={busy} value={draft.text} onChange={e => setDraft({...draft,text:e.target.value})}/></label>
      {draft.sources.map(s => <small key={s.eventId+s.versionId+s.representationId}>{s.title} · {s.versionId}</small>)}
      <footer><button type="submit" disabled={busy || !draft.title.trim() || !draft.text.trim()}>{t("Save revision","保存版本")}</button>
      <button type="button" disabled={busy} onClick={() => {if (window.confirm(t("Discard unsaved edits?","放弃未保存的修改？"))) setDraft(null);}}>{t("Cancel","取消")}</button>
      {article && <button type="button" disabled={busy} onClick={() => void act(async () => setDraft({...draft,sources:attachCitation(draft.sources,await citation())}))}>{t("Cite current article","引用当前文章")}</button>}
      {draft.noteId && error.includes("base revision conflict") && <button type="button" onClick={() => {setDraft({...draft,noteId:null,baseRevision:0});setError("");}}>{t("Keep edits as separate draft","将修改另存为新草稿")}</button>}</footer>
    </form> : note ? <><button onClick={() => setNote(null)}><ArrowLeft size={15}/>{t("Research desk","研究列表")}</button>
      <h3>{note.title}</h3><small>{t("Private draft","私人草稿")} · v{note.revision}</small><p className="desk-text">{note.text}</p>
      {note.sources.map(s => <button disabled={busy} key={s.eventId+s.versionId+s.representationId} className="desk-row"
        onClick={() => void act(async () => setSource(await getVersion(s.eventId,s.versionId,s)))}>{s.title} · {s.versionId}</button>)}
      <footer><button disabled={busy} onClick={() => setDraft({noteId:note.id,baseRevision:note.revision,title:note.title,text:note.text,sources:[...note.sources]})}>{t("Edit note","编辑研究笺")}</button>
      <button onClick={() => {const url=URL.createObjectURL(new Blob([exportNote(note)],{type:"text/markdown"})); const a=document.createElement("a"); a.href=url;a.download=note.id+".md";a.click();setTimeout(() => URL.revokeObjectURL(url),1000);}}><Download size={14}/>Markdown</button></footer></>
    : <><h3><BookOpen size={16}/>{t("Reading positions","阅读到这里")}</h3>{list(page?.items.filter(i=>i.state.position>0) ?? [],page,"all",setPage)}
      <h3><Bookmark size={16}/>{t("Saved articles","已保存文章")}</h3>{list(saved?.items ?? [],saved,"saved",setSaved)}
      {enabled && <><h3><NotebookPen size={16}/>{t("Private notes","私人研究笺")}</h3>
        {notes.map(n => <button disabled={busy} className="desk-row" key={n.id} onClick={() => void act(async () => setNote(await getNote(n.id)))}>{n.title} · v{n.revision}</button>)}
        <button disabled={busy || article?.bodyStatus !== "available"} onClick={() => void act(async () => {
          const ref = await citation(); setDraft({noteId:null,baseRevision:0,title:article!.title,text:"",sources:[ref]});
        })}>{t("Write note on current article","为当前文章写研究笺")}</button></>}</>}
  </dialog>;
}
