# Research Microkernel Stage A Operations

## Scope

Stage A provides a durable outer research process registry, interrupt coalescing,
bounded priority scheduling, frontier-autonomy leases, governed syscall receipts,
an adapter over the existing research orchestrator, and a restart-safe boot
simulation. It does not yet permit automatic production promotion or irreversible
deployment.

The canonical design is
`docs/superpowers/specs/2026-07-18-research-microkernel-v1-design.md`. The
implementation plan is
`docs/superpowers/plans/2026-07-18-research-microkernel-stage-a-implementation.md`.

## Runtime Boundaries

- Production state: PostgreSQL selected by `GETINFO_DATABASE_URL`.
- Local and test state: SQLite run capsules.
- Durable kernel tables: `research_processes`, `research_interrupts`,
  `autonomy_leases`, `cognitive_decisions`, and `research_process_events`.
- Runtime artifacts are ignored by Git and belong under `artifacts/` locally or
  `/opt/getinformation/artifacts/` on the VPS.
- Provider credentials remain in the protected environment file and must not be
  printed, copied into artifacts, or passed on the command line.

## Deterministic Local Boot

From the repository root:

```bash
python3 scripts/run_research_microkernel_boot.py \
  --output-root artifacts/microkernel/local-deterministic
```

A valid deterministic run exits `0`, reports `completed_validated`, and writes:

- `microkernel-boot-manifest.json`
- `microkernel-boot-report.md`
- `microkernel-process-tree.json`
- `microkernel-timeline.jsonl`

It is explicitly marked `simulation_only=true`; it is kernel verification, not a
claim that a live model performed research.

## Live Provider Boot

### Local

Load credentials from a protected shell environment, then run:

```bash
python3 scripts/run_research_microkernel_boot.py \
  --output-root artifacts/microkernel/local-live \
  --live-provider
```

The command must either exit `0` with real director and critic receipts, or exit
`2` with `blocked_model_unavailable`. Simulation fallback in live mode is a
failure.

### VPS

The protected environment is loaded without printing its values:

```bash
ssh info
cd /opt/getinformation/repo
set -a
source /opt/getinformation/secrets/env/getinformation.env
set +a
PYTHONPATH=/opt/getinformation/repo/src \
  /opt/getinformation/repo/.venv/bin/python \
  scripts/run_research_microkernel_boot.py \
  --output-root /opt/getinformation/artifacts/microkernel/live \
  --live-provider
```

Do not use `set -x` while the protected environment is loaded.

## Inspect Process State and Receipts

Inspect the canonical process tree:

```bash
jq '{status, canonical_state_sha256, process_state_counts, kernel_health}' \
  artifacts/microkernel/local-deterministic/microkernel-boot-manifest.json
jq '.' \
  artifacts/microkernel/local-deterministic/microkernel-process-tree.json
```

Inspect the append-only timeline:

```bash
jq -c '{process_id, event_type, actor_type, actor_id}' \
  artifacts/microkernel/local-deterministic/microkernel-timeline.jsonl
```

For a runtime SQLite capsule:

```bash
sqlite3 artifacts/microkernel/local-deterministic/.microkernel-boot-state.sqlite3 \
  "SELECT id, process_type, state, version, updated_at FROM research_processes ORDER BY id;"
```

The SQLite file is an internal recovery capsule and is intentionally not one of
the four public output paths. The manifest remains the authority for published
artifacts.

## Pause, Resume, and Checkpoint Replay

Stage A has process checkpoints but no public single-process pause command. Do not
edit a process state directly in SQL. Pause and resume the whole scheduled runtime
at the systemd boundary:

```bash
sudo systemctl stop getinfo-research-institute.timer
sudo systemctl stop getinfo-research-institute.service
sudo systemctl start getinfo-research-institute.timer
```

The production contract resumes from its durable checkpoint through the configured
resume key:

```bash
PYTHONPATH=/opt/getinformation/repo/src \
  /opt/getinformation/repo/.venv/bin/python scripts/run_contract.py \
  --contract contracts/research-institute-cycle.yaml \
  --resume-key research-institute \
  --max-resume-attempts 12
```

Replay the Stage A boot after an interruption by using the same output root:

```bash
python3 scripts/run_research_microkernel_boot.py \
  --output-root artifacts/microkernel/replay
python3 scripts/run_research_microkernel_boot.py \
  --output-root artifacts/microkernel/replay
```

The second run must reuse durable request identities, create no duplicate syscall,
and preserve the canonical state hash. A started syscall with unknown external
outcome remains blocked for recovery; it is never guessed successful.

## Autonomy and Break-Glass Boundary

`frontier_autonomy` may search, fetch, read/write an allowlisted worktree, execute
tests and experiments, stage a patch, create private artifacts, and propose a
system improvement when the lease includes the required scope and rollback anchor.

It may not export secrets, delete immutable evidence, run destructive database
operations, provision paid cloud resources, publish publicly, or deploy an
irreversible production change. Stage A deliberately exposes no command that can
mint a break-glass lease. Such a request returns `break_glass_required` and remains
blocked pending a later, audited human-approval implementation. Lease expiry is
enforced from the earlier of requested expiry and the lease wall-time limit; child
leases cannot extend it or add capabilities, paths, privacy scopes, services,
network scopes, or budget.

## Scheduler Benchmark

Run the default observation (`100,000` interrupt routes and `10,000` queued
processes):

```bash
python3 scripts/benchmark_microkernel_scheduler.py \
  --output artifacts/microkernel/scheduler-benchmark.json
```

