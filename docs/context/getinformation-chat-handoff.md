# GetInformation — Current Chat Handoff

Status: active high-fidelity semantic snapshot.

Updated: 2026-09-29.

Repository: https://github.com/GeorgeMENGLeMon/my-information-research-lab

## 1. Product identity

GetInformation is a personal CS/AI research-intelligence workspace.

Core loop:

`Observe → Understand → Connect → Judge → Continue`

The goal is not maximum information volume. It is traceable, accumulative, personalized research understanding that helps decide:

- what to read next;
- which people/labs to follow;
- which research directions matter;
- what to reproduce;
- what questions/opportunities to pursue.

The product is not:

- a paper-only search engine;
- an endless bookmark list;
- a generic chatbot;
- a daily long-form generator;
- a decorative global knowledge graph.

## 2. Current mental model

The strongest product-language summary from the design discussion is:

- **Stream = temporal exploration**
- **Library = semantic exploration**
- **Reader = deep understanding**
- **Context / Evidence = verification and continuation**

These are not independent apps. They are four views/functions of the same research workstation.

## 3. Visual authority

Approved visual design is authored in Figma first.

Figma Design file:

https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/01-%E2%80%94-GetInformation-UI

Approved page:

- `07 — Approved Visual Spec`
- page node: `70:2`

Canonical implementation nodes:

- Stream: `70:7` — `Stream / Approved Desktop`
- Library: `70:123` — `Library / Approved Desktop`
- visual rules: `70:242`

Authoritative repository rule:

`docs/architecture/figma-visual-source-of-truth.md`

Work/Codex must not silently reinterpret approved layout, spacing, density, border treatment, typography hierarchy, pane widths, component composition, or motion.

If engineering requires a visible design change:

`Figma approval first → repository contract update if durable → code implementation`

Figma controls visual form; repository/data semantics control truth. No visual mock authorizes fabricated evidence, verification or relationship state.

## 4. Approved Stream direction

Stream is a continuous chronological surface, not a stack of independent cards.

Approved direction:

- 64px global rail;
- ~340px Stream column;
- subtle vertical time spine;
- avatar/entity node aligned to the spine;
- default events have no enclosing card border;
- selected event uses a quiet light background + small radius;
- date groups such as TODAY / YESTERDAY remain lightweight;
- unread state is a small blue dot on the **right metadata/timestamp side**, not beside the timeline node;
- Reader remains the visual center.

Important semantic distinction:

- left timeline node/avatar = chronological position + entity;
- right blue dot = user unread/read state;
- timeline spine = chronology only, never causality.

## 5. Approved Library direction

Library is a semantic-exploration surface with two projections over the same underlying objects:

- Graph = local semantic exploration;
- List = direct lookup/filtering.

Desktop structure:

- 64px global rail;
- ~340px local Graph/List pane;
- flexible selected-object profile/main pane;
- ~320px Target Context rail.

Graph language:

- Obsidian/wiki-like local point graph;
- point nodes + lightweight adjacent labels;
- selected node strongest;
- factual edge = solid;
- similarity edge = dashed;
- hypothesis edge = dotted/distinct;
- relationship labels appear on demand, not permanently everywhere;
- graph is navigation context, not the canonical database.

Target Context may include:

- selected relationship summary;
- Recent Activity using a compact vertical timeline;
- Sources & coverage.

## 6. Navigation decision

Primary workspaces:

- Stream
- Library

Secondary utility:

- Operations

Operations conceptually consolidates:

- Sources
- Activity

Reader-local Context/Evidence is not global navigation.

Saved remains a Stream filter/article action, not a primary destination.

Future AI Workspace / Notebooks / Opportunities must not appear as fake navigation until they have usable workflows.

## 7. Figma reference-pack cleanup

To avoid Figma Agent failures when reading visual references across pages, key Prototype references were copied onto the same approved page.

Current canonical same-page reference section:

- `REFERENCE PACK — LOCAL VISUAL SOURCES — DO NOT EDIT`
- node: `80:57`

It includes local copies/references for:

