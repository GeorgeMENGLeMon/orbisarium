import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { FilePenLine, FileText, RotateCcw, Save } from "lucide-react";
import { RequestError, workbenchCommand } from "../../api/workbench";
import type { StreamItem } from "./client";
import "./EditorialEditor.css";

type Sections = StreamItem["sections"];
type Copy = {itemId:string; versionId:string; revision:number; sections:Sections};
type Props = {
  item: StreamItem;
  publishedSection?: string;
  children: ReactNode;
  renderSectionAction?: (section: Sections[number]) => ReactNode;
};
type Working = {
  phase: "ready";
  saved: Copy;
  draft: Sections;
  operation?: "save" | "reload";
  conflict?: boolean;
  error?: string;
};
type Snapshot = {phase:"loading"} | {phase:"failed"; error:string} | Working;

// Only unfinished copies survive Reader navigation; this store is never serialized.
const pendingCopies = new Map<string, ReturnType<typeof createDraft>>();
function warnBeforeUnload(event:BeforeUnloadEvent) { event.preventDefault(); event.returnValue = ""; }

function sameSections(first:Sections, second:Sections) {
  return first.length === second.length && first.every((s,i) =>
    s.id === second[i].id && s.heading === second[i].heading && s.body === second[i].body);
}

function validate(copy:Copy, item:StreamItem) {
  if (copy?.itemId !== item.id || copy.versionId !== item.versionId || !Number.isSafeInteger(copy.revision) ||
      copy.revision < 0 || !Array.isArray(copy.sections) || copy.sections.length !== item.sections.length ||
      copy.sections.some((s,i) => s?.id !== item.sections[i].id || typeof s.heading !== "string" || typeof s.body !== "string"))
    throw new Error("收到的稿件与当前文章版本不符。");
  return copy;
}

