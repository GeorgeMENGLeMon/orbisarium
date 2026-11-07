import { lazy, Suspense, useEffect } from 'react'
import { I18nProvider, useI18n } from './i18n/I18n'
import { AppProvider, useAppState } from './state/AppState'
import { LibraryColumn } from './components/library/LibraryColumn'
import { TargetContext } from './components/library/TargetContext'
import { TargetProfile } from './components/library/TargetProfile'
import { SourceExcerptReader } from './components/reader/SourceExcerptReader'
import { OperationsDrawer } from './components/operations/OperationsDrawer'
import { Reader } from './components/reader/Reader'
import { NavRail } from './components/shell/NavRail'
import { ResizeDivider } from './components/shell/ResizeDivider'
import { StreamColumn } from './components/stream/StreamColumn'
import { ResearchPartner } from './components/partner/ResearchPartner'
const LocalWorkspace = lazy(() => import('./local/LocalWorkspace').then(module => ({ default: module.LocalWorkspace })))

function LocalLoading() {
  const { t } = useI18n()
  return <p role="status">{t('Loading local data…')}</p>
}

function StreamView() {
  const { state } = useAppState()
  return <div className="flex h-full min-w-0 flex-1 overflow-hidden">
    {state.paneVisibility.stream && <StreamColumn width={state.panes.stream} />}
    <ResizeDivider pane="stream" min={300} max={380} side="left" />
    <Reader contextWidth={state.panes.readerContext} contextVisible={state.paneVisibility.readerContext} />
    <ResizeDivider pane="readerContext" min={280} max={360} side="right" />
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

function WorkspaceInner() {
  const { state, dispatch } = useAppState()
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

  return <div className="flex h-screen w-full overflow-hidden bg-[var(--gi-bg-subtle)]">
    <NavRail />
    {state.activeWorkspace === 'stream' ? <StreamView /> : <LibraryView />}
    <ResearchPartner />
    <OperationsDrawer />
  </div>
}

export default function App() {
  const local = new URLSearchParams(location.search).get('mode') === 'local'
  return <I18nProvider><AppProvider>{local ? <Suspense fallback={<LocalLoading />}><LocalWorkspace /></Suspense> : <WorkspaceInner />}</AppProvider></I18nProvider>
}
