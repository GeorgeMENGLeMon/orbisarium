from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from getinfo.multimodal import (
    ArtifactCandidate,
    ArtifactReviewLoop,
    ArtifactReviewReceipt,
    CriticRequest,
    CriticReview,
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
    ScreenshotRecord,
    load_review_policy,
)


SHA_A = "a" * 64
SHA_B = "b" * 64


def _sha256(value: str | bytes) -> str:
    payload = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(payload).hexdigest()


def _context() -> ReviewContextBinding:
    return ReviewContextBinding(
        review_id="review-1",
        artifact_id="artifact-1",
        snapshot_id="snapshot-1",
        snapshot_sha256=SHA_A,
        evidence_ids=("evidence-1", "evidence-2"),
        evidence_sha256=SHA_B,
        generated_asset_ids=("generated-old",),
    )


def _candidate(
    context: ReviewContextBinding,
    *,
    content: str = "initial report",
    candidate_id: str = "candidate-0",
    artifact_type: str = "report",
    parent_candidate_sha256: str | None = None,
    addressed_finding_ids: tuple[str, ...] = (),
    manifest_parity: bool = True,
    stale_manifest_from: ArtifactCandidate | None = None,
    stale_screenshot_from: ArtifactCandidate | None = None,
) -> ArtifactCandidate:
    content_sha256 = _sha256(content)
    manifest = None
    if artifact_type == "graph":
        if stale_manifest_from is not None:
            manifest = stale_manifest_from.graph_manifest
        else:
            expected_nodes = ("paper-a", "paper-b")
            actual_nodes = expected_nodes if manifest_parity else ("paper-a",)
            manifest = GraphManifestBinding(
                candidate_content_sha256=content_sha256,
                source_spec_sha256="c" * 64,
                expected_node_ids=expected_nodes,
                actual_node_ids=actual_nodes,
                expected_edge_ids=("edge-a-b",),
                actual_edge_ids=("edge-a-b",),
            )
    if stale_screenshot_from is not None:
        screenshot = stale_screenshot_from.screenshot
    else:
        screenshot = ScreenshotRecord.from_bytes(
            screenshot_id=f"shot-{candidate_id}",
            content=f"pixels:{content}".encode(),
            candidate_content_sha256=content_sha256,
            graph_manifest_sha256=(
                manifest.manifest_sha256 if manifest is not None else None
            ),
            snapshot_sha256=context.snapshot_sha256,
            evidence_sha256=context.evidence_sha256,
            capture_tool="deterministic-test-renderer",
        )
    return ArtifactCandidate(
        candidate_id=candidate_id,
        artifact_id=context.artifact_id,
        artifact_type=artifact_type,
        media_type="image/svg+xml" if artifact_type == "graph" else "text/markdown",
        content=content,
        content_sha256=content_sha256,
        context_binding_sha256=context.binding_sha256,
        evidence_ids=context.evidence_ids,
        parent_candidate_sha256=parent_candidate_sha256,
        addressed_finding_ids=addressed_finding_ids,
        graph_manifest=manifest,
        screenshot=screenshot,
    )


ReviewFactory = Callable[[CriticRequest], tuple[ReviewFinding, ...]]


