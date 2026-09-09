# Production Repair Ledger - 2026-08-09

This ledger records the evidence boundary for the coverage-first production repair. It is append-only for the duration of the repair. A command returning successfully is not sufficient evidence that the research system is healthy.

## Release State

- Production host: SSH alias `info`, runtime root `/opt/getinformation`.
- Normal GetInformation timers: paused before this repair; do not resume before canary acceptance.
- WebUI: running at the start of the repair.
- Production repository: `/opt/getinformation/repo`; its deployed `.git` pointer references a Mac worktree path and is not a valid release boundary.
- Future deployment: stage a versioned release directory with a file-hash manifest, then switch the runtime pointer only after tests and migrations pass.
- Private X and Zhihu browser state remains on the Mac. No browser profile or raw cookie is eligible for VPS backup or deployment.

## Verified Baseline

- Root filesystem: 61 GiB total, approximately 34 GiB used and 28 GiB available during the repair.
- PostgreSQL is the production projection; SQLite remains the portable runtime capsule and replay boundary.
- Public schema audit found 132 tables and migrations 0001 through 0023 applied before this repair.
- Migrations 0024 (`opportunity_event` lifecycle), 0025 (`daily_editions`) and 0026 (`source_interactions`) are pending deployment.
- The pre-repair database contained a large historical corpus, but URL/content duplication and candidate backlog starvation made the effective fresh-news yield much smaller than the row counts suggested.
- The prior acceptance run reached an outer `pass`, while its final post-experiment analysis still reported zero formal artifacts. That run is not accepted as a complete research outcome.

## Fresh Portable Backup And Restore

- Started: 2026-08-09 13:02 UTC.
- Process: `scripts/backup_runtime.py --profile vps_public`.
- Completed bundle: `/opt/getinformation/backups/runtime-bundles/getinformation-runtime-20260809T130219.517699+0000.tar.gz` (2,610,437,629 bytes).
- Isolated restore acceptance: `pass`; evidence artifact `/opt/getinformation/artifacts/deployment/restore-acceptance-20260809T140500Z.json`.
- Verified checks: runtime extraction, SQLite runtime state, SQLite integrity, runtime schema, public-object manifest integrity and 38 restored reports.
- The temporary 14 GiB restore directory was removed automatically; root filesystem returned to 53% used with approximately 30 GiB available.
- Important boundary: this portable capsule restored one SQLite source-document record and a zero-entry public-object manifest. The large PostgreSQL corpus is not yet covered by this proof, so production database disaster recovery remains open until an independent `pg_dump` and disposable restore pass.

## PostgreSQL Recovery Proof

- Dump: `/opt/getinformation/backups/postgres/getinformation-20260809T150000Z.dump`, custom compressed format, 91,053,892 bytes.
- Acceptance receipt: `/opt/getinformation/artifacts/deployment/postgres-recovery-acceptance-20260809T150000Z.json`.
- The dump was restored into a fresh disposable database and compared with production before the disposable database was dropped.
- Counts matched exactly: 132 public tables, 23 applied migrations, 7,645 raw events, 7,645 normalized events, 25,313 source documents and 26,709 document chunks.
- Result: `pass`; production PostgreSQL recovery is now independently proven for this pre-migration recovery point.

## Operational Defect Removed

- A read-only coverage-audit query from an earlier run had remained active for more than one day at nearly one CPU core because it used an unbounded `OR` join across large evidence tables.
- It was canceled gracefully with PostgreSQL backend cancellation; no collector or write transaction was interrupted.
- Future coverage audits must pre-aggregate each evidence relation before joining and must run with a statement timeout.

## Implemented Locally, Not Yet Deployed

