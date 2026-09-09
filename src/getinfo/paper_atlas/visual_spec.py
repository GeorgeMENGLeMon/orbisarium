from __future__ import annotations

import hashlib
import json
import math
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    PaperClaimType,
    PaperEdge,
    PaperNode,
    PaperRelation,
)
from getinfo.paper_atlas.visual_geometry import (
    EdgeRoute,
    LabelLayout,
    NodeBox,
    RouteSeed,
    layout_nodes,
    measure_label,
    route_edges,
    validate_geometry,
)
from getinfo.paper_atlas.visual_semantics import (
    RELATION_VIEW_OWNERS,
    STROKE_STYLE as _STROKE_STYLE,
    VIEW_RELATIONS as _VIEW_RELATIONS,
    PaperAtlasView,
    evidence_anchor,
    validate_evidence_links as _validate_evidence_links,
)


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


def _node_label_layout(full_label: str, width: float) -> LabelLayout:
    return measure_label(full_label, max_width=width - 12.0)


def _fallback_node_explanation(node: "VisualNode") -> str:
    return (
        f"{node.full_label}. {node.node_type.replace('_', ' ')} "
        f"with {node.claim_type.replace('_', ' ')} support."
    )


class VisualNode(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    short_label: str
    full_label: str
    node_type: str
    claim_type: PaperClaimType
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...]
    evidence_links: tuple[str, ...]
    x: float
    y: float
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    is_focus: bool = False
    label_lines: tuple[str, ...] = ()
    label_width: float = Field(default=0.0, ge=0.0)
    label_height: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def validate_evidence(self) -> "VisualNode":
        _validate_evidence_links(self.evidence_ids, self.evidence_links)
        if not self.id.strip() or not self.full_label.strip() or not self.short_label.strip():
            raise ValueError("visual nodes require IDs and labels")
        if not all(math.isfinite(value) for value in (self.x, self.y, self.width, self.height)):
            raise ValueError("visual node geometry must be finite")
        measured = _node_label_layout(self.full_label, self.width)
        if not self.label_lines and self.label_width == 0.0 and self.label_height == 0.0:
            object.__setattr__(self, "label_lines", measured.lines)
            object.__setattr__(self, "label_width", measured.width)
            object.__setattr__(self, "label_height", measured.height)
        elif (
            self.label_lines != measured.lines
            or self.label_width != measured.width
            or self.label_height != measured.height
        ):
            raise ValueError("visual node label layout does not match measured label")
        if (
            self.label_width > self.width - 12.0
            or self.label_height > self.height - 16.0
        ):
            raise ValueError("visual node label exceeds its node bounds")
        return self


class VisualEdge(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    source_id: str
    target_id: str
    relation: PaperRelation
    claim_type: PaperClaimType
    stroke_style: Literal["solid", "dashed", "dotted"]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...]
    evidence_links: tuple[str, ...]
    explanation: str
    route_points: tuple[tuple[float, float], ...] = ()
    label_x: float = 0.0
    label_y: float = 0.0
    label_width: float = Field(default=0.0, ge=0.0)
    label_height: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def validate_semantics(self) -> "VisualEdge":
        _validate_evidence_links(self.evidence_ids, self.evidence_links)
        if self.stroke_style != _STROKE_STYLE[self.claim_type]:
            raise ValueError("visual edge stroke style does not match claim type")
        if not self.id.strip() or not self.explanation.strip():
            raise ValueError("visual edges require IDs and explanations")
        if self.route_points and len(self.route_points) < 2:
            raise ValueError("visual edge routes require at least two points")
        if self.route_points and (
            self.label_width <= 0 or self.label_height <= 0
        ):
            raise ValueError("visual edge routes require measured label bounds")
        return self


