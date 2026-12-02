import { lazy, Suspense, useEffect, useLayoutEffect, useReducer, useRef, useState, useSyncExternalStore } from 'react'
import { ArrowLeft, BookOpen } from 'lucide-react'
import { I18nProvider, useI18n } from './i18n/I18n'
import { AppProvider, useAppState } from './state/AppState'
import { ReadingContinuityContext, type ReadingContinuity } from './state/readingContinuity'
import { LibraryColumn } from './components/library/LibraryColumn'
import { TargetContext } from './components/library/TargetContext'
import { TargetProfile } from './components/library/TargetProfile'
import { SourceExcerptReader } from './components/reader/SourceExcerptReader'
import { OperationsDrawer } from './components/operations/OperationsDrawer'
import { Reader } from './components/reader/Reader'
import { NavRail } from './components/shell/NavRail'
import { ResizeDivider } from './components/shell/ResizeDivider'
import { StreamColumn, type StreamScanView } from './components/stream/StreamColumn'
import { ARRIVAL_SAMPLES, arrivalReducer, initialArrivalState, type ArrivalDemo } from './components/stream/arrivalDemo'
import { ResearchPartner } from './components/partner/ResearchPartner'
const LocalWorkspace = lazy(() => import('./local/LocalWorkspace').then(module => ({ default: module.LocalWorkspace })))

function LocalLoading() {
  const { t } = useI18n()
  return <p role="status">{t('Loading local data…')}</p>
}

const narrowStreamQuery = '(max-width: 760px)'
const adaptiveStreamQuery = '(max-width: 900px)'
function streamWidth(query: string) {
  return {
    read: () => matchMedia(query).matches,
    subscribe: (notify: () => void) => {
      const media = matchMedia(query)
      media.addEventListener('change', notify)
      return () => media.removeEventListener('change', notify)
    },
  }
}
const narrowWidth = streamWidth(narrowStreamQuery)
const adaptiveWidth = streamWidth(adaptiveStreamQuery)

function StreamView({ arrival, focusedDemo, adaptive, scan }: {
  arrival?: ArrivalDemo
  focusedDemo: boolean
  adaptive: boolean
  scan?: { history: readonly string[]; record: (id: string) => void }
}) {
  const { state } = useAppState()
  const { t } = useI18n()
  const width = adaptive ? adaptiveWidth : narrowWidth
  const narrow = useSyncExternalStore(width.subscribe, width.read)
  const [opened, setOpened] = useState<string | null>(null)
  const [scanView, setScanView] = useState<StreamScanView>('timeline')
  const view = useRef<HTMLDivElement>(null)
  const focusBack = useRef<string | null>(null)
  const focusReader = useRef(false)
  const canFocus = Boolean((scan || (arrival && focusedDemo)) && narrow)
  const focused = canFocus && opened !== null
  const demoItem = arrival && ARRIVAL_SAMPLES.slice(0, arrival.state.revealed).find(item => item.id === state.selectedEventId)

  useLayoutEffect(() => {
    if (focused && focusReader.current) {
      view.current?.querySelector<HTMLElement>('[data-arrival-reader]')?.focus({ preventScroll: true })
      focusReader.current = false
    } else if (!focused && focusBack.current) {
      const list = view.current?.querySelector<HTMLElement>('[data-arrival-timeline]')
      const row = list?.querySelector<HTMLElement>(`[data-stream-item="${CSS.escape(focusBack.current)}"]`)
      const target = row ?? list
      target?.focus({ preventScroll: true })
      focusBack.current = null
    }
  }, [focused])

  const openFocused = (id: string) => {
    if (scan && scanView === 'timeline') scan.record(id)
    focusReader.current = canFocus
    setOpened(id)
  }
  const back = () => {
    focusBack.current = opened
    setOpened(null)
  }
  const reader = <Reader contextWidth={state.panes.readerContext} contextVisible={state.paneVisibility.readerContext} demoItem={demoItem} adaptive={adaptive} />
  return <div ref={view} data-focused-reading={focused || undefined} className={`flex h-full min-w-0 flex-1 overflow-hidden${arrival ? ' gi-arrival-stream-view' : ''}${scan ? ' gi-mail-stream-view' : ''}`}>
    {!focused && (state.paneVisibility.stream || canFocus) && <StreamColumn width={state.panes.stream} arrival={arrival} onOpen={scan || canFocus ? openFocused : undefined}
      scan={scan && { view: scanView, history: scan.history, setView: setScanView }} />}
    {!canFocus && <ResizeDivider pane="stream" min={300} max={380} side="left" />}
    {focused ? <div className="gi-focused-reader">
      <header><button type="button" className="gi-control" onClick={back}><ArrowLeft size={16} aria-hidden="true" />{t('Back to Stream')}</button></header>
      {reader}
    </div> : !canFocus ? (
      scan && !scan.history.includes(state.selectedEventId) ? <main className="gi-mail-reader-empty">
        <BookOpen size={24} strokeWidth={1.5} aria-hidden="true" />
        <h2>{t('No article selected')}</h2>
      </main> : reader
    ) : null}
    {!canFocus && <ResizeDivider pane="readerContext" min={280} max={360} side="right" />}
  </div>
}

