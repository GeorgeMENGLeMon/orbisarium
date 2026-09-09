from __future__ import annotations

import base64
import hashlib
import io
from collections.abc import Callable
from typing import Any

import pytest
from PIL import Image
from pydantic import ValidationError

from getinfo.multimodal import (
    ArtifactCandidate,
    ArtifactReviewLoop,
    ArtifactReviewReceipt,
    CapabilityReceipt,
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
    ReviewFinding,
    ReviewPolicy,
    RevisionRequest,
    RevisionResult,
    capture_candidate_screenshot,
    deterministic_review_findings,
)
from getinfo.paper_atlas.svg_renderer import render_svg
from getinfo.paper_atlas.visual_spec import (
    PaperAtlasVisualSpec,
)
from tests.multimodal.visual_spec_support import make_test_visual_spec


SHA_A = "a" * 64
SHA_B = "b" * 64
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQ"
    "VR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _sha256(value: str | bytes) -> str:
    payload = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(payload).hexdigest()


def _context(*, artifact_id: str = "artifact-1") -> ReviewContextBinding:
    return ReviewContextBinding(
        review_id="review-corrective",
        artifact_id=artifact_id,
        snapshot_id="snapshot-1",
        snapshot_sha256=SHA_A,
        evidence_ids=("evidence-1", "evidence-2"),
        evidence_sha256=SHA_B,
    )


def _visual_spec(
    *,
    nodes: tuple[str, ...] = ("paper-a", "paper-b"),
    edge_ids: tuple[str, ...] = ("edge-a-b",),
    revision: int = 0,
) -> PaperAtlasVisualSpec:
    return make_test_visual_spec(
        nodes=nodes,
        edge_ids=edge_ids,
        revision=revision,
    )


def _graph_binding(
    *,
    spec: PaperAtlasVisualSpec | None = None,
) -> GraphManifestBinding:
    source_spec = spec or _visual_spec()
    rendered = render_svg(source_spec)
    return GraphManifestBinding.from_trusted_renderer(
        source_spec=source_spec,
        rendered_atlas=rendered,
    )


