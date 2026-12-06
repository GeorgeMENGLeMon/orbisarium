import { expect, test } from "vitest";

test("bounded layout is deterministic, reserves labels, and preserves positions on expansion", async () => {
  const { labelBox, overlaps, place } = await import("./layout");
  const nodes = Array.from({ length: 20 }, (_, i) => ({ id: `test-${i}`, width: 190, height: 39, label: true }));
  const edges = nodes.slice(1).map(node => ({ from: nodes[0].id, to: node.id }));
  const points = place(nodes, edges, nodes[0].id);
  expect(place(nodes, edges, nodes[0].id)).toEqual(points);
  for (const [i, a] of nodes.entries()) for (const b of nodes.slice(i + 1)) {
    expect(overlaps(labelBox(a, points[a.id]), labelBox(b, points[b.id]))).toBe(false);
  }
  const initial = place(nodes.slice(0, 6), edges.slice(0, 5), nodes[0].id);
  const expanded = place(nodes, edges, nodes[0].id, initial);
  for (const node of nodes.slice(0, 6)) expect(expanded[node.id]).toEqual(initial[node.id]);
});
