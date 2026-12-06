# Research Microkernel Stage A Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Converge the existing dossier, harness, and pipeline primitives into one durable Research Microkernel entry path with process state, interrupts, scheduling, autonomy leases, governed syscalls, recovery, and a complete boot simulation.

**Architecture:** Add a small `getinfo.microkernel` package above the existing dossier repository and governed `ResearchOrchestrator`. The microkernel stores durable outer processes and interrupts, issues scoped autonomy leases, compiles runnable work into existing typed research contracts, and records every transition in an append-only process event stream. Existing contracts remain available through a compatibility bridge while formal research gradually moves to this single entry path.

**Tech Stack:** Python 3.11+, dataclasses and `StrEnum`, SQLite for tests/run capsules, PostgreSQL 16 for production, DB-API repositories, existing `getinfo.harness`, pytest, JSONL/JSON receipts, systemd-compatible CLI entrypoints.

## Global Constraints

- The implementation follows `docs/superpowers/specs/2026-07-18-research-microkernel-v1-design.md`.
- Production state is PostgreSQL; every repository behavior must also pass against temporary SQLite.
- AI owns semantic research decisions; deterministic code owns identity, permissions, evidence, budgets, state transitions, rollback, and receipts.
- `frontier_autonomy` permits reversible research, worktree, test, experiment, artifact, and allowlisted service actions without per-command confirmation.
- Secret export, destructive database operations, immutable-evidence deletion, paid cloud provisioning, public publication, and irreversible deployment require a valid break-glass lease.
- Child processes cannot inherit capabilities, privacy scopes, cost, time, or paths beyond their parent lease.
- No fallback, unavailable model, parse repair, or simulated result may be recorded as completed production research.
- Every process, interrupt, decision, syscall, and state transition must be resumable and inspectable.
- No import-time environment loading or filesystem mutation.
- No secrets, cookies, browser profiles, raw credentials, database dumps, or private full text may enter Git.
- Tests are written and observed failing before production implementation.
- Existing dirty worktree changes must not be reverted, overwritten, or included in task commits unless a task explicitly owns that file.
- Stage A proves kernel behavior and one boot route. It creates self-evolution process and syscall foundations but does not claim the full Stage F promotion loop is complete.

---

## File Structure

```text
src/getinfo/microkernel/
  __init__.py            public microkernel interfaces
  models.py              process, interrupt, lease, decision, budget, and priority records
  state_machine.py       truthful process/interrupt/lease transitions
  repository.py          SQLite/PostgreSQL DB-API persistence
  interrupts.py          interrupt normalization, dedupe, and dossier attachment
  scheduler.py           priority, admission, starvation, preemption, and runnable selection
  autonomy.py            autonomy profiles, lease derivation, and break-glass policy
  syscalls.py            typed governed AI syscall broker and receipts
  runtime.py             outer process supervisor over existing ResearchOrchestrator
  simulation.py          deterministic boot scenario and live-provider smoke adapter
  snapshot.py            process tree and kernel health snapshot

src/getinfo/storage/migrations/
  0005_research_microkernel.sql

src/getinfo/pipeline/
  microkernel_bridge.py  compatibility adapter for existing contract steps

scripts/
  run_research_microkernel_boot.py

contracts/
  research-microkernel-boot.yaml

tests/microkernel/
  test_models.py
  test_repository.py
  test_interrupts_scheduler.py
  test_autonomy_syscalls.py
  test_runtime_bridge.py
  test_boot_simulation.py
  test_scale_and_evolution.py
```

The existing `harness/orchestrator.py`, `harness/contracts.py`, dossier modules, and Golden
Dossier evaluator remain authoritative dependencies. Stage A adds adapters rather than
copying their logic.

---

### Task 1: Define Microkernel Domain Records and State Machines

**Files:**
- Create: `src/getinfo/microkernel/__init__.py`
- Create: `src/getinfo/microkernel/models.py`
- Create: `src/getinfo/microkernel/state_machine.py`
- Create: `tests/microkernel/test_models.py`

**Interfaces:**
- Produces: `ProcessState`, `InterruptState`, `LeaseState`, `ProcessBudget`, `PriorityVector`, `ResearchProcess`, `ResearchInterrupt`, `AutonomyLease`, `CognitiveDecision`, `ProcessEvent`.
- Produces: `validate_process_transition(source, target) -> TransitionDecision`.
- Produces: `validate_interrupt_transition(source, target) -> TransitionDecision`.
- Produces: `validate_lease_transition(source, target) -> TransitionDecision`.
- Consumed by: every later Stage A task.

- [ ] **Step 1: Write failing tests for immutable records and priority calculation**

```python
from dataclasses import FrozenInstanceError

import pytest

from getinfo.microkernel.models import (
    PriorityVector,
    ProcessBudget,
    ProcessState,
    ResearchProcess,
)


def test_priority_vector_calculates_stable_score_and_tier() -> None:
    vector = PriorityVector(
        expected_information_gain=0.9,
        personal_research_relevance=0.9,
        scientific_or_strategic_impact=0.8,
        urgency=0.8,
        evidence_gap_value=0.7,
        expected_cost_and_risk=0.4,
    )
    assert vector.score == 90.72
    assert vector.tier == "p0"


def test_research_process_is_immutable() -> None:
    process = ResearchProcess.create(
        process_id="process_1",
        dossier_id="dossier_1",
        process_type="investigation",
        objective="Resolve the evidence gap.",
        priority=PriorityVector.unit(),
        budget=ProcessBudget(max_model_cost_usd=2.0, max_wall_seconds=3600),
    )
    with pytest.raises(FrozenInstanceError):
        process.state = ProcessState.RUNNING  # type: ignore[misc]
```