The benchmark records elapsed observations rather than hard-coded speed claims. It
fails only when a correctness invariant is violated, including failure to use an
expected SQLite priority index or materialization of all process rows when a
bounded selection window should apply.

To capture PostgreSQL `EXPLAIN` evidence against a dedicated test database:

```bash
GETINFO_TEST_DATABASE_URL='postgresql://test-only-dsn' \
python3 scripts/benchmark_microkernel_scheduler.py \
  --output artifacts/microkernel/scheduler-benchmark-postgres.json
```

Do not point this command at a database whose schema or workload may not be safely
inspected.

## Backup and Restore

Create the normal portable runtime bundle, which includes PostgreSQL state when
configured:

```bash
python3 scripts/backup_runtime.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo
```

Restore into a fresh runtime and restore PostgreSQL:

```bash
python3 scripts/restore_runtime.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --restore-postgres \
  /path/to/getinformation-runtime-bundle.tar.gz
```

For a microkernel-only PostgreSQL evidence dump, load the protected environment and
select all five durable tables together:

```bash
pg_dump "$GETINFO_DATABASE_URL" --format=custom \
  --table=public.research_processes \
  --table=public.research_interrupts \
  --table=public.autonomy_leases \
  --table=public.cognitive_decisions \
  --table=public.research_process_events \
  --file=/opt/getinformation/backups/microkernel-stage-a.dump
```

Restore that dump only into a freshly initialized recovery database, then rerun
schema migrations and the deterministic acceptance checks. Never overwrite the
production database as a restore test.

## Stage A Acceptance Record

Fresh acceptance was executed from branch
`integration/dossier-first-rebuild` on 2026-07-26 (Asia/Shanghai).

### Test evidence

```bash
python3 -m pytest -q \
  tests/microkernel \
  tests/harness/test_orchestrator.py \
  tests/harness/test_blackboard.py \
  tests/test_dossier_schema.py \
  tests/test_agent_quality_loop.py
```

Observed: `515 passed, 5 skipped in 15.16s`.

```bash
python3 -m pytest -q \
  tests/test_agent_quality_loop.py::test_semantic_dispatch_resumes_verified_worker_output_across_process_runs
```

Observed: `1 passed in 0.04s`. The restart path reused the verified worker
receipt rather than issuing a duplicate model call.

The repository-wide regression suite was also run:

```bash
python3 -m pytest -q
```

Observed: `1819 passed, 6 skipped in 143.20s`.

### Deterministic and live boot evidence

```bash
python3 scripts/run_research_microkernel_boot.py \
  --output-root artifacts/microkernel/acceptance-2026-07-26/boot-a
python3 scripts/run_research_microkernel_boot.py \
  --output-root artifacts/microkernel/acceptance-2026-07-26/boot-b
```

Both runs returned `completed_validated`, reported zero duplicate syscalls and
zero open reservations, and produced the same canonical state hash:

```text
0d580412ff6c4707930549d30e117d20a20f5a2f8355e4b56cabf7de2927cf97
```

The four public artifacts exist under each boot directory. Their internal
SQLite recovery capsules are intentionally not listed as public output paths.

```bash
python3 scripts/run_research_microkernel_boot.py \
  --output-root artifacts/microkernel/acceptance-2026-07-26/live \
  --live-provider
```

Observed: exit `2`, status `blocked_model_unavailable`, with
`simulation_only=false`. No local CPA/OpenAI-compatible credential was loaded
for this worktree, so the live smoke truthfully stopped before creating a
research process. It did not substitute simulation or fallback prose. A
credentialed VPS run remains a production deployment acceptance item, not a
Stage A kernel correctness blocker.

### Scheduler and storage observation

```bash
python3 scripts/benchmark_microkernel_scheduler.py \
  --output artifacts/microkernel/acceptance-2026-07-26/scheduler-benchmark.json
```

Observed:

- `100000` duplicate interrupt routes coalesced to `1` durable interrupt;
- `10000` processes were stored;
- the scheduler used
  `idx_research_processes_state_priority_epoch`;
- no temporary priority sort was used;
- bounded priority/oldest windows evaluated `1900` rows rather than
  materializing all processes;
- scheduler latency over 100 local samples was p50 `81.61 ms`, p95
  `102.05 ms`, and p99 `151.65 ms`;
- SQLite state size was `13,557,760` bytes;
- PostgreSQL plan evidence was `not_configured` for this local observation.

These are machine-specific observations, not hard-coded performance promises.

### Acceptance decision

Stage A is accepted for its intended boundary:

- durable process registry and interrupt dedupe are demonstrated;
- priority scheduling is bounded and index-backed;
- autonomy lease attenuation and break-glass refusal are test-covered;
- governed syscalls, receipts, accounting, and resume behavior pass;
- deterministic boot is replay-identical and restart-safe;
- a numeric retrieval experiment and non-promoted system-improvement proposal
  are present in the boot package;
- live mode fails closed when a real provider is unavailable.

Automatic benchmarked promotion, external paid compute, and irreversible
deployment remain outside Stage A.

## Stage B Entry Conditions

Stage B may begin only after Stage A proves all of the following in one current
worktree state:

- durable process registry;
- interrupt dedupe;
- bounded priority scheduler with starvation service;
- autonomy lease attenuation and break-glass refusal;
- governed, replay-safe syscall receipts;
- existing orchestrator compatibility;
- restart-safe deterministic boot;
- worker receipt resume without duplicate model calls.

Automatic benchmarked skill or code promotion remains a later self-evolution
stage. Stage A permits proposals and reversible staging only.
