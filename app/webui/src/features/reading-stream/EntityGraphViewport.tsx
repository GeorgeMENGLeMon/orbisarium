import { useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import { Maximize2, Minus, Plus } from "lucide-react";
import type { Position } from "../graph/layout";
import type { EntityGraphEdge, EntityGraphNode } from "./client";

export type GraphSelection = {type: "node" | "edge"; id: string};
type Camera = Position & {k: number};
type Size = {width: number; height: number};
type Drag = {pointer: number; start: Position; origin: Position; nodeId?: string; moved: boolean};
type Props = {
  nodes: EntityGraphNode[];
  edges: EntityGraphEdge[];
  positions: Record<string, Position>;
  center: string;
  selected: GraphSelection | null;
  onSelect: (selection: GraphSelection) => void;
  onCenter: (id: string) => void;
  scope: string;
};

const clampZoom = (value: number) => Math.max(.12, Math.min(5, value));

function fitted(nodes: EntityGraphNode[], positions: Record<string, Position>, size: Size): Camera {
  if (!nodes.length) return {x: 0, y: 0, k: 1};
  const points = nodes.map(n => positions[n.id]);
  const left = Math.min(...points.map(p => p.x)) - 70;
  const right = Math.max(...points.map(p => p.x)) + 70;
  const top = Math.min(...points.map(p => p.y)) - 38;
  const bottom = Math.max(...points.map(p => p.y)) + 54;
  const k = clampZoom(Math.min(2.35, (size.width - 40) / (right - left), (size.height - 40) / (bottom - top)));
  return {x: -(left + right) * k / 2, y: -(top + bottom) * k / 2, k};
}

function zoomAt(camera: Camera, point: Position, ratio: number): Camera {
  const k = clampZoom(camera.k * ratio);
  return {k, x: point.x - (point.x - camera.x) * k / camera.k, y: point.y - (point.y - camera.y) * k / camera.k};
}

function plotPoint(svg: SVGSVGElement, size: Size, clientX: number, clientY: number): Position {
  const box = svg.getBoundingClientRect();
  const unit = Math.min(box.width / size.width, box.height / size.height) || 1;
  return {x: (clientX - box.left - box.width / 2) / unit, y: (clientY - box.top - box.height / 2) / unit};
}

function shortLabel(value: string) {
  const chars = Array.from(value.trim());
  const budget = /[\u3400-\u9fff]/u.test(value) ? 14 : 26;
  return chars.length > budget ? chars.slice(0, budget - 1).join("").trimEnd() + "…" : value;
}

export default function EntityGraphViewport({nodes, edges, positions, center, selected, onSelect, onCenter, scope}: Props) {
  const svg = useRef<SVGSVGElement>(null);
  const gesture = useRef<Drag | null>(null);
  const touches = useRef(new Map<number, Position>());
  const pinch = useRef<{anchor: Position; distance: number; camera: Camera} | null>(null);
  const suppressClick = useRef(false);
  const [size, setSize] = useState<Size>({width: 800, height: 500});
  const [manual, setManual] = useState<Camera | null>(null);
  const [overrides, setOverrides] = useState<Record<string, Position>>({});
  const [hover, setHover] = useState<GraphSelection | null>(null);
  const [focus, setFocus] = useState<GraphSelection | null>(null);
  const points = useMemo(() => ({...positions, ...overrides}), [positions, overrides]);
  // Keep a fixed camera while moving a node. Fit is explicit after a gesture.
  const automatic = useMemo(() => fitted(nodes, positions, size), [nodes, positions, size]);
  const camera = manual ?? automatic;
  const active = hover ?? focus;
  const degree = useMemo(() => {
    const result = new Map<string, number>();
    edges.forEach(e => [e.source, e.target].forEach(id => result.set(id, (result.get(id) ?? 0) + 1)));
    return result;
  }, [edges]);
  const selectedId = selected?.type === "node" ? selected.id : center;
  const labels = useMemo(() => {
    const visible = new Map<string, Position>();
    const placed: {left: number; top: number; right: number; bottom: number}[] = [];
    const dots = nodes.map(node => ({id:node.id, x:points[node.id].x * camera.k + camera.x, y:points[node.id].y * camera.k + camera.y}));
    const priority = (node: EntityGraphNode) => (node.id === active?.id ? 1000 : 0) +
      (node.id === selectedId ? 500 : 0) + (node.id === center ? 250 : 0) + (degree.get(node.id) ?? 0);
    for (const node of [...nodes].sort((a, b) => priority(b) - priority(a))) {
      const dot = dots.find(p => p.id === node.id)!;
      const width = Array.from(shortLabel(node.label)).reduce((w, c) => w + (c.charCodeAt(0) > 255 ? 12.5 : 7.6), 6);
      const offsets = [{x:0, y:24}, {x:0, y:-16}, {x:width/2+13, y:4}, {x:-width/2-13, y:4}];
      for (const offset of offsets) {
        const x = dot.x + offset.x, y = dot.y + offset.y;
        const b = {left:x-width/2-2, right:x+width/2+2, top:y-14, bottom:y+5};
        if (b.left < -size.width/2+3 || b.right > size.width/2-3 || b.top < -size.height/2+3 || b.bottom > size.height/2-3) continue;
        if (placed.some(p => b.left < p.right && b.right > p.left && b.top < p.bottom && b.bottom > p.top)) continue;
        if (dots.some(p => p.id !== node.id && p.x+10 > b.left && p.x-10 < b.right && p.y+10 > b.top && p.y-10 < b.bottom)) continue;
        visible.set(node.id, offset);
        placed.push(b);
        break;
      }
    }
    return visible;
  }, [nodes, points, degree, center, selectedId, active?.id, camera, size]);

  useLayoutEffect(() => {
    const element = svg.current;
    if (!element) return;
    const measure = () => {
      const {width, height} = element.getBoundingClientRect();
      if (width > 0 && height > 0) setSize(old => old.width === width && old.height === height ? old : {width, height});
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const element = svg.current;
    if (!element) return;
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      const point = plotPoint(element, size, event.clientX, event.clientY);
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? size.height : 1;
      const ratio = Math.exp(-Math.max(-180, Math.min(180, event.deltaY * unit)) * .0025);
      setManual(current => zoomAt(current ?? automatic, point, ratio));
    };
    element.addEventListener("wheel", wheel, {passive: false});
    return () => element.removeEventListener("wheel", wheel);
  }, [automatic, size]);

  function press(event: PointerEvent<SVGSVGElement>) {
    if (event.button !== 0) return;
    const start = plotPoint(event.currentTarget, size, event.clientX, event.clientY);
    if (event.pointerType === "touch") {
      if (touches.current.size >= 2) return;
      touches.current.set(event.pointerId, start);
      if (touches.current.size === 2) {
        const [a,b] = Array.from(touches.current.values());
        pinch.current = {anchor:{x:(a.x+b.x)/2, y:(a.y+b.y)/2}, distance:Math.max(1, Math.hypot(b.x-a.x,b.y-a.y)), camera};
        gesture.current = null;
        event.currentTarget.setPointerCapture?.(event.pointerId);
        return;
      }
    }
    if (gesture.current) return;
    const interactive = (event.target as Element).closest<SVGElement>("[data-node-id], [data-edge-id]");
    suppressClick.current = false;
    if (interactive?.hasAttribute("data-edge-id")) return;
    const nodeId = interactive?.getAttribute("data-node-id") ?? undefined;
    gesture.current = {pointer: event.pointerId, nodeId, start, origin: nodeId ? points[nodeId] : camera, moved: false};
    (interactive ?? event.currentTarget).setPointerCapture?.(event.pointerId);
  }
  function move(event: PointerEvent<SVGSVGElement>) {
    const p = plotPoint(event.currentTarget, size, event.clientX, event.clientY);
    if (touches.current.has(event.pointerId)) touches.current.set(event.pointerId, p);
    if (pinch.current && touches.current.size === 2) {
      const [a,b] = Array.from(touches.current.values());
      const start = pinch.current;
      const next = zoomAt(start.camera, start.anchor, Math.hypot(b.x-a.x,b.y-a.y) / start.distance);
      setManual({...next, x:next.x+(a.x+b.x)/2-start.anchor.x, y:next.y+(a.y+b.y)/2-start.anchor.y});
      return;
    }
    const drag = gesture.current;
    if (!drag || drag.pointer !== event.pointerId) return;
    const dx = p.x - drag.start.x, dy = p.y - drag.start.y;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    drag.moved = true;
    if (drag.nodeId) {
      const id = drag.nodeId;
      setManual(current => current ?? automatic);
      setOverrides(current => ({...current, [id]: {x: drag.origin.x + dx / camera.k, y: drag.origin.y + dy / camera.k}}));
    } else {
      setManual({...camera, x: drag.origin.x + dx, y: drag.origin.y + dy});
    }
  }
  function release(event: PointerEvent<SVGSVGElement>) {
    touches.current.delete(event.pointerId);
    if (pinch.current) {
      suppressClick.current = true;
      if (!touches.current.size) pinch.current = null;
      return;
    }
    if (gesture.current?.pointer !== event.pointerId) return;
    suppressClick.current = gesture.current.moved;
    gesture.current = null;
  }
  const zoom = (ratio: number) => setManual(current => zoomAt(current ?? automatic, {x: 0, y: 0}, ratio));
  return <>
    <svg ref={svg} className="eg-svg" viewBox={`${-size.width/2} ${-size.height/2} ${size.width} ${size.height}`}
      aria-label="Entity graph" role="group" onPointerDown={press} onPointerMove={move} onPointerUp={release}
      onPointerCancel={release} onLostPointerCapture={release} onClickCapture={e => {
        if (suppressClick.current) { e.stopPropagation(); suppressClick.current = false; }
      }}>
      <g className="eg-world" transform={`translate(${camera.x} ${camera.y}) scale(${camera.k})`}>
        {edges.map(edge => {
          const a = points[edge.source], b = points[edge.target];
          const isSelected = selected?.type === "edge" && selected.id === edge.id;
          const pointed = active?.type === "edge" && active.id === edge.id;
          const lit = isSelected || pointed || (active?.type === "node" && [edge.source, edge.target].includes(active.id));
          return <g key={edge.id} className="eg-edge" data-edge-id={edge.id} data-lit={lit} data-kind={edge.epistemic}
            role="button" tabIndex={0} aria-label={`${edge.label} · ${nodes.find(n => n.id === edge.source)?.label} → ${nodes.find(n => n.id === edge.target)?.label}`}
            aria-pressed={isSelected} onClick={() => onSelect({type:"edge", id:edge.id})}
            onKeyDown={e => {if (e.key === "Enter" || e.key === " ") {e.preventDefault(); onSelect({type:"edge", id:edge.id});}}}
            onPointerEnter={() => setHover({type:"edge", id:edge.id})} onPointerLeave={() => setHover(null)}
            onFocus={() => setFocus({type:"edge", id:edge.id})} onBlur={() => setFocus(null)}>
            <title>{edge.label}</title>
            <line className="eg-edge-hit" x1={a.x} y1={a.y} x2={b.x} y2={b.y}/>
            <line className="eg-edge-stroke" x1={a.x} y1={a.y} x2={b.x} y2={b.y}/>
          </g>;
        })}
        {nodes.map(node => {
          const p = points[node.id];
          const isSelected = selected?.type === "node" ? selected.id === node.id : !selected && center === node.id;
          const labelOffset = labels.get(node.id);
          const r = node.id === center ? 8.3 : Math.min(7.5, 4.2 + (degree.get(node.id) ?? 0) * .65);
          return <g key={node.id} role="button" tabIndex={0} aria-label={node.label} aria-pressed={isSelected}
            className="eg-node" data-node-id={node.id} data-kind={node.kind} data-center={node.id===center}
            transform={`translate(${p.x} ${p.y})`} onClick={() => onSelect({type:"node", id:node.id})}
            onDoubleClick={() => onCenter(node.id)}
            onPointerEnter={() => setHover({type:"node", id:node.id})} onPointerLeave={() => setHover(null)}
            onFocus={() => setFocus({type:"node", id:node.id})} onBlur={() => setFocus(null)}
            onKeyDown={e => {if (e.key === "Enter" || e.key === " ") {e.preventDefault(); onSelect({type:"node", id:node.id});}}}>
            <title>{node.label}</title>
            <g transform={`scale(${1/camera.k})`}>
              <circle r={17} className="eg-node-hit"/>
              <circle r={r+4} className="eg-selection-ring"/>
              <circle r={r} className="eg-node-dot"/>
              {labelOffset && <text x={labelOffset.x} y={labelOffset.y} textAnchor="middle" className="eg-node-label">{shortLabel(node.label)}</text>}
            </g>
          </g>;
        })}
      </g>
    </svg>
    <footer className="eg-status-bar">
      <span className="eg-scope-note">{scope}</span>
      <div className="eg-zoom">
        <button type="button" aria-label="Zoom out" title="Zoom out" onClick={() => zoom(1/1.2)}><Minus size={14}/></button>
        <span>{Math.round(camera.k / automatic.k * 100)}%</span>
        <button type="button" aria-label="Zoom in" title="Zoom in" onClick={() => zoom(1.2)}><Plus size={14}/></button>
        <button type="button" aria-label="Fit graph" title="Fit graph" onClick={() => setManual(fitted(nodes, points, size))}><Maximize2 size={14}/></button>
      </div>
    </footer>
  </>;
}
