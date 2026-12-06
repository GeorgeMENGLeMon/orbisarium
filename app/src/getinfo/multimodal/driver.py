from __future__ import annotations

import time
from collections.abc import Callable
from typing import Protocol, TypeAlias

from getinfo.multimodal.models import (
    ArtifactCandidate,
    CapabilityReceipt,
    CriticRequest,
    CriticReview,
    GeneratedMediaIntent,
    GeneratedMediaAsset,
    GeneratedMediaReceipt,
    GeneratedMediaSelection,
    MediaCapabilities,
    MediaGenerationRequest,
    MediaGenerationResult,
    ModelCallEstimate,
    QueuedMediaRequest,
    ReviewContextBinding,
    ReviewPolicy,
    RevisionRequest,
    RevisionResult,
)
from getinfo.multimodal.provenance import validate_generated_media_batch


ModelRequest: TypeAlias = CriticRequest | RevisionRequest | MediaGenerationRequest
GenerationResult: TypeAlias = RevisionResult | MediaGenerationResult


class MediaModelDriver(Protocol):
    """Injected provider boundary; implementations may be local, remote, or fixtures."""

    def capabilities(self) -> MediaCapabilities: ...

    def estimate(self, request: ModelRequest) -> ModelCallEstimate: ...

    def review(self, request: CriticRequest) -> CriticReview: ...

    def generate(self, request: RevisionRequest | MediaGenerationRequest) -> GenerationResult: ...


