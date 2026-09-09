from __future__ import annotations

from typing import Any, Literal

import pytest
from pydantic import ValidationError

from getinfo.multimodal import (
    ArtifactCandidate,
    ArtifactReviewLoop,
    CapabilityReceipt,
    CriticRequest,
    CriticReview,
    GeneratedMediaCoordinator,
    GeneratedMediaReceipt,
    ReviewFinding,
    RevisionRequest,
    RevisionResult,
    capture_candidate_screenshot,
)
from getinfo.multimodal.validation import validate_critic_exchange
from tests.multimodal.test_task6_corrective_round2 import (
    ArtifactDriver,
    MediaDriver,
    _context,
    _generated_receipt,
    _intent,
    _policy,
    _report_candidate,
    _route,
    _sha256,
)


def _captured_html_candidate(
    context: Any,
    *,
    candidate_id: str,
    content: str,
    parent_candidate_sha256: str | None = None,
    addressed_finding_ids: tuple[str, ...] = (),
) -> ArtifactCandidate:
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


def _fixed_overflow_html(marker: str) -> str:
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    html, body {{ margin: 0; }}
    main {{ height: 3200px; background: white; }}
    .uncaptured {{
      position: fixed;
      top: 105vh;
      left: 0;
      width: 320px;
      height: 80px;
      background: black;
      color: white;
    }}
  </style>
</head>
<body>
  <main>Canonical report body.</main>
  <div class="uncaptured">Fixed tail: {marker}</div>
</body>
</html>
"""


def _delayed_growth_html(marker: str) -> str:
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    html, body {{ margin: 0; }}
    #body {{ height: 1500px; background: white; }}
    footer {{ height: 100px; background: black; color: white; }}
  </style>
</head>
<body>
  <main id="body">Canonical report body.</main>
  <footer>Delayed tail: {marker}</footer>
  <script>
    window.addEventListener("load", () => {{
      setTimeout(() => {{
        document.getElementById("body").style.height = "3100px";
      }}, 100);
    }});
  </script>
</body>
</html>
"""


class _AdversarialHtmlRevisionDriver(ArtifactDriver):
    def __init__(self, content_factory: Any) -> None:
        super().__init__()
        self._content_factory = content_factory
        self._markers = ("BETA", "OMEGA")

    def generate(self, request: object) -> RevisionResult:
        assert isinstance(request, RevisionRequest)
        marker = self._markers[self.revisions]
        self.revisions += 1
        candidate = _captured_html_candidate(
            request.context,
            candidate_id=f"candidate-round10-{self.revisions}",
            content=self._content_factory(marker),
            parent_candidate_sha256=request.candidate.candidate_sha256,
            addressed_finding_ids=tuple(
                finding.finding_id for finding in request.findings
            ),
        )
        return RevisionResult(
            status="completed",
            candidate=candidate,
            model_route=_route(request.request_sha256, "artifact_revision"),
            cost_usd=0.0,
        )


def _attempt_adversarial_publishable_history(content_factory: Any) -> None:
    context = _context(artifact_id="round-10-capture-completeness")
    receipt = ArtifactReviewLoop(
        _AdversarialHtmlRevisionDriver(content_factory)
    ).run(
        _captured_html_candidate(
            context,
            candidate_id="candidate-round10-0",
            content=content_factory("ALPHA"),
        ),
        policy=_policy(),
        context=context,
    )
    receipt.assert_publishable()


def test_publishable_history_fails_closed_for_fixed_content_below_every_viewport() -> None:
    with pytest.raises(ValueError, match="visual overflow|capture coverage"):
        _attempt_adversarial_publishable_history(_fixed_overflow_html)


def test_publishable_history_fails_closed_for_deterministic_delayed_height_growth() -> None:
    with pytest.raises(ValueError, match="active content|layout mutation"):
        _attempt_adversarial_publishable_history(_delayed_growth_html)


