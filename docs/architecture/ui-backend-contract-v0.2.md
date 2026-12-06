# GetInformation UI ↔ Backend Contract V0.2

Status: active design/implementation contract.

Updated: 2026-09-29.

Supersedes `ui-backend-contract-v0.1.md` for the current Figma prototype direction while preserving V0.1 as historical design context.

2026-10-05 review companion: [UI Read Model V0.1](../contracts/ui-read-model-v0.1.md)
and [Research Intelligence Model V0.1](research-intelligence-model-v0.1.md)
refine domain/query semantics without changing this implemented behavior
contract or Approved Figma visuals. The read-model artifact freeze includes the
2026-10-06 final amendments, not new runtime endpoints, persistence tables, or
authorization to begin migration.

## 1. Product shell

The current desktop workbench keeps four functional regions:

1. compact global navigation rail;
2. chronological research timeline;
3. reader-heavy main workspace;
4. secondary Context / Evidence rail.

The shell should remain stable while the user changes the active Event. Selecting an Event is a workspace-selection change, not a page navigation metaphor.

The timeline is chronological. Relationship graphs remain secondary investigative views.

## 2. Initial Reader state

Two startup behaviors remain valid prototype hypotheses:

### A. Guided start

The system selects the highest-priority visible Event and renders it immediately.

### B. Neutral start

No Event is selected. The Reader shows a quiet empty state and asks the user to choose an Event.

The implementation must not bake either behavior irreversibly into the domain model. The first vertical slice may default to guided start for dogfooding while retaining a neutral empty-state component.

## 3. Timeline interaction grammar

### Primary interactions

- single click Event body → preview / activate Event in the current Reader;
- click Entity avatar/name → open Target Profile;
- Shift + click Entity → add/remove Entity from the current Focus Lens candidate set;
- click Evidence entry → transform the right rail into Evidence Inspector.

### Reader working-set hypothesis

This is a V0.2 prototype direction, not yet implementation-frozen:

- single click Event → preview in the current Reader;
- double click Event → pin the current document as a persistent Reader tab;
- Command + click Event → open as an additional pinned Reader tab without replacing the current working document.

Explicit UI controls must remain available; shortcuts are accelerators, never hidden requirements.

## 4. Focus Lens

Focus Lens remains a lightweight workbench filter.

Default:

`[ All ] [ + Focus ]`

Focused:

`[ OpenAI × ] [ Anthropic × ] [ +3 ] [ + ]`

The Focus Lens area must keep a stable height.

The Focus Selector is a transient anchored popover rather than a modal dialog.

Prototype target:

- width approximately 310–330 px;
- height approximately 440–470 px;
- no strong page-darkening scrim;
- highly opaque or subtly translucent surface;
- restrained shadow/border;
- click-outside and Escape dismissal.

Saved Lens / Lens Pack remains future scope.

## 5. Reader document model

The Reader should look like a calm long-form research surface while internally supporting structured semantic blocks.

Candidate block kinds:

- Title
- Metadata
- ExecutiveSummary
- Heading
- Paragraph
- Quote
- Image
- OriginalFigure
- AIExplainerFigure
- Claim
- EvidenceReference
- RelatedEvent
- SourceReference
- Highlight
- Note

Markdown is a compatible input/export representation, not the complete internal semantic model.

## 6. Reader content hierarchy

Primary reading flow may contain:

- Summary
- Why it matters
- Mechanism / What happened
- Limitations
- Connections
- Open questions

The main narrative remains visually dominant.

Provenance and verification should be available on demand rather than permanently competing with first-pass reading.

## 7. Context Rail

Normal Context mode may expose:

- Target
- Source
- Evidence summary
- Related events
- Connections
- Highlights count
- Save / Bookmark
- Open original source

The rail exists to verify, continue, navigate, and inspect.

It should not duplicate the article body.

## 8. Evidence Inspector

Evidence is not a binary truth badge.

Normal state:

`Right rail = Context Rail`

After evidence interaction:

`Right rail = Evidence Inspector`

The main Reader remains in place.

The inspector may expose:

