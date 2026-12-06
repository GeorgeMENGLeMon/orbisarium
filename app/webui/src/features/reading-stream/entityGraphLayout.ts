import type { Position } from "../graph/layout";
import type { EntityGraphEdge, EntityGraphNode } from "./client";

// Seed the bounded projection deterministically, then shorten links while keeping unrelated dots apart.
// Layout is computed once per neighborhood; selecting or dragging a node never restarts it.
export function layoutEntityGraph(nodes: EntityGraphNode[], edges: EntityGraphEdge[], center: string): Record<string, Position> {
  const ordered = [...nodes].sort((a, b) => Number(b.id === center) - Number(a.id === center) || a.id.localeCompare(b.id));
  const index = new Map(ordered.map((n, i) => [n.id, i]));
  const points = ordered.map((_, i) => {
    const angle = (i - 1) * 2 * Math.PI / Math.max(1, ordered.length - 1) - .48;
    const radius = i ? 115 + 23 * Math.sqrt(i) : 0;
    return {x: Math.cos(angle) * radius, y: Math.sin(angle) * radius};
  });
  const links = edges.map(e => [index.get(e.source)!, index.get(e.target)!]);
  const velocity = points.map(() => ({x: 0, y: 0}));
  for (let step = 0; step < 220; step++) {
    const force = points.map(p => ({x: -p.x * .008, y: -p.y * .008}));
    for (let i = 0; i < points.length; i++) {
      for (let j = i + 1; j < points.length; j++) {
        const dx = points[i].x - points[j].x, dy = points[i].y - points[j].y;
        const distance = Math.max(1, Math.hypot(dx, dy));
        const repel = 14000 / (distance * distance);
        force[i].x += dx / distance * repel; force[i].y += dy / distance * repel;
        force[j].x -= dx / distance * repel; force[j].y -= dy / distance * repel;
      }
    }
    for (const [a, b] of links) {
      const dx = points[b].x - points[a].x, dy = points[b].y - points[a].y;
      const distance = Math.max(1, Math.hypot(dx, dy));
      const spring = (distance - 95) * .035 / distance;
      force[a].x += dx * spring; force[a].y += dy * spring;
      force[b].x -= dx * spring; force[b].y -= dy * spring;
    }
    for (let i = 1; i < points.length; i++) {
      velocity[i].x = (velocity[i].x + force[i].x) * .72;
      velocity[i].y = (velocity[i].y + force[i].y) * .72;
      points[i].x += velocity[i].x; points[i].y += velocity[i].y;
    }
  }
  return Object.fromEntries(ordered.map((node,i) => [node.id, points[i]]));
}
