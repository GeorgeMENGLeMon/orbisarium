import { useI18n } from '../../i18n/I18n'
import { ArrowLeft } from 'lucide-react'
import { getSignal } from '../../data/readFixtureAdapter'
import { GROUNDED_STREAM_EVENTS } from '../../data/groundedStream'
import { useAppState } from '../../state/AppState'

function EvidenceGroup({ label, children }: { label: string; children: React.ReactNode }) {
  const { t } = useI18n()
  return <section className="border-b border-[var(--gi-border-soft)] pb-4 last:border-0"><h3 className="mb-1 text-[13px] font-semibold">{t(label)}</h3><div className="text-[11px] leading-[1.5] text-[var(--gi-text-secondary)]">{children}</div></section>
}

export function EvidenceInspector() {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const event = GROUNDED_STREAM_EVENTS.find(item => item.id === state.selectedEventId)
  const signal = event ? getSignal('grounded', event.id) : null
  return (
    <div className="gi-context-enter space-y-4">
      <header className="flex items-center gap-2">
        <button className="gi-control flex h-8 w-8 items-center justify-center" onClick={() => dispatch({ type: 'SET_READER_CONTEXT_MODE', mode: 'context' })} aria-label={t("Back to context")}><ArrowLeft size={15} /></button>
        <h2 className="text-[15px] font-semibold">{t("Evidence")}</h2>
      </header>
      <EvidenceGroup label={t("Evidence state")}>{t("No evidence record is bound to this stored reading item.")}</EvidenceGroup>
      <EvidenceGroup label={t("Primary source")}><p>{t(event?.source ?? 'No source')}</p><p className="gi-mono mt-1 text-[9px] text-[var(--gi-text-muted)]">{t('Observed {date} · Publication date {publicationDate}', { date: signal?.observedAt?.value ?? t('unknown'), publicationDate: signal?.publishedAt?.value ?? t('unknown') })}</p></EvidenceGroup>
      <EvidenceGroup label={t("Portable content")}>{t("An audited source excerpt is available in the Reader. The full body is intentionally omitted from this packet.")}</EvidenceGroup>
      <EvidenceGroup label={t("Corroboration")}>{t("Not assessed.")}</EvidenceGroup>
      <EvidenceGroup label={t("Contradictions")}>{t("Not assessed.")}</EvidenceGroup>
    </div>
  )
}