- [ ] **Step 2: Run the model tests and verify the missing-module failure**

Run: `python3 -m pytest tests/microkernel/test_models.py -v`

Expected: collection fails with `ModuleNotFoundError: No module named 'getinfo.microkernel'`.

- [ ] **Step 3: Implement the exact enums and immutable records**

Implement these process states exactly:

```python
class ProcessState(StrEnum):
    CANDIDATE = "candidate"
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_FOR_EVIDENCE = "waiting_for_evidence"
    WAITING_FOR_CHILD = "waiting_for_child"
    WAITING_FOR_LEASE = "waiting_for_lease"
    COMPLETED_VALIDATED = "completed_validated"
    COMPLETED_WITH_GAPS = "completed_with_gaps"
    BLOCKED_MISSING_EVIDENCE = "blocked_missing_evidence"
    BLOCKED_MODEL_UNAVAILABLE = "blocked_model_unavailable"
    BLOCKED_TOOL_UNAVAILABLE = "blocked_tool_unavailable"
    FAILED_RETRYABLE = "failed_retryable"
    FAILED_QUALITY_GATE = "failed_quality_gate"
    DEFERRED_BUDGET = "deferred_budget"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"
```

Implement `InterruptState` as `candidate/queued/consumed/ignored/superseded` and
`LeaseState` as `active/exhausted/expired/revoked`.

`PriorityVector.score` must calculate:

```python
numerator = (
    expected_information_gain
    * personal_research_relevance
    * scientific_or_strategic_impact
    * urgency
    * evidence_gap_value
)
score = round(min(100.0, 100.0 * numerator / max(0.05, expected_cost_and_risk)), 2)
```

Tier thresholds are `p0 >= 75`, `p1 >= 50`, `p2 >= 25`, otherwise `p3`. Every dimension
must be finite and in `[0, 1]`; `expected_cost_and_risk` must be greater than zero.

- [ ] **Step 4: Add failing transition tests**

```python
from getinfo.microkernel.models import ProcessState
from getinfo.microkernel.state_machine import validate_process_transition


def test_process_cannot_claim_completion_from_model_block() -> None:
    decision = validate_process_transition(
        ProcessState.BLOCKED_MODEL_UNAVAILABLE,
        ProcessState.COMPLETED_VALIDATED,
    )
    assert decision.allowed is False


def test_retryable_process_can_return_to_queue() -> None:
    decision = validate_process_transition(
        ProcessState.FAILED_RETRYABLE,
        ProcessState.QUEUED,
    )
    assert decision.allowed is True
```

- [ ] **Step 5: Implement explicit transition maps and rerun tests**

No wildcard transitions are allowed. Terminal validated work may only become `superseded`.
Blocked states may return to `queued` only after the blocker has been externally cleared.

Run: `python3 -m pytest tests/microkernel/test_models.py -v`

Expected: all tests pass.

- [ ] **Step 6: Commit Task 1**

```bash
git add src/getinfo/microkernel tests/microkernel/test_models.py
git commit -m "feat: define research microkernel process model"
```

---

### Task 2: Add Durable Process, Interrupt, Lease, Decision, and Event Storage

**Files:**
- Create: `src/getinfo/storage/migrations/0005_research_microkernel.sql`
- Modify: `src/getinfo/storage/schema.sql`
- Create: `src/getinfo/microkernel/repository.py`
- Create: `tests/microkernel/test_repository.py`
- Modify: `tests/test_dossier_schema.py`

**Interfaces:**
- Consumes: all records from Task 1.
- Produces: `SQLMicrokernelRepository(connection: Any, dialect: Literal["sqlite", "postgres"])`.
- Produces: `create_process`, `get_process`, `update_process`, `list_runnable_processes`, `upsert_interrupt`, `list_pending_interrupts`, `create_lease`, `get_lease`, `append_decision`, `append_event`, `list_events`.
- Produces: optimistic process version checks and atomic event append.

- [ ] **Step 1: Write failing idempotent-schema tests**

```python
def test_microkernel_schema_is_idempotent(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "runtime.sqlite")
    schema = (ROOT / "src/getinfo/storage/schema.sql").read_text()
    conn.executescript(schema)
    conn.executescript(schema)
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert {
        "research_processes",
        "research_interrupts",
        "autonomy_leases",
        "cognitive_decisions",
        "research_process_events",
    } <= tables
```

- [ ] **Step 2: Verify the schema test fails because tables are absent**

Run: `python3 -m pytest tests/test_dossier_schema.py -k microkernel -v`

Expected: FAIL showing the five missing table names.

- [ ] **Step 3: Add migration and canonical schema definitions**

Create these tables with `TEXT` JSON columns for SQLite/PostgreSQL portability:

```text
research_processes
  id PK, dossier_id, parent_process_id, process_type, objective, state,
  priority_score, priority_tier, autonomy_lease_id, context_snapshot_id,
  evidence_ids_json, dependencies_json, budget_json, deadline,
  checkpoint_json, attempts, blockers_json, result_refs_json,
  version, created_at, updated_at, raw_json

research_interrupts
  id PK, dedupe_key UNIQUE, dossier_id, interrupt_type, source_ref,
  state, priority_json, payload_json, first_seen_at, last_seen_at,
  occurrence_count, consumed_by_process_id

autonomy_leases
  id PK, principal, purpose, state, dossier_ids_json,
  allowed_capabilities_json, allowed_paths_json, allowed_services_json,
  allowed_network_scopes_json, privacy_scopes_json,
  max_model_cost_usd, max_compute_cost_usd, max_wall_seconds,
  rollback_anchor, public_side_effects, parent_lease_id,
  issued_at, expires_at, raw_json

cognitive_decisions
  id PK, process_id, operation, decision_summary, evidence_ids_json,
  uncertainty, proposed_syscalls_json, child_workflow_requests_json,
  expected_information_gain, stop_or_continue, created_at, raw_json

research_process_events
  id PK, process_id, sequence_no, event_type, actor_type, actor_id,
  payload_json, created_at, UNIQUE(process_id, sequence_no)
```

