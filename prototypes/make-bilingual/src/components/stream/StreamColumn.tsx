import { useRef } from 'react'
import { useI18n } from '../../i18n/I18n'
import { SlidersHorizontal } from 'lucide-react'
import { useAppState, type StreamFilter } from '../../state/AppState'
import { capturePosition, type ScrollPosition } from '../../state/readingContinuity'
import { ScopedSearch } from '../shell/ScopedSearch'
import { FocusSelector } from './FocusSelector'
import { StreamTimeline } from './StreamTimeline'
import { ArrivalNotice } from './ArrivalNotice'
import type { ArrivalDemo } from './arrivalDemo'

export type StreamScanView = 'timeline' | 'continue'

const FILTERS: Array<{ label: string; value: StreamFilter }> = [
  { label: 'All', value: 'all' }, { label: 'Unread', value: 'unread' }, { label: 'Saved', value: 'saved' },
]

export function StreamColumn({ width = 340, arrival, onOpen, scan }: {
  width?: number; arrival?: ArrivalDemo; onOpen?: (id: string) => void
  scan?: { view: StreamScanView; history: readonly string[]; setView: (view: StreamScanView) => void }
}) {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const unreadFilter = useRef<HTMLButtonElement>(null)
  const timeline = useRef<HTMLDivElement>(null)
  const pendingPosition = useRef<ScrollPosition | null>(null)
  return (
    <aside className={`relative flex h-full shrink-0 flex-col border-r border-[var(--gi-border-default)] bg-white p-4${arrival ? ' gi-arrival-stream' : ''}${scan ? ' gi-mail-stream' : ''}`} style={{ width }}>
      <header className={arrival ? 'gi-arrival-header mb-3' : 'mb-3'}>
        <div className={arrival ? 'gi-arrival-heading' : undefined}>
          <h2 className="text-[15px] font-semibold leading-[1.3]">{t("Stream")}</h2>
          {arrival && <span className="text-[11px] text-[var(--gi-text-secondary)]">{t('Replay')}</span>}
        </div>
        {arrival && !arrival.preloaded && <ArrivalNotice arrival={arrival} beforeReveal={() => {
          if (timeline.current) pendingPosition.current = capturePosition(timeline.current, 'data-stream-item')
        }} />}
      </header>
      {scan && <div className="gi-mail-views" role="group" aria-label={t('Stream views')}>
        <button type="button" className="gi-control" aria-pressed={scan.view === 'timeline'} onClick={() => scan.setView('timeline')}>{t('Timeline')}</button>
        <button type="button" className="gi-control" aria-pressed={scan.view === 'continue'} onClick={() => {
          if (state.focusSelectorOpen) dispatch({ type: 'CLOSE_FOCUS_SELECTOR' })
          scan.setView('continue')
        }}>{t('Continue my research')}</button>
      </div>}
      <div className={`mb-3 flex min-h-8 items-center gap-1${arrival ? ' gi-arrival-filters' : ''}`}>
        {scan?.view === 'continue' ? <span className="gi-mail-section">{t('Recently opened')}</span> :
          FILTERS.map(filter => <button key={filter.value} ref={arrival && filter.value === 'unread' ? unreadFilter : undefined} className="gi-control px-2 py-1 text-[13px]" aria-pressed={state.streamFilter === filter.value} onClick={() => dispatch({ type: 'SET_STREAM_FILTER', filter: filter.value })}>{t(filter.label)}</button>)}
        <div className="relative ml-auto flex min-w-0 items-center gap-1">
          {scan?.view !== 'continue' && <button className="gi-control flex h-8 items-center gap-1 px-2 text-[11px]" onClick={() => dispatch({ type: 'OPEN_FOCUS_SELECTOR' })} aria-expanded={state.focusSelectorOpen} aria-pressed={state.focusEntities.length > 0}>
            <SlidersHorizontal size={14} />{t("Focus")}{state.focusEntities.length > 0 && <span className="gi-mono text-[9px]">{state.focusEntities.length}</span>}
          </button>}
          {state.focusSelectorOpen && <FocusSelector immediate={Boolean(arrival)} />}
          <ScopedSearch query={state.searchQuery} onQueryChange={query => dispatch({ type: 'SET_SEARCH_QUERY', query })} placeholder={t("Search timeline")} label={t("Search timeline")} />
        </div>
      </div>
      <StreamTimeline key={scan?.view} arrival={arrival} onOpen={onOpen} unreadFilter={unreadFilter} timeline={timeline} pendingPosition={pendingPosition} scan={scan} />
    </aside>
  )
}
