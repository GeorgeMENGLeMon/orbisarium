from __future__ import annotations

from getinfo.multimodal.models import (
    ArtifactCandidate,
    ReviewContextBinding,
    ReviewFinding,
)


def deterministic_review_findings(
    candidate: ArtifactCandidate,
    context: ReviewContextBinding,
) -> tuple[ReviewFinding, ...]:
    """Return fail-closed binding and graph-parity findings without model calls."""

    findings: list[ReviewFinding] = []

    def add(code: str, message: str) -> None:
        findings.append(
            ReviewFinding(
                finding_id=code,
                stage="deterministic_check",
                rubric=code,
                severity="critical",
                message=message,
                candidate_sha256=candidate.candidate_sha256,
                context_binding_sha256=context.binding_sha256,
                evidence_ids=(),
                screenshot_sha256=(
                    candidate.screenshot.screenshot_sha256
                    if candidate.screenshot is not None
                    else None
                ),
            )
        )

    try:
        candidate.verify_integrity()
    except ValueError:
        add("candidate_hash_mismatch", "Candidate hash does not match its portable payload.")
    try:
        context.verify_integrity()
    except ValueError:
        add("review_context_hash_mismatch", "Review context hash is stale.")

    if candidate.artifact_id != context.artifact_id:
        add("candidate_artifact_binding_mismatch", "Candidate belongs to another artifact.")
    if candidate.context_binding_sha256 != context.binding_sha256:
        add("candidate_context_binding_mismatch", "Candidate uses a stale review context.")

    allowed_evidence = set(context.evidence_ids)
    candidate_evidence = set(candidate.evidence_ids)
    if not candidate_evidence.issubset(allowed_evidence):
        add("candidate_evidence_outside_context", "Candidate cites evidence outside the context.")
    generated_evidence = candidate_evidence.intersection(context.generated_asset_ids)
    if generated_evidence:
        add(
            "generated_media_used_as_evidence",
            f"Generated media cannot establish facts: {sorted(generated_evidence)}.",
        )

    manifest = candidate.graph_manifest
    if candidate.artifact_type == "graph" and manifest is not None:
        if manifest.candidate_content_sha256 != candidate.content_sha256:
            add("stale_graph_manifest", "Graph manifest is bound to older candidate bytes.")
        if set(manifest.expected_node_ids) != set(manifest.actual_node_ids):
            add(
                "graph_manifest_node_mismatch",
                "Rendered graph nodes do not match the expected manifest.",
            )
        if set(manifest.expected_edge_ids) != set(manifest.actual_edge_ids):
            add(
                "graph_manifest_edge_mismatch",
                "Rendered graph edges do not match the expected manifest.",
            )

    screenshot = candidate.screenshot
    if candidate.artifact_type in {"report", "graph"} and screenshot is None:
        add("screenshot_missing", "Visual review requires an exact candidate screenshot.")
    elif screenshot is not None:
        if screenshot.candidate_content_sha256 != candidate.content_sha256:
            add("stale_screenshot", "Screenshot is bound to older candidate bytes.")
        if screenshot.snapshot_sha256 != context.snapshot_sha256:
            add("stale_screenshot_snapshot", "Screenshot uses another evidence snapshot.")
        if screenshot.evidence_sha256 != context.evidence_sha256:
            add("stale_screenshot_evidence", "Screenshot uses another evidence set.")
        expected_manifest_sha256 = (
            manifest.manifest_sha256 if manifest is not None else None
        )
        if screenshot.graph_manifest_sha256 != expected_manifest_sha256:
            add(
                "stale_screenshot_manifest",
                "Screenshot is not bound to the candidate graph manifest.",
            )

    return tuple(findings)


__all__ = ["deterministic_review_findings"]
