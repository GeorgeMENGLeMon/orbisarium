import type { Dispatch } from 'react'
import { getDocumentVersion, getSignal } from '../../data/readFixtureAdapter'
import type { AppState } from '../../state/AppState'
import anthropicLogo from './source-logos/anthropic.png'
import deepmindLogo from './source-logos/deepmind.png'
import githubLogo from './source-logos/github.png'
import openaiLogo from './source-logos/openai.png'

export type ArrivalSource = { id: string; name: string; initial: string; logo: string }

const anthropic = { id: 'org_anthropic', name: 'Anthropic', initial: 'A', logo: anthropicLogo }
const github = { id: 'arrival_org_github', name: 'GitHub', initial: 'G', logo: githubLogo }
const deepmind = { id: 'arrival_org_deepmind', name: 'Google DeepMind', initial: 'D', logo: deepmindLogo }
const openai = { id: 'arrival_org_openai', name: 'OpenAI', initial: 'O', logo: openaiLogo }

export const ARRIVAL_SOURCES: ArrivalSource[] = [anthropic, github, deepmind, openai]

type ReplayRecord = {
  source: ArrivalSource
  title: string
  url: string
  excerpt: string
  observedAt: string | null
  publishedAt: string | null
  fixtureSignalId?: string
  documentVersionId?: string
}

function capturedSignal(id: string, source: ArrivalSource): ReplayRecord {
  const signal = getSignal('grounded', id)
  if (!signal?.sourceUrl) throw new Error(`Missing public replay signal: ${id}`)
  const version = signal.documentVersionId ? getDocumentVersion('grounded', signal.documentVersionId) : null
  return {
    source, title: signal.title, url: signal.sourceUrl, excerpt: version?.excerpt ?? '',
    observedAt: signal.observedAt?.value ?? null, publishedAt: signal.publishedAt?.value ?? null,
    fixtureSignalId: signal.id, documentVersionId: version?.id,
  }
}

// Real public records, replayed on demand. The arrival action is simulated, not the publication date.
const publicRecords: ReplayRecord[] = [
  capturedSignal('norm_wb_c4f6b71acc4936ffd81d9a07', anthropic),
  capturedSignal('norm_3b194bb0d8131b6d', github),
  capturedSignal('norm_wb_e49faaf95243e18293da306e', anthropic),
  {
    source: deepmind, title: 'Speeding up planning decisions with AI',
    url: 'https://deepmind.google/blog/speeding-up-planning-decisions-with-ai/',
    excerpt: 'Google DeepMind describes an application of AI to speed up planning decisions.',
    observedAt: '2026-11-05T11:01:09.676444+00:00', publishedAt: '2026-10-31',
  },
  {
    source: openai, title: 'Designing failover across OpenAI model providers',
    url: 'https://developers.openai.com/blog/designing-failover-across-openai-model-providers',
    excerpt: 'This developer article discusses how to design failover across providers that serve OpenAI models.',
    observedAt: '2026-11-05T11:01:24.056483+00:00', publishedAt: null,
  },
]

export const ARRIVAL_SAMPLES = publicRecords.map((record, index) => ({ ...record, id: `arrival-demo-${index + 1}` }))
export const REPLAY_SIGNAL_IDS = new Set(publicRecords.flatMap(record => record.fixtureSignalId ? [record.fixtureSignalId] : []))
export type ArrivalSample = (typeof ARRIVAL_SAMPLES)[number]

type ArrivalState = {
  received: number
  revealed: number
  read: string[]
}

type ArrivalAction = { type: 'receive' } | { type: 'reveal' } | { type: 'read'; id: string }

export type ArrivalDemo = { state: ArrivalState; dispatch: Dispatch<ArrivalAction>; preloaded?: boolean }

export const initialArrivalState: ArrivalState = { received: 0, revealed: 0, read: [] }

export function arrivalReducer(state: ArrivalState, action: ArrivalAction): ArrivalState {
  switch (action.type) {
    case 'receive':
      return state.received < ARRIVAL_SAMPLES.length ? { ...state, received: state.received + 1 } : state
    case 'reveal':
      return { ...state, revealed: state.received }
    case 'read':
      return state.read.includes(action.id) ? state : { ...state, read: [...state.read, action.id] }
  }
}

export function pendingArrivalSources(state: ArrivalState) {
  const sources = ARRIVAL_SAMPLES.slice(state.revealed, state.received).map(item => item.source)
  return [...new Map(sources.map(source => [source.id, source])).values()]
}

export function matchesArrivalFilters(
  item: ArrivalSample,
  state: Pick<AppState, 'focusEntities' | 'streamFilter' | 'searchQuery'>,
) {
  const query = state.searchQuery.trim().toLowerCase()
  return (!state.focusEntities.length || state.focusEntities.includes(item.source.id)) && state.streamFilter !== 'saved' &&
    (!query || `${item.title} ${item.source.name}`.toLowerCase().includes(query))
}
