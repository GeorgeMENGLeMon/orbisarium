import { test } from "node:test";
import assert from "node:assert/strict";
import { place, labelBox, overlaps } from "./layout.mjs";

const node = (id, width = 110, label = true) => ({ id, width, label });
test("single center, balanced pair and repeatable branches", () => {
  assert.deepEqual(place([node("c")], [], "c"), { c: { x: 0, y: 0 } });
  const pair = place([node("c"), node("a", 210)], [{ from: "c", to: "a" }], "c");
  assert.ok(pair.a.x > 100 && pair.a.y !== 0);
  assert.equal(overlaps(labelBox(node("c"), pair.c), labelBox(node("a", 210), pair.a)), false);
});

test("long labels and hit areas stay apart; accepted additions retain positions", () => {
  const nodes = [node("c", 140), ...Array.from({ length: 19 }, (_, i) => node("n" + i, 90 + i * 4, i < 5))];
  const edges = nodes.slice(1).map(n => ({ from: "c", to: n.id }));
  const first = place(nodes.slice(0, 6), edges.slice(0, 5), "c");
  const all = place(nodes, edges, "c", first);
  assert.deepEqual(place([...nodes].reverse(), [...edges].reverse(), "c", first), all);
  for (const n of nodes.slice(0, 6)) assert.deepEqual(all[n.id], first[n.id]);
  for (const [i, n] of nodes.entries()) for (const m of nodes.slice(i + 1)) {
    assert.ok(Math.hypot(all[n.id].x - all[m.id].x, all[n.id].y - all[m.id].y) >= 45);
    if (n.label && m.label) assert.equal(overlaps(labelBox(n, all[n.id]), labelBox(m, all[m.id])), false);
  }
});
