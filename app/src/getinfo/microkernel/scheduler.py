from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from math import isfinite
from types import MappingProxyType
from typing import Any

from getinfo.microkernel.models import (
    InterruptState,
    LeaseState,
    ProcessBudget,
    ProcessState,
    ResearchInterrupt,
    ResearchProcess,
)
from getinfo.microkernel.repository import (
    InterruptAdmissionConflict,
    LeaseNotFound,
    ProcessNotFound,
    QueuedProcessRecord,
    SQLMicrokernelRepository,
)
from getinfo.utils import utc_now


class InterruptAdmissionError(RuntimeError):
    pass


@dataclass(frozen=True)
class SchedulerPolicy:
    preemption_margin: float = 15.0
    user_requested_bonus: float = 10.0
    max_age_bonus: float = 20.0
    age_bonus_hours: float = 6.0
    starvation_force_hours: float = 72.0
    fetch_limit: int = 1000
    default_process_budget: ProcessBudget = field(
        default_factory=lambda: ProcessBudget(
            max_model_cost_usd=20.0,
            max_compute_cost_usd=5.0,
            max_wall_seconds=14_400,
        )
    )

    def __post_init__(self) -> None:
        for name in (
            "preemption_margin",
            "user_requested_bonus",
            "max_age_bonus",
            "age_bonus_hours",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be a finite nonnegative number")
            if not isfinite(float(value)) or float(value) < 0.0:
                raise ValueError(f"{name} must be a finite nonnegative number")
        if self.age_bonus_hours <= 0.0:
            raise ValueError("age_bonus_hours must be greater than zero")
        if (
            isinstance(self.starvation_force_hours, bool)
            or not isinstance(self.starvation_force_hours, (int, float))
            or not isfinite(float(self.starvation_force_hours))
            or float(self.starvation_force_hours) <= 0.0
        ):
            raise ValueError(
                "starvation_force_hours must be a finite positive number"
            )
        if isinstance(self.fetch_limit, bool) or self.fetch_limit <= 0:
            raise ValueError("fetch_limit must be a positive integer")


@dataclass(frozen=True)
class ProcessScore:
    process_id: str
    base_priority: float
    waiting_hours: float
    age_bonus: float
    user_bonus: float
    effective_score: float
    starvation_threshold_reached: bool
    forced_service: bool
    forced_service_reason: str | None


@dataclass(frozen=True)
class SchedulerDecision:
    process: ResearchProcess | None
    score: ProcessScore | None
    ranked_scores: tuple[ProcessScore, ...]
    exclusions: Mapping[str, tuple[str, ...]]
    evaluated_at: str
    window_semantics: str
    evaluated_count: int
    forced_service_selected: bool
    selection_lane: str
    selection_reason: str
    starvation_force_hours: float

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "exclusions",
            MappingProxyType(
                {
                    process_id: tuple(reasons)
                    for process_id, reasons in sorted(self.exclusions.items())
                }
            ),
        )


@dataclass(frozen=True)
class InterruptAdmissionResult:
    interrupt: ResearchInterrupt
    process: ResearchProcess


@dataclass(frozen=True)
class PreemptionDecision:
    should_preempt: bool
    reason: str
    running_score: ProcessScore | None
    candidate_score: ProcessScore | None
    margin: float
    candidate_exclusions: tuple[str, ...] = ()


def _timestamp(value: str) -> datetime:
    normalized = f"{value[:-1]}+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("scheduler timestamps must include a timezone")
    return parsed


def _budget_usage(process: ResearchProcess) -> dict[str, float]:
    usage = process.checkpoint.get("budget_usage")
    if usage is None:
        return {
            "model_cost_usd": 0.0,
            "compute_cost_usd": 0.0,
            "wall_seconds": 0.0,
        }
    if not isinstance(usage, Mapping) or set(usage) != {
        "model_cost_usd",
        "compute_cost_usd",
        "wall_seconds",
    }:
        raise ValueError("malformed budget usage")
    parsed: dict[str, float] = {}
    for name, value in usage.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("malformed budget usage")
        numeric = float(value)
        if not isfinite(numeric) or numeric < 0.0:
            raise ValueError("malformed budget usage")
        if name == "wall_seconds" and not isinstance(value, int):
            raise ValueError("malformed budget usage")
        parsed[name] = numeric
    return parsed