def _candidate(
    context: ReviewContextBinding,
    *,
    candidate_id: str = "candidate-0",
    content: str = "candidate content",
    artifact_type: str = "report",
    media_type: str | None = None,
    parent_candidate_sha256: str | None = None,
    addressed_finding_ids: tuple[str, ...] = (),
    graph_binding: GraphManifestBinding | None = None,
) -> ArtifactCandidate:
    if artifact_type == "generated_image":
        raw_content = content.encode("utf-8")
        stored_content = base64.b64encode(raw_content).decode("ascii")
        content_encoding = "base64"
        content_sha256 = _sha256(raw_content)
    else:
        stored_content = content
        content_encoding = "utf-8"
        content_sha256 = _sha256(content)
    manifest = graph_binding
    if artifact_type == "graph":
        if manifest is None:
            manifest = _graph_binding()
        stored_content = manifest.rendered_atlas.svg_bytes.decode("utf-8")
        content_encoding = "utf-8"
        content_sha256 = manifest.rendered_atlas.content_sha256
    resolved_media_type = media_type or (
        "image/svg+xml" if artifact_type == "graph" else "text/markdown"
    )
    candidate = ArtifactCandidate(
        candidate_id=candidate_id,
        artifact_id=context.artifact_id,
        artifact_type=artifact_type,
        media_type=resolved_media_type,
        content=stored_content,
        content_encoding=content_encoding,
        content_sha256=content_sha256,
        context_binding_sha256=context.binding_sha256,
        evidence_ids=context.evidence_ids,
        parent_candidate_sha256=parent_candidate_sha256,
        addressed_finding_ids=addressed_finding_ids,
        graph_manifest=manifest,
    )
    if (
        artifact_type == "generated_image"
        or resolved_media_type
        not in {"text/markdown", "text/html", "image/svg+xml"}
    ):
        return candidate
    screenshot = capture_candidate_screenshot(
        screenshot_id=f"shot-{candidate_id}",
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


def _policy(**updates: Any) -> ReviewPolicy:
    payload: dict[str, Any] = {
        "min_revision_rounds": 2,
        "max_rounds": 3,
        "max_model_calls": 12,
        "max_cost_usd": 10.0,
        "max_wall_time_seconds": 30.0,
    }
    payload.update(updates)
    return ReviewPolicy(**payload)


class AdversarialArtifactDriver:
    def __init__(
        self,
        *,
        revision_factory: Callable[[RevisionRequest], object] | None = None,
        review_factory: Callable[[CriticRequest], object] | None = None,
        estimate_factory: Callable[[object], object] | None = None,
        capabilities_factory: Callable[[], object] | None = None,
    ) -> None:
        self.revision_factory = revision_factory
        self.review_factory = review_factory
        self.estimate_factory = estimate_factory
        self.capabilities_factory = capabilities_factory
        self.revision_number = 0

    def capabilities(self) -> object:
        if self.capabilities_factory is not None:
            return self.capabilities_factory()
        return MediaCapabilities(
            semantic_review=True,
            vision_review=True,
            image_generation=True,
        )

    def estimate(self, request: object) -> object:
        if self.estimate_factory is not None:
            return self.estimate_factory(request)
        return ModelCallEstimate(estimated_cost_usd=0.0)

    def review(self, request: CriticRequest) -> object:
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
            cost_usd=0.0,
        )

    def generate(self, request: RevisionRequest | MediaGenerationRequest) -> object:
        assert isinstance(request, RevisionRequest)
        if self.revision_factory is not None:
            return self.revision_factory(request)
        self.revision_number += 1
        revised = _candidate(
            request.context,
            candidate_id=f"candidate-{self.revision_number}",
            content=f"{request.candidate.content}\nrevision {self.revision_number}",
            artifact_type=request.candidate.artifact_type,
            media_type=request.candidate.media_type,
            parent_candidate_sha256=request.candidate.candidate_sha256,
            addressed_finding_ids=tuple(
                finding.finding_id for finding in request.findings
            ),
            graph_binding=(
                _graph_binding(
                    spec=_visual_spec(
                        nodes=tuple(
                            node.id
                            for node in request.candidate.graph_manifest.source_spec.nodes
                        ),
                        edge_ids=tuple(
                            edge.id
                            for edge in request.candidate.graph_manifest.source_spec.edges
                        ),
                        revision=self.revision_number,
                    ),
                )
                if request.candidate.graph_manifest is not None
                else None
            ),
        )
        return RevisionResult(
            status="completed",
            candidate=revised,
            model_route=_route(request.request_sha256, "artifact_revision"),
            cost_usd=0.0,
        )


def _route(request_sha256: str, capability: str) -> ModelRoute:
    return ModelRoute(
        provider="fixture",
        model="fixture-model",
        capability=capability,
        request_sha256=request_sha256,
        config_revision="fixture-v1",
    )


def _changed_revision(
    request: RevisionRequest,
    *,
    artifact_type: str | None = None,
    media_type: str | None = None,
    graph_spec: PaperAtlasVisualSpec | None = None,
    status: str = "completed",
) -> RevisionResult:
    if status != "completed":
        return RevisionResult(
            status=status,
            unavailable_reason=f"artifact_revision_{status}",
            cost_usd=0.0,
        )
    revised_type = artifact_type or request.candidate.artifact_type
    content = f"{request.candidate.content}\nchanged"
    graph_binding = None
    if revised_type == "graph":
        graph_binding = _graph_binding(
            spec=graph_spec
            or _visual_spec(
                nodes=tuple(
                    node.id
                    for node in request.candidate.graph_manifest.source_spec.nodes
                ),
                edge_ids=tuple(
                    edge.id
                    for edge in request.candidate.graph_manifest.source_spec.edges
                ),
                revision=request.revision_number,
            ),
        )
    revised = _candidate(
        request.context,
        candidate_id="revised",
        content=content,
        artifact_type=revised_type,
        media_type=media_type,
        parent_candidate_sha256=request.candidate.candidate_sha256,
        addressed_finding_ids=tuple(item.finding_id for item in request.findings),
        graph_binding=graph_binding,
    )
    return RevisionResult(
        status="completed",
        candidate=revised,
        model_route=_route(request.request_sha256, "artifact_revision"),
        cost_usd=0.0,
    )


