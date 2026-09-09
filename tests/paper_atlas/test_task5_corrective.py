from __future__ import annotations

import os
import subprocess
import sys
import hashlib
import json
from pathlib import Path
from typing import get_args

import pytest

from getinfo.paper_atlas.models import (
    PAPER_RELATION_ENDPOINT_TYPES,
    PaperAtlasArtifact,
    PaperRelation,
)
from getinfo.paper_atlas.svg_renderer import render_svg
from getinfo.paper_atlas.visual_spec import (
    RELATION_VIEW_OWNERS,
    PaperAtlasVisualSpec,
    compile_visual_spec,
    evidence_anchor,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _atlas() -> PaperAtlasArtifact:
    return PaperAtlasArtifact.model_validate_json(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )


def test_visual_spec_json_round_trips_in_fresh_process() -> None:
    spec = compile_visual_spec(_atlas(), "landscape", "paper-focus")
    code = (
        "from getinfo.paper_atlas.visual_spec import PaperAtlasVisualSpec; "
        f"PaperAtlasVisualSpec.model_validate_json({spec.model_dump_json()!r})"
    )

    result = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[2] / "src")},
    )

    assert result.returncode == 0, result.stderr


def test_all_view_spec_and_svg_hashes_ignore_python_hash_seed() -> None:
    fixture = FIXTURES / "visual_atlas.json"
    code = f"""
import json
from pathlib import Path
from getinfo.paper_atlas.models import PaperAtlasArtifact
from getinfo.paper_atlas.svg_renderer import render_svg
from getinfo.paper_atlas.visual_spec import compile_visual_spec

atlas = PaperAtlasArtifact.model_validate_json(Path({str(fixture)!r}).read_text())
views = (
    "lineage", "landscape", "timeline", "method_anatomy",
    "comparison", "people_labs", "experiment_path", "opportunity",
)
print(json.dumps([
    (view, spec.spec_sha256, render_svg(spec).content_sha256)
    for view in views
    for spec in (compile_visual_spec(atlas, view, "paper-focus"),)
], separators=(",", ":")))
"""
    outputs: list[str] = []
    for seed in ("1", "987654"):
        result = subprocess.run(
            [sys.executable, "-c", code],
            check=False,
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "PYTHONPATH": str(Path(__file__).parents[2] / "src"),
                "PYTHONHASHSEED": seed,
            },
        )
        assert result.returncode == 0, result.stderr
        outputs.append(result.stdout.strip())

    assert outputs[0] == outputs[1]


