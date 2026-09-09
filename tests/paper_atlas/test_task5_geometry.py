from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.paper_atlas.models import PaperAtlasArtifact
from getinfo.paper_atlas.visual_geometry import (
    EdgeRoute,
    NodeBox,
    measure_label,
    validate_geometry,
)
from getinfo.paper_atlas.visual_spec import compile_visual_spec


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _parallel_atlas() -> PaperAtlasArtifact:
    payload = json.loads((FIXTURES / "visual_atlas.json").read_text(encoding="utf-8"))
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
    return PaperAtlasArtifact.model_validate(payload)


def test_dense_parallel_projection_stores_collision_free_route_geometry() -> None:
    spec = compile_visual_spec(_parallel_atlas(), "landscape", "paper-focus")
    parallel = [edge for edge in spec.edges if edge.target_id == "paper-parent"]

    assert len(parallel) == 2
    assert all(len(edge.route_points) >= 2 for edge in spec.edges)
    assert parallel[0].route_points != parallel[1].route_points
    assert all(edge.label_width > 0 and edge.label_height > 0 for edge in spec.edges)


def test_measured_label_layout_bounds_wide_and_combining_text() -> None:
    for label in (
        "WWWWWWWWWWWWWWWWWWWWWW",
        "中文研究方法验证与比较",
        "cafe\u0301 cafe\u0301 cafe\u0301",
        "unbroken-token-with-many-characters-and-no-spaces",
    ):
        layout = measure_label(label, max_width=180.0)
        assert layout.width <= 180.0
        assert layout.lines

    wide = measure_label("WWWWWW", max_width=55.0)
    assert wide.lines == ("WWW", "WWW")
    assert wide.width == 42.0


def test_geometry_rejects_route_through_non_endpoint_node() -> None:
    nodes = (
        NodeBox(id="source", x=50, y=100, width=20, height=20),
        NodeBox(id="middle", x=150, y=100, width=20, height=20),
        NodeBox(id="target", x=250, y=100, width=20, height=20),
    )
    routes = {
        "crossing": EdgeRoute(
            source_id="source",
            target_id="target",
            points=((60, 100), (240, 100)),
            label_x=150,
            label_y=150,
            label_width=30,
            label_height=12,
        )
    }

    with pytest.raises(ValueError, match="intersects non-endpoint node"):
        validate_geometry(nodes, routes, width=300, height=200)


def test_geometry_rejects_overlapping_edge_label_boxes() -> None:
    nodes = (
        NodeBox(id="a", x=30, y=40, width=20, height=20),
        NodeBox(id="b", x=270, y=40, width=20, height=20),
        NodeBox(id="c", x=30, y=160, width=20, height=20),
        NodeBox(id="d", x=270, y=160, width=20, height=20),
    )
    routes = {
        "upper": EdgeRoute(
            source_id="a",
            target_id="b",
            points=((40, 40), (260, 40)),
            label_x=150,
            label_y=100,
            label_width=50,
            label_height=16,
        ),
        "lower": EdgeRoute(
            source_id="c",
            target_id="d",
            points=((40, 160), (260, 160)),
            label_x=150,
            label_y=100,
            label_width=50,
            label_height=16,
        ),
    }

    with pytest.raises(ValueError, match="route labels overlap"):
        validate_geometry(nodes, routes, width=300, height=200)


def test_geometry_rejects_routes_disconnected_from_endpoint_boundaries() -> None:
    nodes = (
        NodeBox(id="source", x=50, y=100, width=40, height=40),
        NodeBox(id="target", x=250, y=100, width=40, height=40),
    )
    routes = {
        "floating": EdgeRoute(
            source_id="source",
            target_id="target",
            points=((90, 100), (210, 100)),
            label_x=150,
            label_y=60,
            label_width=40,
            label_height=16,
        )
    }

    with pytest.raises(ValueError, match="route.*source|boundary|endpoint"):
        validate_geometry(nodes, routes, width=300, height=200)