@pytest.mark.parametrize(
    ("artifact_type", "media_type", "expected_blocker"),
    [
        ("generated_image", "image/png", "revision_artifact_type_mismatch"),
        ("report", "text/html", "revision_media_type_mismatch"),
    ],
)
def test_revision_cannot_change_artifact_or_media_type(
    artifact_type: str,
    media_type: str,
    expected_blocker: str,
) -> None:
    context = _context()
    driver = AdversarialArtifactDriver(
        revision_factory=lambda request: _changed_revision(
            request,
            artifact_type=artifact_type,
            media_type=media_type,
        )
    )

    receipt = ArtifactReviewLoop(driver).run(
        _candidate(context),
        policy=_policy(),
        context=context,
    )

    assert receipt.publishable is False
    assert expected_blocker in receipt.blockers
    assert {candidate.artifact_type for candidate in receipt.candidates} == {"report"}
    assert {candidate.media_type for candidate in receipt.candidates} == {
        "text/markdown"
    }


def test_graph_revision_cannot_replace_the_source_graph_contract() -> None:
    context = _context()
    replacement_spec = _visual_spec(nodes=("paper-a", "paper-c"))
    driver = AdversarialArtifactDriver(
        revision_factory=lambda request: _changed_revision(
            request,
            graph_spec=replacement_spec,
        )
    )

    receipt = ArtifactReviewLoop(driver).run(
        _candidate(context, artifact_type="graph"),
        policy=_policy(),
        context=context,
    )

    assert receipt.publishable is False
    assert "revision_graph_contract_mismatch" in receipt.blockers
    assert all(
        item.graph_manifest.source_spec.spec_sha256
        == receipt.candidates[0].graph_manifest.source_spec.spec_sha256
        for item in receipt.candidates
    )


@pytest.mark.parametrize(
    "disabled_field",
    ["require_semantic_review", "require_visual_review"],
)
def test_publish_policy_cannot_disable_required_critics(
    disabled_field: str,
) -> None:
    with pytest.raises(ValidationError, match="mandatory"):
        _policy(**{disabled_field: False})


def test_graph_parity_uses_typed_source_spec_and_renderer_manifest() -> None:
    context = _context()
    candidate = _candidate(context, artifact_type="graph")
    assert candidate.graph_manifest is not None
    rendered = candidate.graph_manifest.rendered_atlas
    forged_manifest = rendered.manifest.model_copy(
        update={"node_ids": ("paper-a",)}
    )
    forged_rendered = rendered.model_copy(update={"manifest": forged_manifest})
    forged_binding = candidate.graph_manifest.model_copy(
        update={"rendered_atlas": forged_rendered}
    )
    forged_candidate = candidate.model_copy(
        update={"graph_manifest": forged_binding}
    )

    findings = deterministic_review_findings(forged_candidate, context)

    assert "graph_renderer_authority_invalid" in {
        item.finding_id for item in findings
    }
    assert "graph_manifest_node_mismatch" in {
        item.finding_id for item in findings
    }
    assert forged_binding.renderer_manifest.node_ids == ("paper-a",)
    with pytest.raises(ValidationError):
        GraphManifestBinding(
            candidate_content_sha256=candidate.content_sha256,
            source_spec_sha256="c" * 64,
            expected_node_ids=("paper-a",),
            actual_node_ids=("paper-a",),
            expected_edge_ids=(),
            actual_edge_ids=(),
        )


