# Figma Visual Source of Truth

Status: active implementation constraint.

Updated: 2026-09-29.

## Decision

### Scoped Integration Approval: 2026-11-12

The user explicitly approved promoting the tested neutral Reader themes,
content-driven compact reading, Local Graph overlay and versioned return into
the real WebUI in this batch. See
[Integrated Reading V0.1](integrated-reading-v0.1.md). This scoped exception
does not approve a general redesign or claim that Figma was updated. Desktop
rail/Stream/Context dimensions remain; the compact Reader may temporarily
replace the list. All other Approved Visual Spec constraints still apply.

For GetInformation WebUI, **approved visual design is authored in Figma first and is the visual source of truth for implementation**.

Work/Codex must not reinterpret or silently improve approved visual choices while implementing them. This applies to layout, widths, spacing, border treatment, density, hierarchy, typography, visual grouping, pane composition, and intended motion.

If implementation constraints require a visible design change:

1. explain the constraint;
2. update or approve the changed design in Figma first;
3. update this repository contract if the change affects behavior or a durable visual rule;
4. only then change production code.

The implementation may add truthful loading/error/empty states required by real data, but those states must preserve the approved visual language and must not fabricate evidence or status.

## Approved Figma authority

Figma file:

- `01 — GetInformation UI`
- file key: `ZW3xEOqpb1UXUdXSzm0rwG`
- approved page: `07 — Approved Visual Spec`
- page node: `70:2`

Canonical approved desktop nodes:

| Surface | Node | Role |
|---|---|---|
| Stream | `70:7` — `Stream / Approved Desktop` | canonical 1440×1024 Stream visual target |
| Library | `70:123` — `Library / Approved Desktop` | canonical 1440×1024 semantic Library target |
| Rules | `70:242` — `Approved Visual Rules` | approved visual delta and implementation notes |

Historical / non-authoritative pages:

- `04 — Prototype`: historical interaction validation; do not treat it as the latest visual implementation target.
- `05 — Current Product`: implementation snapshot / comparison aid, not the approved next visual target.
- `06 — Library Exploration`: exploration history; useful for rationale, but `07` is the approved target.

## Approved visual delta

### Stream

Stream is a **continuous chronological surface**, not a stack of independent cards.

Approved visual rules:

- maintain the 64px global rail and 340px Stream column;
- use a light vertical time spine connecting avatar/event nodes;
- the spine communicates chronology only, never causality;
- default events have no enclosing card border;
- hover may use a subtle background;
- selected Event uses a subtle background with a small radius, not a strong border;
- unread remains a small blue indicator;
- date groups such as `TODAY` / `YESTERDAY` may segment the continuous timeline;
- Reader remains the visual center.

### Library

Library is a **semantic exploration surface** with two projections over the same data:

- Graph for nearby exploration;
- List for direct lookup/filtering.

Approved graph rules:

- local graph around a selected person/lab/concept/work;
- node-dot + lightweight label style, not flowchart cards;
- selected node is visually stronger;
- factual, similarity, and hypothesis relationships remain visually distinct;
- relationship labels should not clutter every edge by default;
- edge details belong in the right inspector;
- graph is navigation context, not the database and not the main content.

Canonical desktop structure:

- 64px global rail;
- 340px local graph/list pane;
- flexible selected-node main profile;
- 320px Target Context rail.

The right Target Context rail may show:

- selected relationship summary/evidence state;
- Recent Activity as a compact vertical event timeline;
- source channels and coverage gaps.

### Global navigation

Primary workspaces:

- Stream
- Library

Utilities:

- Sources and Activity are consolidated under one **Operations** entry rather than occupying separate primary navigation slots.

Reader-local surfaces such as Context and Evidence remain local to the Reader; they are not global navigation destinations.

## Figma → implementation protocol

Before changing visual implementation, Work must:

1. read this document;
2. read `docs/architecture/figma-workbench-alignment.md`;
3. read the relevant behavior/data sections of `ui-backend-contract-v0.2.md`;
4. inspect the exact approved Figma node, not only a screenshot;
5. create an explicit mapping between Figma measurements/tokens and React/CSS structures;
6. implement the approved visual without unapproved visual reinterpretation.

For the canonical desktop state, the implementation should compare the running WebUI against a 1440×1024 export/screenshot of the approved Figma node.

A useful QA loop is:

```text
approved Figma node
→ implement
→ Playwright screenshot at canonical viewport
→ side-by-side / perceptual diff
→ fix visual differences
```

Pixel-perfect equality across browser rasterization, font engines, OS anti-aliasing, native controls, and device-pixel ratio is not guaranteed. The requirement is **spec fidelity**: dimensions, spacing, hierarchy, typography choices, border/radius treatment, colors, motion intent, and component composition should match the approved Figma design unless an explicit approved exception exists.

## Responsive behavior

Desktop canonical design is 1440×1024.

Responsive behavior may reflow at established breakpoints, but it must preserve:

- the same information hierarchy;
- the same Stream chronological language;
- the same Library semantic-exploration language;
- Reader primacy;
- Context/Evidence locality;
- no invented navigation or unsupported status.

Responsive changes that materially alter the visual model require their own approved Figma state before implementation.

## Semantics remain code/data constrained

Figma owns approved **visual form**.

Repository contracts and real data own **truth semantics**.

Therefore:

- Figma must not force fake `Verified` / `Grounded` states;
- real evidence gaps remain visible;
- relationship types and evidence requirements remain governed by the UI/backend contract;
- implementation must not fabricate data merely to match a mock visual.

## Related

- `docs/architecture/figma-workbench-alignment.md`
- `docs/architecture/ui-backend-contract-v0.2.md`
- `docs/architecture/webui-first-vertical-slice-v0.1.md`
