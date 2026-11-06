import { useI18n } from '../../i18n/I18n'
import { ExternalLink } from 'lucide-react'
import {
  getDatasetLabel,
  getRelationsForObject,
  objectDisplayName,
  resolveAssertion,
  resolveObject,
} from '../../data/readFixtureAdapter'
import { useAppState } from '../../state/AppState'

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  const { t } = useI18n()
  return <section className="border-t border-[var(--gi-border-soft)] pt-6">
    <h2 className="mb-2 text-[13px] font-semibold leading-[1.4]">{t(title)}</h2>
    <div className="text-[13px] leading-[1.5] text-[var(--gi-text-secondary)]">{children}</div>
  </section>
}

function dateLabel(date: { value: string; precision: string } | null, t: (message: string) => string) {
  return date ? `${date.value} · ${t(date.precision)}` : t('Unknown')
}

export function TargetProfile() {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const entity = resolveObject(state.datasetClass, state.selectedObject)
  if (!entity) return <main className="flex flex-1 items-center justify-center bg-white text-[13px] text-[var(--gi-text-muted)]">{t('This object is not available in {dataset}.', { dataset: t(getDatasetLabel(state.datasetClass)) })}</main>

  const currentFacts = entity.currentFactRefs.map(ref => resolveAssertion(state.datasetClass, ref)).filter(Boolean)
  const relations = getRelationsForObject(state.datasetClass, entity.ref)

  return <main className="h-full min-w-0 flex-1 overflow-y-auto border-r border-[var(--gi-border-default)] bg-white px-8 py-8">
    <div className="mx-auto max-w-[680px] space-y-6">
      <header className="flex items-start gap-4">
        {entity.portrait
          ? <img className="h-10 w-10 rounded-full object-cover" src={entity.portrait.url} alt="" />
          : <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[var(--gi-text-primary)] text-[13px] font-semibold text-white">{entity.displayName.slice(0, 1).toUpperCase()}</div>}
        <div className="min-w-0 flex-1">
          <div className="mb-1 flex items-center gap-2">
            <span className="text-[9px] font-medium tracking-[.08em] text-[var(--gi-text-muted)]">{t(getDatasetLabel(state.datasetClass))}</span>
            <span className="text-[9px] text-[var(--gi-text-muted)]">{t(entity.ref.kind)}</span>
          </div>
          <h1 className="text-[28px] font-bold leading-[1.15] tracking-[-.02em]">{entity.displayName}</h1>
          <p className="mt-2 text-[11px] text-[var(--gi-text-secondary)]">{t('As of {date} · freshness {freshness}', { date: dateLabel(entity.asOf, t), freshness: t(entity.freshness) })}</p>
          {entity.canonicalUrl && <a className="gi-control mt-2 inline-flex items-center gap-1 px-1 py-1 text-[11px]" href={entity.canonicalUrl} target="_blank" rel="noreferrer">{t("Open original")}{' '}<ExternalLink size={11} /></a>}
        </div>
      </header>

      {entity.workMetadata && <Section title={t("Work")}>
        <p>{t(entity.workMetadata.workType)}</p>
        {entity.workMetadata.authorNames && <p className="mt-2">{entity.workMetadata.authorNames.join(', ')}</p>}
        <p className="mt-2">{dateLabel(entity.workMetadata.publishedAt, t)}</p>
        {entity.workMetadata.publicationDateBasis && <p className="mt-1 text-[11px] text-[var(--gi-text-muted)]">{t(entity.workMetadata.publicationDateBasis.replace(/_/g, ' '))}</p>}
      </Section>}

      {entity.directory?.rationale && <Section title={t("Directory context")}><p>{entity.directory.rationale}</p></Section>}

      {!!currentFacts.length && <Section title={t("Current facts")}>
        <div className="space-y-3">{currentFacts.map(assertion => {
          if (!assertion) return null
          const value = assertion.object.kind === 'reference'
            ? objectDisplayName(state.datasetClass, assertion.object.ref)
            : String(assertion.object.value)
          return <div key={`${assertion.id}@${assertion.revision}`}>
            <p className="font-medium text-[var(--gi-text-primary)]">{assertion.predicate.replace(/_/g, ' ')} · {value}</p>
            <p className="mt-1 text-[11px]">{t('Valid from {from} to {to}', { from: dateLabel(assertion.validFrom, t), to: dateLabel(assertion.validTo, t) })}</p>
          </div>
        })}</div>
      </Section>}

      {!!entity.researchDirectionRefs.length && <Section title={t("Research directions")}>
        <div className="flex flex-wrap gap-x-3 gap-y-1">{entity.researchDirectionRefs.map(ref => <button key={ref.id} className="gi-control py-1 text-left" onClick={() => dispatch({ type: 'OPEN_LIBRARY_OBJECT', object: ref })}>{objectDisplayName(state.datasetClass, ref)}</button>)}</div>
      </Section>}

      {!!entity.recommendedWorkRefs.length && <Section title={t("Recommended reading")}>
        <div className="space-y-2">{entity.recommendedWorkRefs.map(ref => <button key={ref.id} className="gi-control flex w-full items-center justify-between py-1 text-left" onClick={() => dispatch({ type: 'OPEN_LIBRARY_OBJECT', object: ref })}><span>{objectDisplayName(state.datasetClass, ref)}</span><span className="text-[9px]">{t(ref.kind)}</span></button>)}</div>
      </Section>}

      {!!relations.length && <Section title={t("Local connections")}>
        <div className="space-y-2">{relations.map(relation => {
          const other = relation.from.id === entity.ref.id ? relation.to : relation.from
          return <button key={relation.id} className="gi-control flex w-full items-start justify-between gap-3 py-2 text-left" onClick={() => dispatch({ type: 'SELECT_RELATION', id: relation.id })}>
            <span><span className="font-medium text-[var(--gi-text-primary)]">{relation.label}</span><span className="mt-1 block text-[11px]">{objectDisplayName(state.datasetClass, other)}</span></span>
            <span className="text-[9px]">{t(relation.epistemicCategory)}</span>
          </button>
        })}</div>
      </Section>}

      {!!entity.sourceChannels.length && <Section title={t("Sources")}>
        <div className="space-y-2">{entity.sourceChannels.map(channel => <div key={`${channel.type}-${channel.url}`} className="flex items-start justify-between gap-3"><a href={channel.url} target="_blank" rel="noreferrer" className="break-all">{t(channel.type)}</a><span className="text-[9px]">{t(channel.captureStatus)}</span></div>)}</div>
      </Section>}

      {!!entity.gaps.length && <Section title={t("Coverage notes")}><div className="space-y-2">{entity.gaps.map(gap => <p key={gap.code}>{gap.detail}</p>)}</div></Section>}
    </div>
  </main>
}