def test_artifact_receipt_replay_rejects_missing_critics_and_fake_revisions() -> None:
    context = _context()
    receipt = ArtifactReviewLoop(AdversarialArtifactDriver()).run(
        _candidate(context),
        policy=_policy(),
        context=context,
    )
    payload = receipt.model_dump(mode="json")
    payload["critic_reviews"] = []
    payload["revision_rounds"] = 9
    payload["receipt_sha256"] = ""

    with pytest.raises(ValidationError, match="critic|revision"):
        ArtifactReviewReceipt.model_validate(payload)


def test_artifact_receipt_replay_rejects_terminal_and_budget_lies() -> None:
    context = _context()
    receipt = ArtifactReviewLoop(AdversarialArtifactDriver()).run(
        _candidate(context),
        policy=_policy(),
        context=context,
    )
    for field, value in (
        ("model_calls", receipt.model_calls + 1),
        ("cost_usd", receipt.cost_usd + 1.0),
        ("final_candidate_sha256", receipt.candidates[0].candidate_sha256),
    ):
        payload = receipt.model_dump(mode="json")
        payload[field] = value
        payload["receipt_sha256"] = ""
        with pytest.raises(ValidationError):
            ArtifactReviewReceipt.model_validate(payload)


def test_artifact_receipt_replay_requires_the_exact_model_call_history() -> None:
    context = _context()
    receipt = ArtifactReviewLoop(AdversarialArtifactDriver()).run(
        _candidate(context),
        policy=_policy(),
        context=context,
    )
    mutations = (
        {
            "call_records": [],
            "model_calls": 0,
            "cost_usd": 0.0,
        },
        {
            "call_records": [
                {
                    **item,
                    "operation": (
                        "visual_critic"
                        if item["operation"] == "semantic_critic"
                        else item["operation"]
                    ),
                    "call_sha256": "",
                }
                for item in receipt.model_dump(mode="json")["call_records"]
            ],
        },
        {
            "model_routes": [],
        },
    )
    for mutation in mutations:
        payload = receipt.model_dump(mode="json")
        payload.update(mutation)
        payload["receipt_sha256"] = ""
        with pytest.raises(ValidationError):
            ArtifactReviewReceipt.model_validate(payload)


@pytest.mark.parametrize(
    ("failure_site", "expected_blocker"),
    [
        ("capabilities", "driver_capabilities_failed"),
        ("estimate", "driver_estimate_failed"),
        ("review_malformed", "driver_review_malformed"),
        ("review_exception", "driver_review_failed"),
        ("revision_malformed", "driver_revision_malformed"),
        ("revision_exception", "driver_revision_failed"),
    ],
)
def test_artifact_driver_failures_become_replayable_terminal_receipts(
    failure_site: str,
    expected_blocker: str,
) -> None:
    def fail() -> object:
        raise RuntimeError("provider exploded")

    def fail_request(_request: object) -> object:
        raise RuntimeError("provider exploded")

    driver = AdversarialArtifactDriver(
        capabilities_factory=fail if failure_site == "capabilities" else None,
        estimate_factory=fail_request if failure_site == "estimate" else None,
        review_factory=(
            (lambda _request: {"status": "pass"})
            if failure_site == "review_malformed"
            else fail_request
            if failure_site == "review_exception"
            else None
        ),
        revision_factory=(
            (lambda _request: {"status": "completed"})
            if failure_site == "revision_malformed"
            else fail_request
            if failure_site == "revision_exception"
            else None
        ),
    )
    context = _context()

    receipt = ArtifactReviewLoop(driver).run(
        _candidate(context),
        policy=_policy(),
        context=context,
    )
    restored = ArtifactReviewReceipt.model_validate_json(receipt.model_dump_json())

    assert restored.status == "failed_provider"
    assert restored.publishable is False
    assert any(expected_blocker in blocker for blocker in restored.blockers)
    assert any(item.status == "failed" for item in restored.capability_receipts)


