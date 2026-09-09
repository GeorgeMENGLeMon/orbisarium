from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError

from getinfo.multimodal import (
    ArtifactCandidate,
    ArtifactReviewLoop,
    ArtifactReviewReceipt,
    CriticRequest,
    CriticReview,
    GeneratedMediaAsset,
    GeneratedMediaCoordinator,
    GeneratedMediaIntent,
    GeneratedMediaReceipt,
    GraphManifestBinding,
    MediaCapabilities,
    MediaGenerationRequest,
    MediaGenerationResult,
    ModelCallEstimate,
    ModelRoute,
    ReviewContextBinding,
    ReviewPolicy,
    RevisionRequest,
    RevisionResult,
    ScreenshotRecord,
    capture_candidate_screenshot,
)
from getinfo.paper_atlas.svg_renderer import (
    AtlasGraphManifest,
    RenderedAtlas,
    render_svg,
)
from getinfo.paper_atlas.visual_spec import (
    PaperAtlasVisualSpec,
    VisualEdge,
    VisualFallbackRow,
    VisualNode,
)


SHA_A = "a" * 64
SHA_B = "b" * 64
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQ"
    "VR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _sha256(value: str | bytes) -> str:
    payload = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(payload).hexdigest()


def _context(
    *,
    artifact_id: str = "artifact-round-2",
    snapshot_sha256: str = SHA_A,
    evidence_sha256: str = SHA_B,
) -> ReviewContextBinding:
    return ReviewContextBinding(
        review_id="review-round-2",
        artifact_id=artifact_id,
        snapshot_id="snapshot-round-2",
        snapshot_sha256=snapshot_sha256,
        evidence_ids=("evidence-1", "evidence-2"),
        evidence_sha256=evidence_sha256,
    )


def _policy(**updates: Any) -> ReviewPolicy:
    values: dict[str, Any] = {
        "min_revision_rounds": 2,
        "max_rounds": 3,
        "max_model_calls": 12,
        "max_cost_usd": 10.0,
        "max_wall_time_seconds": 30.0,
    }
    values.update(updates)
    return ReviewPolicy(**values)


def _route(request_sha256: str, capability: str) -> ModelRoute:
    return ModelRoute(
        provider="fixture",
        model="fixture-model",
        capability=capability,
        request_sha256=request_sha256,
        config_revision="round-2",
    )


def _report_candidate(
    context: ReviewContextBinding,
    *,
    candidate_id: str = "candidate-0",
    content: str = "Initial evidence-bound report.",
    parent_candidate_sha256: str | None = None,
    addressed_finding_ids: tuple[str, ...] = (),
) -> ArtifactCandidate:
    candidate = ArtifactCandidate(
        candidate_id=candidate_id,
        artifact_id=context.artifact_id,
        artifact_type="report",
        media_type="text/markdown",
        content=content,
        content_encoding="utf-8",
        content_sha256=_sha256(content),
        context_binding_sha256=context.binding_sha256,
        evidence_ids=context.evidence_ids,
        parent_candidate_sha256=parent_candidate_sha256,
        addressed_finding_ids=addressed_finding_ids,
    )
    screenshot = capture_candidate_screenshot(
        screenshot_id=f"screenshot-{candidate_id}",
        candidate=candidate,
        context=context,
    )
    return ArtifactCandidate.model_validate(
        {
            **candidate.model_dump(mode="json"),
            "screenshot": screenshot.model_dump(mode="json"),
            "candidate_sha256": "",
        }
    )


