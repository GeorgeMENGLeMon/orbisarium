import { useI18n } from '../../i18n/I18n'
import { Home, Library, Settings2, UserRound } from 'lucide-react'
import { useAppState } from '../../state/AppState'
import { LanguageSwitch } from '../../i18n/I18n'

export function NavRail() {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  return (
    <nav className="flex h-full w-16 shrink-0 flex-col items-center gap-3 border-r border-[var(--gi-border-default)] bg-[var(--gi-bg-secondary)] pb-4 pt-6" aria-label={t("Primary")}>
      <button className="gi-control flex h-10 w-10 items-center justify-center" aria-label={t("Stream")} aria-pressed={state.activeWorkspace === 'stream'} onClick={() => dispatch({ type: 'SET_WORKSPACE', workspace: 'stream' })}><Home size={18} /></button>
      <button className="gi-control flex h-10 w-10 items-center justify-center" aria-label={t("Library")} aria-pressed={state.activeWorkspace === 'library'} onClick={() => dispatch({ type: 'SET_WORKSPACE', workspace: 'library' })}><Library size={18} /></button>
      <div className="flex-1" />
      <LanguageSwitch />
      <button className="gi-control flex h-10 w-10 items-center justify-center" aria-label={t("Operations")} aria-pressed={state.operationsOpen} onClick={() => dispatch({ type: 'TOGGLE_OPERATIONS' })}><Settings2 size={18} /></button>
      <button className="gi-control flex h-8 w-8 items-center justify-center rounded-full border border-[var(--gi-border-default)] bg-white" aria-label={t("Profile")}><UserRound size={15} /></button>
    </nav>
  )
}