@pytest.mark.parametrize(
    ("revision_status", "receipt_status", "capability_status"),
    [
        ("failed", "failed_provider", "failed"),
        ("unavailable", "blocked_capability", "unavailable"),
    ],
)
def test_revision_failed_and_unavailable_are_not_conflated(
    revision_status: str,
    receipt_status: str,
    capability_status: str,
) -> None:
    context = _context()
    receipt = ArtifactReviewLoop(
        AdversarialArtifactDriver(
            revision_factory=lambda request: _changed_revision(
                request,
                status=revision_status,
            )
        )
    ).run(_candidate(context), policy=_policy(), context=context)

    assert receipt.status == receipt_status
    assert any(
        item.capability == "artifact_revision"
        and item.status == capability_status
        for item in receipt.capability_receipts
    )


class AdvancingClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _intent(
    context: ReviewContextBinding,
    *,
    count: int = 2,
    version: int = 1,
    media_type: str = "image/png",
) -> GeneratedMediaIntent:
    return GeneratedMediaIntent(
        intent_id="intent-1",
        artifact_id=context.artifact_id,
        purpose="Explain the evidence-bound research lineage.",
        prompt="Render a readable explanatory map without inventing facts.",
        media_type=media_type,
        requested_candidates=count,
        input_evidence_ids=context.evidence_ids,
        context_binding_sha256=context.binding_sha256,
        version=version,
    )


def _asset(
    intent: GeneratedMediaIntent,
    route: ModelRoute,
    *,
    index: int,
    version: int | None = None,
    media_type: str | None = None,
) -> GeneratedMediaAsset:
    actual_media_type = media_type or intent.media_type
    if actual_media_type == "image/png":
        content = PNG_BYTES + bytes((index,))
    elif actual_media_type == "image/jpeg":
        with Image.new("RGB", (1, 1), (index, 0, 0)) as image:
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG")
            content = buffer.getvalue()
    else:
        content = b"RIFF\x04\x00\x00\x00WEBP" + bytes((index,))
    return GeneratedMediaAsset.from_bytes(
        asset_id=f"asset-{index}",
        intent_sha256=intent.intent_sha256,
        version=version or intent.version,
        content=content,
        media_type=actual_media_type,
        input_evidence_ids=intent.input_evidence_ids,
        provider=route.provider,
        model=route.model,
        model_route_sha256=route.route_sha256,
        created_at="2026-07-27T00:00:00Z",
    )


