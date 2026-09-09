from __future__ import annotations

from getinfo.multimodal.capture import (
    TrustedCaptureService,
    assert_trusted_screenshot_derivation,
)
from getinfo.multimodal.models import (
    ArtifactCandidate,
    GraphManifestBinding,
    ReviewContextBinding,
    ReviewFinding,
    ScreenshotRecord,
)
from getinfo.multimodal.validation import strict_revalidate


def capture_candidate_screenshot(
    *,
    screenshot_id: str,
    candidate: ArtifactCandidate,
    context: ReviewContextBinding,
) -> ScreenshotRecord:
    """Capture exact accepted bytes through the governed backend registry."""

    return TrustedCaptureService.default().capture(
        screenshot_id=screenshot_id,
        candidate=candidate,
        context=context,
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
        candidate = strict_revalidate(candidate, ArtifactCandidate)
    except (TypeError, ValueError):
        add("candidate_hash_mismatch", "Candidate hash does not match its portable payload.")
    try:
        context = strict_revalidate(context, ReviewContextBinding)
    except (TypeError, ValueError):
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
        try:
            manifest = strict_revalidate(manifest, GraphManifestBinding)
        except (TypeError, ValueError):
            add(
                "graph_renderer_authority_invalid",
                "Graph binding is not a trusted renderer output.",
            )
        if manifest.candidate_content_sha256 != candidate.content_sha256:
            add("stale_graph_manifest", "Graph manifest is bound to older candidate bytes.")
        source_spec = manifest.source_spec
        renderer_manifest = manifest.renderer_manifest
        if (
            renderer_manifest.spec_sha256 != source_spec.spec_sha256
            or renderer_manifest.atlas_id != source_spec.atlas_id
            or renderer_manifest.view != source_spec.view
            or renderer_manifest.focus_id != source_spec.focus_id
        ):
            add(
                "graph_manifest_source_spec_mismatch",
                "Renderer manifest is not bound to the trusted source specification.",
            )
        if tuple(renderer_manifest.node_ids) != tuple(
            node.id for node in source_spec.nodes
        ):
            add(
                "graph_manifest_node_mismatch",
                "Rendered graph nodes do not match the trusted source specification.",
            )
        if tuple(renderer_manifest.edge_ids) != tuple(
            edge.id for edge in source_spec.edges
        ):
            add(
                "graph_manifest_edge_mismatch",
                "Rendered graph edges do not match the trusted source specification.",
            )
        source_evidence = {
            evidence_id
            for item in (*source_spec.nodes, *source_spec.edges)
            for evidence_id in item.evidence_ids
        }
        if tuple(renderer_manifest.evidence_ids) != tuple(sorted(source_evidence)):
            add(
                "graph_manifest_evidence_mismatch",
                "Renderer manifest evidence does not match the trusted source specification.",
            )

    screenshot = candidate.screenshot
    if candidate.artifact_type in {"report", "graph"} and screenshot is None:
        add("screenshot_missing", "Visual review requires an exact candidate screenshot.")
    elif screenshot is not None:
        try:
            screenshot = strict_revalidate(screenshot, ScreenshotRecord)
        except (TypeError, ValueError):
            add(
                "screenshot_capture_invalid",
                "Screenshot is not a valid same-output raster capture.",
            )
        try:
            assert_trusted_screenshot_derivation(candidate)
        except (TypeError, ValueError):
            add(
                "screenshot_derivation_invalid",
                "Screenshot pixels do not derive from the exact candidate and viewport.",
            )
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


__all__ = [
    "capture_candidate_screenshot",
    "deterministic_review_findings",
]