Add indexes for `(state, priority_score DESC, updated_at)`, interrupt state/dedupe,
lease state/expiry, decisions by process, and process events by sequence.

- [ ] **Step 4: Write failing repository round-trip and concurrency tests**

```python
def test_process_update_is_optimistically_locked(repository) -> None:
    process = repository.create_process(_process("process_1"))
    repository.update_process(
        replace(process, state=ProcessState.QUEUED),
        expected_version=1,
    )
    with pytest.raises(ConcurrentProcessUpdate):
        repository.update_process(
            replace(process, state=ProcessState.RUNNING),
            expected_version=1,
        )


def test_interrupt_upsert_increments_occurrence_without_duplication(repository) -> None:
    first = repository.upsert_interrupt(_interrupt("same-key"))
    second = repository.upsert_interrupt(_interrupt("same-key"))
    assert first.id == second.id
    assert second.occurrence_count == 2
```

- [ ] **Step 5: Implement the DB-API repository**

Follow `SQLDossierRepository` conventions:

- translate `?` to `%s` for PostgreSQL;
- use `BEGIN IMMEDIATE` for SQLite updates;
- use `FOR UPDATE` on PostgreSQL process and event sequence reads;
- commit process state and its event in one transaction;
- raise `ProcessNotFound`, `ConcurrentProcessUpdate`, or `ProcessEventConflict`;
- sort JSON and never persist dataclass repr strings.

- [ ] **Step 6: Run repository and schema tests**

Run:

```bash
python3 -m pytest tests/microkernel/test_repository.py tests/test_dossier_schema.py -v
```

Expected: all tests pass on temporary SQLite.

- [ ] **Step 7: Commit Task 2**

```bash
git add src/getinfo/storage/schema.sql src/getinfo/storage/migrations/0005_research_microkernel.sql src/getinfo/microkernel/repository.py tests/microkernel/test_repository.py tests/test_dossier_schema.py
git commit -m "feat: persist research microkernel state"
```

---

### Task 3: Route Interrupts and Schedule Research Processes

**Files:**
- Create: `src/getinfo/microkernel/interrupts.py`
- Create: `src/getinfo/microkernel/scheduler.py`
- Create: `tests/microkernel/test_interrupts_scheduler.py`

**Interfaces:**
- Consumes: Task 1 models and Task 2 repository.
- Produces: `InterruptCandidate`, `InterruptRoutingResult`, `InterruptRouter.route(candidate)`.
- Produces: `SchedulerPolicy`, `SchedulerDecision`, `ResearchScheduler.admit_interrupt(interrupt_id)`, `ResearchScheduler.next_process(now)`, `ResearchScheduler.preemption_decision(running, candidate, now)`.

- [ ] **Step 1: Write failing dedupe and dossier-attachment tests**

```python
def test_router_coalesces_same_signal_into_one_interrupt(router, repository) -> None:
    candidate = InterruptCandidate(
        interrupt_type="high_value_signal",
        source_ref="signal_42",
        dossier_id="dossier_1",
        priority=PriorityVector.unit(),
        payload={"evidence_ids": ["evidence_1"]},
    )
    first = router.route(candidate)
    second = router.route(candidate)
    assert first.interrupt.id == second.interrupt.id
    assert second.interrupt.occurrence_count == 2
    assert len(repository.list_pending_interrupts(limit=10)) == 1
```

The dedupe key is SHA-256 over canonical
`interrupt_type + source_ref + dossier_id + sorted evidence_ids`.

- [ ] **Step 2: Verify the router test fails, then implement conservative routing**

Run: `python3 -m pytest tests/microkernel/test_interrupts_scheduler.py -k router -v`

Expected before implementation: import or attribute failure.

When `dossier_id` is missing, the router calls an injected
`resolve_dossier(payload) -> str | None`. Failure to resolve creates a candidate interrupt
with no runnable process; it must not fabricate a dossier.

- [ ] **Step 3: Write failing scheduler priority, starvation, and preemption tests**

```python
def test_scheduler_selects_highest_effective_priority(scheduler, repository) -> None:
    low = repository.create_process(_queued_process("low", score=30.0))
    high = repository.create_process(_queued_process("high", score=88.0))
    assert scheduler.next_process(now=NOW).process.id == high.id


def test_starvation_bonus_eventually_promotes_old_process(scheduler, repository) -> None:
    old = repository.create_process(
        _queued_process("old", score=45.0, updated_at="2026-07-10T00:00:00Z")
    )
    repository.create_process(
        _queued_process("new", score=55.0, updated_at="2026-07-18T00:00:00Z")
    )
    assert scheduler.next_process(now="2026-07-18T12:00:00Z").process.id == old.id


def test_scheduler_preempts_only_at_configured_margin(scheduler) -> None:
    assert scheduler.preemption_decision(
        running=_queued_process("running", score=60.0),
        candidate=_queued_process("candidate", score=82.0),
        now=NOW,
    ).should_preempt is True
```

- [ ] **Step 4: Implement deterministic scheduling policy**

Use:

```python
effective_score = min(100.0, process.priority.score + min(20.0, waiting_hours / 6.0))
```

