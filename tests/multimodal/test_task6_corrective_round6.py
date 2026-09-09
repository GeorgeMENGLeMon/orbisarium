from __future__ import annotations

import subprocess
from collections.abc import Callable
from typing import Any, Literal

import pytest
from pydantic import ValidationError

import getinfo.multimodal.capture as capture_module
from getinfo.multimodal import (
    ArtifactReviewLoop,
    ArtifactReviewReceipt,
    CapabilityReceipt,
    GeneratedMediaCoordinator,
    GeneratedMediaReceipt,
    MediaGenerationRequest,
    MediaGenerationResult,
    ModelCallEstimateRecord,
    ModelCallRecord,
    ModelRoute,
    ReviewDecision,
    ReviewFinding,
    ReviewPolicy,
    RevisionRequest,
    RevisionResult,
)
from tests.multimodal.test_task6_corrective_round2 import (
    ArtifactDriver,
    MediaDriver,
    _artifact_receipt,
    _asset,
    _context,
    _intent,
    _policy,
    _report_candidate,
    _route,
)
from tests.multimodal.test_task6_corrective_round3 import (
    ExchangeInvalidMediaDriver,
    FailingArtifactDriver,
    FailingMediaDriver,
    MutableClock,
)
from tests.multimodal.test_task6_corrective_round4 import (
    _capture,
    _uncaptured_report,
)


@pytest.fixture(scope="module")
def publication_receipt() -> ArtifactReviewReceipt:
    return _artifact_receipt()