class AdversarialMediaDriver:
    def __init__(
        self,
        *,
        generation_status: str = "completed",
        returned_count: int | None = None,
        returned_version: int | None = None,
        returned_media_type: str | None = None,
        malformed_generate: bool = False,
        raise_generate: bool = False,
        assert_full_review_contract: bool = False,
        after_estimate: Callable[[], None] | None = None,
        after_generate: Callable[[], None] | None = None,
        after_review: Callable[[], None] | None = None,
    ) -> None:
        self.generation_status = generation_status
        self.returned_count = returned_count
        self.returned_version = returned_version
        self.returned_media_type = returned_media_type
        self.malformed_generate = malformed_generate
        self.raise_generate = raise_generate
        self.assert_full_review_contract = assert_full_review_contract
        self.after_estimate = after_estimate
        self.after_generate = after_generate
        self.after_review = after_review
        self.intent: GeneratedMediaIntent | None = None
        self.reviewed_assets: list[str] = []
        self.generate_calls = 0

    def capabilities(self) -> MediaCapabilities:
        return MediaCapabilities(
            semantic_review=True,
            vision_review=True,
            image_generation=True,
        )

    def estimate(self, _request: object) -> ModelCallEstimate:
        if self.after_estimate is not None:
            self.after_estimate()
        return ModelCallEstimate(estimated_cost_usd=0.0)

    def generate(self, request: object) -> object:
        self.generate_calls += 1
        if self.raise_generate:
            raise RuntimeError("generation exploded")
        if self.malformed_generate:
            return {"status": "completed"}
        assert isinstance(request, MediaGenerationRequest)
        self.intent = request.intent
        if self.after_generate is not None:
            self.after_generate()
        if self.generation_status != "completed":
            return MediaGenerationResult(
                status=self.generation_status,
                intent_sha256=request.intent.intent_sha256,
                unavailable_reason=f"image_generation_{self.generation_status}",
                cost_usd=0.0,
            )
        route = _route(request.request_sha256, "image_generation")
        count = self.returned_count or request.intent.requested_candidates
        assets = tuple(
            _asset(
                request.intent,
                route,
                index=index,
                version=self.returned_version,
                media_type=self.returned_media_type,
            )
            for index in range(count)
        )
        return MediaGenerationResult(
            status="completed",
            intent_sha256=request.intent.intent_sha256,
            assets=assets,
            model_route=route,
            cost_usd=0.0,
        )

    def review(self, request: CriticRequest) -> CriticReview:
        if self.assert_full_review_contract:
            assert request.generated_media_intent == self.intent
            assert request.generated_media_asset is not None
            assert (
                request.generated_media_asset.asset_id
                == request.candidate.candidate_id
            )
            assert request.generated_media_asset.provenance_sha256
        self.reviewed_assets.append(request.candidate.candidate_id)
        if self.after_review is not None:
            self.after_review()
        return CriticReview(
            stage="visual_critic",
            status="pass",
            candidate_sha256=request.candidate.candidate_sha256,
            context_binding_sha256=request.context.binding_sha256,
            screenshot_sha256=None,
            model_route=_route(request.request_sha256, "visual_critic"),
            cost_usd=0.0,
        )


def test_generated_media_enforces_wall_time_after_estimate_generate_review_and_selection() -> None:
    context = _context(artifact_id="generated-artifact")
    scenarios = ("estimate", "generate", "review")
    for slow_operation in scenarios:
        clock = AdvancingClock()
        advance = lambda: clock.advance(1.1)
        driver = AdversarialMediaDriver(
            after_estimate=advance if slow_operation == "estimate" else None,
            after_generate=advance if slow_operation == "generate" else None,
            after_review=advance if slow_operation == "review" else None,
        )
        receipt = GeneratedMediaCoordinator(driver, clock=clock).run(
            _intent(context),
            context=context,
            policy=_policy(max_wall_time_seconds=1.0),
        )
        assert receipt.status == "blocked_budget"
        assert "wall_time_budget_exhausted" in receipt.blockers
        assert receipt.selection is None
        assert len(receipt.reviews) == (1 if slow_operation == "review" else 0)
        assert driver.generate_calls == (0 if slow_operation == "estimate" else 1)


@pytest.mark.parametrize(
    ("count", "version", "media_type", "expected_fragment"),
    [
        (2, 2, "image/png", "candidate count"),
        (4, 1, "image/png", "version"),
        (4, 2, "image/jpeg", "media type"),
    ],
)
def test_generated_assets_exactly_match_intent_count_version_and_media_type(
    count: int,
    version: int,
    media_type: str,
    expected_fragment: str,
) -> None:
    context = _context(artifact_id="generated-artifact")
    intent = _intent(context, count=4, version=2, media_type="image/png")
    receipt = GeneratedMediaCoordinator(
        AdversarialMediaDriver(
            returned_count=count,
            returned_version=version,
            returned_media_type=media_type,
        )
    ).run(intent, context=context, policy=_policy())

    assert receipt.status == "failed_quality_gate"
    assert any(expected_fragment in blocker for blocker in receipt.blockers)
    assert receipt.selection is None


