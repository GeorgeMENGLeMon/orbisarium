import { useLayoutEffect, useRef, type ReactNode } from "react";
import { Pin, PinOff, X } from "lucide-react";
import type { ReadingStreamPageRef } from "./client";

export const versionKey = (ref: ReadingStreamPageRef) => JSON.stringify([ref.itemId, ref.versionId]);
type Page = ReadingStreamPageRef & {title: string; icon: ReactNode; pinned: boolean};

export default function ReadingTabs({pages, active, onSelect, onClose, onPin}: {
  pages: Page[]; active?: ReadingStreamPageRef; onSelect: (page: Page) => void; onClose: (page: Page) => void;
  onPin: (page: Page) => void;
}) {
  const rail = useRef<HTMLDivElement>(null);
  const key = active && versionKey(active);
  const activeIndex = pages.findIndex(page => versionKey(page) === key);
  useLayoutEffect(() => {
    const bar = rail.current;
    const current = bar?.querySelector<HTMLElement>('[data-selected="true"]');
    if (!bar || !current) return;
    function reveal() {
      const bounds = bar!.getBoundingClientRect(), page = current!.getBoundingClientRect();
      if (page.left < bounds.left) bar!.scrollLeft += page.left - bounds.left;
      else if (page.right > bounds.right) bar!.scrollLeft += page.right - bounds.right;
    }
    reveal();
    if (typeof ResizeObserver === "undefined") return;
    const resize = new ResizeObserver(reveal);
    resize.observe(bar);
    resize.observe(current);
    return () => resize.disconnect();
  }, [key,activeIndex,pages.length]);
  function focusAt(index: number) {
    const dest = pages[index];
    if (!dest) return;
    rail.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[index]?.focus();
    onSelect(dest);
  }
  return <div className="rs-tabs" data-single={pages.length === 1} ref={rail} role="tablist" aria-label="打开的文章">
    {pages.map((page,index) => {
      const selected = key === versionKey(page);
      const label = page.title + "（" + page.versionId + "）";
      const pin = `${page.pinned ? "取消固定" : "固定"}标签：${page.title}`;
      return <div className="rs-tab" key={versionKey(page)} data-selected={selected} data-pinned={page.pinned} role="presentation">
        <button type="button" role="tab" aria-selected={selected} aria-label={label} title={label}
          aria-controls="rs-reader-page" tabIndex={selected || (!active && index === 0) ? 0 : -1}
          onClick={() => onSelect(page)} onKeyDown={e => {
            const at = e.key === "ArrowRight" ? (index+1)%pages.length : e.key === "ArrowLeft" ? (index+pages.length-1)%pages.length
              : e.key === "Home" ? 0 : e.key === "End" ? pages.length-1 : undefined;
            if (at !== undefined) {e.preventDefault(); focusAt(at);}
            else if (e.key === "Delete" && pages.length > 1 && !page.pinned) {
              e.preventDefault(); rail.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[index ? index-1 : 1]?.focus(); onClose(page);
            }
          }}>{page.icon}{!page.pinned && <span className="rs-tab-title">{page.title}</span>}</button>
        <button type="button" className="rs-tab-pin" title={pin} aria-label={pin} onClick={event => {
          const button = event.currentTarget;
          if (document.activeElement === button) requestAnimationFrame(() => button.focus({preventScroll:true}));
          onPin(page);
        }}>
          {page.pinned ? <PinOff size={15}/> : <Pin size={15}/>}</button>
        {pages.length > 1 && !page.pinned && <button type="button" className="rs-tab-close" title={"关闭版本：" + label}
          aria-label={"关闭版本：" + label} onClick={() => onClose(page)}><X size={13}/></button>}
      </div>;
    })}
  </div>;
}