Normal scheduling uses a bounded union of two indexed windows: highest base
priority and oldest queued work. It computes effective scores only over that
deduplicated union and is intentionally not claimed as the exact global
effective-score maximum.

A separate forced-service lane activates when eligible queued work has waited
at least `SchedulerPolicy.starvation_force_hours` (default `72.0` hours). The
lane scans the threshold-crossed subset in deterministic indexed keyset pages,
selects the oldest eligible timestamp first, and resolves timestamp ties by
effective score and then process ID. The lane affects `next_process` only; it
does not force mid-run preemption. Under positive service capacity and finite
runnable arrivals, threshold-crossed eligible work is selected for service
oldest-first. No starvation guarantee is claimed under sustained overload where
runnable arrival rate exceeds execution capacity. Stage A scale benchmarks
remain responsible for validating queue size, paged-scan latency, normal-window
size, and promotion throughput under the expected production distribution.

Chronological scheduling never orders or filters on the provenance timestamp
text. Migration `0009_research_process_updated_epoch.sql` adds a sentinel-backed
double-precision `updated_at_epoch` plus the `(state, updated_at_epoch, id)` index. New
writes and updates persist both the original timezone-aware text and its epoch;
the text remains provenance while epoch is scheduling truth. Before any
chronological query, legacy sentinel rows are parsed and backfilled in one
transaction. A malformed legacy timestamp aborts the entire backfill visibly.
Oldest retrieval, forced-service cutoff, keyset cursor, age calculation, and
stable chronological tie-breaking all consume the persisted epoch.

Default preemption margin is `15.0`. User-requested work receives a deterministic `10.0`
bonus but remains capped at `100.0`. Processes with unresolved dependencies, expired leases,
exhausted budgets, or deadlines at/before the scheduling timestamp are not runnable. A future
deadline is a valid cutoff and does not delay admission.

- [ ] **Step 5: Run scheduler tests and commit**

Run: `python3 -m pytest tests/microkernel/test_interrupts_scheduler.py -v`

Expected: all tests pass.

```bash
git add src/getinfo/microkernel/interrupts.py src/getinfo/microkernel/scheduler.py tests/microkernel/test_interrupts_scheduler.py
git commit -m "feat: route interrupts and schedule research processes"
```

---

### Task 4: Enforce Frontier Autonomy and Governed AI Syscalls

**Files:**
- Create: `src/getinfo/microkernel/autonomy.py`
- Create: `src/getinfo/microkernel/syscalls.py`
- Create: `tests/microkernel/test_autonomy_syscalls.py`

**Interfaces:**
- Consumes: `ResearchProcess`, `AutonomyLease`, repository process events.
- Produces: `Capability`, `AutonomyProfile`, `LeaseBroker`, `AuthorizationDecision`.
- Produces: `SyscallRequest`, `SyscallReceipt`, `SyscallHandler`, `SyscallBroker.execute`.
- Consumed by: Task 5 runtime and all later action/evolution stages.

- [ ] **Step 1: Write failing frontier-autonomy and break-glass tests**

```python
def test_frontier_autonomy_allows_reversible_sandbox_work(lease_broker) -> None:
    lease = lease_broker.issue_frontier_lease(
        principal="research_director",
        purpose="golden boot",
        dossier_ids=("dossier_1",),
        rollback_anchor="git:abc123",
        max_model_cost_usd=5.0,
        max_compute_cost_usd=0.0,
        max_wall_seconds=7200,
    )
    decision = lease_broker.authorize(
        lease,
        capability=Capability.WORKSPACE_WRITE,
        dossier_id="dossier_1",
        target="/worktrees/golden/src/example.py",
    )
    assert decision.allowed is True


@pytest.mark.parametrize(
    "capability",
    [
        Capability.SECRET_EXPORT,
        Capability.DATABASE_DESTRUCTIVE,
        Capability.CLOUD_PROVISION_PAID,
        Capability.PUBLIC_PUBLISH,
        Capability.EVIDENCE_DELETE_IMMUTABLE,
        Capability.PRODUCTION_DEPLOY_IRREVERSIBLE,
    ],
)
def test_frontier_lease_cannot_authorize_break_glass(capability, lease_broker) -> None:
    decision = lease_broker.authorize(
        _frontier_lease(), capability=capability, dossier_id="dossier_1"
    )
    assert decision.allowed is False
    assert decision.reason == "break_glass_required"
```

- [ ] **Step 2: Implement capability profiles and child-lease attenuation**

`frontier_autonomy` includes these capabilities:

```text
network.search
network.fetch
browser.public
workspace.read
workspace.write
code.execute
experiment.execute
service.restart.allowlisted
source.candidate.write
artifact.publish.private
system.patch.staging
system.rollback
workflow.spawn
context.request
```

`derive_child_lease(parent, requested)` must intersect every capability/path/service/network/
privacy set and take the minimum remaining cost/time. It must reject privilege amplification.

- [ ] **Step 3: Write failing syscall receipt and policy tests**

```python
def test_syscall_broker_binds_receipt_to_process_lease_and_context() -> None:
    receipt = broker.execute(
        SyscallRequest(
            request_id="request_1",
            process_id="process_1",
            context_receipt_sha256="ctx_sha",
            capability=Capability.NETWORK_SEARCH,
            operation="evidence.search",
            arguments={"query": "agent runtime"},
        )
    )
    assert receipt.status == "completed"
    assert receipt.process_id == "process_1"
    assert receipt.lease_id == "lease_1"
    assert receipt.context_receipt_sha256 == "ctx_sha"


def test_syscall_rejects_path_outside_lease() -> None:
    with pytest.raises(SyscallPolicyError, match="target_outside_lease"):
        broker.execute(_workspace_write_request(target="/etc/shadow"))
```

