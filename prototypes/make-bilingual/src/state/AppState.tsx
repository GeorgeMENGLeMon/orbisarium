import React, { createContext, useContext, useReducer } from 'react'
import { GROUNDED_STREAM_EVENTS } from '../data/groundedStream'
import type { ObjectRef } from '../contracts/ui-read-model-v0.1'
import type { DatasetClass } from '../data/readFixtureAdapter'

export type Workspace = 'stream' | 'library'
export type StreamFilter = 'all' | 'unread' | 'saved'
export type ReaderContextMode = 'context' | 'evidence'
export type GraphMode = 'graph' | 'list'
export type ListCategory = 'people' | 'labs' | 'concepts' | 'works'

export interface Annotation {
  id: string
  eventId: string
  rangeText: string
  type: 'highlight' | 'note'
  note?: string
}

export interface PaneWidths {
  stream: number
  libraryGraph: number
  targetContext: number
  readerContext: number
}

export type ContextualPane = keyof PaneWidths

export interface AppState {
  activeWorkspace: Workspace
  operationsOpen: boolean
  // Stream
  selectedEventId: string
  streamFilter: StreamFilter
  focusEntities: string[]
  pendingFocusEntities: string[]
  focusSelectorOpen: boolean
  searchQuery: string
  // Reader
  readerContextMode: ReaderContextMode
  annotations: Annotation[]
  // Library
  datasetClass: DatasetClass
  graphMode: GraphMode
  graphNeighborOnly: boolean
  listCategory: ListCategory
  selectedNodeId: string
  selectedEdgeId: string | null
  selectedObject: ObjectRef
  selectedNeighborhoodId: string | null
  selectedRelationId: string | null
  selectedEvidenceId: string | null
  libraryReaderSelection: { kind: 'repository_mention' | 'evidence'; id: string } | null
  librarySearchQuery: string
  targetProfileId: string | null
  // Panes
  panes: PaneWidths
  paneVisibility: Record<ContextualPane, boolean>
}

type Action =
  | { type: 'SET_WORKSPACE'; workspace: Workspace }
  | { type: 'TOGGLE_OPERATIONS' }
  | { type: 'SELECT_EVENT'; id: string }
  | { type: 'SET_STREAM_FILTER'; filter: StreamFilter }
  | { type: 'SET_SEARCH_QUERY'; query: string }
  | { type: 'OPEN_FOCUS_SELECTOR' }
  | { type: 'CLOSE_FOCUS_SELECTOR' }
  | { type: 'TOGGLE_PENDING_FOCUS'; entityId: string }
  | { type: 'TOGGLE_FOCUS'; entityId: string }
  | { type: 'APPLY_FOCUS' }
  | { type: 'CLEAR_FOCUS' }
  | { type: 'SET_READER_CONTEXT_MODE'; mode: ReaderContextMode }
  | { type: 'ADD_ANNOTATION'; annotation: Annotation }
  | { type: 'SET_GRAPH_MODE'; mode: GraphMode }
  | { type: 'TOGGLE_GRAPH_NEIGHBOR' }
  | { type: 'SET_LIST_CATEGORY'; category: ListCategory }
  | { type: 'SELECT_NODE'; id: string }
  | { type: 'SELECT_EDGE'; id: string | null }
  | { type: 'OPEN_LIBRARY_OBJECT'; object: ObjectRef }
  | { type: 'SELECT_NEIGHBORHOOD'; id: string | null }
  | { type: 'SELECT_RELATION'; id: string | null }
  | { type: 'SELECT_EVIDENCE'; id: string | null }
  | { type: 'OPEN_LIBRARY_READER'; selection: { kind: 'repository_mention' | 'evidence'; id: string } }
  | { type: 'CLOSE_LIBRARY_READER' }
  | { type: 'SET_LIBRARY_SEARCH'; query: string }
  | { type: 'OPEN_TARGET_PROFILE'; id: string }
  | { type: 'CLOSE_TARGET_PROFILE' }
  | { type: 'RESIZE_PANE'; pane: keyof PaneWidths; width: number }
  | { type: 'TOGGLE_PANE'; pane: ContextualPane }

const DEFAULT_PANES: PaneWidths = {
  stream: 340,
  libraryGraph: 340,
  targetContext: 320,
  readerContext: 280,
}

const initialState: AppState = {
  activeWorkspace: 'stream',
  operationsOpen: false,
  selectedEventId: GROUNDED_STREAM_EVENTS[0]?.id ?? 'norm_wb_b44c829b27028fd75a5359bf',
  streamFilter: 'all',
  focusEntities: [],
  pendingFocusEntities: [],
  focusSelectorOpen: false,
  searchQuery: '',
  readerContextMode: 'context',
  annotations: [],
  datasetClass: 'grounded',
  graphMode: 'graph',
  graphNeighborOnly: false,
  listCategory: 'people',
  selectedNodeId: 'atlas_person_tri_dao',
  selectedEdgeId: null,
  selectedObject: { id: 'atlas_person_tri_dao', kind: 'person' },
  selectedNeighborhoodId: 'graph-small-catalogue',
  selectedRelationId: null,
  selectedEvidenceId: null,
  libraryReaderSelection: null,
  librarySearchQuery: '',
  targetProfileId: null,
  panes: DEFAULT_PANES,
  paneVisibility: {
    stream: true,
    libraryGraph: true,
    targetContext: true,
    readerContext: true,
  },
}

