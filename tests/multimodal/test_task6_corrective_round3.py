from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Literal

import pytest
from pydantic import ValidationError

import getinfo.multimodal as multimodal
import getinfo.multimodal.receipt_validation as receipt_validation_module
import getinfo.multimodal.review_loop as review_loop_module
from getinfo.multimodal import (
    ArtifactCandidate,
    ArtifactReviewLoop,
    ArtifactReviewReceipt,
    CriticRequest,
    CriticReview,
    GeneratedMediaCoordinator,
    GeneratedMediaReceipt,
    GraphManifestBinding,
    MediaGenerationRequest,
    MediaGenerationResult,
    ModelRoute,
    ReviewDecision,
    RevisionResult,
    ScreenshotRecord,
)
from getinfo.paper_atlas.svg_renderer import render_svg
from getinfo.paper_atlas.visual_geometry import (
    NodeBox,
    RouteSeed,
    route_edges,
)
from getinfo.paper_atlas.visual_spec import PaperAtlasVisualSpec
from tests.multimodal.test_task6_corrective_round2 import (
    ArtifactDriver,
    MediaDriver,
    _artifact_receipt,
    _asset,
    _context,
    _generated_receipt,
    _intent,
    _policy,
    _report_candidate,
    _route,
    _sha256,
    _visual_spec,
)


def _trusted_capture(
    *,
    screenshot_id: str,
    candidate: ArtifactCandidate,
    context: object,
) -> ScreenshotRecord:
    capture = getattr(multimodal, "capture_candidate_screenshot")
    return capture(
        screenshot_id=screenshot_id,
        candidate=candidate,
        context=context,
    )


def _moved_visual_spec() -> PaperAtlasVisualSpec:
    payload = _visual_spec().model_dump(
        mode="json",
        exclude={"spec_sha256", "node_ids"},
    )
    payload["layout_seed"] = "round-3-moved"
    payload["nodes"][1]["x"] = 420.0
    payload["nodes"][1]["y"] = 180.0
    routes = route_edges(
        tuple(
            RouteSeed(
                id=str(edge["id"]),
                source_id=str(edge["source_id"]),
                target_id=str(edge["target_id"]),
                label=str(edge["relation"]),
            )
            for edge in payload["edges"]
        ),
        tuple(
            NodeBox(
                id=str(node["id"]),
                x=float(node["x"]),
                y=float(node["y"]),
                width=float(node["width"]),
                height=float(node["height"]),
            )
            for node in payload["nodes"]
        ),
        width=float(payload["width"]),
        height=float(payload["height"]),
    )
    for edge in payload["edges"]:
        route = routes[str(edge["id"])]
        edge.update(
            {
                "route_points": route.points,
                "label_x": route.label_x,
                "label_y": route.label_y,
                "label_width": route.label_width,
                "label_height": route.label_height,
            }
        )
    payload["spec_sha256"] = hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return PaperAtlasVisualSpec.model_validate(payload)


def _graph_candidate(
    *,
    candidate_id: str,
    context: object,
    spec: PaperAtlasVisualSpec,
    screenshot: ScreenshotRecord | None = None,
) -> ArtifactCandidate:
    rendered = render_svg(spec)
    binding = GraphManifestBinding.from_trusted_renderer(
        source_spec=spec,
        rendered_atlas=rendered,
    )
    candidate = ArtifactCandidate(
        candidate_id=candidate_id,
        artifact_id=context.artifact_id,
        artifact_type="graph",
        media_type="image/svg+xml",
        content=rendered.svg_bytes.decode("utf-8"),
        content_encoding="utf-8",
        content_sha256=rendered.content_sha256,
        context_binding_sha256=context.binding_sha256,
        evidence_ids=context.evidence_ids,
        graph_manifest=binding,
    )
    actual_screenshot = screenshot or _trusted_capture(
        screenshot_id=f"shot-{candidate_id}",
        candidate=candidate,
        context=context,
    )
    return ArtifactCandidate.model_validate(
        {
            **candidate.model_dump(mode="json"),
            "screenshot": actual_screenshot.model_dump(mode="json"),
            "candidate_sha256": "",
        }
    )


