import type { Timeline } from "../../api/workbench";

// Only append an old tail when the new page overlaps it; offset is server-relative.
export function joinHead(old: Timeline, next: Timeline): Timeline {
  const end = old.items.findIndex(i => i.id === next.items.at(-1)?.id);
  if (end < 0 || next.nextOffset === null) return next;
  const seen = new Set(next.items.map(i => i.id));
  const tail = old.items.slice(end+1).filter(i => !seen.has(i.id));
  const offset = next.nextOffset + tail.length;
  return {...next,items:[...next.items,...tail],nextOffset:offset < next.total ? offset : null};
}