- Workbench All
- Evidence Inspector
- Target Profile
- Focus Selector
- Highlight Toolbar
- FocusChip components
- ProcessingBadge components
- EvidenceBadge components
- TimelineItem components

Earlier duplicate overlapping reference packs were removed. The remaining pack is reference-only and not an implementation frame.

## 8. Existing real WebUI baseline

The repository already contains a real React Workbench; do not restart from a mock shell.

Before the latest visual redesign, the real product already supported:

- English Stream UI;
- compact Stream controls;
- search;
- Focus;
- All / Unread / Saved;
- Reader;
- Context / Evidence;
- Target Profile;
- version-bound highlights/notes;
- local Library index/detail;
- People / Labs & Teams / Concepts / Works;
- source/directory coverage state;
- responsive states and browser tests.

Historically used baseline during this design round:

- main commit `899a947`

Important: later commits/docs supersede that visual state. Existing code is evidence of what is currently implemented; it is not permission to override an approved Figma visual.

## 9. Relationship truth semantics

Keep distinct:

1. factual relationships;
2. similarity relationships;
3. research hypotheses.

Factual relationship examples (employment, authorship, publication, proposed method) require:

- source;
- time range where relevant;
- review state.

Historical affiliation must not silently appear as current affiliation.

Similarity does not imply collaboration.

Hypotheses require supporting material + explicit open questions.

This matters especially for demo/prototype graph data: do not mark invented relationships between real people/labs/companies as factual for convenience.

## 10. Figma Make experiment

Current Make file:

https://www.figma.com/make/QJGxqb9vxU9NfSg6WIhGLC/High-fidelity-prototype-plan

Purpose:

Use Figma Make as an **interactive UX laboratory** between approved design and production implementation.

Workflow:

`Figma Design (visual authority) → Figma Make (interactive experiment) → review → back-port approved visual/behavior changes to Figma/contract → Work/Codex production implementation`

Make does not replace the GitHub production app and does not automatically become visual authority.

### Current Make status

The Make project is still in **Plan** stage.

The current Make source scaffold has not built the prototype yet; its `src/App.tsx` is effectively blank.

The generated plan is detailed and proposes:

- React/Vite/Tailwind structure;
- NavRail;
- StreamColumn / StreamTimeline / StreamEvent;
- Focus Selector;
- Reader / Context / Evidence;
- Annotation toolbar;
- Library Graph/List;
- Target Profile;
- Target Context;
- Operations Drawer;
- shared app state;
- pane resize/collapse;
- restrained motion;
- demo entities/events/edges.

### Important Build blockers / amendments

Do not approve Build until these are addressed:

#### A. Library design context

The plan explicitly says it failed to fetch the actual `Library / Approved Desktop` and would approximate Library from Stream/spec.

That is not acceptable for final visual fidelity.

Build rule:

> Load the actual Library Approved Desktop frame successfully before implementing Library. If it cannot be read, stop the Library portion rather than approximate the visual layout.

#### B. Demo relationship safety

The plan includes questionable factual demo edges between real entities.

Build rule:

> Do not present invented or unverified real-world relationships as factual. Use grounded relations, clearly synthetic demo entities, or label prototype-only links as similarity/hypothesis/demo.

#### C. Palette exploration

The current approved visual uses cool gray surfaces such as `#F9FAFB` / `#F3F4F6`, which felt too blue/cold in discussion.

Exploratory Make palette proposed:

- main: `#FFFFFF`
- subtle: `#FAFAF9`
- secondary panel: `#F7F7F5`
- selected: `#F2F2F0`
- default border: `#E5E5E2`
- soft divider: `#ECECEA`
- primary text: `#1F1F1D`
- secondary text: `#686865`
- muted text: `#90908C`

Blue remains reserved for unread/focus/active interaction.

Do not turn this into beige/cream.

This palette is **exploratory in Make only** until reviewed and back-ported into the approved Figma visual spec.

## 11. Current Make plan quality assessment

Strong parts:

