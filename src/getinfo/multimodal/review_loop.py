from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml

from getinfo.multimodal.budget import BudgetLedger
from getinfo.multimodal.clock_authority import (
    _begin_run_observation,
    _GovernedTerminalOutcome,
    _issue_terminal_event,
    _observe_call_record,
    _observe_estimate_record,
    _observe_terminal_clock,
    _OpaqueRunObservation,
    _read_run_clock,
)
from getinfo.multimodal.driver import MediaModelDriver
from getinfo.multimodal.models import (
    ArtifactCandidate,
    ArtifactReviewReceipt,
    CapabilityReceipt,
    CriticRequest,
    CriticReview,
    MediaCapabilities,
    ModelCallEstimate,
    ModelCallEstimateRecord,
    ModelCallRecord,
    ModelRoute,
    ReviewContextBinding,
    ReviewDecision,
    ReviewFinding,
    ReviewPolicy,
    RevisionRequest,
    RevisionResult,
    ReviewState,
    TerminalReviewStatus,
)
from getinfo.multimodal.screenshot_review import deterministic_review_findings
from getinfo.multimodal.validation import (
    minimum_revision_finding,
    strict_revalidate,
    validate_critic_exchange,
    validate_finding_target,
    validate_revision_result_exchange,
)


DeterministicReviewer = Callable[
    [ArtifactCandidate, ReviewContextBinding],
    tuple[ReviewFinding, ...],
]
CallOperation = Literal[
    "semantic_critic",
    "visual_critic",
    "artifact_revision",
]


def load_review_policy(path: str | Path) -> ReviewPolicy:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping):
        raise ValueError("artifact review policy must be a mapping")
    settings = raw.get("review_policy")
    rubrics = raw.get("rubrics")
    if not isinstance(settings, Mapping) or not isinstance(rubrics, Mapping):
        raise ValueError("artifact review policy requires review_policy and rubrics")
    payload: dict[str, Any] = dict(settings)
    for artifact_type, field_name in (
        ("report", "report_rubric"),
        ("graph", "graph_rubric"),
        ("generated_image", "generated_image_rubric"),
    ):
        values = rubrics.get(artifact_type)
        if not isinstance(values, list) or not all(
            isinstance(item, str) and item.strip() for item in values
        ):
            raise ValueError(f"invalid {artifact_type} review rubric")
        payload[field_name] = tuple(values)
    return ReviewPolicy.model_validate(payload)


@dataclass(frozen=True)
class _CallOutcome:
    value: CriticReview | RevisionResult | None = None
    budget_blocker: str | None = None
    failure_code: str | None = None
    failure_status: Literal["failed", "malformed"] | None = None