class ScriptedDriver:
    def __init__(
        self,
        *,
        review_factory: ReviewFactory | None = None,
        identical_revisions: bool = False,
        preserve_manifest_mismatch: bool = False,
        stale_revision_binding: str | None = None,
        estimated_cost_usd: float = 0.0,
        capabilities: MediaCapabilities | None = None,
    ) -> None:
        self.review_factory = review_factory or (lambda _request: ())
        self.identical_revisions = identical_revisions
        self.preserve_manifest_mismatch = preserve_manifest_mismatch
        self.stale_revision_binding = stale_revision_binding
        self.estimated_cost_usd = estimated_cost_usd
        self._capabilities = capabilities or MediaCapabilities(
            semantic_review=True,
            vision_review=True,
            image_generation=False,
        )
        self.review_requests: list[CriticRequest] = []
        self.generate_requests: list[RevisionRequest | MediaGenerationRequest] = []
        self.revision_attempts = 0

    def capabilities(self) -> MediaCapabilities:
        return self._capabilities

    def estimate(
        self,
        request: CriticRequest | RevisionRequest | MediaGenerationRequest,
    ) -> ModelCallEstimate:
        return ModelCallEstimate(estimated_cost_usd=self.estimated_cost_usd)

    def review(self, request: CriticRequest) -> CriticReview:
        self.review_requests.append(request)
        findings = self.review_factory(request)
        return CriticReview(
            stage=request.stage,
            status="needs_revision" if findings else "pass",
            candidate_sha256=request.candidate.candidate_sha256,
            context_binding_sha256=request.context.binding_sha256,
            screenshot_sha256=(
                request.candidate.screenshot.screenshot_sha256
                if request.candidate.screenshot is not None
                else None
            ),
            findings=findings,
            model_route=ModelRoute(
                provider="fixture",
                model="fixture-reviewer",
                capability=request.stage,
                request_sha256=request.request_sha256,
                config_revision="fixture-v1",
            ),
            cost_usd=self.estimated_cost_usd,
        )

    def generate(
        self,
        request: RevisionRequest | MediaGenerationRequest,
    ) -> RevisionResult | MediaGenerationResult:
        self.generate_requests.append(request)
        if isinstance(request, MediaGenerationRequest):
            raise AssertionError("review-loop test did not expect media generation")
        self.revision_attempts += 1
        current = request.candidate
        content = (
            current.content
            if self.identical_revisions
            else f"{current.content}\nrevision {self.revision_attempts}"
        )
        manifest_parity = not self.preserve_manifest_mismatch
        revised = _candidate(
            request.context,
            content=content,
            candidate_id=f"candidate-{self.revision_attempts}",
            artifact_type=current.artifact_type,
            parent_candidate_sha256=current.candidate_sha256,
            addressed_finding_ids=tuple(item.finding_id for item in request.findings),
            manifest_parity=manifest_parity,
            stale_manifest_from=(
                current if self.stale_revision_binding == "manifest" else None
            ),
            stale_screenshot_from=(
                current if self.stale_revision_binding == "screenshot" else None
            ),
        )
        return RevisionResult(
            status="completed",
            candidate=revised,
            model_route=ModelRoute(
                provider="fixture",
                model="fixture-optimizer",
                capability="artifact_revision",
                request_sha256=request.request_sha256,
                config_revision="fixture-v1",
            ),
            cost_usd=self.estimated_cost_usd,
        )


def _policy(**updates: object) -> ReviewPolicy:
    payload: dict[str, object] = {
        "min_revision_rounds": 2,
        "max_rounds": 3,
        "max_model_calls": 12,
        "max_cost_usd": 10.0,
        "max_wall_time_seconds": 30.0,
    }
    payload.update(updates)
    return ReviewPolicy(**payload)


def _finding(
    request: CriticRequest,
    *,
    finding_id: str,
    severity: str = "major",
    evidence_ids: tuple[str, ...] = ("evidence-1",),
) -> ReviewFinding:
    return ReviewFinding(
        finding_id=finding_id,
        stage=request.stage,
        rubric="label_correctness" if request.stage == "visual_critic" else "evidence_fidelity",
        severity=severity,
        message=f"Address {finding_id}",
        candidate_sha256=request.candidate.candidate_sha256,
        context_binding_sha256=request.context.binding_sha256,
        evidence_ids=evidence_ids,
        screenshot_sha256=(
            request.candidate.screenshot.screenshot_sha256
            if request.stage == "visual_critic"
            and request.candidate.screenshot is not None
            else None
        ),
    )