def _rechain_decisions(
    receipt: ArtifactReviewReceipt,
    transform: Callable[[ReviewDecision], dict[str, object]],
) -> tuple[ReviewDecision, ...]:
    previous: str | None = None
    rebuilt: list[ReviewDecision] = []
    for decision in receipt.decisions:
        payload = decision.model_dump(mode="json")
        payload.update(transform(decision))
        payload["previous_decision_sha256"] = previous
        payload["decision_sha256"] = ""
        current = ReviewDecision.model_validate(payload)
        rebuilt.append(current)
        previous = current.decision_sha256
    return tuple(rebuilt)


def _without_screenshot(candidate: ArtifactCandidate) -> ArtifactCandidate:
    payload = candidate.model_dump(mode="json")
    payload["screenshot"] = None
    payload["candidate_sha256"] = ""
    return ArtifactCandidate.model_validate(payload)


class NoScreenshotArtifactDriver(ArtifactDriver):
    def generate(self, request: object) -> RevisionResult:
        result = super().generate(request)
        assert result.candidate is not None
        candidate = _without_screenshot(result.candidate)
        return RevisionResult(
            status="completed",
            candidate=candidate,
            model_route=result.model_route,
            cost_usd=result.cost_usd,
        )


GenerationViolation = Literal[
    "wrong_request",
    "wrong_context",
    "wrong_stage",
    "wrong_route",
]
ReviewViolation = Literal[
    "wrong_request",
    "wrong_context",
    "wrong_stage",
    "wrong_route",
]


class ExchangeInvalidMediaDriver(MediaDriver):
    def __init__(
        self,
        *,
        generation_violation: GenerationViolation | None = None,
        review_violation: ReviewViolation | None = None,
        cost_usd: float = 0.0,
    ) -> None:
        super().__init__()
        self.generation_violation = generation_violation
        self.review_violation = review_violation
        self.cost_usd = cost_usd

    def generate(self, request: object) -> MediaGenerationResult:
        assert isinstance(request, MediaGenerationRequest)
        route = _route(request.request_sha256, "image_generation")
        asset_route = route
        intent_sha256 = request.intent.intent_sha256
        if self.generation_violation == "wrong_request":
            route = _route("c" * 64, "image_generation")
            asset_route = route
        elif self.generation_violation == "wrong_context":
            intent_sha256 = "d" * 64
        elif self.generation_violation == "wrong_stage":
            route = _route(request.request_sha256, "semantic_critic")
            asset_route = route
        elif self.generation_violation == "wrong_route":
            asset_route = ModelRoute(
                provider=route.provider,
                model=route.model,
                capability=route.capability,
                request_sha256=route.request_sha256,
                config_revision="round-3-other-route",
            )
        return MediaGenerationResult(
            status="completed",
            intent_sha256=intent_sha256,
            assets=tuple(
                _asset(request.intent, asset_route, index=index)
                for index in range(request.intent.requested_candidates)
            ),
            model_route=route,
            cost_usd=self.cost_usd,
        )

    def review(self, request: CriticRequest) -> CriticReview:
        route = _route(request.request_sha256, "visual_critic")
        stage = "visual_critic"
        context_binding_sha256 = request.context.binding_sha256
        if self.review_violation == "wrong_request":
            route = _route("e" * 64, "visual_critic")
        elif self.review_violation == "wrong_context":
            context_binding_sha256 = "f" * 64
        elif self.review_violation == "wrong_stage":
            stage = "semantic_critic"
            route = _route(request.request_sha256, "semantic_critic")
        elif self.review_violation == "wrong_route":
            route = _route(request.request_sha256, "image_generation")
        return CriticReview(
            stage=stage,
            status="pass",
            candidate_sha256=request.candidate.candidate_sha256,
            context_binding_sha256=context_binding_sha256,
            screenshot_sha256=None,
            model_route=route,
            cost_usd=self.cost_usd,
        )


class MutableClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class FailingArtifactDriver(ArtifactDriver):
    def __init__(self, clock: MutableClock) -> None:
        super().__init__()
        self.clock = clock

    def review(self, request: CriticRequest) -> CriticReview:
        self.clock.now = 2.0
        raise RuntimeError("provider failed after the wall limit")


