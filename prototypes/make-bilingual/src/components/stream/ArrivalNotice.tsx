import { useState } from 'react'
import { Check, Plus } from 'lucide-react'
import { useI18n } from '../../i18n/I18n'
import { useAppState } from '../../state/AppState'
import { ARRIVAL_SAMPLES, matchesArrivalFilters, pendingArrivalSources, type ArrivalDemo } from './arrivalDemo'
import { SourceLogo } from './SourceLogo'

export function ArrivalNotice({ arrival, beforeReveal }: { arrival: ArrivalDemo; beforeReveal: () => void }) {
  const { t } = useI18n()
  const { state: stream } = useAppState()
  const { state, dispatch } = arrival
  const [lastAdded, setLastAdded] = useState(0)
  const count = state.received - state.revealed
  const sources = pendingArrivalSources(state)
  const overflow = Math.max(0, sources.length - 3)
  const canSimulate = state.received < ARRIVAL_SAMPLES.length
  const sourceCount = t(sources.length === 1 ? '{count} source' : '{count} sources', { count: sources.length })
  const summary = t('{items} from {sources}', {
    items: t(count === 1 ? '{count} new item' : '{count} new items', { count }),
    sources: sourceCount,
  })
  const hidden = !count && lastAdded ? ARRIVAL_SAMPLES.slice(state.revealed - lastAdded, state.revealed)
    .filter(item => !matchesArrivalFilters(item, stream)).length : 0
  const primary = count ? t('Add {count} new', { count })
    : lastAdded ? t('Added {count}', { count: lastAdded }) : t('No pending')
  const secondary = count ? sourceCount : hidden ? t('{count} hidden by filters', { count: hidden }) : ''
  const status = count ? summary : lastAdded ? [primary, secondary].filter(Boolean).join('. ') : ''
  const label = count ? t('Add {summary}: {names}', { summary, names: sources.map(source => t(source.name)).join(', ') })
    : status || t('No pending demo arrivals')

  function reveal() {
    if (!count) return
    beforeReveal()
    setLastAdded(count)
    dispatch({ type: 'reveal' })
  }

  return (
    <div className="gi-arrival-controls" data-arrival-controls>
      <button type="button" className="gi-control gi-arrival-notice" data-arrival-notice
        aria-label={label} aria-disabled={!count} tabIndex={count ? 0 : -1}
        title={count ? label : undefined} aria-controls="arrival-timeline" onClick={reveal}>
        {count > 0 && <span className="gi-arrival-avatars" aria-hidden="true">
          {sources.slice(0, 3).map(source => <span key={source.id} data-arrival-avatar={source.id}><SourceLogo source={source} /></span>)}
          {overflow > 0 && <span data-arrival-overflow>+{overflow}</span>}
        </span>}
        {!count && lastAdded > 0 && <Check size={14} aria-hidden="true" />}
        <span className="gi-arrival-label" aria-hidden="true">
          <span>{primary}</span>
          {secondary && <span>{secondary}</span>}
        </span>
      </button>
      <button type="button" className="gi-control gi-arrival-trigger"
        aria-label={t('Simulate arrival')} title={t('Simulate arrival')}
        aria-disabled={!canSimulate} tabIndex={canSimulate ? 0 : -1}
        onClick={() => { if (canSimulate) dispatch({ type: 'receive' }) }}>
        <Plus size={16} aria-hidden="true" />
      </button>
      <span className="sr-only" role="status">{status}</span>
    </div>
  )
}