- [ ] **Step 4: Implement typed syscall broker**

Handlers are registered by exact operation name. Before execution the broker validates process
state, active lease, dossier scope, capability, target scope, context hash, remaining budget,
and handler registration. It writes `syscall.started` and one terminal process event. Unknown
operations fail closed.

Do not implement shell-string execution in the broker. Shell, browser, database, and service
drivers are typed handlers registered by later stages.

- [ ] **Step 5: Run autonomy/syscall tests and commit**

Run: `python3 -m pytest tests/microkernel/test_autonomy_syscalls.py -v`

Expected: all tests pass.

```bash
git add src/getinfo/microkernel/autonomy.py src/getinfo/microkernel/syscalls.py tests/microkernel/test_autonomy_syscalls.py
git commit -m "feat: govern autonomous research capabilities"
```

---

### Task 5: Supervise Existing ResearchOrchestrator Through the Microkernel

**Files:**
- Create: `src/getinfo/microkernel/runtime.py`
- Create: `src/getinfo/pipeline/microkernel_bridge.py`
- Modify: `src/getinfo/microkernel/models.py`
- Modify: `src/getinfo/microkernel/state_machine.py`
- Modify: `src/getinfo/microkernel/repository.py`
- Modify: `src/getinfo/microkernel/__init__.py`
- Modify: `src/getinfo/harness/contracts.py`
- Modify: `src/getinfo/harness/orchestrator.py`
- Create: `tests/microkernel/test_runtime_bridge.py`

**Interfaces:**
- Consumes: scheduler, repository, lease broker, a process-scoped orchestrator factory,
  `ResearchContract`, and dossier blackboard.
- Produces: `ResearchDirector` protocol with `plan(process, dossier_snapshot, capability_inventory) -> ResearchContract`.
- Produces: `OrchestratorFactory.open(...) -> OrchestrationSession`; a bare
  `ResearchOrchestrator` instance must never be shared across processes because its checkpoint
  is anchored to one contract, dossier, blackboard snapshot, program, and state directory.
- Produces: a typed `OrchestrationExecutionReceipt` whose anchors and provider/gateway usage are
  reconciled atomically and idempotently with the process and autonomy lease.
- Produces: `MicrokernelRuntime.tick(limit: int = 1) -> KernelTickResult`.
- Produces: `submit_contract_step_to_microkernel(step, context) -> BridgeSubmissionResult`.

- [ ] **Step 1: Write failing outer-process lifecycle test**

```python
def test_runtime_maps_validated_orchestrator_result_to_validated_process(runtime, repository) -> None:
    process = repository.create_process(_queued_process("process_1", score=90.0))
    result = runtime.tick(limit=1)
    stored = repository.get_process(process.id)
    assert result.executed_process_ids == (process.id,)
    assert stored.state == ProcessState.COMPLETED_VALIDATED
    assert stored.result_refs == ("orchestration:run_1",)
```

- [ ] **Step 2: Write failing recovery and truthful-block mapping tests**

```python
def test_runtime_resumes_running_process_from_checkpoint(runtime, repository) -> None:
    process = repository.create_process(
        replace(_queued_process("process_1", score=90.0), state=ProcessState.RUNNING,
                attempts=1,
                checkpoint={"orchestration_run_id": "run_existing"})
    )
    runtime.tick(limit=1)
    assert repository.get_process(process.id).attempts == 1
    assert runtime.orchestrator_calls == ["run_existing"]


def test_model_block_never_maps_to_completed(runtime_with_model_block, repository) -> None:
    process = repository.create_process(_queued_process("process_1", score=90.0))
    runtime_with_model_block.tick(limit=1)
    assert repository.get_process(process.id).state == ProcessState.BLOCKED_MODEL_UNAVAILABLE
```

- [ ] **Step 3: Implement `ResearchDirector` and runtime status mapping**

The runtime performs exactly:

```text
recover running / waiting processes before admitting new work
-> scheduler selects queued process
-> optimistic claim: queued -> waiting_for_lease
-> validate or issue a bounded lease
-> freeze a process-scoped immutable blackboard snapshot
-> ask ResearchDirector for a typed ResearchContract
-> generate deterministic attempt_id and run_id
-> persist running checkpoint and increment attempts exactly once
-> open or resume the process-scoped orchestrator session
-> verify receipt contract/context/snapshot/run anchors
-> atomically and idempotently reconcile provider/gateway cost and wall time
-> map truthful terminal status
-> persist result refs, blockers, attempts, budget, and event
```

Map existing orchestrator statuses one-to-one, including
`blocked_unknown_external_outcome`; that state must not auto-retry. Unknown statuses and anchor
mismatches become `failed_quality_gate`. Only typed deterministic failures become
`failed_retryable`; ambiguous external outcomes remain blocked for reconciliation.

Add `ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME` and legal transitions from `RUNNING` plus an
explicit, human/provider-reconciled requeue path. Do not collapse it into retryable failure.

`OrchestrationExecutionReceipt` must include at minimum run ID, process/attempt ID, contract and
blackboard anchors, frozen context receipt anchor, checkpoint digest, provider/gateway receipt
anchors, trusted model cost, trusted measured wall time, terminal status, and result refs. The
repository verifies and stores this receipt in the same transaction as terminal process state and
lease budget reconciliation; `OrchestrationResult` alone is not sufficient evidence.

The scheduler already atomically claims an interrupt while admitting its process. Stage A treats
`consumed` as `admitted/claimed`; the runtime must not perform a second interrupt consumption.