- active Claim;
- primary evidence;
- supporting passage;
- source identity and role;
- publication date;
- grounding status;
- independent corroboration;
- contradiction / disagreement;
- unresolved gap.

The current prototype motion target is approximately 180 ms Smart Animate / ease-out.

## 9. Unified annotation model

Highlight and Note belong to a user annotation system.

They are distinct from evidence/provenance.

### User Highlight

A user-attention object attached to an arbitrary text range.

A highlight may cover:

- one word;
- part of a sentence;
- one sentence;
- multiple sentences.

Highlighting is not restricted to paragraph/block boundaries.

V0.1 visual default: one soft pale-yellow highlight color.

### Note

A personal annotation attached to:

- a selected text range;
- an existing highlight;
- or, later, the document itself.

A note should not permanently interrupt the reading flow. It may appear through a compact side/floating editor or on highlight activation.

### Selection toolbar

After a valid text selection, show a transient toolbar.

Candidate controls:

- H — Highlight
- N — Note
- Copy

Keyboard shortcuts are active only while a text selection context exists.

Prototype target:

- width approximately 230–270 px;
- height approximately 38–44 px;
- prefer placement above the selected range;
- fallback below when viewport space is insufficient;
- 8–10 px anchor offset;
- subtle translucent/glass-like treatment is allowed if readability remains high;
- not draggable.

The toolbar is transient UI, not a persistent workspace panel.

## 10. Annotation anchors

The logical annotation object should be source-type independent, with source-specific anchors.

### Semantic Block / HTML Reader

Candidate anchor payload:

- `document_id`
- `block_id`
- `start_offset`
- `end_offset`
- `quote_text`

### PDF Reader — future

For text-layer PDFs, OCR is not inherently required.

Candidate anchor payload:

- `document_id`
- `page_number`
- `bounding_rects[]`
- `quote_text`
- optional normalized text anchor

For image-only/scanned PDFs, OCR is a fallback extraction step and must preserve text-to-page-coordinate mapping.

PDF annotation implementation is future scope; the annotation concept should remain reusable across HTML/Markdown and PDF readers.

## 11. Annotation vs Evidence

Do not merge user annotations with `EvidenceSpan` merely because both may reference a text range.

They answer different questions:

- User Highlight / Note = what the user found useful, interesting, confusing, or memorable.
- EvidenceSpan = what supports, contradicts, or qualifies a research Claim.

The same passage may participate in both systems through separate references.

## 12. Status semantics

Keep state dimensions separate.

### Processing state

- Raw
- Analyzing
- Complete
- Failed

### Evidence state

- Grounded
- Needs verification
- Independent verification incomplete
- Evidence missing

### Freshness / read state

A small email-style blue dot means newly visible / not yet read by this user.

It is not:

- a new-topic classifier;
- a newly discovered Entity;
- an AI-generated novelty tag.

## 13. Target Profile

Target may represent:

- Person / Researcher
- Lab
- Company
- University / Institution
- Conference
- Journal / Publication
- Project / Repository

Clicking an Entity opens Target Profile.

The exact navigation surface remains prototype-driven; do not hard-code “overlay” into the domain contract.

Candidate profile content:

- identity;
- why tracked;
- affiliations;
- research areas;
- recent activity;
- papers;
- projects/repositories;
- collaborators;
- relationships;
- official channels.

## 14. Prototype motion defaults

Current interaction defaults:

- Event selection → Instant;
- Apply Focus → Dissolve around 100 ms;
- Evidence Inspector → Smart Animate around 180 ms, ease-out;
- transient popovers → anchored overlay with manual positioning in Figma, dynamic anchoring in production.

Motion should communicate state continuity, not decorative page transitions.

## 15. Reader Working Set — V0.2 hypothesis

A future Reader Working Set may distinguish:

- one replaceable Preview;
- persistent pinned tabs;
- explicit Compare mode;
- later optional Split View.

Recommended exploration order:

1. Preview + Pin + Tabs;
2. Compare;
3. Split View.

Do not implement Compare/Split before single-reader and tab behavior is validated.

## 16. API / projection direction

