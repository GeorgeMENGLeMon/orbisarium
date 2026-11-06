import { useI18n } from '../../i18n/I18n'
import type { GroundedStreamEvent } from '../../data/groundedStream'
import { useAppState } from '../../state/AppState'

export function StreamEvent({ event, selected }: { event: GroundedStreamEvent; selected: boolean }) {
  const { t, locale } = useI18n()
  const { dispatch } = useAppState()
  return <button type="button" onClick={() => dispatch({ type: 'SELECT_EVENT', id: event.id })}
    className={`group relative grid w-full grid-cols-[20px_1fr_12px] gap-x-3 rounded-[var(--gi-radius-control)] px-2 py-3 text-left gi-control ${selected ? 'gi-selected-event' : ''}`}
    aria-current={selected ? 'true' : undefined}>
    <span className={`z-10 flex h-5 w-5 items-center justify-center rounded-full border text-[9px] font-semibold ${selected ? 'border-[var(--gi-text-primary)] bg-[var(--gi-text-primary)] text-white' : 'border-[var(--gi-border-default)] bg-[var(--gi-bg-secondary)] text-[var(--gi-text-secondary)]'}`}>{event.entityInitial}</span>
    <span className="min-w-0">
      <span className="mb-1 flex items-center gap-2">
        <span className={`truncate text-[11px] leading-[1.4] ${selected ? 'font-medium text-[var(--gi-text-primary)]' : 'text-[var(--gi-text-secondary)]'}`}>{event.entityName}</span>
        <span className="gi-mono text-[11px] leading-[1.4] text-[var(--gi-text-muted)]">{locale === 'zh' && event.timestamp ? new Date(event.timestamp).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }) : event.timeLabel}</span>
      </span>
      <span className="block text-[13px] font-normal leading-[1.45] text-[var(--gi-text-primary)]">{event.title}</span>
    </span>
    <span className="flex h-5 items-center justify-center">{event.unread && <span className="block h-1.5 w-1.5 rounded-full bg-[var(--gi-blue-accent)]" aria-label={t("Unread")} />}</span>
  </button>
}
