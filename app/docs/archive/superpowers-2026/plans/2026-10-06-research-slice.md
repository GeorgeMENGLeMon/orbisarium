# Research Read Slice Implementation Plan

**Goal:** Run one deterministic, persisted backend chain against the approved V0.1 contracts, without frontend work or live collection.

**Architecture:** Reuse SQLite, SourceDocumentRepository and SQLiteDossierRepository. An explicitly scoped Dossier event journal holds immutable assertion/monitoring/read-adapter records. It is an experimental persistence adapter, not a new universal fact database or an ownership relation between facts and research threads. Real metadata and fictional state-machine inputs use separate journals and database files.

**Spec:** [Frozen read contract](../../contracts/ui-read-model-v0.1.md), [domain semantics](../../architecture/research-intelligence-model-v0.1.md), and the user's approved minimal-slice requirements.

**Constraints:** No network/model calls, timers, graph database, runtime database mutation, frontend/Figma changes, or automatic fact promotion. No new migration is needed for the journal prototype.

## Tasks

- [x] Tests first: pin temporal eligibility, immutable correction/retraction, transition gates, dataset separation, explained search, weak-edge exclusion, question revisions/reframes, persistence and idempotency.
- [x] Add `getinfo.research_slice` journal, generic assertion adapter, guarded local monitoring commands and query projections. Reuse existing source versions, canonical identity IDs, Dossier questions/claims/evidence/threads; keep revisions in events.
- [x] Add a deterministic runner using the approved grounded/synthetic bundles as independent input. Exercise a changed fictional page and explicit reviewer decision, then export all eight read models and literal TypeScript checks.
- [x] Run focused/backend regressions, original fixture checks, strict types and documentation links. Record exact changes, representative JSON and prototype limitations. Stop before UI implementation.

Final verification: 153 backend tests passed (36 slice tests included), two optional PostgreSQL tests skipped; 39 + 13 fixture tests passed; strict DTO literal type checks, Python compilation and 30 internal file links passed. Independent review findings were reproduced, fixed and rechecked. See the [delivery guide](../../context/research-read-slice-v0.1/README.md) for storage boundaries and representative JSON.

## Review Focus

- Unknown end dates must not imply current affiliation; partial dates retain uncertainty.
- Retracted/superseded records must remain queryable and must not re-enter current snapshots.
- Replay/retry and rejected commands must not leave half-written domain state.
- Evidence must belong to the reviewed source version; private or fictional provenance must not enter the grounded journal.
- Bounded neighborhoods/search must explain inclusion, sparse results, omitted weak edges and truncation.

Execution: native implementation in this chat under the user's explicit approval. No commit/push is requested for this slice.
