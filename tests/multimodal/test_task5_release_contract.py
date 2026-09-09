from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from getinfo.multimodal import (
    ArtifactCandidate,
    GraphManifestBinding,
    ReviewContextBinding,
    capture_candidate_screenshot,
)
from getinfo.paper_atlas.models import PaperAtlasArtifact
from getinfo.paper_atlas.svg_renderer import (
    AtlasGraphManifest,
    RenderedAtlas,
    render_svg,
)
from getinfo.paper_atlas.visual_spec import (
    PaperAtlasVisualSpec,
    compile_visual_spec,
)


FIXTURE = (
    Path(__file__).parents[1]
    / "fixtures"
    / "paper_atlas"
    / "visual_atlas.json"
)


def _spec() -> PaperAtlasVisualSpec:
    atlas = PaperAtlasArtifact.model_validate_json(
        FIXTURE.read_text(encoding="utf-8")
    )
    return compile_visual_spec(atlas, "lineage", "paper-focus")


def _resign_spec(payload: dict[str, object]) -> PaperAtlasVisualSpec:
    unsigned = {
        key: value
        for key, value in payload.items()
        if key != "spec_sha256"
    }
    unsigned["spec_sha256"] = hashlib.sha256(
        json.dumps(
            unsigned,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return PaperAtlasVisualSpec.model_validate(unsigned)


def test_task5_exact_svg_manifest_candidate_and_capture_are_one_authority_chain() -> None:
    spec = _spec()
    rendered = render_svg(spec)
    binding = GraphManifestBinding.from_trusted_renderer(
        source_spec=spec,
        rendered_atlas=rendered,
    )
    context = ReviewContextBinding(
        review_id="task5-release-review",
        artifact_id="task5-release-graph",
        snapshot_id="task5-release-snapshot",
        snapshot_sha256="a" * 64,
        evidence_ids=rendered.manifest.evidence_ids,
        evidence_sha256="b" * 64,
    )
    candidate = ArtifactCandidate(
        candidate_id="task5-exact-svg",
        artifact_id=context.artifact_id,
        artifact_type="graph",
        media_type="image/svg+xml",
        content=rendered.svg_bytes.decode("utf-8"),
        content_encoding="utf-8",
        content_sha256=rendered.content_sha256,
        context_binding_sha256=context.binding_sha256,
        evidence_ids=rendered.manifest.evidence_ids,
        graph_manifest=binding,
    )
    screenshot = capture_candidate_screenshot(
        screenshot_id="task5-exact-svg-shot",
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

    assert captured.graph_manifest == binding
    assert captured.screenshot is not None
    assert captured.screenshot.candidate_content_sha256 == rendered.content_sha256
    assert captured.screenshot.graph_manifest_sha256 == binding.manifest_sha256


def test_task5_release_rejects_stale_route_anchor_and_manifest() -> None:
    spec = _spec()
    rendered = render_svg(spec)

    moved_payload = spec.model_dump(mode="json")
    moved_payload["edges"][0]["route_points"][0][0] += 1.0
    moved = _resign_spec(moved_payload)
    with pytest.raises(ValidationError, match="trusted renderer|rendered output"):
        GraphManifestBinding.from_trusted_renderer(
            source_spec=moved,
            rendered_atlas=rendered,
        )

    relinked_payload = spec.model_dump(mode="json")
    relinked_payload["nodes"][0]["evidence_links"] = [
        "https://evidence.example/ev-focus"
    ]
    relinked_payload["fallback_rows"][0]["evidence_links"] = [
        "https://evidence.example/ev-focus"
    ]
    relinked = _resign_spec(relinked_payload)
    with pytest.raises(ValidationError, match="trusted renderer|rendered output"):
        GraphManifestBinding.from_trusted_renderer(
            source_spec=relinked,
            rendered_atlas=rendered,
        )

    manifest_payload = rendered.manifest.model_dump(mode="json")
    manifest_payload["edge_ids"] = [
        *manifest_payload["edge_ids"],
        "forged-edge",
    ]
    stale_rendered = RenderedAtlas(
        svg_bytes=rendered.svg_bytes,
        content_sha256=rendered.content_sha256,
        manifest=AtlasGraphManifest.model_validate(manifest_payload),
    )
    with pytest.raises(ValidationError, match="trusted renderer|rendered output"):
        GraphManifestBinding.from_trusted_renderer(
            source_spec=spec,
            rendered_atlas=stale_rendered,
        )


def test_trusted_capture_revalidates_model_copy_forged_graph_candidate() -> None:
    spec = _spec()
    rendered = render_svg(spec)
    binding = GraphManifestBinding.from_trusted_renderer(
        source_spec=spec,
        rendered_atlas=rendered,
    )
    context = ReviewContextBinding(
        review_id="task5-forged-capture-review",
        artifact_id="task5-forged-capture-graph",
        snapshot_id="task5-forged-capture-snapshot",
        snapshot_sha256="c" * 64,
        evidence_ids=rendered.manifest.evidence_ids,
        evidence_sha256="d" * 64,
    )
    candidate = ArtifactCandidate(
        candidate_id="task5-forged-capture",
        artifact_id=context.artifact_id,
        artifact_type="graph",
        media_type="image/svg+xml",
        content=rendered.svg_bytes.decode("utf-8"),
        content_encoding="utf-8",
        content_sha256=rendered.content_sha256,
        context_binding_sha256=context.binding_sha256,
        evidence_ids=rendered.manifest.evidence_ids,
        graph_manifest=binding,
    )
    forged_bytes = rendered.svg_bytes.replace(
        b"Lineage",
        b"Forged!",
        1,
    )
    forged_sha256 = hashlib.sha256(forged_bytes).hexdigest()
    forged_rendered = rendered.model_copy(
        update={
            "svg_bytes": forged_bytes,
            "content_sha256": forged_sha256,
        }
    )
    unhashed_binding = binding.model_copy(
        update={
            "candidate_content_sha256": forged_sha256,
            "rendered_atlas": forged_rendered,
            "manifest_sha256": "",
        }
    )
    forged_binding = unhashed_binding.model_copy(
        update={
            "manifest_sha256": unhashed_binding.expected_record_sha256(),
        }
    )
    unhashed_candidate = candidate.model_copy(
        update={
            "content": forged_bytes.decode("utf-8"),
            "content_sha256": forged_sha256,
            "graph_manifest": forged_binding,
            "candidate_sha256": "",
        }
    )
    forged_candidate = unhashed_candidate.model_copy(
        update={
            "candidate_sha256": unhashed_candidate.expected_record_sha256(),
        }
    )

    with pytest.raises(ValueError, match="strict|trusted renderer|graph"):
        capture_candidate_screenshot(
            screenshot_id="task5-forged-capture-shot",
            candidate=forged_candidate,
            context=context,
        )