class FailingMediaDriver(MediaDriver):
    def __init__(self, clock: MutableClock) -> None:
        super().__init__()
        self.clock = clock

    def generate(self, request: object) -> MediaGenerationResult:
        self.clock.now = 2.0
        raise RuntimeError("provider failed after the wall limit")


def test_trusted_capture_records_recipe_tool_version_viewport_and_dimensions() -> None:
    context = _context(artifact_id="round-3-report")
    candidate = _report_candidate(
        context,
        content="# Exact report\nEvidence-bound body.",
    )
    screenshot = candidate.screenshot
    assert screenshot is not None

    assert screenshot.capture_recipe
    assert screenshot.capture_tool
    assert screenshot.capture_tool_version
    assert (screenshot.viewport_width, screenshot.viewport_height) == (1200, 1600)
    assert (screenshot.image_width, screenshot.image_height) == (1200, 1600)


def test_valid_png_relabelled_across_distinct_svg_candidates_is_rejected() -> None:
    context = _context(artifact_id="round-3-graph")
    first_spec = _visual_spec()
    first = _graph_candidate(
        candidate_id="graph-0",
        context=context,
        spec=first_spec,
    )
    first_rendered = render_svg(first_spec)
    screenshot = first.screenshot
    assert screenshot is not None

    second_spec = _moved_visual_spec()
    second_rendered = render_svg(second_spec)
    second_binding = GraphManifestBinding.from_trusted_renderer(
        source_spec=second_spec,
        rendered_atlas=second_rendered,
    )
    relabelled = ScreenshotRecord.model_validate(
        {
            **screenshot.model_dump(mode="json"),
            "candidate_content_sha256": second_rendered.content_sha256,
            "graph_manifest_sha256": second_binding.manifest_sha256,
            "capture_binding_sha256": "",
            "screenshot_sha256": "",
        }
    )

    assert first.screenshot is not None
    assert first.content_sha256 != second_rendered.content_sha256
    with pytest.raises(ValidationError, match="capture|screenshot|pixels"):
        _graph_candidate(
            candidate_id="graph-1",
            context=context,
            spec=second_spec,
            screenshot=relabelled,
        )


def test_publication_binds_each_deterministic_decision_to_round_candidate() -> None:
    receipt = _artifact_receipt()
    first_candidate = receipt.candidates[0].candidate_sha256
    decisions = _rechain_decisions(
        receipt,
        lambda decision: (
            {"candidate_sha256": first_candidate}
            if decision.state == "deterministic_check"
            else {}
        ),
    )
    payload = receipt.model_dump(mode="json")
    payload["decisions"] = [
        decision.model_dump(mode="json") for decision in decisions
    ]
    payload["receipt_sha256"] = ""

    with pytest.raises(ValidationError, match="deterministic|round|candidate"):
        ArtifactReviewReceipt.model_validate(payload)


def test_publication_reruns_canonical_deterministic_review_after_noop_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    noop = lambda _candidate, _context: ()
    context = _context(artifact_id="round-3-noop")
    initial = _without_screenshot(_report_candidate(context))
    with monkeypatch.context() as scoped:
        scoped.setattr(
            review_loop_module,
            "deterministic_review_findings",
            noop,
        )
        scoped.setattr(
            receipt_validation_module,
            "deterministic_review_findings",
            noop,
            raising=False,
        )
        receipt = ArtifactReviewLoop(
            NoScreenshotArtifactDriver(),
            deterministic_reviewer=noop,
        ).run(initial, policy=_policy(), context=context)

    assert receipt.status == "completed_validated"
    assert receipt.publishable is False
    with pytest.raises((ValidationError, ValueError), match="deterministic|screenshot"):
        receipt.assert_publishable()


