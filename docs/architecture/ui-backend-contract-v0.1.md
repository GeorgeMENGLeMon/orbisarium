# GetInformation UI ↔ Backend Contract V0.1

Status: design contract, not a frozen database schema.

Updated: 2026-09-25.

## Purpose

This document connects the current Figma workbench design to the existing GetInformation data model.

It defines:

- what a visible UI state means;
- which logical data the UI needs;
- which interactions must be stable before frontend implementation;
- how current backend tables can project into those UI states;
- which ideas are exploratory rather than committed.

It intentionally does **not** require one database column per UI field. Existing tables, joins, views, projections, or API response models may satisfy the contract.

## Current workbench baseline

The current desktop direction uses:

- a compact icon navigation rail;
- a chronological research timeline;
- a reader-heavy main workspace;
- a secondary context surface for provenance, evidence, and continuation actions.

The timeline is chronological, not a relationship graph. Relationship graphs belong to target/topic exploration surfaces.

## 1. Timeline item

### Meaning

A timeline item represents one research-relevant event, not a chat message.

### Required logical data

- `event_id`
- `title`
- `published_at`
- `observed_at`
- primary target/entity identity
- optional additional target/entity identities
- source role / source type
- processing state
- evidence / verification state
- unread / seen state

### Current storage candidates

- `normalized_events`
- `event_entities`
- `entities`
- `source_documents`
- `signal_events`
- `analysis_artifacts`

### Interaction contract

- click event body → select/open event in Reader;
- click entity avatar/name → open Target Profile;
- Shift-click entity → prototype candidate for add/remove entity from Focus Lens;
- unread indicator is separate from processing/evidence status.

## 2. Entity / Target

### Meaning

A monitored or discovered person, lab, company, institution, project, venue, or other research-relevant object.

### Existing storage candidates

- `entities`
- `entity_aliases`
- `entity_channels`
- `entity_edges`
- `entity_profiles_v2`
- `entity_profile_channels_v2`
- `entity_profile_claims_v2`

### Relationship rule

Do not reduce relationships to one current scalar field such as `person.company`.

Relationships may have:

- `relation_type`
- evidence
- confidence / verification status
- `valid_from`
- `valid_to`

The UI may project the same relationship data as:

- compact context;
- profile lists/tables;
- an exploratory graph.

## 3. Focus Lens

### Meaning

A lightweight way to narrow the timeline without leaving the workbench.

### V0.1 scope

Entity filtering only.

Default:

`[ All ] [ + Focus ]`

Focused example:

`[ OpenAI × ] [ Anthropic × ] [ + ]`

Overflow example:

`[ OpenAI × ] [ Anthropic × ] [ +8 ] [ + ]`

The focus area must keep a stable height and must not push the timeline down when many entities are selected.

### Future facets

Possible later facets:

- entities;
- topics;
- source roles;
- source platforms;
- content types;
- time windows.

Do not store all of these as one untyped `tags[]` collection merely because the UI may render them as chips.

### Future saved lenses

A saved lens may package a reusable set of entities/facets, e.g. a “Frontier Labs” or “AI Safety” pack.

This is a future product opportunity, not V0.1 implementation scope.

## 4. Freshness and discovery

Two different concepts must not share one `NEW` semantic.

### Event unread/freshness

A small dot may indicate that an event is newly visible to the user and not yet read.

Possible logical inputs:

- `observed_at`
- `first_visible_at`
- `read_at`

This is a user/read-state concept, not an AI classification tag.

### Newly discovered entity

A newly discovered organization/person/lab belongs to a target discovery lifecycle, for example:

- candidate;
- verified candidate;
- followed;
- dismissed.

Existing storage candidates include:

- `candidate_items`
- `source_discovery_candidates_v2`
- `entities.status`

AI may discover and research candidates, but discovery must not automatically convert an unverified object into a trusted monitored target.

## 5. Status semantics

Do not collapse unrelated states into one ambiguous badge.

### Processing state

Examples:

- Raw
- Analyzing
- Complete
- Failed

### Evidence / verification state

Examples:

