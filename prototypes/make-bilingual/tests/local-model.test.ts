import assert from 'node:assert/strict'
import { test } from 'node:test'
import { attachCitation, citationFor, exportNote, draftAfterSave, forkDraft, currentEvidenceAllowed } from '../src/local/model.ts'

const source = { id: 'event-a', documentId: 'doc-a', versionId: 'version-a', contentHash: 'a'.repeat(64), representationId: 'representation-a', representationHash: 'c'.repeat(64), bodyStatus: 'available', title: 'Original source', sourceUrl: 'https://example.org/paper', publishedAt: null, capturedAt: '2026-01-01T00:00:00Z' }

test('citations bind exact versions; a newer version does not overwrite an older one', () => {
  const old = citationFor(source)
  const newer = citationFor({ ...source, versionId: 'version-b', contentHash: 'b'.repeat(64) })
  assert.equal(attachCitation([old], old).length, 1)
  assert.deepEqual(attachCitation([old], newer).map(item => item.versionId), ['version-a', 'version-b'])
  assert.equal(attachCitation([old], citationFor({ ...source, representationId: 'representation-b', representationHash: 'd'.repeat(64) })).length, 2)
  assert.throws(() => citationFor({ ...source, contentHash: null }), /readable/)
  assert.throws(() => citationFor({ ...source, bodyStatus: 'missing' }), /readable/)
  assert.throws(() => citationFor({ ...source, representationId: undefined }), /representation/)
})

test('export is a manual draft with exact source IDs, not model analysis or a verified fact', () => {
  const note = { id: 'note-a', revision: 2, title: 'A local note', text: 'My unanswered question.', sources: [citationFor(source)], createdAt: '2026-01-01', updatedAt: '2026-01-02', authorType: 'user', status: 'draft', canonicalMutation: false, modelUsed: false } as const
  const markdown = exportNote(note)
  assert.ok(markdown.includes('My unanswered question.'))
  assert.ok(markdown.includes('version-a'))
  assert.ok(markdown.includes('a'.repeat(64)))
  assert.ok(markdown.includes('representation-a'))
  assert.ok(markdown.includes('user-authored draft'))
  assert.ok(!markdown.includes('Verified finding'))
})

test('finishing an older save retains and rebases newer unsaved edits', () => {
  const submitted = { noteId: 'note-a', baseRevision: 1, title: 'Draft', text: 'First text', sources: [citationFor(source)] }
  const saved = { id: 'note-a', revision: 2 }
  assert.equal(draftAfterSave(submitted, submitted, saved), null)
  const edited = { ...submitted, text: '    New indented code must survive\n' }
  const retained = draftAfterSave(edited, submitted, saved)
  assert.ok(retained)
  assert.equal(retained.text, edited.text)
  assert.equal(retained.baseRevision, 2)
  const other = { ...edited, noteId: 'note-b' }
  assert.deepEqual(draftAfterSave(other, submitted, saved), other)
})

test('a conflict can be forked without deleting the original or unsaved text', () => {
  const draft = { noteId: 'note-a', baseRevision: 1, title: 'Draft', text: 'Keep me', sources: [citationFor(source)] }
  const fork = forkDraft(draft)
  assert.equal(fork.noteId, null)
  assert.equal(fork.baseRevision, 0)
  assert.equal(fork.text, 'Keep me')
  assert.equal(draft.noteId, 'note-a')
})

test('historical or unknown renderings cannot inherit latest-source evidence', () => {
  assert.equal(currentEvidenceAllowed({ currentVersion: true, currentRepresentation: true }), true)
  assert.equal(currentEvidenceAllowed({ currentVersion: true, currentRepresentation: false }), false)
  assert.equal(currentEvidenceAllowed({ currentVersion: false, currentRepresentation: true }), false)
  assert.equal(currentEvidenceAllowed({}), false)
})
