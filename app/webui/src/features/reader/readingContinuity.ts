import { useLayoutEffect, useRef } from "react";
import type { ReaderEntry } from "../../api/workbench";

export type ReadingAnchor = { top: number; block?: string; offset?: number };
const selector = "[data-annotation-block], [data-stream-entry]";
export function readerKey(item: ReaderEntry) {
  return JSON.stringify([item.documentId, item.versionId, item.bodyHash, "source-render-v1"]);
}
export function captureAnchor(container: HTMLElement): ReadingAnchor {
  const top = container.scrollTop;
  if (top < 1) return { top: 0 };
  const bounds = container.getBoundingClientRect();
  for (const el of container.querySelectorAll<HTMLElement>(selector)) {
    const rect = el.getBoundingClientRect();
    if (rect.bottom > bounds.top && rect.top < bounds.bottom && rect.height > 0)
      return { top, block: el.dataset.annotationBlock ?? el.dataset.streamEntry, offset: rect.top - bounds.top };
  }
  return { top };
}
export function restoreAnchor(container: HTMLElement, anchor: ReadingAnchor) {
  const block = anchor.block && [...container.querySelectorAll<HTMLElement>(selector)]
    .find(el => (el.dataset.annotationBlock ?? el.dataset.streamEntry) === anchor.block);
  if (block && anchor.offset !== undefined) {
    const rect = block.getBoundingClientRect();
    const offset = Math.min(Math.max(anchor.offset, 1 - rect.height), container.clientHeight - 1);
    container.scrollTop += rect.top - container.getBoundingClientRect().top - offset;
  } else container.scrollTop = anchor.top;
}

export function useStreamAnchor(scope: string, entries: string) {
  const ref = useRef<HTMLDivElement>(null);
  const positions = useRef(new Map<string, ReadingAnchor>());
  const active = useRef(scope);
  useLayoutEffect(() => {
    const list = ref.current;
    if (!list) return;
    active.current = scope;
    restoreAnchor(list, positions.current.get(scope) ?? { top: 0 });
    positions.current.set(scope, captureAnchor(list));
  }, [scope, entries]);
  const onScroll = () => {
    if (ref.current && ref.current.clientHeight > 0)
      positions.current.set(active.current, captureAnchor(ref.current));
  };
  return { ref, onScroll };
}