def _visual_spec() -> PaperAtlasVisualSpec:
    nodes = (
        VisualNode(
            id="paper-a",
            short_label="A",
            full_label="Paper A",
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=("evidence-1",),
            evidence_links=("https://example.test/evidence-1",),
            x=120.0,
            y=120.0,
            width=100.0,
            height=50.0,
            is_focus=True,
        ),
        VisualNode(
            id="paper-b",
            short_label="B",
            full_label="Paper B",
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=("evidence-2",),
            evidence_links=("https://example.test/evidence-2",),
            x=360.0,
            y=120.0,
            width=100.0,
            height=50.0,
        ),
    )
    edges = (
        VisualEdge(
            id="edge-a-b",
            source_id="paper-a",
            target_id="paper-b",
            relation="extends",
            claim_type="fact",
            stroke_style="solid",
            confidence=1.0,
            evidence_ids=("evidence-1", "evidence-2"),
            evidence_links=(
                "https://example.test/evidence-1",
                "https://example.test/evidence-2",
            ),
            explanation="Paper B extends Paper A.",
            route_points=((170.0, 120.0), (310.0, 120.0)),
            label_x=240.0,
            label_y=120.0,
            label_width=46.0,
            label_height=20.0,
        ),
    )
    fallback_rows = (
        VisualFallbackRow(
            kind="node",
            id="paper-a",
            label="Paper A",
            short_label="A",
            node_type="paper",
            relation=None,
            source_id=None,
            target_id=None,
            claim_type="fact",
            stroke_style=None,
            confidence=1.0,
            explanation="Paper A. paper with fact support.",
            evidence_ids=("evidence-1",),
            evidence_links=("https://example.test/evidence-1",),
        ),
        VisualFallbackRow(
            kind="node",
            id="paper-b",
            label="Paper B",
            short_label="B",
            node_type="paper",
            relation=None,
            source_id=None,
            target_id=None,
            claim_type="fact",
            stroke_style=None,
            confidence=1.0,
            explanation="Paper B. paper with fact support.",
            evidence_ids=("evidence-2",),
            evidence_links=("https://example.test/evidence-2",),
        ),
        VisualFallbackRow(
            kind="edge",
            id="edge-a-b",
            label="extends",
            short_label="extends",
            node_type=None,
            relation="extends",
            source_id="paper-a",
            target_id="paper-b",
            claim_type="fact",
            stroke_style="solid",
            confidence=1.0,
            explanation="Paper B extends Paper A.",
            evidence_ids=("evidence-1", "evidence-2"),
            evidence_links=(
                "https://example.test/evidence-1",
                "https://example.test/evidence-2",
            ),
        ),
    )
    payload = {
        "atlas_id": "atlas-round-2",
        "view": "lineage",
        "focus_id": "paper-a",
        "width": 640,
        "height": 360,
        "layout_seed": "round-2",
        "nodes": [item.model_dump(mode="json") for item in nodes],
        "edges": [item.model_dump(mode="json") for item in edges],
        "accessible_description": "A deterministic paper lineage.",
        "fallback_rows": [
            item.model_dump(mode="json")
            for item in fallback_rows
        ],
    }
    spec_sha256 = hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return PaperAtlasVisualSpec(**payload, spec_sha256=spec_sha256)


class ArtifactDriver:
    def __init__(
        self,
        *,
        review_factory: Callable[[CriticRequest], object] | None = None,
        review_cost_usd: float = 0.0,
        after_review: Callable[[CriticRequest], None] | None = None,
    ) -> None:
        self.review_factory = review_factory
        self.review_cost_usd = review_cost_usd
        self.after_review = after_review
        self.revisions = 0

    def capabilities(self) -> MediaCapabilities:
        return MediaCapabilities(
            semantic_review=True,
            vision_review=True,
            image_generation=True,
        )

    def estimate(self, _request: object) -> ModelCallEstimate:
        return ModelCallEstimate(estimated_cost_usd=0.0)

    def review(self, request: CriticRequest) -> object:
        if self.after_review is not None:
            self.after_review(request)
        if self.review_factory is not None:
            return self.review_factory(request)
        return CriticReview(
            stage=request.stage,
            status="pass",
            candidate_sha256=request.candidate.candidate_sha256,
            context_binding_sha256=request.context.binding_sha256,
            screenshot_sha256=(
                request.candidate.screenshot.screenshot_sha256
                if request.candidate.screenshot is not None
                else None
            ),
            model_route=_route(request.request_sha256, request.stage),
            cost_usd=self.review_cost_usd,
        )

    def generate(self, request: object) -> RevisionResult:
        assert isinstance(request, RevisionRequest)
        self.revisions += 1
        revised = _report_candidate(
            request.context,
            candidate_id=f"candidate-{self.revisions}",
            content=f"{request.candidate.content}\nRevision {self.revisions}.",
            parent_candidate_sha256=request.candidate.candidate_sha256,
            addressed_finding_ids=tuple(
                finding.finding_id for finding in request.findings
            ),
        )
        return RevisionResult(
            status="completed",
            candidate=revised,
            model_route=_route(request.request_sha256, "artifact_revision"),
            cost_usd=0.0,
        )


def _artifact_receipt() -> ArtifactReviewReceipt:
    context = _context()
    return ArtifactReviewLoop(ArtifactDriver()).run(
        _report_candidate(context),
        policy=_policy(),
        context=context,
    )


def _intent(context: ReviewContextBinding) -> GeneratedMediaIntent:
    return GeneratedMediaIntent(
        intent_id="intent-round-2",
        artifact_id=context.artifact_id,
        purpose="Explain the evidence without establishing facts.",
        prompt="Create a compact evidence-bound visual explanation.",
        media_type="image/png",
        requested_candidates=2,
        input_evidence_ids=context.evidence_ids,
        context_binding_sha256=context.binding_sha256,
        version=1,
    )