def _resign(payload: dict[str, object]) -> dict[str, object]:
    signed_payload = {key: value for key, value in payload.items() if key != "spec_sha256"}
    return {
        **signed_payload,
        "spec_sha256": hashlib.sha256(
            json.dumps(
                signed_payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest(),
    }


def test_loaded_spec_rejects_claim_style_and_evidence_mismatch() -> None:
    spec = compile_visual_spec(_atlas(), "landscape", "paper-focus")
    payload = spec.model_dump(mode="json")
    edge = next(item for item in payload["edges"] if item["id"] == "explicit-citation")
    edge["stroke_style"] = "dotted"
    edge["evidence_links"] = ["#evidence-forged"]

    with pytest.raises(ValueError, match="stroke style|evidence links"):
        PaperAtlasVisualSpec.model_validate(_resign(payload))


def test_focus_only_fallback_is_semantically_complete() -> None:
    spec = compile_visual_spec(_atlas(), "opportunity", "paper-parent")

    assert len(spec.nodes) == 1
    assert [(row.kind, row.id) for row in spec.fallback_rows] == [
        ("node", "paper-parent")
    ]
    row = spec.fallback_rows[0]
    node = spec.nodes[0]
    assert row.label == node.full_label
    assert row.short_label == node.short_label
    assert row.claim_type == node.claim_type
    assert row.confidence == node.confidence
    assert row.evidence_ids == node.evidence_ids
    assert row.evidence_links == node.evidence_links


def test_every_svg_evidence_href_resolves_to_embedded_index_target() -> None:
    rendered = render_svg(compile_visual_spec(_atlas(), "landscape", "paper-focus"))
    svg = rendered.svg_bytes.decode("utf-8")

    for evidence_id in rendered.manifest.evidence_ids:
        anchor = f'#evidence-{evidence_id}'
        assert f'href="{anchor}"' in svg
        assert f'id="{anchor[1:]}"' in svg


def test_every_relation_has_explicit_specialized_projection_ownership() -> None:
    assert set(RELATION_VIEW_OWNERS) == set(get_args(PaperRelation))
    assert all(
        set(views).difference({"landscape"})
        for views in RELATION_VIEW_OWNERS.values()
    )


def test_visual_fixture_respects_canonical_relation_endpoint_types() -> None:
    atlas = _atlas()
    node_types = {node.id: node.node_type for node in atlas.nodes}

    for edge in atlas.edges:
        allowed_sources, allowed_targets = PAPER_RELATION_ENDPOINT_TYPES[edge.relation]
        assert node_types[edge.source_id] in allowed_sources
        assert node_types[edge.target_id] in allowed_targets


def test_reserved_evidence_id_characters_have_resolvable_svg_targets() -> None:
    payload = json.loads(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )
    reserved_id = "fixture/evidence with spaces?#fragment"
    payload["nodes"][0]["evidence_ids"] = [reserved_id]
    rendered = render_svg(
        compile_visual_spec(
            PaperAtlasArtifact.model_validate(payload),
            "landscape",
            "paper-focus",
        )
    )
    svg = rendered.svg_bytes.decode("utf-8")
    anchor = evidence_anchor(reserved_id)

    assert f'href="{anchor}"' in svg
    assert f'id="{anchor[1:]}"' in svg


def test_renderer_revalidates_constructed_spec_instead_of_trusting_instance() -> None:
    spec = compile_visual_spec(_atlas(), "landscape", "paper-focus")
    forged_focus = spec.nodes[0].model_copy(update={"x": -500.0})
    forged = spec.model_copy(
        update={"nodes": (forged_focus, *spec.nodes[1:])}
    )

    with pytest.raises(ValueError, match="outside the canvas|hash"):
        render_svg(forged)


def test_portable_spec_rejects_disconnected_route_even_when_resigned() -> None:
    spec = compile_visual_spec(_atlas(), "landscape", "paper-focus")
    payload = spec.model_dump(mode="json")
    edge = payload["edges"][0]
    source = next(node for node in payload["nodes"] if node["id"] == edge["source_id"])
    edge["route_points"][0] = [source["x"], source["y"]]

    with pytest.raises(ValueError, match="route.*source|boundary|endpoint"):
        PaperAtlasVisualSpec.model_validate(_resign(payload))


def test_portable_spec_rejects_forged_label_layout_even_when_resigned() -> None:
    spec = compile_visual_spec(_atlas(), "landscape", "paper-focus")
    payload = spec.model_dump(mode="json")
    node = payload["nodes"][0]
    node["label_lines"] = ["A plausible but unrelated replacement label"]
    node["label_width"] = 20.0
    node["label_height"] = 17.0

    with pytest.raises(ValueError, match="label layout|label lines|measured"):
        PaperAtlasVisualSpec.model_validate(_resign(payload))


def test_portable_spec_rejects_forged_fallback_explanation() -> None:
    spec = compile_visual_spec(_atlas(), "landscape", "paper-focus")
    payload = spec.model_dump(mode="json")
    node_row = next(row for row in payload["fallback_rows"] if row["kind"] == "node")
    node_row["explanation"] = "This fallback says something the graph does not."

    with pytest.raises(ValueError, match="fallback node.*explanation|fallback node row"):
        PaperAtlasVisualSpec.model_validate(_resign(payload))


def test_portable_spec_rejects_duplicate_edge_ids_even_when_rows_match() -> None:
    spec = compile_visual_spec(_atlas(), "landscape", "paper-focus")
    payload = spec.model_dump(mode="json")
    payload["edges"].append(dict(payload["edges"][0]))
    first_edge_row = next(
        row for row in payload["fallback_rows"] if row["kind"] == "edge"
    )
    payload["fallback_rows"].append(dict(first_edge_row))

    with pytest.raises(ValueError, match="duplicate.*edge"):
        PaperAtlasVisualSpec.model_validate(_resign(payload))


def test_external_evidence_link_must_identify_its_evidence_record() -> None:
    spec = compile_visual_spec(_atlas(), "landscape", "paper-focus")
    payload = spec.model_dump(mode="json")
    node = payload["nodes"][0]
    node["evidence_links"] = ["https://example.test/unrelated-record"]
    node_row = next(
        row
        for row in payload["fallback_rows"]
        if row["kind"] == "node" and row["id"] == node["id"]
    )
    node_row["evidence_links"] = list(node["evidence_links"])

    with pytest.raises(ValueError, match="evidence links.*canonical|identify"):
        PaperAtlasVisualSpec.model_validate(_resign(payload))


def test_renderer_exposes_every_record_evidence_link_as_a_navigation_target() -> None:
    spec = compile_visual_spec(_atlas(), "landscape", "paper-focus")
    payload = spec.model_dump(mode="json")
    node = payload["nodes"][0]
    node["evidence_ids"] = ["ev-focus", "ev-focus-secondary"]
    node["evidence_links"] = [
        evidence_anchor("ev-focus"),
        evidence_anchor("ev-focus-secondary"),
    ]
    node_row = next(
        row
        for row in payload["fallback_rows"]
        if row["kind"] == "node" and row["id"] == node["id"]
    )
    node_row["evidence_ids"] = list(node["evidence_ids"])
    node_row["evidence_links"] = list(node["evidence_links"])
    portable = PaperAtlasVisualSpec.model_validate(_resign(payload))

    svg = render_svg(portable).svg_bytes.decode("utf-8")

    assert svg.count(f'data-evidence-owner="{node["id"]}"') == 2
    assert 'href="#evidence-ev-focus"' in svg
    assert 'href="#evidence-ev-focus-secondary"' in svg


def test_renderer_manifest_and_markup_preserve_canonical_spec_order() -> None:
    payload = json.loads(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )
    payload["edges"].append(
        {
            "id": "aaa-parallel-extends",
            "source_id": "paper-focus",
            "target_id": "paper-parent",
            "relation": "extends",
            "claim_type": "fact",
            "confidence": 0.91,
            "evidence_ids": ["ev-citation"],
            "discovery_method": "citation_record",
        }
    )
    spec = compile_visual_spec(
        PaperAtlasArtifact.model_validate(payload),
        "landscape",
        "paper-focus",
    )
    rendered = render_svg(spec)
    canonical_edge_ids = tuple(edge.id for edge in spec.edges)
    svg = rendered.svg_bytes.decode("utf-8")

    assert canonical_edge_ids != tuple(sorted(canonical_edge_ids))
    assert rendered.manifest.edge_ids == canonical_edge_ids
    assert [
        svg.index(f'data-edge-id="{edge_id}"')
        for edge_id in canonical_edge_ids
    ] == sorted(
        svg.index(f'data-edge-id="{edge_id}"')
        for edge_id in canonical_edge_ids
    )


def test_svg_uses_a_pinned_portable_font_contract() -> None:
    svg = render_svg(
        compile_visual_spec(_atlas(), "landscape", "paper-focus")
    ).svg_bytes.decode("utf-8")

    assert 'Arial, "Liberation Sans", sans-serif' in svg
    assert "system-ui" not in svg
