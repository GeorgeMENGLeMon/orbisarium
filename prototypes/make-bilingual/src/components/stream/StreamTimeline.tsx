import { useI18n } from '../../i18n/I18n'
import { useMemo } from 'react'
import { GROUNDED_STREAM_EVENTS, type GroundedStreamEvent } from '../../data/groundedStream'
import { useAppState } from '../../state/AppState'
import { StreamEvent as StreamEventComponent } from './StreamEvent'

function dayLabel(timestamp: string) {
  return timestamp ? new Date(timestamp).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }).toUpperCase() : 'UNKNOWN'
}

export function StreamTimeline() {
  const { t, locale } = useI18n()
  const { state } = useAppState()
  const filtered = useMemo(() => {
    let events = GROUNDED_STREAM_EVENTS
    if (state.focusEntities.length) events = events.filter(event => state.focusEntities.includes(event.entityId))
    if (state.streamFilter === 'unread') events = events.filter(event => event.unread)
    if (state.streamFilter === 'saved') events = events.filter(event => event.saved)
    const query = state.searchQuery.trim().toLowerCase()
    if (query) events = events.filter(event => `${event.title} ${event.source} ${event.entityName}`.toLowerCase().includes(query))
    return events
  }, [state.focusEntities, state.streamFilter, state.searchQuery])

  const groups = useMemo(() => {
    const grouped = new Map<string, GroundedStreamEvent[]>()
    filtered.forEach(event => {
      const label = dayLabel(event.timestamp)
      grouped.set(label, [...(grouped.get(label) ?? []), event])
    })
    return [...grouped]
  }, [filtered])

  if (!filtered.length) return <p className="py-6 text-center text-[11px] text-[var(--gi-text-muted)]">{t("No stored items match this filter.")}</p>
  return <div className="relative min-h-0 flex-1 overflow-y-auto">
    <div className="pointer-events-none absolute bottom-3 left-[18px] top-7 w-px bg-[var(--gi-border-default)]" aria-hidden="true" />
    {groups.map(([label, events]) => <section key={label} className="relative pb-2">
      <div className="gi-mono sticky top-0 z-20 ml-8 bg-white py-2 text-[9px] font-medium tracking-[.08em] text-[var(--gi-text-muted)]">{locale === 'zh' && events[0]?.timestamp ? new Date(events[0].timestamp).toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' }) : t(label)}</div>
      {events.map(event => <StreamEventComponent key={event.id} event={event} selected={event.id === state.selectedEventId} />)}
    </section>)}
  </div>
}
