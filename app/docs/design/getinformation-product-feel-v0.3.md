# GetInformation V0.3 — Product Feel Pass

Status: design direction, not yet approved visual authority  
Date: 2026-09-29

## Objective

Pause feature expansion and bring Home + Library from functional prototype quality to mature product quality.

Primary outcome:

> A 10-second screen recording of Home timeline or Library graph should already feel recognizably GetInformation.

## Product-feel target

- calm
- editorial
- quiet
- spatially coherent
- research-oriented
- premium but not decorative
- information-dense without feeling busy
- modern without generic SaaS chrome

Avoid:

- admin dashboard look
- heavy card stacks
- excessive pills
- visible implementation language
- debug metadata in normal reading surfaces
- arbitrary animation
- hand-drawn icon inconsistency

## Signature interactions

### 1. Entity Timeline

Home is not a normal feed.

The vertical axis passes through entity nodes. Each node means:

> entity @ time → event

Timeline should make chronology spatially obvious while keeping article/event content calm.

### 2. Local Semantic Space

Library graph should feel like a living local knowledge space:

- selected entity as center of gravity
- draggable nodes
- spring/force response
- semantic proximity
- smooth recentering
- graph remains context while profile changes

## Visual hierarchy

Every screen should define four layers:

1. Primary content
2. Supporting context
3. Controls
4. System/background information

Only the first two should dominate.

Default rule:

> If an element can be removed without harming comprehension or control, remove it.

## Surface strategy

Use fewer visible borders.

Prefer hierarchy through:

- spacing
- alignment
- type
- background contrast
- grouping/proximity

Borders appear only when they communicate:

- input boundary
- interactive affordance
- selected/focused state
- modal/popover separation

## Typography

Use Geist Sans for editorial/product surfaces.

Use Geist Mono selectively for:

- timestamps
- technical IDs
- operational metadata
- Dashboard/system surfaces

Target role system:

- Display
- Title
- Section
- Body
- Meta

Avoid a unique font size for every component.

## Spacing rhythm

Prefer:

- 4
- 8
- 12
- 16
- 24
- 32
- 48

Allow optical exceptions, but do not create arbitrary spacing per component.

## Radius hierarchy

Suggested:

- 4px — tiny control/status
- 8px — controls/popovers
- 12px — major floating surface

Do not default everything to 6px.

## Motion system

Motion must describe spatial continuity.

Suggested tokens:

- micro: 90ms
- control: 140ms
- panel: 180ms
- spatial: 240ms

One easing family should cover the product.

Key choreography:

- timeline event → Reader update
- graph node → recenter + neighbor movement + profile update
- Context ↔ Evidence
- pane expand/collapse
- profile → Reader → return

## Icon system

Adopt one icon family or one custom icon grammar.

Rules:

- consistent stroke
- consistent optical box
- consistent active state
- consistent corner geometry
- no ad-hoc icon styles mixed together

## Copy cleanup

Remove user-visible implementation language such as:

- selected from local semantic graph
- pane target widths
- debug review-state prose

Normal surfaces should speak in product/domain language.

## Content realism

Use real or reliably sourced:

- portraits/logos
- organization names
- roles
- publication titles
- source names/icons
- profile links

Real content is part of the visual system.

## Scope

Polish first:

1. Home / Entity Timeline
2. Library / Local Semantic Space
3. Person profile
4. Reader transition/context behavior

Do not expand Signals/Research/Dashboard visually until Home + Library establish the design language.

## Workflow

1. Define art direction in this document.
2. Use Figma Make to explore motion/interaction and screen-level composition.
3. Review two core surfaces: Home and Library.
4. Back-port approved visual changes into Figma Design Approved Visual Spec.
5. Only then ask Work/Codex to implement production WebUI.
