/* Geometry/content regressions for the documentation figures; no product runtime. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {roundedRoute, svg, data} = require('../scripts/export_reference_figures.cjs');

test('elbow rounding changes the centerline, preserving the end and open-V marker', () => {
  const d = roundedRoute([[0, 0], [60, 0], [60, 50]], 12);
  assert.equal(d, 'M0 0 L48 0 Q60 0 60 12 L60 50');
});
test('short elbows clamp the radius without overshoot or reversing a segment', () => {
  assert.equal(roundedRoute([[0,0],[6,0],[6,4],[20,4]], 12),
    'M0 0 L4 0 Q6 0 6 2 L6 2 Q6 4 8 4 L20 4');
});
test('reversed routes round correctly; straight paths do not acquire curves', () => {
  assert.equal(roundedRoute([[60,50],[60,0],[0,0]],12), 'M60 50 L60 12 Q60 0 48 0 L0 0');
  assert.equal(roundedRoute([[0,0],[50,0]],12),'M0 0 L50 0');
});
test('invalid or non-orthogonal routes are rejected rather than silently distorted', () => {
  for (const route of [[[0,0]], [[0,0],[NaN,2]], [[0,0],[5,5]], [[0,0],[0,0]]]) {
    assert.throws(() => roundedRoute(route,12));
  }
});
test('palette roles resolve to the traced four-color snapshot, without per-node hex overrides', () => {
  assert.equal(data.style.palette.id, 'classic-paper-c');
  assert.deepEqual(Object.values(data.style.palette.colors), ['#BED8EF','#F0C7A6','#CFE3CF','#DDD0EC']);
  assert.match(data.style.palette.origin.sha256, /^[a-f0-9]{64}$/);
  for (const f of data.figures) for (const n of [...(f.groups || []), ...f.nodes]) {
    assert.ok(n.role in data.style.palette.colors, `${f.id}/${n.id}`);
    assert.equal(n.color, undefined);
  }
});
test('every directed relationship has a visible segment-bound label and full meaning', () => {
  for (const f of data.figures) for (const e of f.edges) {
    assert.ok(e.meaning && e.from && e.to, e.id);
    assert.ok(e.label.text && Number.isInteger(e.label.segment), e.id);
    assert.ok(e.points[e.label.segment + 1], e.id);
    const output = svg(f);
    assert.ok(output.includes(`data-for="${e.id}"`), e.id);
    assert.ok(output.includes(e.label.text), e.id);
    assert.match(output, /markerUnits="userSpaceOnUse"/);
    assert.match(output, /M2 2 L12 7 L2 12/);
    assert.doesNotMatch(output, /<polyline|foreignObject|<image\b/);
  }
});
test('Scholar identity, relevance and independence are parallel checks, not exclusive outcomes', () => {
  const f = data.figures.find(f => f.id === 'scholar-route');
  const g = f.groups.find(g => g.id === 'verify');
  assert.equal(g.relationship, 'parallel-checks');
  assert.deepEqual(g.members, ['authored','related','independence']);
  assert.ok(f.nodes.find(n => n.id === 'unknown').lines.join('').includes('不制造'));
  assert.ok(f.edges.some(e => e.from === 'verify' && e.to === 'attention'));
  assert.ok(!f.edges.some(e => ['authored','related','independence'].includes(e.from)));
});
test('persistent research supports the bounded run, with an explicitly conditional restart', () => {
  const f = data.figures.find(f => f.id === 'research-loops');
  assert.equal(f.nodes.find(n => n.id === 'state').kind, 'foundation');
  assert.ok(f.edges.some(e => e.from === 'state' && e.to === 'run'));
  const restart = f.edges.find(e => e.from === 'revisit' && e.to === 'trigger');
  assert.equal(restart.dashed, true);
  assert.match(restart.meaning, /候选/);
  assert.ok(!f.edges.some(e => e.from === 'revisit' && e.to === 'run'));
});
