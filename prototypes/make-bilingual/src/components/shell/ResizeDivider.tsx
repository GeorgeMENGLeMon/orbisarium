import { ChevronLeft, ChevronRight } from 'lucide-react'
import { usePaneResize } from '../../hooks/usePaneResize'
import type { PaneWidths } from '../../state/AppState'
import { useI18n } from '../../i18n/I18n'

interface Props {
  pane: keyof PaneWidths
  min: number
  max: number
  side: 'left' | 'right'
}

export function ResizeDivider({ pane, min, max, side }: Props) {
  const { t } = useI18n()
  const { visible, onDividerMouseDown, toggle } = usePaneResize(pane, min, max, side)
  const pointsLeft = side === 'left' ? visible : !visible
  return (
    <div className="gi-divider group z-10 flex shrink-0 items-center justify-center" onMouseDown={onDividerMouseDown}>
      <button
        type="button"
        className="gi-divider-toggle gi-control flex h-8 w-4 items-center justify-center"
        onMouseDown={event => event.stopPropagation()}
        onClick={toggle}
        aria-label={t(visible ? 'Collapse {pane} pane' : 'Expand {pane} pane', { pane: t(pane) })}
        aria-expanded={visible}
      >
        {pointsLeft ? <ChevronLeft size={12} /> : <ChevronRight size={12} />}
      </button>
    </div>
  )
}