The microkernel lease must not be decorative. Harness tool execution must either flow through a
`ToolBroker -> SyscallBroker` adapter or, until such an adapter is present, the Stage A runtime
must reject tool-bearing contracts and run only model-only workflows. Model cost and wall time
must come from trusted gateway/provider receipts and monotonic measurement, never worker self-report.

For Stage A the rejection rule is mandatory: if `ResearchContract.allowed_tools` or the selected
`WorkerProgram.tool_requests` is nonempty, runtime returns `blocked_tool_unavailable` before model
execution. A later frozen-context session API plus syscall-backed tool adapter is required before
this restriction can be relaxed.

Every update uses optimistic `expected_version`. On a conflict, reload the process; if the same
attempt/run receipt is already durable, return it idempotently. Otherwise abandon the local worker
without calling the model or tool again.

- [ ] **Step 4: Implement the existing-contract compatibility bridge**

Define `MicrokernelBridgeContext` and `BridgeSubmissionResult`. Stable process identity is derived
from contract ID, step index, input digest, and dossier ID so repeated submission is idempotent.
Each submission must resolve exactly one dossier. A multi-topic step is expanded into one process
per resolved dossier; unresolved or ambiguous dossier ownership fails closed instead of selecting
an arbitrary topic.
`submit_contract_step_to_microkernel` converts only formal research step families:

```text
research_expansion.*
research_invention.*
exploration.*
daily_heavy.*
experiment.*
golden_dossier.*
```

Collector, storage, and deterministic normalization steps continue outside the cognitive kernel
and may raise interrupts. Unknown step families are returned as `not_microkernel_managed`.

Stage A exposes this as a submission bridge only; it does not yet replace synchronous contract
handlers. A report step must never treat `queued` as research completion. Later integration must
use `submit_and_wait` or split submission and rendering contracts.

Required recovery and concurrency tests include:

- two runtime instances cannot execute one process twice;
- restart reuses the same run ID and frozen blackboard snapshot;
- active recovery uses a bounded repository query for `RUNNING` and waiting states before new work;
- model unavailable never maps to completed;
- unknown external outcome never auto-retries;
- process and lease usage reconcile once even after crash/replay;
- receipt anchor mismatch fails closed;
- only validated or validated-with-gaps results receive result refs;
- tool-bearing contracts are rejected before any model/tool call in Stage A;
- duplicate bridge submission creates one process.

- [ ] **Step 5: Run bridge tests and existing orchestrator regression tests**

Run:

```bash
python3 -m pytest tests/microkernel/test_runtime_bridge.py tests/harness/test_orchestrator.py tests/harness/test_blackboard.py -v
```

Expected: all tests pass.

- [ ] **Step 6: Commit Task 5**

```bash
git add src/getinfo/microkernel/runtime.py src/getinfo/microkernel/models.py src/getinfo/microkernel/state_machine.py src/getinfo/microkernel/repository.py src/getinfo/microkernel/__init__.py src/getinfo/harness/contracts.py src/getinfo/harness/orchestrator.py src/getinfo/pipeline/microkernel_bridge.py tests/microkernel/test_runtime_bridge.py
git commit -m "feat: supervise research through microkernel"
```

---

### Task 6: Build a Complete Research OS Boot Simulation

**Files:**
- Create: `src/getinfo/microkernel/simulation.py`
- Create: `src/getinfo/microkernel/snapshot.py`
- Create: `scripts/run_research_microkernel_boot.py`
- Create: `contracts/research-microkernel-boot.yaml`
- Create: `tests/microkernel/test_boot_simulation.py`
- Create: `tests/fixtures/golden/microkernel/boot-signal.json`

**Interfaces:**
- Consumes: all Tasks 1-5 interfaces.
- Produces: `run_boot_simulation(root: Path, *, live_provider: bool = False) -> BootManifest`.
- Produces: `build_kernel_snapshot(repository) -> dict[str, object]`.
- Produces artifacts: `microkernel-boot-manifest.json`, `microkernel-process-tree.json`, `microkernel-timeline.jsonl`, `microkernel-boot-report.md`.

- [ ] **Step 1: Add the deterministic signal fixture**

The fixture is explicitly marked `simulation_only: true` and contains:

```json
{
  "signal_id": "signal_microkernel_boot_1",
  "title": "Agent runtime method reports a measurable evaluation gain",
  "dossier_id": "dossier_microkernel_boot",
  "evidence_ids": ["evidence_boot_primary", "evidence_boot_baseline"],
  "questions": [
    "Is the gain measured against the preserved baseline?",
    "Which mechanism could explain the gain?",
    "Can a one-command smoke experiment falsify the claim?"
  ],
  "simulation_only": true
}
```

- [ ] **Step 2: Write a failing full-route simulation test**

```python
def test_boot_simulation_exercises_complete_microkernel_route(tmp_path: Path) -> None:
    manifest = run_boot_simulation(tmp_path)
    assert manifest.status == "completed_validated"
    assert manifest.simulation_only is True
    assert manifest.event_types == (
        "interrupt.observed",
        "interrupt.queued",
        "process.created",
        "lease.issued",
        "process.running",
        "context.allocated",
        "director.workflow_planned",
        "child.requested",
        "child.completed_validated",
        "critic.research_gap_found",
        "research.researched_again",
        "hypothesis.proposed",
        "experiment.executed",
        "experiment.metric_evaluated",
        "artifact.reviewed",
        "system_improvement.proposed",
        "process.completed_validated",
    )
    assert manifest.child_process_count >= 2
    assert manifest.critic_revision_count >= 1
    assert manifest.experiment_decision in {"keep", "revert", "revise", "proposal"}
    assert manifest.output_paths == tuple(sorted(manifest.output_paths))
```

