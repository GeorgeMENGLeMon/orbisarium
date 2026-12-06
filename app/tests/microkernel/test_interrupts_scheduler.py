from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from getinfo.microkernel.interrupts import InterruptCandidate, InterruptRouter
from getinfo.microkernel.models import (
    AutonomyLease,
    InterruptState,
    LeaseState,
    PriorityVector,
    ProcessBudget,
    ProcessState,
    ResearchProcess,
)
from getinfo.microkernel.repository import (
    ProcessNotFound,
    SQLMicrokernelRepository,
)
from getinfo.microkernel.scheduler import (
    InterruptAdmissionError,
    ResearchScheduler,
    SchedulerPolicy,
)
from getinfo.storage.migration_runner import apply_migrations


NOW = "2026-07-18T12:00:00Z"


def _priority(score: float) -> PriorityVector:
    return PriorityVector(
        expected_information_gain=score / 100.0,
        personal_research_relevance=1.0,
        scientific_or_strategic_impact=1.0,
        urgency=1.0,
        evidence_gap_value=1.0,
        expected_cost_and_risk=1.0,
    )


def _process(
    process_id: str,
    *,
    score: float = 50.0,
    state: ProcessState = ProcessState.QUEUED,
    updated_at: str = "2026-07-18T11:00:00Z",
    dependencies: tuple[str, ...] = (),
    deadline: str | None = None,
    autonomy_lease_id: str | None = None,
    checkpoint: dict[str, Any] | None = None,
    raw: dict[str, Any] | None = None,
    budget: ProcessBudget | None = None,
) -> ResearchProcess:
    return ResearchProcess.create(
        process_id=process_id,
        dossier_id="dossier_1",
        process_type="deep_research",
        objective=f"Research {process_id}",
        priority=_priority(score),
        budget=budget
        or ProcessBudget(
            max_model_cost_usd=10.0,
            max_compute_cost_usd=10.0,
            max_wall_seconds=3600,
        ),
        state=state,
        dependencies=dependencies,
        deadline=deadline,
        autonomy_lease_id=autonomy_lease_id,
        checkpoint=checkpoint or {},
        raw=raw or {},
        created_at=updated_at,
        updated_at=updated_at,
    )


def _lease(
    lease_id: str,
    *,
    state: LeaseState = LeaseState.ACTIVE,
    expires_at: str = "2026-07-18T13:00:00Z",
) -> AutonomyLease:
    return AutonomyLease(
        id=lease_id,
        principal="research_director",
        purpose="Execute one research process",
        state=state,
        dossier_ids=("dossier_1",),
        allowed_capabilities=("search_public",),
        allowed_paths=(),
        allowed_services=("search",),
        allowed_network_scopes=("public",),
        privacy_scopes=("public",),
        max_model_cost_usd=10.0,
        max_compute_cost_usd=10.0,
        max_wall_seconds=3600,
        rollback_anchor=None,
        public_side_effects=False,
        issued_at="2026-07-18T10:00:00Z",
        expires_at=expires_at,
    )


@pytest.fixture
def connection() -> sqlite3.Connection:
    value = sqlite3.connect(":memory:")
    value.row_factory = sqlite3.Row
    value.execute("PRAGMA foreign_keys = ON")
    apply_migrations(value)
    try:
        yield value
    finally:
        value.close()


@pytest.fixture
def repository(connection: sqlite3.Connection) -> SQLMicrokernelRepository:
    return SQLMicrokernelRepository(connection, dialect="sqlite")


