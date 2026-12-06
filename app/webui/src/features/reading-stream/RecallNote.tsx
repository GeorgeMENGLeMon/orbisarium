import { useRef, useState } from "react";
import { NotebookPen, Quote } from "lucide-react";
import { workbenchCommand } from "../../api/workbench";
import type { ReadingStreamPageRef } from "./client";

type Page = ReadingStreamPageRef & {title: string};
type Props = {active: Page; open: Page[]; onJump: (id: string, section?: string, version?: string, quote?: string) => void};
type Extract = {
  id: string; title: string; kind: "reading_extract"; creationMode: "local_excerpt"; modelUsed: false; createdAt: string;
  excerpts: (Page & {sectionId: string; heading: string; quote: string})[];
};
const storageKey = "orbisarium.reading-stream.extract-ids.v1";
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const ref = ({itemId, versionId}: Page): ReadingStreamPageRef => ({itemId, versionId});
const key = (page: Page) => JSON.stringify(ref(page));
const selectStyle = {maxWidth: "100%", display: "block", font: "inherit", color: "inherit", marginBlock: 4};

function recentIds(): string[] {
  try {
    const ids: unknown = JSON.parse(localStorage.getItem(storageKey) || "[]");
    return Array.isArray(ids) ? ids.filter((id): id is string => typeof id === "string" && uuid.test(id)) : [];
  } catch { return []; } // A blocked or cleared browser index does not affect the SQLite documents.
}

function NotePanel({active, open, onJump}: Props) {
  const [choice, choose] = useState("");
  const [ids, setIds] = useState(recentIds);
  const [doc, show] = useState<Extract | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const requestId = useRef("");
  const other = open.find(page => key(page) === choice);

  async function create() {
    if (busy || !other) return;
    setBusy(true); setError("");
    try {
      requestId.current ||= crypto.randomUUID();
      const note = await workbenchCommand<Extract>("/reading-stream/tools/note", "POST", {
        requestId: requestId.current, active: ref(active), other: ref(other),
      });
      const next = [...new Set([...ids, ...recentIds(), note.id])];
      setIds(next); show(note); choose(""); requestId.current = "";
      try { localStorage.setItem(storageKey, JSON.stringify(next)); }
      catch { setError("资料笺已保存，但浏览器无法记住它。"); }
    } catch (e) {
      const status = e && typeof e === "object" && "status" in e ? e.status : undefined;
      setError(status === 409 || status === 404 ? "所选版本已不可用，请重新核对。" :
        status === 422 ? "所选版本没有可准确定位的原文段落。" : "未能确认保存，请重试。");
    } finally { setBusy(false); }
  }

  async function reopen(id: string) {
    if (busy || !ids.includes(id)) return;
    setBusy(true); setError("");
    try { show(await workbenchCommand<Extract>("/reading-stream/notes/" + id, "GET")); }
    catch { setError("未能打开这份资料笺，请重新选择。"); }
    finally { setBusy(false); }
  }

  return <>
    <small>当前：{active.title}</small>
    <label style={{display:"block"}}>第二份资料
      <select style={selectStyle} value={choice} disabled={busy || !open.length}
        onChange={e => { choose(e.target.value); requestId.current = ""; setError(""); }}>
        <option value="">{open.length ? "选择另一份已打开的资料" : "暂无其他已打开的资料"}</option>
        {open.map(page => <option key={key(page)} value={key(page)}>{page.title} · {page.versionId}</option>)}
      </select>
    </label>
    <div className="si-save"><button type="button" disabled={busy || !other} onClick={() => void create()}>
      <NotebookPen size={14} aria-hidden="true"/>新建资料笺</button><small>本地原文摘录 · 未调用模型</small></div>
    {ids.length > 0 && <label style={{display:"block"}}>已存资料笺
      <select style={selectStyle} value={doc?.id ?? ""} disabled={busy} onChange={e => void reopen(e.target.value)}>
        <option value="" disabled>选择资料笺</option>
        {ids.map((id, i) => <option key={id} value={id}>资料笺 {i + 1}{i === ids.length - 1 ? "（最近）" : ""}</option>).reverse()}
      </select>
    </label>}
    {busy && <small role="status">处理中…</small>}
    {error && <p role="alert">{error}</p>}
    {doc && <article className="ion-note-result" aria-label={doc.title}>
      <h3><NotebookPen size={15} aria-hidden="true"/>{doc.title}</h3>
      {doc.excerpts.map(e => <button type="button" className="si-citation" key={key(e)}
        onClick={() => onJump(e.itemId, e.sectionId, e.versionId, e.quote)}>
        <Quote size={14} aria-hidden="true"/><span><b>{e.title} · {e.heading}</b><q>{e.quote}</q></span>
      </button>)}
    </article>}
  </>;
}

export default function RecallNote({active, open, onJump}: Props) {
  const others = [...new Map(open.filter(p => key(p) !== key(active)).map(p => [key(p), p])).values()];
  return <details className="si-related"><summary>整理成资料笺</summary>
    <NotePanel key={JSON.stringify([key(active), ...others.map(key)])} active={active} open={others} onJump={onJump}/>
  </details>;
}
