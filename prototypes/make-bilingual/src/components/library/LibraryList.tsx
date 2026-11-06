import { useI18n } from '../../i18n/I18n'
import { useMemo } from 'react'
import type { ObjectKind } from '../../contracts/ui-read-model-v0.1'
import { listObjects } from '../../data/readFixtureAdapter'
import { useAppState, type ListCategory } from '../../state/AppState'

const CATEGORY_MAP: Record<ListCategory, ObjectKind[]> = {
  people: ['person'],
  labs: ['lab', 'team', 'organization', 'research_group', 'department', 'institute'],
  concepts: ['concept'],
  works: ['work'],
}

export function LibraryList() {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const filtered = useMemo(
    () => listObjects(state.datasetClass).filter(item => CATEGORY_MAP[state.listCategory].includes(item.ref.kind)),
    [state.datasetClass, state.listCategory],
  )

  if (!filtered.length) return <p className="py-6 text-center text-[11px] text-[var(--gi-text-muted)]">{t("No stored objects in this category.")}</p>
  return <div className="h-full min-h-0 overflow-y-auto">
    {filtered.map(item => {
      const selected = item.ref.id === state.selectedObject.id && item.ref.kind === state.selectedObject.kind
      return <button key={item.ref.id} type="button" onClick={() => dispatch({ type: 'OPEN_LIBRARY_OBJECT', object: item.ref })}
        className={`gi-flat-row flex w-full items-start gap-3 px-2 py-3 text-left ${selected ? 'is-selected' : ''}`} aria-current={selected ? 'true' : undefined}>
        <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold ${selected ? 'bg-[var(--gi-text-primary)] text-white' : 'bg-[var(--gi-bg-secondary)] text-[var(--gi-text-secondary)]'}`}>{item.displayName.slice(0, 1).toUpperCase()}</span>
        <span className="min-w-0">
          <span className={`block text-[13px] ${selected ? 'font-semibold' : 'font-medium'}`}>{item.displayName}</span>
          <span className="mt-1 block text-[10px] text-[var(--gi-text-secondary)]">{t(item.ref.kind)} · {t(item.identityState)}</span>
        </span>
      </button>
    })}
  </div>
}
