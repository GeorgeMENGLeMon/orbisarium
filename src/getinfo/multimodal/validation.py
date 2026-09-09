from __future__ import annotations

from typing import Literal, TypeVar

from pydantic import BaseModel

from getinfo.multimodal.models import (
    ArtifactCandidate,
    CriticRequest,
    CriticReview,
    GeneratedMediaAsset,
    GeneratedMediaIntent,
    MediaGenerationRequest,
    MediaGenerationResult,
    ModelRoute,
    ReviewContextBinding,
    ReviewFinding,
    ReviewPolicy,
    RevisionRequest,
    RevisionResult,
)
ModelT = TypeVar("ModelT", bound=BaseModel)
ModelOperation = Literal[
    "semantic_critic",
    "visual_critic",
    "artifact_revision",
    "image_generation",
]


def minimum_revision_finding(
    candidate: ArtifactCandidate,
    context: ReviewContextBinding,
    revision_number: int,
) -> ReviewFinding:
    finding = ReviewFinding(
        finding_id=f"minimum_revision_round_{revision_number}_required",
        stage="revision_required",
        rubric="minimum_changed_revision",
        severity="major",
        message=(
            "The artifact is not publishable until another changed, "
            "finding-directed revision is reviewed."
        ),
        candidate_sha256=candidate.candidate_sha256,
        context_binding_sha256=context.binding_sha256,
        evidence_ids=(),
        screenshot_sha256=(
            candidate.screenshot.screenshot_sha256
            if candidate.screenshot is not None
            else None
        ),
    )
    validate_finding_target(
        finding,
        candidate=candidate,
        context=context,
    )
    return finding


def strict_revalidate(value: object, model_type: type[ModelT]) -> ModelT:
    """Round-trip an untrusted typed value through strict Pydantic validation."""

    if type(value) is not model_type:
        raise TypeError(f"expected exact {model_type.__name__}")
    try:
        payload = value.model_dump_json(round_trip=True)
        validated = model_type.model_validate_json(payload)
    except Exception as exc:
        raise ValueError(
            f"malformed {model_type.__name__}: {exc}"
        ) from exc
    verifier = getattr(validated, "verify_integrity", None)
    if verifier is not None:
        try:
            verifier()
        except Exception as exc:
            raise ValueError(
                f"invalid integrity for {model_type.__name__}"
            ) from exc
    return validated


def validate_model_route_operation(
    route: ModelRoute,
    *,
    operation: ModelOperation,
    request_sha256: str,
) -> None:
    route.verify_integrity()
    if route.request_sha256 != request_sha256:
        raise ValueError("model route changed request")
    if route.capability != operation:
        raise ValueError("model route capability contradicts call operation")


def validate_finding_target(
    finding: ReviewFinding,
    *,
    candidate: ArtifactCandidate,
    context: ReviewContextBinding,
) -> None:
    """Bind every finding path to one exact candidate capture and context."""

    finding.verify_integrity()
    if (
        finding.candidate_sha256 != candidate.candidate_sha256
        or finding.context_binding_sha256 != context.binding_sha256
    ):
        raise ValueError("finding targets another candidate or context")
    if not set(finding.evidence_ids).issubset(context.evidence_ids):
        raise ValueError("finding cites evidence outside context")
    if set(finding.evidence_ids).intersection(context.generated_asset_ids):
        raise ValueError("finding used generated media as evidence")
    expected_screenshot = (
        candidate.screenshot.screenshot_sha256
        if candidate.screenshot is not None
        else None
    )
    if finding.screenshot_sha256 != expected_screenshot:
        raise ValueError("finding changed its exact candidate screenshot target")


def validate_critic_exchange(
    request: CriticRequest,
    review: CriticReview,
    *,
    context: ReviewContextBinding,
    expected_rubric: tuple[str, ...],
) -> None:
    """One semantic contract shared by live acceptance and receipt replay."""

    request.verify_integrity()
    review.verify_integrity()
    context.verify_integrity()
    if request.context != context:
        raise ValueError("critic request changed review context")
    if request.context.binding_sha256 != request.candidate.context_binding_sha256:
        raise ValueError("critic request candidate changed context")
    if request.rubric != expected_rubric:
        raise ValueError("critic request changed the exact policy rubric")
    route = strict_revalidate(review.model_route, ModelRoute)
    validate_model_route_operation(
        route,
        operation=request.stage,
        request_sha256=request.request_sha256,
    )
    if (
        review.stage != request.stage
        or review.candidate_sha256 != request.candidate.candidate_sha256
        or review.context_binding_sha256 != context.binding_sha256
    ):
        raise ValueError("critic review is not bound to its exact request")
    expected_screenshot = (
        request.candidate.screenshot.screenshot_sha256
        if request.candidate.screenshot is not None
        else None
    )
    if review.screenshot_sha256 != expected_screenshot:
        raise ValueError("critic review changed screenshot target")
    for finding in review.findings:
        if finding.stage != request.stage:
            raise ValueError("critic finding changed review target")
        validate_finding_target(
            finding,
            candidate=request.candidate,
            context=context,
        )
    if review.status == "pass" and review.findings:
        raise ValueError("passing critic retained findings")
    if review.status == "needs_revision" and not review.findings:
        raise ValueError("revision critic omitted findings")


