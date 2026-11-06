import type { AppState } from '../../state/AppState'
import { GROUNDED_STREAM_EVENTS } from '../../data/groundedStream'
import { getEvidence, getRepositoryMention, getSignal, resolveObject } from '../../data/readFixtureAdapter'
import type { PartnerContext } from './taskModel'

export function currentPartnerContext(state: AppState): PartnerContext | null {
  if (state.activeWorkspace === 'stream') {
    const event = GROUNDED_STREAM_EVENTS.find(item => item.id === state.selectedEventId)
    if (!event) return null
    const signal = getSignal('grounded', event.id)
    return {
      key: `stream:${event.id}`, label: event.title, kind: 'article', dataset: 'grounded',
      refs: [event.id, ...(signal?.documentVersionId ? [signal.documentVersionId] : [])],
      sourceUrl: event.sourceUrl,
    }
  }
  const selection = state.libraryReaderSelection
  if (selection?.kind === 'evidence') {
    const evidence = getEvidence(state.datasetClass, selection.id)
    if (!evidence) return null
    const source = evidence.source
    return {
      key: `evidence:${evidence.id}`, label: evidence.id, kind: 'excerpt', dataset: state.datasetClass,
      refs: [evidence.id, ...(source.kind === 'document_version' ? [source.versionId] : [])],
      sourceUrl: source.kind === 'external_source' ? source.url : null,
    }
  }
  if (selection?.kind === 'repository_mention') {
    const mention = getRepositoryMention(state.datasetClass, selection.id)
    return mention ? {
      key: `mention:${mention.id}`, label: mention.title, kind: 'excerpt', dataset: state.datasetClass,
      refs: [mention.id], sourceUrl: null,
    } : null
  }
  const entity = resolveObject(state.datasetClass, state.selectedObject)
  return entity ? {
    key: `${entity.ref.kind}:${entity.ref.id}`, label: entity.displayName, kind: 'object', dataset: state.datasetClass,
    refs: [entity.ref.id], sourceUrl: null,
  } : null
}
