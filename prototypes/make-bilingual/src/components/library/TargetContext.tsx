import { useI18n } from '../../i18n/I18n'
import { ArrowLeft, ExternalLink } from 'lucide-react'
import {
  getDatasetLabel,
  getEvidence,
  getRelation,
  getRelationsForObject,
  objectDisplayName,
  resolveAssertion,
  resolveObject,
} from '../../data/readFixtureAdapter'
import { useAppState } from '../../state/AppState'

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  const { t } = useI18n()
  return <section className="border-b border-[var(--gi-border-soft)] pb-4 last:border-0"><h3 className="mb-2 text-[13px] font-semibold">{t(title)}</h3><div className="text-[11px] leading-[1.5] text-[var(--gi-text-secondary)]">{children}</div></section>
}

function EvidenceView() {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const evidence = state.selectedEvidenceId ? getEvidence(state.datasetClass, state.selectedEvidenceId) : null
  if (!evidence) return <p className="text-[11px] text-[var(--gi-text-muted)]">{t("No evidence was supplied.")}</p>
  const sourceLabel = evidence.source.kind === 'external_source'
    ? evidence.source.versionLabel ?? evidence.source.url
    : evidence.source.kind === 'document_version'
      ? evidence.source.versionId
      : evidence.source.kind === 'repository'
        ? evidence.source.path
        : evidence.source.caseId
  const sourceUrl = evidence.source.kind === 'external_source' ? evidence.source.url : null
  return <div className="space-y-5">
    <button className="gi-control flex items-center gap-1 py-1 text-[11px]" onClick={() => dispatch({ type: 'SELECT_EVIDENCE', id: null })}><ArrowLeft size={13} />{t("Back to relationship")}</button>
    <h2 className="text-[15px] font-semibold">{t("Evidence")}</h2>
    <Group title={t("Source")}><p>{sourceLabel}</p>{sourceUrl && <a className="mt-2 inline-flex items-center gap-1" href={sourceUrl} target="_blank" rel="noreferrer">{t("Open original")}{' '}<ExternalLink size={11} /></a>}</Group>
    <Group title={t("Audited excerpt")}><blockquote className="text-[var(--gi-text-primary)]" lang="en" data-source-excerpt>“{evidence.quote ?? t('No quote supplied.')}”</blockquote></Group>
    <Group title={t("Scope")}><p>{evidence.scope}</p></Group>
    {!!evidence.limitations.length && <Group title={t("Limitations")}><div className="space-y-2">{evidence.limitations.map(value => <p key={value}>{value}</p>)}</div></Group>}
    <button className="gi-control py-1 text-[11px] font-medium" onClick={() => dispatch({ type: 'OPEN_LIBRARY_READER', selection: { kind: 'evidence', id: evidence.id } })}>{t("Read excerpt")}</button>
  </div>
}

export function TargetContext({ width = 320 }: { width?: number }) {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  if (state.selectedEvidenceId) return <aside className="gi-context-rail h-full shrink-0 overflow-y-auto px-4 py-6" style={{ width }}><EvidenceView /></aside>

  const entity = resolveObject(state.datasetClass, state.selectedObject)
  const relation = state.selectedRelationId ? getRelation(state.datasetClass, state.selectedRelationId) : null
  const assertion = relation ? resolveAssertion(state.datasetClass, relation.assertion) : null
  const relations = getRelationsForObject(state.datasetClass, state.selectedObject)

  return <aside className="gi-context-rail h-full shrink-0 space-y-6 overflow-y-auto px-4 py-6" style={{ width }}>
    <div className="flex flex-wrap items-center justify-between gap-2 pr-12"><h2 className="text-[15px] font-semibold">{t("Target context")}</h2><span className="text-[9px] font-medium tracking-[.08em] text-[var(--gi-text-muted)]">{t(getDatasetLabel(state.datasetClass))}</span></div>
    {relation ? <>
      <Group title={t("Relationship")}>
        <p className="font-medium text-[var(--gi-text-primary)]">{objectDisplayName(state.datasetClass, relation.from)} → {objectDisplayName(state.datasetClass, relation.to)}</p>
        <p className="mt-1">{relation.label} · {t(relation.epistemicCategory)}</p>
        <p className="mt-2">{relation.explanation}</p>
      </Group>
      <Group title={t("Why connected?")}>
        <details>
          <summary className="gi-disclosure cursor-pointer font-medium text-[var(--gi-text-primary)]">{t("Inspect source and verification")}</summary>
          <div className="mt-3 space-y-2">
            <p>{relation.verification.rationale}</p>
            <p>{t('Basis: {basis}', { basis: t(relation.verification.basis.replace(/_/g, ' ')) })}</p>
            {assertion && <p>{t('Assertion {id} · revision {revision} · as of {date}', { id: assertion.id, revision: assertion.revision, date: assertion.asOf.value })}</p>}
          </div>
        </details>
      </Group>
      <Group title={t("Evidence")}>
        {relation.evidenceIds.length
          ? relation.evidenceIds.map(id => <button key={id} className="gi-control block py-1 text-left font-medium" onClick={() => dispatch({ type: 'SELECT_EVIDENCE', id })}>{t('Open {name}', { name: id })}</button>)
          : <p>{t("No evidence was supplied for this relation.")}</p>}
      </Group>
    </> : <>
      <Group title={t("Target")}><p className="font-medium text-[var(--gi-text-primary)]">{entity?.displayName ?? state.selectedObject.id}</p><p className="mt-1">{t(state.selectedObject.kind)}</p></Group>
      <Group title={t("Freshness")}><p>{t('As of {date}', { date: entity?.asOf.value ?? t('Unknown') })}</p><p className="mt-1">{t(entity?.freshness ?? 'unknown')}</p></Group>
      <Group title={t("Connections")}><p>{relations.length ? t(relations.length === 1 ? '{count} exact stored relation' : '{count} exact stored relations', { count: relations.length }) : t('No stored relations for this object.')}</p></Group>
      {!!entity?.sourceChannels.length && <Group title={t("Source coverage")}><p>{entity.sourceChannels.map(channel => `${t(channel.type)} · ${t(channel.captureStatus)}`).join(' · ')}</p></Group>}
    </>}
  </aside>
}