def validate_generated_result_exchange(
    *,
    request: MediaGenerationRequest,
    result: MediaGenerationResult,
    intent: GeneratedMediaIntent,
    context: ReviewContextBinding,
    allow_quality_mismatch: bool = False,
) -> None:
    """Validate generation and provenance identically live and on replay."""

    request.verify_integrity()
    result.verify_integrity()
    intent.verify_integrity()
    context.verify_integrity()
    if request.intent != intent or request.context != context:
        raise ValueError("generation request changed intent or context")
    if result.intent_sha256 != intent.intent_sha256:
        raise ValueError("generation result changed intent")
    route = result.model_route
    if route is None and result.status == "completed":
        raise ValueError("completed generation result lacks route")
    if route is not None:
        route = strict_revalidate(route, ModelRoute)
        validate_model_route_operation(
            route,
            operation="image_generation",
            request_sha256=request.request_sha256,
        )
    if result.status != "completed":
        if result.assets:
            raise ValueError(
                "non-completed generation exchange cannot contain assets"
            )
        return
    assert route is not None
    if intent.artifact_id != context.artifact_id:
        raise ValueError("generated media intent belongs to another artifact")
    if intent.context_binding_sha256 != context.binding_sha256:
        raise ValueError("generated media intent has a stale context binding")
    if not set(intent.input_evidence_ids).issubset(context.evidence_ids):
        raise ValueError("generated media intent cites evidence outside the context")
    asset_ids = tuple(asset.asset_id for asset in result.assets)
    if len(set(asset_ids)) != len(asset_ids):
        raise ValueError("generated media candidate IDs must be unique")
    for asset in result.assets:
        strict_asset = strict_revalidate(asset, GeneratedMediaAsset)
        if strict_asset.intent_sha256 != intent.intent_sha256:
            raise ValueError("generated media candidate belongs to another intent")
        if strict_asset.input_evidence_ids != intent.input_evidence_ids:
            raise ValueError("generated media candidate changed its evidence binding")
        if (
            strict_asset.artifact_role != "explanation_only"
            or strict_asset.establishes_facts
            or strict_asset.can_be_evidence
        ):
            raise ValueError("generated media provenance is not explanation-only")
        if (
            strict_asset.provider != route.provider
            or strict_asset.model != route.model
            or strict_asset.model_route_sha256 != route.route_sha256
        ):
            raise ValueError(
                "generated asset provider/model/route differs from generation"
            )
    quality_blocker = generated_media_quality_blocker(intent, result.assets)
    if quality_blocker is not None and not allow_quality_mismatch:
        raise ValueError(quality_blocker)


def generated_media_quality_blocker(
    intent: GeneratedMediaIntent,
    assets: tuple[GeneratedMediaAsset, ...],
) -> str | None:
    """Return the first intent-quality mismatch after provenance is trusted."""

    if len(assets) != intent.requested_candidates:
        return "generated candidate count does not match requested candidate count"
    if any(asset.version != intent.version for asset in assets):
        return "generated media candidate version does not match intent"
    if any(asset.media_type != intent.media_type for asset in assets):
        return "generated media candidate media type does not match intent"
    return None


def validate_generated_critic_exchange(
    *,
    request: CriticRequest,
    review: CriticReview,
    intent: GeneratedMediaIntent,
    context: ReviewContextBinding,
    policy: ReviewPolicy,
) -> None:
    validate_critic_exchange(
        request,
        review,
        context=context,
        expected_rubric=policy.generated_image_rubric,
    )
    asset = request.generated_media_asset
    if request.generated_media_intent != intent or asset is None:
        raise ValueError("generated critic lacks exact intent and asset")
    if (
        request.context.binding_sha256
        != intent.context_binding_sha256
        or request.candidate.context_binding_sha256
        != intent.context_binding_sha256
        or request.candidate.evidence_ids != intent.input_evidence_ids
        or asset.input_evidence_ids != intent.input_evidence_ids
    ):
        raise ValueError("generated critic changed context or evidence set")


def validate_revision_result_exchange(
    *,
    request: RevisionRequest,
    result: RevisionResult,
) -> None:
    request.verify_integrity()
    result.verify_integrity()
    route = result.model_route
    if route is None and result.status == "completed":
        raise ValueError("completed revision result lacks route")
    if route is not None:
        route = strict_revalidate(route, ModelRoute)
        validate_model_route_operation(
            route,
            operation="artifact_revision",
            request_sha256=request.request_sha256,
        )
    if result.status != "completed":
        return
    child = result.candidate
    assert child is not None
    if child.parent_candidate_sha256 != request.candidate.candidate_sha256:
        raise ValueError("revision child changed its immediate parent")
    if child.context_binding_sha256 != request.context.binding_sha256:
        raise ValueError("revision child changed review context")
    request_finding_ids = {item.finding_id for item in request.findings}
    addressed = set(child.addressed_finding_ids)
    if not addressed or not addressed.issubset(request_finding_ids):
        raise ValueError(
            "revision child addressed findings outside its exact request"
        )


__all__ = [
    "minimum_revision_finding",
    "strict_revalidate",
    "generated_media_quality_blocker",
    "validate_finding_target",
    "validate_model_route_operation",
    "validate_critic_exchange",
    "validate_generated_critic_exchange",
    "validate_generated_result_exchange",
    "validate_revision_result_exchange",
]