function LibraryView() {
  const { state } = useAppState()
  return <div className="flex h-full min-w-0 flex-1 overflow-hidden">
    {state.paneVisibility.libraryGraph && <LibraryColumn width={state.panes.libraryGraph} />}
    <ResizeDivider pane="libraryGraph" min={300} max={380} side="left" />
    {state.libraryReaderSelection ? <SourceExcerptReader /> : <TargetProfile />}
    <ResizeDivider pane="targetContext" min={300} max={380} side="right" />
    {state.paneVisibility.targetContext && <TargetContext width={state.panes.targetContext} />}
  </div>
}

const mailReplayState = { ...initialArrivalState, received: ARRIVAL_SAMPLES.length, revealed: ARRIVAL_SAMPLES.length }

function WorkspaceInner({ arrivalDemo = false, focusedDemo = false, adaptive = false, mail = false }: {
  arrivalDemo?: boolean; focusedDemo?: boolean; adaptive?: boolean; mail?: boolean
}) {
  const { state, dispatch } = useAppState()
  const [arrivalState, dispatchArrival] = useReducer(arrivalReducer, mail && !arrivalDemo ? mailReplayState : initialArrivalState)
  const [history, setHistory] = useState<string[]>([])
  const reading = useRef<ReadingContinuity | undefined>(undefined)
  if ((arrivalDemo || mail) && !reading.current) reading.current = { articles: new Map() }
  const record = (id: string) => setHistory(ids => ids[0] === id ? ids : [id, ...ids.filter(previous => previous !== id)])
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement
      if (target.matches('input, textarea, [contenteditable="true"]') || event.metaKey || event.ctrlKey || event.altKey) return
      if (event.key === '[' && state.activeWorkspace === 'stream') dispatch({ type: 'TOGGLE_PANE', pane: 'stream' })
      if (event.key === '[' && state.activeWorkspace === 'library') dispatch({ type: 'TOGGLE_PANE', pane: 'libraryGraph' })
      if (event.key === ']') dispatch({
        type: 'TOGGLE_PANE',
        pane: state.activeWorkspace === 'stream' ? 'readerContext' : 'targetContext',
      })
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [state.activeWorkspace, state.graphMode, dispatch])

  return <div data-reader-theme={adaptive && state.activeWorkspace === 'stream' ? 'system' : undefined}
    className={`flex h-screen w-full overflow-hidden bg-[var(--gi-bg-subtle)]${arrivalDemo && focusedDemo ? ' gi-focused-shell' : ''}${adaptive ? ' gi-adaptive-shell' : ''}`}>
    <NavRail />
    <ReadingContinuityContext.Provider value={reading.current}>
      {state.activeWorkspace === 'stream' ? <StreamView focusedDemo={focusedDemo} adaptive={adaptive}
        scan={mail ? { history, record } : undefined}
        arrival={arrivalDemo || mail ? { state: arrivalState, dispatch: dispatchArrival, preloaded: mail && !arrivalDemo } : undefined} /> : <LibraryView />}
    </ReadingContinuityContext.Provider>
    <ResearchPartner />
    <OperationsDrawer />
  </div>
}

export default function App() {
  const query = new URLSearchParams(location.search)
  const local = query.get('mode') === 'local'
  const arrival = query.get('demo') === 'arrival'
  const mail = query.get('reading') === 'mail'
  const adaptive = mail || (arrival && query.get('reading') === 'adaptive')
  return <I18nProvider><AppProvider>{local ? <Suspense fallback={<LocalLoading />}><LocalWorkspace /></Suspense> : <WorkspaceInner arrivalDemo={arrival} focusedDemo={adaptive || query.get('reading') === 'focused'} adaptive={adaptive} mail={mail} />}</AppProvider></I18nProvider>
}