def _asset(
    intent: GeneratedMediaIntent,
    route: ModelRoute,
    *,
    index: int,
) -> GeneratedMediaAsset:
    return GeneratedMediaAsset.from_bytes(
        asset_id=f"asset-{index}",
        intent_sha256=intent.intent_sha256,
        version=intent.version,
        content=PNG_BYTES + bytes([index]),
        media_type="image/png",
        input_evidence_ids=intent.input_evidence_ids,
        provider=route.provider,
        model=route.model,
        model_route_sha256=route.route_sha256,
        created_at="2026-07-27T00:00:00Z",
    )


class MediaDriver:
    def __init__(
        self,
        *,
        generated_result: object | None = None,
        review_result: object | None = None,
        after_review: Callable[[CriticRequest], None] | None = None,
    ) -> None:
        self.generated_result = generated_result
        self.review_result = review_result
        self.after_review = after_review

    def capabilities(self) -> MediaCapabilities:
        return MediaCapabilities(
            semantic_review=True,
            vision_review=True,
            image_generation=True,
        )

    def estimate(self, _request: object) -> ModelCallEstimate:
        return ModelCallEstimate(estimated_cost_usd=0.0)

    def generate(self, request: object) -> object:
        if self.generated_result is not None:
            return self.generated_result
        assert isinstance(request, MediaGenerationRequest)
        route = _route(request.request_sha256, "image_generation")
        return MediaGenerationResult(
            status="completed",
            intent_sha256=request.intent.intent_sha256,
            assets=tuple(
                _asset(request.intent, route, index=index)
                for index in range(request.intent.requested_candidates)
            ),
            model_route=route,
            cost_usd=0.0,
        )

    def review(self, request: CriticRequest) -> object:
        if self.after_review is not None:
            self.after_review(request)
        if self.review_result is not None:
            return self.review_result
        return CriticReview(
            stage="visual_critic",
            status="pass",
            candidate_sha256=request.candidate.candidate_sha256,
            context_binding_sha256=request.context.binding_sha256,
            screenshot_sha256=None,
            model_route=_route(request.request_sha256, "visual_critic"),
            cost_usd=0.0,
        )


def _generated_receipt() -> GeneratedMediaReceipt:
    context = _context(artifact_id="generated-round-2")
    return GeneratedMediaCoordinator(MediaDriver()).run(
        _intent(context),
        context=context,
        policy=_policy(),
    )


def test_graph_binding_rejects_forged_rendered_atlas_and_uses_complete_output() -> None:
    spec = _visual_spec()
    trusted = render_svg(spec)
    binding = GraphManifestBinding.from_trusted_renderer(
        source_spec=spec,
        rendered_atlas=trusted,
    )
    assert binding.candidate_content_sha256 == trusted.content_sha256

    fake_bytes = b"<svg><text>NO ATLAS NODES OR EDGES</text></svg>"
    forged = RenderedAtlas(
        svg_bytes=fake_bytes,
        content_sha256=_sha256(fake_bytes),
        manifest=AtlasGraphManifest(
            atlas_id=trusted.manifest.atlas_id,
            view=trusted.manifest.view,
            focus_id=trusted.manifest.focus_id,
            spec_sha256=trusted.manifest.spec_sha256,
            node_ids=trusted.manifest.node_ids,
            edge_ids=trusted.manifest.edge_ids,
            evidence_ids=trusted.manifest.evidence_ids,
        ),
    )
    with pytest.raises(ValidationError, match="trusted renderer|rendered output"):
        GraphManifestBinding.from_trusted_renderer(
            source_spec=spec,
            rendered_atlas=forged,
        )


