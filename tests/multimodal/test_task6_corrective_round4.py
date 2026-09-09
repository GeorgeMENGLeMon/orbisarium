from __future__ import annotations

import base64
import hashlib
from typing import Any

import pytest
from pydantic import ValidationError

import getinfo.multimodal as multimodal
from getinfo.multimodal import (
    ArtifactCandidate,
    ArtifactReviewLoop,
    ArtifactReviewReceipt,
    CriticRequest,
    CriticReview,
    GeneratedMediaCoordinator,
    GeneratedMediaReceipt,
    GeneratedMediaSelection,
    GraphManifestBinding,
    ModelCallRecord,
    ModelRoute,
    ReviewFinding,
    ReviewPolicy,
    RevisionRequest,
    RevisionResult,
    ScreenshotRecord,
)
from getinfo.paper_atlas.svg_renderer import render_svg
from tests.multimodal.test_generated_media_provenance import (
    GeneratedMediaDriver,
    _context as _generated_context,
    _intent as _generated_intent,
    _policy as _generated_policy,
)
from tests.multimodal.test_task6_corrective_round2 import (
    ArtifactDriver,
    _context,
    _policy,
    _report_candidate,
    _route,
    _sha256,
    _visual_spec,
)
from tests.multimodal.test_task6_corrective_round3 import (
    ExchangeInvalidMediaDriver,
)


ONE_PIXEL_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQ"
    "VR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _uncaptured_report(
    *,
    artifact_id: str = "round-4-capture",
    content: str = "# Governed report\n\nExact final bytes.",
) -> tuple[ArtifactCandidate, Any]:
    context = _context(artifact_id=artifact_id)
    candidate = ArtifactCandidate(
        candidate_id="candidate-governed",
        artifact_id=context.artifact_id,
        artifact_type="report",
        media_type="text/markdown",
        content=content,
        content_encoding="utf-8",
        content_sha256=_sha256(content),
        context_binding_sha256=context.binding_sha256,
        evidence_ids=context.evidence_ids,
    )
    return candidate, context


def _capture(candidate: ArtifactCandidate, context: Any) -> ScreenshotRecord:
    return multimodal.capture_candidate_screenshot(
        screenshot_id=f"screenshot-{candidate.candidate_id}",
        candidate=candidate,
        context=context,
    )


def test_governed_capture_chooses_canonical_viewport_and_replays_exact_png() -> None:
    candidate, context = _uncaptured_report()

    screenshot = _capture(candidate, context)
    captured = ArtifactCandidate.model_validate(
        {
            **candidate.model_dump(mode="json"),
            "screenshot": screenshot.model_dump(mode="json"),
            "candidate_sha256": "",
        }
    )

    assert (screenshot.viewport_width, screenshot.viewport_height) == (1200, 1600)
    assert screenshot.capture_tool == "chromium-headless"
    assert screenshot.capture_recipe == "markdown-live-document-chromium-v6"
    assert captured.screenshot == screenshot
    assert base64.b64decode(screenshot.image_base64) == (
        multimodal.TrustedCaptureService.default().replay(captured)
    )


def test_caller_cannot_supply_capture_bytes_or_degenerate_viewport() -> None:
    candidate, context = _uncaptured_report(artifact_id="round-4-no-caller-path")

    with pytest.raises(TypeError):
        multimodal.capture_candidate_screenshot(
            screenshot_id="caller-path",
            candidate=candidate,
            context=context,
            candidate_content=b"forged",
            viewport_width=1,
            viewport_height=1,
        )

    with pytest.raises(ValidationError, match="viewport|canonical|minimum"):
        ScreenshotRecord(
            screenshot_id="one-pixel-false-history",
            image_base64=base64.b64encode(ONE_PIXEL_PNG).decode("ascii"),
            content_sha256=hashlib.sha256(ONE_PIXEL_PNG).hexdigest(),
            candidate_media_type="text/markdown",
            candidate_content_sha256=candidate.content_sha256,
            graph_manifest_sha256=None,
            snapshot_sha256=context.snapshot_sha256,
            evidence_sha256=context.evidence_sha256,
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
                    "image_base64": base64.b64encode(ONE_PIXEL_PNG).decode(
                        "ascii"
                    ),
                    "content_sha256": hashlib.sha256(
                        ONE_PIXEL_PNG
                    ).hexdigest(),
                    "image_width": 1,
                    "image_height": 1,
                },
            ),
        )


