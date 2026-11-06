export interface Citation {
  eventId: string
  documentId?: string
  versionId: string
  contentHash: string
  representationId?: string
  representationHash?: string
  title?: string
  sourceUrl?: string | null
  publishedAt?: string | null
  capturedAt?: string | null
}

export interface ResearchNote {
  id: string
  revision: number
  title: string
  text: string
  sources: readonly Citation[]
  createdAt: string
  updatedAt: string
  authorType: 'user'
  status: 'draft'
  canonicalMutation: false
  modelUsed: false
}

export interface NoteDraft {
  noteId: string | null
  baseRevision: number
  title: string
  text: string
  sources: Citation[]
}

export function citationFor(source: { id: string; documentId: string; versionId: string; contentHash: string | null; representationId?: string | null; representationHash?: string | null; bodyStatus: string; title: string; sourceUrl: string | null; publishedAt: string | null; capturedAt: string | null }): Citation {
  if (source.bodyStatus !== 'available' || !source.contentHash) throw new Error('Choose a readable source version')
  if (!source.representationId || !source.representationHash) throw new Error('Choose a readable representation version')
  return { eventId: source.id, documentId: source.documentId, versionId: source.versionId, contentHash: source.contentHash, representationId: source.representationId, representationHash: source.representationHash, title: source.title, sourceUrl: source.sourceUrl, publishedAt: source.publishedAt, capturedAt: source.capturedAt }
}

export function attachCitation(sources: readonly Citation[], next: Citation): Citation[] {
  if (sources.some(item => item.eventId === next.eventId && item.versionId === next.versionId && item.contentHash === next.contentHash && item.representationId === next.representationId && item.representationHash === next.representationHash)) return [...sources]
  if (sources.length >= 8) throw new Error('Eight source versions maximum')
  return [...sources, next]
}

export function exportNote(note: ResearchNote): string {
  return `# ${note.title}\n\nPrivate user-authored draft · ${note.id} · revision ${note.revision}\nNo model analysis or canonical fact promotion.\n\n${note.text}\n\n## Source Versions\n\n` + note.sources.map(source => `- ${source.title ?? source.eventId}\n  - Original: ${source.sourceUrl ?? 'No public URL'}\n  - Document: ${source.documentId ?? 'unknown'}\n  - Version: ${source.versionId}\n  - SHA-256: ${source.contentHash}\n  - Representation: ${source.representationId ?? 'not recorded'}\n  - Representation SHA-256: ${source.representationHash ?? 'not recorded'}\n  - Published: ${source.publishedAt ?? 'unknown'}; captured: ${source.capturedAt ?? 'unknown'}`).join('\n') + '\n'
}

export function draftAfterSave(current: NoteDraft | null, submitted: NoteDraft, saved: { id: string; revision: number }): NoteDraft | null {
  if (!current || JSON.stringify(current) === JSON.stringify(submitted)) return null
  if (current.noteId === submitted.noteId && current.baseRevision === submitted.baseRevision) return { ...current, noteId: saved.id, baseRevision: saved.revision }
  return current
}

export function forkDraft(draft: NoteDraft): NoteDraft { return { ...draft, noteId: null, baseRevision: 0 } }

export function currentEvidenceAllowed(source: { currentVersion?: boolean; currentRepresentation?: boolean }): boolean {
  return source.currentVersion === true && source.currentRepresentation === true
}
