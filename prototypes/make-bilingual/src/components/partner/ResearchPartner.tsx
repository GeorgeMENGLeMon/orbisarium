import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { ArrowRight, Check, CircleUserRound, ExternalLink, FileSearch, GitCompareArrows, Lightbulb, Link2, SearchCheck, ShieldCheck, Unplug, X } from 'lucide-react'
import { useI18n } from '../../i18n/I18n'
import { useAppState } from '../../state/AppState'
import { currentPartnerContext } from './currentContext'
import { cancelTask, makeTaskDraft, reviewTask, type TaskDraft, type TaskIntent, type PartnerContext } from './taskModel'

type Tab = 'workpad' | 'tasks' | 'findings' | 'review'
const tabs: Tab[] = ['workpad', 'tasks', 'findings', 'review']
const tabLabels = { workpad: 'Workpad', tasks: 'Tasks', findings: 'Findings', review: 'Review' }
const intents = [
  { id: 'compare', label: 'Explain and connect', icon: GitCompareArrows },
  { id: 'verify', label: 'Check original sources', icon: FileSearch },
  { id: 'counterevidence', label: 'Look for counterevidence', icon: SearchCheck },
] as const
const statusLabels = { awaiting_review: 'Awaiting review', ready_for_handoff: 'Ready for handoff', declined: 'Declined', cancelled: 'Cancelled' }
const plan = {
  compare: ['Read the attached material', 'Compare with existing questions and works', 'Separate supported links from open hypotheses'],
  verify: ['Locate the original version', 'Check dates, authorship and cited evidence', 'Record gaps and conflicting sources'],
  counterevidence: ['State the claim and its scope', 'Find competing explanations and negative results', 'Record what would change the conclusion'],
}

function PartnerAvatar({ small = false }: { small?: boolean }) {
  const { t } = useI18n()
  return <span className={`gi-partner-avatar${small ? ' is-small' : ''}`} aria-hidden="true">
    <CircleUserRound size={small ? 26 : 30} strokeWidth={1.25} />
    <span className="gi-partner-ai" lang="en">{t('AI')}</span>
  </span>
}