class GeneratedMediaCoordinator:
    def __init__(
        self,
        driver: MediaModelDriver,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._driver = driver
        self._clock = clock or time.monotonic

    def run(
        self,
        intent: GeneratedMediaIntent,
        *,
        context: ReviewContextBinding,
        policy: ReviewPolicy,
    ) -> GeneratedMediaReceipt:
        intent.verify_integrity()
        context.verify_integrity()
        if intent.artifact_id != context.artifact_id:
            raise ValueError("generated media intent belongs to another artifact")
        if intent.context_binding_sha256 != context.binding_sha256:
            raise ValueError("generated media intent has a stale review binding")
        if not set(intent.input_evidence_ids).issubset(context.evidence_ids):
            raise ValueError("generated media intent cites evidence outside the context")

        started = float(self._clock())
        request = MediaGenerationRequest(
            intent=intent,
            context=context,
            remaining_model_calls=policy.max_model_calls,
            remaining_cost_usd=policy.max_cost_usd,
            remaining_wall_time_seconds=policy.max_wall_time_seconds,
        )
        capabilities = self._driver.capabilities()
        if not capabilities.image_generation:
            reason = next(
                iter(capabilities.unavailable_reasons),
                "image_generation_unavailable",
            )
            return self._queued_receipt(request, reason)
        if not capabilities.vision_review:
            reason = next(
                (
                    item
                    for item in capabilities.unavailable_reasons
                    if "vision" in item
                ),
                "vision_review_unavailable",
            )
            return self._queued_receipt(
                request,
                reason,
                capability="vision_review",
            )
        if policy.max_model_calls < 1:
            return GeneratedMediaReceipt(
                intent_sha256=intent.intent_sha256,
                status="blocked_budget",
                assets=(),
                reviews=(),
                selection=None,
                queued_request=None,
                model_calls=0,
                cost_usd=0.0,
                blockers=("model_call_budget_exhausted",),
            )
        estimate = self._driver.estimate(request)
        if estimate.estimated_cost_usd > policy.max_cost_usd:
            return GeneratedMediaReceipt(
                intent_sha256=intent.intent_sha256,
                status="blocked_budget",
                assets=(),
                reviews=(),
                selection=None,
                queued_request=None,
                model_calls=0,
                cost_usd=0.0,
                blockers=("model_cost_budget_exhausted",),
            )
        if float(self._clock()) - started > policy.max_wall_time_seconds:
            return GeneratedMediaReceipt(
                intent_sha256=intent.intent_sha256,
                status="blocked_budget",
                assets=(),
                reviews=(),
                selection=None,
                queued_request=None,
                model_calls=0,
                cost_usd=0.0,
                blockers=("wall_time_budget_exhausted",),
            )

        raw_result = self._driver.generate(request)
        if not isinstance(raw_result, MediaGenerationResult):
            raise TypeError("media generation returned a revision result")
        result = raw_result
        model_calls = 1
        cost_usd = result.cost_usd
        if result.status != "completed":
            reason = result.unavailable_reason or "image_generation_failed"
            return self._queued_receipt(
                request,
                reason,
                model_calls=model_calls,
                cost_usd=cost_usd,
            )
        if result.intent_sha256 != intent.intent_sha256:
            return self._failed_receipt(
                intent,
                result.assets,
                model_calls,
                cost_usd,
                "generated_media_intent_mismatch",
            )
        if result.model_route is None:
            return self._failed_receipt(
                intent,
                result.assets,
                model_calls,
                cost_usd,
                "generated_media_route_missing",
            )
        if result.model_route.request_sha256 != request.request_sha256:
            return self._failed_receipt(
                intent,
                result.assets,
                model_calls,
                cost_usd,
                "generated_media_route_mismatch",
            )
        try:
            validate_generated_media_batch(intent, result.assets, context)
        except ValueError as exc:
            return self._failed_receipt(
                intent,
                result.assets,
                model_calls,
                cost_usd,
                f"generated_media_provenance_invalid:{exc}",
            )
        if any(
            asset.model_route_sha256 != result.model_route.route_sha256
            or asset.provider != result.model_route.provider
            or asset.model != result.model_route.model
            for asset in result.assets
        ):
            return self._failed_receipt(
                intent,
                result.assets,
                model_calls,
                cost_usd,
                "generated_media_route_binding_mismatch",
            )
        if (
            cost_usd > policy.max_cost_usd
            or model_calls > policy.max_model_calls
        ):
            return GeneratedMediaReceipt(
                intent_sha256=intent.intent_sha256,
                status="blocked_budget",
                assets=result.assets,
                reviews=(),
                selection=None,
                queued_request=None,
                model_calls=model_calls,
                cost_usd=cost_usd,
                blockers=("model_budget_exceeded_by_provider",),
            )

        reviews: list[CriticReview] = []
        passing_asset_ids: list[str] = []
        for asset in result.assets:
            elapsed = float(self._clock()) - started
            if elapsed > policy.max_wall_time_seconds:
                return GeneratedMediaReceipt(
                    intent_sha256=intent.intent_sha256,
                    status="blocked_budget",
                    assets=result.assets,
                    reviews=tuple(reviews),
                    selection=None,
                    queued_request=None,
                    model_calls=model_calls,
                    cost_usd=cost_usd,
                    blockers=("wall_time_budget_exhausted",),
                )
            candidate = ArtifactCandidate(
                candidate_id=asset.asset_id,
                artifact_id=context.artifact_id,
                artifact_type="generated_image",
                media_type=asset.media_type,
                content=asset.content_base64,
                content_encoding="base64",
                content_sha256=asset.content_sha256,
                context_binding_sha256=context.binding_sha256,
                evidence_ids=asset.input_evidence_ids,
            )
            review_request = CriticRequest(
                stage="visual_critic",
                candidate=candidate,
                context=context,
                rubric=policy.generated_image_rubric,
                remaining_model_calls=max(0, policy.max_model_calls - model_calls),
                remaining_cost_usd=max(0.0, policy.max_cost_usd - cost_usd),
                remaining_wall_time_seconds=max(
                    0.0,
                    policy.max_wall_time_seconds - elapsed,
                ),
            )
            blocker = self._pre_call_blocker(
                review_request,
                policy=policy,
                model_calls=model_calls,
                cost_usd=cost_usd,
            )
            if blocker is not None:
                return GeneratedMediaReceipt(
                    intent_sha256=intent.intent_sha256,
                    status="blocked_budget",
                    assets=result.assets,
                    reviews=tuple(reviews),
                    selection=None,
                    queued_request=None,
                    model_calls=model_calls,
                    cost_usd=cost_usd,
                    blockers=(blocker,),
                )
            review = self._driver.review(review_request)
            model_calls += 1
            cost_usd += review.cost_usd
            reviews.append(review)
            if cost_usd > policy.max_cost_usd:
                return GeneratedMediaReceipt(
                    intent_sha256=intent.intent_sha256,
                    status="blocked_budget",
                    assets=result.assets,
                    reviews=tuple(reviews),
                    selection=None,
                    queued_request=None,
                    model_calls=model_calls,
                    cost_usd=cost_usd,
                    blockers=("model_cost_budget_exhausted",),
                )
            if self._review_is_valid_pass(review, review_request, context):
                passing_asset_ids.append(asset.asset_id)

        if not passing_asset_ids:
            return GeneratedMediaReceipt(
                intent_sha256=intent.intent_sha256,
                status="failed_quality_gate",
                assets=result.assets,
                reviews=tuple(reviews),
                selection=None,
                queued_request=None,
                model_calls=model_calls,
                cost_usd=cost_usd,
                blockers=("no_generated_candidate_passed_visual_review",),
            )
        selected_id = passing_asset_ids[0]
        selection = GeneratedMediaSelection(
            intent_sha256=intent.intent_sha256,
            selected_asset_id=selected_id,
            rejected_asset_ids=tuple(
                asset.asset_id for asset in result.assets if asset.asset_id != selected_id
            ),
            review_sha256s=tuple(review.review_sha256 for review in reviews),
        )
        return GeneratedMediaReceipt(
            intent_sha256=intent.intent_sha256,
            status="selected",
            assets=result.assets,
            reviews=tuple(reviews),
            selection=selection,
            queued_request=None,
            model_calls=model_calls,
            cost_usd=cost_usd,
            blockers=(),
        )

    def _pre_call_blocker(
        self,
        request: CriticRequest,
        *,
        policy: ReviewPolicy,
        model_calls: int,
        cost_usd: float,
    ) -> str | None:
        if model_calls >= policy.max_model_calls:
            return "model_call_budget_exhausted"
        estimate = self._driver.estimate(request)
        if cost_usd + estimate.estimated_cost_usd > policy.max_cost_usd:
            return "model_cost_budget_exhausted"
        return None

    @staticmethod
    def _review_is_valid_pass(
        review: CriticReview,
        request: CriticRequest,
        context: ReviewContextBinding,
    ) -> bool:
        try:
            review.verify_integrity()
        except ValueError:
            return False
        if (
            review.status != "pass"
            or review.stage != "visual_critic"
            or review.candidate_sha256 != request.candidate.candidate_sha256
            or review.context_binding_sha256 != context.binding_sha256
            or review.screenshot_sha256 is not None
            or review.model_route.request_sha256 != request.request_sha256
            or review.findings
        ):
            return False
        return True

    @staticmethod
    def _queued_receipt(
        request: MediaGenerationRequest,
        reason: str,
        *,
        capability: str = "image_generation",
        model_calls: int = 0,
        cost_usd: float = 0.0,
    ) -> GeneratedMediaReceipt:
        capability = CapabilityReceipt(
            capability=capability,
            status="unavailable",
            reason=reason,
            request_sha256=request.request_sha256,
        )
        queued = QueuedMediaRequest(
            generation_request=request,
            capability_receipt=capability,
        )
        return GeneratedMediaReceipt(
            intent_sha256=request.intent.intent_sha256,
            status="queued_capability_unavailable",
            assets=(),
            reviews=(),
            selection=None,
            queued_request=queued,
            model_calls=model_calls,
            cost_usd=cost_usd,
            blockers=(reason,),
        )

    @staticmethod
    def _failed_receipt(
        intent: GeneratedMediaIntent,
        assets: tuple[GeneratedMediaAsset, ...],
        model_calls: int,
        cost_usd: float,
        blocker: str,
    ) -> GeneratedMediaReceipt:
        return GeneratedMediaReceipt(
            intent_sha256=intent.intent_sha256,
            status="failed_quality_gate",
            assets=assets,
            reviews=(),
            selection=None,
            queued_request=None,
            model_calls=model_calls,
            cost_usd=cost_usd,
            blockers=(blocker,),
        )


__all__ = ["GeneratedMediaCoordinator", "MediaModelDriver"]