function reducer(state: AppState, action: Action): AppState {
  switch (action.type) {
    case 'SET_WORKSPACE':
      return { ...state, activeWorkspace: action.workspace, operationsOpen: false }
    case 'TOGGLE_OPERATIONS':
      return { ...state, operationsOpen: !state.operationsOpen }
    case 'SELECT_EVENT':
      return { ...state, selectedEventId: action.id, readerContextMode: 'context' }
    case 'SET_STREAM_FILTER':
      return { ...state, streamFilter: action.filter }
    case 'SET_SEARCH_QUERY':
      return { ...state, searchQuery: action.query }
    case 'OPEN_FOCUS_SELECTOR':
      return { ...state, focusSelectorOpen: true, pendingFocusEntities: [...state.focusEntities] }
    case 'CLOSE_FOCUS_SELECTOR':
      return { ...state, focusSelectorOpen: false }
    case 'TOGGLE_PENDING_FOCUS': {
      const has = state.pendingFocusEntities.includes(action.entityId)
      return {
        ...state,
        pendingFocusEntities: has
          ? state.pendingFocusEntities.filter(id => id !== action.entityId)
          : [...state.pendingFocusEntities, action.entityId],
      }
    }
    case 'TOGGLE_FOCUS':
      return { ...state, focusEntities: state.focusEntities.includes(action.entityId)
        ? state.focusEntities.filter(id => id !== action.entityId)
        : [...state.focusEntities, action.entityId] }
    case 'APPLY_FOCUS':
      return { ...state, focusEntities: state.pendingFocusEntities, focusSelectorOpen: false }
    case 'CLEAR_FOCUS':
      return { ...state, focusEntities: [], pendingFocusEntities: [], focusSelectorOpen: false }
    case 'SET_READER_CONTEXT_MODE':
      return { ...state, readerContextMode: action.mode }
    case 'ADD_ANNOTATION':
      return { ...state, annotations: [...state.annotations, action.annotation] }
    case 'SET_GRAPH_MODE':
      return { ...state, graphMode: action.mode, selectedEdgeId: action.mode === 'list' ? null : state.selectedEdgeId }
    case 'TOGGLE_GRAPH_NEIGHBOR':
      return { ...state, graphNeighborOnly: !state.graphNeighborOnly }
    case 'SET_LIST_CATEGORY':
      return { ...state, listCategory: action.category }
    case 'SELECT_NODE':
      return { ...state, selectedNodeId: action.id, selectedEdgeId: null }
    case 'SELECT_EDGE':
      return { ...state, selectedEdgeId: action.id }
    case 'OPEN_LIBRARY_OBJECT':
      return {
        ...state,
        selectedObject: action.object,
        selectedNodeId: action.object.id,
        selectedEdgeId: null,
        selectedRelationId: null,
        selectedEvidenceId: null,
        libraryReaderSelection: null,
      }
    case 'SELECT_NEIGHBORHOOD':
      return { ...state, selectedNeighborhoodId: action.id }
    case 'SELECT_RELATION':
      return { ...state, selectedRelationId: action.id, selectedEdgeId: action.id, selectedEvidenceId: null }
    case 'SELECT_EVIDENCE':
      return { ...state, selectedEvidenceId: action.id }
    case 'OPEN_LIBRARY_READER':
      return { ...state, libraryReaderSelection: action.selection }
    case 'CLOSE_LIBRARY_READER':
      return { ...state, libraryReaderSelection: null }
    case 'SET_LIBRARY_SEARCH':
      return { ...state, librarySearchQuery: action.query }
    case 'OPEN_TARGET_PROFILE':
      return { ...state, targetProfileId: action.id }
    case 'CLOSE_TARGET_PROFILE':
      return { ...state, targetProfileId: null }
    case 'RESIZE_PANE':
      return { ...state, panes: { ...state.panes, [action.pane]: action.width } }
    case 'TOGGLE_PANE':
      return {
        ...state,
        paneVisibility: {
          ...state.paneVisibility,
          [action.pane]: !state.paneVisibility[action.pane],
        },
      }
    default:
      return state
  }
}

interface AppContextValue {
  state: AppState
  dispatch: React.Dispatch<Action>
}

const AppContext = createContext<AppContextValue | null>(null)

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initialState)
  return <AppContext.Provider value={{ state, dispatch }}>{children}</AppContext.Provider>
}

export function useAppState() {
  const ctx = useContext(AppContext)
  if (!ctx) throw new Error('useAppState must be used within AppProvider')
  return ctx
}