export function ResearchPartner({ localContent, localContext, openRequest = 0, closeRequest = 0 }: { localContent?: ReactNode; localContext?: PartnerContext | null; openRequest?: number; closeRequest?: number }) {
  const { t } = useI18n()
  const { state } = useAppState()
  const [open, setOpen] = useState(false)
  const [tab, setTab] = useState<Tab>('workpad')
  const [intent, setIntent] = useState<TaskIntent>('compare')
  const [note, setNote] = useState('')
  const [tasks, setTasks] = useState<TaskDraft[]>([])
  const [activeTask, setActiveTask] = useState<string | null>(null)
  const host = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const tabButtons = useRef<Array<HTMLButtonElement | null>>([])
  const serial = useRef(0)
  const context = localContent ? localContext ?? null : currentPartnerContext(state)
  const pending = tasks.filter(task => task.status === 'awaiting_review')
  const reviewQueue = [...pending.filter(task => task.id === activeTask), ...pending.filter(task => task.id !== activeTask)]

  const close = (restoreFocus: boolean) => {
    setOpen(false)
    if (restoreFocus) trigger.current?.focus()
  }

  useEffect(() => {
    if (!open) return
    closeButton.current?.focus()
    const outside = (event: PointerEvent) => {
      if (!host.current?.contains(event.target as Node)) setOpen(false)
    }
    const keyboard = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      setOpen(false)
      trigger.current?.focus()
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', keyboard)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', keyboard)
    }
  }, [open])

  useEffect(() => { if (state.operationsOpen) setOpen(false) }, [state.operationsOpen])
  useEffect(() => { if (openRequest > 0) setOpen(true) }, [openRequest])
  useEffect(() => { if (closeRequest > 0) setOpen(false) }, [closeRequest])

  const navigateTabs = (event: KeyboardEvent, index: number) => {
    let next: number
    if (event.key === 'ArrowRight') next = (index + 1) % tabs.length
    else if (event.key === 'ArrowLeft') next = (index + tabs.length - 1) % tabs.length
    else if (event.key === 'Home') next = 0
    else if (event.key === 'End') next = tabs.length - 1
    else return
    event.preventDefault()
    setTab(tabs[next])
    tabButtons.current[next]?.focus()
  }

  const prepare = () => {
    if (!context || tasks.length >= 5) return
    const task = makeTaskDraft(`partner-draft-${++serial.current}`, intent, context, note)
    setTasks(previous => [task, ...previous])
    setActiveTask(task.id)
    setNote('')
    setTab('review')
    tabButtons.current[3]?.focus()
  }

  const decide = (id: string, decision: 'allow' | 'deny') => {
    setTasks(previous => previous.map(task => task.id === id ? reviewTask(task, decision) : task))
    setActiveTask(id)
    setTab('tasks')
    tabButtons.current[1]?.focus()
  }

  const cancel = (id: string) => {
    setTasks(previous => previous.map(task => task.id === id ? cancelTask(task) : task))
    tabButtons.current[1]?.focus()
  }

  const draftLabel = (task: TaskDraft) => t('Task draft {number}', { number: task.id.replace('partner-draft-', '') })

  if (state.operationsOpen) return null
  return <div ref={host} className="gi-partner-host">
    <button ref={trigger} type="button" className="gi-control gi-partner-trigger" aria-label={t('Open research partner')} title={t('Research partner')} aria-haspopup="dialog" aria-controls={open ? 'research-partner-window' : undefined} aria-expanded={open} onClick={() => setOpen(value => !value)}>
      <PartnerAvatar />
    </button>
    {open && <section id="research-partner-window" className="gi-partner-window gi-popover" role="dialog" aria-modal="false" aria-labelledby="research-partner-title">
      <header className="gi-partner-header">
        <PartnerAvatar small />
        <div className="min-w-0 flex-1"><h2 id="research-partner-title">{t('Research partner')}</h2><p><Unplug size={11} />{t(localContent ? 'No model connected' : 'Execution not connected')}</p></div>
        <button ref={closeButton} type="button" className="gi-control gi-partner-icon" aria-label={t('Close research partner')} onClick={() => close(true)}><X size={16} /></button>
      </header>
      <div className="gi-partner-attached">
        <div><Link2 size={12} /><span>{t('Current context')}</span>{context && <span className="ml-auto">{t(localContent ? 'Local workspace' : context.dataset === 'synthetic' ? 'SYNTHETIC' : 'GROUNDED')}</span>}</div>
        <p data-partner-context>{context?.label ?? t('No selected material')}</p>
      </div>
      {localContent ?? <><div role="tablist" aria-label={t('Partner workspace')} className="gi-partner-tabs">
        {tabs.map((value, index) => <button key={value} ref={node => { tabButtons.current[index] = node }} type="button" role="tab" id={`partner-tab-${value}`} aria-controls={`partner-content-${value}`} aria-selected={tab === value} tabIndex={tab === value ? 0 : -1} className="gi-control" onClick={() => setTab(value)} onKeyDown={event => navigateTabs(event, index)}>
          {t(tabLabels[value])}{value === 'tasks' && ` ${tasks.length}`}{value === 'review' && ` ${pending.length}`}
        </button>)}
      </div>
      <div className="gi-partner-content" role="tabpanel" id={`partner-content-${tab}`} aria-labelledby={`partner-tab-${tab}`} tabIndex={0}>
        {tab === 'workpad' && <form onSubmit={event => { event.preventDefault(); prepare() }}>
          <h3>{t('Start from here')}</h3>
          <div className="gi-partner-intents">{intents.map(item => <button key={item.id} type="button" className="gi-control" aria-pressed={intent === item.id} onClick={() => setIntent(item.id)}><item.icon size={16} /><span>{t(item.label)}</span>{intent === item.id && <Check size={13} className="ml-auto" />}</button>)}</div>
          <label className="gi-partner-note-label" htmlFor="partner-note">{t('Task note')}<span aria-hidden="true">{t('Optional')}</span></label>
          <textarea id="partner-note" className="gi-input gi-partner-note" maxLength={1200} rows={3} placeholder={t('A question, a connection, or something to challenge…')} value={note} onChange={event => setNote(event.target.value)} />
          <button type="submit" className="gi-primary-control gi-partner-prepare" disabled={!context || tasks.length >= 5}>{t('Prepare task')}<ArrowRight size={14} /></button>
          {tasks.length >= 5 && <p className="gi-partner-caption" role="status">{t('Five task drafts retained for this visit.')}</p>}
        </form>}
        {tab === 'tasks' && <div className="gi-partner-task-list">
          {!tasks.length && <p className="gi-partner-empty">{t('No task drafts yet.')}</p>}
          {tasks.map(task => <details key={task.id} data-task-id={task.id} open={activeTask === task.id} onToggle={event => { if (event.currentTarget.open) setActiveTask(task.id) }} className="gi-partner-task">
            <summary><span>{t(intents.find(item => item.id === task.intent)!.label)}</span><span className="gi-partner-status">{t(statusLabels[task.status])}</span></summary>
            <p className="gi-partner-caption">{draftLabel(task)}</p>
            <p data-task-context className="gi-partner-task-context">{task.context.label}</p>
            <p className="gi-partner-caption">{t(task.context.dataset === 'synthetic' ? 'SYNTHETIC' : 'GROUNDED')}</p>
            {task.note && <p className="gi-partner-task-note">{task.note}</p>}
            <ol>{plan[task.intent].map(step => <li key={step}>{t(step)}</li>)}</ol>
            {task.status === 'awaiting_review' && <div className="gi-partner-task-actions"><button type="button" className="gi-control" onClick={() => { setActiveTask(task.id); setTab('review'); tabButtons.current[3]?.focus() }}>{t('Review permission')}</button><button type="button" className="gi-control" onClick={() => cancel(task.id)}>{t('Cancel draft')}</button></div>}
          </details>)}
        </div>}
        {tab === 'findings' && <div>
          <div className="gi-partner-empty-with-icon"><Lightbulb size={18} /><p>{t('No agent findings yet.')}</p></div>
          <h3>{t('Available material')}</h3>
          {context ? <div className="gi-partner-material"><p>{context.label}</p><p className="gi-partner-caption">{t(context.kind === 'article' || context.kind === 'excerpt' ? 'Stored excerpt; full body not included.' : 'Existing Library object; not a new agent finding.')}</p>
            <details><summary>{t('References')}</summary><ul className="gi-mono">{context.refs.map(ref => <li key={ref}>{ref}</li>)}</ul></details>
            {context.sourceUrl && /^https?:\/\//.test(context.sourceUrl) && <a href={context.sourceUrl} target="_blank" rel="noreferrer">{t('Open original source')}<ExternalLink size={12} /></a>}
          </div> : <p className="gi-partner-empty">{t('No selected material')}</p>}
        </div>}
        {tab === 'review' && <div>
          {!pending.length && <p className="gi-partner-empty">{t('Nothing waiting for review.')}</p>}
          {reviewQueue.map(task => <section key={task.id} className="gi-partner-review" role="region" aria-label={draftLabel(task)} data-review-task-id={task.id}>
            <div className="gi-partner-review-heading"><ShieldCheck size={16} /><h3>{t('Permission preview')}</h3></div>
            <p className="gi-partner-caption">{draftLabel(task)}</p>
            <p className="gi-partner-review-title">{t(intents.find(item => item.id === task.intent)!.label)}</p>
            <p className="gi-partner-task-context">{task.context.label}</p>
            {task.note && <p className="gi-partner-task-note">{task.note}</p>}
            <ul>{['Public sources only', 'No account access', 'No canonical writes'].map(value => <li key={value}>{t(value)}</li>)}</ul>
            <p className="gi-partner-caption">{t('Demo decisions stay here. No real task is authorized or started.')}</p>
            <div className="gi-partner-review-actions"><button type="button" className="gi-primary-control" onClick={() => decide(task.id, 'allow')}>{t('Allow in demo')}</button><button type="button" className="gi-control" onClick={() => decide(task.id, 'deny')}>{t('Decline')}</button></div>
          </section>)}
        </div>}
      </div>
      </>}
      <footer><span>{t(localContent ? 'Local workspace' : 'Prototype')}</span><span>{t('No model or collection connected')}</span></footer>
    </section>}
  </div>
}
