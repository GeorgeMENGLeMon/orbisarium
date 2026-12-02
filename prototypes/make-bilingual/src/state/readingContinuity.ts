import { createContext, useCallback, useContext } from 'react'

type Marker = 'data-stream-item' | 'data-reader-block'

export type ScrollPosition = {
  top: number
  anchor?: { id: string; offset: number }
}

export type ReadingContinuity = {
  stream?: ScrollPosition
  scanStreams?: Partial<Record<'timeline' | 'continue', ScrollPosition>>
  articles: Map<string, ScrollPosition>
}

export const ReadingContinuityContext = createContext<ReadingContinuity | undefined>(undefined)
export const useReadingContinuity = () => useContext(ReadingContinuityContext)

function viewportTop(container: HTMLElement) {
  return container.getBoundingClientRect().top + container.clientTop
}

export function capturePosition(container: HTMLElement, marker: Marker): ScrollPosition {
  const top = container.scrollTop
  if (top <= 1) return { top: 0 }
  const start = viewportTop(container)
  for (const block of container.querySelectorAll(`[${marker}]`)) {
    const rect = block.getBoundingClientRect()
    if (rect.bottom > start && rect.top < start + container.clientHeight && rect.height > 0) {
      return { top, anchor: { id: block.getAttribute(marker)!, offset: rect.top - start } }
    }
  }
  return { top }
}

export function restorePosition(container: HTMLElement, marker: Marker, position: ScrollPosition) {
  const anchor = position.anchor
  const block = anchor && [...container.querySelectorAll(`[${marker}]`)]
    .find(node => node.getAttribute(marker) === anchor.id)
  if (!anchor || !block) {
    container.scrollTop = position.top
    return
  }
  const rect = block.getBoundingClientRect()
  // Reflow can make the old offset fall outside the block or the viewport.
  const offset = Math.min(Math.max(anchor.offset, 1 - rect.height), container.clientHeight - 1)
  const delta = rect.top - viewportTop(container) - offset
  if (Math.abs(delta) >= 0.5) container.scrollTop += delta
}

export function useReaderPosition(key: string | undefined) {
  const session = useReadingContinuity()
  return useCallback((article: HTMLElement | null) => {
    if (!session || !key || !article) return
    // A keyed article attaches and detaches in the commit, before the new article paints.
    restorePosition(article, 'data-reader-block', session.articles.get(key) ?? { top: 0 })
    return () => {
      if (article.isConnected) session.articles.set(key, capturePosition(article, 'data-reader-block'))
    }
  }, [session, key])
}