- excellent component decomposition;
- explicit state model;
- Stream event selection preserves shell;
- Context ↔ Evidence behavior;
- local graph semantics;
- resize/collapse plan;
- motion restrained;
- Figma layer → implementation mapping;
- explicit visual-fidelity safeguards.

The plan is suitable for Build **after** the three amendments above.

## 12. Figma Agent / Make role split

Figma Design Agent:

- best for native Figma visual polish;
- currently subject to a separate beta monthly limit.

Figma Make:

- suitable for code-backed interactive prototypes;
- useful for testing timeline rhythm, graph interactions, pane resizing, selection, annotations and motion;
- consumes the user's general Figma AI credits rather than extending the Design Agent beta limit.

Use Design for visual authority, Make for interaction exploration, GitHub/Work for production.

## 13. Color-design principle

Desired visual feeling:

- calm research workstation;
- editorial;
- modern neutral;
- mostly white;
- subtle neutral secondary surfaces;
- low visual noise;
- not blue-gray developer-tool heavy;
- not beige note-taking-app heavy.

The user explicitly liked pure white content areas and disliked the cooler off-white/blue-gray secondary surfaces.

## 14. Context continuity rules

The product should feel spatially stable:

- Stream stays while Reader changes;
- graph stays while selected object changes;
- Reader stays while Context transforms into Evidence;
- Target Profile return should restore origin/position;
- filter/profile navigation should preserve useful context.

Desired feeling:

> I am looking deeper into the same research workspace.

Not:

> I navigated to an unrelated page.

## 15. Current unresolved questions

- Does the neutral/warm-gray Make palette feel better in a runnable prototype?
- After palette review, should the palette be back-ported into `07 — Approved Visual Spec`?
- Can Make successfully load the actual Library approved frame before Build?
- What graph interaction density feels best once it is runnable?
- Should Stream itself remain resizable in production, or only Library/Context panes?
- What minimum useful Operations drawer should ship?
- After Make UX validation, which behaviors belong in the real WebUI first?

## 16. Recommended immediate next steps

1. In Make, amend the Plan:
   - actual Library frame required;
   - safe demo relationships;
   - neutral/warm-gray exploratory palette.
2. Review amended Plan.
3. Approve Make Build.
4. Interactively test:
   - Stream timeline;
   - event selection;
   - Focus;
   - Context/Evidence;
   - annotations;
   - Library Graph/List;
   - edge inspection;
   - recent activity;
   - pane resize/collapse.
5. Record successful UX changes.
6. Back-port approved visual changes into Figma Design.
7. Update repository authority docs.
8. Only then ask Work/Codex to implement the approved version in the production WebUI.

## 17. Source / authority index

### Figma

- Approved Design file:
  https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/01-%E2%80%94-GetInformation-UI
- Make prototype/plan:
  https://www.figma.com/make/QJGxqb9vxU9NfSg6WIhGLC/High-fidelity-prototype-plan

### Repository authority

- `docs/architecture/figma-visual-source-of-truth.md`
- `docs/architecture/figma-workbench-alignment.md`
- `docs/architecture/ui-backend-contract-v0.2.md`
- `AGENTS.md`

### Historical design discussion link already recorded in the repo

- https://chatgpt.com/share/6ab90668-3128-83ee-8205-d017adc4097a

## 18. New-chat startup prompt

Use this in a future chat:

> We are continuing the GetInformation project. First read `docs/context/getinformation-chat-handoff.md`, then `docs/architecture/figma-visual-source-of-truth.md`, `docs/architecture/figma-workbench-alignment.md`, and sections 19–24 of `docs/architecture/ui-backend-contract-v0.2.md`. Treat the approved Figma nodes as visual authority, real repository/data semantics as truth authority, and inspect the current Figma Make state before suggesting the next design/implementation step. Do not restart the product from scratch.

## 19. Archive fidelity note

This file preserves the actionable project context and rationale at high fidelity, but it is **not a verbatim export of every turn in the long ChatGPT conversation**.

For a lossless archive of every user question, complete assistant answer, link and supported attachment, import a ChatGPT shared-conversation snapshot or official account data export and store a sanitized transcript separately. See `docs/context/README.md`.