class _ReviewTrace:
    def __init__(
        self,
        *,
        candidate: ArtifactCandidate,
        context: ReviewContextBinding,
        policy: ReviewPolicy,
        budget: BudgetLedger,
        clock_observation: _OpaqueRunObservation,
    ) -> None:
        self.context = context
        self.policy = policy
        self.budget = budget
        self.clock_observation = clock_observation
        self.candidates: list[ArtifactCandidate] = [candidate]
        self.findings: list[ReviewFinding] = []
        self.critic_requests: list[CriticRequest] = []
        self.critic_reviews: list[CriticReview] = []
        self.revision_requests: list[RevisionRequest] = []
        self.revision_results: list[RevisionResult] = []
        self.model_routes: list[ModelRoute] = []
        self.estimate_records: list[ModelCallEstimateRecord] = []
        self.call_records: list[ModelCallRecord] = []
        self.decisions: list[ReviewDecision] = []
        self.capability_receipts: list[CapabilityReceipt] = []
        self.current = candidate
        self.revision_rounds = 0
        self.review_rounds = 0
        self.decide("draft", round_index=0)

    def decide(
        self,
        state: ReviewState,
        *,
        round_index: int,
        round_findings: tuple[ReviewFinding, ...] = (),
        blockers: tuple[str, ...] = (),
        critic_request: CriticRequest | None = None,
        critic_review: CriticReview | None = None,
    ) -> None:
        if (critic_request is None) != (critic_review is None):
            raise ValueError("critic decision requires request and review together")
        self.decisions.append(
            ReviewDecision(
                sequence=len(self.decisions),
                round_index=round_index,
                state=state,
                candidate_sha256=self.current.candidate_sha256,
                context_binding_sha256=self.context.binding_sha256,
                rubric_sha256=(
                    critic_request.rubric_sha256
                    if critic_request is not None
                    else None
                ),
                request_sha256=(
                    critic_request.request_sha256
                    if critic_request is not None
                    else None
                ),
                review_sha256=(
                    critic_review.review_sha256
                    if critic_review is not None
                    else None
                ),
                finding_sha256s=tuple(
                    item.finding_sha256 for item in round_findings
                ),
                blockers=blockers,
                previous_decision_sha256=(
                    self.decisions[-1].decision_sha256
                    if self.decisions
                    else None
                ),
            )
        )

    def record_call(
        self,
        *,
        operation: CallOperation,
        request_sha256: str,
        status: Literal["completed", "unavailable", "failed", "malformed"],
        cost_usd: float,
        route: ModelRoute | None,
        result_sha256: str | None,
        failure_reason: str | None,
    ) -> None:
        record = ModelCallRecord(
            sequence=len(self.call_records),
            operation=operation,
            request_sha256=request_sha256,
            status=status,
            cost_usd=cost_usd,
            elapsed_after_seconds=self.budget.last_elapsed,
            model_route_sha256=(
                route.route_sha256 if route is not None else None
            ),
            result_sha256=result_sha256,
            failure_reason=failure_reason,
        )
        self.call_records.append(record)
        _observe_call_record(self.clock_observation, record)
        if route is not None:
            self.model_routes.append(route)

    def record_estimate(
        self,
        *,
        operation: CallOperation,
        request_sha256: str,
        estimate: ModelCallEstimate,
    ) -> None:
        record = ModelCallEstimateRecord(
            sequence=len(self.estimate_records),
            operation=operation,
            request_sha256=request_sha256,
            estimated_cost_usd=estimate.estimated_cost_usd,
            model_calls_before=self.budget.model_calls,
            cost_before_usd=self.budget.cost_usd,
            elapsed_after_seconds=self.budget.last_elapsed,
        )
        self.estimate_records.append(record)
        _observe_estimate_record(self.clock_observation, record)

    def budget_request_sha256(self) -> str | None:
        called = {item.request_sha256 for item in self.call_records}
        pending = tuple(
            request.request_sha256
            for request in (*self.critic_requests, *self.revision_requests)
            if request.request_sha256 not in called
        )
        if pending:
            return pending[-1]
        if self.call_records:
            return self.call_records[-1].request_sha256
        return None

    def capability(
        self,
        *,
        capability: str,
        status: str,
        reason: str,
        request_sha256: str | None = None,
    ) -> None:
        self.capability_receipts.append(
            CapabilityReceipt(
                capability=capability,
                status=status,
                reason=reason,
                request_sha256=request_sha256,
            )
        )

    def finish(
        self,
        status: TerminalReviewStatus,
        *,
        active_findings: tuple[ReviewFinding, ...] = (),
        blockers: tuple[str, ...] = (),
        terminal_request_sha256: str | None = None,
    ) -> ArtifactReviewReceipt:
        elapsed = _observe_terminal_clock(
            self.clock_observation
        )
        event_request_sha256 = (
            terminal_request_sha256 or self.budget_request_sha256()
        )
        final_status = status
        final_blockers = tuple(dict.fromkeys(blockers))
        budget_blocker = self.budget.exhaustion_blocker(elapsed=elapsed)
        if budget_blocker is not None:
            final_status = "blocked_budget"
            final_blockers = tuple(
                dict.fromkeys(
                    (budget_blocker, *final_blockers)
                )
            )
            if not any(
                item.status == "exhausted"
                and item.reason == budget_blocker
                and item.request_sha256 == event_request_sha256
                for item in self.capability_receipts
            ):
                self.capability(
                    capability=(
                        "wall_time_budget"
                        if budget_blocker == "wall_time_budget_exhausted"
                        else "model_budget"
                    ),
                    status="exhausted",
                    reason=budget_blocker,
                    request_sha256=event_request_sha256,
                )
        self.decide(
            final_status,
            round_index=self.review_rounds,
            round_findings=active_findings,
            blockers=final_blockers,
        )
        event_phase: Literal["request", "finalization"] = (
            "request"
            if final_status == "blocked_budget"
            and event_request_sha256 is not None
            else "finalization"
        )
        terminal_event = _issue_terminal_event(
            self.clock_observation,
            _GovernedTerminalOutcome(
                status=final_status,
                blockers=final_blockers,
                request_sha256=(
                    event_request_sha256
                    if event_phase in {"request", "finalization"}
                    else None
                ),
                selection_sha256=None,
                attempted_selection_sha256=None,
                queued_request_sha256=None,
                capability_receipt_sha256s=tuple(
                    item.capability_receipt_sha256
                    for item in self.capability_receipts
                ),
                review_decision_sha256=(
                    self.decisions[-1].decision_sha256
                ),
            ),
        )
        return ArtifactReviewReceipt(
            review_id=self.context.review_id,
            status=final_status,
            policy=self.policy,
            policy_sha256=self.policy.policy_sha256,
            context_binding_sha256=self.context.binding_sha256,
            final_candidate_sha256=self.current.candidate_sha256,
            revision_rounds=self.revision_rounds,
            review_rounds=self.review_rounds,
            model_calls=self.budget.model_calls,
            cost_usd=self.budget.cost_usd,
            wall_time_seconds=elapsed,
            candidates=tuple(self.candidates),
            findings=tuple(self.findings),
            critic_requests=tuple(self.critic_requests),
            critic_reviews=tuple(self.critic_reviews),
            revision_requests=tuple(self.revision_requests),
            revision_results=tuple(self.revision_results),
            model_routes=tuple(self.model_routes),
            estimate_records=tuple(self.estimate_records),
            call_records=tuple(self.call_records),
            terminal_budget_event=terminal_event,
            decisions=tuple(self.decisions),
            capability_receipts=tuple(self.capability_receipts),
            blockers=final_blockers,
        )


