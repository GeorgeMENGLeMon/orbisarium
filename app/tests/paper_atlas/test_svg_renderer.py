from __future__ import annotations

import json
from pathlib import Path
from xml.etree import ElementTree

from getinfo.paper_atlas.models import PaperAtlasArtifact
from getinfo.paper_atlas.svg_renderer import render_svg
from getinfo.paper_atlas.visual_spec import compile_visual_spec


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _atlas() -> PaperAtlasArtifact:
    return PaperAtlasArtifact.model_validate_json(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )


def test_svg_manifest_matches_rendered_graph() -> None:
    atlas = _atlas()
    spec = compile_visual_spec(atlas, "landscape", atlas.focal_paper_id)

    rendered = render_svg(spec)

    assert set(rendered.manifest.node_ids) == set(spec.node_ids)
    assert set(rendered.manifest.edge_ids) == {edge.id for edge in spec.edges}
    assert rendered.svg_bytes.startswith(b"<svg")
    assert ElementTree.fromstring(rendered.svg_bytes).tag.endswith("svg")


def test_long_labels_wrap_as_searchable_svg_text() -> None:
    atlas = _atlas()
    spec = compile_visual_spec(atlas, "landscape", atlas.focal_paper_id)

    rendered = render_svg(spec)
    svg = rendered.svg_bytes.decode("utf-8")

    assert "<text" in svg
    assert "<tspan" in svg
    assert "Verifier-Guided Search" in svg
    assert "<image" not in svg
    assert 'href="#evidence-ev-focus"' in svg
    assert "data-evidence-links=" in svg


def test_svg_is_identical_for_permuted_atlas_input() -> None:
    atlas = _atlas()
    raw = json.loads(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )
    reversed_atlas = PaperAtlasArtifact.model_validate(
        {
            **raw,
            "nodes": list(reversed(raw["nodes"])),
            "edges": list(reversed(raw["edges"])),
        }
    )

    left = render_svg(
        compile_visual_spec(atlas, "landscape", atlas.focal_paper_id)
    )
    right = render_svg(
        compile_visual_spec(reversed_atlas, "landscape", atlas.focal_paper_id)
    )

    assert left.svg_bytes == right.svg_bytes
    assert left.content_sha256 == right.content_sha256


def test_svg_escapes_untrusted_factual_labels() -> None:
    raw = json.loads(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )
    raw["nodes"][0]["label"] = 'Paper <script>alert("x")</script> & evidence'
    atlas = PaperAtlasArtifact.model_validate(raw)

    rendered = render_svg(
        compile_visual_spec(atlas, "landscape", atlas.focal_paper_id)
    )
    svg = rendered.svg_bytes.decode("utf-8")

    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg
    assert ElementTree.fromstring(rendered.svg_bytes).tag.endswith("svg")
