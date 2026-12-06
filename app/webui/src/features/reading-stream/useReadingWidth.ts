import { useLayoutEffect, useState, type RefObject } from "react";

// Leave room for side margins; grow only after a whole step plus a spare margin.
export function readingWidth(available: number, previous: number) {
  const limit = Math.max(160, Math.min(704, available - 40));
  if (previous <= limit && (previous === 704 || available - 40 < previous + 96)) return previous;
  return limit < 256 ? limit : Math.min(704, Math.floor(limit / 64) * 64);
}

export function useReadingWidth(reader: RefObject<HTMLElement | null>) {
  const [width, setWidth] = useState(704);
  useLayoutEffect(() => {
    if (!reader.current) return;
    const observer = new ResizeObserver(entries => {
      const available = entries[0].contentRect.width;
      if (available > 0) setWidth(previous => readingWidth(available, previous));
    });
    observer.observe(reader.current);
    return () => observer.disconnect();
  }, [reader]);
  return width;
}