function createDraft(key:string, item:StreamItem) {
  const identity = {itemId:item.id, versionId:item.versionId};
  const listeners = new Set<() => void>();
  let snapshot: Snapshot = {phase:"loading"};
  let reading = false;

  function update(next:Snapshot) {
    snapshot = next;
    if (next.phase === "ready" && (next.operation || !sameSections(next.saved.sections, next.draft))) {
      pendingCopies.set(key, store);
    } else if (pendingCopies.get(key) === store) {
      pendingCopies.delete(key);
    }
    if (pendingCopies.size) window.addEventListener("beforeunload", warnBeforeUnload);
    else window.removeEventListener("beforeunload", warnBeforeUnload);
    listeners.forEach(listener => listener());
  }

  function accept(copy:Copy) {
    update({phase:"ready", saved:copy, draft:copy.sections});
  }

  const store = {
    getSnapshot: () => snapshot,
    subscribe(listener:() => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    async read(reload = false) {
      const prior = snapshot;
      if (reading || (prior.phase === "ready" && (!reload || !prior.conflict || prior.operation))) return;
      reading = true;
      update(prior.phase === "ready" ? {...prior, operation:"reload", error:undefined} : {phase:"loading"});
      try {
        accept(validate(await workbenchCommand<Copy>("/reading-stream/editorial/read", "POST", identity), item));
      } catch (e) {
        const error = e instanceof Error ? e.message : "无法读取本地稿。";
        update(prior.phase === "ready" ? {...prior, operation:undefined, error} : {phase:"failed", error});
      } finally {
        reading = false;
      }
    },
    edit(id:string, field:"heading"|"body", value:string) {
      const prior = snapshot;
      if (prior.phase !== "ready" || prior.operation) return;
      const draft = prior.draft.map(s => s.id === id ? {...s,[field]:value} : s);
      update({...prior, draft, error:prior.conflict ? prior.error : undefined});
    },
    discard() {
      const prior = snapshot;
      if (prior.phase === "ready" && !prior.conflict && !prior.operation) accept(prior.saved);
    },
    async save() {
      const prior = snapshot;
      if (prior.phase !== "ready" || prior.operation || prior.conflict || sameSections(prior.saved.sections, prior.draft) ||
          prior.draft.some(s => !s.heading.trim() || !s.body.trim())) return;
      update({...prior, operation:"save", error:undefined});
      try {
        // Full working copies can exceed the browser's keepalive quota.
        const copy = validate(await workbenchCommand<Copy>("/reading-stream/editorial/save", "POST",
          {...identity, baseRevision:prior.saved.revision, sections:prior.draft}, undefined, false), item);
        if (copy.revision !== prior.saved.revision + 1 || !sameSections(copy.sections, prior.draft))
          throw new Error("保存结果与当前修改不符，已保留编辑内容。");
        accept(copy);
      } catch (e) {
        update({...prior, conflict:e instanceof RequestError && e.status === 409,
          error:e instanceof Error ? e.message : "无法保存本地稿。"});
      }
    },
  };
  return store;
}

export function EditorialEditor(props:Props) {
  const {item, children, publishedSection} = props;
  if (!((item.kind === "report" || item.kind === "idea") && item.id === "editorial-" + item.kind &&
      item.publisher === "Orbisarium" && item.url === null)) return <>{children}</>;
  const copyKey = JSON.stringify([item.id,item.versionId]);
  return <LocalCopy key={JSON.stringify([copyKey,publishedSection])} {...props} copyKey={copyKey}/>;
}

function LocalCopy({item, children, publishedSection, renderSectionAction, copyKey}:Props & {copyKey:string}) {
  const [published, setPublished] = useState(!!publishedSection);
  const [store] = useState(() => pendingCopies.get(copyKey) ?? createDraft(copyKey, item));
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot);
  useEffect(() => {
    if (!published && store.getSnapshot().phase === "loading") void store.read();
  }, [published,store]);

  const working = state.phase === "ready" ? state : null;
  const draft = working?.draft ?? item.sections;
  const disabled = !working || !!working.operation;
  const dirty = !!working && !sameSections(working.saved.sections, draft);
  const invalid = dirty && draft.some(s => !s.heading.trim() || !s.body.trim());
  const status = published ? "发布版" : state.phase === "loading" ? "正在读取本地稿…" :
    state.phase === "failed" ? "本地稿未载入" : working?.operation === "save" ? "正在保存…" :
    working?.operation === "reload" ? "正在载入新版…" : invalid ? "标题和正文不能为空" :
    dirty ? "未保存" : working?.saved.revision ? `本地稿 · 第 ${working.saved.revision} 版` : "本地稿";

  return <div className="rs-editorial">
    <div className="rs-ed-tools">
      <span role="status">{status}</span>
      {!published && <button className="rs-ed-save" type="button" disabled={disabled || !!working?.conflict || !dirty || invalid}
        onClick={() => void store.save()}><Save size={15}/>保存本地稿</button>}
      <button type="button" onClick={() => setPublished(value => !value)}>
        {published ? <><FilePenLine size={15}/>返回本地稿</> : <><FileText size={15}/>查看发布版</>}
      </button>
      {!published && dirty && !working?.conflict && <button type="button" disabled={disabled} onClick={store.discard}>放弃修改</button>}
    </div>
    {published ? children : <>
      {"error" in state && state.error && <p role="alert">{state.error}</p>}
      {state.phase === "failed" && <button className="rs-ed-recovery" type="button"
        onClick={() => void store.read()}><RotateCcw size={15}/>重试读取本地稿</button>}
      {working?.conflict && <button className="rs-ed-recovery" type="button" disabled={disabled}
        onClick={() => void store.read(true)}><RotateCcw size={15}/>放弃当前修改并载入新版</button>}
      <div className="rs-body rs-ed-body" aria-busy={state.phase === "loading"}>
        {draft.map((section,index) => <section key={section.id} id={section.id} data-testid={`stream-section-${section.id}`}>
          <header>
            <h2><textarea className="rs-ed-heading" aria-label={`第 ${index+1} 节标题`} rows={1}
              value={section.heading} disabled={disabled} onChange={e => store.edit(section.id,"heading",e.currentTarget.value)}/></h2>
            {renderSectionAction?.(item.sections[index])}
          </header>
          <textarea className="rs-ed-text" aria-label={`第 ${index+1} 节正文`} rows={3}
            value={section.body} disabled={disabled} onChange={e => store.edit(section.id,"body",e.currentTarget.value)}/>
        </section>)}
      </div>
    </>}
  </div>;
}
