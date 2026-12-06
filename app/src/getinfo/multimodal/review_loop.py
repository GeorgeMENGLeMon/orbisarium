from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import yaml

from getinfo.multimodal.driver import MediaModelDriver
from getinfo.multimodal.models import (
    ArtifactCandidate,
    ArtifactReviewReceipt,
    CapabilityReceipt,
    CriticRequest,
    CriticReview,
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


DeterministicReviewer = Callable[
    [ArtifactCandidate, ReviewContextBinding],
    tuple[ReviewFinding, ...],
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


class _BudgetLedger:
    def __init__(
        self,
        policy: ReviewPolicy,
        clock: Callable[[], float],
    ) -> None:
        self.policy = policy
        self.clock = clock
        self.started = float(clock())
        self.last_elapsed = 0.0
        self.model_calls = 0
        self.cost_usd = 0.0

    def wall_blocker(self) -> str | None:
        self.last_elapsed = max(0.0, float(self.clock()) - self.started)
        if self.last_elapsed > self.policy.max_wall_time_seconds:
            return "wall_time_budget_exhausted"
        return None

    def pre_call_blocker(
        self,
        driver: MediaModelDriver,
        request: CriticRequest | RevisionRequest,
    ) -> str | None:
        blocker = self.wall_blocker()
        if blocker is not None:
            return blocker
        if self.model_calls >= self.policy.max_model_calls:
            return "model_call_budget_exhausted"
        estimate = driver.estimate(request)
        if self.cost_usd + estimate.estimated_cost_usd > self.policy.max_cost_usd:
            return "model_cost_budget_exhausted"
        return None

    def record_call(self, cost_usd: float) -> str | None:
        self.model_calls += 1
        self.cost_usd += cost_usd
        if self.model_calls > self.policy.max_model_calls:
            return "model_call_budget_exhausted"
        if self.cost_usd > self.policy.max_cost_usd:
            return "model_cost_budget_exhausted"
        return self.wall_blocker()


class ArtifactReviewLoop:
    def __init__(
        self,
        driver: MediaModelDriver,
        *,
        deterministic_reviewer: DeterministicReviewer | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._driver = driver
        self._deterministic_reviewer = (
            deterministic_reviewer or deterministic_review_findings
        )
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

        budget = _BudgetLedger(policy, self._clock)
        capabilities = self._driver.capabilities()
        candidates: list[ArtifactCandidate] = [candidate]
        findings: list[ReviewFinding] = []
        critic_reviews: list[CriticReview] = []
        model_routes: list[ModelRoute] = []
        decisions: list[ReviewDecision] = []
        capability_receipts: list[CapabilityReceipt] = []
        persistent_blockers: list[str] = []
        current = candidate
        revision_rounds = 0
        review_rounds = 0

        def decide(
            state: ReviewState,
            *,
            round_index: int,
            candidate_sha256: str,
            round_findings: tuple[ReviewFinding, ...] = (),
            blockers: tuple[str, ...] = (),
        ) -> None:
            decisions.append(
                ReviewDecision(
                    sequence=len(decisions),
                    round_index=round_index,
                    state=state,
                    candidate_sha256=candidate_sha256,
                    finding_sha256s=tuple(
                        item.finding_sha256 for item in round_findings
                    ),
                    blockers=blockers,
                    previous_decision_sha256=(
                        decisions[-1].decision_sha256 if decisions else None
                    ),
                )
            )

        decide(
            "draft",
            round_index=0,
            candidate_sha256=current.candidate_sha256,
        )

        def finish(
            status: TerminalReviewStatus,
            *,
            active_findings: tuple[ReviewFinding, ...] = (),
            blockers: tuple[str, ...] = (),
        ) -> ArtifactReviewReceipt:
            historical_blockers = (
                () if status == "completed_validated" else tuple(persistent_blockers)
            )
            final_blockers = tuple(dict.fromkeys((*historical_blockers, *blockers)))
            decide(
                status,
                round_index=review_rounds,
                candidate_sha256=current.candidate_sha256,
                round_findings=active_findings,
                blockers=final_blockers,
            )
            return ArtifactReviewReceipt(
                review_id=context.review_id,
                status=status,
                policy_sha256=policy.policy_sha256,
                context_binding_sha256=context.binding_sha256,
                final_candidate_sha256=current.candidate_sha256,
                revision_rounds=revision_rounds,
                review_rounds=review_rounds,
                model_calls=budget.model_calls,
                cost_usd=budget.cost_usd,
                wall_time_seconds=budget.last_elapsed,
                candidates=tuple(candidates),
                findings=tuple(findings),
                critic_reviews=tuple(critic_reviews),
                model_routes=tuple(model_routes),
                decisions=tuple(decisions),
                capability_receipts=tuple(capability_receipts),
                blockers=final_blockers,
            )

        for round_index in range(1, policy.max_rounds + 1):
            wall_blocker = budget.wall_blocker()
            if wall_blocker is not None:
                capability_receipts.append(
                    CapabilityReceipt(
                        capability="wall_time_budget",
                        status="exhausted",
                        reason=wall_blocker,
                    )
                )
                return finish("blocked_capability", blockers=(wall_blocker,))

            review_rounds = round_index
            deterministic = self._deterministic_reviewer(current, context)
            findings.extend(deterministic)
            decide(
                "deterministic_check",
                round_index=round_index,
                candidate_sha256=current.candidate_sha256,
                round_findings=deterministic,
            )
            active: list[ReviewFinding] = list(deterministic)

            for stage in ("semantic_critic", "visual_critic"):
                required = (
                    policy.require_semantic_review
                    if stage == "semantic_critic"
                    else policy.require_visual_review
                )
                available = (
                    capabilities.semantic_review
                    if stage == "semantic_critic"
                    else capabilities.vision_review
                )
                if not required:
                    continue
                if not available:
                    capability = (
                        "semantic_review"
                        if stage == "semantic_critic"
                        else "vision_review"
                    )
                    reason = f"{capability}_unavailable"
                    capability_receipts.append(
                        CapabilityReceipt(
                            capability=capability,
                            status="unavailable",
                            reason=reason,
                        )
                    )
                    return finish(
                        "blocked_capability",
                        active_findings=tuple(active),
                        blockers=(reason,),
                    )

                request = CriticRequest(
                    stage=stage,
                    candidate=current,
                    context=context,
                    rubric=policy.rubric_for(current.artifact_type),
                    remaining_model_calls=max(
                        0,
                        policy.max_model_calls - budget.model_calls,
                    ),
                    remaining_cost_usd=max(
                        0.0,
                        policy.max_cost_usd - budget.cost_usd,
                    ),
                    remaining_wall_time_seconds=max(
                        0.0,
                        policy.max_wall_time_seconds - budget.last_elapsed,
                    ),
                )
                blocker = budget.pre_call_blocker(self._driver, request)
                if blocker is not None:
                    capability_receipts.append(
                        self._budget_capability_receipt(blocker, request.request_sha256)
                    )
                    return finish(
                        "blocked_capability",
                        active_findings=tuple(active),
                        blockers=(blocker,),
                    )
                review = self._driver.review(request)
                critic_reviews.append(review)
                model_routes.append(review.model_route)
                post_call_blocker = budget.record_call(review.cost_usd)
                if post_call_blocker is not None:
                    capability_receipts.append(
                        self._budget_capability_receipt(
                            post_call_blocker,
                            request.request_sha256,
                        )
                    )
                    return finish(
                        "blocked_capability",
                        active_findings=tuple(active),
                        blockers=(post_call_blocker,),
                    )
                if review.status == "unavailable":
                    reason = review.unavailable_reason or f"{stage}_unavailable"
                    capability_receipts.append(
                        CapabilityReceipt(
                            capability=(
                                "semantic_review"
                                if stage == "semantic_critic"
                                else "vision_review"
                            ),
                            status="unavailable",
                            reason=reason,
                            request_sha256=request.request_sha256,
                        )
                    )
                    return finish(
                        "blocked_capability",
                        active_findings=tuple(active),
                        blockers=(reason,),
                    )

                accepted_findings, contract_findings = self._validate_review(
                    review,
                    request,
                    context,
                )
                stage_findings = (*accepted_findings, *contract_findings)
                findings.extend(stage_findings)
                active.extend(stage_findings)
                decide(
                    stage,
                    round_index=round_index,
                    candidate_sha256=current.candidate_sha256,
                    round_findings=tuple(stage_findings),
                )

            if not active and revision_rounds >= policy.min_revision_rounds:
                return finish("completed_validated")

            if not active:
                required_revision = ReviewFinding(
                    finding_id=f"minimum_revision_round_{revision_rounds + 1}_required",
                    stage="revision_required",
                    rubric="minimum_changed_revision",
                    severity="major",
                    message=(
                        "The artifact is not publishable until another changed, "
                        "finding-directed revision is reviewed."
                    ),
                    candidate_sha256=current.candidate_sha256,
                    context_binding_sha256=context.binding_sha256,
                    evidence_ids=(),
                    screenshot_sha256=(
                        current.screenshot.screenshot_sha256
                        if current.screenshot is not None
                        else None
                    ),
                )
                findings.append(required_revision)
                active.append(required_revision)

            decide(
                "revision_required",
                round_index=round_index,
                candidate_sha256=current.candidate_sha256,
                round_findings=tuple(active),
            )

            if round_index == policy.max_rounds:
                active_ids = tuple(item.finding_id for item in active)
                has_critical = any(item.severity == "critical" for item in active)
                if (
                    not has_critical
                    and revision_rounds >= policy.min_revision_rounds
                    and policy.allow_completed_with_gaps
                ):
                    return finish(
                        "completed_with_gaps",
                        active_findings=tuple(active),
                        blockers=active_ids,
                    )
                return finish(
                    "failed_quality_gate",
                    active_findings=tuple(active),
                    blockers=active_ids,
                )

            revision_request = RevisionRequest(
                candidate=current,
                context=context,
                findings=tuple(active),
                revision_number=revision_rounds + 1,
                remaining_model_calls=max(
                    0,
                    policy.max_model_calls - budget.model_calls,
                ),
                remaining_cost_usd=max(
                    0.0,
                    policy.max_cost_usd - budget.cost_usd,
                ),
                remaining_wall_time_seconds=max(
                    0.0,
                    policy.max_wall_time_seconds - budget.last_elapsed,
                ),
            )
            blocker = budget.pre_call_blocker(self._driver, revision_request)
            if blocker is not None:
                capability_receipts.append(
                    self._budget_capability_receipt(
                        blocker,
                        revision_request.request_sha256,
                    )
                )
                return finish(
                    "blocked_capability",
                    active_findings=tuple(active),
                    blockers=(blocker,),
                )
            raw_revision = self._driver.generate(revision_request)
            if not isinstance(raw_revision, RevisionResult):
                raise TypeError("artifact revision returned a media-generation result")
            revision = raw_revision
            if revision.model_route is not None:
                model_routes.append(revision.model_route)
            post_call_blocker = budget.record_call(revision.cost_usd)
            if post_call_blocker is not None:
                capability_receipts.append(
                    self._budget_capability_receipt(
                        post_call_blocker,
                        revision_request.request_sha256,
                    )
                )
                return finish(
                    "blocked_capability",
                    active_findings=tuple(active),
                    blockers=(post_call_blocker,),
                )
            if revision.status != "completed" or revision.candidate is None:
                reason = revision.unavailable_reason or "artifact_revision_unavailable"
                capability_receipts.append(
                    CapabilityReceipt(
                        capability="semantic_review",
                        status="unavailable",
                        reason=reason,
                        request_sha256=revision_request.request_sha256,
                    )
                )
                return finish(
                    "blocked_capability",
                    active_findings=tuple(active),
                    blockers=(reason,),
                )
            revised = revision.candidate
            candidates.append(revised)
            revision_contract_blocker = self._revision_contract_blocker(
                current,
                revised,
                tuple(active),
                revision_request,
                revision,
            )
            if revision_contract_blocker is not None:
                persistent_blockers.append(revision_contract_blocker)
                decide(
                    "revision_required",
                    round_index=round_index,
                    candidate_sha256=revised.candidate_sha256,
                    blockers=(revision_contract_blocker,),
                )
                continue
            if revised.content_sha256 == current.content_sha256:
                persistent_blockers.append("revision_byte_identical")
                decide(
                    "revision_required",
                    round_index=round_index,
                    candidate_sha256=revised.candidate_sha256,
                    blockers=("revision_byte_identical",),
                )
                continue

            stale_findings = self._deterministic_reviewer(revised, context)
            if stale_findings:
                findings.extend(stale_findings)
                persistent_blockers.extend(item.finding_id for item in stale_findings)
                decide(
                    "deterministic_check",
                    round_index=round_index,
                    candidate_sha256=revised.candidate_sha256,
                    round_findings=stale_findings,
                    blockers=tuple(item.finding_id for item in stale_findings),
                )
                continue
            current = revised
            revision_rounds += 1

        raise AssertionError("review state machine exhausted without terminal receipt")

    @staticmethod
    def _validate_review(
        review: CriticReview,
        request: CriticRequest,
        context: ReviewContextBinding,
    ) -> tuple[tuple[ReviewFinding, ...], tuple[ReviewFinding, ...]]:
        contract_findings: list[ReviewFinding] = []

        def contract_finding(code: str, message: str) -> None:
            contract_findings.append(
                ReviewFinding(
                    finding_id=code,
                    stage=request.stage,
                    rubric="critic_contract",
                    severity="critical",
                    message=message,
                    candidate_sha256=request.candidate.candidate_sha256,
                    context_binding_sha256=context.binding_sha256,
                    evidence_ids=(),
                    screenshot_sha256=(
                        request.candidate.screenshot.screenshot_sha256
                        if request.candidate.screenshot is not None
                        else None
                    ),
                )
            )

        try:
            review.verify_integrity()
        except ValueError:
            contract_finding(
                "critic_review_hash_mismatch",
                "Critic response hash does not match its portable payload.",
            )
        expected_screenshot = (
            request.candidate.screenshot.screenshot_sha256
            if request.candidate.screenshot is not None
            else None
        )
        if (
            review.stage != request.stage
            or review.candidate_sha256 != request.candidate.candidate_sha256
            or review.context_binding_sha256 != context.binding_sha256
            or review.screenshot_sha256 != expected_screenshot
            or review.model_route.request_sha256 != request.request_sha256
        ):
            contract_finding(
                "critic_binding_mismatch",
                "Critic response is not bound to the exact candidate and context.",
            )

        accepted: list[ReviewFinding] = []
        for finding in review.findings:
            try:
                finding.verify_integrity()
            except ValueError:
                contract_finding(
                    "critic_finding_hash_mismatch",
                    "Critic finding hash does not match its portable payload.",
                )
                continue
            if (
                finding.stage != request.stage
                or finding.candidate_sha256 != request.candidate.candidate_sha256
                or finding.context_binding_sha256 != context.binding_sha256
                or (
                    finding.screenshot_sha256 is not None
                    and finding.screenshot_sha256 != expected_screenshot
                )
            ):
                contract_finding(
                    "critic_finding_binding_mismatch",
                    "Critic finding is bound to another review target.",
                )
                continue
            if not set(finding.evidence_ids).issubset(context.evidence_ids):
                contract_finding(
                    "critic_evidence_outside_context",
                    "Critic cited evidence outside the exact review context.",
                )
                continue
            if set(finding.evidence_ids).intersection(context.generated_asset_ids):
                contract_finding(
                    "critic_generated_media_as_evidence",
                    "Critic attempted to use generated media as evidence.",
                )
                continue
            accepted.append(finding)
        if review.status == "pass" and review.findings:
            contract_finding(
                "critic_pass_with_findings",
                "Critic cannot pass while returning unresolved findings.",
            )
        if review.status == "needs_revision" and not review.findings:
            contract_finding(
                "critic_revision_without_findings",
                "Critic requested revision without a finding to direct it.",
            )
        if review.status == "invalid":
            contract_finding(
                "critic_status_invalid",
                "Critic returned an invalid response status.",
            )
        return tuple(accepted), tuple(contract_findings)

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
        ):
            return "revision_model_route_mismatch"
        if revised.parent_candidate_sha256 != current.candidate_sha256:
            return "revision_parent_candidate_mismatch"
        active_ids = {item.finding_id for item in active_findings}
        addressed = set(revised.addressed_finding_ids)
        if not addressed or not addressed.issubset(active_ids):
            return "revision_not_finding_directed"
        if revised.artifact_id != current.artifact_id:
            return "revision_artifact_mismatch"
        if revised.context_binding_sha256 != current.context_binding_sha256:
            return "revision_context_mismatch"
        return None

    @staticmethod
    def _budget_capability_receipt(
        blocker: str,
        request_sha256: str,
    ) -> CapabilityReceipt:
        return CapabilityReceipt(
            capability=(
                "wall_time_budget"
                if blocker == "wall_time_budget_exhausted"
                else "model_budget"
            ),
            status="exhausted",
            reason=blocker,
            request_sha256=request_sha256,
        )


__all__ = ["ArtifactReviewLoop", "load_review_policy"]
