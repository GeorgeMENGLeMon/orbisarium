import { useEffect, useRef, useState } from "react";

export const paneBounds = {list:[220,360], agent:[300,520], inspector:[240,420]} as const;
export type PaneKind = keyof typeof paneBounds;
const defaults = {list:280,agent:340,inspector:280};
const clamp = (value:number,min:number,max:number) => Math.max(min,Math.min(max,value));

export function usePaneSizes() {
  const [viewport,setViewport] = useState(window.innerWidth);
  const [sizes,setSizes] = useState(() => Object.fromEntries(Object.entries(defaults).map(([key,value]) => {
    const stored = Number(localStorage.getItem("orbisarium.pane."+key));
    const [min,max] = paneBounds[key as PaneKind];
    return [key, Number.isFinite(stored) && stored >= min && stored <= max ? stored : value];
  })) as Record<PaneKind,number>);
  useEffect(() => {
    const resize = () => setViewport(window.innerWidth);
    window.addEventListener("resize",resize);
    return () => window.removeEventListener("resize",resize);
  },[]);
  function change(kind:PaneKind,value:number) {
    setSizes(previous => ({...previous,[kind]:value}));
    localStorage.setItem("orbisarium.pane."+kind,String(value));
  }
  return {sizes,viewport,change};
}

export default function PaneResize({label,controls,value,min,max,edge,onChange}: {
  label:string; controls:string; value:number; min:number; max:number;
  edge:"left"|"right"; onChange:(value:number)=>void;
}) {
  const drag = useRef<{id:number;x:number;size:number;scale:number}|null>(null);
  const direction = edge === "right" ? 1 : -1;
  return <div className="rs-pane-resize" data-edge={edge} role="separator" tabIndex={0}
    aria-label={label} aria-controls={controls} aria-orientation="vertical"
    aria-valuemin={min} aria-valuemax={max} aria-valuenow={Math.round(value)} aria-valuetext={`${Math.round(value)} px`}
    onPointerDown={event => {
      if (event.button !== 0) return;
      event.preventDefault(); event.currentTarget.focus();
      const scale = event.currentTarget.getBoundingClientRect().height / event.currentTarget.offsetHeight || 1;
      drag.current={id:event.pointerId,x:event.clientX,size:value,scale};
      event.currentTarget.setPointerCapture(event.pointerId);
    }} onPointerMove={event => {
      if (drag.current?.id !== event.pointerId) return;
      onChange(clamp(drag.current.size+(event.clientX-drag.current.x)/drag.current.scale*direction,min,max));
    }} onPointerUp={event => {
      if (drag.current?.id !== event.pointerId) return;
      drag.current=null; event.currentTarget.releasePointerCapture(event.pointerId);
    }} onLostPointerCapture={() => {drag.current=null;}}
    onKeyDown={event => {
      if (!["ArrowLeft","ArrowRight","Home","End"].includes(event.key)) return;
      event.preventDefault();
      const next=event.key==="Home" ? min : event.key==="End" ? max
        : value+(event.key==="ArrowRight" ? 1 : -1)*direction*(event.shiftKey ? 32 : 8);
      onChange(clamp(next,min,max));
    }}/>;
}