def test_artifact_live_route_capability_must_match_critic_stage() -> None:
    context = _context(artifact_id="round-3-route")

    def wrong_route(request: CriticRequest) -> CriticReview:
        return CriticReview(
            stage=request.stage,
            status="pass",
            candidate_sha256=request.candidate.candidate_sha256,
            context_binding_sha256=request.context.binding_sha256,
            screenshot_sha256=request.candidate.screenshot.screenshot_sha256,
            model_route=_route(request.request_sha256, "image_generation"),
            cost_usd=0.0,
        )

    receipt = ArtifactReviewLoop(
        ArtifactDriver(review_factory=wrong_route)
    ).run(_report_candidate(context), policy=_policy(), context=context)

    assert receipt.status == "failed_provider"
    assert receipt.call_records[-1].status == "malformed"
    assert "driver_review_contract_invalid" in receipt.blockers
    ArtifactReviewReceipt.model_validate_json(receipt.model_dump_json())


def test_publication_rejects_rehashed_route_capabilities_that_contradict_operations() -> None:
    receipt = _generated_receipt()
    assert receipt.generation_result is not None
    generation_route = receipt.generation_result.model_route
    assert generation_route is not None
    wrong_generation_route = ModelRoute(
        provider=generation_route.provider,
        model=generation_route.model,
        capability="semantic_critic",
        request_sha256=generation_route.request_sha256,
        config_revision=generation_route.config_revision,
    )
    assets = []
    for asset in receipt.assets:
        unhashed = asset.model_copy(
            update={
                "model_route_sha256": wrong_generation_route.route_sha256,
                "provenance_sha256": "",
            }
        )
        assets.append(
            unhashed.model_copy(
                update={
                    "provenance_sha256": unhashed.expected_record_sha256(),
                }
            )
        )
    generation_result = MediaGenerationResult.model_validate(
        {
            **receipt.generation_result.model_dump(mode="json"),
            "assets": tuple(assets),
            "model_route": wrong_generation_route,
            "result_sha256": "",
        }
    )
    reviews = []
    for review in receipt.reviews:
        wrong_review_route = ModelRoute(
            provider=review.model_route.provider,
            model=review.model_route.model,
            capability="image_generation",
            request_sha256=review.model_route.request_sha256,
            config_revision=review.model_route.config_revision,
        )
        reviews.append(
            CriticReview.model_validate(
                {
                    **review.model_dump(mode="json"),
                    "model_route": wrong_review_route,
                    "review_sha256": "",
                }
            )
        )
    selection = receipt.selection
    assert selection is not None
    selection = type(selection).model_validate(
        {
            **selection.model_dump(mode="json"),
            "review_sha256s": tuple(
                review.review_sha256 for review in reviews
            ),
            "selection_sha256": "",
        }
    )
    call_records = []
    review_index = 0
    for record in receipt.call_records:
        if record.operation == "image_generation":
            updates = {
                "model_route_sha256": wrong_generation_route.route_sha256,
                "result_sha256": generation_result.result_sha256,
                "call_sha256": "",
            }
        else:
            review = reviews[review_index]
            review_index += 1
            updates = {
                "model_route_sha256": review.model_route.route_sha256,
                "result_sha256": review.review_sha256,
                "call_sha256": "",
            }
        call_records.append(
            type(record).model_validate(
                {
                    **record.model_dump(mode="json"),
                    **updates,
                }
            )
        )
    payload = receipt.model_dump(mode="json")
    payload.update(
        {
            "generation_result": generation_result.model_dump(mode="json"),
            "assets": [asset.model_dump(mode="json") for asset in assets],
            "reviews": [review.model_dump(mode="json") for review in reviews],
            "selection": selection.model_dump(mode="json"),
            "call_records": [
                record.model_dump(mode="json") for record in call_records
            ],
            "receipt_sha256": "",
        }
    )

    with pytest.raises(ValidationError, match="capability|operation"):
        GeneratedMediaReceipt.model_validate(payload)


@pytest.mark.parametrize(
    "violation",
    ["wrong_request", "wrong_context", "wrong_stage", "wrong_route"],
)
def test_well_typed_generation_exchange_violation_returns_terminal_receipt(
    violation: GenerationViolation,
) -> None:
    context = _context(artifact_id=f"round-3-generation-{violation}")
    receipt = GeneratedMediaCoordinator(
        ExchangeInvalidMediaDriver(generation_violation=violation)
    ).run(_intent(context), context=context, policy=_policy())

    assert receipt.status == "failed_provider"
    assert receipt.generation_result is None
    assert receipt.assets == ()
    assert receipt.call_records[-1].status == "malformed"
    assert "driver_generation_contract_invalid" in receipt.blockers
    GeneratedMediaReceipt.model_validate_json(receipt.model_dump_json())


