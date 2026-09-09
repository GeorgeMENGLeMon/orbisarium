from __future__ import annotations

import hashlib
import json

from getinfo.paper_atlas.visual_geometry import (
    NodeBox,
    RouteSeed,
    route_edges,
)
from getinfo.paper_atlas.visual_spec import (
    PaperAtlasVisualSpec,
    VisualEdge,
    VisualFallbackRow,
    VisualNode,
)


def make_test_visual_spec(
    *,
    nodes: tuple[str, ...] = ("paper-a", "paper-b"),
    edge_ids: tuple[str, ...] = ("edge-a-b",),
    revision: int = 0,
) -> PaperAtlasVisualSpec:
    visual_nodes = tuple(
        VisualNode(
            id=node_id,
            short_label=node_id,
            full_label=node_id,
            node_type="paper",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=("evidence-1",),
            evidence_links=("https://example.test/evidence-1",),
            x=float(160 + index * 200),
            y=160.0,
            width=80.0,
            height=40.0,
            is_focus=index == 0,
        )
        for index, node_id in enumerate(nodes)
    )
    edge_seeds = tuple(
        VisualEdge(
            id=edge_id,
            source_id=nodes[0],
            target_id=nodes[-1],
            relation="extends",
            claim_type="fact",
            stroke_style="solid",
            confidence=1.0,
            evidence_ids=("evidence-1",),
            evidence_links=("https://example.test/evidence-1",),
            explanation="Evidence-bound relation.",
        )
        for edge_id in edge_ids
    )
    routes = route_edges(
        tuple(
            RouteSeed(
                id=edge.id,
                source_id=edge.source_id,
                target_id=edge.target_id,
                label=edge.relation,
            )
            for edge in edge_seeds
        ),
        tuple(
            NodeBox(
                id=node.id,
                x=node.x,
                y=node.y,
                width=node.width,
                height=node.height,
            )
            for node in visual_nodes
        ),
        width=640.0,
        height=480.0,
    )
    visual_edges = tuple(
        edge.model_copy(
            update={
                "route_points": routes[edge.id].points,
                "label_x": routes[edge.id].label_x,
                "label_y": routes[edge.id].label_y,
                "label_width": routes[edge.id].label_width,
                "label_height": routes[edge.id].label_height,
            }
        )
        for edge in edge_seeds
    )
    fallback_rows = tuple(
        VisualFallbackRow(
            kind="node",
            id=node.id,
            label=node.full_label,
            short_label=node.short_label,
            node_type=node.node_type,
            relation=None,
            source_id=None,
            target_id=None,
            claim_type=node.claim_type,
            stroke_style=None,
            confidence=node.confidence,
            explanation=(
                f"{node.full_label}. "
                f"{node.node_type.replace('_', ' ')} "
                f"with {node.claim_type.replace('_', ' ')} support."
            ),
            evidence_ids=node.evidence_ids,
            evidence_links=node.evidence_links,
        )
        for node in visual_nodes
    ) + tuple(
        VisualFallbackRow(
            kind="edge",
            id=edge.id,
            label=edge.relation,
            short_label=edge.relation,
            node_type=None,
            relation=edge.relation,
            source_id=edge.source_id,
            target_id=edge.target_id,
            claim_type=edge.claim_type,
            stroke_style=edge.stroke_style,
            confidence=edge.confidence,
            explanation=edge.explanation,
            evidence_ids=edge.evidence_ids,
            evidence_links=edge.evidence_links,
        )
        for edge in visual_edges
    )
    payload = {
        "atlas_id": "atlas-1",
        "view": "lineage",
        "focus_id": nodes[0],
        "width": 640,
        "height": 480,
        "layout_seed": "seed-1",
        "nodes": [item.model_dump(mode="json") for item in visual_nodes],
        "edges": [item.model_dump(mode="json") for item in visual_edges],
        "accessible_description": (
            f"A deterministic lineage graph, visual revision {revision}."
        ),
        "fallback_rows": [
            item.model_dump(mode="json")
            for item in fallback_rows
        ],
    }
    spec_sha256 = hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return PaperAtlasVisualSpec(**payload, spec_sha256=spec_sha256)


__all__ = ["make_test_visual_spec"]
