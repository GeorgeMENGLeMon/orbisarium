import { useEffect, useState } from 'react'
import { Search, X } from 'lucide-react'
import { NavRail } from '../components/shell/NavRail'
import { ResizeDivider } from '../components/shell/ResizeDivider'
import { OperationsDrawer } from '../components/operations/OperationsDrawer'
import { ResearchPartner } from '../components/partner/ResearchPartner'
import { useAppState } from '../state/AppState'
import { useI18n } from '../i18n/I18n'
import { localRequest, type EvidenceReport, type LibraryResult, type LibraryTarget } from './api'
import { LocalProvider, useLocal } from './LocalState'
import { LocalReader } from './LocalReader'
import { LocalPartner } from './LocalPartner'
import { currentEvidenceAllowed } from './model'

function LocalList() {
  const { t } = useI18n()
  const { state } = useAppState()
  const data = useLocal()
  const [searchOpen, setSearchOpen] = useState(false)
  const [libraryQuery, setLibraryQuery] = useState('')
  const [category, setCategory] = useState('all')
  const [targets, setTargets] = useState<LibraryTarget[]>([])
  const [libraryError, setLibraryError] = useState('')
  const library = state.activeWorkspace === 'library'
  const query = library ? libraryQuery : data.query
  useEffect(() => {
    if (!library || !data.ready) return
    let active = true
    const timer = setTimeout(() => {
      localRequest<LibraryResult>(`/library?category=${category}&q=${encodeURIComponent(libraryQuery)}`).then(value => {
        if (active) { setTargets(value.items as LibraryTarget[]); setLibraryError('') }
      }).catch(error => { if (active) setLibraryError(error.message) })
    }, 150)
    return () => { active = false; clearTimeout(timer) }
  }, [library, libraryQuery, category, data.ready])
  return <aside className="gi-local-list" style={{ width: library ? state.panes.libraryGraph : state.panes.stream }}>
    <header className="gi-local-list-header">
      {searchOpen || query ? <input className="gi-input" autoFocus aria-label={t(library ? 'Search local Library' : 'Search local materials')} placeholder={t('Title, author or source')} value={query} onChange={event => library ? setLibraryQuery(event.target.value) : data.setQuery(event.target.value)} /> : <h2>{t(library ? 'Library' : 'Stream')}</h2>}
      <button type="button" className="gi-control gi-local-icon" aria-label={t(searchOpen || query ? 'Close search' : 'Search local materials')} onClick={() => { if (searchOpen || query) { library ? setLibraryQuery('') : data.setQuery(''); setSearchOpen(false) } else setSearchOpen(true) }}>{searchOpen || query ? <X size={15} /> : <Search size={15} />}</button>
    </header>
    <div className="gi-local-filter-row">{library ? <select className="gi-input" aria-label={t('Target type')} value={category} onChange={event => setCategory(event.target.value)}>{[['all', 'All'], ['people', 'People'], ['labs', 'Labs & Teams']].map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}</select> : [['all', 'All'], ['unread', 'Unread'], ['saved', 'Saved']].map(([value, label]) => <button key={value} type="button" className="gi-control" aria-pressed={data.view === value} onClick={() => data.setView(value)}>{t(label)}</button>)}</div>
    <p className="gi-local-list-caption">{t('Local workspace')}{!library && data.timeline ? ` · ${data.timeline.total}` : ''}</p>
    <div className="gi-local-list-scroll">
      {data.error && <p role="alert" className="gi-local-error gi-local-mobile-error">{data.error}</p>}
      {library ? <>
        {libraryError && <p role="alert" className="gi-local-error">{libraryError}</p>}
        {!targets.length && !libraryError && <p className="gi-local-empty">{t('No local objects in this category.')}</p>}
        {targets.map(target => <button key={target.id} type="button" className="gi-flat-row gi-local-event" onClick={() => data.openTarget(target.id)}><span className="gi-local-entity-dot">{target.name.slice(0, 1)}</span><span><strong>{target.name}</strong><small>{t(target.kind)}{' · '}{target.activityCount}</small></span></button>)}
      </> : <>
        {data.timeline?.items.length === 0 && <p className="gi-local-empty">{t('No local materials match.')}</p>}
        {data.timeline?.items.map(item => <button key={item.id} type="button" className={`gi-flat-row gi-local-event${data.selection === 'source' && data.source?.id === item.id ? ' is-selected' : ''}`} onClick={() => data.openSource(item)}>
          <span className="gi-local-entity-dot">{(item.entities[0]?.name ?? item.sourceLabel).slice(0, 1)}</span><span><small>{item.entities[0]?.name ?? item.sourceLabel}</small><strong>{item.title}</strong><small>{t('Captured')}{' '}{item.capturedAt?.slice(0, 10) ?? t('Unknown')}{!item.state.read ? ` · ${t('Unread')}` : ''}</small></span>
        </button>)}
        {data.timeline?.nextOffset !== null && data.timeline && <p className="gi-local-list-caption">{t('Showing first {count} stored items', { count: data.timeline.items.length })}</p>}
      </>}
    </div>
  </aside>
}

