import packetJson from '../../../../docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json'
import type {
  AssertionView,
  EntityRelationView,
  EntitySnapshot,
  EvidenceReference,
  FixtureBundle,
  LocalNeighborhood,
  ObjectRef,
  RevisionRef,
  SearchResponse,
  SearchResult,
  SignalView,
} from '../contracts/ui-read-model-v0.1'

export type DatasetClass = 'grounded' | 'synthetic'

interface PortableDataset {
  label: 'GROUNDED' | 'SYNTHETIC'
  models: FixtureBundle
  views: {
    entitySnapshots: string[]
    localNeighborhoods: string[]
    researchQuestions: string[]
    researchThreads: string[]
    searchResponses: string[]
    signals: string[]
  }
  bodyAvailability: string
  documents: Record<string, unknown>
  documentVersions: Record<string, {
    id: string
    documentId: string
    excerpt: string
    excerptRange: { start: number; end: number; unit: string }
    body: null
    omissionReason: string
    bodyStatus: string
  }>
  repositoryDocuments: Record<string, { record: string; path: string }>
}

interface PortablePacket {
  contractVersion: 'ui-read.v0.1'
  exportVersion: 'ui-fixture-export.v0.1'
  preparedOn: string
  projectionAsOf: string
  datasets: Record<DatasetClass, PortableDataset>
}

const packet = packetJson as unknown as PortablePacket

if (packet.contractVersion !== 'ui-read.v0.1' || packet.exportVersion !== 'ui-fixture-export.v0.1') {
  throw new Error('Unsupported GetInformation fixture contract')
}
if (packet.datasets.grounded.label !== 'GROUNDED' || packet.datasets.synthetic.label !== 'SYNTHETIC') {
  throw new Error('Fixture dataset labels are invalid')
}

function dataset(datasetClass: DatasetClass) {
  return packet.datasets[datasetClass]
}

export const fixtureMeta = {
  contractVersion: packet.contractVersion,
  exportVersion: packet.exportVersion,
  preparedOn: packet.preparedOn,
  projectionAsOf: packet.projectionAsOf,
}

export function getDatasetLabel(datasetClass: DatasetClass) {
  return dataset(datasetClass).label
}

export function getSearchResponse(datasetClass: DatasetClass, id: string): SearchResponse | null {
  return dataset(datasetClass).models.searches.find(item => item.id === id) ?? null
}

export function searchLibrary(datasetClass: DatasetClass, query: string): SearchResponse | null {
  const normalized = query.trim().toLocaleLowerCase()
  return dataset(datasetClass).models.searches.find(item => item.query.toLocaleLowerCase() === normalized) ?? null
}

export function getSearchResult(datasetClass: DatasetClass, id: string): SearchResult | null {
  const searches = dataset(datasetClass).models.searches
  for (const search of searches) {
    for (const group of Object.values(search.groups)) {
      const match = group.items.find(item => item.id === id)
      if (match) return match
    }
  }
  return null
}

export function resolveObject(datasetClass: DatasetClass, ref: ObjectRef): EntitySnapshot | null {
  const item = dataset(datasetClass).models.entities[ref.id]
  return item?.ref.kind === ref.kind ? item : null
}

export function listObjects(datasetClass: DatasetClass): EntitySnapshot[] {
  const allowed = new Set(dataset(datasetClass).views.entitySnapshots)
  return Object.values(dataset(datasetClass).models.entities).filter(item => allowed.has(item.ref.id))
}

export function getRelation(datasetClass: DatasetClass, id: string): EntityRelationView | null {
  return dataset(datasetClass).models.relations[id] ?? null
}

export function getRelationsForObject(datasetClass: DatasetClass, ref: ObjectRef): EntityRelationView[] {
  return Object.values(dataset(datasetClass).models.relations).filter(
    relation =>
      (relation.from.id === ref.id && relation.from.kind === ref.kind) ||
      (relation.to.id === ref.id && relation.to.kind === ref.kind),
  )
}

export function resolveAssertion(datasetClass: DatasetClass, ref: RevisionRef): AssertionView | null {
  return Object.values(dataset(datasetClass).models.assertions).find(
    assertion => assertion.id === ref.id && assertion.revision === ref.revision,
  ) ?? null
}

export function getEvidence(datasetClass: DatasetClass, id: string): EvidenceReference | null {
  return dataset(datasetClass).models.evidence[id] ?? null
}

export function getNeighborhood(datasetClass: DatasetClass, id: string): LocalNeighborhood | null {
  return dataset(datasetClass).models.neighborhoods.find(item => item.id === id) ?? null
}

export function getNeighborhoodForCenter(datasetClass: DatasetClass, ref: ObjectRef): LocalNeighborhood | null {
  return dataset(datasetClass).models.neighborhoods.find(
    item => item.center.id === ref.id && item.center.kind === ref.kind,
  ) ?? null
}

export function getSignalsForObject(datasetClass: DatasetClass, ref: ObjectRef): SignalView[] {
  return Object.values(dataset(datasetClass).models.signals).filter(signal =>
    signal.involvedObjects.some(item => item.object.id === ref.id && item.object.kind === ref.kind),
  )
}

export function getSignal(datasetClass: DatasetClass, id: string): SignalView | null {
  return dataset(datasetClass).models.signals[id] ?? null
}

export function getDocumentVersion(datasetClass: DatasetClass, id: string) {
  return dataset(datasetClass).documentVersions[id] ?? null
}

export function getRepositoryMention(datasetClass: DatasetClass, resultId: string) {
  const result = getSearchResult(datasetClass, resultId)
  if (!result || result.action.type !== 'open_repository' || !result.snippet) return null
  return {
    id: result.id,
    title: result.label,
    href: result.action.href,
    target: result.action.target,
    excerpt: result.snippet.text,
    sourceRefs: result.snippet.sourceRefs,
    bodyAvailability: dataset(datasetClass).bodyAvailability,
  }
}

export function objectDisplayName(datasetClass: DatasetClass, ref: ObjectRef) {
  return resolveObject(datasetClass, ref)?.displayName ?? ref.id
}
