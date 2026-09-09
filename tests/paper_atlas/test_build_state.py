from __future__ import annotations

import importlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest


def state_module():
    try:
        return importlib.import_module("getinfo.paper_atlas.build_state")
    except ModuleNotFoundError as exc:
        pytest.fail(f"Task 4 build state machine is missing: {exc}")


def test_every_noncompleted_status_has_explicit_transition() -> None:
    state = state_module()
    build = state.new_build_state(
        build_id="build-1",
        request_sha256="a" * 64,
        dependency_sha256="b" * 64,
        policy_sha256="c" * 64,
        frontier=state.BlackboardFrontier(sequence_no=4, snapshot_sha256="d" * 64),
        now_utc=datetime(2026, 7, 27, tzinfo=UTC),
    )
    for status in ("needs_more_context", "blocked_missing_evidence"):
        blocked = state.reduce_build_event(
            build,
            state.OperationNeedsResearch(
                operation_key="paper_walkthrough",
                output_status=status,
                gap_sha256s=("e" * 64,),
            ),
        )
        assert blocked.next_operation_index == 0
        assert blocked.lifecycle in {"waiting_investigation", "retryable_blocked"}


def test_critic_reject_is_monotonic_and_cannot_persist_artifact() -> None:
    state = state_module()
    build = state.new_build_state(
        build_id="build-critic",
        request_sha256="a" * 64,
        dependency_sha256="b" * 64,
        policy_sha256="c" * 64,
        frontier=state.BlackboardFrontier(sequence_no=1, snapshot_sha256="d" * 64),
        now_utc=datetime(2026, 7, 27, tzinfo=UTC),
    )
    rejected = state.reduce_build_event(
        build,
        state.OperationRejected(
            operation_key="skeptical_critique",
            blocker_code="critic_rejected",
        ),
    )
    assert rejected.lifecycle == "terminal_failed"
    with pytest.raises(state.InvalidBuildTransition):
        state.reduce_build_event(
            rejected,
            state.ArtifactPersistPrepared(projection_sha256="e" * 64),
        )


def test_resume_after_monotonic_epoch_reset_preserves_remaining_budget() -> None:
    state = state_module()
    now = datetime(2026, 7, 27, tzinfo=UTC)
    ledger = state.DurationLedger(
        consumed_seconds=Decimal("37.5"),
        segments=(),
        outstanding_reservations=(),
        last_checkpoint_at_utc=now,
    )
    assert state.remaining_wall_seconds(ledger, Decimal("120")) == Decimal("82.5")
    resumed = state.reconstruct_runtime_deadline(
        ledger,
        max_wall_seconds=Decimal("120"),
        now_monotonic=3.0,
        now_utc=now + timedelta(days=2),
    )
    assert resumed == pytest.approx(85.5)
    assert "deadline_monotonic" not in ledger.model_dump(mode="json")