- Grounded
- Needs verification
- Independent verification incomplete
- Evidence missing

### Source / identity state

Examples:

- official / first-party
- independently corroborated
- source identity verified
- source unavailable / access-limited

A statement can be grounded in an official source while independent corroboration remains incomplete.

## 6. Reader

### Primary responsibility

The Reader should answer the research question directly before exposing operational metadata.

Primary content can include:

- Summary
- Why it matters
- Mechanism / What happened
- Connections
- Limitations
- Open questions

### Reading ergonomics

The main reading measure should remain narrower than the full workspace width.

Long-form explanation is primary; evidence and provenance are available on demand.

## 7. Context rail

### Meaning

A secondary, progressively disclosed surface for information that is useful for verification or continuation but not always needed during first-pass reading.

Candidate content:

- Target
- Source
- Evidence count / verification summary
- Related events
- Connections
- Save / bookmark
- Open original source

The context rail should not compete visually with the main explanation.

## 8. Evidence interaction

Evidence is not a dramatic binary “truth” badge.

Useful layers include:

- primary source authenticity;
- claim grounding in captured text;
- independent corroboration;
- external reproduction;
- known disagreement / contradiction;
- unresolved gaps.

Existing storage candidates:

- `source_documents`
- `document_blocks`
- `document_chunks`
- `evidence_spans`
- `topic_evidence`
- `dossier_evidence`
- `dossier_claims`

Evidence can initially open as a side peek / drawer rather than occupy the main Reader by default.

## 9. Reader annotation and highlighting

### Candidate feature

Allow the user to:

- highlight text;
- save a passage;
- attach a short note;
- return to highlights later.

This is inspired by research-reader workflows such as Readwise Reader, but the product semantics should remain GetInformation-specific.

### Not yet frozen

The exact storage model and UX are not part of V0.1 implementation yet.

## 10. Reader focus mode

### Exploratory idea

A reading-focus mode may reduce visual emphasis outside the active Reader or active passage, similar to a spotlight/focus treatment rather than a full modal.

Possible effects:

- dim peripheral chrome;
- keep the active reading column at full contrast;
- optionally emphasize the active paragraph/section.

### Decision status

Exploratory only. Test in prototype before adding to implementation scope.

Risks to evaluate:

- visual fatigue;
- reduced orientation/context;
- accessibility and contrast;
- interaction conflict with selection/highlighting.

## 11. Initial interaction flow to prototype

Prototype these states before expanding the product surface:

1. All timeline
2. Focused timeline
3. Event selected
4. Evidence opened
5. Target Profile opened

Key interactions:

- `+ Focus` → entity selector
- chip remove → update Focus Lens
- `+N` → focused-entity popover
- event click → Reader
- entity click → Target Profile
- Shift-click entity → add/remove Focus Lens candidate
- Evidence → side peek/drawer
- Save → persisted read/bookmark state candidate

## 12. API / projection direction

Frontend should consume a stable projection rather than reconstructing domain semantics from raw tables.

Possible projection shapes:

- `TimelineItemView`
- `ReaderEventView`
- `TargetProfileView`
- `ContextRailView`
- `EvidenceSummaryView`
- `FocusLensView`

Exact transport format and endpoint naming remain implementation decisions.

## 13. What is frozen vs open

### Frozen for the next iteration

- compact left navigation rail;
- stacked chronological timeline;
- reader-heavy workspace;
- entity click → Target Profile;
- event click → Reader;
- Focus Lens is explicit, multi-select, and height-stable;
- processing and evidence states are separate;
- context/provenance is secondary to explanation.

### Open / prototype-first

- exact evidence drawer design;
- Shift-click discoverability;
- saved lens packs;
- text highlighting / notes;
- reading focus mode;
- final typography, color, iconography, and motion.

## Related repository material

- `docs/architecture/adaptive-intelligence-graph-v2.md`
- `docs/architecture/webui-design-lab.md`
- `docs/architecture/webui-review-synthesis.md`
- `docs/architecture/data-storage-dbms.md`
- `src/getinfo/storage/schema.sql`
