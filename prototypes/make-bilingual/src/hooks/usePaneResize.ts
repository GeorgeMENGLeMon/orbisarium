import { useCallback } from 'react'
import { useAppState } from '../state/AppState'
import type { PaneWidths } from '../state/AppState'

export function usePaneResize(pane: keyof PaneWidths, min: number, max: number, side: 'left' | 'right') {
  const { state, dispatch } = useAppState()
  const visible = state.paneVisibility[pane]

  const onDividerMouseDown = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault()
      if (!visible) return
      const startX = e.clientX
      const startWidth = state.panes[pane]

      function onMouseMove(ev: MouseEvent) {
        const delta = (ev.clientX - startX) * (side === 'left' ? 1 : -1)
        const next = Math.min(max, Math.max(min, startWidth + delta))
        dispatch({ type: 'RESIZE_PANE', pane, width: next })
      }

      function onMouseUp() {
        window.removeEventListener('mousemove', onMouseMove)
        window.removeEventListener('mouseup', onMouseUp)
      }

      window.addEventListener('mousemove', onMouseMove)
      window.addEventListener('mouseup', onMouseUp)
    },
    [state.panes, pane, min, max, dispatch, visible, side],
  )

  const toggle = useCallback(() => {
    dispatch({ type: 'TOGGLE_PANE', pane })
  }, [pane, dispatch])

  return { visible, onDividerMouseDown, toggle }
}