def test_rehashed_terminal_wall_summary_cannot_invent_budget_exhaustion() -> None:
    receipt = _generated_receipt()
    last_request_sha256 = receipt.call_records[-1].request_sha256
    exhausted = CapabilityReceipt(
        capability="wall_time_budget",
        status="exhausted",
        reason="wall_time_budget_exhausted",
        request_sha256=last_request_sha256,
    )
    forged = receipt.model_copy(
        update={
            "status": "blocked_budget",
            "wall_time_seconds": receipt.policy.max_wall_time_seconds + 1.0,
            "selection": None,
            "capability_receipts": (
                *receipt.capability_receipts,
                exhausted,
            ),
            "blockers": ("wall_time_budget_exhausted",),
            "receipt_sha256": "",
        }
    )
    forged = forged.model_copy(
        update={"receipt_sha256": forged.expected_record_sha256()}
    )

    with pytest.raises(
        ValidationError,
        match="terminal.*time|clock|wall.*event|budget event",
    ):
        GeneratedMediaReceipt.model_validate_json(forged.model_dump_json())


class _SelectionBoundaryClock:
    def __init__(self) -> None:
        self.armed = False
        self._armed_observations = 0

    def __call__(self) -> float:
        if not self.armed:
            return 0.0
        self._armed_observations += 1
        if self._armed_observations == 1:
            return 0.5
        return 2.0


class _SelectionBoundaryDriver(MediaDriver):
    def __init__(self, clock: _SelectionBoundaryClock) -> None:
        super().__init__()
        self._clock = clock
        self._review_count = 0

    def review(self, request: CriticRequest) -> object:
        review = super().review(request)
        self._review_count += 1
        if self._review_count == request.generated_media_intent.requested_candidates:
            self._clock.armed = True
        return review


def test_selection_boundary_wall_timeout_returns_one_canonical_terminal_event() -> None:
    context = _context(artifact_id="round-10-selection-wall")
    clock = _SelectionBoundaryClock()
    receipt = GeneratedMediaCoordinator(
        _SelectionBoundaryDriver(clock),
        clock=clock,
    ).run(
        _intent(context),
        context=context,
        policy=_policy(max_wall_time_seconds=1.0),
    )

    assert receipt.status == "blocked_budget"
    assert receipt.selection is None
    assert receipt.wall_time_seconds == 2.0
    terminal_event = receipt.terminal_budget_event
    assert terminal_event.phase == "selection"
    assert terminal_event.request_sha256 is None
    assert terminal_event.selection_sha256 is not None
    assert terminal_event.elapsed_seconds == receipt.wall_time_seconds
    exhausted = tuple(
        item
        for item in receipt.capability_receipts
        if item.status == "exhausted"
    )
    assert len(exhausted) == 1
    assert exhausted[0].selection_sha256 == terminal_event.selection_sha256
    assert exhausted[0].request_sha256 is None
    GeneratedMediaReceipt.model_validate_json(receipt.model_dump_json())


class _UnavailableVisualReviewDriver(MediaDriver):
    def __init__(self, unavailable_at: int) -> None:
        super().__init__()
        self._unavailable_at = unavailable_at
        self._review_count = 0

    def review(self, request: CriticRequest) -> object:
        self._review_count += 1
        if self._review_count != self._unavailable_at:
            return super().review(request)
        return CriticReview(
            stage="visual_critic",
            status="unavailable",
            candidate_sha256=request.candidate.candidate_sha256,
            context_binding_sha256=request.context.binding_sha256,
            screenshot_sha256=None,
            model_route=_route(request.request_sha256, "visual_critic"),
            cost_usd=0.0,
            unavailable_reason="vision_review_became_unavailable",
        )


