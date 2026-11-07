import { useRef, useState } from 'react'
import { ArrowRight, FilePlus2, FileText, Link2, Search } from 'lucide-react'
import { useI18n } from '../i18n/I18n'
import { useLocal } from './LocalState'

export function LocalPartner() {
  const { t } = useI18n()
  const data = useLocal()
  const [tab, setTab] = useState<'workpad' | 'notes'>('workpad')
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([])
  return <>
    <div className="gi-partner-tabs gi-local-partner-tabs" role="tablist" aria-label={t('Partner workspace')}>
      {(['workpad', 'notes'] as const).map((value, index) => <button key={value} ref={node => { tabRefs.current[index] = node }} type="button" className="gi-control" role="tab" id={`local-partner-tab-${value}`} aria-controls="local-partner-content" tabIndex={tab === value ? 0 : -1} aria-selected={tab === value} onClick={() => setTab(value)} onKeyDown={event => { if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) { event.preventDefault(); const next = event.key === 'Home' ? 0 : event.key === 'End' ? 1 : 1 - index; setTab(next === 0 ? 'workpad' : 'notes'); tabRefs.current[next]?.focus() } }}>{t(value === 'workpad' ? 'Workpad' : 'Research notes')}{value === 'notes' && ` ${data.notes.length}`}</button>)}
    </div>
    <div className="gi-partner-content" id="local-partner-content" role="tabpanel" aria-labelledby={`local-partner-tab-${tab}`}>
      {tab === 'workpad' ? <>
        <h3>{t('Local research')}</h3>
        <div className="gi-partner-intents">
          <button className="gi-control" type="button" disabled={data.saving || !data.source || data.source.bodyStatus !== 'available'} onClick={data.createDraft}><FilePlus2 size={16} /><span>{t(data.draft ? 'Continue unsaved draft' : 'Create research note')}</span><ArrowRight size={13} className="ml-auto" /></button>
          {data.draft && <button className="gi-control" type="button" disabled={data.saving || !data.source || data.source.bodyStatus !== 'available'} onClick={data.attachSource}><Link2 size={16} /><span>{t('Attach current source version')}</span></button>}
          <button className="gi-control" type="button" onClick={() => { setTab('notes') }}><FileText size={16} /><span>{t('Open saved research notes')}</span></button>
        </div>
        <label className="gi-partner-note-label" htmlFor="partner-local-search"><span className="flex items-center gap-1"><Search size={12} aria-hidden="true" />{t('Search local materials')}</span></label>
        <input id="partner-local-search" className="gi-input w-full p-2 text-[12px]" value={data.query} onChange={event => data.setQuery(event.target.value)} placeholder={t('Title, author or source')} />
        <div className="gi-local-search-results">{(data.timeline?.items ?? []).slice(0, 8).map(item => <button key={item.id} type="button" className="gi-flat-row" onClick={() => { void data.openSource(item); data.setPartnerClose(value => value + 1) }}><span>{item.title}</span><small>{item.sourceLabel}</small></button>)}</div>
        {data.timeline?.items.length === 0 && <p className="gi-partner-empty">{t('No local materials match.')}</p>}
        <p className="gi-partner-caption">{t('Manual research notes; no AI-generated conclusions.')}</p>
      </> : <>
        <h3>{t('Saved locally')}</h3>
        {!data.notes.length && <p className="gi-partner-empty">{t('No saved research notes yet.')}</p>}
        <div className="gi-local-search-results">{data.notes.map(note => <button type="button" key={note.id} className="gi-flat-row" onClick={() => { void data.openNote(note.id); data.setPartnerClose(value => value + 1) }}><span>{note.title}</span><small>{t('Revision {revision}', { revision: note.revision })}{' · '}{note.updatedAt}</small></button>)}</div>
      </>}
    </div>
  </>
}
