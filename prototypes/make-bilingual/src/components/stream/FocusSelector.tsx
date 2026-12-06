import { useI18n } from '../../i18n/I18n'
import { Check } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { listObjects } from '../../data/readFixtureAdapter'
import { useAppState } from '../../state/AppState'

const FOCUSABLE_ENTITIES = listObjects('grounded').filter(entity => ['person', 'lab', 'team', 'organization'].includes(entity.ref.kind))

export function FocusSelector() {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const onPointerDown = (event: PointerEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) dispatch({ type: 'CLOSE_FOCUS_SELECTOR' })
    }
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === 'Escape') dispatch({ type: 'CLOSE_FOCUS_SELECTOR' }) }
    document.addEventListener('pointerdown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => { document.removeEventListener('pointerdown', onPointerDown); document.removeEventListener('keydown', onKeyDown) }
  }, [dispatch])

  return (
    <div ref={ref} className="gi-popover absolute right-0 top-full z-50 mt-1 flex w-64 flex-col gap-2 p-3">
      <p className="text-[13px] font-semibold">{t("Focus on")}</p>
      <div className="space-y-1">
        {FOCUSABLE_ENTITIES.map(entity => {
          const checked = state.pendingFocusEntities.includes(entity.ref.id)
          return <button key={entity.ref.id} className="gi-control flex w-full items-center gap-2 px-2 py-2 text-left" aria-pressed={checked} onClick={() => dispatch({ type: 'TOGGLE_PENDING_FOCUS', entityId: entity.ref.id })}>
            <span className={`flex h-4 w-4 items-center justify-center rounded-[var(--gi-radius-indicator)] border ${checked ? 'border-[var(--gi-text-primary)] bg-[var(--gi-text-primary)] text-white' : 'border-[var(--gi-border-default)]'}`}>{checked && <Check size={10} />}</span>
            <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[var(--gi-bg-secondary)] text-[9px] font-semibold">{entity.displayName.slice(0, 1)}</span>
            <span className="text-[11px]">{entity.displayName}</span>
            <span className="ml-auto text-[9px] text-[var(--gi-text-muted)]">{t(entity.ref.kind)}</span>
          </button>
        })}
      </div>
      <div className="flex gap-2 border-t border-[var(--gi-border-soft)] pt-2">
        <button className="gi-control flex-1 px-2 py-1 text-[11px]" onClick={() => dispatch({ type: 'CLOSE_FOCUS_SELECTOR' })}>{t("Cancel")}</button>
        <button className="gi-primary-control flex-1 px-2 py-1 text-[11px]" onClick={() => dispatch({ type: 'APPLY_FOCUS' })}>{t("Apply")}</button>
      </div>
    </div>
  )
}
