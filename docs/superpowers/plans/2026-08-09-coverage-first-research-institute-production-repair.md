# Coverage-First Research Institute Production Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Repair the production evidence funnel so GetInformation can continuously collect a broad, versioned world corpus on the VPS, promote a trustworthy 15-20 item daily headline edition, deeply research only the strongest 3-5 topics, and keep every other useful source in a queryable historical institute archive.

**Architecture:** Separate the system into three explicit planes. The capture plane discovers individual entries, validates real content, and writes canonical versioned originals. The intelligence plane deduplicates events, ranks only the intended candidate lane, builds topic/person/paper context, and applies stronger gates as an item moves from archive to headline to deep dossier. The presentation plane renders a compact daily edition plus expandable research dossiers without inventing evidence. Production releases are staged and reversible; normal timers remain paused until a bounded canary and fresh restore proof pass.

**Tech Stack:** Python 3.11+, SQLite/PostgreSQL, RSS/Atom/Sitemap/JSON-LD, content-addressed source objects, pytest, systemd, Markdown/HTML, Playwright visual QA.

## Global Constraints

- Preserve all user changes in the dirty worktree; do not reset or mass-reformat unrelated files.
- Do not restart broad collectors, resume normal timers, delete artifacts, or weaken epistemic gates during repair.
- A successful HTTP invocation is not a successful capture. Success requires a valid status, a canonical entry URL, non-error content, sufficient body yield, and a persisted version receipt.
- Never bind one document's bytes to another event or source-record identity. Supporting evidence remains its own source and is linked by an explicit relation.
- Do not fill a 15-20 item headline quota with low-quality records. Emit an honest shortfall when fewer items satisfy the headline gate.
- Keep private X/Zhihu browser state on the Mac. The VPS accepts only scoped capsules or public source records.
- Use model reasoning for judgment, contextual excavation, synthesis, critique, and research invention. Use deterministic code for identity, storage, scheduling, routing, and hard quality gates.
- Every repair must have a focused failing test before implementation and a passing regression test afterward.

---

### Task 1: Establish a Reversible VPS Release Boundary

**Files:**
- Inspect: `scripts/backup_runtime.py`
- Inspect: `scripts/export_runtime_bundle.py`
- Inspect: `scripts/verify_recovery_bundle.py`
- Inspect: `scripts/restore_acceptance.py`
- Create: `docs/operations/production-repair-ledger-2026-08-09.md`

**Interfaces:**
- Consumes: current VPS database, source object store, report index, service/timer state, and deployed source hashes.
- Produces: a timestamped backup, verified restore sandbox, release manifest, and an append-only repair ledger.

- [ ] Record current timers, services, disk use, schema versions, database counts, and deployed file hashes.
- [ ] Create a fresh PostgreSQL/runtime/source-object backup without deleting existing artifacts.
- [ ] Restore into an isolated database/data root and prove core tables, report pointers, and source objects are readable.
- [ ] Stage future releases under a versioned directory instead of relying on the broken Mac worktree `.git` pointer on the VPS.

### Task 2: Make Source Configuration and Capture Receipts Truthful

**Files:**
- Modify: `src/getinfo/intelligence/source_universe.py`
- Modify: `src/getinfo/collectors/official_sources.py`
- Modify: `src/getinfo/collectors/source_coverage.py`
- Create: `src/getinfo/collectors/entry_discovery.py`
- Modify: `tests/test_source_universe_activation.py`
- Modify: `tests/test_secondary_collectors.py`
- Create: `tests/test_source_entry_discovery.py`

**Interfaces:**
- `merge_source_payload(existing, seed) -> dict`: preserve richer registry adapter fields while refreshing the `source_universe` namespace.
- `discover_entries(source, fetched_page) -> list[DiscoveredEntry]`: use configured API adapters, RSS/Atom, sitemap, and JSON-LD article metadata before conservative page fallback.
- `validate_capture(item) -> CaptureValidation`: distinguish `success`, `empty_yield`, `http_error`, `blocked`, and `parse_error`.

- [ ] Write failing tests proving seed activation cannot erase `query`, `branch`, `roles`, `watch_repos`, or `max_results`.
- [ ] Write failing fixtures for RSS, Atom, sitemap, JSON-LD Article, HTTP errors, anti-bot pages, and empty bodies.
- [ ] Propagate HTTP status and error state from page collection.
- [ ] Persist a success receipt only after at least one valid entry version is stored; otherwise write a truthful failure/empty-yield receipt.
- [ ] Connect valid captures to the existing `SourceDocumentRepository` and content-addressed object store.

### Task 3: Repair Evidence Identity and Historical Deduplication

**Files:**
- Modify: `src/getinfo/intelligence/document_grounding.py`
- Modify: `src/getinfo/intelligence/daily_heavy.py`
- Modify: `src/getinfo/intelligence/exploration_loop.py`
- Create: `scripts/audit_evidence_identity.py`
- Create: `scripts/repair_legacy_evidence_links.py`
- Modify: `tests/test_document_grounding_acceptance.py`
- Modify: `tests/test_deep_intelligence_pipeline.py`

**Interfaces:**
- Canonical source identity is derived from normalized source URL plus source record/event identity, never a per-run artifact path.
- Supporting research results link to a target through typed relations; they retain their own event/document identity.
- Legacy aliases are quarantined or rebound through an auditable migration receipt, never silently deleted.

