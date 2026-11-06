import { useI18n } from '../../i18n/I18n'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { EntityRelationView, ObjectRef } from '../../contracts/ui-read-model-v0.1'
import {
  getNeighborhood,
  getNeighborhoodForCenter,
  getRelation,
  getRelationsForObject,
  objectDisplayName,
} from '../../data/readFixtureAdapter'
import { useAppState } from '../../state/AppState'

interface PositionedNode {
  object: ObjectRef
  x: number
  y: number
  primaryGroup?: string
  inclusionReason: string
}

const dash = (category: EntityRelationView['epistemicCategory']) =>
  category === 'semantic' ? '5 4' : category === 'research_hypothesis' ? '2 4' : undefined

export function LibraryGraph() {
  const { t } = useI18n()
  const { state, dispatch } = useAppState()
  const hostRef = useRef<HTMLDivElement>(null)
  const [dims, setDims] = useState({ width: 308, height: 600 })
  const [hoveredEdge, setHoveredEdge] = useState<string | null>(null)

  useEffect(() => {
    const host = hostRef.current
    if (!host) return
    const observer = new ResizeObserver(([entry]) => setDims({
      width: Math.max(240, entry.contentRect.width),
      height: Math.max(320, entry.contentRect.height),
    }))
    observer.observe(host)
    return () => observer.disconnect()
  }, [])

  const projection = useMemo(() => {
    const requested = state.selectedNeighborhoodId ? getNeighborhood(state.datasetClass, state.selectedNeighborhoodId) : null
    const neighborhood = requested?.center.id === state.selectedObject.id
      ? requested
      : getNeighborhoodForCenter(state.datasetClass, state.selectedObject)
    if (neighborhood) {
      return {
        neighborhood,
        objects: neighborhood.nodes.map(node => ({
          object: node.object,
          primaryGroup: node.primaryGroup,
          inclusionReason: node.inclusionReason,
        })),
        relations: neighborhood.relationIds.map(id => getRelation(state.datasetClass, id)).filter(Boolean) as EntityRelationView[],
      }
    }
    const relations = getRelationsForObject(state.datasetClass, state.selectedObject)
    const objects = new Map<string, { object: ObjectRef; inclusionReason: string }>()
    objects.set(`${state.selectedObject.kind}:${state.selectedObject.id}`, { object: state.selectedObject, inclusionReason: 'Selected center' })
    relations.forEach(relation => {
      for (const object of [relation.from, relation.to]) {
        objects.set(`${object.kind}:${object.id}`, { object, inclusionReason: 'Included by an exact stored relation' })
      }
    })
    return { neighborhood: null, objects: [...objects.values()], relations }
  }, [state.datasetClass, state.selectedNeighborhoodId, state.selectedObject])

  const nodes = useMemo<PositionedNode[]>(() => {
    const center = { x: dims.width / 2, y: dims.height / 2 }
    const others = projection.objects.filter(item => item.object.id !== state.selectedObject.id)
    const radiusX = Math.min(112, dims.width * .34)
    const radiusY = Math.min(210, dims.height * .3)
    return [
      { object: state.selectedObject, x: center.x, y: center.y, primaryGroup: 'core', inclusionReason: 'Selected center' },
      ...others.map((item, index) => {
        const angle = -Math.PI / 2 + (Math.PI * 2 * index) / Math.max(1, others.length)
        return {
          ...item,
          x: center.x + Math.cos(angle) * radiusX,
          y: center.y + Math.sin(angle) * radiusY,
        }
      }),
    ]
  }, [dims, projection.objects, state.selectedObject])

  const positions = new Map(nodes.map(node => [node.object.id, node]))

  return <div ref={hostRef} className="relative h-full w-full overflow-hidden bg-white">
    <svg width="100%" height="100%" role="img" aria-label={t("Local semantic graph")}>
      {projection.relations.map(relation => {
        const from = positions.get(relation.from.id)
        const to = positions.get(relation.to.id)
        if (!from || !to) return null
        const active = state.selectedRelationId === relation.id || hoveredEdge === relation.id
        return <g key={relation.id} className="cursor-pointer"
          onMouseEnter={() => setHoveredEdge(relation.id)} onMouseLeave={() => setHoveredEdge(null)}
          onClick={() => dispatch({ type: 'SELECT_RELATION', id: relation.id })}>
          <line x1={from.x} y1={from.y} x2={to.x} y2={to.y} stroke="transparent" strokeWidth="12" />
          <line x1={from.x} y1={from.y} x2={to.x} y2={to.y} stroke={active ? 'var(--gi-text-primary)' : '#c8c8c3'} strokeWidth={active ? 1.5 : 1} strokeDasharray={dash(relation.epistemicCategory)} pointerEvents="none" />
          {active && <text x={(from.x + to.x) / 2} y={(from.y + to.y) / 2 - 6} textAnchor="middle" className="fill-[var(--gi-text-secondary)] text-[9px]">{relation.label}</text>}
        </g>
      })}
      {nodes.map(node => {
        const selected = node.object.id === state.selectedObject.id && node.object.kind === state.selectedObject.kind
        const label = objectDisplayName(state.datasetClass, node.object)
        return <g key={`${node.object.kind}:${node.object.id}`} role="button" tabIndex={0} className="cursor-pointer outline-none"
          aria-label={t('Open {name}', { name: label })}
          onClick={() => dispatch({ type: 'OPEN_LIBRARY_OBJECT', object: node.object })}
          onKeyDown={event => {
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault()
              dispatch({ type: 'OPEN_LIBRARY_OBJECT', object: node.object })
            }
          }}>
          <circle cx={node.x} cy={node.y} r="16" fill="transparent" />
          <circle cx={node.x} cy={node.y} r={selected ? 9 : 5.5} fill={selected ? 'var(--gi-text-primary)' : 'var(--gi-text-muted)'} />
          <text x={node.x + 11} y={node.y + 4} className={`fill-[var(--gi-text-primary)] ${selected ? 'text-[11px] font-semibold' : 'text-[10px] font-medium'}`}>{label}</text>
        </g>
      })}
    </svg>
    <div className="pointer-events-none absolute bottom-2 left-2 right-2 text-[9px] leading-[1.4] text-[var(--gi-text-muted)]">
      {projection.neighborhood
        ? `${projection.neighborhood.id}${projection.neighborhood.truncated ? ` · ${t('truncated')}` : ''}`
        : t(projection.relations.length ? 'Direct stored relations' : 'No stored neighborhood projection')}
    </div>
  </div>
}