def test_graph_capture_rasterizes_exact_final_svg_with_chromium() -> None:
    context = _context(artifact_id="round-4-svg")
    spec = _visual_spec()
    rendered = render_svg(spec)
    binding = GraphManifestBinding.from_trusted_renderer(
        source_spec=spec,
        rendered_atlas=rendered,
    )
    candidate = ArtifactCandidate(
        candidate_id="graph-final-svg",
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

    screenshot = _capture(candidate, context)
    captured = ArtifactCandidate.model_validate(
        {
            **candidate.model_dump(mode="json"),
            "screenshot": screenshot.model_dump(mode="json"),
            "candidate_sha256": "",
        }
    )

    assert (screenshot.viewport_width, screenshot.viewport_height) == (
        spec.width,
        spec.height,
    )
    assert screenshot.capture_recipe == "svg-direct-file-chromium-v2"
    assert base64.b64decode(screenshot.image_base64) == (
        multimodal.TrustedCaptureService.default().replay(captured)
    )


def test_capture_fails_capability_when_registered_browser_is_unavailable() -> None:
    candidate, context = _uncaptured_report(artifact_id="round-4-no-browser")
    backend = multimodal.ChromiumCaptureBackend(
        executable="/definitely/missing/chromium"
    )
    registry = multimodal.TrustedCaptureBackendRegistry((backend,))
    service = multimodal.TrustedCaptureService(registry)

    with pytest.raises(
        multimodal.CaptureCapabilityUnavailable,
        match="unavailable",
    ):
        service.capture(
            screenshot_id="no-browser",
            candidate=candidate,
            context=context,
        )


def test_forced_publication_replay_does_not_trust_a_warm_capture_cache() -> None:
    candidate, context = _uncaptured_report(artifact_id="round-4-force-replay")
    backend = multimodal.ChromiumCaptureBackend()
    registry = multimodal.TrustedCaptureBackendRegistry((backend,))
    service = multimodal.TrustedCaptureService(registry)
    screenshot = service.capture(
        screenshot_id="force-replay",
        candidate=candidate,
        context=context,
    )
    captured = ArtifactCandidate.model_validate(
        {
            **candidate.model_dump(mode="json"),
            "screenshot": screenshot.model_dump(mode="json"),
            "candidate_sha256": "",
        }
    )
    backend.executable = "/definitely/missing/chromium"

    with pytest.raises(
        multimodal.CaptureCapabilityUnavailable,
        match="unavailable",
    ):
        service.replay(captured, force=True)


def test_selected_generated_asset_uses_its_own_request_hash_review() -> None:
    context = _generated_context()
    receipt = GeneratedMediaCoordinator(
        GeneratedMediaDriver(image_generation=True)
    ).run(
        _generated_intent(context),
        context=context,
        policy=_generated_policy(),
    )
    assert receipt.selection is not None
    assert receipt.reviews[0].status == "needs_revision"
    reordered = (
        receipt.reviews[1],
        receipt.reviews[0],
        receipt.reviews[2],
    )
    selection = GeneratedMediaSelection(
        intent_sha256=receipt.intent_sha256,
        selected_asset_id="generated-1",
        rejected_asset_ids=("generated-2", "generated-3"),
        review_sha256s=tuple(review.review_sha256 for review in reordered),
    )
    payload = receipt.model_dump(mode="json")
    payload.update(
        {
            "reviews": [review.model_dump(mode="json") for review in reordered],
            "selection": selection.model_dump(mode="json"),
            "receipt_sha256": "",
        }
    )

    with pytest.raises(
        ValidationError,
        match="order|bijection|selected asset|own review|request",
    ):
        GeneratedMediaReceipt.model_validate(payload)


def test_generated_asset_request_review_call_mapping_is_exact_bijection() -> None:
    context = _generated_context()
    receipt = GeneratedMediaCoordinator(
        GeneratedMediaDriver(image_generation=True)
    ).run(
        _generated_intent(context),
        context=context,
        policy=_generated_policy(),
    )
    requests = list(receipt.review_requests)
    reviews = list(receipt.reviews)
    calls = list(receipt.call_records)
    duplicate_request = CriticRequest.model_validate(
        {
            **requests[2].model_dump(mode="json"),
            "candidate": requests[1].candidate.model_dump(mode="json"),
            "generated_media_asset": (
                requests[1].generated_media_asset.model_dump(mode="json")
            ),
            "request_sha256": "",
        }
    )
    duplicate_route = ModelRoute(
        provider=reviews[2].model_route.provider,
        model=reviews[2].model_route.model,
        capability="visual_critic",
        request_sha256=duplicate_request.request_sha256,
        config_revision=reviews[2].model_route.config_revision,
    )
    duplicate_review = CriticReview.model_validate(
        {
            **reviews[2].model_dump(mode="json"),
            "candidate_sha256": duplicate_request.candidate.candidate_sha256,
            "model_route": duplicate_route.model_dump(mode="json"),
            "review_sha256": "",
        }
    )
    duplicate_call = ModelCallRecord.model_validate(
        {
            **calls[3].model_dump(mode="json"),
            "request_sha256": duplicate_request.request_sha256,
            "model_route_sha256": duplicate_route.route_sha256,
            "result_sha256": duplicate_review.review_sha256,
            "call_sha256": "",
        }
    )
    requests[2] = duplicate_request
    reviews[2] = duplicate_review
    calls[3] = duplicate_call
    assert receipt.selection is not None
    selection = GeneratedMediaSelection(
        intent_sha256=receipt.intent_sha256,
        selected_asset_id=receipt.selection.selected_asset_id,
        rejected_asset_ids=receipt.selection.rejected_asset_ids,
        review_sha256s=tuple(review.review_sha256 for review in reviews),
    )
    payload = receipt.model_dump(mode="json")
    payload.update(
        {
            "review_requests": [
                request.model_dump(mode="json") for request in requests
            ],
            "reviews": [review.model_dump(mode="json") for review in reviews],
            "call_records": [call.model_dump(mode="json") for call in calls],
            "selection": selection.model_dump(mode="json"),
            "receipt_sha256": "",
        }
    )

    with pytest.raises(ValidationError, match="bijection|asset|request"):
        GeneratedMediaReceipt.model_validate(payload)


class _ByteIdenticalDriver(ArtifactDriver):
    def generate(self, request: object) -> RevisionResult:
        assert isinstance(request, RevisionRequest)
        self.revisions += 1
        revised = _report_candidate(
            request.context,
            candidate_id=f"candidate-{self.revisions}",
            content=request.candidate.content,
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


class _UncheckedByteIdenticalLoop(ArtifactReviewLoop):
    def _request_and_accept_revision(
        self,
        *,
        trace: Any,
        context: Any,
        budget: Any,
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
        if hasattr(trace, "revision_requests"):
            trace.revision_requests.append(request)
        outcome = self._safe_revision(request, budget=budget, trace=trace)
        assert outcome.budget_blocker is None
        assert outcome.failure_code is None
        revision = outcome.value
        assert isinstance(revision, RevisionResult)
        if hasattr(trace, "revision_results"):
            trace.revision_results.append(revision)
        assert revision.candidate is not None
        trace.current = revision.candidate
        trace.candidates.append(revision.candidate)
        trace.revision_rounds += 1
        return None


def test_publication_rejects_fully_rehashed_byte_identical_child_revisions() -> None:
    context = _context(artifact_id="round-4-identical-replay")

    with pytest.raises(
        (ValidationError, ValueError),
        match="byte|identical|content",
    ):
        receipt = _UncheckedByteIdenticalLoop(_ByteIdenticalDriver()).run(
            _report_candidate(context),
            policy=_policy(),
            context=context,
        )
        ArtifactReviewReceipt.model_validate_json(receipt.model_dump_json())


def _third_revision_review(request: CriticRequest) -> CriticReview:
    findings: tuple[ReviewFinding, ...] = ()
    if (
        request.candidate.candidate_id == "candidate-2"
        and request.stage == "semantic_critic"
    ):
        findings = (
            ReviewFinding(
                finding_id="round-4-exact-third-revision",
                stage="semantic_critic",
                rubric="evidence_fidelity",
                severity="major",
                message="This exact review example requires one more revision.",
                candidate_sha256=request.candidate.candidate_sha256,
                context_binding_sha256=request.context.binding_sha256,
                evidence_ids=("evidence-1",),
                screenshot_sha256=request.candidate.screenshot.screenshot_sha256,
            ),
        )
    return CriticReview(
        stage=request.stage,
        status="needs_revision" if findings else "pass",
        candidate_sha256=request.candidate.candidate_sha256,
        context_binding_sha256=request.context.binding_sha256,
        screenshot_sha256=request.candidate.screenshot.screenshot_sha256,
        findings=findings,
        model_route=_route(request.request_sha256, request.stage),
        cost_usd=0.0,
    )


def test_publication_enforces_embedded_maximum_review_and_revision_rounds() -> None:
    context = _context(artifact_id="round-4-hard-limit")
    receipt = ArtifactReviewLoop(
        ArtifactDriver(review_factory=_third_revision_review)
    ).run(
        _report_candidate(context),
        policy=_policy(max_rounds=4),
        context=context,
    )
    assert (receipt.review_rounds, receipt.revision_rounds) == (4, 3)
    lower_limit = ReviewPolicy.model_validate(
        {
            **receipt.policy.model_dump(mode="json"),
            "max_rounds": 3,
        }
    )
    payload = receipt.model_dump(mode="json")
    payload.update(
        {
            "policy": lower_limit.model_dump(mode="json"),
            "policy_sha256": lower_limit.policy_sha256,
            "receipt_sha256": "",
        }
    )

    with pytest.raises(ValidationError, match="maximum|max_rounds|round"):
        ArtifactReviewReceipt.model_validate(payload)


def _failed_generation_receipt() -> GeneratedMediaReceipt:
    context = _context(artifact_id="round-4-terminal-call")
    return GeneratedMediaCoordinator(
        ExchangeInvalidMediaDriver(generation_violation="wrong_request")
    ).run(
        multimodal.GeneratedMediaIntent(
            intent_id="round-4-terminal-intent",
            artifact_id=context.artifact_id,
            purpose="Exact terminal ledger example.",
            prompt="Generate an explanation-only image.",
            media_type="image/png",
            requested_candidates=2,
            input_evidence_ids=context.evidence_ids,
            context_binding_sha256=context.binding_sha256,
            version=1,
        ),
        context=context,
        policy=_policy(),
    )


def test_terminal_completed_call_requires_exact_typed_route_and_result() -> None:
    receipt = _failed_generation_receipt()
    original = receipt.call_records[0]
    forged = ModelCallRecord.model_validate(
        {
            **original.model_dump(mode="json"),
            "status": "completed",
            "model_route_sha256": "7" * 64,
            "result_sha256": "8" * 64,
            "failure_reason": None,
            "call_sha256": "",
        }
    )
    payload = receipt.model_dump(mode="json")
    payload.update(
        {
            "call_records": [forged.model_dump(mode="json")],
            "receipt_sha256": "",
        }
    )

    with pytest.raises(
        ValidationError,
        match="typed|route|result|completed",
    ):
        GeneratedMediaReceipt.model_validate(payload)


def test_terminal_call_ledger_rejects_extra_orphan_operation() -> None:
    receipt = _failed_generation_receipt()
    orphan = ModelCallRecord(
        sequence=1,
        operation="semantic_critic",
        request_sha256="9" * 64,
        status="failed",
        cost_usd=0.0,
        elapsed_after_seconds=receipt.wall_time_seconds,
        model_route_sha256=None,
        result_sha256=None,
        failure_reason="orphaned terminal exchange",
    )
    payload = receipt.model_dump(mode="json")
    payload.update(
        {
            "call_records": [
                receipt.call_records[0].model_dump(mode="json"),
                orphan.model_dump(mode="json"),
            ],
            "model_calls": 2,
            "receipt_sha256": "",
        }
    )

    with pytest.raises(
        ValidationError,
        match="orphan|extra|operation|request|estimate|prefix",
    ):
        GeneratedMediaReceipt.model_validate(payload)
