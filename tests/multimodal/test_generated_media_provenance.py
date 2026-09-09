from __future__ import annotations

import base64

from getinfo.multimodal import (
    CriticRequest,
    CriticReview,
    GeneratedMediaAsset,
    GeneratedMediaCoordinator,
    GeneratedMediaIntent,
    MediaCapabilities,
    MediaGenerationRequest,
    MediaGenerationResult,
    ModelCallEstimate,
    ModelRoute,
    ReviewContextBinding,
    ReviewFinding,
    ReviewPolicy,
    RevisionRequest,
    RevisionResult,
    assert_no_generated_evidence,
)


SHA_A = "a" * 64
SHA_B = "b" * 64
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQ"
    "VR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _context() -> ReviewContextBinding:
    return ReviewContextBinding(
        review_id="media-review-1",
        artifact_id="atlas-1",
        snapshot_id="snapshot-1",
        snapshot_sha256=SHA_A,
        evidence_ids=("evidence-1", "evidence-2"),
        evidence_sha256=SHA_B,
    )


def _intent(context: ReviewContextBinding) -> GeneratedMediaIntent:
    return GeneratedMediaIntent(
        intent_id="intent-1",
        artifact_id=context.artifact_id,
        purpose="Explain the method lineage without adding factual claims.",
        prompt="A clean explanatory image with no factual text.",
        media_type="image/png",
        requested_candidates=3,
        input_evidence_ids=context.evidence_ids,
        context_binding_sha256=context.binding_sha256,
        version=1,
    )


def _asset(
    intent: GeneratedMediaIntent,
    *,
    asset_id: str,
    content: bytes,
    model_route_sha256: str = "c" * 64,
) -> GeneratedMediaAsset:
    return GeneratedMediaAsset.from_bytes(
        asset_id=asset_id,
        intent_sha256=intent.intent_sha256,
        version=1,
        content=content,
        media_type="image/png",
        input_evidence_ids=intent.input_evidence_ids,
        provider="fixture",
        model="fixture-image-generator",
        model_route_sha256=model_route_sha256,
        created_at="2026-07-26T00:00:00Z",
    )


class GeneratedMediaDriver:
    def __init__(self, *, image_generation: bool) -> None:
        self.image_generation = image_generation
        self.generate_calls = 0
        self.review_calls = 0

    def capabilities(self) -> MediaCapabilities:
        return MediaCapabilities(
            semantic_review=True,
            vision_review=True,
            image_generation=self.image_generation,
            unavailable_reasons=(
                () if self.image_generation else ("image_generation_not_configured",)
            ),
        )

    def estimate(
        self,
        request: CriticRequest | RevisionRequest | MediaGenerationRequest,
    ) -> ModelCallEstimate:
        return ModelCallEstimate(estimated_cost_usd=0.0)

    def generate(
        self,
        request: RevisionRequest | MediaGenerationRequest,
    ) -> RevisionResult | MediaGenerationResult:
        assert isinstance(request, MediaGenerationRequest)
        self.generate_calls += 1
        route = ModelRoute(
            provider="fixture",
            model="fixture-image-generator",
            capability="image_generation",
            request_sha256=request.request_sha256,
            config_revision="fixture-v1",
        )
        assets = tuple(
            _asset(
                request.intent,
                asset_id=f"generated-{index}",
                content=PNG_BYTES + bytes((index,)),
                model_route_sha256=route.route_sha256,
            )
            for index in range(1, request.intent.requested_candidates + 1)
        )
        return MediaGenerationResult(
            status="completed",
            intent_sha256=request.intent.intent_sha256,
            assets=assets,
            model_route=route,
            cost_usd=0.0,
        )

    def review(self, request: CriticRequest) -> CriticReview:
        self.review_calls += 1
        assert request.candidate.artifact_type == "generated_image"
        findings: tuple[ReviewFinding, ...] = ()
        if request.candidate.candidate_id == "generated-1":
            findings = (
                ReviewFinding(
                    finding_id="visual-defect-generated-1",
                    stage="visual_critic",
                    rubric="visual_defects",
                    severity="critical",
                    message="Visible generation defect.",
                    candidate_sha256=request.candidate.candidate_sha256,
                    context_binding_sha256=request.context.binding_sha256,
                    evidence_ids=("evidence-1",),
                    screenshot_sha256=None,
                ),
            )
        return CriticReview(
            stage="visual_critic",
            status="needs_revision" if findings else "pass",
            candidate_sha256=request.candidate.candidate_sha256,
            context_binding_sha256=request.context.binding_sha256,
            screenshot_sha256=None,
            findings=findings,
            model_route=ModelRoute(
                provider="fixture",
                model="fixture-vision-reviewer",
                capability="visual_critic",
                request_sha256=request.request_sha256,
                config_revision="fixture-v1",
            ),
            cost_usd=0.0,
        )


def _policy() -> ReviewPolicy:
    return ReviewPolicy(
        min_revision_rounds=2,
        max_rounds=3,
        max_model_calls=12,
        max_cost_usd=2.0,
        max_wall_time_seconds=30.0,
    )


def test_generated_asset_is_explanation_only_evidence_bound_versioned_and_hashed() -> None:
    context = _context()
    intent = _intent(context)
    asset = _asset(intent, asset_id="generated-1", content=PNG_BYTES)

    assert asset.artifact_role == "explanation_only"
    assert asset.establishes_facts is False
    assert asset.can_be_evidence is False
    assert asset.input_evidence_ids == context.evidence_ids
    assert asset.version == 1
    assert len(asset.content_sha256) == 64
    assert len(asset.provenance_sha256) == 64

    try:
        assert_no_generated_evidence(("generated-1",), (asset,))
    except ValueError as exc:
        assert "generated-1" in str(exc)
    else:
        raise AssertionError("generated media was accepted as an evidence source")


def test_unavailable_image_generation_queues_request_without_fake_asset() -> None:
    context = _context()
    driver = GeneratedMediaDriver(image_generation=False)

    receipt = GeneratedMediaCoordinator(driver).run(
        _intent(context),
        context=context,
        policy=_policy(),
    )

    assert receipt.status == "queued_capability_unavailable"
    assert receipt.assets == ()
    assert receipt.selection is None
    assert receipt.queued_request is not None
    assert receipt.queued_request.capability_receipt.status == "unavailable"
    assert "image_generation_not_configured" in receipt.blockers
    assert driver.generate_calls == 0


def test_two_to_four_candidates_share_one_intent_and_one_is_selected() -> None:
    context = _context()
    intent = _intent(context)
    driver = GeneratedMediaDriver(image_generation=True)

    receipt = GeneratedMediaCoordinator(driver).run(
        intent,
        context=context,
        policy=_policy(),
    )

    assert receipt.status == "selected"
    assert len(receipt.assets) == 3
    assert {asset.intent_sha256 for asset in receipt.assets} == {intent.intent_sha256}
    assert receipt.selection is not None
    assert receipt.selection.selected_asset_id == "generated-2"
    assert receipt.selection.rejected_asset_ids == ("generated-1", "generated-3")
    assert driver.generate_calls == 1
    assert driver.review_calls == 3
    for asset in receipt.assets:
        assert asset.can_be_evidence is False
        assert asset.asset_id not in context.evidence_ids