def test_first_draft_that_appears_perfect_still_requires_two_changed_revisions(
    tmp_path: Path,
) -> None:
    policy = load_review_policy(
        Path(__file__).parents[2] / "config" / "artifact-review-policy.yaml"
    ).model_copy(update={"max_rounds": 3, "max_model_calls": 12})
    context = _context()
    driver = ScriptedDriver()

    receipt = ArtifactReviewLoop(driver).run(
        _candidate(context),
        policy=policy,
        context=context,
    )

    assert receipt.status == "completed_validated"
    assert receipt.publishable is True
    assert receipt.revision_rounds == 2
    assert len({item.content_sha256 for item in receipt.candidates}) == 3
    assert receipt.decisions[0].state == "draft"
    assert all(
        decision.state != "completed_validated"
        for decision in receipt.decisions
        if decision.candidate_sha256 == receipt.candidates[0].candidate_sha256
    )
    semantic = next(
        request for request in driver.review_requests if request.stage == "semantic_critic"
    )
    visual = next(
        request for request in driver.review_requests if request.stage == "visual_critic"
    )
    assert semantic.context.binding_sha256 == visual.context.binding_sha256
    assert semantic.candidate.candidate_sha256 == visual.candidate.candidate_sha256
    assert set(semantic.rubric) == {
        "evidence_fidelity",
        "mechanism_depth",
        "context_completeness",
        "novelty",
        "experiment_specificity",
        "falsifiability",
        "readability",
        "unsupported_compression",
    }


def test_two_changed_revisions_explicitly_address_prior_findings() -> None:
    context = _context()

    def findings(request: CriticRequest) -> tuple[ReviewFinding, ...]:
        if request.stage == "semantic_critic" and "revision 2" not in request.candidate.content:
            return (
                _finding(
                    request,
                    finding_id=f"mechanism-{request.candidate.content_sha256[:8]}",
                ),
            )
        return ()

    receipt = ArtifactReviewLoop(ScriptedDriver(review_factory=findings)).run(
        _candidate(context),
        policy=_policy(),
        context=context,
    )

    assert receipt.status == "completed_validated"
    assert receipt.revision_rounds == 2
    for candidate in receipt.candidates[1:]:
        assert candidate.content_sha256 != receipt.candidates[0].content_sha256
        assert candidate.addressed_finding_ids
        assert candidate.parent_candidate_sha256


def test_byte_identical_candidate_never_counts_as_revision() -> None:
    context = _context()
    receipt = ArtifactReviewLoop(ScriptedDriver(identical_revisions=True)).run(
        _candidate(context),
        policy=_policy(),
        context=context,
    )

    assert receipt.status == "failed_quality_gate"
    assert receipt.revision_rounds == 0
    assert "revision_byte_identical" in receipt.blockers
    assert len(receipt.candidates) == 3


def test_unresolved_critical_visual_blocker_fails_at_maximum_round() -> None:
    context = _context()

    def findings(request: CriticRequest) -> tuple[ReviewFinding, ...]:
        if request.stage == "visual_critic":
            return (
                _finding(
                    request,
                    finding_id="critical_label_clipping",
                    severity="critical",
                ),
            )
        return ()

    receipt = ArtifactReviewLoop(ScriptedDriver(review_factory=findings)).run(
        _candidate(context, artifact_type="graph"),
        policy=_policy(),
        context=context,
    )

    assert receipt.status == "failed_quality_gate"
    assert "critical_label_clipping" in receipt.blockers
    assert receipt.review_rounds == 3


def test_semantic_pass_cannot_override_deterministic_manifest_mismatch() -> None:
    context = _context()
    driver = ScriptedDriver(preserve_manifest_mismatch=True)
    receipt = ArtifactReviewLoop(driver).run(
        _candidate(context, artifact_type="graph", manifest_parity=False),
        policy=_policy(),
        context=context,
    )

    assert any(
        review.status == "pass"
        for review in receipt.critic_reviews
        if review.stage == "semantic_critic"
    )
    assert receipt.status == "failed_quality_gate"
    assert "graph_manifest_node_mismatch" in receipt.blockers