def test_screenshot_requires_real_png_and_exact_candidate_capture_binding() -> None:
    with pytest.raises(ValidationError, match="PNG|signature"):
        ScreenshotRecord(
            screenshot_id="fake-screenshot",
            image_base64=base64.b64encode(b"not a real screenshot").decode("ascii"),
            content_sha256=_sha256(b"not a real screenshot"),
            candidate_media_type="text/markdown",
            candidate_content_sha256=_sha256(b"candidate"),
            graph_manifest_sha256=None,
            snapshot_sha256=SHA_A,
            evidence_sha256=SHA_B,
            capture_recipe="forged",
            capture_tool="caller",
            capture_tool_version="unverified",
            viewport_width=1200,
            viewport_height=1600,
            image_width=1200,
            image_height=1600,
            document_width=1200,
            document_height=1600,
            segment_count=1,
            segment_limit=8,
            segments=(
                {
                    "segment_index": 0,
                    "offset_y": 0,
                    "image_base64": base64.b64encode(
                        b"not a real screenshot"
                    ).decode("ascii"),
                    "content_sha256": _sha256(b"not a real screenshot"),
                    "image_width": 1200,
                    "image_height": 1600,
                },
            ),
        )

    with pytest.raises(ValidationError, match="viewport|canonical"):
        ScreenshotRecord(
            screenshot_id="caller-supplied-real-png",
            image_base64=base64.b64encode(PNG_BYTES).decode("ascii"),
            content_sha256=_sha256(PNG_BYTES),
            candidate_media_type="text/markdown",
            candidate_content_sha256=_sha256(b"candidate"),
            graph_manifest_sha256=None,
            snapshot_sha256=SHA_A,
            evidence_sha256=SHA_B,
            capture_recipe="caller-supplied",
            capture_tool="caller",
            capture_tool_version="unverified",
            viewport_width=1,
            viewport_height=1,
            image_width=1,
            image_height=1,
            document_width=1,
            document_height=1,
            segment_count=1,
            segment_limit=8,
            segments=(
                {
                    "segment_index": 0,
                    "offset_y": 0,
                    "image_base64": base64.b64encode(PNG_BYTES).decode("ascii"),
                    "content_sha256": _sha256(PNG_BYTES),
                    "image_width": 1,
                    "image_height": 1,
                },
            ),
        )


