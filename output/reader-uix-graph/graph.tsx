import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ComponentType, type KeyboardEvent, type PointerEvent } from "react";
import { ArrowLeft, BookOpen, Crosshair, GitBranch, List, LocateFixed, Minus, Plus, RefreshCw, X } from "lucide-react";
import type { EntityRelationView, EntitySnapshot, ObjectRef, ResearchClient, LocalNeighborhood } from "../../webui/src/api/research";
import * as existing from "../../webui/src/features/library/ResearchLibraryWorkspace";
import { paperSource, type GraphEntry } from "./entry-context";
import { labelBox, place } from "./layout.mjs";

type Source = { kind: "document" | "repository"; id: string; title: string; url?: string | null };
// These exports are enabled only by the prototype's build adapter.
const { RelationInspector, ResearchEvidence, ResearchSource, Snapshot } = existing as unknown as {
  RelationInspector: ComponentType<{ id: string; client: ResearchClient; onBack: () => void; onEntity: (id: string) => void; onEvidence: (id: string) => void }>;
  ResearchEvidence: ComponentType<{ id: string; client: ResearchClient; onBack: () => void; onSource: (source: Source) => void }>;
  ResearchSource: ComponentType<{ selection: Source; client: ResearchClient; active: boolean; onBack: () => void; backLabel: string }>;
  Snapshot: ComponentType<{ snapshot: EntitySnapshot; client: ResearchClient; onEntity: (id: string) => void; onEvidence: (id: string) => void; onSource: (source: Source) => void }>;
};
type Position = { x: number; y: number };
type View = Position & { k: number };
type Frame = { x: number; y: number; w: number; h: number };
type Node = { id: string; title: string; kind: string; snapshot?: EntitySnapshot };
type Edge = { id: string; from: string; to: string; label: string; status: string };
type Dataset = { nodes: Node[]; edges: Edge[]; excluded: number; truncated: boolean };
type Branch = { center: string; data: Dataset };
type LayoutNode = Node & { lines: string[]; width: number; height: number; label: boolean };
type Selection = { type: "node" | "edge"; id: string } | null;
export type GraphMemory = {
  data?: Dataset; positions?: Record<string, Position>; frame?: Frame;
  view: View; selected: Selection; candidates: boolean;
  base?: Dataset; branches?: Branch[]; density?: number;
};
const initialView = { x: 0, y: 0, k: 1 };
const kind = (value: string) => value === "organization" || value === "team" || value === "lab" ? "group" : ["work", "concept", "person", "document"].includes(value) ? value : "other";
const statusLabel: Record<string, string> = { supported: "Evidence-backed", candidate: "Candidate", hypothesis: "Hypothesis", semantic: "Semantic link" };

