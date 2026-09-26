# GetInformation UI ↔ Backend Contract V0.2

Status: active design/implementation contract.

Updated: 2026-09-26.

Supersedes `ui-backend-contract-v0.1.md` for the current Figma prototype direction while preserving V0.1 as historical design context.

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

## Related

- `docs/architecture/ui-backend-contract-v0.1.md`
- `docs/decisions/0002-freeze-workbench-layout-for-interaction-validation.md`
- `docs/architecture/webui-review-synthesis.md`
- `docs/superpowers/plans/2026-07-10-dossier-first-private-research-os-implementation.md`
- `src/getinfo/storage/schema.sql`