def test_every_publication_assertion_reexecutes_renderer_after_process_failure(
    publication_receipt: ArtifactReviewReceipt,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publication_receipt.assert_publishable()
    launches = 0

    def fail_launch(*_args: object, **_kwargs: object) -> object:
        nonlocal launches
        launches += 1
        raise OSError("renderer stopped after the first publication")

    monkeypatch.setattr(capture_module.subprocess, "Popen", fail_launch)

    with pytest.raises(
        capture_module.CaptureCapabilityUnavailable,
        match="unavailable",
    ):
        publication_receipt.assert_publishable()
    assert launches >= 1


def test_every_publication_assertion_refreshes_exact_renderer_version(
    publication_receipt: ArtifactReviewReceipt,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publication_receipt.assert_publishable()
    original_run = capture_module.subprocess.run
    refreshes = 0

    def drift_version(
        command: list[str],
        *args: object,
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        nonlocal refreshes
        if "--version" in command:
            refreshes += 1
            return subprocess.CompletedProcess(
                command,
                0,
                stdout="Chromium renderer drifted after review\n",
                stderr="",
            )
        return original_run(command, *args, **kwargs)

    monkeypatch.setattr(capture_module.subprocess, "run", drift_version)

    with pytest.raises(
        capture_module.CaptureCapabilityUnavailable,
        match="version|unavailable",
    ):
        publication_receipt.assert_publishable()
    assert refreshes >= 1


def test_revision_request_rejects_findings_from_another_parent_or_context() -> None:
    receipt = _artifact_receipt()
    request = receipt.revision_requests[0]
    wrong_target = ReviewFinding(
        finding_id="unrelated-future-finding",
        stage="revision_required",
        rubric="minimum_changed_revision",
        severity="major",
        message="This finding does not belong to the immediate parent.",
        candidate_sha256="f" * 64,
        context_binding_sha256="e" * 64,
    )

    with pytest.raises(
        ValidationError,
        match="candidate|context|parent|finding",
    ):
        RevisionRequest(
            candidate=request.candidate,
            context=request.context,
            findings=(wrong_target,),
            revision_number=request.revision_number,
            remaining_model_calls=request.remaining_model_calls,
            remaining_cost_usd=request.remaining_cost_usd,
            remaining_wall_time_seconds=request.remaining_wall_time_seconds,
        )


def _replace_first_revision_request_with_inactive_finding(
    receipt: ArtifactReviewReceipt,
) -> ArtifactReviewReceipt:
    original_request = receipt.revision_requests[0]
    original_result = receipt.revision_results[0]
    original_route = original_result.model_route
    assert original_route is not None
    inactive = ReviewFinding(
        finding_id="inactive-parent-finding",
        stage="revision_required",
        rubric="minimum_changed_revision",
        severity="major",
        message="This parent-bound finding was never active in the review round.",
        candidate_sha256=original_request.candidate.candidate_sha256,
        context_binding_sha256=original_request.context.binding_sha256,
        screenshot_sha256=(
            original_request.candidate.screenshot.screenshot_sha256
            if original_request.candidate.screenshot is not None
            else None
        ),
    )
    forged_request = RevisionRequest(
        candidate=original_request.candidate,
        context=original_request.context,
        findings=(*original_request.findings, inactive),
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
    call_records = list(receipt.call_records)
    target_call_index = next(
        index
        for index, record in enumerate(call_records)
        if record.operation == "artifact_revision"
        and record.request_sha256 == original_request.request_sha256
    )
    original_call = call_records[target_call_index]
    call_records[target_call_index] = ModelCallRecord(
        sequence=original_call.sequence,
        operation=original_call.operation,
        request_sha256=forged_request.request_sha256,
        status=original_call.status,
        cost_usd=original_call.cost_usd,
        elapsed_after_seconds=original_call.elapsed_after_seconds,
        model_route_sha256=forged_route.route_sha256,
        result_sha256=forged_result.result_sha256,
        failure_reason=original_call.failure_reason,
    )
    estimate_records = list(receipt.estimate_records)
    target_estimate_index = next(
        index
        for index, record in enumerate(estimate_records)
        if record.operation == "artifact_revision"
        and record.request_sha256 == original_request.request_sha256
    )
    original_estimate = estimate_records[target_estimate_index]
    estimate_records[target_estimate_index] = ModelCallEstimateRecord(
        sequence=original_estimate.sequence,
        operation=original_estimate.operation,
        request_sha256=forged_request.request_sha256,
        estimated_cost_usd=original_estimate.estimated_cost_usd,
        model_calls_before=original_estimate.model_calls_before,
        cost_before_usd=original_estimate.cost_before_usd,
        elapsed_after_seconds=original_estimate.elapsed_after_seconds,
    )
    model_routes = list(receipt.model_routes)
    target_route_index = next(
        index
        for index, route in enumerate(model_routes)
        if route.route_sha256 == original_route.route_sha256
    )
    model_routes[target_route_index] = forged_route
    forged = receipt.model_copy(
        update={
            "findings": (*receipt.findings, inactive),
            "revision_requests": tuple(revision_requests),
            "revision_results": tuple(revision_results),
            "model_routes": tuple(model_routes),
            "estimate_records": tuple(estimate_records),
            "call_records": tuple(call_records),
            "receipt_sha256": "",
        }
    )
    return forged.model_copy(
        update={"receipt_sha256": forged.expected_record_sha256()}
    )


@pytest.mark.parametrize("boundary", ["object", "json", "publication"])
def test_revision_request_must_equal_active_parent_findings_at_every_boundary(
    boundary: str,
) -> None:
    forged = _replace_first_revision_request_with_inactive_finding(
        _artifact_receipt()
    )

    with pytest.raises(
        (ValidationError, ValueError),
        match="active|request finding|revision finding|addressed",
    ):
        if boundary == "object":
            ArtifactReviewReceipt.model_validate(forged.model_dump(mode="json"))
        elif boundary == "json":
            ArtifactReviewReceipt.model_validate_json(forged.model_dump_json())
        else:
            forged.assert_publishable()


class _ImmediateArtifactFailureDriver(ArtifactDriver):
    def review(self, _request: object) -> object:
        raise RuntimeError("artifact provider failed")


class _ImmediateMediaFailureDriver(MediaDriver):
    def generate(self, _request: object) -> object:
        raise RuntimeError("media provider failed")


def _rechain_artifact_terminal(
    receipt: ArtifactReviewReceipt,
    *,
    status: str,
    blockers: tuple[str, ...],
) -> tuple[ReviewDecision, ...]:
    rebuilt = list(receipt.decisions[:-1])
    terminal = receipt.decisions[-1]
    rebuilt.append(
        ReviewDecision(
            sequence=terminal.sequence,
            round_index=terminal.round_index,
            state=status,
            candidate_sha256=terminal.candidate_sha256,
            context_binding_sha256=terminal.context_binding_sha256,
            finding_sha256s=terminal.finding_sha256s,
            blockers=blockers,
            previous_decision_sha256=(
                rebuilt[-1].decision_sha256 if rebuilt else None
            ),
        )
    )
    return tuple(rebuilt)


def _with_outer_hash(record: Any) -> Any:
    unhashed = record.model_copy(update={"receipt_sha256": ""})
    return unhashed.model_copy(
        update={"receipt_sha256": unhashed.expected_record_sha256()}
    )


def _provider_and_budget_receipt(
    flow: Literal["artifact", "generated"],
    budget: Literal["calls", "cost", "wall"],
) -> ArtifactReviewReceipt | GeneratedMediaReceipt:
    context = _context(artifact_id=f"round-6-{flow}-{budget}")
    if budget == "wall":
        clock = MutableClock()
        if flow == "artifact":
            return ArtifactReviewLoop(
                FailingArtifactDriver(clock),
                clock=clock,
            ).run(
                _report_candidate(context),
                policy=_policy(max_wall_time_seconds=1.0),
                context=context,
            )
        return GeneratedMediaCoordinator(
            FailingMediaDriver(clock),
            clock=clock,
        ).run(
            _intent(context),
            context=context,
            policy=_policy(max_wall_time_seconds=1.0),
        )

    if budget == "cost":
        if flow == "artifact":
            def invalid_review(request: Any) -> Any:
                from getinfo.multimodal import CriticReview

                return CriticReview(
                    stage=request.stage,
                    status="pass",
                    candidate_sha256=request.candidate.candidate_sha256,
                    context_binding_sha256=request.context.binding_sha256,
                    screenshot_sha256=request.candidate.screenshot.screenshot_sha256,
                    model_route=_route("1" * 64, request.stage),
                    cost_usd=11.0,
                )

            return ArtifactReviewLoop(
                ArtifactDriver(review_factory=invalid_review)
            ).run(
                _report_candidate(context),
                policy=_policy(max_cost_usd=10.0),
                context=context,
            )
        return GeneratedMediaCoordinator(
            ExchangeInvalidMediaDriver(
                generation_violation="wrong_request",
                cost_usd=11.0,
            )
        ).run(
            _intent(context),
            context=context,
            policy=_policy(max_cost_usd=10.0),
        )

    if flow == "artifact":
        receipt = ArtifactReviewLoop(_ImmediateArtifactFailureDriver()).run(
            _report_candidate(context),
            policy=_policy(),
            context=context,
        )
    else:
        receipt = GeneratedMediaCoordinator(_ImmediateMediaFailureDriver()).run(
            _intent(context),
            context=context,
            policy=_policy(),
        )
    lowered = ReviewPolicy.model_validate(
        {
            **receipt.policy.model_dump(mode="json"),
            "max_model_calls": 0,
        }
    )
    exhausted = CapabilityReceipt(
        capability="model_budget",
        status="exhausted",
        reason="model_call_budget_exhausted",
        request_sha256=receipt.call_records[0].request_sha256,
    )
    blockers = ("model_call_budget_exhausted", *receipt.blockers)
    updates: dict[str, object] = {
        "policy": lowered,
        "capability_receipts": (*receipt.capability_receipts, exhausted),
        "blockers": blockers,
    }
    if isinstance(receipt, ArtifactReviewReceipt):
        updates["policy_sha256"] = lowered.policy_sha256
        updates["decisions"] = _rechain_artifact_terminal(
            receipt,
            status=receipt.status,
            blockers=blockers,
        )
    return _with_outer_hash(receipt.model_copy(update=updates))


def _forge_failed_provider_status(
    receipt: ArtifactReviewReceipt | GeneratedMediaReceipt,
) -> ArtifactReviewReceipt | GeneratedMediaReceipt:
    updates: dict[str, object] = {"status": "failed_provider"}
    if isinstance(receipt, ArtifactReviewReceipt):
        updates["decisions"] = _rechain_artifact_terminal(
            receipt,
            status="failed_provider",
            blockers=receipt.blockers,
        )
    return _with_outer_hash(receipt.model_copy(update=updates))


@pytest.mark.parametrize("flow", ["artifact", "generated"])
@pytest.mark.parametrize("budget", ["calls", "cost", "wall"])
def test_terminal_replay_recomputes_budget_and_rejects_provider_status_substitution(
    flow: Literal["artifact", "generated"],
    budget: Literal["calls", "cost", "wall"],
) -> None:
    original = _provider_and_budget_receipt(flow, budget)
    forged = _forge_failed_provider_status(original)
    receipt_type = (
        ArtifactReviewReceipt
        if isinstance(forged, ArtifactReviewReceipt)
        else GeneratedMediaReceipt
    )

    with pytest.raises(
        ValidationError,
        match="budget|exhausted|blocked",
    ):
        receipt_type.model_validate_json(forged.model_dump_json())


class _AssetBearingTerminalMediaDriver(MediaDriver):
    def __init__(self, status: Literal["unavailable", "failed"]) -> None:
        super().__init__()
        self.status = status

    def generate(self, request: object) -> object:
        assert isinstance(request, MediaGenerationRequest)
        route = _route(request.request_sha256, "image_generation")
        asset = _asset(request.intent, route, index=0)
        return MediaGenerationResult.model_construct(
            status=self.status,
            intent_sha256=request.intent.intent_sha256,
            assets=(asset,),
            model_route=route,
            cost_usd=0.0,
            unavailable_reason=f"provider_{self.status}",
            result_sha256="",
        )


@pytest.mark.parametrize("status", ["unavailable", "failed"])
def test_noncompleted_generation_result_rejects_assets(
    status: Literal["unavailable", "failed"],
) -> None:
    context = _context(artifact_id=f"round-6-result-{status}")
    intent = _intent(context)
    route = _route("a" * 64, "image_generation")

    with pytest.raises(ValidationError, match="asset|non-completed"):
        MediaGenerationResult(
            status=status,
            intent_sha256=intent.intent_sha256,
            assets=(_asset(intent, route, index=0),),
            model_route=route,
            cost_usd=0.0,
            unavailable_reason=f"provider_{status}",
        )


@pytest.mark.parametrize("status", ["unavailable", "failed"])
def test_asset_bearing_terminal_exchange_is_discarded_from_failed_provenance(
    status: Literal["unavailable", "failed"],
) -> None:
    context = _context(artifact_id=f"round-6-runtime-{status}")
    receipt = GeneratedMediaCoordinator(
        _AssetBearingTerminalMediaDriver(status)
    ).run(
        _intent(context),
        context=context,
        policy=_policy(),
    )

    assert receipt.status == "failed_provider"
    assert receipt.generation_result is None
    assert receipt.assets == ()
    assert receipt.queued_request is None
    assert receipt.call_records[-1].status == "malformed"
    GeneratedMediaReceipt.model_validate_json(receipt.model_dump_json())


def _long_report(tail: str) -> str:
    body = "\n".join(
        f"Line {index:03d}: identical complete-report capture content."
        for index in range(260)
    )
    return f"# Complete report\n\n{body}\n\nTail marker: {tail}\n"


def test_report_capture_persists_bounded_segments_covering_below_fold_content() -> None:
    first, first_context = _uncaptured_report(
        artifact_id="round-6-complete-report-a",
        content=_long_report("ALPHA"),
    )
    second, second_context = _uncaptured_report(
        artifact_id="round-6-complete-report-b",
        content=_long_report("OMEGA"),
    )

    first_capture = _capture(first, first_context)
    second_capture = _capture(second, second_context)
    first_payload = first_capture.model_dump(mode="json")
    second_payload = second_capture.model_dump(mode="json")

    assert "segments" in first_payload
    assert first_payload["segment_count"] == len(first_payload["segments"])
    assert first_payload["segment_count"] > 1
    assert first_payload["segment_count"] <= first_payload["segment_limit"]
    assert all(
        segment["image_width"] <= 4096
        and segment["image_height"] <= 4096
        for segment in first_payload["segments"]
    )
    assert (
        first_payload["segments"][0]["content_sha256"]
        == second_payload["segments"][0]["content_sha256"]
    )
    assert tuple(
        segment["content_sha256"] for segment in first_payload["segments"]
    ) != tuple(
        segment["content_sha256"] for segment in second_payload["segments"]
    )


def test_report_capture_rejects_document_beyond_explicit_segment_policy() -> None:
    content = "\n".join(
        f"Overflow line {index:04d}: bounded capture must reject this document."
        for index in range(2_000)
    )
    candidate, context = _uncaptured_report(
        artifact_id="round-6-report-overflow",
        content=content,
    )

    with pytest.raises(ValueError, match="bounded|overflow|segment|maximum"):
        _capture(candidate, context)
