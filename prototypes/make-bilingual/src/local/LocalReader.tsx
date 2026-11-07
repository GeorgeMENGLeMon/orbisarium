import { useEffect, useRef } from 'react'
import { ArrowLeft, Bookmark, Download, ExternalLink, Pencil, Save } from 'lucide-react'
import { useI18n } from '../i18n/I18n'
import { useLocal } from './LocalState'
import { localRequest } from './api'
import { exportNote } from './model'
import { SourceMarkdown } from './Markdown'

export function LocalReader() {
  const { t } = useI18n()
  const data = useLocal()
  const reader = useRef<HTMLElement>(null)
  const pendingPosition = useRef<ReturnType<typeof setTimeout> | null>(null)
  const { source, note, draft, target, selection } = data
  useEffect(() => {
    if (reader.current) { reader.current.scrollTop = selection === 'source' ? source?.state.position ?? 0 : 0; reader.current.focus({ preventScroll: true }) }
  }, [selection, source?.versionId, note?.id, note?.revision])
  useEffect(() => () => { if (pendingPosition.current) clearTimeout(pendingPosition.current) }, [])
  const scroll = () => {
    if (selection !== 'source' || !source || source.currentVersion === false || source.currentRepresentation === false) return
    if (pendingPosition.current) clearTimeout(pendingPosition.current)
    const position = reader.current?.scrollTop ?? 0
    const { id, versionId } = source
    pendingPosition.current = setTimeout(() => {
      localRequest(`/events/${encodeURIComponent(id)}/state`, { position, versionId }, 'PATCH').catch(error => data.setError(error.message))
    }, 500)
  }
  const download = () => {
    if (!note) return
    const url = URL.createObjectURL(new Blob([exportNote(note)], { type: 'text/markdown;charset=utf-8' }))
    const link = document.createElement('a'); link.href = url; link.download = `${note.id}-r${note.revision}.md`; link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  return <main ref={reader} tabIndex={-1} onScroll={scroll} className="gi-local-reader" aria-busy={data.busy}>
    <button className="gi-control gi-local-back" type="button" onClick={() => data.setMobileReader(false)}><ArrowLeft size={15} />{t('Back to list')}</button>
    {data.busy && <p role="status" className="gi-local-meta">{t('Loading local data…')}</p>}
    {selection === 'source' && source && <article key={source.versionId}>
      <div className="gi-local-kicker">{t('Local source')}{source.currentVersion === false ? ` · ${t('Historical version')}` : source.currentRepresentation === false ? ` · ${t('Historical rendering')}` : ''}</div>
      <div className="gi-local-title-row"><h1>{source.title}</h1><button type="button" className="gi-control gi-local-icon" disabled={source.currentVersion === false} aria-label={t(source.state.saved ? 'Remove from saved' : 'Save article')} aria-pressed={source.state.saved} onClick={data.toggleSaved}><Bookmark size={17} fill={source.state.saved ? 'currentColor' : 'none'} /></button></div>
      <p className="gi-local-meta">{source.author ?? t('Author not supplied')}{' · '}{source.sourceLabel}</p>
      <p className="gi-local-meta">{t('Published')}{' '}{source.publishedAt ?? t('Unknown')}{' · '}{t('Captured')}{' '}{source.capturedAt ?? t('Unknown')}</p>
      {source.sourceUrl && <a className="gi-local-original" href={source.sourceUrl} target="_blank" rel="noreferrer">{t('Open original source')}<ExternalLink size={12} /></a>}
      <hr />
      {source.bodyStatus === 'available' && source.body ? <div data-local-source><SourceMarkdown text={source.body} /></div> : <p className="gi-local-empty">{t('The original body is not available locally.')}</p>}
    </article>}
    {selection === 'draft' && draft && <form className="gi-local-note-editor" onSubmit={event => { event.preventDefault(); void data.save() }}>
      <div className="gi-local-kicker">{t('Private manual draft')}</div>
      <label htmlFor="research-note-title">{t('Note title')}</label>
      <input id="research-note-title" className="gi-input" disabled={data.saving} maxLength={200} value={draft.title} onChange={event => data.setDraft({ ...draft, title: event.target.value })} />
      <label htmlFor="research-note-text">{t('Your question and working notes')}</label>
      <textarea id="research-note-text" className="gi-input" disabled={data.saving} maxLength={30000} value={draft.text} onChange={event => data.setDraft({ ...draft, text: event.target.value })} />
      <h2>{t('Attached source versions')}</h2>
      <ul className="gi-local-citations">{draft.sources.map(citation => <li key={`${citation.versionId}:${citation.representationId ?? 'legacy'}`}><span>{citation.title ?? citation.eventId}</span><code>{citation.versionId}</code><code>{citation.representationId ?? t('Rendering version not recorded')}</code></li>)}</ul>
      {data.saveConflict && <section className="gi-local-conflict" role="status"><p>{t('A newer revision exists. Your unsaved text is retained.')}</p><button type="button" className="gi-control" onClick={() => draft.noteId && data.openNote(draft.noteId)}>{t('Read latest saved revision')}</button><button type="button" className="gi-control" onClick={data.forkConflictedDraft}>{t('Save as a new research note')}</button></section>}
      <button className="gi-primary-control gi-local-save" type="submit" disabled={data.busy || data.saving || !draft.title.trim() || !draft.text.trim()}><Save size={14} />{t(data.saving ? 'Saving…' : 'Save research note')}</button>
    </form>}
    {selection === 'note' && note && <article>
      <div className="gi-local-kicker">{t('Private manual draft')}{' · '}{t('Revision {revision}', { revision: note.revision })}</div>
      <div className="gi-local-title-row"><h1>{note.title}</h1><div className="flex shrink-0"><button type="button" className="gi-control gi-local-icon" disabled={data.saving || note.sources.some(citation => !citation.representationId || !citation.representationHash)} title={note.sources.some(citation => !citation.representationId || !citation.representationHash) ? t('Rendering version not recorded') : undefined} aria-label={t(data.draft ? 'Continue unsaved draft' : 'Edit research note')} onClick={data.editNote}><Pencil size={16} /></button><button type="button" className="gi-control gi-local-icon" aria-label={t('Export Markdown')} onClick={download}><Download size={16} /></button></div></div>
      <p className="gi-local-meta">{t('Saved locally')}{' · '}{note.updatedAt}</p><hr />
      <div data-research-note><SourceMarkdown text={note.text} /></div>
      <h2>{t('Attached source versions')}</h2>
      <ul className="gi-local-citations">{note.sources.map(citation => <li key={`${citation.versionId}:${citation.representationId ?? 'legacy'}`}><button type="button" className="gi-control" onClick={() => data.openCitation(citation)}>{citation.title ?? citation.eventId}<ExternalLink size={12} /></button><code>{citation.versionId}</code><code>{citation.representationId ?? t('Rendering version not recorded')}</code><small>{t('Source-bound reference; not independent verification.')}</small></li>)}</ul>
      {note.revision > 1 && <button type="button" className="gi-control gi-local-previous" onClick={() => data.openNote(note.id, note.revision - 1)}>{t('Open previous revision')}</button>}
    </article>}
    {selection === 'target' && target && <article>
      <div className="gi-local-kicker">{t('Local Library')}{' · '}{t(target.identity.kind)}</div><h1>{target.identity.name}</h1>
      {target.identity.canonicalUrl && <a className="gi-local-original" href={target.identity.canonicalUrl} target="_blank" rel="noreferrer">{t('Open original source')}<ExternalLink size={12} /></a>}
      {target.whyTracked && <><h2>{t('Directory context')}</h2><p>{target.whyTracked}</p></>}
      <h2>{t('Research directions')}</h2><p>{target.topics.join(' · ') || t('Not supplied')}</p>
      <h2>{t('Sources')}</h2><ul className="gi-local-citations">{target.channels.map((channel, index) => <li key={index}><a href={channel.url} target="_blank" rel="noreferrer">{channel.type}</a><small>{channel.status}</small></li>)}</ul>
      <h2>{t('Local activity')}</h2><ul className="gi-local-citations">{target.activity.map(item => <li key={item.id}><button type="button" className="gi-control" onClick={() => data.openSource(item)}>{item.title}</button></li>)}</ul>
      <h2>{t('Coverage notes')}</h2>{target.gaps.map((gap, index) => <p key={index}>{gap}</p>)}
    </article>}
    {!source && !note && !target && !draft && !data.busy && <p className="gi-local-empty">{t('No local item selected.')}</p>}
  </main>
}
