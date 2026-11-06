import { useI18n } from '../../i18n/I18n'
import { ExternalLink } from 'lucide-react'
import { GROUNDED_STREAM_EVENTS } from '../../data/groundedStream'
import { useAppState } from '../../state/AppState'
import { EvidenceInspector } from './EvidenceInspector'

function Group({ label, children }: { label: string; children: React.ReactNode }) {
  const { t } = useI18n()
  return <section><h3 className="mb-1 text-[13px] font-semibold leading-[1.4]">{t(label)}</h3><div className="text-[11px] leading-[1.5] text-[var(--gi-text-secondary)]">{children}</div></section>
}

export function ReaderContextRail({ width = 280 }: { width?: number }) {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const event = GROUNDED_STREAM_EVENTS.find(item => item.id === state.selectedEventId)
  const count = state.annotations.filter(annotation => annotation.eventId === state.selectedEventId).length
  return (
    <aside className="gi-context-rail h-full shrink-0 overflow-y-auto py-1 pl-6" style={{ width }}>
      {state.readerContextMode === 'evidence' ? <EvidenceInspector /> : (
        <div className="gi-context-enter space-y-6">
          <h2 className="text-[15px] font-semibold leading-[1.3]">{t("Context")}</h2>
          <Group label={t("Target")}>{event?.entityName ?? t('No target')}</Group>
          <Group label={t("Source")}><p>{event?.source ? t(event.source) : t('No source')}</p><p className="gi-mono mt-1 text-[9px] text-[var(--gi-text-muted)]">{t("Source-bound reading record")}</p></Group>
          <Group label={t("Evidence")}>{count ? t(count === 1 ? '{count} claim marked' : '{count} claims marked', { count }) : t('No claim bound yet')}</Group>
          <Group label={t("Highlights")}>{count ? t(count === 1 ? '{count} saved annotation' : '{count} saved annotations', { count }) : t('No annotations yet')}</Group>
          <button className="gi-control flex items-center gap-1 py-1 text-[11px] font-medium" onClick={() => dispatch({ type: 'SET_READER_CONTEXT_MODE', mode: 'evidence' })}>{t("Open evidence")}{' '}<ExternalLink size={12} /></button>
        </div>
      )}
    </aside>
  )
}