def test_artifact_receipt_persists_exact_two_critic_requests_per_round() -> None:
    receipt = _artifact_receipt()

    assert len(receipt.critic_requests) == receipt.review_rounds * 2
    for candidate in receipt.candidates:
        requests = [
            request
            for request in receipt.critic_requests
            if request.candidate.candidate_sha256 == candidate.candidate_sha256
        ]
        reviews = [
            review
            for review in receipt.critic_reviews
            if review.candidate_sha256 == candidate.candidate_sha256
        ]
        assert [request.stage for request in requests] == [
            "semantic_critic",
            "visual_critic",
        ]
        assert [review.stage for review in reviews] == [
            "semantic_critic",
            "visual_critic",
        ]
        for request, review in zip(requests, reviews, strict=True):
            decision = next(
                item
                for item in receipt.decisions
                if item.state == request.stage
                and item.candidate_sha256 == candidate.candidate_sha256
            )
            assert decision.request_sha256 == request.request_sha256
            assert decision.review_sha256 == review.review_sha256
            assert decision.context_binding_sha256 == request.context.binding_sha256
            assert decision.rubric_sha256 == _sha256(
                json.dumps(
                    request.rubric,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )


def test_artifact_replay_rejects_revision_candidate_with_no_critic_pair() -> None:
    receipt = _artifact_receipt()
    middle = receipt.candidates[1].candidate_sha256
    payload = receipt.model_dump(mode="json")
    payload["critic_requests"] = [
        item
        for item in payload["critic_requests"]
        if item["candidate"]["candidate_sha256"] != middle
    ]
    payload["critic_reviews"] = [
        item
        for item in payload["critic_reviews"]
        if item["candidate_sha256"] != middle
    ]
    payload["receipt_sha256"] = ""

    with pytest.raises(ValidationError, match="critic|review"):
        ArtifactReviewReceipt.model_validate(payload)


def test_generated_critic_rejects_other_context_and_weakened_rubric_on_replay() -> None:
    receipt = _generated_receipt()
    wrong_context = _context(
        artifact_id="generated-round-2",
        snapshot_sha256="c" * 64,
        evidence_sha256="d" * 64,
    )
    weakened = tuple(
        request.model_copy(
            update={
                "context": wrong_context,
                "rubric": ("legibility",),
                "request_sha256": "",
            }
        )
        for request in receipt.review_requests
    )
    tampered = receipt.model_copy(
        update={
            "review_requests": weakened,
            "receipt_sha256": "",
        }
    )

    assert tampered.publishable is False
    with pytest.raises((ValidationError, ValueError), match="context|rubric"):
        tampered.assert_publishable()


def test_generated_replay_rejects_forged_provider_model_and_route() -> None:
    receipt = _generated_receipt()
    assert receipt.generation_result is not None

    def forge_asset(asset: GeneratedMediaAsset) -> GeneratedMediaAsset:
        unhashed = asset.model_copy(
            update={
                "provider": "forged-provider",
                "model": "forged-model",
                "provenance_sha256": "",
            }
        )
        return unhashed.model_copy(
            update={
                "provenance_sha256": unhashed.expected_record_sha256(),
            }
        )

    forged_assets = tuple(forge_asset(asset) for asset in receipt.assets)
    forged_result = receipt.generation_result.model_copy(
        update={
            "assets": forged_assets,
            "result_sha256": "",
        }
    )
    payload = receipt.model_dump(mode="json")
    payload["assets"] = [
        item.model_dump(mode="json") for item in forged_assets
    ]
    payload["generation_result"] = forged_result.model_dump(mode="json")
    payload["receipt_sha256"] = ""

    with pytest.raises(ValidationError, match="provider|model|route"):
        GeneratedMediaReceipt.model_validate(payload)


@pytest.mark.parametrize("kind", ["artifact_review", "generated_media"])
def test_model_construct_driver_output_becomes_failed_provider_receipt(
    kind: str,
) -> None:
    if kind == "artifact_review":
        context = _context()
        malformed = CriticReview.model_construct(
            stage="semantic_critic",
            status="pass",
            candidate_sha256="a" * 64,
            context_binding_sha256=context.binding_sha256,
            screenshot_sha256=None,
            findings=(),
            model_route=None,
            cost_usd=0.0,
            review_sha256="",
        )
        receipt = ArtifactReviewLoop(
            ArtifactDriver(review_factory=lambda _request: malformed)
        ).run(_report_candidate(context), policy=_policy(), context=context)
        assert receipt.status == "failed_provider"
        assert "driver_review_malformed" in receipt.blockers
        ArtifactReviewReceipt.model_validate_json(receipt.model_dump_json())
        return

    context = _context(artifact_id="generated-round-2")
    malformed_result = MediaGenerationResult.model_construct(
        status="completed",
        intent_sha256="a" * 64,
        assets=(),
        model_route=None,
        cost_usd=0.0,
        unavailable_reason=None,
        result_sha256="",
    )
    receipt = GeneratedMediaCoordinator(
        MediaDriver(generated_result=malformed_result)
    ).run(_intent(context), context=context, policy=_policy())
    assert receipt.status == "failed_provider"
    assert "driver_generation_malformed" in receipt.blockers
    GeneratedMediaReceipt.model_validate_json(receipt.model_dump_json())


def test_post_call_cost_overrun_keeps_review_and_returns_blocked_receipt() -> None:
    context = _context()
    receipt = ArtifactReviewLoop(
        ArtifactDriver(review_cost_usd=11.0)
    ).run(
        _report_candidate(context),
        policy=_policy(max_cost_usd=10.0),
        context=context,
    )

    assert receipt.status == "blocked_budget"
    assert "model_cost_budget_exhausted" in receipt.blockers
    assert len(receipt.critic_requests) == 1
    assert len(receipt.critic_reviews) == 1
    ArtifactReviewReceipt.model_validate_json(receipt.model_dump_json())


class FinalizationClock:
    def __init__(self) -> None:
        self.reads = 0
        self.armed = False
        self.reads_after_arm = 0

    def __call__(self) -> float:
        self.reads += 1
        if not self.armed:
            return 0.0
        self.reads_after_arm += 1
        return 2.0 if self.reads_after_arm >= 2 else 0.0

    def arm_on_second_asset(self, request: CriticRequest) -> None:
        if request.candidate.candidate_id == "asset-1":
            self.armed = True
            self.reads_after_arm = 0


def test_finalization_wall_overrun_returns_atomic_blocked_receipt() -> None:
    context = _context(artifact_id="generated-round-2")
    clock = FinalizationClock()
    receipt = GeneratedMediaCoordinator(
        MediaDriver(after_review=clock.arm_on_second_asset),
        clock=clock,
    ).run(
        _intent(context),
        context=context,
        policy=_policy(max_wall_time_seconds=1.0),
    )

    assert receipt.status == "blocked_budget"
    assert "wall_time_budget_exhausted" in receipt.blockers
    assert receipt.selection is None
    GeneratedMediaReceipt.model_validate_json(receipt.model_dump_json())


def test_publication_boundary_revalidates_model_copy_tampering() -> None:
    artifact = _artifact_receipt()
    tampered_artifact = artifact.model_copy(
        update={
            "final_candidate_sha256": artifact.candidates[0].candidate_sha256,
        }
    )
    assert tampered_artifact.publishable is False
    with pytest.raises((ValidationError, ValueError)):
        tampered_artifact.assert_publishable()

    generated = _generated_receipt()
    tampered_generated = generated.model_copy(
        update={
            "assets": (),
            "selection": None,
        }
    )
    assert tampered_generated.publishable is False
    with pytest.raises((ValidationError, ValueError)):
        tampered_generated.assert_publishable()