class ArtifactReviewLoop:
    def __init__(
        self,
        driver: MediaModelDriver,
        *,
        deterministic_reviewer: DeterministicReviewer | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._driver = driver
        self._deterministic_reviewer = deterministic_reviewer
        self._clock = clock or time.monotonic

    def run(
        self,
        candidate: ArtifactCandidate,
        policy: ReviewPolicy,
        context: ReviewContextBinding,
    ) -> ArtifactReviewReceipt:
        candidate.verify_integrity()
        context.verify_integrity()
        if candidate.context_binding_sha256 != context.binding_sha256:
            raise ValueError("initial candidate is not bound to the review context")

        clock_observation = _begin_run_observation(self._clock)
        budget = BudgetLedger(
            policy,
            lambda: _read_run_clock(clock_observation),
        )
        trace = _ReviewTrace(
            candidate=candidate,
            context=context,
            policy=policy,
            budget=budget,
            clock_observation=clock_observation,
        )
        capabilities, capability_failure = self._safe_capabilities(budget)
        if capability_failure is not None:
            if capability_failure == "wall_time_budget_exhausted":
                trace.capability(
                    capability="wall_time_budget",
                    status="exhausted",
                    reason=capability_failure,
                )
                return trace.finish(
                    "blocked_budget",
                    blockers=(capability_failure,),
                )
            trace.capability(
                capability="provider_runtime",
                status="failed",
                reason=capability_failure,
            )
            return trace.finish(
                "failed_provider",
                blockers=(capability_failure,),
            )
        assert capabilities is not None

        for round_index in range(1, policy.max_rounds + 1):
            wall_blocker = budget.wall_blocker()
            if wall_blocker is not None:
                trace.capability(
                    capability="wall_time_budget",
                    status="exhausted",
                    reason=wall_blocker,
                )
                return trace.finish(
                    "blocked_budget",
                    blockers=(wall_blocker,),
                )

            trace.review_rounds = round_index
            deterministic = self._run_deterministic_review(
                trace.current,
                context,
            )
            trace.findings.extend(deterministic)
            trace.decide(
                "deterministic_check",
                round_index=round_index,
                round_findings=deterministic,
            )
            active: list[ReviewFinding] = list(deterministic)

            critic_terminal = self._run_mandatory_critics(
                trace=trace,
                capabilities=capabilities,
                context=context,
                policy=policy,
                budget=budget,
                round_index=round_index,
                active=active,
            )
            if critic_terminal is not None:
                return critic_terminal

            if not active and trace.revision_rounds >= policy.min_revision_rounds:
                wall_blocker = budget.wall_blocker()
                if wall_blocker is not None:
                    trace.capability(
                        capability="wall_time_budget",
                        status="exhausted",
                        reason=wall_blocker,
                    )
                    return trace.finish(
                        "blocked_budget",
                        blockers=(wall_blocker,),
                    )
                return trace.finish("completed_validated")

            if not active:
                required_revision = minimum_revision_finding(
                    trace.current,
                    context,
                    trace.revision_rounds + 1,
                )
                trace.findings.append(required_revision)
                active.append(required_revision)

            trace.decide(
                "revision_required",
                round_index=round_index,
                round_findings=tuple(active),
            )
            finding_ids = tuple(item.finding_id for item in active)
            if len(set(finding_ids)) != len(finding_ids):
                return trace.finish(
                    "failed_quality_gate",
                    active_findings=tuple(active),
                    blockers=("cross_critic_finding_id_collision",),
                )
            if round_index == policy.max_rounds:
                active_ids = tuple(item.finding_id for item in active)
                if (
                    not any(item.severity == "critical" for item in active)
                    and trace.revision_rounds >= policy.min_revision_rounds
                    and policy.allow_completed_with_gaps
                ):
                    return trace.finish(
                        "completed_with_gaps",
                        active_findings=tuple(active),
                        blockers=active_ids,
                    )
                return trace.finish(
                    "failed_quality_gate",
                    active_findings=tuple(active),
                    blockers=active_ids,
                )

            revision_terminal = self._request_and_accept_revision(
                trace=trace,
                context=context,
                budget=budget,
                active=tuple(active),
            )
            if revision_terminal is not None:
                return revision_terminal

        raise AssertionError("review state machine exhausted without terminal receipt")

    def _run_mandatory_critics(
        self,
        *,
        trace: _ReviewTrace,
        capabilities: MediaCapabilities,
        context: ReviewContextBinding,
        policy: ReviewPolicy,
        budget: BudgetLedger,
        round_index: int,
        active: list[ReviewFinding],
    ) -> ArtifactReviewReceipt | None:
        for stage in ("semantic_critic", "visual_critic"):
            available = (
                capabilities.semantic_review
                if stage == "semantic_critic"
                else capabilities.vision_review
            )
            capability = (
                "semantic_review"
                if stage == "semantic_critic"
                else "vision_review"
            )
            if not available:
                reason = f"{capability}_unavailable"
                trace.capability(
                    capability=capability,
                    status="unavailable",
                    reason=reason,
                )
                return trace.finish(
                    "blocked_capability",
                    active_findings=tuple(active),
                    blockers=(reason,),
                )

            request = CriticRequest(
                stage=stage,
                candidate=trace.current,
                context=context,
                rubric=policy.rubric_for(trace.current.artifact_type),
                remaining_model_calls=budget.remaining_model_calls,
                remaining_cost_usd=budget.remaining_cost_usd,
                remaining_wall_time_seconds=budget.remaining_wall_time_seconds,
            )
            trace.critic_requests.append(request)
            outcome = self._safe_review(
                request,
                budget=budget,
                trace=trace,
            )
            terminal = self._terminal_from_outcome(
                outcome,
                trace=trace,
                capability=capability,
                request_sha256=request.request_sha256,
                active_findings=tuple(active),
            )
            if terminal is not None:
                return terminal
            review = outcome.value
            assert isinstance(review, CriticReview)
            if review.status == "unavailable":
                reason = (
                    (review.unavailable_reason or "").strip()
                    or f"{stage}_unavailable"
                )
                trace.capability(
                    capability=capability,
                    status="unavailable",
                    reason=reason,
                    request_sha256=request.request_sha256,
                )
                return trace.finish(
                    "blocked_capability",
                    active_findings=tuple(active),
                    blockers=(reason,),
                )
            if review.status == "invalid":
                reason = f"driver_{stage}_invalid"
                trace.capability(
                    capability=capability,
                    status="failed",
                    reason=reason,
                    request_sha256=request.request_sha256,
                )
                return trace.finish(
                    "failed_provider",
                    active_findings=tuple(active),
                    blockers=(reason,),
                )

            accepted, contract_findings = self._validate_review(
                review,
                request,
                context,
            )
            stage_findings = (*accepted, *contract_findings)
            trace.findings.extend(stage_findings)
            active.extend(stage_findings)
            trace.decide(
                stage,
                round_index=round_index,
                round_findings=tuple(stage_findings),
                critic_request=request,
                critic_review=review,
            )
        return None

    def _request_and_accept_revision(
        self,
        *,
        trace: _ReviewTrace,
        context: ReviewContextBinding,
        budget: BudgetLedger,
        active: tuple[ReviewFinding, ...],
    ) -> ArtifactReviewReceipt | None:
        request = RevisionRequest(
            candidate=trace.current,
            context=context,
            findings=active,
            revision_number=trace.revision_rounds + 1,
            remaining_model_calls=budget.remaining_model_calls,
            remaining_cost_usd=budget.remaining_cost_usd,
            remaining_wall_time_seconds=budget.remaining_wall_time_seconds,
        )
        trace.revision_requests.append(request)
        outcome = self._safe_revision(
            request,
            budget=budget,
            trace=trace,
        )
        if isinstance(outcome.value, RevisionResult):
            trace.revision_results.append(outcome.value)
        terminal = self._terminal_from_outcome(
            outcome,
            trace=trace,
            capability="artifact_revision",
            request_sha256=request.request_sha256,
            active_findings=active,
        )
        if terminal is not None:
            return terminal
        revision = outcome.value
        assert isinstance(revision, RevisionResult)
        if revision.status != "completed" or revision.candidate is None:
            reason = (
                revision.unavailable_reason
                or f"artifact_revision_{revision.status}"
            )
            capability_status = (
                "unavailable" if revision.status == "unavailable" else "failed"
            )
            trace.capability(
                capability="artifact_revision",
                status=capability_status,
                reason=reason,
                request_sha256=request.request_sha256,
            )
            return trace.finish(
                (
                    "blocked_capability"
                    if revision.status == "unavailable"
                    else "failed_provider"
                ),
                active_findings=active,
                blockers=(reason,),
            )

        revised = revision.candidate
        contract_blocker = self._revision_contract_blocker(
            trace.current,
            revised,
            active,
            request,
            revision,
        )
        if contract_blocker is not None:
            return trace.finish(
                "failed_quality_gate",
                active_findings=active,
                blockers=(contract_blocker,),
            )
        if revised.content_sha256 == trace.current.content_sha256:
            return trace.finish(
                "failed_quality_gate",
                active_findings=active,
                blockers=("revision_byte_identical",),
            )
        revised_deterministic = self._run_deterministic_review(
            revised,
            context,
        )
        if revised_deterministic:
            return trace.finish(
                "failed_quality_gate",
                active_findings=active,
                blockers=tuple(
                    item.finding_id for item in revised_deterministic
                ),
            )
        trace.current = revised
        trace.candidates.append(revised)
        trace.revision_rounds += 1
        return None

    def _safe_capabilities(
        self,
        budget: BudgetLedger,
    ) -> tuple[MediaCapabilities | None, str | None]:
        if budget.wall_blocker() is not None:
            return None, "wall_time_budget_exhausted"
        try:
            raw = self._driver.capabilities()
        except Exception as exc:
            return None, f"driver_capabilities_failed:{type(exc).__name__}"
        if budget.wall_blocker() is not None:
            return None, "wall_time_budget_exhausted"
        try:
            capabilities = strict_revalidate(raw, MediaCapabilities)
        except (TypeError, ValueError):
            return None, "driver_capabilities_malformed"
        return capabilities, None

    def _run_deterministic_review(
        self,
        candidate: ArtifactCandidate,
        context: ReviewContextBinding,
    ) -> tuple[ReviewFinding, ...]:
        canonical = deterministic_review_findings(candidate, context)
        assisted = (
            ()
            if self._deterministic_reviewer is None
            else self._deterministic_reviewer(candidate, context)
        )
        combined: list[ReviewFinding] = []
        seen: set[str] = set()
        for finding in (*canonical, *assisted):
            if finding.finding_sha256 in seen:
                continue
            validate_finding_target(
                finding,
                candidate=candidate,
                context=context,
            )
            combined.append(finding)
            seen.add(finding.finding_sha256)
        return tuple(combined)

    def _prepare_call(
        self,
        request: CriticRequest | RevisionRequest,
        *,
        budget: BudgetLedger,
        trace: _ReviewTrace,
        operation: CallOperation,
    ) -> tuple[str | None, str | None]:
        blocker = budget.before_estimate()
        if blocker is not None:
            return blocker, None
        try:
            raw_estimate = self._driver.estimate(request)
        except Exception as exc:
            return None, f"driver_estimate_failed:{type(exc).__name__}"
        try:
            estimate = strict_revalidate(raw_estimate, ModelCallEstimate)
        except (TypeError, ValueError):
            return None, "driver_estimate_malformed"
        blocker = budget.after_estimate(estimate)
        trace.record_estimate(
            operation=operation,
            request_sha256=request.request_sha256,
            estimate=estimate,
        )
        if blocker is not None:
            return blocker, None
        return budget.before_call(), None

    def _safe_review(
        self,
        request: CriticRequest,
        *,
        budget: BudgetLedger,
        trace: _ReviewTrace,
    ) -> _CallOutcome:
        blocker, failure = self._prepare_call(
            request,
            budget=budget,
            trace=trace,
            operation=request.stage,
        )
        if blocker is not None or failure is not None:
            return _CallOutcome(
                budget_blocker=blocker,
                failure_code=failure,
                failure_status="failed" if failure else None,
            )
        try:
            raw = self._driver.review(request)
        except Exception as exc:
            post_blocker = budget.record_call(0.0)
            reason = f"driver_review_failed:{type(exc).__name__}"
            trace.record_call(
                operation=request.stage,
                request_sha256=request.request_sha256,
                status="failed",
                cost_usd=0.0,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return _CallOutcome(
                budget_blocker=post_blocker,
                failure_code=reason,
                failure_status="failed",
            )
        try:
            review = strict_revalidate(raw, CriticReview)
        except (TypeError, ValueError):
            post_blocker = budget.record_call(0.0)
            reason = "driver_review_malformed"
            trace.record_call(
                operation=request.stage,
                request_sha256=request.request_sha256,
                status="malformed",
                cost_usd=0.0,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return _CallOutcome(
                budget_blocker=post_blocker,
                failure_code=reason,
                failure_status="malformed",
            )
        try:
            validate_critic_exchange(
                request,
                review,
                context=request.context,
                expected_rubric=request.rubric,
            )
        except (TypeError, ValueError):
            post_blocker = budget.record_call(review.cost_usd)
            reason = "driver_review_contract_invalid"
            trace.record_call(
                operation=request.stage,
                request_sha256=request.request_sha256,
                status="malformed",
                cost_usd=review.cost_usd,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return _CallOutcome(
                budget_blocker=post_blocker,
                failure_code=reason,
                failure_status="malformed",
            )
        post_blocker = budget.record_call(review.cost_usd)
        call_status = (
            "unavailable"
            if review.status == "unavailable"
            else "malformed"
            if review.status == "invalid"
            else "completed"
        )
        unavailable_reason = (
            (review.unavailable_reason or "").strip()
            or f"{request.stage}_unavailable"
        )
        if review.status in {"pass", "needs_revision"}:
            trace.critic_reviews.append(review)
        trace.record_call(
            operation=request.stage,
            request_sha256=request.request_sha256,
            status=call_status,
            cost_usd=review.cost_usd,
            route=(
                review.model_route
                if review.status in {"pass", "needs_revision"}
                else None
            ),
            result_sha256=(
                review.review_sha256
                if review.status in {"pass", "needs_revision"}
                else None
            ),
            failure_reason=(
                unavailable_reason
                if review.status == "unavailable"
                else "critic_status_invalid"
                if review.status == "invalid"
                else None
            ),
        )
        return _CallOutcome(value=review, budget_blocker=post_blocker)

    def _safe_revision(
        self,
        request: RevisionRequest,
        *,
        budget: BudgetLedger,
        trace: _ReviewTrace,
    ) -> _CallOutcome:
        blocker, failure = self._prepare_call(
            request,
            budget=budget,
            trace=trace,
            operation="artifact_revision",
        )
        if blocker is not None or failure is not None:
            return _CallOutcome(
                budget_blocker=blocker,
                failure_code=failure,
                failure_status="failed" if failure else None,
            )
        try:
            raw = self._driver.generate(request)
        except Exception as exc:
            post_blocker = budget.record_call(0.0)
            reason = f"driver_revision_failed:{type(exc).__name__}"
            trace.record_call(
                operation="artifact_revision",
                request_sha256=request.request_sha256,
                status="failed",
                cost_usd=0.0,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return _CallOutcome(
                budget_blocker=post_blocker,
                failure_code=reason,
                failure_status="failed",
            )
        try:
            revision = strict_revalidate(raw, RevisionResult)
        except (TypeError, ValueError):
            post_blocker = budget.record_call(0.0)
            reason = "driver_revision_malformed"
            trace.record_call(
                operation="artifact_revision",
                request_sha256=request.request_sha256,
                status="malformed",
                cost_usd=0.0,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return _CallOutcome(
                budget_blocker=post_blocker,
                failure_code=reason,
                failure_status="malformed",
            )
        try:
            validate_revision_result_exchange(
                request=request,
                result=revision,
            )
        except (TypeError, ValueError):
            post_blocker = budget.record_call(revision.cost_usd)
            reason = "driver_revision_contract_invalid"
            trace.record_call(
                operation="artifact_revision",
                request_sha256=request.request_sha256,
                status="malformed",
                cost_usd=revision.cost_usd,
                route=None,
                result_sha256=None,
                failure_reason=reason,
            )
            return _CallOutcome(
                budget_blocker=post_blocker,
                failure_code=reason,
                failure_status="malformed",
            )
        post_blocker = budget.record_call(revision.cost_usd)
        trace.record_call(
            operation="artifact_revision",
            request_sha256=request.request_sha256,
            status=revision.status,
            cost_usd=revision.cost_usd,
            route=revision.model_route,
            result_sha256=revision.result_sha256,
            failure_reason=(
                revision.unavailable_reason
                if revision.status != "completed"
                else None
            ),
        )
        return _CallOutcome(value=revision, budget_blocker=post_blocker)

    @staticmethod
    def _terminal_from_outcome(
        outcome: _CallOutcome,
        *,
        trace: _ReviewTrace,
        capability: str,
        request_sha256: str,
        active_findings: tuple[ReviewFinding, ...],
    ) -> ArtifactReviewReceipt | None:
        if outcome.budget_blocker is not None:
            blocker = outcome.budget_blocker
            if outcome.failure_code is not None:
                trace.capability(
                    capability=capability,
                    status="failed",
                    reason=outcome.failure_code,
                    request_sha256=request_sha256,
                )
            trace.capability(
                capability=(
                    "wall_time_budget"
                    if blocker == "wall_time_budget_exhausted"
                    else "model_budget"
                ),
                status="exhausted",
                reason=blocker,
                request_sha256=request_sha256,
            )
            return trace.finish(
                "blocked_budget",
                active_findings=active_findings,
                blockers=tuple(
                    item
                    for item in (blocker, outcome.failure_code)
                    if item is not None
                ),
                terminal_request_sha256=request_sha256,
            )
        if outcome.failure_code is not None:
            trace.capability(
                capability=capability,
                status="failed",
                reason=outcome.failure_code,
                request_sha256=request_sha256,
            )
            return trace.finish(
                "failed_provider",
                active_findings=active_findings,
                blockers=(outcome.failure_code,),
            )
        return None

    @staticmethod
    def _validate_review(
        review: CriticReview,
        request: CriticRequest,
        context: ReviewContextBinding,
    ) -> tuple[tuple[ReviewFinding, ...], tuple[ReviewFinding, ...]]:
        try:
            validate_critic_exchange(
                request,
                review,
                context=context,
                expected_rubric=request.rubric,
            )
        except ValueError as exc:
            contract = ReviewFinding(
                finding_id="critic_contract_violation",
                stage=request.stage,
                rubric="critic_contract",
                severity="critical",
                message=str(exc),
                candidate_sha256=request.candidate.candidate_sha256,
                context_binding_sha256=context.binding_sha256,
                evidence_ids=(),
                screenshot_sha256=(
                    request.candidate.screenshot.screenshot_sha256
                    if request.candidate.screenshot is not None
                    else None
                ),
            )
            return (), (contract,)
        return tuple(review.findings), ()

    @staticmethod
    def _revision_contract_blocker(
        current: ArtifactCandidate,
        revised: ArtifactCandidate,
        active_findings: tuple[ReviewFinding, ...],
        request: RevisionRequest,
        result: RevisionResult,
    ) -> str | None:
        try:
            revised.verify_integrity()
            result.verify_integrity()
        except ValueError:
            return "revision_hash_mismatch"
        if result.model_route is None or (
            result.model_route.request_sha256 != request.request_sha256
            or result.model_route.capability != "artifact_revision"
        ):
            return "revision_model_route_mismatch"
        if revised.parent_candidate_sha256 != current.candidate_sha256:
            return "revision_parent_candidate_mismatch"
        active_ids = {item.finding_id for item in active_findings}
        request_ids = {item.finding_id for item in request.findings}
        if request_ids != active_ids:
            return "revision_request_findings_mismatch"
        addressed = set(revised.addressed_finding_ids)
        if not addressed or not addressed.issubset(request_ids):
            return "revision_not_finding_directed"
        if revised.artifact_id != current.artifact_id:
            return "revision_artifact_mismatch"
        if revised.artifact_type != current.artifact_type:
            return "revision_artifact_type_mismatch"
        if revised.media_type != current.media_type:
            return "revision_media_type_mismatch"
        if revised.content_encoding != current.content_encoding:
            return "revision_content_encoding_mismatch"
        if revised.context_binding_sha256 != current.context_binding_sha256:
            return "revision_context_mismatch"
        if current.graph_manifest is not None:
            if revised.graph_manifest is None:
                return "revision_graph_contract_missing"
            if (
                revised.graph_manifest.graph_contract_sha256
                != current.graph_manifest.graph_contract_sha256
            ):
                return "revision_graph_contract_mismatch"
        return None


__all__ = ["ArtifactReviewLoop", "load_review_policy"]
