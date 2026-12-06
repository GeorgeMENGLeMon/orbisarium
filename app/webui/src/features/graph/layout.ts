export type Position = { x: number; y: number };
type LayoutNode = { id: string; width: number; height: number; label: boolean };
type LayoutEdge = { from: string; to: string };
type Box = { left: number; right: number; top: number; bottom: number };

const gap = 10;
export const labelBox = (node: Pick<LayoutNode, "width" | "height">, point: Position) => ({
  left: point.x - node.width / 2, right: point.x + node.width / 2,
  top: point.y + 16, bottom: point.y + 16 + (node.height || 36),
});
export const overlaps = (a: Box, b: Box) =>
  a.left < b.right + gap && a.right > b.left - gap &&
  a.top < b.bottom + gap && a.bottom > b.top - gap;

function segmentDistance(p: Position, a: Position, b: Position) {
  const dx = b.x - a.x, dy = b.y - a.y;
  const t = Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(p.x - a.x - t * dx, p.y - a.y - t * dy);
}

export function place(nodes: LayoutNode[], edges: LayoutEdge[], center: string, previous: Record<string, Position> = {}): Record<string, Position> {
  if (!nodes.some(node => node.id === center) || nodes.length > 20) throw new Error("Expected a bounded graph containing its center");
  const positioned: Record<string, Position> = Object.create(null);
  positioned[center] = { x: 0, y: 0 };
  const connected = new Map<string, Set<string>>();
  for (const { from, to } of edges) {
    for (const [a, b] of [[from, to], [to, from]]) {
      if (!connected.has(a)) connected.set(a, new Set());
      connected.get(a)!.add(b);
    }
  }
  const others = nodes.filter(n => n.id !== center).sort((a, b) =>
    Number(!!b.label) - Number(!!a.label) ||
    (connected.get(b.id)?.size || 0) - (connected.get(a.id)?.size || 0) ||
    (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  for (const n of others) if (previous[n.id]) positioned[n.id] = previous[n.id];
  const byId = new Map(nodes.map(n => [n.id, n]));
  const preferred = [-24, 153, 45, -128, 101, -68, 190, 17, -100, 121];
  for (const [index, n] of others.entries()) {
    if (positioned[n.id]) continue;
    if (nodes.length === 2) {
      positioned[n.id] = { x: Math.max(182, (n.width + byId.get(center)!.width) / 2 + 22), y: -42 };
      continue;
    }
    const angle = (nodes.length <= 6 ? preferred[index] : -24 + index * 137.508) * Math.PI / 180;
    const occupied = Object.entries(positioned);
    const close = [...(connected.get(n.id) || [])].map(id => positioned[id]).filter(Boolean);
    const drawn = edges.filter(e => positioned[e.from] && positioned[e.to]).map(e => [positioned[e.from], positioned[e.to]]);
    let best: Position | undefined, bestScore = Infinity;
    // Bounded, deterministic search, not a simulation. Labels are reserved before placement.
    for (let radius = 102; radius <= 610; radius += 23) for (let degrees = 0; degrees < 360; degrees += 12) {
      const theta = degrees * Math.PI / 180;
      const point = { x: Math.round(radius * 1.24 * Math.cos(theta)), y: Math.round(radius * Math.sin(theta)) };
      const hit = { left: point.x - 17, right: point.x + 17, top: point.y - 17, bottom: point.y + 17 };
      const box = n.label ? labelBox(n, point) : hit;
      if (occupied.some(([id, other]) => {
        const otherHit = { left: other.x - 17, right: other.x + 17, top: other.y - 17, bottom: other.y + 17 };
        const label = byId.get(id)!.label ? labelBox(byId.get(id)!, other) : otherHit;
        return Math.hypot(other.x - point.x, other.y - point.y) < 45 ||
          overlaps(box, label) || overlaps(box, otherHit) || overlaps(hit, label);
      })) continue;
      const overlapsEdge = drawn.some(([a, b]) => segmentDistance(point, a, b) < 19) ||
        close.some(end => occupied.some(([, other]) => other !== end && segmentDistance(other, point, end) < 19));
      const cost = radius + 78 * (1 - Math.cos(theta - angle)) +
        (overlapsEdge ? 360 : 0) +
        close.reduce((sum, other) => sum + Math.hypot(other.x - point.x, other.y - point.y), 0) * .11;
      if (cost < bestScore) { bestScore = cost; best = point; }
    }
    if (!best) throw new Error("No safe position for bounded graph");
    positioned[n.id] = best;
  }
  return Object.fromEntries(Object.entries(positioned));
}
