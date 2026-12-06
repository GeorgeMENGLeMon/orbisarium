import { useEffect, useId, useRef, useState } from "react";
import { Bookmark, Check, ChevronDown, CircleDot, LayoutGrid, Layers3, ListFilter, X } from "lucide-react";
import type { StreamItem } from "./client";

export type StreamScope = "all" | "unread" | "saved";
export type StreamKind = "all" | StreamItem["kind"];
export const scopeNames = {all:"全部文章", unread:"未读", saved:"我的收藏"};
const scopes = {all:Layers3, unread:CircleDot, saved:Bookmark};
export const kindNames = {all:"不限类型", original:"原文", paper:"论文", report:"Report", idea:"Idea"};

export default function StreamViews({scope, kind, onChange, placement="header", title}: {
  scope:StreamScope; kind:StreamKind; onChange:(scope:StreamScope,kind:StreamKind)=>void;
  placement?:"header"|"dock";
  title?:string;
}) {
  const [open,setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    root.current?.querySelector<HTMLButtonElement>('[role="dialog"] [aria-pressed="true"]')?.focus({preventScroll:true});
    const outside = (e:PointerEvent) => {if (!root.current?.contains(e.target as Node)) setOpen(false);};
    const key = (e:KeyboardEvent) => {
      if (e.key === "Escape") {e.preventDefault(); setOpen(false); trigger.current?.focus({preventScroll:true});}
    };
    document.addEventListener("pointerdown",outside);
    window.addEventListener("keydown",key);
    return () => {document.removeEventListener("pointerdown",outside); window.removeEventListener("keydown",key);};
  }, [open]);
  function choose(s:StreamScope,k:StreamKind) {
    setOpen(false); trigger.current?.focus({preventScroll:true}); onChange(s,k);
  }
  return <div ref={root} className={"rs-views rs-views-"+placement} onBlur={e => {
    if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) setOpen(false);
  }}>
    <button ref={trigger} type="button" aria-label="切换阅读视图" title="阅读视图" aria-haspopup="dialog"
      aria-expanded={open} aria-controls={open?id:undefined} data-filtered={scope!=="all"||kind!=="all"}
      className={placement==="dock"?"rs-tool rs-views-trigger":"rs-views-trigger"}
      onClick={()=>setOpen(v=>!v)}>
      {placement==="dock"?<LayoutGrid/>:title?<><span className="rs-feed-title">{title}</span><ChevronDown size={14}/></>:<><ListFilter size={16}/><span>视图</span><ChevronDown size={12}/></>}
    </button>
    {open && <div id={id} role="dialog" aria-label="阅读视图" className="rs-views-pop">
      <header><strong>阅读视图</strong><button type="button" aria-label="关闭阅读视图" onClick={()=>{setOpen(false);trigger.current?.focus();}}><X size={16}/></button></header>
      <div className="rs-view-caption" id={id+"-scope"}>阅读状态</div>
      <div className="rs-view-scopes" role="group" aria-labelledby={id+"-scope"}>{(Object.keys(scopes) as StreamScope[]).map(s=>{
        const Icon=scopes[s];return <button type="button" key={s} aria-pressed={scope===s} onClick={()=>choose(s,kind)}>
          <Icon size={17}/><span>{s==="all"?"不限状态":scopeNames[s]}</span>{scope===s&&<Check size={15}/>}</button>;
      })}</div>
      <div className="rs-view-caption" id={id+"-kind"}>内容类型</div>
      <div className="rs-view-kinds" role="group" aria-labelledby={id+"-kind"}>{(Object.keys(kindNames) as StreamKind[]).map(k=>
        <button key={k} type="button" aria-pressed={kind===k} onClick={()=>choose(scope,k)}>{kindNames[k]}</button>)}</div>
    </div>}
  </div>;
}