class ResearchScheduler:
    def __init__(
        self,
        repository: SQLMicrokernelRepository | None,
        *,
        policy: SchedulerPolicy | None = None,
        now: Callable[[], str] = utc_now,
    ) -> None:
        self.repository = repository
        self.policy = policy or SchedulerPolicy()
        self.now = now

    def _require_repository(self) -> SQLMicrokernelRepository:
        if self.repository is None:
            raise RuntimeError("scheduler repository is required for this operation")
        return self.repository

    def _score(
        self,
        process: ResearchProcess,
        *,
        now: str,
        updated_at_epoch: float | None = None,
        forced_service: bool = False,
    ) -> ProcessScore:
        process_epoch = (
            _timestamp(process.updated_at).timestamp()
            if updated_at_epoch is None
            else updated_at_epoch
        )
        waiting_hours = max(
            0.0,
            (_timestamp(now).timestamp() - process_epoch) / 3600.0,
        )
        age_bonus = min(
            self.policy.max_age_bonus,
            waiting_hours / self.policy.age_bonus_hours,
        )
        user_bonus = (
            self.policy.user_requested_bonus
            if process.raw.get("requested_by_user") is True
            else 0.0
        )
        effective_score = min(
            100.0,
            process.priority.score + age_bonus + user_bonus,
        )
        starvation_threshold_reached = (
            waiting_hours >= self.policy.starvation_force_hours
        )
        if forced_service and not starvation_threshold_reached:
            raise ValueError("forced service requires the starvation threshold")
        return ProcessScore(
            process_id=process.id,
            base_priority=process.priority.score,
            waiting_hours=round(waiting_hours, 6),
            age_bonus=round(age_bonus, 6),
            user_bonus=round(user_bonus, 6),
            effective_score=round(effective_score, 6),
            starvation_threshold_reached=starvation_threshold_reached,
            forced_service=forced_service,
            forced_service_reason=(
                f"waiting_hours_reached_{self.policy.starvation_force_hours:g}_hour_threshold"
                if forced_service
                else None
            ),
        )

    def _exclusion_reasons(self, process: ResearchProcess, *, now: str) -> list[str]:
        repository = self.repository
        reasons: list[str] = []
        now_dt = _timestamp(now)

        if process.deadline is not None and _timestamp(process.deadline) <= now_dt:
            reasons.append("deadline_expired")

        for dependency_id in process.dependencies:
            if repository is None:
                reasons.append(f"dependency_unverifiable:{dependency_id}")
                continue
            try:
                dependency = repository.get_process(dependency_id)
            except ProcessNotFound:
                reasons.append(f"dependency_missing:{dependency_id}")
                continue
            if dependency.state is not ProcessState.COMPLETED_VALIDATED:
                reasons.append(f"dependency_not_validated:{dependency_id}")

        if process.autonomy_lease_id is not None:
            if repository is None:
                reasons.append(f"lease_unverifiable:{process.autonomy_lease_id}")
            else:
                try:
                    lease = repository.get_lease(process.autonomy_lease_id)
                except LeaseNotFound:
                    reasons.append(f"lease_missing:{process.autonomy_lease_id}")
                else:
                    if lease.state is not LeaseState.ACTIVE:
                        reasons.append(f"lease_not_active:{lease.id}")
                    elif _timestamp(lease.expires_at) <= now_dt:
                        reasons.append(f"lease_expired:{lease.id}")

        try:
            usage = _budget_usage(process)
        except ValueError:
            reasons.append("malformed_budget_usage")
        else:
            budget_caps = (
                (
                    "model_cost_usd",
                    float(process.budget.max_model_cost_usd),
                ),
                (
                    "compute_cost_usd",
                    float(process.budget.max_compute_cost_usd),
                ),
                ("wall_seconds", float(process.budget.max_wall_seconds)),
            )
            for name, cap in budget_caps:
                if (cap == 0.0 and usage[name] > 0.0) or (
                    cap > 0.0 and usage[name] >= cap
                ):
                    reasons.append(f"budget_exhausted:{name}")
        return reasons

    def _forced_service_scan(
        self,
        *,
        now: str,
    ) -> tuple[
        list[tuple[ResearchProcess, ProcessScore]],
        dict[str, tuple[str, ...]],
        set[str],
    ]:
        repository = self._require_repository()
        cutoff_epoch = (
            _timestamp(now).timestamp()
            - self.policy.starvation_force_hours * 3600.0
        )
        exclusions: dict[str, tuple[str, ...]] = {}
        evaluated_ids: set[str] = set()
        oldest_eligible_epoch: float | None = None
        eligible: list[QueuedProcessRecord] = []
        after_updated_epoch: float | None = None
        after_id: str | None = None

        while True:
            page = repository.list_starved_queued_processes(
                cutoff_epoch=cutoff_epoch,
                limit=self.policy.fetch_limit,
                after_updated_epoch=after_updated_epoch,
                after_id=after_id,
            )
            if not page:
                break

            reached_later_timestamp = False
            for record in page:
                process = record.process
                if (
                    oldest_eligible_epoch is not None
                    and record.updated_at_epoch > oldest_eligible_epoch
                ):
                    reached_later_timestamp = True
                    break
                evaluated_ids.add(process.id)
                reasons = self._exclusion_reasons(process, now=now)
                if reasons:
                    exclusions[process.id] = tuple(reasons)
                    continue
                if oldest_eligible_epoch is None:
                    oldest_eligible_epoch = record.updated_at_epoch
                if record.updated_at_epoch == oldest_eligible_epoch:
                    eligible.append(record)

            if reached_later_timestamp:
                break
            after_updated_epoch = page[-1].updated_at_epoch
            after_id = page[-1].process.id
            if len(page) < self.policy.fetch_limit:
                break

        scored = [
            (
                record.process,
                self._score(
                    record.process,
                    now=now,
                    updated_at_epoch=record.updated_at_epoch,
                    forced_service=True,
                ),
            )
            for record in eligible
        ]
        scored.sort(key=lambda item: (-item[1].effective_score, item[0].id))
        return scored, exclusions, evaluated_ids

    def next_process(self, *, now: str | None = None) -> SchedulerDecision:
        repository = self._require_repository()
        evaluated_at = now or self.now()
        forced_scores, exclusions, evaluated_ids = self._forced_service_scan(
            now=evaluated_at
        )
        if forced_scores:
            return SchedulerDecision(
                process=forced_scores[0][0],
                score=forced_scores[0][1],
                ranked_scores=tuple(item[1] for item in forced_scores),
                exclusions=exclusions,
                evaluated_at=evaluated_at,
                window_semantics="forced_service:threshold_keyset_scan",
                evaluated_count=len(evaluated_ids),
                forced_service_selected=True,
                selection_lane="forced_service",
                selection_reason=(
                    "oldest_eligible_process_reached_starvation_threshold"
                ),
                starvation_force_hours=self.policy.starvation_force_hours,
            )

        priority_window = repository.list_runnable_process_records(
            limit=self.policy.fetch_limit
        )
        oldest_window = repository.list_oldest_queued_process_records(
            limit=self.policy.fetch_limit
        )
        records_by_id = {
            record.process.id: record
            for record in (*priority_window, *oldest_window)
        }
        records = list(records_by_id.values())
        scored: list[tuple[QueuedProcessRecord, ProcessScore]] = []
        for record in records:
            process = record.process
            evaluated_ids.add(process.id)
            reasons = self._exclusion_reasons(process, now=evaluated_at)
            if reasons:
                exclusions[process.id] = tuple(reasons)
                continue
            scored.append(
                (
                    record,
                    self._score(
                        process,
                        now=evaluated_at,
                        updated_at_epoch=record.updated_at_epoch,
                    ),
                )
            )

        scored.sort(
            key=lambda item: (
                -item[1].effective_score,
                item[0].updated_at_epoch,
                item[0].process.id,
            )
        )
        selected_process = scored[0][0].process if scored else None
        selected_score = scored[0][1] if scored else None
        return SchedulerDecision(
            process=selected_process,
            score=selected_score,
            ranked_scores=tuple(item[1] for item in scored),
            exclusions=exclusions,
            evaluated_at=evaluated_at,
            window_semantics="bounded_union:priority+oldest",
            evaluated_count=len(evaluated_ids),
            forced_service_selected=False,
            selection_lane="normal" if selected_process is not None else "none",
            selection_reason=(
                "highest_effective_score_in_bounded_union"
                if selected_process is not None
                else "no_eligible_process"
            ),
            starvation_force_hours=self.policy.starvation_force_hours,
        )

    def _default_process(self, interrupt: ResearchInterrupt) -> ResearchProcess:
        if interrupt.dossier_id is None:
            raise InterruptAdmissionError("interrupt has unresolved dossier")
        timestamp = self.now()
        objective = interrupt.payload.get("objective")
        if not isinstance(objective, str) or not objective.strip():
            objective = f"Investigate {interrupt.source_ref}"
        evidence_ids = interrupt.payload.get("evidence_ids", ())
        if not isinstance(evidence_ids, tuple):
            evidence_ids = tuple(evidence_ids)
        return ResearchProcess.create(
            process_id=f"process_{interrupt.id}",
            dossier_id=interrupt.dossier_id,
            process_type=f"interrupt:{interrupt.interrupt_type}",
            objective=objective,
            priority=interrupt.priority,
            budget=self.policy.default_process_budget,
            state=ProcessState.QUEUED,
            evidence_ids=tuple(evidence_ids),
            created_at=timestamp,
            updated_at=timestamp,
            raw={
                "interrupt_id": interrupt.id,
                "requested_by_user": (
                    interrupt.payload.get("requested_by_user") is True
                ),
            },
        )

    def admit_interrupt(self, interrupt_id: str) -> InterruptAdmissionResult:
        repository = self._require_repository()
        interrupt = repository.get_interrupt(interrupt_id)
        if interrupt.state is InterruptState.CONSUMED:
            if interrupt.consumed_by_process_id is None:
                raise InterruptAdmissionError("consumed interrupt has no process binding")
            return InterruptAdmissionResult(
                interrupt=interrupt,
                process=repository.get_process(interrupt.consumed_by_process_id),
            )
        if interrupt.dossier_id is None:
            raise InterruptAdmissionError("interrupt has unresolved dossier")
        if interrupt.state is not InterruptState.QUEUED:
            raise InterruptAdmissionError(
                f"interrupt state {interrupt.state.value} cannot be admitted"
            )
        try:
            stored_interrupt, stored_process = repository.admit_interrupt_process(
                interrupt.id,
                self._default_process(interrupt),
            )
        except InterruptAdmissionConflict as exc:
            raise InterruptAdmissionError(str(exc)) from exc
        return InterruptAdmissionResult(
            interrupt=stored_interrupt,
            process=stored_process,
        )

    def preemption_decision(
        self,
        running: ResearchProcess,
        candidate: ResearchProcess,
        *,
        now: str,
    ) -> PreemptionDecision:
        if running.state is not ProcessState.RUNNING:
            return PreemptionDecision(
                False,
                "running_process_not_running",
                None,
                None,
                self.policy.preemption_margin,
                (),
            )
        if candidate.state is not ProcessState.QUEUED:
            return PreemptionDecision(
                False,
                "candidate_process_not_queued",
                None,
                None,
                self.policy.preemption_margin,
                (),
            )
        candidate_exclusions = tuple(
            self._exclusion_reasons(candidate, now=now)
        )
        if candidate_exclusions:
            return PreemptionDecision(
                False,
                "candidate_not_runnable",
                None,
                None,
                self.policy.preemption_margin,
                candidate_exclusions,
            )
        running_score = self._score(running, now=now)
        candidate_score = self._score(candidate, now=now)
        delta = round(
            candidate_score.effective_score - running_score.effective_score,
            6,
        )
        should_preempt = delta > self.policy.preemption_margin
        return PreemptionDecision(
            should_preempt=should_preempt,
            reason=(
                "candidate_exceeds_preemption_margin"
                if should_preempt
                else "candidate_does_not_exceed_preemption_margin"
            ),
            running_score=running_score,
            candidate_score=candidate_score,
            margin=self.policy.preemption_margin,
            candidate_exclusions=(),
        )


__all__ = [
    "InterruptAdmissionError",
    "InterruptAdmissionResult",
    "PreemptionDecision",
    "ProcessScore",
    "ResearchScheduler",
    "SchedulerDecision",
    "SchedulerPolicy",
]