class VisualFallbackRow(BaseModel):
    """Portable text equivalent of one visible graph record."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["node", "edge"]
    id: str
    label: str
    short_label: str
    node_type: str | None
    relation: PaperRelation | None
    source_id: str | None
    target_id: str | None
    claim_type: PaperClaimType
    stroke_style: Literal["solid", "dashed", "dotted"] | None
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str
    evidence_ids: tuple[str, ...]
    evidence_links: tuple[str, ...]

    @model_validator(mode="after")
    def validate_row(self) -> "VisualFallbackRow":
        _validate_evidence_links(self.evidence_ids, self.evidence_links)
        if self.kind == "node":
            if any(value is not None for value in (self.relation, self.source_id, self.target_id)):
                raise ValueError("node fallback rows cannot describe an edge")
            if self.node_type is None or self.stroke_style is not None:
                raise ValueError("node fallback rows require node semantics")
        else:
            if self.node_type is not None or not all(
                value is not None for value in (self.relation, self.source_id, self.target_id)
            ):
                raise ValueError("edge fallback rows require edge semantics")
            if self.stroke_style != _STROKE_STYLE[self.claim_type]:
                raise ValueError("edge fallback row stroke style does not match claim type")
        return self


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
    fallback_rows: tuple[VisualFallbackRow, ...]
    spec_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @property
    def node_ids(self) -> tuple[str, ...]:
        """Convenience membership view, intentionally excluded from portable JSON."""

        return tuple(node.id for node in self.nodes)

    @model_validator(mode="after")
    def verify_spec_contract(self) -> "PaperAtlasVisualSpec":
        nodes_by_id = {node.id: node for node in self.nodes}
        if (
            len(nodes_by_id) != len(self.nodes)
            or self.focus_id not in nodes_by_id
            or sum(node.is_focus for node in self.nodes) != 1
            or not nodes_by_id[self.focus_id].is_focus
        ):
            raise ValueError("visual spec has invalid focus or node membership")
        edge_ids = tuple(edge.id for edge in self.edges)
        if len(set(edge_ids)) != len(edge_ids):
            raise ValueError("visual spec contains duplicate edge IDs")
        routes: dict[str, EdgeRoute] = {}
        for edge in self.edges:
            if (
                edge.source_id not in nodes_by_id
                or edge.target_id not in nodes_by_id
            ):
                raise ValueError("visual spec contains an orphan edge")
            routes[edge.id] = EdgeRoute(
                source_id=edge.source_id,
                target_id=edge.target_id,
                points=edge.route_points,
                label_x=edge.label_x,
                label_y=edge.label_y,
                label_width=edge.label_width,
                label_height=edge.label_height,
            )
        validate_geometry(
            tuple(
                NodeBox(
                    id=node.id,
                    x=node.x,
                    y=node.y,
                    width=node.width,
                    height=node.height,
                )
                for node in self.nodes
            ),
            routes,
            width=float(self.width),
            height=float(self.height),
        )
        node_rows = tuple(row for row in self.fallback_rows if row.kind == "node")
        edge_rows = tuple(row for row in self.fallback_rows if row.kind == "edge")
        if tuple(row.id for row in node_rows) != tuple(node.id for node in self.nodes):
            raise ValueError("fallback node rows do not match visual nodes")
        if tuple(row.id for row in edge_rows) != tuple(edge.id for edge in self.edges):
            raise ValueError("fallback edge rows do not match visual edges")
        for node, row in zip(self.nodes, node_rows, strict=True):
            measured = _node_label_layout(node.full_label, node.width)
            if (
                node.label_lines != measured.lines
                or node.label_width != measured.width
                or node.label_height != measured.height
            ):
                raise ValueError("visual node label layout is not canonical")
            if (
                row.label != node.full_label
                or row.short_label != node.short_label
                or row.node_type != node.node_type
                or row.claim_type != node.claim_type
                or row.confidence != node.confidence
                or row.evidence_ids != node.evidence_ids
                or row.evidence_links != node.evidence_links
                or row.explanation != _fallback_node_explanation(node)
            ):
                raise ValueError(
                    "fallback node row or explanation does not match visual node"
                )
        for edge, row in zip(self.edges, edge_rows, strict=True):
            if (
                row.label != edge.relation
                or row.short_label != edge.relation
                or row.relation != edge.relation
                or row.source_id != edge.source_id
                or row.target_id != edge.target_id
                or row.claim_type != edge.claim_type
                or row.stroke_style != edge.stroke_style
                or row.confidence != edge.confidence
                or row.explanation != edge.explanation
                or row.evidence_ids != edge.evidence_ids
                or row.evidence_links != edge.evidence_links
            ):
                raise ValueError("fallback edge row does not match visual edge")
        payload = canonical_spec_payload(self)
        if self.spec_sha256 != _digest(payload):
            raise ValueError("visual spec hash does not match its payload")
        return self


def canonical_spec_payload(spec: PaperAtlasVisualSpec) -> dict[str, object]:
    return {
        "atlas_id": spec.atlas_id,
        "view": spec.view,
        "focus_id": spec.focus_id,
        "width": spec.width,
        "height": spec.height,
        "layout_seed": spec.layout_seed,
        "nodes": [node.model_dump(mode="json") for node in spec.nodes],
        "edges": [edge.model_dump(mode="json") for edge in spec.edges],
        "accessible_description": spec.accessible_description,
        "fallback_rows": [row.model_dump(mode="json") for row in spec.fallback_rows],
    }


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
    # Every view uses the same collision-safe radial contract. The distinct view
    # semantics are expressed by the projection registry, not by a second layout.
    del view
    return layout_nodes(
        tuple(node.id for node in nodes),
        focus_id=focus_id,
        width=1200.0,
        height=720.0,
    )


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
    visual_nodes_list: list[VisualNode] = []
    for node in visible_nodes:
        node_width = 244.0 if node.id == focus_id else 210.0
        node_height = 96.0 if node.id == focus_id else 80.0
        label_layout = _node_label_layout(node.label, node_width)
        visual_nodes_list.append(
            VisualNode(
            id=node.id,
            short_label=_short_label(node.label),
            full_label=node.label,
            node_type=node.node_type,
            claim_type=node.claim_type,
            confidence=node.confidence,
            evidence_ids=tuple(sorted(set(node.evidence_ids))),
            evidence_links=tuple(
                evidence_anchor(item)
                for item in sorted(set(node.evidence_ids))
            ),
            x=positions[node.id][0],
            y=positions[node.id][1],
            width=node_width,
            height=node_height,
            is_focus=node.id == focus_id,
            label_lines=label_layout.lines,
            label_width=label_layout.width,
            label_height=label_layout.height,
        )
        )
    visual_nodes = tuple(visual_nodes_list)
    visual_edge_seeds = tuple(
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
                evidence_anchor(item)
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
    routes = route_edges(
        tuple(
            RouteSeed(
                id=edge.id,
                source_id=edge.source_id,
                target_id=edge.target_id,
                label=edge.relation,
            )
            for edge in visual_edge_seeds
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
        width=1200.0,
        height=720.0,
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
        for edge in visual_edge_seeds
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
            explanation=_fallback_node_explanation(node),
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
    layout_seed = _digest(
        {
            "atlas_id": atlas.id,
            "view": view,
            "focus_id": focus_id,
            "node_ids": [node.id for node in visual_nodes],
            "edge_ids": [edge.id for edge in visual_edges],
        }
    )
    payload: dict[str, object] = {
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
        "fallback_rows": [row.model_dump(mode="json") for row in fallback_rows],
    }
    return PaperAtlasVisualSpec(
        **payload,
        spec_sha256=_digest(payload),
    )


__all__ = [
    "PaperAtlasView",
    "PaperAtlasVisualSpec",
    "RELATION_VIEW_OWNERS",
    "VisualEdge",
    "VisualNode",
    "compile_visual_spec",
]
