# Ultra Goal: Complete the Dossier-First Private Research OS

Use the text below as the single Codex Goal objective for the next Ultra run.

```text
Work autonomously in:

/Users/mengqingliu/Project/GetInformation/getinformation-codex

Transform the current GetInformation repository into a production-capable, dossier-first,
AI-native private frontier research operating system. Continue until the production acceptance
criteria in the approved design are met or a genuine hard blocker requires user action.

Authoritative documents, in order:

1. docs/superpowers/specs/2026-07-10-dossier-first-private-research-os-design.md
2. docs/superpowers/plans/2026-07-10-dossier-first-private-research-os-implementation.md
3. docs/superpowers/plans/2026-07-10-paper-atlas-multimodal-review-implementation.md
4. docs/goals/private-research-os-goal-loop.md

The system must become a long-lived private research institute, not a news summarizer or a set of
scripts. It must continuously sense high-quality sources, preserve readable originals, build
people/lab/paper/method/market graphs, maintain living Research Dossiers, perform multi-round
search/read/critique/re-search/synthesis, generate falsifiable research hypotheses, execute
measured experiments where feasible, maintain forecasts, render rigorous multimodal outputs, and
improve itself only through measured canary proposals.

Execution policy:

- Use superpowers:subagent-driven-development or superpowers:executing-plans and follow TDD.
- Execute the master plan in dependency order. Run Paper Atlas companion Tasks 1-6 after master
  Tasks 1-11. Apply companion Tasks 7-8 as acceptance overlays while executing master Tasks 15-18.
- Continue automatically after focused tests and reviewer gates pass. Do not wait for the user
  between ordinary backend, schema, harness, collector, research, experiment, integration,
  operations, or migration tasks.
- Use one strong reasoning/multimodal model as a complete supported route. Do not require fake
  multi-model diversity. Optional providers may review or accelerate work when actually available.
- Use AI for semantic judgment, research planning, connection mining, hypothesis generation,
  experiment design, sandboxed coding, critique, synthesis, prioritization, and evolution
  proposals. Use deterministic code for provenance, identity, storage, permissions, transactions,
  baselines, metrics, status, rollback, and audit.
- Formal reports, Paper Atlas views, explanatory diagrams, and Dashboard visuals may not publish
  their first draft. Run deterministic validation, high-reasoning critique, screenshot/visual
  review, revision, and re-review for at least two completed revision rounds and at most five.
- Factual paper graphs must come from structured evidence-backed nodes and edges. Generated images
  are explanatory assets, never factual evidence.
- Do not silently substitute fixture data, fallback prose, failed AI, repeated single-source
  rounds, path-existence checks, or synthetic experiments for production success.
- Preserve private browser profiles and private full text locally. Never commit or print secrets,
  cookies, credentials, private documents, database dumps, or auth files.
- Record exact blocker states. Missing programmable model/image capability must be reported rather
  than hidden; deterministic rendering and unrelated work should continue.
- Keep modules focused and remove obsolete paths only after migration, behavioral replacement,
  recovery manifests, and tests prove they are safe to delete.

User checkpoints are limited to:

1. approval of the destructive cleanup manifest;
2. review of the first complete Golden Dossier, including Paper Atlas and executed experiment;
3. selection/review of actual light/dark Dashboard and research-output screenshots;
4. final release-candidate acceptance.

Pause immediately only for credentials, login/CAPTCHA, unexpected paid compute, irreversible
deletion, public publishing, private-data sharing, or a scientific ambiguity that cannot be
resolved from available evidence. Otherwise keep implementing.

Maintain an inspectable progress receipt after every task under:

artifacts/implementation/<task-id>/receipt.json

Each receipt must contain changed files, focused tests, result, model/tool calls, blockers,
artifacts, commit hash when Git exists, and the next task. Re-run the goal-loop status after each
phase, but never weaken an acceptance condition to improve the score.

The goal is complete only when:

- production/test state is isolated and VPS storage/Postgres/WebUI/schedules/backups are healthy;
- source documents and originals are readable, versioned, searchable, and provenance-linked;
- source/entity profiles and graph expansion are governed by trust lifecycle;
- one strong model can execute the complete research contract or return an explicit blocker;
- three Golden Dossiers complete real investigation, invention, forecast, and measured experiment;
- paper-centered dossiers expose reviewed, evidence-backed Paper Atlases and experiment paths;
- Dashboard, HTML, Markdown, StudyOS, Zotero, and graph views share canonical dossier state;
- all formal text and visual outputs expose successful multi-round review receipts;
- automation continuously senses new frontier information while deep work remains checkpointed;
- self-evolution produces measured keep/revise/revert proposals and cannot deploy high-risk changes
  without approval;
- portability, restore, privacy, failure injection, and production soak acceptance all pass.

Before claiming completion, run the full verification suite, inspect real artifacts and rendered
screenshots, exercise one live end-to-end research path, and report remaining blockers honestly.
```

## Starting Order

The Ultra run should begin with:

```text
master Task 1: recoverable Git/artifact baseline
master Task 2: VPS retention and disk recovery
master Task 3: production/test/capsule isolation
master Tasks 4-11: dossiers, source universe, harness, real investigation, research operators
Paper Atlas companion Tasks 1-6
master Tasks 12-13: foresight and experiments
master Tasks 15-18: API, WebUI, renderers, and integrations
Paper Atlas companion Tasks 7-8
master Task 14: first complete Golden Dossier and user checkpoint
master Tasks 19-21: automation, evolution, consolidation, production proof
```

Do not begin by polishing the Dashboard. The first visual checkpoint must display real dossier,
evidence, Paper Atlas, experiment, and review-history data produced by the rebuilt backend.