def test_critic_evidence_outside_exact_review_context_is_rejected() -> None:
    context = _context()

    def findings(request: CriticRequest) -> tuple[ReviewFinding, ...]:
        if request.stage == "semantic_critic":
            return (
                _finding(
                    request,
                    finding_id="invented-source",
                    evidence_ids=("outside-evidence",),
                ),
            )
        return ()

    receipt = ArtifactReviewLoop(ScriptedDriver(review_factory=findings)).run(
        _candidate(context),
        policy=_policy(),
        context=context,
    )

    assert receipt.status == "failed_quality_gate"
    assert "critic_evidence_outside_context" in receipt.blockers


@pytest.mark.parametrize(
    ("stale_binding", "expected_blocker"),
    [
        ("manifest", "stale_graph_manifest"),
        ("screenshot", "stale_screenshot"),
    ],
)
def test_changed_revision_with_stale_visual_binding_is_rejected(
    stale_binding: str,
    expected_blocker: str,
) -> None:
    context = _context()
    receipt = ArtifactReviewLoop(
        ScriptedDriver(stale_revision_binding=stale_binding)
    ).run(
        _candidate(context, artifact_type="graph"),
        policy=_policy(),
        context=context,
    )

    assert receipt.status == "failed_quality_gate"
    assert receipt.revision_rounds == 0
    assert expected_blocker in receipt.blockers


def test_review_history_hashes_every_candidate_finding_route_and_decision() -> None:
    context = _context()
    receipt = ArtifactReviewLoop(ScriptedDriver()).run(
        _candidate(context),
        policy=_policy(),
        context=context,
    )

    assert receipt.status == "completed_validated"
    assert len(receipt.receipt_sha256) == 64
    assert all(len(item.candidate_sha256) == 64 for item in receipt.candidates)
    assert all(len(item.decision_sha256) == 64 for item in receipt.decisions)
    assert all(len(item.finding_sha256) == 64 for item in receipt.findings)
    assert all(len(item.model_route.route_sha256) == 64 for item in receipt.critic_reviews)
    assert all(
        item.previous_decision_sha256
        == receipt.decisions[index - 1].decision_sha256
        for index, item in enumerate(receipt.decisions[1:], start=1)
    )


def test_policy_and_receipt_are_immutable_portable_json_records() -> None:
    context = _context()
    policy = _policy()
    receipt = ArtifactReviewLoop(ScriptedDriver()).run(
        _candidate(context),
        policy=policy,
        context=context,
    )

    restored_policy = ReviewPolicy.model_validate_json(policy.model_dump_json())
    restored_receipt = ArtifactReviewReceipt.model_validate_json(
        receipt.model_dump_json()
    )

    assert restored_policy.policy_sha256 == policy.policy_sha256
    assert restored_receipt.receipt_sha256 == receipt.receipt_sha256
    assert restored_receipt.decisions == receipt.decisions
    with pytest.raises(ValidationError):
        restored_receipt.status = "failed_quality_gate"


@pytest.mark.parametrize(
    ("policy_updates", "clock", "expected_blocker"),
    [
        ({"max_model_calls": 0}, None, "model_call_budget_exhausted"),
        ({"max_cost_usd": 0.1}, None, "model_cost_budget_exhausted"),
        ({"max_wall_time_seconds": 1.0}, iter((0.0, 2.0)).__next__, "wall_time_budget_exhausted"),
    ],
)
def test_hard_budgets_block_truthfully_and_never_become_success(
    policy_updates: dict[str, object],
    clock: Callable[[], float] | None,
    expected_blocker: str,
) -> None:
    context = _context()
    driver = ScriptedDriver(estimated_cost_usd=0.2)
    receipt = ArtifactReviewLoop(driver, clock=clock).run(
        _candidate(context),
        policy=_policy(**policy_updates),
        context=context,
    )

    assert receipt.status == "blocked_capability"
    assert receipt.publishable is False
    assert expected_blocker in receipt.blockers
    if expected_blocker in {"model_call_budget_exhausted", "model_cost_budget_exhausted"}:
        assert driver.review_requests == []
