import { useI18n } from '../../i18n/I18n'
import { SlidersHorizontal } from 'lucide-react'
import { useAppState, type StreamFilter } from '../../state/AppState'
import { ScopedSearch } from '../shell/ScopedSearch'
import { FocusSelector } from './FocusSelector'
import { StreamTimeline } from './StreamTimeline'

const FILTERS: Array<{ label: string; value: StreamFilter }> = [
  { label: 'All', value: 'all' }, { label: 'Unread', value: 'unread' }, { label: 'Saved', value: 'saved' },
]

export function StreamColumn({ width = 340 }: { width?: number }) {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  return (
    <aside className="relative flex h-full shrink-0 flex-col border-r border-[var(--gi-border-default)] bg-white p-4" style={{ width }}>
      <header className="mb-3"><h2 className="text-[15px] font-semibold leading-[1.3]">{t("Stream")}</h2></header>
      <div className="mb-3 flex min-h-8 items-center gap-1">
        {FILTERS.map(filter => <button key={filter.value} className="gi-control px-2 py-1 text-[13px]" aria-pressed={state.streamFilter === filter.value} onClick={() => dispatch({ type: 'SET_STREAM_FILTER', filter: filter.value })}>{t(filter.label)}</button>)}
        <div className="relative ml-auto flex min-w-0 items-center gap-1">
          <button className="gi-control flex h-8 items-center gap-1 px-2 text-[11px]" onClick={() => dispatch({ type: 'OPEN_FOCUS_SELECTOR' })} aria-expanded={state.focusSelectorOpen} aria-pressed={state.focusEntities.length > 0}>
            <SlidersHorizontal size={14} />{t("Focus")}{state.focusEntities.length > 0 && <span className="gi-mono text-[9px]">{state.focusEntities.length}</span>}
          </button>
          {state.focusSelectorOpen && <FocusSelector />}
          <ScopedSearch query={state.searchQuery} onQueryChange={query => dispatch({ type: 'SET_SEARCH_QUERY', query })} placeholder={t("Search timeline")} label={t("Search timeline")} />
        </div>
      </div>
      <StreamTimeline />
    </aside>
  )
}
