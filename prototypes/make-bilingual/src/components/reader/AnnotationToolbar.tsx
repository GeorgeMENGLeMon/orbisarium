import { useI18n } from '../../i18n/I18n'
import { useEffect, useRef, useState } from 'react'
import { useAppState } from '../../state/AppState'
import type { Annotation } from '../../state/AppState'
import { IconCopy, IconHighlight, IconNote } from '../shell/Icons'

interface ToolbarPos {
  top: number
  left: number
  below: boolean
}

export function AnnotationToolbar({ containerRef }: { containerRef: React.RefObject<HTMLDivElement> }) {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const [pos, setPos] = useState<ToolbarPos | null>(null)
  const [selectedText, setSelectedText] = useState('')
  const toolbarRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    function onMouseUp(e: MouseEvent) {
      // Ignore clicks inside the toolbar itself
      if (toolbarRef.current?.contains(e.target as Node)) return

      setTimeout(() => {
        const sel = window.getSelection()
        if (!sel || sel.isCollapsed || !sel.rangeCount) {
          setPos(null)
          setSelectedText('')
          return
        }

        const range = sel.getRangeAt(0)
        const text = sel.toString().trim()
        if (!text || !containerRef.current?.contains(range.commonAncestorContainer)) {
          setPos(null)
          setSelectedText('')
          return
        }

        const rect = range.getBoundingClientRect()
        const containerRect = containerRef.current.getBoundingClientRect()
        const TOOLBAR_HEIGHT = 36
        const TOOLBAR_WIDTH = 110

        const top = rect.top - containerRect.top
        const left = rect.left - containerRect.left + rect.width / 2 - TOOLBAR_WIDTH / 2
        const below = top < TOOLBAR_HEIGHT + 8

        setPos({
          top: below ? top + rect.height + 8 : top - TOOLBAR_HEIGHT - 6,
          left: Math.max(0, Math.min(left, containerRef.current.clientWidth - TOOLBAR_WIDTH)),
          below,
        })
        setSelectedText(text)
      }, 0)
    }

    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        setPos(null)
        setSelectedText('')
        window.getSelection()?.removeAllRanges()
      }
    }

    document.addEventListener('mouseup', onMouseUp)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mouseup', onMouseUp)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [containerRef])

  function handleHighlight() {
    const sel = window.getSelection()
    if (!sel || !sel.rangeCount || !selectedText) return

    const ann: Annotation = {
      id: `ann-${Date.now()}`,
      eventId: state.selectedEventId,
      rangeText: selectedText,
      type: 'highlight',
    }
    dispatch({ type: 'ADD_ANNOTATION', annotation: ann })

    // Apply mark to DOM
    try {
      const range = sel.getRangeAt(0)
      const mark = document.createElement('mark')
      mark.className = 'gi-highlight'
      range.surroundContents(mark)
    } catch {
      // Range spans multiple nodes — skip DOM mutation
    }

    sel.removeAllRanges()
    setPos(null)
    setSelectedText('')
  }

  function handleNote() {
    if (!selectedText) return
    const note = window.prompt(t('Add a note for the selected text:'))
    if (note === null) return

    const ann: Annotation = {
      id: `ann-${Date.now()}`,
      eventId: state.selectedEventId,
      rangeText: selectedText,
      type: 'note',
      note,
    }
    dispatch({ type: 'ADD_ANNOTATION', annotation: ann })
    window.getSelection()?.removeAllRanges()
    setPos(null)
    setSelectedText('')
  }

  function handleCopy() {
    if (selectedText) navigator.clipboard.writeText(selectedText).catch(() => {})
    window.getSelection()?.removeAllRanges()
    setPos(null)
    setSelectedText('')
  }

  if (!pos) return null

  return (
    <div
      ref={toolbarRef}
      className="gi-annotation-toolbar absolute z-40 flex items-center gap-1 p-1"
      style={{
        top: pos.top,
        left: pos.left,
      }}
    >
      <button
        onClick={handleHighlight}
        aria-label={t("Highlight")}
        className="gi-dark-control"
      >
        <IconHighlight size={12} />
      </button>

      <div className="h-4 w-px bg-white/20" />

      <button
        onClick={handleNote}
        aria-label={t("Add note")}
        className="gi-dark-control"
      >
        <IconNote size={12} />
      </button>

      <div className="h-4 w-px bg-white/20" />

      <button
        onClick={handleCopy}
        aria-label={t("Copy")}
        className="gi-dark-control"
      >
        <IconCopy size={12} color="#FFFFFF" />
      </button>
    </div>
  )
}
