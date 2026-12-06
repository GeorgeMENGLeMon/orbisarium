import { useI18n } from '../../i18n/I18n'
import { X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { fixtureMeta } from '../../data/readFixtureAdapter'
import { useAppState } from '../../state/AppState'

export function OperationsDrawer({ local = false }: { local?: boolean }) {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!state.operationsOpen) return
    const onPointerDown = (event: PointerEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) dispatch({ type: 'TOGGLE_OPERATIONS' })
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') dispatch({ type: 'TOGGLE_OPERATIONS' })
    }
    document.addEventListener('pointerdown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [dispatch, state.operationsOpen])
  if (!state.operationsOpen) return null

  return <>
    <div className="fixed inset-0 z-40 bg-black/10" aria-hidden="true" />
    <aside ref={ref} className="gi-operations-drawer fixed bottom-0 right-0 top-0 z-50 flex w-[420px] flex-col bg-white">
      <header className="flex items-center justify-between border-b border-[var(--gi-border-default)] px-5 py-4">
        <h2 className="text-[15px] font-semibold">{t("Operations")}</h2>
        <button className="gi-control flex h-8 w-8 items-center justify-center" onClick={() => dispatch({ type: 'TOGGLE_OPERATIONS' })} aria-label={t("Close operations")}><X size={15} /></button>
      </header>
      <div className="space-y-6 p-5">
        <section>
          <h3 className="mb-2 text-[13px] font-semibold">{t(local ? 'Local workspace' : 'Offline fixture')}</h3>
          <p className="text-[11px] leading-[1.5] text-[var(--gi-text-secondary)]">{t(local ? 'Manual local reading and notes. Collection, models and canonical writes are disabled.' : 'This prototype reads the attached packet only. Monitoring, collection, CPA, and backend operations are not connected.')}</p>
        </section>
        <section className="border-t border-[var(--gi-border-soft)] pt-5">
          <h3 className="mb-2 text-[13px] font-semibold">{t("Contract")}</h3>
          {local ? <p className="text-[11px] text-[var(--gi-text-secondary)]">{t('Existing Workbench API and local Dossier storage')}</p> : <p className="gi-mono text-[9px] leading-[1.6] text-[var(--gi-text-muted)]">{fixtureMeta.contractVersion}<br />{fixtureMeta.exportVersion}<br />{t("Prepared")}{' '}{fixtureMeta.preparedOn}</p>}
        </section>
      </div>
    </aside>
  </>
}