- [ ] Write a failing regression test showing an unrelated exploration artifact cannot become a target record's document.
- [ ] Write a failing regression test showing repeated runs reuse the canonical document and create a new version only when content changes.
- [ ] Remove `markdown_artifact_record_repair_alias` as a promotion signal and replace it with relation-aware supporting-document lookup.
- [ ] Audit the VPS for contaminated aliases and duplicated canonical URLs; generate a dry-run repair manifest.
- [ ] Apply only evidence-backed repairs after the restore proof from Task 1.

### Task 4: Split Candidate Lanes and Prevent Historical Starvation

**Files:**
- Modify: `src/getinfo/ranking/candidate_queue.py`
- Modify: `src/getinfo/ranking/ranker.py`
- Modify: `src/getinfo/pipeline/contract_runner.py`
- Modify: `contracts/rapid-scan.yaml`
- Modify: `contracts/daily-heavy-intelligence.yaml`
- Modify: `contracts/source-discovery.yaml`
- Modify: `tests/test_signal_intelligence.py`
- Modify: `tests/test_contract_runner.py`

**Interfaces:**
- `build_candidate_queue(..., candidate_types=(...))` and `score_candidates(..., candidate_types=(...))` isolate event, source, person, and graph lanes.
- Unchanged evidence does not increment `evidence_count` or refresh `last_seen_at`.
- Ranking does not mutate observation time; new/unscored event evidence is processed before historical records.

- [ ] Write failing tests for lane filtering, idempotent upsert timestamps, and ranker observation-time immutability.
- [ ] Route rapid and daily contracts through the event lane only; route source discovery through source/person/graph lanes.
- [ ] Add bounded backlog metrics so a large graph can never starve fresh event candidates.

### Task 5: Build the Institute Archive and Three-Tier Daily Edition

**Files:**
- Create: `src/getinfo/reporting/edition_selection.py`
- Modify: `src/getinfo/reporting/family.py`
- Modify: `src/getinfo/reporting/reader_structure.py`
- Modify: `src/getinfo/reporting/reader.py`
- Modify: `config/output-products.yaml`
- Create: `tests/test_edition_selection.py`
- Modify: `tests/test_report_family.py`
- Modify: `tests/test_reader_structure.py`

**Interfaces:**
- Archive tier: every valid canonical source version, classified by domain/topic/person/lab/paper and available through search/history.
- Headline tier: target 15-20 fresh, grounded, non-duplicate factual records with source diversity; full formal analysis is not required.
- Dossier tier: target 3-5 records that pass contextual excavation, formal analysis, expert-lens critique, and experiment/research-action gates where applicable.
- `评论与判断` renders as an expandable question-and-answer group. Real X replies may use source cards only when reply URL, author, post ID, and captured text exist.

- [ ] Write failing selection tests for tier separation, diversity caps, honest quota shortfall, and deterministic ordering.
- [ ] Render a compact headline index that links to source facts and deep dossier sections.
- [ ] Keep original source material and reply evidence expandable, with provenance and no fabricated embeds.
- [ ] Add archive/search pointers to each daily item so older material remains part of the research institute rather than being reprinted daily.

### Task 6: Deep Research Context, Graph, and Experiment Routing

**Files:**
- Modify: `src/getinfo/intelligence/context_allocator.py`
- Modify: `src/getinfo/intelligence/research_expansion.py`
- Modify: `src/getinfo/intelligence/research_institute_loop.py`
- Modify: `src/getinfo/experiments/request_compiler.py`
- Modify: `tests/test_research_invention_coherence.py`
- Modify: `tests/experiments/test_request_compiler.py`

**Interfaces:**
- Every dossier context pack includes original chunks, author/person profile, lab history, paper lineage, neighboring topics, contradictory evidence, and exploration history.
- Model workers receive bounded role-specific context and return typed claims with evidence IDs.
- Experiments require topic-bound hypothesis, domain data, baseline, candidate, metric, compute estimate, and falsification rule; generic canaries remain implementation checks only.

- [ ] Add tests that reject topic-mismatched contexts, unsupported graph edges, and generic canaries promoted as research outcomes.
- [ ] Route high-value findings back into source/person/paper expansion tasks and preserve unresolved questions in the backlog.
- [ ] Ensure AI critic output cannot create unanchored literal repair queries without source/topic anchors.

### Task 7: Deploy a Bounded VPS Canary and Produce a Local Reader Artifact

**Files:**
- Create: `docs/operations/production-canary-2026-08-09.md`
- Create: `output/production-canary-2026-08-09/` artifacts from the verified run.

**Interfaces:**
- Canary set: 8-12 heterogeneous public sources covering a lab blog, researcher blog, paper index, GitHub/release source, opportunity source, finance/market source, and public community signal.
- Acceptance requires valid individual-entry yield, no homepage-only promotion, canonical version reuse, event-lane ranking, headline/dossier/archive separation, report generation, PostgreSQL projection, WebUI visibility, and local artifact sync.

- [ ] Run focused local tests, then stage the release with a file-hash manifest.
- [ ] Apply pending migrations only after Task 1 restore proof.
- [ ] Execute one serialized canary without normal timers and inspect every capture receipt and selected item.
- [ ] Generate and visually inspect desktop/mobile HTML; verify no layout overlap and readable disclosure behavior.
- [ ] Sync the accepted Markdown/HTML and audit bundle to the Mac.
- [ ] Restore normal timers only after all acceptance checks pass; otherwise leave them paused with an explicit repair backlog.