def test_generated_visual_critic_receives_full_intent_and_asset_provenance() -> None:
    context = _context(artifact_id="generated-artifact")
    driver = AdversarialMediaDriver(assert_full_review_contract=True)
    intent = _intent(context)

    receipt = GeneratedMediaCoordinator(driver).run(
        intent,
        context=context,
        policy=_policy(),
    )

    assert receipt.status == "selected"
    assert driver.reviewed_assets == ["asset-0", "asset-1"]


@pytest.mark.parametrize(
    ("driver", "expected_status", "capability_status"),
    [
        (
            AdversarialMediaDriver(generation_status="failed"),
            "failed_provider",
            "failed",
        ),
        (
            AdversarialMediaDriver(generation_status="unavailable"),
            "queued_capability_unavailable",
            "unavailable",
        ),
        (
            AdversarialMediaDriver(malformed_generate=True),
            "failed_provider",
            "failed",
        ),
        (
            AdversarialMediaDriver(raise_generate=True),
            "failed_provider",
            "failed",
        ),
    ],
)
def test_generated_provider_failures_are_truthful_and_replayable(
    driver: AdversarialMediaDriver,
    expected_status: str,
    capability_status: str,
) -> None:
    context = _context(artifact_id="generated-artifact")
    receipt = GeneratedMediaCoordinator(driver).run(
        _intent(context),
        context=context,
        policy=_policy(),
    )
    restored = GeneratedMediaReceipt.model_validate_json(receipt.model_dump_json())

    assert restored.status == expected_status
    assert any(
        item.status == capability_status
        for item in restored.capability_receipts
    )


def test_generated_receipt_replay_rejects_impossible_selected_history() -> None:
    context = _context(artifact_id="generated-artifact")
    receipt = GeneratedMediaCoordinator(AdversarialMediaDriver()).run(
        _intent(context),
        context=context,
        policy=_policy(),
    )
    mutations = (
        {"assets": []},
        {"reviews": []},
        {"selection": None},
        {"model_calls": receipt.model_calls + 1},
        {"wall_time_seconds": receipt.policy.max_wall_time_seconds + 1.0},
    )
    for mutation in mutations:
        payload = receipt.model_dump(mode="json")
        payload.update(mutation)
        payload["receipt_sha256"] = ""
        with pytest.raises(ValidationError):
            GeneratedMediaReceipt.model_validate(payload)


def test_generated_receipt_replay_requires_exact_calls_and_selection_intent() -> None:
    context = _context(artifact_id="generated-artifact")
    receipt = GeneratedMediaCoordinator(AdversarialMediaDriver()).run(
        _intent(context),
        context=context,
        policy=_policy(),
    )
    mutations = (
        {
            "call_records": [],
            "model_calls": 0,
            "cost_usd": 0.0,
        },
        {
            "selection": {
                **receipt.selection.model_dump(mode="json"),
                "intent_sha256": "c" * 64,
                "selection_sha256": "",
            },
        },
        {
            "call_records": [
                {
                    **item,
                    "operation": (
                        "image_generation"
                        if item["operation"] == "visual_critic"
                        else item["operation"]
                    ),
                    "call_sha256": "",
                }
                for item in receipt.model_dump(mode="json")["call_records"]
            ],
        },
    )
    for mutation in mutations:
        payload = receipt.model_dump(mode="json")
        payload.update(mutation)
        payload["receipt_sha256"] = ""
        with pytest.raises(ValidationError):
            GeneratedMediaReceipt.model_validate(payload)


def test_graph_manifest_binding_round_trip_preserves_trusted_contract() -> None:
    binding = _graph_binding()

    restored = GraphManifestBinding.model_validate_json(binding.model_dump_json())

    assert restored == binding
    assert restored.source_spec.spec_sha256 == binding.source_spec.spec_sha256
    assert restored.renderer_manifest == binding.renderer_manifest
    assert restored.graph_contract_sha256 == binding.graph_contract_sha256