@pytest.mark.parametrize(
    "violation",
    ["wrong_request", "wrong_context", "wrong_stage", "wrong_route"],
)
def test_well_typed_visual_review_exchange_violation_returns_terminal_receipt(
    violation: ReviewViolation,
) -> None:
    context = _context(artifact_id=f"round-3-review-{violation}")
    receipt = GeneratedMediaCoordinator(
        ExchangeInvalidMediaDriver(review_violation=violation)
    ).run(_intent(context), context=context, policy=_policy())

    assert receipt.status == "failed_provider"
    assert receipt.reviews == ()
    assert receipt.call_records[-1].status == "malformed"
    assert "driver_review_contract_invalid" in receipt.blockers
    GeneratedMediaReceipt.model_validate_json(receipt.model_dump_json())


@pytest.mark.parametrize("orchestrator", ["artifact", "generated"])
def test_wall_budget_precedes_provider_failure_and_retains_secondary_evidence(
    orchestrator: str,
) -> None:
    clock = MutableClock()
    context = _context(artifact_id=f"round-3-wall-{orchestrator}")
    if orchestrator == "artifact":
        receipt = ArtifactReviewLoop(
            FailingArtifactDriver(clock),
            clock=clock,
        ).run(
            _report_candidate(context),
            policy=_policy(max_wall_time_seconds=1.0),
            context=context,
        )
        assert receipt.status == "blocked_budget"
        ArtifactReviewReceipt.model_validate_json(receipt.model_dump_json())
    else:
        receipt = GeneratedMediaCoordinator(
            FailingMediaDriver(clock),
            clock=clock,
        ).run(
            _intent(context),
            context=context,
            policy=_policy(max_wall_time_seconds=1.0),
        )
        assert receipt.status == "blocked_budget"
        GeneratedMediaReceipt.model_validate_json(receipt.model_dump_json())

    assert receipt.blockers[0] == "wall_time_budget_exhausted"
    assert any("failed:RuntimeError" in blocker for blocker in receipt.blockers[1:])
    assert any(
        item.status == "failed" for item in receipt.capability_receipts
    )
    assert any(
        item.status == "exhausted" for item in receipt.capability_receipts
    )


@pytest.mark.parametrize("orchestrator", ["artifact", "generated"])
def test_cost_budget_precedes_contract_failure_and_retains_secondary_evidence(
    orchestrator: str,
) -> None:
    context = _context(artifact_id=f"round-3-cost-{orchestrator}")
    if orchestrator == "artifact":
        def invalid_review(request: CriticRequest) -> CriticReview:
            return CriticReview(
                stage=request.stage,
                status="pass",
                candidate_sha256=request.candidate.candidate_sha256,
                context_binding_sha256=request.context.binding_sha256,
                screenshot_sha256=request.candidate.screenshot.screenshot_sha256,
                model_route=_route("1" * 64, request.stage),
                cost_usd=11.0,
            )

        receipt = ArtifactReviewLoop(
            ArtifactDriver(review_factory=invalid_review)
        ).run(
            _report_candidate(context),
            policy=_policy(max_cost_usd=10.0),
            context=context,
        )
        assert receipt.status == "blocked_budget"
        ArtifactReviewReceipt.model_validate_json(receipt.model_dump_json())
    else:
        receipt = GeneratedMediaCoordinator(
            ExchangeInvalidMediaDriver(
                generation_violation="wrong_request",
                cost_usd=11.0,
            )
        ).run(
            _intent(context),
            context=context,
            policy=_policy(max_cost_usd=10.0),
        )
        assert receipt.status == "blocked_budget"
        GeneratedMediaReceipt.model_validate_json(receipt.model_dump_json())

    assert receipt.blockers[0] == "model_cost_budget_exhausted"
    assert any("contract_invalid" in blocker for blocker in receipt.blockers[1:])
    assert any(
        item.status == "failed" for item in receipt.capability_receipts
    )
    assert any(
        item.status == "exhausted" for item in receipt.capability_receipts
    )