def test_router_dedupes_equivalent_evidence_order(
    repository: SQLMicrokernelRepository,
) -> None:
    router = InterruptRouter(repository, now=lambda: NOW)
    first = router.route(
        InterruptCandidate(
            interrupt_type="high_value_signal",
            source_ref="signal_42",
            dossier_id="dossier_1",
            priority=_priority(80.0),
            payload={"evidence_ids": ["evidence_2", "evidence_1", "evidence_2"]},
        )
    )
    second = router.route(
        InterruptCandidate(
            interrupt_type="high_value_signal",
            source_ref="signal_42",
            dossier_id="dossier_1",
            priority=_priority(80.0),
            payload={"evidence_ids": ["evidence_1", "evidence_2"]},
        )
    )

    expected_key = hashlib.sha256(
        json.dumps(
            [
                "high_value_signal",
                "signal_42",
                "dossier_1",
                ["evidence_1", "evidence_2"],
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    assert first.interrupt.id == second.interrupt.id
    assert second.interrupt.dedupe_key == expected_key
    assert second.interrupt.occurrence_count == 2
    assert second.interrupt.payload["evidence_ids"] == (
        "evidence_1",
        "evidence_2",
    )
    assert len(repository.list_pending_interrupts(limit=10)) == 1


def test_router_resolves_missing_dossier_and_queues_interrupt(
    repository: SQLMicrokernelRepository,
) -> None:
    seen: list[dict[str, Any]] = []

    def resolve(payload: dict[str, Any]) -> str | None:
        seen.append(payload)
        return "dossier_1"

    result = InterruptRouter(
        repository,
        resolve_dossier=resolve,
        now=lambda: NOW,
    ).route(
        InterruptCandidate(
            interrupt_type="paper_signal",
            source_ref="paper_1",
            dossier_id=None,
            priority=_priority(70.0),
            payload={"evidence_ids": ["paper_evidence_1"]},
        )
    )

    assert seen == [{"evidence_ids": ["paper_evidence_1"]}]
    assert result.interrupt.dossier_id == "dossier_1"
    assert result.interrupt.state is InterruptState.QUEUED
    assert result.resolution == "resolved"


def test_router_persists_unresolved_candidate_without_fabricating_process(
    repository: SQLMicrokernelRepository,
) -> None:
    result = InterruptRouter(
        repository,
        resolve_dossier=lambda _payload: None,
        now=lambda: NOW,
    ).route(
        InterruptCandidate(
            interrupt_type="unknown_signal",
            source_ref="unknown_1",
            dossier_id=None,
            priority=_priority(60.0),
            payload={"evidence_ids": []},
        )
    )

    assert result.interrupt.dossier_id is None
    assert result.interrupt.state is InterruptState.CANDIDATE
    assert result.resolution == "unresolved"
    assert repository.list_runnable_processes(limit=10) == []


def test_scheduler_selects_highest_effective_priority(
    repository: SQLMicrokernelRepository,
) -> None:
    repository.create_process(_process("low", score=30.0))
    high = repository.create_process(_process("high", score=88.0))

    decision = ResearchScheduler(repository).next_process(now=NOW)

    assert decision.process == high
    assert decision.score is not None
    assert decision.score.base_priority == 88.0


def test_starvation_bonus_eventually_promotes_old_process(
    repository: SQLMicrokernelRepository,
) -> None:
    old = repository.create_process(
        _process("old", score=45.0, updated_at="2026-07-10T00:00:00Z")
    )
    repository.create_process(
        _process("new", score=55.0, updated_at="2026-07-18T11:00:00Z")
    )

    decision = ResearchScheduler(repository).next_process(now=NOW)

    assert decision.process == old
    assert decision.score is not None
    assert decision.score.age_bonus == 20.0
    assert decision.score.effective_score == 65.0


def test_user_bonus_requires_literal_true(
    repository: SQLMicrokernelRepository,
) -> None:
    requested = repository.create_process(
        _process("requested", score=50.0, raw={"requested_by_user": True})
    )
    repository.create_process(
        _process("string_flag", score=55.0, raw={"requested_by_user": "true"})
    )

    decision = ResearchScheduler(repository).next_process(now=NOW)

    assert decision.process == requested
    assert decision.score is not None
    assert decision.score.user_bonus == 10.0


def test_scheduler_uses_stable_updated_at_then_id_tiebreak(
    repository: SQLMicrokernelRepository,
) -> None:
    repository.create_process(
        _process("z_old", updated_at="2026-07-18T10:00:00Z")
    )
    old_a = repository.create_process(
        _process("a_old", updated_at="2026-07-18T10:00:00Z")
    )
    repository.create_process(
        _process("new", updated_at="2026-07-18T11:00:00Z")
    )

    assert ResearchScheduler(repository).next_process(now=NOW).process == old_a


def test_future_deadline_is_runnable_but_expired_deadline_is_not(
    repository: SQLMicrokernelRepository,
) -> None:
    future = repository.create_process(
        _process("future", score=60.0, deadline="2026-07-18T12:00:01Z")
    )
    repository.create_process(
        _process("expired", score=99.0, deadline="2026-07-18T12:00:00Z")
    )

    decision = ResearchScheduler(repository).next_process(now=NOW)

    assert decision.process == future
    assert decision.exclusions["expired"] == ("deadline_expired",)


def test_dependencies_must_exist_and_be_completed_validated(
    repository: SQLMicrokernelRepository,
) -> None:
    dependency = repository.create_process(
        _process("dependency", state=ProcessState.RUNNING)
    )
    repository.create_process(
        _process("blocked", score=90.0, dependencies=(dependency.id, "missing"))
    )
    eligible = repository.create_process(_process("eligible", score=40.0))

    first = ResearchScheduler(repository).next_process(now=NOW)
    assert first.process == eligible
    assert first.exclusions["blocked"] == (
        "dependency_not_validated:dependency",
        "dependency_missing:missing",
    )

    validated = replace(
        dependency,
        state=ProcessState.COMPLETED_VALIDATED,
        updated_at="2026-07-18T11:30:00Z",
    )
    repository.update_process(validated, expected_version=dependency.version)
    still_blocked = ResearchScheduler(repository).next_process(now=NOW)
    assert still_blocked.process == eligible
    assert still_blocked.exclusions["blocked"] == ("dependency_missing:missing",)


@pytest.mark.parametrize(
    ("lease", "expected_reason"),
    [
        (None, "lease_missing:lease_missing"),
        (_lease("lease_expired", expires_at=NOW), "lease_expired:lease_expired"),
        (
            _lease("lease_revoked", state=LeaseState.REVOKED),
            "lease_not_active:lease_revoked",
        ),
    ],
)
def test_attached_lease_must_exist_be_active_and_unexpired(
    repository: SQLMicrokernelRepository,
    lease: AutonomyLease | None,
    expected_reason: str,
) -> None:
    lease_id = lease.id if lease is not None else "lease_missing"
    if lease is not None:
        repository.create_lease(lease)
    repository.create_process(
        _process("leased", score=90.0, autonomy_lease_id=lease_id)
    )

    decision = ResearchScheduler(repository).next_process(now=NOW)

    assert decision.process is None
    assert decision.exclusions["leased"] == (expected_reason,)


def test_active_attached_lease_is_runnable(
    repository: SQLMicrokernelRepository,
) -> None:
    repository.create_lease(_lease("lease_active"))
    process = repository.create_process(
        _process("leased", autonomy_lease_id="lease_active")
    )

    assert ResearchScheduler(repository).next_process(now=NOW).process == process


def test_budget_usage_is_strict_and_caps_are_inclusive(
    repository: SQLMicrokernelRepository,
) -> None:
    repository.create_process(
        _process(
            "at_cap",
            score=99.0,
            checkpoint={
                "budget_usage": {
                    "model_cost_usd": 10.0,
                    "compute_cost_usd": 0.0,
                    "wall_seconds": 1,
                }
            },
        )
    )
    repository.create_process(
        _process(
            "malformed",
            score=98.0,
            checkpoint={"budget_usage": {"model_cost_usd": "free"}},
        )
    )
    absent = repository.create_process(_process("absent", score=20.0))

    decision = ResearchScheduler(repository).next_process(now=NOW)

    assert decision.process == absent
    assert decision.exclusions["at_cap"] == ("budget_exhausted:model_cost_usd",)
    assert decision.exclusions["malformed"] == ("malformed_budget_usage",)


@pytest.mark.parametrize(
    ("usage_field", "positive_usage"),
    [
        ("model_cost_usd", 0.01),
        ("compute_cost_usd", 0.01),
    ],
)
def test_zero_cost_cap_allows_zero_usage_but_exhausts_positive_usage(
    repository: SQLMicrokernelRepository,
    usage_field: str,
    positive_usage: float,
) -> None:
    zero = repository.create_process(
        _process(
            f"zero_{usage_field}",
            budget=ProcessBudget(
                max_model_cost_usd=0.0,
                max_compute_cost_usd=0.0,
                max_wall_seconds=3600,
            ),
            checkpoint={
                "budget_usage": {
                    "model_cost_usd": 0.0,
                    "compute_cost_usd": 0.0,
                    "wall_seconds": 0,
                }
            },
        )
    )
    usage = {
        "model_cost_usd": 0.0,
        "compute_cost_usd": 0.0,
        "wall_seconds": 0,
    }
    usage[usage_field] = positive_usage
    repository.create_process(
        _process(
            f"positive_{usage_field}",
            score=99.0,
            budget=ProcessBudget(
                max_model_cost_usd=0.0,
                max_compute_cost_usd=0.0,
                max_wall_seconds=3600,
            ),
            checkpoint={"budget_usage": usage},
        )
    )

    decision = ResearchScheduler(repository).next_process(now=NOW)

    assert decision.process == zero
    assert decision.exclusions[f"positive_{usage_field}"] == (
        f"budget_exhausted:{usage_field}",
    )


@pytest.mark.parametrize(
    "usage_field",
    ["model_cost_usd", "compute_cost_usd"],
)
def test_positive_cost_cap_is_exhausted_at_equality(
    repository: SQLMicrokernelRepository,
    usage_field: str,
) -> None:
    usage = {
        "model_cost_usd": 0.0,
        "compute_cost_usd": 0.0,
        "wall_seconds": 0,
    }
    usage[usage_field] = 2.0
    repository.create_process(
        _process(
            f"equal_{usage_field}",
            budget=ProcessBudget(
                max_model_cost_usd=2.0,
                max_compute_cost_usd=2.0,
                max_wall_seconds=3600,
            ),
            checkpoint={"budget_usage": usage},
        )
    )

    decision = ResearchScheduler(repository).next_process(now=NOW)

    assert decision.process is None
    assert decision.exclusions[f"equal_{usage_field}"] == (
        f"budget_exhausted:{usage_field}",
    )


def test_bounded_union_includes_old_low_base_process_beyond_priority_window(
    repository: SQLMicrokernelRepository,
) -> None:
    old = repository.create_process(
        _process("old_low", score=57.0, updated_at="2026-07-15T13:00:00Z")
    )
    for index in range(8):
        repository.create_process(
            _process(
                f"new_high_{index}",
                score=60.0 + index,
                updated_at=f"2026-07-18T11:0{index}:00Z",
            )
        )

    decision = ResearchScheduler(
        repository,
        policy=SchedulerPolicy(fetch_limit=3),
    ).next_process(now=NOW)

    assert decision.process == old
    assert decision.window_semantics == "bounded_union:priority+oldest"
    assert decision.evaluated_count <= 6


@pytest.mark.parametrize(
    "value",
    [0.0, -1.0, math.inf, math.nan, True, "72"],
)
def test_starvation_force_hours_requires_finite_positive_number(value: Any) -> None:
    with pytest.raises(
        ValueError,
        match="starvation_force_hours must be a finite positive number",
    ):
        SchedulerPolicy(starvation_force_hours=value)


def test_forced_service_selects_threshold_crossed_work_despite_score_100_backlog(
    repository: SQLMicrokernelRepository,
) -> None:
    assert SchedulerPolicy().starvation_force_hours == 72.0
    old = repository.create_process(
        _process(
            "old_low",
            score=5.0,
            updated_at="2026-07-15T12:00:00Z",
        )
    )
    for index in range(12):
        repository.create_process(
            _process(
                f"score_100_arrival_{index:02d}",
                score=100.0,
                updated_at=f"2026-07-18T11:{index:02d}:00Z",
            )
        )

    scheduler = ResearchScheduler(
        repository,
        policy=SchedulerPolicy(fetch_limit=2),
    )
    before_threshold = scheduler.next_process(now="2026-07-18T11:59:59Z")
    decision = scheduler.next_process(now=NOW)

    assert before_threshold.process is not None
    assert before_threshold.process.id.startswith("score_100_arrival_")
    assert before_threshold.forced_service_selected is False
    assert decision.process == old
    assert decision.forced_service_selected is True
    assert decision.selection_lane == "forced_service"
    assert decision.selection_reason == (
        "oldest_eligible_process_reached_starvation_threshold"
    )
    assert decision.score is not None
    assert decision.score.starvation_threshold_reached is True
    assert decision.score.forced_service is True
    assert decision.score.forced_service_reason == (
        "waiting_hours_reached_72_hour_threshold"
    )


def test_forced_service_ties_use_effective_score_then_process_id(
    repository: SQLMicrokernelRepository,
) -> None:
    updated_at = "2026-07-15T00:00:00Z"
    repository.create_process(_process("low", score=20.0, updated_at=updated_at))
    repository.create_process(_process("z_high", score=60.0, updated_at=updated_at))
    expected = repository.create_process(
        _process("a_high", score=60.0, updated_at=updated_at)
    )

    decision = ResearchScheduler(
        repository,
        policy=SchedulerPolicy(fetch_limit=1),
    ).next_process(now=NOW)

    assert decision.process == expected
    assert [score.process_id for score in decision.ranked_scores] == [
        "a_high",
        "z_high",
        "low",
    ]


def test_forced_service_scan_skips_ineligible_old_rows_across_pages(
    repository: SQLMicrokernelRepository,
) -> None:
    repository.create_process(
        _process(
            "malformed_oldest",
            score=99.0,
            updated_at="2026-07-14T00:00:00Z",
            checkpoint={"budget_usage": {"model_cost_usd": "invalid"}},
        )
    )
    repository.create_process(
        _process(
            "unresolved_old",
            score=99.0,
            updated_at="2026-07-14T01:00:00Z",
            dependencies=("missing_dependency",),
        )
    )
    expected = repository.create_process(
        _process(
            "eligible_old",
            score=1.0,
            updated_at="2026-07-14T02:00:00Z",
        )
    )
    repository.create_process(
        _process("new_high", score=100.0, updated_at="2026-07-18T11:00:00Z")
    )

    decision = ResearchScheduler(
        repository,
        policy=SchedulerPolicy(fetch_limit=1),
    ).next_process(now=NOW)

    assert decision.process == expected
    assert decision.exclusions["malformed_oldest"] == ("malformed_budget_usage",)
    assert decision.exclusions["unresolved_old"] == (
        "dependency_missing:missing_dependency",
    )
    assert decision.evaluated_count == 3


def test_below_starvation_threshold_uses_normal_effective_score_lane(
    repository: SQLMicrokernelRepository,
) -> None:
    repository.create_process(
        _process("almost_old", score=10.0, updated_at="2026-07-15T12:00:01Z")
    )
    expected = repository.create_process(
        _process("new_high", score=100.0, updated_at="2026-07-18T11:00:00Z")
    )

    decision = ResearchScheduler(repository).next_process(now=NOW)

    assert decision.process == expected
    assert decision.forced_service_selected is False
    assert decision.selection_lane == "normal"
    assert decision.score is not None
    assert decision.score.forced_service is False


def test_scheduler_orders_plus_fourteen_offset_by_chronological_epoch(
    repository: SQLMicrokernelRepository,
) -> None:
    chronologically_old = repository.create_process(
        _process(
            "plus_fourteen_old",
            score=50.0,
            updated_at="2026-07-18T00:30:00+14:00",
        )
    )
    repository.create_process(
        _process("later_z", score=50.0, updated_at="2026-07-17T23:00:00Z")
    )

    decision = ResearchScheduler(
        repository,
        policy=SchedulerPolicy(fetch_limit=1, starvation_force_hours=1000.0),
    ).next_process(now=NOW)

    assert decision.process == chronologically_old


def test_plus_fourteen_offset_is_included_at_forced_service_cutoff(
    repository: SQLMicrokernelRepository,
) -> None:
    threshold_crossed = repository.create_process(
        _process(
            "plus_fourteen_threshold",
            score=1.0,
            updated_at="2026-07-16T02:00:00+14:00",
        )
    )
    repository.create_process(
        _process("new_high", score=100.0, updated_at="2026-07-18T11:00:00Z")
    )

    decision = ResearchScheduler(
        repository,
        policy=SchedulerPolicy(fetch_limit=1),
    ).next_process(now=NOW)

    assert decision.process == threshold_crossed
    assert decision.forced_service_selected is True


def test_negative_offset_after_cutoff_does_not_enter_forced_service(
    repository: SQLMicrokernelRepository,
) -> None:
    repository.create_process(
        _process(
            "negative_offset_too_new",
            score=1.0,
            updated_at="2026-07-15T00:00:01-12:00",
        )
    )
    expected = repository.create_process(
        _process("new_high", score=100.0, updated_at="2026-07-18T11:00:00Z")
    )

    decision = ResearchScheduler(
        repository,
        policy=SchedulerPolicy(fetch_limit=1),
    ).next_process(now=NOW)

    assert decision.process == expected
    assert decision.forced_service_selected is False


def test_starvation_threshold_does_not_force_mid_run_preemption() -> None:
    scheduler = ResearchScheduler(repository=None)
    running = _process("running", score=60.0, state=ProcessState.RUNNING)
    old_candidate = _process(
        "old_candidate",
        score=40.0,
        updated_at="2026-07-14T00:00:00Z",
    )

    decision = scheduler.preemption_decision(running, old_candidate, now=NOW)

    assert decision.should_preempt is False
    assert decision.candidate_score is not None
    assert decision.candidate_score.starvation_threshold_reached is True
    assert decision.candidate_score.forced_service is False


@pytest.mark.parametrize(
    ("case", "expected_reason"),
    [
        ("expired_deadline", "deadline_expired"),
        ("missing_dependency", "dependency_missing:missing_dependency"),
        ("nonvalidated_dependency", "dependency_not_validated:dependency"),
        ("missing_lease", "lease_missing:missing_lease"),
        ("expired_lease", "lease_expired:expired_lease"),
        ("exhausted_budget", "budget_exhausted:model_cost_usd"),
        ("malformed_budget", "malformed_budget_usage"),
    ],
)
def test_preemption_rejects_candidate_that_is_not_runnable(
    repository: SQLMicrokernelRepository,
    case: str,
    expected_reason: str,
) -> None:
    running = _process("running", score=10.0, state=ProcessState.RUNNING)
    values: dict[str, Any] = {"score": 99.0}
    if case == "expired_deadline":
        values["deadline"] = NOW
    elif case == "missing_dependency":
        values["dependencies"] = ("missing_dependency",)
    elif case == "nonvalidated_dependency":
        repository.create_process(_process("dependency", state=ProcessState.QUEUED))
        values["dependencies"] = ("dependency",)
    elif case == "missing_lease":
        values["autonomy_lease_id"] = "missing_lease"
    elif case == "expired_lease":
        repository.create_lease(_lease("expired_lease", expires_at=NOW))
        values["autonomy_lease_id"] = "expired_lease"
    elif case == "exhausted_budget":
        values["checkpoint"] = {
            "budget_usage": {
                "model_cost_usd": 10.0,
                "compute_cost_usd": 0.0,
                "wall_seconds": 0,
            }
        }
    elif case == "malformed_budget":
        values["checkpoint"] = {"budget_usage": {"model_cost_usd": "invalid"}}
    candidate = _process("candidate", **values)

    decision = ResearchScheduler(repository).preemption_decision(
        running,
        candidate,
        now=NOW,
    )

    assert decision.should_preempt is False
    assert decision.reason == "candidate_not_runnable"
    assert decision.candidate_exclusions == (expected_reason,)


def test_admit_interrupt_is_atomic_and_idempotent(
    repository: SQLMicrokernelRepository,
) -> None:
    routed = InterruptRouter(repository, now=lambda: NOW).route(
        InterruptCandidate(
            interrupt_type="high_value_signal",
            source_ref="signal_42",
            dossier_id="dossier_1",
            priority=_priority(80.0),
            payload={"evidence_ids": ["evidence_1"]},
        )
    )
    scheduler = ResearchScheduler(repository)

    first = scheduler.admit_interrupt(routed.interrupt.id)
    second = scheduler.admit_interrupt(routed.interrupt.id)

    assert first == second
    assert first.process.state is ProcessState.QUEUED
    assert first.interrupt.state is InterruptState.CONSUMED
    assert first.interrupt.consumed_by_process_id == first.process.id
    assert len(repository.list_events(first.process.id)) == 1


def test_unresolved_interrupt_cannot_be_admitted(
    repository: SQLMicrokernelRepository,
) -> None:
    routed = InterruptRouter(
        repository,
        resolve_dossier=lambda _payload: None,
        now=lambda: NOW,
    ).route(
        InterruptCandidate(
            interrupt_type="unknown",
            source_ref="unknown_1",
            dossier_id=None,
            priority=_priority(50.0),
            payload={},
        )
    )

    with pytest.raises(InterruptAdmissionError, match="unresolved dossier"):
        ResearchScheduler(repository).admit_interrupt(routed.interrupt.id)

    assert repository.get_interrupt(routed.interrupt.id).state is InterruptState.CANDIDATE
    assert repository.list_runnable_processes(limit=10) == []


def test_admission_failure_rolls_back_process_and_interrupt(
    repository: SQLMicrokernelRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    routed = InterruptRouter(repository, now=lambda: NOW).route(
        InterruptCandidate(
            interrupt_type="high_value_signal",
            source_ref="signal_rollback",
            dossier_id="dossier_1",
            priority=_priority(80.0),
            payload={},
        )
    )
    expected_process_id = f"process_{routed.interrupt.id}"

    def fail_event(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("event write failed")

    monkeypatch.setattr(repository, "_append_event_in_transaction", fail_event)
    with pytest.raises(RuntimeError, match="event write failed"):
        ResearchScheduler(repository).admit_interrupt(routed.interrupt.id)

    with pytest.raises(ProcessNotFound):
        repository.get_process(expected_process_id)
    assert repository.get_interrupt(routed.interrupt.id).state is InterruptState.QUEUED
    assert repository.get_interrupt(routed.interrupt.id).consumed_by_process_id is None


def test_concurrent_admission_returns_one_durable_process_and_event(tmp_path: Path) -> None:
    database = tmp_path / "concurrent-admission.sqlite"
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        apply_migrations(connection)
        repository = SQLMicrokernelRepository(connection, dialect="sqlite")
        interrupt = InterruptRouter(repository, now=lambda: NOW).route(
            InterruptCandidate(
                interrupt_type="high_value_signal",
                source_ref="race_signal",
                dossier_id="dossier_1",
                priority=_priority(80.0),
                payload={"evidence_ids": ["evidence_1"]},
            )
        ).interrupt

    barrier = threading.Barrier(2)

    def admit() -> tuple[str, str]:
        connection = sqlite3.connect(database, timeout=10.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        try:
            scheduler = ResearchScheduler(
                SQLMicrokernelRepository(connection, dialect="sqlite"),
                now=lambda: NOW,
            )
            barrier.wait(timeout=5)
            result = scheduler.admit_interrupt(interrupt.id)
            return result.interrupt.id, result.process.id
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _index: admit(), range(2)))

    assert results[0] == results[1]
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        repository = SQLMicrokernelRepository(connection, dialect="sqlite")
        stored_interrupt = repository.get_interrupt(interrupt.id)
        process_id = results[0][1]
        assert stored_interrupt.state is InterruptState.CONSUMED
        assert stored_interrupt.consumed_by_process_id == process_id
        assert repository.get_process(process_id).id == process_id
        assert len(repository.list_events(process_id)) == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM research_processes"
        ).fetchone()[0] == 1


def test_preemption_requires_running_and_queued_states_and_strict_margin() -> None:
    scheduler = ResearchScheduler(
        repository=None,
        policy=SchedulerPolicy(preemption_margin=15.0),
    )
    running = _process("running", score=60.0, state=ProcessState.RUNNING)
    at_margin = _process("at_margin", score=75.0)
    above_margin = _process("above_margin", score=76.0)

    assert scheduler.preemption_decision(running, at_margin, now=NOW).should_preempt is False
    assert scheduler.preemption_decision(running, above_margin, now=NOW).should_preempt is True
    invalid_running = scheduler.preemption_decision(
        replace(running, state=ProcessState.COMPLETED_VALIDATED),
        above_margin,
        now=NOW,
    )
    invalid_candidate = scheduler.preemption_decision(
        running,
        replace(above_margin, state=ProcessState.RUNNING),
        now=NOW,
    )
    assert invalid_running.should_preempt is False
    assert invalid_running.reason == "running_process_not_running"
    assert invalid_candidate.should_preempt is False
    assert invalid_candidate.reason == "candidate_process_not_queued"