Frontend should consume stable projections rather than infer semantics from storage tables.

Candidate projections:

- `TimelineItemView`
- `ReaderEventView`
- `TargetProfileView`
- `ContextRailView`
- `EvidenceInspectorView`
- `FocusLensView`
- `ReaderAnnotationView`

Exact endpoint naming remains an implementation decision.

## 17. Frozen for first implementation slice

- compact navigation rail;
- chronological timeline;
- reader-heavy workspace;
- Context Rail secondary to Reader;
- Event selection updates Reader without replacing the shell;
- explicit multi-select Focus Lens;
- processing/evidence/read states are separate;
- Evidence Inspector replaces the right rail, not the main Reader;
- Entity click opens Target Profile;
- user annotation and evidence are separate concepts.

## 18. Prototype-first / still open

- guided vs neutral initial Reader state;
- exact pin/tab visual treatment;
- double-click and Command-click working-set behavior;
- Note editor surface;
- PDF annotation UI;
- Reader Focus Mode;
- final color, typography, icons, motion, and branding.

## 19. Stream / Library dogfood increment

Approved after the reading loop: navigation has two primary destinations, **Stream**
and **Library**, with **Sources** and **Activity** lower in the rail. Saved is a
Stream reading filter and an article action, not a second navigation destination.
All UI copy, dates and accessibility names are English. Documents, user notes and
directory descriptions keep their original languages.

Stream uses one 32px heading/search row, one 32px Focus row and reading filters.
Search replaces the heading within its existing row; a nonempty query remains
visible. Focus remains an explicit multi-select operation, not an auto-applied
change while editing the selector. A default control region <=144px is tested.
This is an approved usability revision, not a claim that new Figma frames exist.

Library provides All, People, Labs & Teams, Concepts and Works. Seminar,
community, institute, project and organization types remain distinct. All supports
type filtering; target and work views support directory-direction filtering.
Each workspace keeps its filters and list position during navigation. Library
detail history restores its own position; reading a local work has a return to
Library action. Narrow screens switch between list and detail.

### Local directory contract

- An explicit `scripts/workbench.py import-library` command imports the 18-person
  registry, 22 P0 Lab seeds and 100 Source Atlas records. It backs up SQLite first,
  saves a per-run receipt, and never mutates active collection configuration.
- `entities` remains the identity system. `wb_directory_records` stores the
  directory-record-to-entity mapping and original review metadata; it is not a
  second person/lab table. Existing Workbench IDs for OpenAI, Anthropic and
  DeepMind are explicitly reused. Names or shared institution URLs alone never
  merge identities. Stable-ID conflicts require review.
- The legacy `person_dair_ai` ID is retained with organization classification.
  FAI Seminar is a seminar, not a laboratory. The source registry is not rewritten.
- Existing directory topic labels form a read-only concept projection with
  `basis=directory_topic`. Only whitespace and case are normalized. Semantic
  synonyms and different levels of granularity remain separate.
- Recommended readings are URL-deduplicated works with
  `relation=recommended_reading`. Their topics come from the recommending
  profiles, not an independent content classifier. Neither recommendation nor a
  topic tag establishes authorship, employment or collaboration.
- Review status/date, candidate status, missing channels and capture health are
  separate. Manual source review is not proof of automated collection. New
  directory channels are always capture-unverified; collection dates are only
  shown where there is a stored local receipt.
- `GET /api/v1/workbench/library`, `/library/concepts`, `/library/works` are
  read-only, paginated projections. The existing `/targets/{entity_id}` adds
  directory metadata, concepts and recommended works. No GET starts an import.

## 20. Discovery and relationships (future, not implemented)

Keep four domain categories distinct: concrete people/institutions; works such as
papers and code; concepts such as questions and methods; dated events. Source
documents and versions support the relationships between them.

The intended discovery path is: source mention -> identity disambiguation ->
entity/concept candidate -> source-backed relationship -> review and refresh.

1. Factual relationships (employment, authorship, publication, proposed method)
   require source, time range and review state. Historical employment is not
   silently displayed as current affiliation.