function LocalContext() {
  const { t } = useI18n()
  const data = useLocal()
  const { state } = useAppState()
  const [evidence, setEvidence] = useState<EvidenceReport | null>(null)
  const [evidenceError, setEvidenceError] = useState('')
  useEffect(() => {
    setEvidence(null); setEvidenceError('')
    if (data.selection !== 'source' || !data.source || !currentEvidenceAllowed(data.source)) return
    let active = true
    const selected = data.source
    localRequest<EvidenceReport>(`/events/${encodeURIComponent(selected.id)}/evidence`).then(value => {
      if (!active) return
      if (value.versionId !== selected.versionId || value.contentHash !== selected.contentHash || value.claims.some(claim => !claim.quoteText || !selected.body?.includes(claim.quoteText))) { setEvidenceError('Evidence does not match the selected source text'); return }
      setEvidence(value)
    }).catch(error => { if (active) setEvidenceError(error.message) })
    return () => { active = false }
  }, [data.selection, data.source?.id, data.source?.versionId, data.source?.representationId, data.source?.representationHash])
  const citations = data.selection === 'draft' ? data.draft?.sources : data.selection === 'note' ? data.note?.sources : null
  return <aside className="gi-context-rail gi-local-context" style={{ width: state.panes.readerContext }}>
    <h2>{t('Context')}</h2>
    <section><h3>{t('Local workspace')}</h3><p>{t('Manual research notes; no AI-generated conclusions.')}</p></section>
    {data.selection === 'source' && data.source && <>
      <section><h3>{t('Source Health')}</h3><p>{t('Not rechecked during local reading.')}</p><p>{data.source.sourceLabel}</p></section>
      <section><h3>{t('Reader Quality')}</h3><p>{t(data.source.bodyStatus === 'available' ? 'Readable text stored locally' : 'Body unavailable')}</p></section>
      <section><h3>{t('Evidence')}</h3>{evidenceError ? <p role="alert">{t(evidenceError)}</p> : evidence?.claims.length ? evidence.claims.map(claim => <blockquote key={claim.id}><p>{claim.quoteText}</p><small>{t('Source-bound reference; not independent verification.')}</small></blockquote>) : <p>{t(currentEvidenceAllowed(data.source) ? 'No claim bound yet' : 'Evidence unavailable for this saved rendering')}</p>}</section>
      <section><h3>{t('Source version')}</h3><code>{data.source.versionId}</code><code>{data.source.contentHash ?? t('Unknown')}</code></section>
    </>}
    {citations && <section><h3>{t('Attached source versions')}</h3>{citations.map(citation => <div key={`${citation.versionId}:${citation.representationId ?? 'legacy'}`} className="gi-local-context-citation"><button type="button" className="gi-control" onClick={() => data.openCitation(citation)}>{citation.title ?? citation.eventId}</button><code>{citation.versionId}</code><code>{citation.representationId ?? t('Rendering version not recorded')}</code></div>)}</section>}
  </aside>
}

function LocalInner() {
  const { t } = useI18n()
  const { state } = useAppState()
  const data = useLocal()
  const label = data.selection === 'note' ? data.note?.title : data.selection === 'draft' ? data.draft?.title : data.selection === 'target' ? data.target?.identity.name : data.source?.title
  const context = label ? { key: data.selection === 'source' ? data.source?.versionId ?? 'local' : data.note?.id ?? 'local-note', label, kind: data.selection === 'source' ? 'article' as const : 'object' as const, dataset: 'grounded' as const, refs: data.selection === 'source' && data.source ? [data.source.id, data.source.versionId] : data.note ? [data.note.id] : [], sourceUrl: data.selection === 'source' ? data.source?.sourceUrl ?? null : null } : null
  return <div className={`gi-local-workspace${data.mobileReader ? ' is-reading' : ''}`}>
    <NavRail />
    {!data.ready ? <main className="gi-local-reader"><h1>{t(data.error ? 'Local backend unavailable' : 'Loading local data…')}</h1>{data.error && <p role="alert">{data.error}</p>}</main> : <>
      {state.paneVisibility[state.activeWorkspace === 'stream' ? 'stream' : 'libraryGraph'] && <LocalList />}
      <ResizeDivider pane={state.activeWorkspace === 'stream' ? 'stream' : 'libraryGraph'} min={300} max={380} side="left" />
      <div className="gi-local-reading-area">
        {data.error && <div role="alert" className="gi-local-alert">{data.error}<button type="button" className="gi-control gi-local-icon" aria-label={t('Dismiss error')} onClick={() => data.setError('')}><X size={14} /></button></div>}
        <LocalReader />
      </div>
      {state.paneVisibility.readerContext && <LocalContext />}
      <ResizeDivider pane="readerContext" min={260} max={360} side="right" />
      <ResearchPartner localContent={<LocalPartner />} localContext={context} openRequest={data.partnerOpen} closeRequest={data.partnerClose} />
    </>}
    <OperationsDrawer local />
  </div>
}

export function LocalWorkspace() { return <LocalProvider><LocalInner /></LocalProvider> }
