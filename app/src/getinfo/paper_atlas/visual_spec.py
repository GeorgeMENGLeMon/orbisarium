from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_serializer,
    field_validator,
    model_validator,
)

from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    PaperEdge,
    PaperNode,
    _freeze_json_records,
    _thaw_json,
)


PaperAtlasView = Literal[
    "lineage",
    "landscape",
    "timeline",
    "method_anatomy",
    "comparison",
    "people_labs",
    "experiment_path",
    "opportunity",
]
_VIEW_RELATIONS: dict[str, frozenset[str] | None] = {
    "lineage": frozenset(
        {
            "cites",
            "extends",
            "method_dependency",
            "replicates",
        }
    ),
    "landscape": None,
    "timeline": frozenset(
        {
            "bibliographic_coupling",
            "cites",
            "co_citation",
            "compares_to",
            "extends",
            "semantic_neighbor",
        }
    ),
    "method_anatomy": frozenset(
        {
            "implements",
            "uses_benchmark",
            "uses_dataset",
            "uses_method",
        }
    ),
    "comparison": frozenset(
        {
            "bibliographic_coupling",
            "cites",
            "co_citation",
            "compares_to",
            "contradicts",
            "replicates",
            "semantic_neighbor",
        }
    ),
    "people_labs": frozenset({"same_lab", "shared_author"}),
    "experiment_path": frozenset(
        {
            "implements",
            "possible_method_transfer",
            "uses_benchmark",
            "uses_dataset",
            "uses_method",
        }
    ),
    "opportunity": frozenset({"possible_method_transfer"}),
}
_STROKE_STYLE = {
    "fact": "solid",
    "computed_relation": "dashed",
    "hypothesis": "dotted",
}


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _short_label(value: str, limit: int = 44) -> str:
    text = " ".join(value.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


class VisualNode(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    short_label: str
    full_label: str
    node_type: str
    claim_type: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...]
    evidence_links: tuple[str, ...]
    x: float
    y: float
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    is_focus: bool = False


class VisualEdge(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    source_id: str
    target_id: str
    relation: str
    claim_type: str
    stroke_style: Literal["solid", "dashed", "dotted"]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...]
    evidence_links: tuple[str, ...]
    explanation: str


class PaperAtlasVisualSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    atlas_id: str
    view: PaperAtlasView
    focus_id: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    layout_seed: str
    nodes: tuple[VisualNode, ...]
    edges: tuple[VisualEdge, ...]
    accessible_description: str
    fallback_rows: tuple[Mapping[str, Any], ...]
    spec_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    _freeze_rows = field_validator("fallback_rows", mode="after")(
        _freeze_json_records
    )

    @field_serializer("fallback_rows")
    def serialize_rows(
        self,
        value: tuple[Mapping[str, Any], ...],
    ) -> list[dict[str, Any]]:
        return [_thaw_json(item) for item in value]

    @computed_field
    @property
    def node_ids(self) -> tuple[str, ...]:
        return tuple(node.id for node in self.nodes)

    @model_validator(mode="after")
    def verify_spec_hash(self) -> "PaperAtlasVisualSpec":
        payload = {
            "atlas_id": self.atlas_id,
            "view": self.view,
            "focus_id": self.focus_id,
            "width": self.width,
            "height": self.height,
            "layout_seed": self.layout_seed,
            "nodes": [node.model_dump(mode="json") for node in self.nodes],
            "edges": [edge.model_dump(mode="json") for edge in self.edges],
            "accessible_description": self.accessible_description,
            "fallback_rows": [_thaw_json(item) for item in self.fallback_rows],
        }
        if self.spec_sha256 != _digest(payload):
            raise ValueError("visual spec hash does not match its payload")
        return self


def _validate_atlas(atlas: PaperAtlasArtifact, focus_id: str) -> dict[str, PaperNode]:
    nodes = {node.id: node for node in atlas.nodes}
    if len(nodes) != len(atlas.nodes):
        raise ValueError("duplicate Paper Atlas node ID")
    if focus_id not in nodes:
        raise ValueError("focus node is not present in Paper Atlas")
    edge_ids: set[str] = set()
    for edge in atlas.edges:
        if edge.id in edge_ids:
            raise ValueError("duplicate Paper Atlas edge ID")
        edge_ids.add(edge.id)
        if edge.source_id not in nodes or edge.target_id not in nodes:
            raise ValueError(f"orphan edge: {edge.id}")
        if edge.claim_type == "fact" and not edge.evidence_ids:
            raise ValueError(f"factual edge has no evidence: {edge.id}")
    for node in atlas.nodes:
        if node.claim_type == "fact" and not node.evidence_ids:
            raise ValueError(f"factual node has no evidence: {node.id}")
    return nodes


def _project_edges(
    atlas: PaperAtlasArtifact,
    *,
    view: PaperAtlasView,
    focus_id: str,
) -> tuple[PaperEdge, ...]:
    relations = _VIEW_RELATIONS[view]
    return tuple(
        sorted(
            (
                edge
                for edge in atlas.edges
                if focus_id in {edge.source_id, edge.target_id}
                and (relations is None or edge.relation in relations)
            ),
            key=lambda edge: (
                edge.source_id,
                edge.target_id,
                edge.relation,
                edge.id,
            ),
        )
    )


def _timeline_key(node: PaperNode) -> tuple[str, str]:
    published_at = str(node.properties.get("published_at") or "9999-12-31")
    return published_at, node.id


def _layout(
    nodes: tuple[PaperNode, ...],
    *,
    focus_id: str,
    view: PaperAtlasView,
) -> dict[str, tuple[float, float]]:
    width = 1200.0
    height = 720.0
    positions = {focus_id: (width / 2, height / 2)}
    others = [node for node in nodes if node.id != focus_id]
    if view == "timeline":
        ordered = sorted(others, key=_timeline_key)
        if len(ordered) <= 4:
            step = width / max(2, len(ordered) + 1)
            for index, node in enumerate(ordered, start=1):
                positions[node.id] = (round(step * index, 3), 180.0)
            return positions
        others = ordered
    if len(others) > 26:
        raise ValueError(
            "visual projection is too dense; filter to at most 26 one-hop nodes"
        )
    if len(others) > 8 or (view == "timeline" and len(others) > 4):
        perimeter_slots = (
            *((x, y) for y in (55.0, 145.0) for x in (120.0, 360.0, 600.0, 840.0, 1080.0)),
            *((x, y) for y in (575.0, 665.0) for x in (120.0, 360.0, 600.0, 840.0, 1080.0)),
            *((x, y) for x in (120.0, 1080.0) for y in (250.0, 360.0, 470.0)),
        )
        for node, position in zip(
            others,
            perimeter_slots[: len(others)],
            strict=True,
        ):
            positions[node.id] = position
        return positions
    for index, node in enumerate(sorted(others, key=lambda item: item.id)):
        slot = index % 8
        radius_x = 360.0
        radius_y = 230.0
        angle = -math.pi / 2 + slot * math.pi / 4
        positions[node.id] = (
            round(width / 2 + radius_x * math.cos(angle), 3),
            round(height / 2 + radius_y * math.sin(angle), 3),
        )
    return positions


def compile_visual_spec(
    atlas: PaperAtlasArtifact,
    view: PaperAtlasView,
    focus_id: str,
) -> PaperAtlasVisualSpec:
    if view not in _VIEW_RELATIONS:
        raise ValueError(f"unsupported Paper Atlas view: {view}")
    nodes_by_id = _validate_atlas(atlas, focus_id)
    projected_edges = _project_edges(atlas, view=view, focus_id=focus_id)
    visible_ids = {focus_id}
    for edge in projected_edges:
        visible_ids.update((edge.source_id, edge.target_id))
    visible_nodes = tuple(
        sorted(
            (nodes_by_id[node_id] for node_id in visible_ids),
            key=lambda node: (node.id != focus_id, node.id),
        )
    )
    for node in visible_nodes:
        if not node.evidence_ids:
            raise ValueError(f"visible node has no evidence links: {node.id}")
    for edge in projected_edges:
        if not edge.evidence_ids:
            raise ValueError(f"visible edge has no evidence links: {edge.id}")
    positions = _layout(visible_nodes, focus_id=focus_id, view=view)
    visual_nodes = tuple(
        VisualNode(
            id=node.id,
            short_label=_short_label(node.label),
            full_label=node.label,
            node_type=node.node_type,
            claim_type=node.claim_type,
            confidence=node.confidence,
            evidence_ids=tuple(sorted(set(node.evidence_ids))),
            evidence_links=tuple(
                f"#evidence-{item}"
                for item in sorted(set(node.evidence_ids))
            ),
            x=positions[node.id][0],
            y=positions[node.id][1],
            width=244.0 if node.id == focus_id else 210.0,
            height=96.0 if node.id == focus_id else 80.0,
            is_focus=node.id == focus_id,
        )
        for node in visible_nodes
    )
    visual_edges = tuple(
        VisualEdge(
            id=edge.id,
            source_id=edge.source_id,
            target_id=edge.target_id,
            relation=edge.relation,
            claim_type=edge.claim_type,
            stroke_style=_STROKE_STYLE[edge.claim_type],
            confidence=edge.confidence,
            evidence_ids=tuple(sorted(set(edge.evidence_ids))),
            evidence_links=tuple(
                f"#evidence-{item}"
                for item in sorted(set(edge.evidence_ids))
            ),
            explanation=(
                f"{nodes_by_id[edge.source_id].label} "
                f"{edge.relation.replace('_', ' ')} "
                f"{nodes_by_id[edge.target_id].label}; "
                f"{edge.claim_type} discovered by {edge.discovery_method}."
            ),
        )
        for edge in projected_edges
    )
    fallback_rows = tuple(
        {
            "edge_id": edge.id,
            "source_id": edge.source_id,
            "source_label": nodes_by_id[edge.source_id].label,
            "relation": edge.relation,
            "target_id": edge.target_id,
            "target_label": nodes_by_id[edge.target_id].label,
            "claim_type": edge.claim_type,
            "confidence": edge.confidence,
            "evidence_ids": list(edge.evidence_ids),
        }
        for edge in visual_edges
    )
    layout_seed = _digest(
        {
            "atlas_id": atlas.id,
            "view": view,
            "focus_id": focus_id,
            "node_ids": [node.id for node in visual_nodes],
            "edge_ids": [edge.id for edge in visual_edges],
        }
    )
    payload = {
        "atlas_id": atlas.id,
        "view": view,
        "focus_id": focus_id,
        "width": 1200,
        "height": 720,
        "layout_seed": layout_seed,
        "nodes": [node.model_dump(mode="json") for node in visual_nodes],
        "edges": [edge.model_dump(mode="json") for edge in visual_edges],
        "accessible_description": (
            f"{view.replace('_', ' ').title()} view centered on "
            f"{nodes_by_id[focus_id].label}, with {len(visual_nodes)} nodes and "
            f"{len(visual_edges)} evidence-linked relations. Solid edges are facts, "
            "dashed edges are computed relations, and dotted edges are hypotheses."
        ),
        "fallback_rows": list(fallback_rows),
    }
    return PaperAtlasVisualSpec(
        **payload,
        spec_sha256=_digest(payload),
    )


__all__ = [
    "PaperAtlasView",
    "PaperAtlasVisualSpec",
    "VisualEdge",
    "VisualNode",
    "compile_visual_spec",
]
