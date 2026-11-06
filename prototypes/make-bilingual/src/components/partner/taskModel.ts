export type TaskIntent = 'compare' | 'verify' | 'counterevidence'
export type TaskStatus = 'awaiting_review' | 'ready_for_handoff' | 'declined' | 'cancelled'

export interface PartnerContext {
  key: string
  label: string
  kind: 'article' | 'object' | 'excerpt'
  dataset: 'grounded' | 'synthetic'
  refs: readonly string[]
  sourceUrl: string | null
}

export interface TaskDraft {
  id: string
  intent: TaskIntent
  context: PartnerContext
  note: string
  status: TaskStatus
  review: 'pending' | 'allowed_in_demo' | 'denied_in_demo'
  execution: 'not_connected'
}

export function makeTaskDraft(id: string, intent: TaskIntent, context: PartnerContext, note: string): TaskDraft {
  return {
    id, intent,
    context: { ...context, refs: [...context.refs] },
    note: note.trim().slice(0, 1200),
    status: 'awaiting_review',
    review: 'pending',
    execution: 'not_connected',
  }
}

export function reviewTask(task: TaskDraft, decision: 'allow' | 'deny'): TaskDraft {
  if (task.status !== 'awaiting_review') return task
  return {
    ...task,
    status: decision === 'allow' ? 'ready_for_handoff' : 'declined',
    review: decision === 'allow' ? 'allowed_in_demo' : 'denied_in_demo',
  }
}

export function cancelTask(task: TaskDraft): TaskDraft {
  return task.status === 'awaiting_review' ? { ...task, status: 'cancelled' } : task
}