function edgeView(r: EntityRelationView): Edge {
  return { id: r.id, from: r.from.id, to: r.to.id, label: r.label, status:
    r.epistemicCategory === "research_hypothesis" ? "hypothesis" :
      r.verification.state !== "supported" ? "candidate" :
        r.epistemicCategory === "semantic" ? "semantic" : "supported" };
}
function stressData(center = "stress-0", density = 20): Dataset {
  const titles = ["Layout stress test", "Evidence extraction with extended labels", "Experimental interventions", "Publication date and capture date", "Version-aware reading", "Source boundary", "Research methods", "Cross-reference validation", "Long-term follow-up", "Primary artifact", "Temporal reasoning", "Unverified assertion", "Hypothesis review", "Local document index", "Evaluation checklist", "Context assembly", "Document provenance", "Method reconstruction", "Independent replication", "Recorded observation"];
  const all = titles.map((title, i) => ({ id: "stress-" + i, title, kind: ["concept", "work", "person", "organization", "document"][i % 5] }));
  const nodes = center === "stress-0" ? all.slice(0, density)
    : [all.find(n => n.id === center)!, ...all.slice(density, density + 4)];
  const edges = nodes.slice(1).map((n, i) => ({
    id: `ui-only-${center}-${n.id}`, from: center, to: n.id, label: "Synthetic visual test",
    status: ["supported", "candidate", "hypothesis", "semantic"][i % 4],
  }));
  return { nodes, edges, excluded: 0, truncated: false };
}
function extend(base: Dataset, branch: Dataset): Dataset {
  const existing = new Set(base.nodes.map(n => n.id));
  const fresh = branch.nodes.filter(n => !existing.has(n.id));
  const nodes = [...base.nodes, ...fresh.slice(0, Math.min(5, 20 - base.nodes.length))];
  const included = new Set(nodes.map(n => n.id));
  const edges = new Set(base.edges.map(e => e.id));
  const added = branch.edges.filter(e => !edges.has(e.id) && included.has(e.from) && included.has(e.to));
  return { ...base, nodes, edges: [...base.edges, ...added.slice(0, 12)],
    truncated: base.truncated || branch.truncated || nodes.length < base.nodes.length + fresh.length || added.length > 12 };
}
async function load(entry: GraphEntry, candidates: boolean, signal: AbortSignal): Promise<Dataset> {
  if (entry.scope === "stress") return stressData();
  let view: LocalNeighborhood;
  if (candidates) {
    const response = await fetch(`/api/v1/research/grounded/entities/${encodeURIComponent(entry.center.id)}/neighborhood?include_candidates=true`, { signal });
    if (!response.ok || response.headers.get("x-research-dataset") !== "grounded" || response.headers.get("x-read-contract") !== "ui-read.v0.1") throw new Error("Candidate neighborhood could not be read.");
    view = await response.json();
  } else view = await entry.client.neighborhood(entry.center.id, false, signal);
  if (view.center.id !== entry.center.id || view.center.kind !== entry.center.kind || view.nodes.length > 20 || view.query.maxHops !== 1)
    throw new Error("Unexpected neighborhood scope.");
  const [nodes, edges] = await Promise.all([
    Promise.all(view.nodes.map(async ({ object }) => {
      const snapshot = await entry.client.snapshot(object.id, signal);
      return { id: object.id, kind: object.kind, title: snapshot.displayName, snapshot };
    })),
    Promise.all(view.relationIds.map(id => entry.client.relation(id, signal).then(edgeView))),
  ]);
  return { nodes, edges, excluded: view.excluded.reduce((n, row) => n + (row.count || 0), 0), truncated: view.truncated };
}
const signature = (data: Dataset) => JSON.stringify({
  nodes: data.nodes.map(({ id, title, kind }) => [id, title, kind]), edges: data.edges, excluded: data.excluded, truncated: data.truncated,
});
function labels(nodes: Node[], center: string): LayoutNode[] {
  const context = document.createElement("canvas").getContext("2d")!;
  context.font = "500 13px system-ui";
  return nodes.map(n => {
    const lines: string[] = [];
    let current = "";
    const words = /^https?:\/\/[^/]+\//.test(n.title)
      ? n.title.replace(/^https?:\/\//, "").replace("/", "/ ").split(/\s+/)
      : n.title.split(/\s+/);
    for (const word of words) {
      if (current && context.measureText(current + " " + word).width > 176) {
        lines.push(current); current = "";
      }
      current += (current ? " " : "") + word;
    }
    if (current) lines.push(current);
    if (lines.length > 2) lines[1] += "…";
    lines.splice(2);
    for (let i = 0; i < lines.length; i++) {
      if (context.measureText(lines[i]).width <= 183) continue;
      let s = lines[i];
      while (s.length > 1 && context.measureText(s + "…").width > 183) s = s.slice(0, -1);
      lines[i] = s + "…";
    }
    return { ...n, lines, width: Math.max(...lines.map(s => context.measureText(s).width), 26) + 12,
      height: lines.length * 17 + 5, label: nodes.length <= 6 || n.id === center };
  });
}
function bounds(nodes: LayoutNode[], points: Record<string, Position>): Frame {
  let left = -200, right = 200, top = -145, bottom = 145;
  for (const n of nodes) {
    const point = points[n.id];
    const box = labelBox(n, point);
    left = Math.min(left, box.left - 30); right = Math.max(right, box.right + 30);
    top = Math.min(top, point.y - 42); bottom = Math.max(bottom, box.bottom + 34);
  }
  return { x: left, y: top, w: right - left, h: bottom - top };
}
function arrowAction(event: KeyboardEvent<SVGGElement>, fn: () => void) {
  if (event.key === "Enter" || event.key === " ") { event.preventDefault(); event.stopPropagation(); fn(); }
}
function Canvas({ nodes, edges, center, memory, onView, onNode, onEdge, onBlank, onCenter, reset }: {
  nodes: LayoutNode[]; edges: Edge[]; center: string; memory: GraphMemory;
  onView: (view: View) => void; onNode: (node: Node) => void; onEdge: (edge: Edge) => void;
  onBlank: () => void; onCenter: () => void; reset: () => void;
}) {
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ id: number; start: Position; base: View; client: Position; moved: boolean } | null>(null);
  const [hover, setHover] = useState<Selection>(null);
  const [focus, setFocus] = useState<Selection>(null);
  const [dragging, setDragging] = useState(false);
  const [size, setSize] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const el = svg.current!;
    const resize = () => setSize({ w: el.clientWidth, h: el.clientHeight });
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const base = memory.frame!;
  const w = Math.max(base.w, size.w / 1.12), h = Math.max(base.h, size.h / 1.12);
  const frame = { x: base.x - (w - base.w) / 2, y: base.y - (h - base.h) / 2, w, h };
  const fit = Math.min(size.w / w, size.h / h) || 1;
  const labelSize = Math.min(19, Math.max(13, 11.5 / fit));
  const view = memory.view;
  const points = memory.positions!;
  const centerX = frame.x + frame.w / 2, centerY = frame.y + frame.h / 2;
  const active = hover || focus || memory.selected;
  const activeEdge = edges.find(e => active?.type === "edge" && active.id === e.id);
  const highlighted = new Set(activeEdge ? [activeEdge.from, activeEdge.to] : active?.type === "node" ? [active.id, ...edges.filter(e => e.from === active.id || e.to === active.id).flatMap(e => [e.from, e.to])] : []);
  const pointAt = useCallback((x: number, y: number) => {
    const matrix = svg.current?.getScreenCTM();
    return matrix ? new DOMPoint(x, y).matrixTransform(matrix.inverse()) : new DOMPoint(x, y);
  }, []);
  const zoom = useCallback((factor: number, p = { x: centerX, y: centerY }) => {
    const k = Math.max(.6, Math.min(3, view.k * factor)), ratio = k / view.k;
    onView({ k, x: p.x - centerX - (p.x - centerX - view.x) * ratio, y: p.y - centerY - (p.y - centerY - view.y) * ratio });
  }, [view, centerX, centerY, onView]);
  useEffect(() => {
    const el = svg.current!;
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      if (!event.ctrlKey && Math.abs(event.deltaX) > Math.abs(event.deltaY)) {
        const a = pointAt(0, 0), b = pointAt(event.deltaX, event.deltaY);
        onView({ ...view, x: view.x - (b.x - a.x), y: view.y - (b.y - a.y) });
      } else zoom(Math.exp(-Math.max(-120, Math.min(120, event.deltaY)) * .003), pointAt(event.clientX, event.clientY));
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [zoom, pointAt, onView, view]);
  const begin = (event: PointerEvent<SVGSVGElement>) => {
    if (event.button !== 0 || (event.target as Element).closest("[data-graph-item]")) return;
    drag.current = { id: event.pointerId, start: pointAt(event.clientX, event.clientY), base: view,
      client: { x: event.clientX, y: event.clientY }, moved: false };
    event.currentTarget.setPointerCapture(event.pointerId);
    event.currentTarget.focus({ preventScroll: true });
  };
  return <div className="kg-canvas">
    <svg ref={svg} role="group" tabIndex={0} aria-label="Relationship canvas" data-camera={JSON.stringify(view)}
      viewBox={`${frame.x} ${frame.y} ${frame.w} ${frame.h}`} className={dragging ? "kg-dragging" : ""}
      onPointerDown={begin} onPointerMove={event => {
        const d = drag.current;
        if (d?.id !== event.pointerId) return;
        if (!d.moved && Math.hypot(event.clientX - d.client.x, event.clientY - d.client.y) < 5) return;
        if (!d.moved) { d.moved = true; setDragging(true); }
        const p = pointAt(event.clientX, event.clientY);
        onView({ ...d.base, x: d.base.x + p.x - d.start.x, y: d.base.y + p.y - d.start.y });
      }} onPointerUp={event => { if (drag.current?.id === event.pointerId && !drag.current.moved) onBlank(); }}
      onLostPointerCapture={() => { drag.current = null; setDragging(false); }}
      onKeyDown={event => {
        if (event.target !== event.currentTarget) return;
        const shifts: Record<string, Position> = { ArrowLeft: { x: 30, y: 0 }, ArrowRight: { x: -30, y: 0 }, ArrowUp: { x: 0, y: 30 }, ArrowDown: { x: 0, y: -30 } };
        if (event.key === "+" || event.key === "=") zoom(1.2);
        else if (event.key === "-") zoom(1 / 1.2);
        else if (event.key === "0") reset();
        else if (shifts[event.key]) onView({ ...view, x: view.x + shifts[event.key].x, y: view.y + shifts[event.key].y });
        else return;
        event.preventDefault();
      }}>
      <g transform={`translate(${view.x + centerX} ${view.y + centerY}) scale(${view.k}) translate(${-centerX} ${-centerY})`}>
        {edges.map(edge => {
          const a = points[edge.from], b = points[edge.to];
          if (!a || !b) return null;
          const isActive = active?.type === "edge" ? active.id === edge.id : active?.type === "node" && [edge.from, edge.to].includes(active.id);
          const label = `${nodes.find(n => n.id === edge.from)?.title} · ${edge.label} · ${nodes.find(n => n.id === edge.to)?.title} · ${statusLabel[edge.status]}`;
          const same = (value: Selection) => value?.type === "edge" && value.id === edge.id;
          const path = `M ${a.x} ${a.y} L ${b.x} ${b.y}`;
          return <g key={edge.id} role="button" tabIndex={0} aria-label={label} aria-pressed={same(memory.selected)} data-graph-item="edge" data-edge-id={edge.id}
            className={`kg-edge kg-${edge.status} ${isActive ? "active" : active ? "dim" : ""}`}
            onPointerEnter={() => setHover({ type: "edge", id: edge.id })} onPointerLeave={() => setHover(null)}
            onFocus={() => setFocus({ type: "edge", id: edge.id })} onBlur={() => setFocus(null)}
            onClick={() => onEdge(edge)} onKeyDown={e => arrowAction(e, () => onEdge(edge))}>
            <path className="kg-edge-hit" d={path} /><path className="kg-edge-ink" d={path} />
          </g>;
        })}
        {nodes.map(node => {
          const p = points[node.id], isCenter = node.id === center, isActive = highlighted.has(node.id);
          const selected = memory.selected?.type === "node" && memory.selected.id === node.id;
          const showLabel = node.label || (activeEdge ? highlighted.has(node.id) : active?.type === "node" && active.id === node.id);
          return <g key={node.id} transform={`translate(${p.x} ${p.y})`} role="button" tabIndex={0} aria-label={`Open ${node.title}, ${node.kind}`} aria-pressed={selected}
            data-graph-item="node" data-node-id={node.id} data-position={`${p.x},${p.y}`}
            className={`kg-node kg-kind-${kind(node.kind)} ${isCenter ? "center" : ""} ${isActive && activeEdge ? "edge-end" : active && !isActive && !isCenter && !selected ? "dim" : ""}`}
            onPointerEnter={() => setHover({ type: "node", id: node.id })} onPointerLeave={() => setHover(null)}
            onFocus={() => setFocus({ type: "node", id: node.id })} onBlur={() => setFocus(null)}
            onClick={() => onNode(node)} onKeyDown={e => arrowAction(e, () => onNode(node))}>
            <circle className="kg-node-hit" r="19" />
            <circle className="kg-node-ring" r={isCenter ? 14 : 11} />
            <circle className="kg-node-dot" r={isCenter ? 7 : 5} />
            {showLabel && <text className="kg-node-label" style={{ fontSize: labelSize }} textAnchor="middle" y="27">{node.lines.map((line, i) => <tspan key={i} x="0" dy={i ? labelSize + 4 : 0}>{line}</tspan>)}</text>}
          </g>;
        })}
      </g>
    </svg>
    <div className="kg-camera" aria-label="Graph view controls">
      <button className="kg-icon" aria-label="Zoom out" title="Zoom out" onClick={() => zoom(1 / 1.2)} disabled={view.k <= .6}><Minus size={16} /></button>
      <output aria-label="Zoom level">{Math.round(view.k * 100)}%</output>
      <button className="kg-icon" aria-label="Zoom in" title="Zoom in" onClick={() => zoom(1.2)} disabled={view.k >= 3}><Plus size={16} /></button>
      <button className="kg-icon" aria-label="Reset view" title="Reset view" onClick={reset}><Crosshair size={16} /></button>
      <button className="kg-icon" aria-label="Center on starting object" title="Center on starting object" onClick={onCenter}><LocateFixed size={16} /></button>
    </div>
  </div>;
}

export function GraphModal({ entry, memories, onClose, onPaper }: {
  entry: GraphEntry; memories: Map<string, GraphMemory>; onClose: () => void; onPaper: (snapshot: EntitySnapshot) => void;
}) {
  const key = `${entry.scope}:${entry.center.id}`;
  const [memory, setMemory] = useState<GraphMemory>(() => memories.get(key) ?? { view: initialView, selected: null, candidates: false });
  const [pending, setPending] = useState<Dataset>();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [evidence, setEvidence] = useState<string | null>(null);
  const [source, setSource] = useState<Source | null>(null);
  const [mobileInspector, setMobileInspector] = useState(false);
  const [narrow, setNarrow] = useState(() => matchMedia("(max-width: 860px)").matches);
  const [layoutNodes, setLayoutNodes] = useState<LayoutNode[]>(() => memory.data ? labels(memory.data.nodes, entry.center.id) : []);
  const modal = useRef<HTMLDialogElement>(null);
  const inspectorHeading = useRef<HTMLHeadingElement>(null);
  const returnToCanvas = useRef(false);
  const controller = useRef<AbortController | null>(null);
  const latest = useRef(memory); latest.current = memory;
  const update = useCallback((patch: Partial<GraphMemory>) => setMemory(current => {
    const next = { ...current, ...patch };
    memories.set(key, next);
    return next;
  }), [memories, key]);
  const apply = useCallback((base: Dataset, candidates: boolean, branches: Branch[] = [], density?: number) => {
    const visible: Branch[] = [];
    let data = base;
    for (const branch of branches) if (data.nodes.some(n => n.id === branch.center)) {
      data = extend(data, branch.data);
      visible.push(branch);
    }
    const nodes = labels(data.nodes, entry.center.id);
    const t0 = performance.now();
    const points = place(nodes, data.edges, entry.center.id, density ? undefined : latest.current.positions);
    performance.measure("kg-layout", { start: t0, end: performance.now() });
    setLayoutNodes(nodes);
    const selected = latest.current.selected;
    const valid = selected && (selected.type === "node" ? data.nodes : data.edges).some(x => x.id === selected.id);
    update({ base, data, branches: visible, positions: points, frame: (density ? undefined : latest.current.frame) ?? bounds(nodes, points),
      candidates, density: density ?? latest.current.density, selected: density ? null : valid ? selected : null,
      ...(density ? { view: initialView } : {}) });
    setPending(undefined);
  }, [entry.center.id, update]);
  const request = useCallback(async (candidates: boolean, mode: "check" | "apply") => {
    controller.current?.abort();
    const c = new AbortController(); controller.current = c;
    setLoading(true); setError(""); setNotice("");
    try {
      const data = await load(entry, candidates, c.signal);
      if (c.signal.aborted) return;
      if (mode === "check" && latest.current.data) {
        if (signature(data) !== signature(latest.current.base ?? latest.current.data)) setPending(data);
        else { setPending(undefined); setNotice("No newer relations."); }
      } else apply(data, candidates);
    } catch (err) {
      if (!c.signal.aborted) setError(err instanceof Error ? err.message : String(err));
    } finally { if (!c.signal.aborted) setLoading(false); }
  }, [entry, apply]);
  const explore = async (node: Node) => {
    const current = latest.current;
    if (!current.data || loading || node.id === entry.center.id) return;
    controller.current?.abort();
    const c = new AbortController();
    controller.current = c;
    setLoading(true); setError(""); setNotice("");
    try {
      const data = entry.scope === "stress" ? stressData(node.id, current.density ?? 20)
        : await load({ ...entry, center: { id: node.id, kind: node.kind } as ObjectRef }, current.candidates, c.signal);
      if (c.signal.aborted) return;
      const next = extend(current.data, data);
      if (next.nodes.length === current.data.nodes.length && next.edges.length === current.data.edges.length) {
        setNotice(next.truncated && current.data.nodes.length === 20 ? "This view is limited to 20 objects." : "No additional recorded relations.");
        return;
      }
      const branches = [...(current.branches ?? []), { center: node.id, data }];
      apply(current.base ?? current.data, current.candidates, branches);
    } catch (err) {
      if (!c.signal.aborted) setError(err instanceof Error ? err.message : String(err));
    } finally { if (!c.signal.aborted) setLoading(false); }
  };
  useLayoutEffect(() => {
    const dialog = modal.current!;
    dialog.showModal();
    const selected = latest.current.selected;
    if (selected) {
      const attr = selected.type === "node" ? "data-node-id" : "data-edge-id";
      dialog.querySelector<SVGElement>(`[${attr}="${CSS.escape(selected.id)}"]`)?.focus({ preventScroll: true });
    }
    return () => { dialog.close(); controller.current?.abort(); };
  }, []);
  useEffect(() => { if (!latest.current.data) void request(latest.current.candidates, "apply"); }, [request]);
  useEffect(() => {
    const query = matchMedia("(max-width: 860px)");
    const change = () => setNarrow(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, []);
  const ready = !!memory.data;
  useLayoutEffect(() => {
    if (ready) performance.measure("kg-open", "kg-open-request");
  }, [ready]);
  useLayoutEffect(() => {
    if (mobileInspector) inspectorHeading.current?.focus({ preventScroll: true });
    else if (returnToCanvas.current) {
      modal.current?.querySelector<SVGElement>(".kg-canvas svg")?.focus({ preventScroll: true });
      returnToCanvas.current = false;
    }
  }, [mobileInspector, memory.selected, evidence, source]);
  const backToCanvas = () => {
    returnToCanvas.current = true;
    setMobileInspector(false);
  };
  const close = () => { modal.current?.close(); onClose(); };
  const clear = () => { update({ selected: null }); setEvidence(null); setSource(null); backToCanvas(); };
  const centerStartingObject = () => {
    const frame = latest.current.frame;
    const start = latest.current.positions?.[entry.center.id];
    if (!frame || !start) return;
    const k = latest.current.view.k;
    update({ selected: { type: "node", id: entry.center.id },
      view: { x: (frame.x + frame.w / 2 - start.x) * k, y: (frame.y + frame.h / 2 - start.y) * k, k } });
    setEvidence(null); setSource(null); backToCanvas();
  };
  const selectNode = (node: Node) => {
    update({ selected: { type: "node", id: node.id } }); setEvidence(null); setSource(null); setMobileInspector(true);
  };
  const selectEdge = (edge: Edge) => {
    update({ selected: { type: "edge", id: edge.id } }); setEvidence(null); setSource(null); setMobileInspector(true);
  };
  const openEntity = (id: string) => {
    const node = memory.data?.nodes.find(n => n.id === id);
    if (node) selectNode(node);
    else setNotice("This object is outside the current one-hop view.");
  };
  const selectedNode = memory.selected?.type === "node" ? memory.data?.nodes.find(n => n.id === memory.selected?.id) : null;
  const selectedEdge = memory.selected?.type === "edge" ? memory.data?.edges.find(n => n.id === memory.selected?.id) : null;
  const isEmpty = ready && memory.data!.edges.length === 0;
  return <dialog ref={modal} className="kg-dialog" data-sparse={entry.scope !== "stress"} aria-labelledby="kg-title" onCancel={e => { e.preventDefault(); close(); }}>
    <header className="kg-dialog-head">
      <div><p className="kg-overline">{entry.scope === "stress" ? "Synthetic · layout only" : entry.scope === "local" ? "Local source · read-only" : "Reviewed public records"}</p>
        <h2 id="kg-title">Local Graph</h2><p className="kg-graph-center">{entry.label}</p></div>
      <div className="kg-graph-tools">
        {entry.scope === "stress" && <select aria-label="Layout test density" value={memory.density ?? 20} onChange={event => {
          const density = Number(event.currentTarget.value);
          apply(stressData("stress-0", density), false, [], density); setNotice(""); backToCanvas();
        }}><option value="6">6 nodes</option><option value="12">12 nodes</option><option value="20">20 nodes</option></select>}
        <button className="kg-icon kg-inspector-trigger" aria-label="Open connections" title="Open connections" onClick={() => setMobileInspector(true)}><List size={17} /></button>
        {entry.scope !== "stress" && <button className="kg-icon" aria-label="Check for relation updates" title="Check for relation updates" disabled={loading} onClick={() => void request(memory.candidates, "check")}><RefreshCw size={17} /></button>}
        <button className="kg-icon" aria-label="Close graph" title="Close graph" onClick={close} autoFocus><X size={19} /></button>
      </div>
    </header>
    <div className="kg-graph-body">
      <section className="kg-map" aria-label="Local neighborhood" inert={narrow && mobileInspector}>
        {error && <p className="kg-inline-status" role="alert">{error}</p>}
        {notice && <p className="kg-inline-status" role="status">{notice}</p>}
        {pending && <button className="kg-button kg-pending" onClick={() => { apply(pending, memory.candidates, memory.branches); setNotice(""); }}>Apply relation updates</button>}
        {ready ? <Canvas nodes={layoutNodes} edges={memory.data!.edges} center={entry.center.id} memory={memory}
          onView={view => update({ view })} onNode={selectNode} onEdge={selectEdge} onBlank={clear} onCenter={centerStartingObject}
          reset={() => update({ view: initialView, frame: bounds(layoutNodes, memory.positions!) })} />
          : !error && <p className="kg-placeholder" role="status">Opening neighborhood…</p>}
        {isEmpty && <p className="kg-map-empty" role="status">No stored relations</p>}
        {ready && <footer className="kg-map-footer">
          <span>{memory.data!.nodes.length} {memory.data!.nodes.length === 1 ? "node" : "nodes"} · {memory.data!.edges.length} {memory.data!.edges.length === 1 ? "relation" : "relations"} · {memory.branches?.length ? "Expanded" : "1 hop"}{memory.data!.truncated ? " · limited" : ""}</span>
          <div className="kg-legend" aria-label="Visible node types">
            {[...new Set(memory.data!.nodes.map(n => kind(n.kind)))].map(k => <span key={k} className={`kg-kind-${k}`}><i />{k === "group" ? "Institution" : k[0].toUpperCase() + k.slice(1)}</span>)}
          </div>
        </footer>}
      </section>
      <aside className={`kg-inspector ${mobileInspector ? "kg-inspector-open" : ""}`} aria-label="Relationship inspector">
        <div className="kg-inspector-head">
          <h3 ref={inspectorHeading} tabIndex={-1}>{source ? "Source version" : evidence ? "Evidence" : selectedEdge ? "Relationship" : selectedNode ? "Object" : "Connections"}</h3>
          <button className="kg-icon kg-inspector-trigger" aria-label="Back to graph canvas" title="Back to graph canvas" onClick={backToCanvas}><ArrowLeft size={16} /></button>
        </div>
        {entry.scope === "stress" && (selectedNode || selectedEdge) ? <div className="kg-inspector-content">
          <button className="kg-button" onClick={clear}><ArrowLeft size={14} /> Connections</button>
          <p>Synthetic fixture · {selectedNode?.title ?? statusLabel[selectedEdge!.status]}</p>
          <p className="kg-muted">No research evidence.</p>
          {selectedNode && selectedNode.id !== entry.center.id && <button className="kg-button" disabled={loading || memory.data!.nodes.length >= 20} onClick={() => void explore(selectedNode)}><GitBranch size={15} /> Explore one hop</button>}
        </div> : source ? <ResearchSource client={entry.client} active selection={source} onBack={() => setSource(null)} backLabel="Back to evidence" />
        : evidence ? <ResearchEvidence id={evidence} client={entry.client} onBack={() => setEvidence(null)} onSource={setSource} />
        : selectedEdge ? <RelationInspector id={selectedEdge.id} client={entry.client} onBack={clear} onEntity={openEntity} onEvidence={setEvidence} />
        : selectedNode?.snapshot ? <div className="kg-inspector-content">
          <button className="kg-button" onClick={clear}><ArrowLeft size={14} /> Connections</button>
          <div className="kg-object-actions">
            {paperSource(selectedNode.snapshot) && <button className="kg-button kg-primary" onClick={() => onPaper(selectedNode.snapshot!)}><BookOpen size={15} /> Open reading record</button>}
            {selectedNode.kind === "document" && entry.onDocument && <button className="kg-button kg-primary" onClick={() => { if (entry.onDocument?.(selectedNode.id)) close(); }}><BookOpen size={15} /> Open article</button>}
            {selectedNode.id !== entry.center.id && <button className="kg-button" disabled={loading || memory.data!.nodes.length >= 20} onClick={() => void explore(selectedNode)}><GitBranch size={15} /> Explore one hop</button>}
          </div>
          <Snapshot snapshot={selectedNode.snapshot} client={entry.client} onEntity={openEntity} onSource={setSource} onEvidence={setEvidence} />
        </div> : <div className="kg-inspector-content">
          {isEmpty && <p className="kg-muted">No recorded link in this view.</p>}
          {memory.data?.edges.map(edge => <button key={edge.id} className="kg-connection" onClick={() => selectEdge(edge)}>
            <GitBranch size={15} /><span><strong>{memory.data!.nodes.find(n => n.id === (edge.from === entry.center.id ? edge.to : edge.from))?.title ?? edge.label}</strong>
              <small>{edge.label} · {statusLabel[edge.status]}</small></span>
          </button>)}
          {entry.scope === "reviewed" && (memory.data?.excluded || memory.candidates) ? <label className="kg-candidates">
            <input type="checkbox" checked={memory.candidates} disabled={loading} onChange={event => void request(event.currentTarget.checked, "apply")} />
            Include exploratory links
          </label> : null}
          {ready && <details className="kg-node-index"><summary>Objects ({memory.data!.nodes.length})</summary>
            {memory.data!.nodes.map(node => <button key={node.id} className="kg-connection" onClick={() => selectNode(node)}>
              <span className={`kg-kind-${kind(node.kind)} kg-index-dot`} /><span>{node.title}<small>{node.kind}</small></span>
            </button>)}
          </details>}
        </div>}
      </aside>
    </div>
  </dialog>;
}
