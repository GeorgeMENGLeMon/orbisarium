import { getDocumentVersion, getSignalsForObject } from './readFixtureAdapter'

export interface GroundedStreamEvent {
  id: string
  entityId: string
  entityName: string
  entityInitial: string
  title: string
  source: string
  sourceUrl: string | null
  timestamp: string
  timeLabel: string
  unread: false
  saved: false
  content: {
    breadcrumb: string
    title: string
    sourceMeta: string
    body: Array<{ type: 'paragraph' | 'heading' | 'subheading'; text: string }>
  }
}

const anthropic = { id: 'org_anthropic', kind: 'organization' } as const

export const GROUNDED_STREAM_EVENTS: GroundedStreamEvent[] = getSignalsForObject('grounded', anthropic)
  .map(signal => {
    const version = signal.documentVersionId ? getDocumentVersion('grounded', signal.documentVersionId) : null
    const timestamp = signal.observedAt?.value ?? signal.publishedAt?.value ?? ''
    const date = timestamp ? new Date(timestamp) : null
    return {
      id: signal.id,
      entityId: anthropic.id,
      entityName: 'Anthropic',
      entityInitial: 'A',
      title: signal.title,
      source: 'Official source',
      sourceUrl: signal.sourceUrl,
      timestamp,
      timeLabel: date && !Number.isNaN(date.valueOf())
        ? date.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
        : 'Unknown',
      unread: false as const,
      saved: false as const,
      content: {
        breadcrumb: 'Stream / Anthropic',
        title: signal.title,
        sourceMeta: `Observed ${signal.observedAt?.value ?? 'unknown'} · Publication date ${signal.publishedAt?.value ?? 'unknown'}`,
        body: [
          {
            type: 'paragraph' as const,
            text: version?.excerpt ?? 'No portable excerpt was supplied for this source-bound reading record.',
          },
          {
            type: 'paragraph' as const,
            text: 'This is a stored reading record from an official source. It is not a verified domain change or a claim about today’s news.',
          },
        ],
      },
    }
  })
  .sort((a, b) => b.timestamp.localeCompare(a.timestamp))
