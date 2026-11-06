import { useI18n } from '../../i18n/I18n'
import { ExternalLink, FileText } from 'lucide-react'
import type { NavigationAction, SearchResult } from '../../contracts/ui-read-model-v0.1'
import { searchLibrary } from '../../data/readFixtureAdapter'
import { useAppState } from '../../state/AppState'

const GROUPS = [
  { key: 'matches', label: 'Matches' },
  { key: 'related', label: 'Related' },
  { key: 'mentioned_in', label: 'Mentioned in' },
] as const

export function LibrarySearchResults() {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const response = searchLibrary(state.datasetClass, state.librarySearchQuery)

  const execute = (result: SearchResult) => {
    const action: NavigationAction = result.action
    if (action.type === 'open_object' || action.type === 'recenter') {
      dispatch({ type: 'OPEN_LIBRARY_OBJECT', object: action.target })
      return
    }
    if (action.type === 'open_repository') {
      dispatch({ type: 'OPEN_LIBRARY_READER', selection: { kind: 'repository_mention', id: result.id } })
      return
    }
    if (action.type === 'open_source' && action.href) {
      window.open(action.href, '_blank', 'noopener,noreferrer')
    }
  }

  if (!response) {
    return <div className="px-2 py-8 text-center text-[11px] leading-[1.5] text-[var(--gi-text-muted)]">{t("No fixture-backed results for this query.")}</div>
  }

  return <div className="min-h-0 flex-1 overflow-y-auto">
    {GROUPS.map(group => {
      const values = response.groups[group.key]
      return <section key={group.key} className="mb-5">
        <div className="mb-1 flex items-center justify-between px-2">
          <h3 className="text-[11px] font-semibold">{t(group.label)}</h3>
          <span className="gi-mono text-[9px] text-[var(--gi-text-muted)]">{values.total}</span>
        </div>
        {values.items.map(result => <button key={result.id} type="button" onClick={() => execute(result)}
          className="gi-flat-row flex w-full items-start gap-2 px-2 py-2 text-left">
          <span className="mt-0.5 text-[var(--gi-text-muted)]">
            {result.action.type === 'open_repository' ? <FileText size={13} /> : result.action.type === 'open_source' ? <ExternalLink size={13} /> : <span className="block h-2 w-2 rounded-full bg-[var(--gi-text-muted)]" />}
          </span>
          <span className="min-w-0">
            <span className="block text-[12px] font-medium leading-[1.4]">{result.label}</span>
            <span className="mt-1 block text-[10px] leading-[1.45] text-[var(--gi-text-secondary)]">{result.matchReason}</span>
            <span className="mt-1 block text-[9px] text-[var(--gi-text-muted)]">{t(result.object.kind)} · {t(result.matchedField)}</span>
            {result.snippet && <span className="mt-2 line-clamp-3 block text-[10px] leading-[1.5] text-[var(--gi-text-secondary)]">{result.snippet.text}</span>}
          </span>
        </button>)}
      </section>
    })}
    {response.issues.map(issue => <p key={issue.code} className="mx-2 border-t border-[var(--gi-border-soft)] pt-3 text-[10px] leading-[1.45] text-[var(--gi-text-muted)]">{issue.detail}</p>)}
  </div>
}
