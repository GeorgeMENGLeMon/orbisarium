# Shunyu Yao x Agent Systems Golden Research Goal

## Objective

Build and prove one complete, inspectable research loop around Shunyu Yao and the
full Agent Systems field. The loop must preserve original evidence, produce a
deep research dossier, run a topic-bound experiment, expose every stage in the
UI, and improve itself only through governed before/after evaluation.

This document defines behavior acceptance. A passing fixture, an old receipt,
an outer process exit code, or a generic canary is never equivalent to a live
production pass.

## Non-negotiable boundaries

- PostgreSQL is long-term production state; each run also writes a portable
  SQLite capsule and immutable artifacts.
- Existing artifacts and dirty worktrees are preserved until fresh backup and
  restore proof exists.
- Private browser state, secrets, providers, production deployment, and active
  schedules are never mutated by self-evolution.
- A renderer formats a formal analysis artifact; it does not invent research.
- Every promoted claim points to source documents and chunks with provenance.
- A topic experiment binds hypothesis, domain data, baseline, candidate,
  metric, falsification rule, and execution receipt. A generic canary is only
  implementation validation.
- Research and critique use frontier reasoning routes. Spark-class routes are
  limited to debugging and mechanical checks.

## Acceptance vocabulary

| State | Meaning |
| --- | --- |
| implemented | Code and migrations exist. |
| fixture_passed | Deterministic tests pass without claiming live evidence. |
| live_passed | Fresh network/model/database execution satisfies the contract. |
| projected | The same authoritative state is visible in PostgreSQL and WebUI. |
| deployed | A versioned release is active and rollback is proven. |
| accepted | Three different live inputs pass, then backup/restore and UI QA pass. |

## Work packages

### T0 - Freeze and isolate

- Record main and legacy worktree status without modifying either one.
- Create checksummed recovery material for tracked and untracked source work.
- Work from an isolated branch based on `c737c05`.
- Keep GetInformation schedules paused during acceptance.

### T1 - Pipeline Inspector and authoritative receipts

- Define one canonical projection for run, step, artifact, queue, model call,
  experiment, reviewer, export, deployment, and backup state.
- Mark receipts with run id, contract revision, input fingerprint, producer
  version, created time, completion state, and supersession/staleness reason.
- Reject fixtures, stale receipts, outer-only success, and wrong-topic artifacts
  at production acceptance boundaries.
- Expose a non-technical Inspector view with evidence links and failure reasons.

### T2 - Shunyu Yao evidence corpus

- Build verified person identity and channel records.
- Collect official profile, institutional pages, papers, talks/interviews,
  public code, blog or course material, citation lineage, and attributable public
  commentary where available.
- Store raw source documents, clean documents, chunks, media metadata, and
  provenance. Respect copyright and access restrictions.
- Extract evidence-backed idea signatures instead of persona-style summaries.

### T3 - Complete Agent Systems graph

- Cover reasoning/planning, tool use, memory, reflection, multi-agent,
  computer use, embodied agents, and evaluation/safety.
- Connect people, labs, papers, methods, datasets, benchmarks, code, claims,
  critiques, experiments, and opportunities.
- Give every edge supporting evidence and confidence/status semantics.

### T4 - Subject-scoped deep research loop

- Use a bounded 2-4 hour contract with explicit budget and queue caps.
- Iterate gap discovery, search, evidence ingestion, critique, re-search,
  synthesis, child tasks, and stopping decisions.
- Preserve unresolved gaps and blocked reasons; do not silently drop work.
- Produce a formal analysis artifact before rendering.

### T5 - Research invention and real experiment

- Produce at least three falsifiable hypotheses and executable blueprints.
- Run a same-model HotpotQA direct-answer versus capped ReAct comparison on a
  frozen 50-task sample, with exact-match/F1, tool/search steps, latency, cost,
  failure taxonomy, and confidence intervals.
- Freeze evaluator and sample before candidate changes.
- Keep unresolved or infeasible work explicitly blocked.

### T6 - Dossier, StudyOS, Zotero, and visual QA

- Render source-faithful HTML and Obsidian Markdown from the analysis artifact.
- Include original evidence, graph, mechanism, lineage, experiment results,
  uncertainty, rejected claims, and next actions.
- Export drafts to StudyOS and bibliographic candidates to Zotero queues.
- Verify desktop and mobile screenshots, links, collapsible evidence, and text
  overflow before promotion.

### T7 - Governed AutoResearch

- Derive a bounded improvement task from measured failure or user feedback.
- Execute only in an isolated worktree.
- Record frozen before metric, patch, tests, frozen after metric, keep/revert
  decision, and human approval proposal.
- Never auto-merge or deploy high-risk changes.

### T8 - Production acceptance and schedule restoration

- Run three consecutive live golden passes with different real inputs.
- Verify PostgreSQL projection, WebUI, StudyOS/Zotero queues, release identity,
  rollback, fresh backup, and fresh restore.
- Restore only bounded schedules after all gates pass.

## Required evidence per live pass

- Fresh input and source fingerprints.
- Source-document and chunk identifiers for promoted claims.
- Exploration rounds and stopping decision.
- Formal analysis artifact plus three independent review records.
- Topic-bound experiment request, execution, metrics, and falsification result.
- HTML and Markdown artifact hashes plus visual-review receipts.
- PostgreSQL projection check and WebUI query result.
- StudyOS and Zotero queue receipts.

## Completion rule

The goal is complete only when T0-T8 are evidenced. Remaining blocked provider,
copyright, credential, or compute constraints must remain visible and cannot be
replaced with generated evidence.
