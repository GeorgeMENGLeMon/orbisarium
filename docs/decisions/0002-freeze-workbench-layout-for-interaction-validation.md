# 0002 — Freeze Workbench Layout for Interaction Validation

Status: accepted for prototype validation

Date: 2026-09-25

## Context

The first Figma workbench direction converged on a three-region desktop layout:

- a compact left navigation rail;
- a chronological research timeline;
- a reader-heavy main workspace.

Earlier explorations considered stronger graph-like timeline treatments and broader redesign variants. The current direction is sufficiently coherent to stop regenerating the whole screen and move into interaction/data-semantic validation.

Existing WebUI review work already favored:

- a compact persistent rail;
- list/master-detail patterns;
- a narrower long-form reading measure;
- provenance side peeks rather than full-width metadata;
- graphs as secondary investigative surfaces rather than the default navigation model.

## Decision

For the next design/prototype iteration:

1. Preserve the overall workbench layout.
2. Treat the timeline as a chronological stack, not a relationship graph.
3. Keep relationship graphs for Target/Topic/Connections exploration.
4. Keep the Reader as the primary workspace.
5. Add a secondary Context Rail for provenance, evidence, related events, and continuation actions.
6. Use explicit Focus Lens controls for multi-entity filtering.
7. Keep Focus Lens height stable; overflow collapses to `+N`.
8. Event-card click opens the Reader.
9. Entity avatar/name opens Target Profile.
10. Shift-click entity is a prototype candidate for add/remove Focus Lens.
11. Separate processing status from evidence/verification status.
12. Defer final branding, typography, color, iconography, and motion until the core prototype flow is usable.

## Prototype sequence

Validate this path first:

`All Timeline → Focused Timeline → Event Selected → Evidence Open → Target Profile`

Only after this flow works should the design expand materially into the remaining product screens.

## Reader interaction candidates

Two reader ideas are intentionally kept prototype-first:

- passage highlighting / notes;
- a focus/spotlight reading mode that reduces peripheral visual emphasis.

Neither is committed to implementation until usability is tested.

## Consequences

### Positive

- preserves momentum;
- avoids repeated full-screen redesign;
- makes backend/UI semantics testable;
- creates a stable base for components and prototype interactions;
- keeps the product focused on research reading instead of decorative dashboard work.

### Trade-offs

- the current visual theme may not be the final one;
- some details will be intentionally rough while interaction semantics are validated;
- the relationship graph is postponed from the main workbench even though it remains an important later capability.

## Related

- `docs/architecture/ui-backend-contract-v0.1.md`
- `docs/architecture/webui-review-synthesis.md`
- `docs/architecture/adaptive-intelligence-graph-v2.md`
