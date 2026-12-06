import { useI18n } from '../../i18n/I18n'
import { ArrowLeft, ExternalLink } from 'lucide-react'
import { getEvidence, getRepositoryMention } from '../../data/readFixtureAdapter'
import { useAppState } from '../../state/AppState'

export function SourceExcerptReader() {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const selection = state.libraryReaderSelection
  if (!selection) return null

  const mention = selection.kind === 'repository_mention' ? getRepositoryMention(state.datasetClass, selection.id) : null
  const evidence = selection.kind === 'evidence' ? getEvidence(state.datasetClass, selection.id) : null
  const sourceUrl = evidence?.source.kind === 'external_source' ? evidence.source.url : null
  const sourceLabel = evidence?.source.kind === 'external_source'
    ? evidence.source.versionLabel ?? evidence.source.url
    : mention?.title ?? t('Source excerpt')
  const excerpt = mention?.excerpt ?? evidence?.quote ?? t('No excerpt was supplied.')
  const limitations = evidence?.limitations ?? []

  return <main className="h-full min-w-0 flex-1 overflow-y-auto bg-white p-8">
    <article className="mx-auto max-w-[680px]">
      <button className="gi-control mb-6 flex items-center gap-1 py-1 text-[11px]" onClick={() => dispatch({ type: 'CLOSE_LIBRARY_READER' })}><ArrowLeft size={13} />{t("Back to Library")}</button>
      <div className="mb-3 flex items-center gap-2"><span className="text-[9px] font-medium tracking-[.08em] text-[var(--gi-text-muted)]">{t("AUDITED EXCERPT")}</span><span className="text-[9px] text-[var(--gi-text-muted)]">{t(state.datasetClass.toUpperCase())}</span></div>
      <h1 className="mb-3 text-[28px] font-bold leading-[1.2] tracking-[-.02em]">{sourceLabel}</h1>
      <p className="mb-6 text-[11px] text-[var(--gi-text-secondary)]">{evidence?.scope ?? mention?.bodyAvailability}</p>
      <div className="mb-6 h-px bg-[var(--gi-border-default)]" />
      <blockquote className="text-[15px] leading-[1.65] text-[var(--gi-text-primary)]" lang="en" data-source-excerpt>{excerpt}</blockquote>
      {sourceUrl && <a className="gi-control mt-6 inline-flex items-center gap-1 py-1 text-[11px]" href={sourceUrl} target="_blank" rel="noreferrer">{t("Open original source")}{' '}<ExternalLink size={12} /></a>}
      {mention?.href && <p className="gi-mono mt-6 text-[9px] text-[var(--gi-text-muted)]">{t("Repository reference:")}{' '}{mention.href}</p>}
      {!!limitations.length && <section className="mt-8 border-t border-[var(--gi-border-soft)] pt-5"><h2 className="mb-2 text-[13px] font-semibold">{t("Limitations")}</h2>{limitations.map(value => <p key={value} className="mb-2 text-[11px] leading-[1.5] text-[var(--gi-text-secondary)]">{value}</p>)}</section>}
      <p className="mt-8 text-[11px] leading-[1.5] text-[var(--gi-text-muted)]">{t("The portable packet intentionally omits the full source body. This excerpt does not represent a complete paper or document.")}</p>
    </article>
  </main>
}
