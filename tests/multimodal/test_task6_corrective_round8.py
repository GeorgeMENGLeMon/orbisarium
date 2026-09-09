from __future__ import annotations

import base64
import hashlib
from io import BytesIO
from typing import Any, Literal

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
    MediaGenerationRequest,
    MediaGenerationResult,
    ModelCallEstimate,
    ModelCallEstimateRecord,
    ModelCallRecord,
    ModelRoute,
    ReviewDecision,
    ReviewFinding,
    RevisionRequest,
    RevisionResult,
    capture_candidate_screenshot,
)
from tests.multimodal.test_task6_corrective_round2 import (
    ArtifactDriver,
    MediaDriver,
    _artifact_receipt,
    _context,
    _generated_receipt,
    _intent,
    _policy,
    _report_candidate,
    _route,
    _sha256,
)
from tests.multimodal.test_task6_corrective_round6 import (
    _rechain_artifact_terminal,
    _with_outer_hash,
)


def _html_content(tail: str) -> str:
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    html, body {{ margin: 0; padding: 0; }}
    .fixed {{ position: fixed; inset: 0 0 auto; height: 48px; background: white; }}
    .hero {{ height: 200vh; padding-top: 48px; box-sizing: border-box; }}
    .sticky {{ position: sticky; top: 48px; height: 52px; background: #d8edf8; }}
    .tail {{ height: 100px; background: #f7dfc8; }}
  </style>
</head>
<body>
  <div class="fixed">Canonical fixed header</div>
  <main class="hero">
    <div class="sticky">Canonical sticky section marker</div>
    <p>Viewport-relative body content.</p>
  </main>
  <footer class="tail">Tail marker: {tail}</footer>
</body>
</html>
"""


def _html_candidate(
    context: Any,
    *,
    tail: str,
    candidate_id: str,
    parent_candidate_sha256: str | None = None,
    addressed_finding_ids: tuple[str, ...] = (),
) -> ArtifactCandidate:
    content = _html_content(tail)
    candidate = ArtifactCandidate(
        candidate_id=candidate_id,
        artifact_id=context.artifact_id,
        artifact_type="report",
        media_type="text/html",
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


class _ViewportTailDriver(ArtifactDriver):
    def __init__(self) -> None:
        super().__init__()
        self._tails = ("BETA", "OMEGA")

    def generate(self, request: object) -> RevisionResult:
        assert isinstance(request, RevisionRequest)
        index = self.revisions
        self.revisions += 1
        revised = _html_candidate(
            request.context,
            tail=self._tails[index],
            candidate_id=f"candidate-vh-{self.revisions}",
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


def test_paginated_history_scrolls_one_canonical_vh_document_and_captures_tail() -> None:
    context = _context(artifact_id="round-8-canonical-pagination")
    receipt = ArtifactReviewLoop(_ViewportTailDriver()).run(
        _html_candidate(
            context,
            tail="ALPHA",
            candidate_id="candidate-vh-0",
        ),
        policy=_policy(),
        context=context,
    )

    assert receipt.status == "completed_validated"
    ledgers = []
    for candidate in receipt.candidates:
        screenshot = candidate.screenshot
        assert screenshot is not None
        assert (screenshot.viewport_width, screenshot.viewport_height) == (1200, 1600)
        assert screenshot.segment_count == 3
        assert screenshot.document_height == 3300
        assert tuple(segment.offset_y for segment in screenshot.segments) == (
            0,
            1600,
            1700,
        )
        assert all(
            (
                segment.document_width,
                segment.document_height,
            )
            == (
                screenshot.document_width,
                screenshot.document_height,
            )
            for segment in screenshot.segments
        )
        ledgers.append(
            tuple(segment.content_sha256 for segment in screenshot.segments)
        )
    assert len(set(ledgers)) == 3
    receipt.assert_publishable()


class _TwoFindingDriver(ArtifactDriver):
    def review(self, request: CriticRequest) -> CriticReview:
        if (
            request.candidate.candidate_id == "candidate-0"
            and request.stage == "semantic_critic"
        ):
            findings = tuple(
                ReviewFinding(
                    finding_id=f"active-{index}",
                    stage=request.stage,
                    rubric="evidence_fidelity",
                    severity="major",
                    message=f"Active semantic finding {index}.",
                    candidate_sha256=request.candidate.candidate_sha256,
                    context_binding_sha256=request.context.binding_sha256,
                    evidence_ids=(request.context.evidence_ids[index - 1],),
                    screenshot_sha256=request.candidate.screenshot.screenshot_sha256,
                )
                for index in (1, 2)
            )
            return CriticReview(
                stage=request.stage,
                status="needs_revision",
                candidate_sha256=request.candidate.candidate_sha256,
                context_binding_sha256=request.context.binding_sha256,
                screenshot_sha256=request.candidate.screenshot.screenshot_sha256,
                findings=findings,
                model_route=_route(request.request_sha256, request.stage),
                cost_usd=0.0,
            )
        return super().review(request)

    def generate(self, request: object) -> RevisionResult:
        assert isinstance(request, RevisionRequest)
        self.revisions += 1
        revised = _report_candidate(
            request.context,
            candidate_id=f"candidate-{self.revisions}",
            content=f"{request.candidate.content}\nRevision {self.revisions}.",
            parent_candidate_sha256=request.candidate.candidate_sha256,
            addressed_finding_ids=(request.findings[0].finding_id,),
        )
        return RevisionResult(
            status="completed",
            candidate=revised,
            model_route=_route(request.request_sha256, "artifact_revision"),
            cost_usd=0.0,
        )


def _two_finding_receipt() -> ArtifactReviewReceipt:
    context = _context(artifact_id="round-8-derived-findings")
    return ArtifactReviewLoop(_TwoFindingDriver()).run(
        _report_candidate(context),
        policy=_policy(),
        context=context,
    )


def _rechain_decisions(
    decisions: tuple[ReviewDecision, ...],
    *,
    replace_sequence: int,
    finding_sha256s: tuple[str, ...],
) -> tuple[ReviewDecision, ...]:
    rebuilt: list[ReviewDecision] = []
    for decision in decisions:
        payload = decision.model_dump(
            mode="python",
            exclude={"decision_sha256"},
        )
        payload["previous_decision_sha256"] = (
            rebuilt[-1].decision_sha256 if rebuilt else None
        )
        if decision.sequence == replace_sequence:
            payload["finding_sha256s"] = finding_sha256s
        rebuilt.append(ReviewDecision(**payload))
    return tuple(rebuilt)


def _forge_first_request_to_one_of_two_findings(
    receipt: ArtifactReviewReceipt,
) -> ArtifactReviewReceipt:
    original_request = receipt.revision_requests[0]
    original_result = receipt.revision_results[0]
    original_route = original_result.model_route
    assert original_route is not None
    forged_request = RevisionRequest(
        candidate=original_request.candidate,
        context=original_request.context,
        findings=(original_request.findings[0],),
        revision_number=original_request.revision_number,
        remaining_model_calls=original_request.remaining_model_calls,
        remaining_cost_usd=original_request.remaining_cost_usd,
        remaining_wall_time_seconds=original_request.remaining_wall_time_seconds,
    )
    forged_route = ModelRoute(
        provider=original_route.provider,
        model=original_route.model,
        capability=original_route.capability,
        request_sha256=forged_request.request_sha256,
        config_revision=original_route.config_revision,
    )
    forged_result = RevisionResult(
        status="completed",
        candidate=original_result.candidate,
        model_route=forged_route,
        cost_usd=original_result.cost_usd,
    )

    revision_requests = list(receipt.revision_requests)
    revision_requests[0] = forged_request
    revision_results = list(receipt.revision_results)
    revision_results[0] = forged_result
    routes = list(receipt.model_routes)
    route_index = next(
        index
        for index, route in enumerate(routes)
        if route.route_sha256 == original_route.route_sha256
    )
    routes[route_index] = forged_route
    calls = list(receipt.call_records)
    call_index = next(
        index
        for index, call in enumerate(calls)
        if call.operation == "artifact_revision"
        and call.request_sha256 == original_request.request_sha256
    )
    call = calls[call_index]
    calls[call_index] = ModelCallRecord(
        sequence=call.sequence,
        operation=call.operation,
        request_sha256=forged_request.request_sha256,
        status=call.status,
        cost_usd=call.cost_usd,
        elapsed_after_seconds=call.elapsed_after_seconds,
        model_route_sha256=forged_route.route_sha256,
        result_sha256=forged_result.result_sha256,
        failure_reason=call.failure_reason,
    )
    estimates = list(receipt.estimate_records)
    estimate_index = next(
        index
        for index, estimate in enumerate(estimates)
        if estimate.request_sha256 == original_request.request_sha256
    )
    estimate = estimates[estimate_index]
    estimates[estimate_index] = ModelCallEstimateRecord(
        sequence=estimate.sequence,
        operation=estimate.operation,
        request_sha256=forged_request.request_sha256,
        estimated_cost_usd=estimate.estimated_cost_usd,
        model_calls_before=estimate.model_calls_before,
        cost_before_usd=estimate.cost_before_usd,
        elapsed_after_seconds=estimate.elapsed_after_seconds,
    )
    revision_decision = next(
        decision
        for decision in receipt.decisions
        if decision.state == "revision_required"
        and decision.candidate_sha256
        == original_request.candidate.candidate_sha256
    )
    decisions = _rechain_decisions(
        receipt.decisions,
        replace_sequence=revision_decision.sequence,
        finding_sha256s=(original_request.findings[0].finding_sha256,),
    )
    return _with_outer_hash(
        receipt.model_copy(
            update={
                "revision_requests": tuple(revision_requests),
                "revision_results": tuple(revision_results),
                "model_routes": tuple(routes),
                "estimate_records": tuple(estimates),
                "call_records": tuple(calls),
                "decisions": decisions,
            }
        )
    )


@pytest.mark.parametrize("boundary", ["object", "json", "publication"])
def test_revision_request_is_derived_from_all_exact_round_findings(
    boundary: str,
) -> None:
    forged = _forge_first_request_to_one_of_two_findings(_two_finding_receipt())

    with pytest.raises(
        (ValidationError, ValueError),
        match="derived|active|critic|finding",
    ):
        if boundary == "object":
            ArtifactReviewReceipt.model_validate(forged.model_dump(mode="json"))
        elif boundary == "json":
            ArtifactReviewReceipt.model_validate_json(forged.model_dump_json())
        else:
            forged.assert_publishable()


def test_critic_decision_hashes_equal_its_exact_review_findings() -> None:
    receipt = _two_finding_receipt()
    semantic = next(
        decision
        for decision in receipt.decisions
        if decision.state == "semantic_critic"
        and decision.finding_sha256s
    )
    forged = _with_outer_hash(
        receipt.model_copy(
            update={
                "decisions": _rechain_decisions(
                    receipt.decisions,
                    replace_sequence=semantic.sequence,
                    finding_sha256s=(),
                )
            }
        )
    )

    with pytest.raises(ValidationError, match="critic|finding"):
        ArtifactReviewReceipt.model_validate_json(forged.model_dump_json())


def test_pending_revision_request_is_unique_contiguous_and_targets_current_tip() -> None:
    receipt = _two_finding_receipt()
    first = receipt.revision_requests[0]
    pending = RevisionRequest(
        candidate=first.candidate,
        context=first.context,
        findings=first.findings,
        revision_number=first.revision_number,
        remaining_model_calls=max(0, first.remaining_model_calls - 1),
        remaining_cost_usd=first.remaining_cost_usd,
        remaining_wall_time_seconds=first.remaining_wall_time_seconds,
    )
    reason = "driver_estimate_failed:RuntimeError"
    failed = CapabilityReceipt(
        capability="artifact_revision",
        status="failed",
        reason=reason,
        request_sha256=pending.request_sha256,
    )
    forged = receipt.model_copy(
        update={
            "status": "failed_provider",
            "revision_requests": (*receipt.revision_requests, pending),
            "capability_receipts": (*receipt.capability_receipts, failed),
            "blockers": (reason,),
        }
    )
    forged = forged.model_copy(
        update={
            "decisions": _rechain_artifact_terminal(
                forged,
                status="failed_provider",
                blockers=(reason,),
            )
        }
    )
    forged = _with_outer_hash(forged)

    with pytest.raises(
        ValidationError,
        match="unique|contiguous|current|tip|parent",
    ):
        ArtifactReviewReceipt.model_validate_json(forged.model_dump_json())


class _CollidingFindingDriver(ArtifactDriver):
    def review(self, request: CriticRequest) -> CriticReview:
        finding = ReviewFinding(
            finding_id="shared-finding-id",
            stage=request.stage,
            rubric=request.rubric[0],
            severity="major",
            message=f"{request.stage} independently found this issue.",
            candidate_sha256=request.candidate.candidate_sha256,
            context_binding_sha256=request.context.binding_sha256,
            evidence_ids=(request.context.evidence_ids[0],),
            screenshot_sha256=request.candidate.screenshot.screenshot_sha256,
        )
        return CriticReview(
            stage=request.stage,
            status="needs_revision",
            candidate_sha256=request.candidate.candidate_sha256,
            context_binding_sha256=request.context.binding_sha256,
            screenshot_sha256=request.candidate.screenshot.screenshot_sha256,
            findings=(finding,),
            model_route=_route(request.request_sha256, request.stage),
            cost_usd=0.0,
        )


def test_cross_critic_finding_id_collision_returns_truthful_terminal_receipt() -> None:
    context = _context(artifact_id="round-8-finding-id-collision")
    receipt = ArtifactReviewLoop(_CollidingFindingDriver()).run(
        _report_candidate(context),
        policy=_policy(),
        context=context,
    )

    assert receipt.status == "failed_quality_gate"
    assert receipt.blockers == ("cross_critic_finding_id_collision",)
    ArtifactReviewReceipt.model_validate_json(receipt.model_dump_json())


def _forge_invented_budget(
    receipt: ArtifactReviewReceipt | GeneratedMediaReceipt,
) -> ArtifactReviewReceipt | GeneratedMediaReceipt:
    request_sha256 = (
        receipt.revision_requests[-1].request_sha256
        if isinstance(receipt, ArtifactReviewReceipt)
        else receipt.generation_request.request_sha256
    )
    exhausted = CapabilityReceipt(
        capability="model_budget",
        status="exhausted",
        reason="model_call_budget_exhausted",
        request_sha256=request_sha256,
    )
    updates: dict[str, object] = {
        "status": "blocked_budget",
        "blockers": ("model_call_budget_exhausted",),
        "capability_receipts": (*receipt.capability_receipts, exhausted),
    }
    if isinstance(receipt, ArtifactReviewReceipt):
        updates["decisions"] = _rechain_artifact_terminal(
            receipt,
            status="blocked_budget",
            blockers=("model_call_budget_exhausted",),
        )
    else:
        updates["selection"] = None
    return _with_outer_hash(receipt.model_copy(update=updates))


@pytest.mark.parametrize("flow", ["artifact", "generated"])
def test_budget_claims_cannot_manufacture_exhaustion(
    flow: Literal["artifact", "generated"],
) -> None:
    receipt = _artifact_receipt() if flow == "artifact" else _generated_receipt()
    forged = _forge_invented_budget(receipt)
    receipt_type = (
        ArtifactReviewReceipt
        if isinstance(forged, ArtifactReviewReceipt)
        else GeneratedMediaReceipt
    )

    with pytest.raises(ValidationError, match="budget|exhaust"):
        receipt_type.model_validate_json(forged.model_dump_json())


class _ExpensiveEstimateArtifactDriver(ArtifactDriver):
    def estimate(self, _request: object) -> ModelCallEstimate:
        return ModelCallEstimate(estimated_cost_usd=11.0)


class _ExpensiveEstimateMediaDriver(MediaDriver):
    def estimate(self, _request: object) -> ModelCallEstimate:
        return ModelCallEstimate(estimated_cost_usd=11.0)


@pytest.mark.parametrize("flow", ["artifact", "generated"])
def test_precall_cost_exhaustion_persists_exact_estimate_and_pending_request(
    flow: Literal["artifact", "generated"],
) -> None:
    context = _context(artifact_id=f"round-8-precall-cost-{flow}")
    if flow == "artifact":
        receipt: Any = ArtifactReviewLoop(_ExpensiveEstimateArtifactDriver()).run(
            _report_candidate(context),
            policy=_policy(max_cost_usd=10.0),
            context=context,
        )
        pending_request = receipt.critic_requests[-1]
    else:
        receipt = GeneratedMediaCoordinator(_ExpensiveEstimateMediaDriver()).run(
            _intent(context),
            context=context,
            policy=_policy(max_cost_usd=10.0),
        )
        pending_request = receipt.generation_request

    assert receipt.status == "blocked_budget"
    assert len(receipt.estimate_records) == 1
    estimate = receipt.estimate_records[0]
    assert estimate.request_sha256 == pending_request.request_sha256
    assert estimate.estimated_cost_usd == 11.0
    exhausted = tuple(
        item
        for item in receipt.capability_receipts
        if item.status == "exhausted"
    )
    assert len(exhausted) == 1
    assert exhausted[0].request_sha256 == pending_request.request_sha256
    type(receipt).model_validate_json(receipt.model_dump_json())


@pytest.mark.parametrize("flow", ["artifact", "generated"])
def test_precall_at_limit_rejects_extra_or_historical_exhaustion_evidence(
    flow: Literal["artifact", "generated"],
) -> None:
    context = _context(artifact_id=f"round-8-precall-limit-{flow}")
    if flow == "artifact":
        receipt: Any = ArtifactReviewLoop(ArtifactDriver()).run(
            _report_candidate(context),
            policy=_policy(max_model_calls=2),
            context=context,
        )
        historical_request = receipt.critic_requests[0].request_sha256
    else:
        receipt = GeneratedMediaCoordinator(MediaDriver()).run(
            _intent(context),
            context=context,
            policy=_policy(max_model_calls=1),
        )
        historical_request = receipt.generation_request.request_sha256
    assert receipt.status == "blocked_budget"
    extra = CapabilityReceipt(
        capability="model_budget",
        status="exhausted",
        reason="model_call_budget_exhausted",
        request_sha256=historical_request,
    )
    forged = _with_outer_hash(
        receipt.model_copy(
            update={
                "capability_receipts": (
                    *receipt.capability_receipts,
                    extra,
                )
            }
        )
    )

    with pytest.raises(ValidationError, match="budget|exhaust|evidence|request"):
        type(receipt).model_validate_json(forged.model_dump_json())


class _TerminalMediaDriver(MediaDriver):
    def __init__(
        self,
        mode: Literal[
            "selected",
            "failed_provider",
            "failed_quality_gate",
            "blocked_budget",
        ],
    ) -> None:
        super().__init__()
        self.mode = mode
        self.review_count = 0

    def review(self, request: CriticRequest) -> CriticReview:
        self.review_count += 1
        if self.mode == "failed_provider":
            raise RuntimeError("visual provider failed")
        if self.mode == "failed_quality_gate":
            finding = ReviewFinding(
                finding_id=f"generated-failure-{self.review_count}",
                stage="visual_critic",
                rubric="visual_defects",
                severity="critical",
                message="Generated candidate has a critical visual defect.",
                candidate_sha256=request.candidate.candidate_sha256,
                context_binding_sha256=request.context.binding_sha256,
            )
            return CriticReview(
                stage="visual_critic",
                status="needs_revision",
                candidate_sha256=request.candidate.candidate_sha256,
                context_binding_sha256=request.context.binding_sha256,
                screenshot_sha256=None,
                findings=(finding,),
                model_route=_route(request.request_sha256, "visual_critic"),
                cost_usd=0.0,
            )
        return CriticReview(
            stage="visual_critic",
            status="pass",
            candidate_sha256=request.candidate.candidate_sha256,
            context_binding_sha256=request.context.binding_sha256,
            screenshot_sha256=None,
            model_route=_route(request.request_sha256, "visual_critic"),
            cost_usd=11.0 if self.mode == "blocked_budget" else 0.0,
        )


def _terminal_generated_receipt(
    mode: Literal[
        "selected",
        "failed_provider",
        "failed_quality_gate",
        "blocked_budget",
    ],
) -> GeneratedMediaReceipt:
    context = _context(artifact_id=f"round-8-call-order-{mode}")
    return GeneratedMediaCoordinator(_TerminalMediaDriver(mode)).run(
        _intent(context),
        context=context,
        policy=_policy(
            max_cost_usd=10.0 if mode == "blocked_budget" else 100.0
        ),
    )


def _reorder_calls(
    receipt: GeneratedMediaReceipt,
    order: tuple[int, ...],
) -> GeneratedMediaReceipt:
    original = receipt.call_records
    elapsed = tuple(record.elapsed_after_seconds for record in original)
    records = []
    for sequence, source_index in enumerate(order):
        record = original[source_index]
        records.append(
            ModelCallRecord(
                sequence=sequence,
                operation=record.operation,
                request_sha256=record.request_sha256,
                status=record.status,
                cost_usd=record.cost_usd,
                elapsed_after_seconds=elapsed[sequence],
                model_route_sha256=record.model_route_sha256,
                result_sha256=record.result_sha256,
                failure_reason=record.failure_reason,
            )
        )
    return _with_outer_hash(
        receipt.model_copy(update={"call_records": tuple(records)})
    )


@pytest.mark.parametrize(
    "mode",
    [
        "selected",
        "failed_provider",
        "failed_quality_gate",
        "blocked_budget",
    ],
)
def test_every_generated_terminal_requires_generation_before_visual_calls(
    mode: Literal[
        "selected",
        "failed_provider",
        "failed_quality_gate",
        "blocked_budget",
    ],
) -> None:
    receipt = _terminal_generated_receipt(mode)
    assert len(receipt.call_records) >= 2
    order = (1, 0, *range(2, len(receipt.call_records)))
    forged = _reorder_calls(receipt, order)

    with pytest.raises(ValidationError, match="generation|order|prefix"):
        GeneratedMediaReceipt.model_validate_json(forged.model_dump_json())


class _UnavailableGenerationDriver(MediaDriver):
    def generate(self, request: object) -> MediaGenerationResult:
        assert isinstance(request, MediaGenerationRequest)
        return MediaGenerationResult(
            status="unavailable",
            intent_sha256=request.intent.intent_sha256,
            assets=(),
            model_route=_route(request.request_sha256, "image_generation"),
            cost_usd=0.0,
            unavailable_reason="image_generation_unavailable",
        )


def test_unavailable_generated_terminal_has_one_first_generation_call() -> None:
    context = _context(artifact_id="round-8-call-order-unavailable")
    receipt = GeneratedMediaCoordinator(_UnavailableGenerationDriver()).run(
        _intent(context),
        context=context,
        policy=_policy(),
    )

    assert receipt.status == "queued_capability_unavailable"
    assert tuple(record.operation for record in receipt.call_records) == (
        "image_generation",
    )
    GeneratedMediaReceipt.model_validate_json(receipt.model_dump_json())


def test_visual_call_order_matches_exact_generated_request_prefix() -> None:
    receipt = _terminal_generated_receipt("selected")
    assert len(receipt.call_records) == 3
    forged = _reorder_calls(receipt, (0, 2, 1))

    with pytest.raises(ValidationError, match="order|prefix|request"):
        GeneratedMediaReceipt.model_validate_json(forged.model_dump_json())


INVALID_RASTERS = {
    "image/png": (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR"
        b"\x00\x00\x00\x00\x00\x00\x00\x00"
    ),
    "image/jpeg": b"\xff\xd8\x00\xff\xd9",
    "image/webp": b"RIFF\x04\x00\x00\x00WEBP",
}


def _intent_for_media(
    context: Any,
    media_type: Literal["image/png", "image/jpeg", "image/webp"],
) -> GeneratedMediaIntent:
    return GeneratedMediaIntent(
        intent_id=f"intent-round-8-{media_type}",
        artifact_id=context.artifact_id,
        purpose="Explain evidence without establishing facts.",
        prompt="Create a compact evidence-bound visual explanation.",
        media_type=media_type,
        requested_candidates=2,
        input_evidence_ids=context.evidence_ids,
        context_binding_sha256=context.binding_sha256,
        version=1,
    )


@pytest.mark.parametrize("media_type", tuple(INVALID_RASTERS))
def test_generated_provenance_fully_decodes_same_signature_malformed_rasters(
    media_type: Literal["image/png", "image/jpeg", "image/webp"],
) -> None:
    context = _context(artifact_id=f"round-8-invalid-{media_type}")
    intent = _intent_for_media(context, media_type)
    route = _route("a" * 64, "image_generation")

    with pytest.raises(ValidationError, match="decode|malformed|truncated|image"):
        GeneratedMediaAsset.from_bytes(
            asset_id="invalid-raster",
            intent_sha256=intent.intent_sha256,
            version=intent.version,
            content=INVALID_RASTERS[media_type],
            media_type=media_type,
            input_evidence_ids=intent.input_evidence_ids,
            provider=route.provider,
            model=route.model,
            model_route_sha256=route.route_sha256,
            created_at="2026-07-27T00:00:00Z",
        )


def _encoded_image(
    media_type: Literal["image/png", "image/jpeg", "image/webp"],
) -> bytes:
    output = BytesIO()
    image = Image.new("RGB", (13, 7), color=(24, 88, 136))
    image.save(
        output,
        format={
            "image/png": "PNG",
            "image/jpeg": "JPEG",
            "image/webp": "WEBP",
        }[media_type],
    )
    return output.getvalue()


@pytest.mark.parametrize(
    "media_type",
    ("image/png", "image/jpeg", "image/webp"),
)
def test_generated_provenance_persists_and_replays_decoded_dimensions(
    media_type: Literal["image/png", "image/jpeg", "image/webp"],
) -> None:
    context = _context(artifact_id=f"round-8-dimensions-{media_type}")
    intent = _intent_for_media(context, media_type)
    route = _route("b" * 64, "image_generation")
    asset = GeneratedMediaAsset.from_bytes(
        asset_id="decoded-raster",
        intent_sha256=intent.intent_sha256,
        version=intent.version,
        content=_encoded_image(media_type),
        media_type=media_type,
        input_evidence_ids=intent.input_evidence_ids,
        provider=route.provider,
        model=route.model,
        model_route_sha256=route.route_sha256,
        created_at="2026-07-27T00:00:00Z",
    )

    assert (asset.image_width, asset.image_height) == (13, 7)
    replayed = GeneratedMediaAsset.model_validate_json(asset.model_dump_json())
    assert (replayed.image_width, replayed.image_height) == (13, 7)


class _MalformedJpegDriver(MediaDriver):
    def generate(self, request: object) -> MediaGenerationResult:
        assert isinstance(request, MediaGenerationRequest)
        route = _route(request.request_sha256, "image_generation")
        assets = tuple(
            GeneratedMediaAsset.from_bytes(
                asset_id=f"invalid-jpeg-{index}",
                intent_sha256=request.intent.intent_sha256,
                version=request.intent.version,
                content=b"\xff\xd8" + bytes([index]) + b"\xff\xd9",
                media_type="image/jpeg",
                input_evidence_ids=request.intent.input_evidence_ids,
                provider=route.provider,
                model=route.model,
                model_route_sha256=route.route_sha256,
                created_at="2026-07-27T00:00:00Z",
            )
            for index in range(request.intent.requested_candidates)
        )
        return MediaGenerationResult(
            status="completed",
            intent_sha256=request.intent.intent_sha256,
            assets=assets,
            model_route=route,
            cost_usd=0.0,
        )


def test_malformed_same_signature_assets_cannot_reach_selection_or_publication() -> None:
    context = _context(artifact_id="round-8-malformed-jpeg-selection")
    receipt = GeneratedMediaCoordinator(_MalformedJpegDriver()).run(
        _intent_for_media(context, "image/jpeg"),
        context=context,
        policy=_policy(),
    )

    assert receipt.status == "failed_provider"
    assert receipt.assets == ()
    assert not receipt.publishable
