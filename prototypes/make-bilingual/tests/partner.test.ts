import assert from 'node:assert/strict'
import { test } from 'node:test'
import { makeTaskDraft, reviewTask, cancelTask } from '../src/components/partner/taskModel.ts'

const context = () => ({
  key: 'stream:article-a',
  label: 'A source article',
  kind: 'article' as const,
  dataset: 'grounded' as const,
  refs: ['document-version:a'],
  sourceUrl: 'https://example.org/original',
})

test('a task draft freezes the exact context without modifying its source', () => {
  const selected = context()
  const task = makeTaskDraft('task-1', 'compare', selected, 'A personal investigation note')
  selected.label = 'A different selected object'
  selected.refs.push('document-version:b')
  assert.equal(task.context.label, 'A source article')
  assert.deepEqual(task.context.refs, ['document-version:a'])
  assert.equal(task.note, 'A personal investigation note')
  assert.equal(task.status, 'awaiting_review')
  assert.equal(task.execution, 'not_connected')
})

test('approving the permission preview never starts execution or promotes a fact', () => {
  const task = makeTaskDraft('task-1', 'verify', context(), '')
  const result = reviewTask(task, 'allow')
  assert.equal(result.status, 'ready_for_handoff')
  assert.equal(result.review, 'allowed_in_demo')
  assert.equal(result.execution, 'not_connected')
  assert.equal(task.status, 'awaiting_review')
  assert.deepEqual(reviewTask(result, 'deny'), result)
})

test('a rejected or cancelled draft cannot be approved on a later click', () => {
  const task = makeTaskDraft('task-2', 'counterevidence', context(), '')
  const rejected = reviewTask(task, 'deny')
  assert.equal(rejected.status, 'declined')
  assert.deepEqual(reviewTask(rejected, 'allow'), rejected)
  const cancelled = cancelTask(task)
  assert.equal(cancelled.status, 'cancelled')
  assert.deepEqual(reviewTask(cancelled, 'allow'), cancelled)
  assert.equal(cancelled.execution, 'not_connected')
})

test('all intents are explicit task drafts; blank or oversized notes are bounded', () => {
  for (const intent of ['compare', 'verify', 'counterevidence'] as const) {
    const draft = makeTaskDraft(`task-${intent}`, intent, context(), ' '.repeat(10))
    assert.equal(draft.intent, intent)
    assert.equal(draft.note, '')
    assert.equal(draft.review, 'pending')
  }
  assert.equal(makeTaskDraft('long', 'compare', context(), 'n'.repeat(3000)).note.length, 1200)
})
