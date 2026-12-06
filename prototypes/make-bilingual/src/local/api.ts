export type { Entry, ReaderEntry, EvidenceReport, Timeline, TargetProfile, LibraryResult, LibraryItem, LibraryTarget } from '../../../../webui/src/api/workbench'
import type { Citation, ResearchNote } from './model'

const prefix = '/api/v1/workbench'
let token: string | null = null

export class LocalApiError extends Error {
  status: number
  constructor(message: string, status: number) { super(message); this.status = status }
}

async function session() {
  const response = await fetch(prefix + '/session', { credentials: 'same-origin', cache: 'no-store' })
  if (!response.ok) throw new LocalApiError('Local session unavailable', response.status)
  token = (await response.json()).token
}

export async function localRequest<T>(path: string, body?: unknown, method = 'POST', retrySession = true): Promise<T> {
  if (body !== undefined && !token) await session()
  const response = await fetch(prefix + path, {
    method: body === undefined ? 'GET' : method,
    credentials: 'same-origin', cache: 'no-store',
    headers: body === undefined ? {} : { 'Content-Type': 'application/json', 'x-workbench-token': token! },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  if (response.status === 403 && body !== undefined && retrySession) {
    await session()
    return localRequest<T>(path, body, method, false)
  }
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new LocalApiError(error?.error?.message ?? 'Local request failed', response.status)
  }
  return response.json()
}

export interface NoteCommand {
  commandId: string
  noteId: string | null
  baseRevision: number
  title: string
  text: string
  sources: Array<Pick<Citation, 'eventId' | 'versionId' | 'contentHash' | 'representationId' | 'representationHash'>>
}

export const notesApi = {
  list: () => localRequest<{ items: ResearchNote[]; total: number }>('/workpad/notes'),
  get: (id: string, revision?: number) => localRequest<ResearchNote>(`/workpad/notes/${encodeURIComponent(id)}${revision ? `?revision=${revision}` : ''}`),
  save: (command: NoteCommand) => localRequest<ResearchNote>('/workpad/notes', command),
}