- Source registry activation preserves adapter fields instead of replacing them with a poorer seed payload.
- Public source discovery understands RSS/Atom, sitemap and JSON-LD entry boundaries.
- Public source discovery also conservatively finds same-site article, research, news, event and job cards from HTML listing pages while excluding navigation and off-site links.
- Feed-discovered links are fetched as full detail pages before versioned storage.
- Capture receipts reject HTTP errors, blocked pages and empty bodies.
- Capture health reports `new`, `updated`, `unchanged`, `rejected`, and transport/capture failure separately.
- Unchanged source bytes do not refresh an old normalized event as fresh news.
- Source documents use canonical URL and content hash identity; supporting research keeps its own evidence identity.
- Candidate processing has separate event, source, entity and graph lanes, with unchanged evidence excluded from freshness inflation.
- FAI Seminar rows are parsed as individual talks with speaker, institution, profile, paper and video metadata.
- Daily edition selection separates a 15-20 item headline desk, a 3-5 item deep-dossier subset, the searchable archive and explicit rejections.
- Daily edition membership is stored immutably in SQLite and exported as a manifest.
- `评论与判断` renders as an expandable prompt-question and research-reply unit.

## Gates Before Deployment

1. [complete] Finish and integrity-check the fresh runtime bundle.
2. [complete] Restore the bundle into an isolated runtime and verify SQLite, reports and public source objects.
3. [complete] Produce a fresh PostgreSQL dump and test a disposable PostgreSQL restore.
4. [in progress] Run focused and broad local test suites for source capture, source identity, candidate lanes, edition selection and report rendering.
5. Create a versioned release manifest containing every deployed file and SHA-256 digest.
6. Apply migrations 0024 through 0026 idempotently.
7. Run one serialized heterogeneous canary. Do not restart broad collectors.
8. Require real individual-entry captures, truthful health counts, 15-20 qualified headlines or an explicit shortfall, and 3-5 qualified dossiers or an explicit research-depth shortfall.
9. Inspect PostgreSQL projection, WebUI, StudyOS/Zotero queues and the locally synced HTML/Markdown artifact.
10. Resume normal timers only after all gates pass.

## Non-Negotiable Acceptance Rules

- A homepage or archive index is not a news event.
- A successful request with invalid content is not a successful capture.
- A generic experiment canary is implementation validation, not a domain research result.
- Headline quota pressure cannot promote ungrounded or duplicate material.
- X replies can be rendered as source components only when the captured reply has a stable URL/post ID, author identity and text.
- Source health, research depth and report readiness remain separate statuses.

## Initial Analysis Planning-Gate Repair - 2026-08-15

- Production run under repair: `production-daily-research-20260811T201938Z`.
- The initial pre-experiment analysis completed all 27 required AI lanes and
  three Expert Lens depth loops at `10.0/10.0`, but retained three diagnostic
  artifacts because independent-source, exact-method, source-document, and
  proposal/fact-boundary evidence remained unresolved.
- Root cause: `run_pre_experiment_analysis` required three formal artifacts
  before the contract could execute the record-specific research and research
  actions intended to resolve those blockers. This was an orchestration cycle,
  not evidence that the diagnostic artifacts were formal research.
- Repair boundary: only the initial planning step accepts `pass` or
  `partial_quality_failure`, and only when it records three topic artifacts,
  27 accepted AI rounds, and three passing Expert Lens depth checks.
- `rerun_pre_experiment_analysis` and `run_post_experiment_analysis` remain
  strict: they require `pass`, three formal analysis artifacts, and three
  passing Expert Lens depth checks. Diagnostic artifacts cannot satisfy either
  promotion gate.
- Runtime accounting now reports `topic_artifact_count` and counts a
  missing-document blocker artifact as diagnostic output rather than silently
  omitting it from the artifact total.
- TDD evidence: both new assertions failed before implementation and passed
  after the bounded repair. Related contract/runtime/deep-analysis tests:
  `219 passed`. Final local suite after the edge-case repair:
  `2886 passed, 25 skipped`; `compileall` and `git diff --check` passed.
- Production collectors and normal timers remained paused throughout this
  local repair. No collection step was restarted and no artifact was deleted.
