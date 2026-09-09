from __future__ import annotations

import base64
import io
import json
from pathlib import Path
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
    GeneratedMediaCoordinator,
    GeneratedMediaReceipt,
    GeneratedMediaSelection,
    ReviewFinding,
    RevisionRequest,
    canonical_sha256,
    capture_candidate_screenshot,
)
from tests.multimodal.test_task6_corrective_round10 import (
    _SelectionBoundaryClock,
    _SelectionBoundaryDriver,
    _attempt_adversarial_publishable_history,
)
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


def _fixed_pseudo_overflow_html(marker: str) -> str:
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    html, body {{ margin: 0; }}
    main {{ height: 3200px; background: white; }}
    body::after {{
      content: "Fixed pseudo tail: {marker}";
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
<body><main>Canonical report body.</main></body>
</html>
"""


def _uncaptured_html_candidate(
    *,
    artifact_id: str,
    content: str,
) -> tuple[ArtifactCandidate, Any]:
    context = _context(artifact_id=artifact_id)
    candidate = ArtifactCandidate(
        candidate_id=f"candidate-{artifact_id}",
        artifact_id=context.artifact_id,
        artifact_type="report",
        media_type="text/html",
        content=content,
        content_encoding="utf-8",
        content_sha256=_sha256(content),
        context_binding_sha256=context.binding_sha256,
        evidence_ids=context.evidence_ids,
    )
    return candidate, context


def _capture_html(*, artifact_id: str, content: str) -> object:
    candidate, context = _uncaptured_html_candidate(
        artifact_id=artifact_id,
        content=content,
    )
    return capture_candidate_screenshot(
        screenshot_id=f"screenshot-{artifact_id}",
        candidate=candidate,
        context=context,
    )


def test_publishable_history_fails_closed_for_fixed_after_below_every_viewport() -> None:
    with pytest.raises(ValueError, match="pseudo|generated content|capture coverage"):
        _attempt_adversarial_publishable_history(
            _fixed_pseudo_overflow_html
        )


@pytest.mark.parametrize(
    "inline_css",
    [
        "background-image:url('__URI__')",
        "--hero:url('__URI__');background-image:var(--hero)",
        "list-style-image:url('__URI__')",
    ],
)
def test_inline_external_css_is_rejected_before_its_bytes_can_change(
    tmp_path: Path,
    inline_css: str,
) -> None:
    external = tmp_path / "external.svg"
    uri = external.as_uri()
    content = f"""<!doctype html>
<html>
<body style="{inline_css.replace("__URI__", uri)}">
  <main style="height:1800px">Candidate bytes stay unchanged.</main>
</body>
</html>
"""
    candidate_sha256 = _sha256(content)

    for color in ("red", "blue"):
        external.write_text(
            (
                '<svg xmlns="http://www.w3.org/2000/svg" '
                'width="100" height="100">'
                f'<rect width="100" height="100" fill="{color}"/>'
                "</svg>"
            ),
            encoding="utf-8",
        )
        assert _sha256(content) == candidate_sha256
        with pytest.raises(ValueError, match="external resource|non-embedded"):
            _capture_html(
                artifact_id=f"round-12-inline-css-{color}",
                content=content,
            )


def test_blob_css_url_is_not_treated_as_embedded_candidate_bytes() -> None:
    content = """<!doctype html>
<html>
<body style="background-image:url('blob:https://example.test/unbound')">
  <main style="height:1800px">Blob bytes are not in this candidate.</main>
</body>
</html>
"""
    with pytest.raises(ValueError, match="external resource|non-embedded"):
        _capture_html(artifact_id="round-12-blob-css", content=content)


def test_animated_embedded_image_is_rejected_as_pixel_changing_media() -> None:
    encoded = io.BytesIO()
    first = Image.new("RGB", (2, 2), "red")
    second = Image.new("RGB", (2, 2), "blue")
    first.save(
        encoded,
        format="GIF",
        save_all=True,
        append_images=[second],
        duration=(50, 50),
        loop=0,
    )
    data_uri = "data:image/gif;base64," + base64.b64encode(
        encoded.getvalue()
    ).decode("ascii")
    content = f"""<!doctype html>
<html>
<body>
  <img src="{data_uri}" alt="">
  <main style="height:1800px">Animated pixels are not canonical.</main>
</body>
</html>
"""
    with pytest.raises(ValueError, match="animated|pixel-changing|embedded media"):
        _capture_html(artifact_id="round-12-animated-gif", content=content)


def _canonical_selection(
    receipt: GeneratedMediaReceipt,
) -> GeneratedMediaSelection:
    selected_id = receipt.review_requests[0].candidate.candidate_id
    return GeneratedMediaSelection(
        intent_sha256=receipt.intent.intent_sha256,
        selected_asset_id=selected_id,
        rejected_asset_ids=tuple(
            asset.asset_id
            for asset in receipt.assets
            if asset.asset_id != selected_id
        ),
        review_sha256s=tuple(
            review.review_sha256 for review in receipt.reviews
        ),
    )


def _terminal_decision_sha256(
    payload: dict[str, Any],
    *,
    attempted_selection_sha256: str | None,
) -> str:
    selection = payload.get("selection")
    queued = payload.get("queued_request")
    return canonical_sha256(
        {
            "status": payload["status"],
            "blockers": payload["blockers"],
            "selection_sha256": (
                selection["selection_sha256"]
                if isinstance(selection, dict)
                else attempted_selection_sha256
            ),
            "queued_request_sha256": (
                queued["queue_sha256"]
                if isinstance(queued, dict)
                else None
            ),
            "capability_receipt_sha256s": [
                item["capability_receipt_sha256"]
                for item in payload["capability_receipts"]
            ],
        }
    )


def _rehash_terminal_attack(
    payload: dict[str, Any],
    *,
    attempted_selection_sha256: str | None,
) -> None:
    event = payload["terminal_budget_event"]
    if "terminal_decision_sha256" in event:
        event["terminal_decision_sha256"] = _terminal_decision_sha256(
            payload,
            attempted_selection_sha256=attempted_selection_sha256,
        )
    if "timeline_sha256" in event:
        event["timeline_sha256"] = canonical_sha256(
            {
                "estimate_sha256s": [
                    item["estimate_sha256"]
                    for item in payload["estimate_records"]
                ],
                "call_sha256s": [
                    item["call_sha256"]
                    for item in payload["call_records"]
                ],
                "terminal_decision_sha256": event[
                    "terminal_decision_sha256"
                ],
            }
        )
    event["event_sha256"] = canonical_sha256(
        {
            key: value
            for key, value in event.items()
            if key != "event_sha256"
        }
    )
    payload["receipt_sha256"] = canonical_sha256(
        {
            key: value
            for key, value in payload.items()
            if key != "receipt_sha256"
        }
    )


def _selection_boundary_receipt() -> GeneratedMediaReceipt:
    context = _context(artifact_id="round-12-selection-wall")
    clock = _SelectionBoundaryClock()
    return GeneratedMediaCoordinator(
        _SelectionBoundaryDriver(clock),
        clock=clock,
    ).run(
        _intent(context),
        context=context,
        policy=_policy(max_wall_time_seconds=1.0),
    )


def test_fully_rehashed_blocked_receipt_cannot_become_selected() -> None:
    receipt = _selection_boundary_receipt()
    assert receipt.status == "blocked_budget"
    selection = _canonical_selection(receipt)
    payload = json.loads(receipt.model_dump_json())
    original_calls = payload["call_records"]
    original_estimates = payload["estimate_records"]

    payload["status"] = "selected"
    payload["selection"] = selection.model_dump(mode="json")
    payload["queued_request"] = None
    payload["wall_time_seconds"] = 0.5
    payload["blockers"] = []
    payload["capability_receipts"] = [
        item
        for item in payload["capability_receipts"]
        if item["status"] != "exhausted"
    ]
    event = payload["terminal_budget_event"]
    event.update(
        {
            "phase": "selection",
            "request_sha256": None,
            "selection_sha256": selection.selection_sha256,
            "elapsed_seconds": 0.5,
        }
    )
    _rehash_terminal_attack(
        payload,
        attempted_selection_sha256=selection.selection_sha256,
    )

    assert payload["call_records"] == original_calls
    assert payload["estimate_records"] == original_estimates
    with pytest.raises(
        (ValidationError, ValueError),
        match="authority|terminal.*event|clock",
    ):
        GeneratedMediaReceipt.model_validate_json(
            json.dumps(payload)
        ).assert_publishable()


def test_fully_rehashed_selected_receipt_cannot_become_blocked() -> None:
    receipt = _generated_receipt()
    selection = receipt.selection
    assert receipt.status == "selected"
    assert selection is not None
    payload = json.loads(receipt.model_dump_json())
    original_calls = payload["call_records"]
    original_estimates = payload["estimate_records"]
    exhausted = CapabilityReceipt(
        capability="wall_time_budget",
        status="exhausted",
        reason="wall_time_budget_exhausted",
        selection_sha256=selection.selection_sha256,
    )

    payload["status"] = "blocked_budget"
    payload["selection"] = None
    payload["queued_request"] = None
    payload["wall_time_seconds"] = receipt.policy.max_wall_time_seconds + 1.0
    payload["blockers"] = ["wall_time_budget_exhausted"]
    payload["capability_receipts"].append(
        exhausted.model_dump(mode="json")
    )
    event = payload["terminal_budget_event"]
    event.update(
        {
            "phase": "selection",
            "request_sha256": None,
            "selection_sha256": selection.selection_sha256,
            "elapsed_seconds": receipt.policy.max_wall_time_seconds + 1.0,
        }
    )
    _rehash_terminal_attack(
        payload,
        attempted_selection_sha256=selection.selection_sha256,
    )

    assert payload["call_records"] == original_calls
    assert payload["estimate_records"] == original_estimates
    with pytest.raises(
        (ValidationError, ValueError),
        match="authority|terminal.*event|clock",
    ):
        GeneratedMediaReceipt.model_validate_json(json.dumps(payload))


def test_selected_status_requires_its_exact_selection_phase_and_identity() -> None:
    receipt = _generated_receipt()
    payload = json.loads(receipt.model_dump_json())
    event = payload["terminal_budget_event"]
    event.update(
        {
            "phase": "finalization",
            "request_sha256": receipt.call_records[-1].request_sha256,
            "selection_sha256": None,
        }
    )
    _rehash_terminal_attack(
        payload,
        attempted_selection_sha256=None,
    )

    with pytest.raises(
        (ValidationError, ValueError),
        match="selected.*selection|canonical.*phase|authority",
    ):
        GeneratedMediaReceipt.model_validate_json(json.dumps(payload))


def test_raw_terminal_event_digest_is_mandatory_on_json_replay() -> None:
    receipt = _generated_receipt()
    payload = json.loads(receipt.model_dump_json())
    payload["terminal_budget_event"].pop("event_sha256")

    with pytest.raises(ValidationError, match="event_sha256|required"):
        GeneratedMediaReceipt.model_validate_json(json.dumps(payload))


class _ReasonlessUnavailableVisualDriver(MediaDriver):
    def __init__(
        self,
        *,
        unavailable_at: int,
        reason_mode: Literal["omitted", "empty"],
    ) -> None:
        super().__init__()
        self._unavailable_at = unavailable_at
        self._reason_mode = reason_mode
        self._review_count = 0

    def review(self, request: CriticRequest) -> object:
        self._review_count += 1
        if self._review_count != self._unavailable_at:
            return super().review(request)
        values: dict[str, Any] = {
            "stage": "visual_critic",
            "status": "unavailable",
            "candidate_sha256": request.candidate.candidate_sha256,
            "context_binding_sha256": request.context.binding_sha256,
            "screenshot_sha256": None,
            "model_route": _route(
                request.request_sha256,
                "visual_critic",
            ),
            "cost_usd": 0.0,
        }
        if self._reason_mode == "empty":
            values["unavailable_reason"] = ""
        return CriticReview(**values)


@pytest.mark.parametrize("unavailable_at", [1, 2])
@pytest.mark.parametrize("reason_mode", ["omitted", "empty"])
def test_reasonless_unavailable_review_returns_exact_quarantined_prefix(
    unavailable_at: int,
    reason_mode: Literal["omitted", "empty"],
) -> None:
    context = _context(
        artifact_id=(
            f"round-12-reasonless-{reason_mode}-{unavailable_at}"
        )
    )
    receipt = GeneratedMediaCoordinator(
        _ReasonlessUnavailableVisualDriver(
            unavailable_at=unavailable_at,
            reason_mode=reason_mode,
        )
    ).run(
        _intent(context),
        context=context,
        policy=_policy(),
    )
    receipt = GeneratedMediaReceipt.model_validate_json(
        receipt.model_dump_json()
    )

    assert receipt.status == "queued_capability_unavailable"
    assert receipt.generation_result is not None
    assert receipt.generation_result.status == "completed"
    assert receipt.assets == receipt.generation_result.assets
    assert len(receipt.assets) == 2
    assert receipt.selection is None
    assert receipt.queued_request is not None
    pending = receipt.review_requests[unavailable_at - 1]
    assert receipt.queued_request.review_request == pending
    assert receipt.reviews[-1].status == "unavailable"
    assert tuple(review.status for review in receipt.reviews[:-1]) == (
        "pass",
    ) * (unavailable_at - 1)
    assert tuple(
        record.request_sha256 for record in receipt.call_records[1:]
    ) == tuple(
        request.request_sha256
        for request in receipt.review_requests[:unavailable_at]
    )
    assert receipt.call_records[-1].result_sha256 == (
        receipt.reviews[-1].review_sha256
    )
    assert receipt.call_records[-1].failure_reason == (
        "vision_review_unavailable"
    )
    assert receipt.queued_request.capability_receipt.reason == (
        "vision_review_unavailable"
    )
    assert receipt.blockers == ("vision_review_unavailable",)


def _assisted_finding(
    candidate: ArtifactCandidate,
    context: Any,
    *,
    screenshot_sha256: str,
) -> ReviewFinding:
    return ReviewFinding(
        finding_id="assisted-layout-finding",
        stage="deterministic_check",
        rubric="readability",
        severity="major",
        message="The first candidate needs one layout revision.",
        candidate_sha256=candidate.candidate_sha256,
        context_binding_sha256=context.binding_sha256,
        evidence_ids=(context.evidence_ids[0],),
        screenshot_sha256=screenshot_sha256,
    )


def _assisted_receipt(*, screenshot_sha256: str | None) -> ArtifactReviewReceipt:
    context = _context(artifact_id="round-12-assisted-finding")

    def reviewer(
        candidate: ArtifactCandidate,
        review_context: Any,
    ) -> tuple[ReviewFinding, ...]:
        if candidate.parent_candidate_sha256 is not None:
            return ()
        target = (
            screenshot_sha256
            if screenshot_sha256 is not None
            else candidate.screenshot.screenshot_sha256
        )
        return (
            _assisted_finding(
                candidate,
                review_context,
                screenshot_sha256=target,
            ),
        )

    return ArtifactReviewLoop(
        ArtifactDriver(),
        deterministic_reviewer=reviewer,
    ).run(
        _report_candidate(context),
        policy=_policy(),
        context=context,
    )


def test_assisted_deterministic_finding_cannot_target_another_screenshot() -> None:
    with pytest.raises(ValueError, match="finding.*screenshot"):
        receipt = _assisted_receipt(screenshot_sha256="f" * 64)
        receipt.assert_publishable()


def test_serialized_receipt_rejects_tampered_decision_finding_screenshot() -> None:
    receipt = _assisted_receipt(screenshot_sha256=None)
    payload = json.loads(receipt.model_dump_json())
    final_candidate = receipt.candidates[-1]
    final_context = next(
        request.context
        for request in receipt.critic_requests
        if request.candidate.candidate_sha256
        == final_candidate.candidate_sha256
    )
    finding = _assisted_finding(
        final_candidate,
        final_context,
        screenshot_sha256="f" * 64,
    )
    payload["findings"].append(finding.model_dump(mode="json"))
    deterministic = next(
        decision
        for decision in payload["decisions"]
        if decision["state"] == "deterministic_check"
        and decision["candidate_sha256"]
        == final_candidate.candidate_sha256
    )
    deterministic["finding_sha256s"].append(finding.finding_sha256)
    previous_sha256: str | None = None
    for decision in payload["decisions"]:
        decision["previous_decision_sha256"] = previous_sha256
        decision["decision_sha256"] = canonical_sha256(
            {
                key: value
                for key, value in decision.items()
                if key != "decision_sha256"
            }
        )
        previous_sha256 = decision["decision_sha256"]
    payload["receipt_sha256"] = canonical_sha256(
        {
            key: value
            for key, value in payload.items()
            if key != "receipt_sha256"
        }
    )

    with pytest.raises(
        ValidationError,
        match="finding.*screenshot",
    ):
        ArtifactReviewReceipt.model_validate_json(json.dumps(payload))


def test_serialized_revision_request_rejects_tampered_finding_screenshot() -> None:
    receipt = _assisted_receipt(screenshot_sha256=None)
    request = json.loads(receipt.revision_requests[0].model_dump_json())
    finding = next(
        item
        for item in request["findings"]
        if item["finding_id"] == "assisted-layout-finding"
    )
    finding["screenshot_sha256"] = "f" * 64
    finding["finding_sha256"] = canonical_sha256(
        {
            key: value
            for key, value in finding.items()
            if key != "finding_sha256"
        }
    )
    request["request_sha256"] = canonical_sha256(
        {
            key: value
            for key, value in request.items()
            if key != "request_sha256"
        }
    )

    with pytest.raises(
        ValidationError,
        match="finding.*screenshot",
    ):
        RevisionRequest.model_validate_json(json.dumps(request))
