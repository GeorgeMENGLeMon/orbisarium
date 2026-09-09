from __future__ import annotations

import hashlib
import io
import json
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageStat

from getinfo.multimodal import ChromiumCaptureBackend, GraphManifestBinding
from getinfo.paper_atlas.models import PaperAtlasArtifact
from getinfo.paper_atlas.svg_renderer import render_svg
from getinfo.paper_atlas.visual_release import (
    VisualReleaseBaseline,
    inspect_visual_release,
)
from getinfo.paper_atlas.visual_spec import compile_visual_spec


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _payload() -> dict[str, object]:
    return json.loads(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )


def _atlas(payload: dict[str, object] | None = None) -> PaperAtlasArtifact:
    return PaperAtlasArtifact.model_validate(payload or _payload())


def _dense_atlas() -> PaperAtlasArtifact:
    payload = _payload()
    for index in range(7):
        node_id = f"paper-dense-{index}"
        evidence_id = f"ev-dense-{index}"
        payload["nodes"].append(
            {
                "id": node_id,
                "label": f"Dense neighboring paper {index}",
                "node_type": "paper",
                "claim_type": "fact",
                "confidence": 0.8,
                "evidence_ids": [evidence_id],
                "discovery_method": "paper_record",
                "properties": {},
            }
        )
        relation_inputs = {"index": index}
        payload["edges"].append(
            {
                "id": f"dense-edge-{index}",
                "source_id": "paper-focus",
                "target_id": node_id,
                "relation": "semantic_neighbor",
                "claim_type": "computed_relation",
                "confidence": 0.7,
                "evidence_ids": ["ev-focus", evidence_id],
                "discovery_method": "semantic_similarity_port",
                "relation_receipt_id": f"receipt-dense-{index}",
                "relation_receipt_issuer_id": "fixture-issuer",
                "relation_receipt_sha256": "a" * 64,
                "relation_receipt_signature_sha256": "b" * 64,
                "relation_score": 0.7,
                "relation_algorithm_version": "fixture-v1",
                "relation_inputs": relation_inputs,
                "relation_inputs_sha256": hashlib.sha256(
                    json.dumps(
                        relation_inputs,
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ).hexdigest(),
            }
        )
    return _atlas(payload)


def _parallel_atlas() -> PaperAtlasArtifact:
    payload = _payload()
    payload["edges"].append(
        {
            "id": "parallel-extends",
            "source_id": "paper-focus",
            "target_id": "paper-parent",
            "relation": "extends",
            "claim_type": "fact",
            "confidence": 0.91,
            "evidence_ids": ["ev-citation"],
            "discovery_method": "citation_record",
        }
    )
    return _atlas(payload)


def _label_atlas(label: str) -> PaperAtlasArtifact:
    payload = _payload()
    payload["nodes"][0]["label"] = label
    return _atlas(payload)


def _pixel_metrics(png_bytes: bytes) -> tuple[float, float]:
    with Image.open(io.BytesIO(png_bytes)) as image:
        rgb = image.convert("RGB")
        variance = sum(ImageStat.Stat(rgb).var) / 3
        pixels = rgb.tobytes()
        nonwhite = sum(
            1
            for offset in range(0, len(pixels), 3)
            if min(pixels[offset : offset + 3]) < 245
        )
        return variance, nonwhite / (rgb.width * rgb.height)


def _assert_rendered_projection(
    *,
    backend: ChromiumCaptureBackend,
    atlas: PaperAtlasArtifact,
    view: str,
    focus_id: str,
    expected: dict[str, int] | None = None,
    min_pixel_variance: float = 1.0,
    min_nonwhite_ratio: float = 0.001,
) -> tuple[str, str]:
    spec = compile_visual_spec(atlas, view, focus_id)
    rendered = render_svg(spec)
    binding = GraphManifestBinding.from_trusted_renderer(
        source_spec=spec,
        rendered_atlas=rendered,
    )
    root = ET.fromstring(rendered.svg_bytes)
    namespace = "{http://www.w3.org/2000/svg}"
    node_count = len(root.findall(f".//{namespace}g[@data-node-id]"))
    edge_count = len(root.findall(f".//{namespace}g[@data-edge-id]"))
    evidence_count = len(rendered.manifest.evidence_ids)
    if expected is not None:
        assert (node_count, edge_count, evidence_count) == (
            expected["nodes"],
            expected["edges"],
            expected["evidence"],
        )
    assert binding.candidate_content_sha256 == rendered.content_sha256

    png = backend.capture_exact(
        content=rendered.svg_bytes,
        media_type="image/svg+xml",
        width=spec.width,
        height=spec.height,
        use_cache=False,
    )
    variance, nonwhite_ratio = _pixel_metrics(png)
    assert variance > min_pixel_variance
    assert nonwhite_ratio > min_nonwhite_ratio
    return rendered.content_sha256, hashlib.sha256(png).hexdigest()


def test_reproducible_pixel_review_covers_all_views_and_adversarial_layouts() -> None:
    recipe = json.loads(
        (FIXTURES / "task5_pixel_recipe.json").read_text(encoding="utf-8")
    )
    backend = ChromiumCaptureBackend()
    atlas = _atlas()
    observed: dict[str, tuple[str, str]] = {}

    for view, expected in recipe["views"].items():
        observed[view] = _assert_rendered_projection(
            backend=backend,
            atlas=atlas,
            view=view,
            focus_id="paper-focus",
            expected=expected,
            min_pixel_variance=recipe["min_pixel_variance"],
            min_nonwhite_ratio=recipe["min_nonwhite_ratio"],
        )

    adversarial = {
        "dense": (_dense_atlas(), "landscape", "paper-focus"),
        "parallel": (_parallel_atlas(), "landscape", "paper-focus"),
        "cjk": (
            _label_atlas("面向科研智能体的验证器引导搜索与长程推理"),
            "landscape",
            "paper-focus",
        ),
        "long_token": (
            _label_atlas(
                "unbroken_token_with_no_spaces_that_must_stay_inside_the_node_bounds"
            ),
            "landscape",
            "paper-focus",
        ),
        "focus_only": (atlas, "opportunity", "paper-parent"),
    }
    assert set(adversarial) == set(recipe["adversarial_fixtures"])
    for fixture_id, (fixture_atlas, view, focus_id) in adversarial.items():
        observed[fixture_id] = _assert_rendered_projection(
            backend=backend,
            atlas=fixture_atlas,
            view=view,
            focus_id=focus_id,
            min_pixel_variance=recipe["min_pixel_variance"],
            min_nonwhite_ratio=recipe["min_nonwhite_ratio"],
        )

    assert all(
        len(svg_hash) == 64 and len(png_hash) == 64
        for svg_hash, png_hash in observed.values()
    )


def test_visual_release_receipt_uses_two_process_pixel_and_live_bbox_review() -> None:
    spec = compile_visual_spec(
        _label_atlas("WWWWWW wide text must remain inside its measured node"),
        "landscape",
        "paper-focus",
    )
    rendered = render_svg(spec)

    first = inspect_visual_release(spec=spec, rendered=rendered)
    baseline = VisualReleaseBaseline.from_receipt(first)
    second = inspect_visual_release(
        spec=spec,
        rendered=rendered,
        baseline=baseline,
    )

    assert first.changed_pixel_ratio == 0.0
    assert first.capture_a_sha256 == first.capture_b_sha256
    assert first.browser_version
    assert first.font_contract == 'Arial, "Liberation Sans", sans-serif'
    assert len(first.text_boxes) == len(spec.nodes) + len(spec.edges)
    assert second.baseline_sha256 == baseline.baseline_sha256
    assert second.text_boxes_sha256 == baseline.text_boxes_sha256
