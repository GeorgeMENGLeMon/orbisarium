import { useI18n } from '../../i18n/I18n'
import { useLayoutEffect, useMemo, useRef, type RefObject } from 'react'
import { GROUNDED_STREAM_EVENTS, type GroundedStreamEvent } from '../../data/groundedStream'
import { useAppState } from '../../state/AppState'
import { capturePosition, restorePosition, useReadingContinuity, type ScrollPosition } from '../../state/readingContinuity'
import { StreamEvent as StreamEventComponent } from './StreamEvent'
import { ARRIVAL_SAMPLES, ARRIVAL_SOURCES, REPLAY_SIGNAL_IDS, matchesArrivalFilters, type ArrivalDemo } from './arrivalDemo'
import { SourceLogo } from './SourceLogo'
import type { StreamScanView } from './StreamColumn'

function dayLabel(timestamp: string) {
  return timestamp ? new Date(timestamp).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }).toUpperCase() : 'UNKNOWN'
}

function scanExcerpt(text: string) {
  return text.trimStart().replace(/^(?:#{1,6}[ \t]+[^\r\n]+(?:\r?\n|$)\s*)+/, '')
    .replace(/^[-*+]\s+/, '').replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').trim()
}

export function StreamTimeline({ arrival, onOpen, unreadFilter, timeline, pendingPosition, scan }: {
  arrival?: ArrivalDemo
  onOpen?: (id: string) => void
  unreadFilter: RefObject<HTMLButtonElement | null>
  timeline: RefObject<HTMLDivElement | null>
  pendingPosition: RefObject<ScrollPosition | null>
  scan?: { view: StreamScanView; history: readonly string[] }
}) {
  const { t, locale } = useI18n()
  const { state, dispatch } = useAppState()
  const reading = useReadingContinuity()
  const revealed = arrival?.state.revealed ?? 0
  const replay = Boolean(arrival)
  const previousReveal = useRef(revealed)
  const focusAfterRead = useRef<HTMLButtonElement | null>(null)
  const scanView = scan?.view

  useLayoutEffect(() => {
    const list = timeline.current
    if (!reading || !list) return
    const position = scanView ? reading.scanStreams?.[scanView] : reading.stream
    if (position) restorePosition(list, 'data-stream-item', position)
    return () => {
      if (!list.isConnected) return
      const position = capturePosition(list, 'data-stream-item')
      if (scanView) (reading.scanStreams ??= {})[scanView] = position
      else reading.stream = position
    }
  }, [reading, timeline, scanView])

  useLayoutEffect(() => {
    const from = previousReveal.current
    previousReveal.current = revealed
    const list = timeline.current
    if (from === revealed || !list) return
    const position = pendingPosition.current
    pendingPosition.current = null
    if (position) restorePosition(list, 'data-stream-item', position)
    if (!matchMedia('(prefers-reduced-motion: no-preference)').matches) return
    // New rows take their final height immediately so scrolling never competes with a height animation.
    const easing = getComputedStyle(list).getPropertyValue('--gi-ease').trim()
    for (const { id } of ARRIVAL_SAMPLES.slice(from, revealed)) {
      list.querySelector(`[data-arrival-id="${id}"], [data-stream-item="${id}"]`)?.animate(
        [{ opacity: 0 }, { opacity: 1 }],
        { duration: 280, easing },
      )
    }
  }, [revealed, timeline, pendingPosition])

  useLayoutEffect(() => {
    const target = focusAfterRead.current
    focusAfterRead.current = null
    if (target?.isConnected && document.activeElement === document.body) target.focus()
  }, [arrival?.state.read])
  const filtered = useMemo(() => {
    let events = replay ? GROUNDED_STREAM_EVENTS.filter(event => !REPLAY_SIGNAL_IDS.has(event.id)) : GROUNDED_STREAM_EVENTS
    if (state.focusEntities.length) events = events.filter(event => state.focusEntities.includes(event.entityId))
    if (state.streamFilter === 'unread') events = events.filter(event => event.unread)
    if (state.streamFilter === 'saved') events = events.filter(event => event.saved)
    const query = state.searchQuery.trim().toLowerCase()
    if (query) events = events.filter(event => `${event.title} ${event.source} ${event.entityName}`.toLowerCase().includes(query))
    return events
  }, [replay, state.focusEntities, state.streamFilter, state.searchQuery])

  const groups = useMemo(() => {
    const grouped = new Map<string, GroundedStreamEvent[]>()
    filtered.forEach(event => {
      const label = dayLabel(event.timestamp)
      grouped.set(label, [...(grouped.get(label) ?? []), event])
    })
    return [...grouped]
  }, [filtered])

  const demoItems = arrival
    ? ARRIVAL_SAMPLES.slice(0, revealed).reverse().filter(item =>
      (state.streamFilter !== 'unread' || !arrival.state.read.includes(item.id)) &&
      matchesArrivalFilters(item, state))
    : []
  if (scan && arrival) {
    const records = [
      ...ARRIVAL_SAMPLES.slice(0, revealed).map(item => ({
        id: item.id, title: item.title, entityId: item.source.id, entityName: item.source.name,
        entityInitial: item.source.initial, timestamp: item.observedAt ?? '',
        timeLabel: '', unread: !arrival.state.read.includes(item.id), saved: false,
        excerpt: item.excerpt,
      })),
      ...GROUNDED_STREAM_EVENTS.filter(event => !REPLAY_SIGNAL_IDS.has(event.id)).map(event => ({
        ...event, unread: !arrival.state.read.includes(event.id), excerpt: event.content.body[0]?.text ?? '',
      })),
    ]
    const query = state.searchQuery.trim().toLowerCase()
    const matching = records.filter(event => !query || `${event.title} ${event.entityName}`.toLowerCase().includes(query))
    const byId = new Map(matching.map(event => [event.id, event]))
    const rows = scan.view === 'continue'
      ? scan.history.flatMap(id => byId.get(id) ?? [])
      : matching.filter(event =>
        (!state.focusEntities.length || state.focusEntities.includes(event.entityId)) &&
        (state.streamFilter === 'all' || (state.streamFilter === 'unread' ? event.unread : event.saved)))
        .sort((a, b) => b.timestamp.localeCompare(a.timestamp))
    return <div ref={timeline} className="gi-mail-list" data-arrival-timeline
      tabIndex={0} role="region" aria-label={t(scan.view === 'continue' ? 'Recently opened' : 'Stream')}>
      {!rows.length && <p className="gi-mail-empty">{t(scan.view === 'continue' && !scan.history.length ? 'No articles opened yet.' : 'No stored items match this filter.')}</p>}
      {rows.map((event, index) => {
        const source = ARRIVAL_SOURCES.find(source => source.id === event.entityId)
        return <StreamEventComponent key={event.id} event={event} scanExcerpt={scanExcerpt(event.excerpt)}
          selected={state.selectedEventId === event.id && scan.history.includes(event.id)} avatar={source && <SourceLogo source={source} />} onSelect={() => {
            if (scan.view === 'timeline' && state.streamFilter === 'unread' &&
                document.activeElement?.getAttribute('data-stream-item') === event.id) {
              const neighbor = rows[index + 1] ?? rows[index - 1]
              focusAfterRead.current = (neighbor && timeline.current?.querySelector<HTMLButtonElement>(`[data-stream-item="${CSS.escape(neighbor.id)}"]`))
                ?? unreadFilter.current
            }
            dispatch({ type: 'SELECT_EVENT', id: event.id })
            arrival.dispatch({ type: 'read', id: event.id })
            onOpen?.(event.id)
          }} />
      })}
    </div>
  }
  const empty = !filtered.length && !demoItems.length
  if (!arrival && empty) return <p className="py-6 text-center text-[11px] text-[var(--gi-text-muted)]">{t("No stored items match this filter.")}</p>
  return <div ref={timeline} className="relative min-h-0 flex-1 overflow-y-auto" id={arrival ? 'arrival-timeline' : undefined} data-arrival-timeline={replay || undefined}
    tabIndex={reading ? 0 : undefined} role={reading ? 'region' : undefined} aria-label={reading ? t('Stream') : undefined}>
    {!empty && <div className="pointer-events-none absolute bottom-3 left-[18px] top-7 w-px bg-[var(--gi-border-default)]" aria-hidden="true" />}
    {empty && <p className="py-6 text-center text-[11px] text-[var(--gi-text-muted)]">{t("No stored items match this filter.")}</p>}
    {arrival && demoItems.length > 0 && <section className="relative pb-2" aria-label={t('Replayed arrivals')}>
      <div className="gi-mono sticky top-0 z-20 ml-8 bg-white py-2 text-[9px] font-medium text-[var(--gi-text-secondary)]">{t('Replayed arrivals')}</div>
      {demoItems.map((item, index) => <div key={item.id} className="gi-arrival-row" data-arrival-id={item.id}>
        <div>
          <StreamEventComponent event={{
            id: item.id, entityInitial: item.source.initial, entityName: item.source.name,
            timestamp: '', timeLabel: '', title: item.title, unread: !arrival.state.read.includes(item.id),
          }} trackPosition={Boolean(reading)} avatar={<SourceLogo source={item.source} />} selected={state.selectedEventId === item.id} onSelect={() => {
            if (!onOpen && state.streamFilter === 'unread' && document.activeElement?.closest('[data-arrival-id]')?.getAttribute('data-arrival-id') === item.id) {
              const neighbor = demoItems[index + 1] ?? demoItems[index - 1]
              focusAfterRead.current = (neighbor && timeline.current?.querySelector<HTMLButtonElement>(`[data-arrival-id="${neighbor.id}"] button`))
                ?? unreadFilter.current
            }
            dispatch({ type: 'SELECT_EVENT', id: item.id })
            arrival.dispatch({ type: 'read', id: item.id })
            onOpen?.(item.id)
          }} />
        </div>
      </div>)}
    </section>}
    {groups.map(([label, events]) => <section key={label} className="relative pb-2">
      <div className="gi-mono sticky top-0 z-20 ml-8 bg-white py-2 text-[9px] font-medium tracking-[.08em] text-[var(--gi-text-muted)]">{locale === 'zh' && events[0]?.timestamp ? new Date(events[0].timestamp).toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' }) : t(label)}</div>
      {events.map(event => <StreamEventComponent key={event.id} event={event} trackPosition={Boolean(reading)} selected={event.id === state.selectedEventId}
        onSelect={onOpen ? () => { dispatch({ type: 'SELECT_EVENT', id: event.id }); onOpen(event.id) } : undefined} />)}
    </section>)}
  </div>
}
