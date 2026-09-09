from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.paper_atlas.models import PaperAtlasArtifact
from getinfo.paper_atlas.visual_spec import PaperAtlasVisualSpec, compile_visual_spec


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _atlas() -> PaperAtlasArtifact:
    return PaperAtlasArtifact.model_validate_json(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )


def test_visual_compiler_preserves_claim_type_styles() -> None:
    atlas = _atlas()

    spec = compile_visual_spec(atlas, view="landscape", focus_id=atlas.focal_paper_id)

    styles = {edge.id: edge.stroke_style for edge in spec.edges}
    assert styles["explicit-citation"] == "solid"
    assert styles["semantic-neighbor"] == "dashed"
    assert styles["future-opportunity"] == "dotted"


def test_default_projection_is_focus_plus_one_hop() -> None:
    atlas = _atlas()

    spec = compile_visual_spec(atlas, view="landscape", focus_id=atlas.focal_paper_id)

    assert "paper-focus" in spec.node_ids
    assert "paper-parent" in spec.node_ids
    assert "paper-disconnected" not in spec.node_ids


@pytest.mark.parametrize(
    "view",
    (
        "lineage",
        "landscape",
        "timeline",
        "method_anatomy",
        "comparison",
        "people_labs",
        "experiment_path",
        "opportunity",
    ),
)
def test_all_views_compile_with_accessible_fallback(view: str) -> None:
    atlas = _atlas()

    spec = compile_visual_spec(atlas, view=view, focus_id=atlas.focal_paper_id)

    assert spec.focus_id == "paper-focus"
    assert spec.accessible_description
    assert spec.fallback_rows
    assert all(row["source_id"] and row["target_id"] for row in spec.fallback_rows)


def test_orphan_edge_fails_closed() -> None:
    raw = json.loads(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )
    raw["edges"][0]["target_id"] = "paper-missing"
    atlas = PaperAtlasArtifact.model_validate(raw)

    with pytest.raises(ValueError, match="orphan edge"):
        compile_visual_spec(atlas, view="landscape", focus_id="paper-focus")


def test_input_permutation_leaves_spec_hash_stable() -> None:
    raw = json.loads(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )
    forward = PaperAtlasArtifact.model_validate(raw)
    reverse = PaperAtlasArtifact.model_validate(
        {
            **raw,
            "nodes": list(reversed(raw["nodes"])),
            "edges": list(reversed(raw["edges"])),
        }
    )

    left = compile_visual_spec(forward, view="landscape", focus_id="paper-focus")
    right = compile_visual_spec(reverse, view="landscape", focus_id="paper-focus")

    assert left.spec_sha256 == right.spec_sha256
    assert left.model_dump(mode="json") == right.model_dump(mode="json")


def test_visible_computed_relation_without_evidence_fails_closed() -> None:
    raw = json.loads(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )
    next(
        edge for edge in raw["edges"] if edge["id"] == "semantic-neighbor"
    )["evidence_ids"] = []
    atlas = PaperAtlasArtifact.model_validate(raw)

    with pytest.raises(ValueError, match="no evidence links"):
        compile_visual_spec(atlas, view="landscape", focus_id="paper-focus")


def test_visual_spec_rejects_payload_tampering() -> None:
    spec = compile_visual_spec(_atlas(), view="landscape", focus_id="paper-focus")
    payload = spec.model_dump(mode="json")
    payload.pop("node_ids")
    payload["accessible_description"] = "forged"

    with pytest.raises(ValueError, match="hash"):
        PaperAtlasVisualSpec.model_validate(payload)


def test_larger_one_hop_projection_stays_inside_canvas() -> None:
    raw = json.loads(
        (FIXTURES / "visual_atlas.json").read_text(encoding="utf-8")
    )
    for index in range(7):
        node_id = f"paper-extra-{index}"
        evidence_id = f"ev-extra-{index}"
        raw["nodes"].append(
            {
                "id": node_id,
                "label": f"Additional neighboring paper {index}",
                "node_type": "paper",
                "claim_type": "fact",
                "confidence": 0.8,
                "evidence_ids": [evidence_id],
                "discovery_method": "paper_record",
                "properties": {"published_at": f"2025-0{index + 1}-01"},
            }
        )
        raw["edges"].append(
            {
                "id": f"extra-edge-{index}",
                "source_id": "paper-focus",
                "target_id": node_id,
                "relation": "semantic_neighbor",
                "claim_type": "computed_relation",
                "confidence": 0.7,
                "evidence_ids": ["ev-focus", evidence_id],
                "discovery_method": "semantic_similarity_port",
            }
        )

    spec = compile_visual_spec(
        PaperAtlasArtifact.model_validate(raw),
        view="landscape",
        focus_id="paper-focus",
    )

    assert len(spec.nodes) == 13
    assert all(
        node.width / 2 <= node.x <= spec.width - node.width / 2
        and node.height / 2 <= node.y <= spec.height - node.height / 2
        for node in spec.nodes
    )
