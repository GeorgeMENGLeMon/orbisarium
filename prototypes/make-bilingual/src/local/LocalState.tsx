import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { LocalApiError, localRequest, notesApi, type Entry, type ReaderEntry, type Timeline, type NoteCommand, type TargetProfile } from './api'
import { attachCitation, citationFor, draftAfterSave, forkDraft, type Citation, type NoteDraft, type ResearchNote } from './model'

type Selection = 'source' | 'note' | 'draft' | 'target'
type Source = ReaderEntry & { currentVersion?: boolean; representationId: string | null; representationHash: string | null; currentRepresentation?: boolean }

function useLocalData() {
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveConflict, setSaveConflict] = useState(false)
  const [timeline, setTimeline] = useState<Timeline | null>(null)
  const [query, setQuery] = useState('')
  const [view, setView] = useState('all')
  const [source, setSource] = useState<Source | null>(null)
  const [note, setNote] = useState<ResearchNote | null>(null)
  const [notes, setNotes] = useState<ResearchNote[]>([])
  const [draft, setDraft] = useState<NoteDraft | null>(null)
  const [target, setTarget] = useState<TargetProfile | null>(null)
  const [selection, setSelection] = useState<Selection>('source')
  const [partnerOpen, setPartnerOpen] = useState(0)
  const [partnerClose, setPartnerClose] = useState(0)
  const [mobileReader, setMobileReader] = useState(false)
  const sourceSequence = useRef(0)
  const command = useRef<{ fingerprint: string; value: NoteCommand } | null>(null)

  const fail = (value: unknown) => setError(value instanceof Error ? value.message : 'Local request failed')
  const locate = (kind: string, id: string, version?: string, representationId?: string | null, representationHash?: string | null) => {
    const url = new URL(location.href)
    for (const name of ['note', 'source', 'version', 'representation', 'representationHash']) url.searchParams.delete(name)
    url.searchParams.set(kind, id)
    if (version) url.searchParams.set('version', version)
    if (representationId && representationHash) { url.searchParams.set('representation', representationId); url.searchParams.set('representationHash', representationHash) }
    history.replaceState(null, '', url)
  }

  const openSource = async (entry: Pick<Entry, 'id'> & Partial<Pick<Entry, 'versionId'>>, version?: string, representationId?: string, representationHash?: string) => {
    const sequence = ++sourceSequence.current
    setBusy(true); setError('')
    try {
      const selectedVersion = version ?? entry.versionId ?? (await localRequest<ReaderEntry>(`/events/${encodeURIComponent(entry.id)}`)).versionId
      const params = representationId && representationHash ? `?representation_id=${encodeURIComponent(representationId)}&representation_hash=${encodeURIComponent(representationHash)}` : ''
      const result = await localRequest<Source>(`/workpad/sources/${encodeURIComponent(entry.id)}/versions/${encodeURIComponent(selectedVersion)}${params}`)
      if (sequence !== sourceSequence.current) return
      setSource(result); setSelection('source'); setMobileReader(true)
      locate('source', result.id, result.versionId, result.representationId, result.representationHash)
      if (result.currentVersion !== false && result.currentRepresentation !== false) {
        await localRequest(`/events/${encodeURIComponent(result.id)}/state`, { read: true, selected: true, versionId: result.versionId }, 'PATCH')
        setTimeline(previous => previous ? { ...previous, items: previous.items.map(item => item.id === result.id ? { ...item, state: { ...item.state, read: true } } : item) } : previous)
      }
    } catch (value) { if (sequence === sourceSequence.current) fail(value) }
    finally { if (sequence === sourceSequence.current) setBusy(false) }
  }

  const openNote = async (id: string, revision?: number) => {
    const sequence = ++sourceSequence.current
    setBusy(true); setError('')
    try {
      const result = await notesApi.get(id, revision)
      if (sequence !== sourceSequence.current) return
      setNote(result); setSelection('note'); setMobileReader(true); locate('note', id)
    } catch (value) { if (sequence === sourceSequence.current) fail(value) }
    finally { if (sequence === sourceSequence.current) setBusy(false) }
  }

  useEffect(() => {
    let active = true
    ;(async () => {
      try {
        const capabilities = await localRequest<{ enabled: boolean; modelCalls: boolean }>('/workpad/capabilities')
        if (!capabilities.enabled || capabilities.modelCalls) throw new Error('Manual local workpad capability required')
        const [items, stored] = await Promise.all([localRequest<Timeline>('/timeline'), notesApi.list()])
        if (!active) return
        setTimeline(items); setNotes(stored.items); setReady(true)
        const params = new URLSearchParams(location.search)
        if (params.get('note')) await openNote(params.get('note')!)
        else if (params.get('source')) await openSource({ id: params.get('source')! }, params.get('version') ?? undefined, params.get('representation') ?? undefined, params.get('representationHash') ?? undefined)
        else if (items.items.length) await openSource(items.items.find(item => item.id === items.selectedId) ?? items.items[0])
        if (!params.get('note') && !params.get('source')) setMobileReader(false)
      } catch (value) { if (active) fail(value) }
    })()
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!ready) return
    let active = true
    const timer = setTimeout(() => {
      localRequest<Timeline>(`/timeline?q=${encodeURIComponent(query)}&view=${view}`).then(result => { if (active) setTimeline(result) }).catch(value => { if (active) fail(value) })
    }, 180)
    return () => { active = false; clearTimeout(timer) }
  }, [query, view, ready])

  useEffect(() => {
    if (!draft) return
    const guard = (event: BeforeUnloadEvent) => { event.preventDefault() }
    window.addEventListener('beforeunload', guard)
    return () => window.removeEventListener('beforeunload', guard)
  }, [draft])

  const createDraft = () => {
    if (saving) return
    if (!draft && source) {
      try { setDraft({ noteId: null, baseRevision: 0, title: source.title, text: '', sources: [citationFor(source)] }) }
      catch (value) { fail(value); return }
    }
    setSelection('draft'); setMobileReader(true)
  }
  const editNote = () => {
    if (!note || saving) return
    if (!draft) setDraft({ noteId: note.id, baseRevision: note.revision, title: note.title, text: note.text, sources: [...note.sources] })
    setSelection('draft'); setMobileReader(true)
  }
  const attachSource = () => {
    if (!draft || !source || saving) return
    try { setDraft({ ...draft, sources: attachCitation(draft.sources, citationFor(source)) }) }
    catch (value) { fail(value) }
  }
  const save = async () => {
    if (!draft || !draft.title.trim() || !draft.text.trim() || busy || saving) return
    setBusy(true); setSaving(true); setSaveConflict(false); setError('')
    const submitted = draft
    const sequence = ++sourceSequence.current
    const payload = { ...draft, title: draft.title.trim(), text: draft.text, sources: draft.sources.map(({ eventId, versionId, contentHash, representationId, representationHash }) => ({ eventId, versionId, contentHash, representationId, representationHash })) }
    const fingerprint = JSON.stringify(payload)
    if (command.current?.fingerprint !== fingerprint) command.current = { fingerprint, value: { ...payload, commandId: crypto.randomUUID() } }
    try {
      const saved = await notesApi.save(command.current.value)
      setDraft(current => draftAfterSave(current, submitted, saved))
      if (sequence === sourceSequence.current) { setNote(saved); setSelection('note'); locate('note', saved.id) }
      setNotes((await notesApi.list()).items)
      command.current = null
    } catch (value) { setSaveConflict(value instanceof LocalApiError && value.status === 409 && value.message.includes('base revision conflict')); fail(value) }
    finally { setSaving(false); if (sequence === sourceSequence.current) setBusy(false) }
  }
  const toggleSaved = async () => {
    if (!source || source.currentVersion === false) return
    try {
      const saved = !source.state.saved
      await localRequest(`/events/${encodeURIComponent(source.id)}/state`, { saved, versionId: source.versionId }, 'PATCH')
      setSource(previous => previous?.id === source.id && previous.versionId === source.versionId ? { ...previous, state: { ...previous.state, saved } } : previous)
      setTimeline(previous => previous ? { ...previous, items: previous.items.map(item => item.id === source.id ? { ...item, state: { ...item.state, saved } } : item).filter(item => view !== 'saved' || item.state.saved), total: view === 'saved' && !saved ? Math.max(0, previous.total - 1) : previous.total } : previous)
    } catch (value) { fail(value) }
  }
  const openTarget = async (id: string) => {
    const sequence = ++sourceSequence.current
    setBusy(true); setError('')
    try { const result = await localRequest<TargetProfile>(`/targets/${encodeURIComponent(id)}`); if (sequence === sourceSequence.current) { setTarget(result); setSelection('target'); setMobileReader(true) } }
    catch (value) { if (sequence === sourceSequence.current) fail(value) }
    finally { if (sequence === sourceSequence.current) setBusy(false) }
  }
  return { ready, error, setError, busy, saving, saveConflict, timeline, query, setQuery, view, setView, source, note, notes, draft, setDraft, target, selection, partnerOpen, setPartnerOpen, partnerClose, setPartnerClose, mobileReader, setMobileReader,
    openSource, openNote, createDraft, editNote, attachSource, save, toggleSaved, openTarget,
    forkConflictedDraft: () => { if (draft && !saving) { setDraft(forkDraft(draft)); setSaveConflict(false); setError(''); command.current = null } },
    openCitation: (citation: Citation) => { if (!citation.representationId || !citation.representationHash) { setError('Readable representation was not recorded for this older citation'); return Promise.resolve() } return openSource({ id: citation.eventId }, citation.versionId, citation.representationId, citation.representationHash) } }
}

type LocalData = ReturnType<typeof useLocalData>
const Context = createContext<LocalData | null>(null)
export function LocalProvider({ children }: { children: ReactNode }) {
  const value = useLocalData()
  return <Context.Provider value={value}>{children}</Context.Provider>
}
export function useLocal() {
  const value = useContext(Context)
  if (!value) throw new Error('LocalProvider required')
  return value
}