2. Similarity links explain their basis, such as shared directory topics or
   readings. They are not factual collaboration edges.
3. Research hypotheses (possible collaboration, technology transfer, shifting
   demand) carry supporting material and explicit open questions.

Start graphs around a selected person, team or question. Every edge must open
its evidence or explain why it is only a similarity/hypothesis. No decorative
global graph or automatic ontology merge is part of the current increment.

## 21. AI Workspace and personal research (future, not implemented)

An independent AI Workspace should support durable conversations, selected
articles/targets/concepts as context, cross-document comparisons, citation
backlinks, and saving discussion as notes or research questions. Short questions
may start in the reader rail; sustained discussion belongs in the full workspace.
Context must retain document/version IDs and source-bound references.

Provider integration and the conversation UI are separate decisions. Verify
available models, reasoning support, privacy boundaries and costs before enabling
either. [OpenAI ChatKit](https://developers.openai.com/api/docs/guides/chatkit) is
an option to evaluate, not a chosen dependency or a promise to embed ChatGPT.
No model calls, API keys or chat controls are added by the Library increment.

Two further destinations remain reserved product directions, not navigation:
**Notebooks / Projects** for personal questions and judgments, and
**Opportunities** for admissions, jobs and competitions. Add their navigation
only when each has a usable workflow.


## 22. Figma visual authority and implementation fidelity

Approved Figma design is the visual source of truth for WebUI implementation.

Current approved page:

- Figma page: `07 — Approved Visual Spec`
- page node: `70:2`
- Stream desktop node: `70:7`
- Library desktop node: `70:123`
- visual rules node: `70:242`

Work/Codex must not silently reinterpret approved visual layout, spacing, density, borders, radii, typography hierarchy, pane widths, component composition, or motion intent.

If a production constraint requires a visible deviation, the design must be changed/approved in Figma first. The implementation then follows the revised node.

Figma controls visual form; real data and this contract control truth semantics. No visual mock authorizes fabricated verification, evidence, relationship, or collection state.

The detailed implementation protocol lives in `docs/architecture/figma-visual-source-of-truth.md`.

## 23. Approved Stream visual language

Stream is a temporal exploration surface.

Approved desktop visual rules:

- global rail remains 64px;
- Stream column remains 340px;
- events participate in one continuous chronological timeline;
- a light vertical spine connects avatar/event nodes;
- the spine means chronology only, not causality;
- ordinary Event rows have no enclosing card border;
- hover uses a subtle background;
- selected Event uses subtle selected background with a small radius rather than a strong outline;
- unread remains a small blue indicator;
- date groups may segment the timeline;
- Reader remains the dominant workspace.

The existing bordered Event-card implementation is now an implementation state to migrate from, not the approved next visual target.

## 24. Approved Library semantic-exploration visual language

Library is a semantic exploration surface.

Approved desktop layout:

- 64px global rail;
- 340px local Graph/List pane;
- flexible selected-object main pane;
- 320px Target Context rail.

Graph and List are alternate projections over the same Library objects.

Graph rules:

- local graph centered on a selected person, lab/team, concept, or work;
- graph uses point nodes and lightweight labels, not flowchart cards;
- selected node is visually emphasized;
- factual edges, similarity edges, and hypothesis edges remain distinct;
- relationship labels should appear on demand rather than clutter every edge;
- selecting an edge opens/exposes `Why connected?` context in the right rail;
- graph is navigation context, not the canonical data store.

Target Context rail may contain:

- selected relationship summary and evidence requirements;
- Recent Activity rendered as a compact vertical event timeline;
- source-channel and coverage state.

Primary navigation remains Stream and Library. Sources + Activity are consolidated under one Operations utility entry. Context/Evidence remains Reader-local.


## Related

- `docs/architecture/ui-backend-contract-v0.1.md`
- `docs/decisions/0002-freeze-workbench-layout-for-interaction-validation.md`
- `docs/architecture/webui-review-synthesis.md`
- `docs/superpowers/plans/2026-07-10-dossier-first-private-research-os-implementation.md`
- `src/getinfo/storage/schema.sql`