- [ ] **Step 3: Implement deterministic boot drivers and manifest**

The simulation uses in-memory deterministic model/tool handlers and the real repository,
state machine, scheduler, lease broker, syscall broker, context receipts, and runtime. Simulated
model output must carry `_simulation_only: true`; the production runtime must reject that flag
when `live_provider=True`.

The experiment compares two deterministic text-retrieval policies over the fixture evidence and
records an actual numeric recall metric. The system-improvement process may only create a proposal;
it cannot promote a patch in Stage A.

Anti-fake requirements:

- the simulator must route the fixture through `InterruptRouter` and scheduler admission; it may
  not write the expected event list or terminal process rows directly;
- director and worker invocations use an external non-idempotent probe counter so replay tests can
  prove that each durable request executed once rather than merely producing identical JSON;
- `critic.research_gap_found` is valid only when it creates a bounded follow-up question and either
  adds a new evidence ID through a real governed syscall or records a truthful blocked result;
- the experiment fixture locks a baseline ID and raw observations, and the test independently
  recomputes the metric instead of trusting model or driver output;
- final artifacts render from persisted process, evidence, experiment, and proposal state. Removing
  required evidence must make artifact review fail rather than silently render a prepared report;
- live mode rejects fixture, fallback, synthetic, and `_simulation_only` outputs even if their shape
  otherwise passes the deterministic quality gate.

- [ ] **Step 4: Add restart/replay determinism test**

```python
def test_boot_simulation_resumes_after_injected_restart(tmp_path: Path) -> None:
    interrupted = run_boot_simulation(tmp_path, stop_after_event="child.requested")
    assert interrupted.status == "interrupted_resumable"
    resumed = run_boot_simulation(tmp_path)
    fresh = run_boot_simulation(tmp_path / "fresh")
    assert resumed.canonical_state_sha256 == fresh.canonical_state_sha256
    assert resumed.duplicate_syscall_count == 0
    assert resumed.director_invocation_count == 1
    assert resumed.worker_invocation_count == fresh.worker_invocation_count
    assert resumed.open_reservation_count == 0
```

The canonical projection excludes wall-clock timestamps, temporary paths, and random IDs while
retaining process identity, attempt/run IDs, context digests, evidence IDs, lease scopes, syscall
request IDs, experiment inputs/results, and proposal state. Comparing raw artifact JSON is not a
determinism test.

- [ ] **Step 5: Add CLI and live-provider smoke mode**

CLI behavior:

```text
python3 scripts/run_research_microkernel_boot.py --output-root <path>
  deterministic simulation, exit 0 only on validated simulation

python3 scripts/run_research_microkernel_boot.py --output-root <path> --live-provider
  requires provider readiness, uses a real model for director and critic,
  never falls back to simulation, exits 2 with blocked_model_unavailable when unavailable
```

The CLI prints artifact paths and status, never prompts for or prints credentials.

- [ ] **Step 6: Run simulation tests and inspect artifacts**

Run:

```bash
python3 -m pytest tests/microkernel/test_boot_simulation.py -v
python3 scripts/run_research_microkernel_boot.py --output-root /tmp/getinfo-microkernel-boot
```

Expected: tests pass; CLI reports `completed_validated` and four existing output files.

- [ ] **Step 7: Commit Task 6**

```bash
git add src/getinfo/microkernel/simulation.py src/getinfo/microkernel/snapshot.py scripts/run_research_microkernel_boot.py contracts/research-microkernel-boot.yaml tests/microkernel/test_boot_simulation.py tests/fixtures/golden/microkernel/boot-signal.json
git commit -m "test: simulate a complete research OS boot"
```

---

### Task 7: Prove Scale Boundaries and Self-Evolution Safety

**Files:**
- Create: `tests/microkernel/test_scale_and_evolution.py`
- Create: `scripts/benchmark_microkernel_scheduler.py`
- Create: `docs/operations/research-microkernel-stage-a.md`

**Interfaces:**
- Consumes: repository, router, scheduler, leases, syscalls, and simulation.
- Produces: `benchmark_scheduler(interrupt_count, process_count) -> dict[str, object]`.
- Produces: operating and recovery instructions for local and VPS execution.

- [ ] **Step 1: Write failing scale-invariant tests**

```python
def test_duplicate_interrupt_storm_creates_one_interrupt(router, repository) -> None:
    for _ in range(5_000):
        router.route(_candidate("same-signal"))
    pending = repository.list_pending_interrupts(limit=10)
    assert len(pending) == 1
    assert pending[0].occurrence_count == 5_000


def test_scheduler_query_uses_state_priority_index(sqlite_connection) -> None:
    plan = sqlite_connection.execute(
        "EXPLAIN QUERY PLAN "
        "SELECT id FROM research_processes "
        "WHERE state = 'queued' "
        "ORDER BY priority_score DESC, updated_at_epoch ASC, id ASC LIMIT 1"
    ).fetchall()
    assert any(
        index_name in str(row)
        for row in plan
        for index_name in (
            "idx_research_processes_state_priority_updated",
            "idx_research_processes_state_updated_epoch",
        )
    )
```

- [ ] **Step 2: Write failing self-evolution authority tests**

```python
def test_system_improvement_can_propose_but_not_promote_under_frontier_lease(broker) -> None:
    proposal = broker.execute(_system_propose_patch_request())
    assert proposal.status == "completed"
    with pytest.raises(SyscallPolicyError, match="break_glass_required"):
        broker.execute(_production_irreversible_deploy_request())


def test_child_improvement_process_cannot_expand_parent_lease(lease_broker) -> None:
    with pytest.raises(PrivilegeAmplificationError):
        lease_broker.derive_child_lease(
            _frontier_lease(),
            requested_capabilities=(Capability.SECRET_EXPORT,),
        )
```