@pytest.mark.parametrize("unavailable_at", [1, 2])
@pytest.mark.parametrize("boundary", ["runtime", "object", "json"])
def test_post_generation_visual_unavailability_preserves_exact_pending_review(
    unavailable_at: int,
    boundary: Literal["runtime", "object", "json"],
) -> None:
    context = _context(
        artifact_id=f"round-10-vision-unavailable-{unavailable_at}-{boundary}"
    )
    receipt = GeneratedMediaCoordinator(
        _UnavailableVisualReviewDriver(unavailable_at)
    ).run(
        _intent(context),
        context=context,
        policy=_policy(),
    )
    if boundary == "object":
        receipt = GeneratedMediaReceipt.model_validate(
            receipt.model_dump(mode="json")
        )
    elif boundary == "json":
        receipt = GeneratedMediaReceipt.model_validate_json(
            receipt.model_dump_json()
        )

    assert receipt.status == "queued_capability_unavailable"
    assert receipt.generation_result is not None
    assert receipt.generation_result.status == "completed"
    assert len(receipt.assets) == 2
    assert receipt.selection is None
    assert receipt.queued_request is not None
    pending_request = receipt.review_requests[unavailable_at - 1]
    assert receipt.queued_request.review_request == pending_request
    assert (
        receipt.queued_request.capability_receipt.request_sha256
        == pending_request.request_sha256
    )
    assert tuple(record.operation for record in receipt.call_records) == (
        "image_generation",
        *("visual_critic" for _ in range(unavailable_at)),
    )
    assert tuple(
        record.request_sha256 for record in receipt.call_records[1:]
    ) == tuple(
        request.request_sha256
        for request in receipt.review_requests[:unavailable_at]
    )


def _remove_persisted_asset_provenance(value: object) -> int:
    removed = 0
    if isinstance(value, dict):
        if {
            "asset_id",
            "content_base64",
            "intent_sha256",
        }.issubset(value):
            for field in (
                "image_width",
                "image_height",
                "provenance_sha256",
            ):
                if field in value:
                    value.pop(field)
                    removed += 1
        for item in value.values():
            removed += _remove_persisted_asset_provenance(item)
    elif isinstance(value, list):
        for item in value:
            removed += _remove_persisted_asset_provenance(item)
    return removed


def test_selected_receipt_requires_raw_persisted_dimensions_and_provenance_hash() -> None:
    receipt = _generated_receipt()
    payload = receipt.model_dump(mode="json")
    removed = _remove_persisted_asset_provenance(payload)
    assert removed > 0

    with pytest.raises(
        ValidationError,
        match="image_width|image_height|provenance_sha256|required",
    ):
        GeneratedMediaReceipt.model_validate(payload)


def test_critic_finding_screenshot_must_equal_its_exact_request_candidate() -> None:
    context = _context(artifact_id="round-10-finding-screenshot")
    candidate = _report_candidate(context)
    request = CriticRequest(
        stage="visual_critic",
        candidate=candidate,
        context=context,
        rubric=_policy().report_rubric,
        remaining_model_calls=10,
        remaining_cost_usd=10.0,
        remaining_wall_time_seconds=30.0,
    )
    finding = ReviewFinding(
        finding_id="wrong-screenshot-finding",
        stage="visual_critic",
        rubric="readability",
        severity="major",
        message="This finding cites a screenshot from another candidate.",
        candidate_sha256=candidate.candidate_sha256,
        context_binding_sha256=context.binding_sha256,
        evidence_ids=(context.evidence_ids[0],),
        screenshot_sha256="f" * 64,
    )
    review = CriticReview(
        stage="visual_critic",
        status="needs_revision",
        candidate_sha256=candidate.candidate_sha256,
        context_binding_sha256=context.binding_sha256,
        screenshot_sha256=candidate.screenshot.screenshot_sha256,
        findings=(finding,),
        model_route=_route(request.request_sha256, "visual_critic"),
        cost_usd=0.0,
    )

    with pytest.raises(ValueError, match="finding.*screenshot"):
        validate_critic_exchange(
            request,
            review,
            context=context,
            expected_rubric=request.rubric,
        )
