import { useI18n } from '../../i18n/I18n'
import { List, Network } from 'lucide-react'
import { getDatasetLabel } from '../../data/readFixtureAdapter'
import { useAppState, type ListCategory } from '../../state/AppState'
import { ScopedSearch } from '../shell/ScopedSearch'
import { LibraryGraph } from './LibraryGraph'
import { LibraryList } from './LibraryList'
import { LibrarySearchResults } from './LibrarySearchResults'

const TYPES: Array<{ label: string; value: ListCategory }> = [
  { label: 'People', value: 'people' },
  { label: 'Labs & Teams', value: 'labs' },
  { label: 'Concepts', value: 'concepts' },
  { label: 'Works', value: 'works' },
]

export function LibraryColumn({ width = 340 }: { width?: number }) {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const searching = Boolean(state.librarySearchQuery.trim())
  return <aside className="flex h-full min-w-0 shrink-0 flex-col border-r border-[var(--gi-border-default)] bg-white p-4" style={{ width }}>
    <header className="mb-3 flex items-center justify-between">
      <h2 className="text-[15px] font-semibold leading-[1.3]">{t("Library")}</h2>
      <span className="text-[9px] font-medium tracking-[.08em] text-[var(--gi-text-muted)]">{t(getDatasetLabel(state.datasetClass))}</span>
    </header>
    <div className="mb-3 flex min-h-8 items-center gap-1">
      {!searching && <div className="flex items-center gap-1" role="group" aria-label={t("Library view")}>
        <button className="gi-control flex h-8 items-center gap-1 px-2 text-[11px]" aria-pressed={state.graphMode === 'graph'} onClick={() => dispatch({ type: 'SET_GRAPH_MODE', mode: 'graph' })}><Network size={14} />{t("Graph")}</button>
        <button className="gi-control flex h-8 items-center gap-1 px-2 text-[11px]" aria-pressed={state.graphMode === 'list'} onClick={() => dispatch({ type: 'SET_GRAPH_MODE', mode: 'list' })}><List size={14} />{t("List")}</button>
      </div>}
      <div className="ml-auto flex min-w-0 flex-1 justify-end">
        <ScopedSearch query={state.librarySearchQuery} onQueryChange={query => dispatch({ type: 'SET_LIBRARY_SEARCH', query })} placeholder={t("Search entities")} label={t("Search entities")} />
      </div>
    </div>
    {!searching && state.graphMode === 'list' && <div className="mb-3 flex flex-wrap gap-1">
      {TYPES.map(type => <button key={type.value} className="gi-control px-2 py-1 text-[11px]" aria-pressed={state.listCategory === type.value} onClick={() => dispatch({ type: 'SET_LIST_CATEGORY', category: type.value })}>{t(type.label)}</button>)}
    </div>}
    <div className="relative min-h-0 flex-1">
      {searching ? <LibrarySearchResults /> : state.graphMode === 'graph' ? <LibraryGraph /> : <LibraryList />}
    </div>
  </aside>
}