- [ ] **Step 3: Implement benchmark script without hard-coded wall-clock pass claims**

The benchmark defaults to `100_000` interrupts and `10_000` processes, records elapsed time,
database size, rows per second, scheduler selection latency percentiles, and dedupe ratio. It
does not fail solely on developer-machine speed. CI gates indexes and invariants; VPS acceptance
stores observed performance for regression comparison.

It also records SQLite `EXPLAIN QUERY PLAN` and, when a PostgreSQL test DSN is configured,
PostgreSQL `EXPLAIN` output. Scheduler instrumentation must prove that each tick reads only the
configured priority and oldest windows; the benchmark fails if all process rows are materialized.

- [ ] **Step 4: Write operating document**

Document exact commands for:

- SQLite deterministic boot;
- live-provider local boot;
- VPS live-provider boot using the protected environment file;
- process snapshot inspection;
- pause/resume and checkpoint replay;
- break-glass lease approval and expiry;
- benchmark and storage inspection;
- backup/restore of the five microkernel tables and event stream;
- expected Stage A limitation: proposals exist, but automatic benchmarked promotion remains Stage F.

- [ ] **Step 5: Run Stage A focused suite**

Run:

```bash
python3 -m pytest tests/microkernel tests/harness/test_orchestrator.py tests/harness/test_blackboard.py tests/test_dossier_schema.py -v
```

Expected: all tests pass.

- [ ] **Step 6: Run the existing worker-receipt regression explicitly**

Run:

```bash
python3 -m pytest -q tests/test_agent_quality_loop.py::test_semantic_dispatch_resumes_verified_worker_output_across_process_runs
```

Expected: pass. If it still fails, Stage A cannot be declared complete because process recovery
would duplicate AI work; fix it under systematic debugging before proceeding.

- [ ] **Step 7: Commit Task 7**

```bash
git add tests/microkernel/test_scale_and_evolution.py scripts/benchmark_microkernel_scheduler.py docs/operations/research-microkernel-stage-a.md
git commit -m "test: verify microkernel scale and evolution safety"
```

---

### Task 8: Run the Stage A Golden Gate and Record the Next Kernel Stage

**Files:**
- Modify: `docs/operations/research-microkernel-stage-a.md`
- Create: `artifacts` only at runtime and keep ignored by Git.

**Interfaces:**
- Consumes: all Stage A implementation and tests.
- Produces: one deterministic boot package, one live-provider boot receipt or truthful model block, benchmark observation, test log, and Stage A acceptance summary.

- [ ] **Step 1: Run `git diff --check` and focused tests**

```bash
git diff --check
python3 -m pytest tests/microkernel tests/harness/test_orchestrator.py tests/harness/test_blackboard.py tests/test_dossier_schema.py tests/test_agent_quality_loop.py -q
```

Expected: no whitespace errors and all selected tests pass.

- [ ] **Step 2: Run deterministic boot twice and compare canonical hashes**

```bash
python3 scripts/run_research_microkernel_boot.py --output-root artifacts/microkernel/boot-a
python3 scripts/run_research_microkernel_boot.py --output-root artifacts/microkernel/boot-b
```

Expected: both complete and report the same `canonical_state_sha256`.

- [ ] **Step 3: Run live-provider boot where credentials are already configured**

```bash
python3 scripts/run_research_microkernel_boot.py --output-root artifacts/microkernel/live --live-provider
```

Expected: either `completed_validated` with real model receipts, or exit 2 with the exact truthful
provider blocker. A fallback or simulation result is a failure.

- [ ] **Step 4: Run scheduler benchmark and preserve the observation**

```bash
python3 scripts/benchmark_microkernel_scheduler.py --output artifacts/microkernel/scheduler-benchmark.json
```

Expected: valid JSON with requested/unique counts, dedupe ratio, DB size, and latency percentiles.

- [ ] **Step 5: Record Stage A acceptance and Stage B entry conditions**

The document must include observed commands, result counts, exact blockers, artifact paths, and
whether these Stage B prerequisites hold:

```text
durable process registry
interrupt dedupe
priority scheduler
autonomy lease enforcement
governed syscall receipts
orchestrator compatibility
restart-safe boot simulation
worker receipt resume regression fixed
```

- [ ] **Step 6: Commit the acceptance record**

```bash
git add docs/operations/research-microkernel-stage-a.md
git commit -m "docs: record research microkernel stage a acceptance"
```

---

## Stage A Completion Definition

Stage A is complete only when:

- all eight tasks have clean task-level reviews;
- the full Stage A focused suite passes;
- deterministic boot is replay-identical and restart-safe;
- live provider execution succeeds or reports a truthful model blocker;
- worker receipts resume without duplicate calls;
- frontier autonomy and break-glass boundaries are demonstrated by tests;
- one numeric experiment result and one non-promoted system-improvement proposal appear in the boot package;
- no pre-existing worktree changes were reverted or silently included in task commits.

After Stage A, create separate implementation plans in this order:

```text
Stage B  Cognitive Runtime and AI Research Director
Stage C  Action Runtime and Real Experiment Execution
Stage D  Live Golden Dossier End-to-End
Stage E  Control Console and ChatGPT Work MCP/App Bridge
Stage F  Benchmarked Self-Evolution and Broad Pipeline Migration
```

The Stage A schema and interfaces intentionally support these later stages. Their completion must
still be demonstrated independently; architectural accommodation is not an implementation claim.
