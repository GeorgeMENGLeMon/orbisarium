from __future__ import annotations

import hashlib
import math
import textwrap
from html import escape
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from getinfo.paper_atlas.visual_spec import (
    PaperAtlasVisualSpec,
    VisualEdge,
    VisualNode,
)


class AtlasGraphManifest(BaseModel):
    """Exact graph membership represented by a rendered projection."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    atlas_id: str
    view: str
    focus_id: str
    spec_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    node_ids: tuple[str, ...]
    edge_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]


class RenderedAtlas(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    svg_bytes: bytes
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    manifest: AtlasGraphManifest

    @model_validator(mode="after")
    def verify_content_hash(self) -> "RenderedAtlas":
        digest = hashlib.sha256(self.svg_bytes).hexdigest()
        if digest != self.content_sha256:
            raise ValueError("SVG content hash does not match rendered bytes")
        return self


_NODE_PALETTE: dict[str, tuple[str, str]] = {
    "paper": ("#F7F7F5", "#262A2E"),
    "problem": ("#F2F4F5", "#495057"),
    "method": ("#E8F1EF", "#315F57"),
    "dataset": ("#EEF0F8", "#4D5680"),
    "benchmark": ("#F5EEDF", "#80652B"),
    "code": ("#EAEDEF", "#3F4A54"),
    "author": ("#F1EBF1", "#76516E"),
    "lab": ("#E6F0F3", "#326676"),
    "organization": ("#E6F0F3", "#326676"),
    "venue": ("#F3EDE8", "#785943"),
    "opportunity": ("#F6E9E0", "#8A5330"),
}
_EDGE_COLOR: dict[str, str] = {
    "fact": "#415967",
    "computed_relation": "#6F7780",
    "hypothesis": "#A16A36",
}
_DASH_ARRAY: dict[str, str | None] = {
    "solid": None,
    "dashed": "10 7",
    "dotted": "2 7",
}


def _number(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError("SVG coordinates must be finite")
    rounded = round(value, 3)
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.3f}".rstrip("0").rstrip(".")


def _wrap_label(label: str, *, width: int = 27, max_lines: int = 3) -> tuple[str, ...]:
    normalized = " ".join(label.split())
    if not normalized:
        return ("Untitled",)
    lines = textwrap.wrap(
        normalized,
        width=width,
        break_long_words=True,
        break_on_hyphens=False,
    )
    if len(lines) <= max_lines:
        return tuple(lines)
    visible = lines[:max_lines]
    last = visible[-1]
    visible[-1] = (last[: max(1, width - 1)].rstrip() + "…")
    return tuple(visible)


def _node_text(node: VisualNode) -> str:
    lines = _wrap_label(node.full_label)
    line_height = 17
    start_y = node.y - ((len(lines) - 1) * line_height / 2)
    tspans = "".join(
        (
            f'<tspan x="{_number(node.x)}" '
            f'y="{_number(start_y + index * line_height)}">'
            f"{escape(line)}</tspan>"
        )
        for index, line in enumerate(lines)
    )
    return (
        f'<text class="node-label" text-anchor="middle" '
        f'data-node-id="{escape(node.id, quote=True)}">{tspans}</text>'
    )


def _node_svg(node: VisualNode) -> str:
    fill, stroke = _NODE_PALETTE.get(node.node_type, ("#F1F2F2", "#50575D"))
    x = node.x - node.width / 2
    y = node.y - node.height / 2
    focus_class = " focus" if node.is_focus else ""
    title = (
        f"{node.full_label}. Type: {node.node_type}. "
        f"Claim: {node.claim_type}. Confidence: {node.confidence:.2f}."
    )
    evidence_links = " ".join(node.evidence_links)
    return "".join(
        (
            f'<a href="{escape(node.evidence_links[0], quote=True)}">',
            f'<g class="node{focus_class}" '
            f'data-node-id="{escape(node.id, quote=True)}" '
            f'data-evidence-links="{escape(evidence_links, quote=True)}" '
            f'data-claim-type="{escape(node.claim_type, quote=True)}">',
            f"<title>{escape(title)}</title>",
            (
                f'<rect x="{_number(x)}" y="{_number(y)}" '
                f'width="{_number(node.width)}" height="{_number(node.height)}" '
                f'rx="6" fill="{fill}" stroke="{stroke}" '
                f'stroke-width="{"3" if node.is_focus else "1.5"}"/>'
            ),
            _node_text(node),
            (
                f'<text class="node-meta" text-anchor="middle" '
                f'x="{_number(node.x)}" '
                f'y="{_number(y + node.height - 9)}">'
                f"{escape(node.node_type.replace('_', ' '))} · "
                f"{escape(node.claim_type.replace('_', ' '))}</text>"
            ),
            "</g>",
            "</a>",
        )
    )


def _edge_endpoints(
    edge: VisualEdge,
    nodes: dict[str, VisualNode],
) -> tuple[float, float, float, float]:
    source = nodes[edge.source_id]
    target = nodes[edge.target_id]
    dx = target.x - source.x
    dy = target.y - source.y
    distance = math.hypot(dx, dy)
    if distance == 0:
        raise ValueError(f"edge endpoints overlap: {edge.id}")
    unit_x = dx / distance
    unit_y = dy / distance
    source_padding = min(source.width, source.height) * 0.46
    target_padding = min(target.width, target.height) * 0.52
    return (
        source.x + unit_x * source_padding,
        source.y + unit_y * source_padding,
        target.x - unit_x * target_padding,
        target.y - unit_y * target_padding,
    )


def _edge_svg(edge: VisualEdge, nodes: dict[str, VisualNode]) -> str:
    x1, y1, x2, y2 = _edge_endpoints(edge, nodes)
    dash = _DASH_ARRAY[edge.stroke_style]
    dash_attribute = f' stroke-dasharray="{dash}"' if dash else ""
    color = _EDGE_COLOR[edge.claim_type]
    label_x = (x1 + x2) / 2
    label_y = (y1 + y2) / 2 - 7
    title = (
        f"{edge.relation.replace('_', ' ')}. {edge.explanation} "
        f"Confidence: {edge.confidence:.2f}."
    )
    evidence_links = " ".join(edge.evidence_links)
    return "".join(
        (
            f'<a href="{escape(edge.evidence_links[0], quote=True)}">',
            f'<g class="edge" data-edge-id="{escape(edge.id, quote=True)}" '
            f'data-evidence-links="{escape(evidence_links, quote=True)}" '
            f'data-claim-type="{escape(edge.claim_type, quote=True)}">',
            f"<title>{escape(title)}</title>",
            (
                f'<path d="M {_number(x1)} {_number(y1)} '
                f'L {_number(x2)} {_number(y2)}" fill="none" '
                f'stroke="{color}" stroke-width="2"{dash_attribute} '
                f'marker-end="url(#arrow-{escape(edge.claim_type, quote=True)})"/>'
            ),
            (
                f'<text class="edge-label" text-anchor="middle" '
                f'x="{_number(label_x)}" y="{_number(label_y)}">'
                f"{escape(edge.relation.replace('_', ' '))}</text>"
            ),
            "</g>",
            "</a>",
        )
    )


def _marker(marker_id: str, color: str) -> str:
    return (
        f'<marker id="arrow-{marker_id}" markerWidth="8" markerHeight="8" '
        f'refX="7" refY="4" orient="auto" markerUnits="strokeWidth">'
        f'<path d="M 0 0 L 8 4 L 0 8 z" fill="{color}"/></marker>'
    )


def _validate_spec(spec: PaperAtlasVisualSpec) -> dict[str, VisualNode]:
    nodes = {node.id: node for node in spec.nodes}
    if len(nodes) != len(spec.nodes):
        raise ValueError("duplicate visual node ID")
    if spec.focus_id not in nodes:
        raise ValueError("visual focus node is missing")
    if not nodes[spec.focus_id].is_focus:
        raise ValueError("visual focus node is not marked as focus")
    for node in spec.nodes:
        if not node.evidence_links:
            raise ValueError(f"visual node has no evidence links: {node.id}")
        left = node.x - node.width / 2
        right = node.x + node.width / 2
        top = node.y - node.height / 2
        bottom = node.y + node.height / 2
        if not all(math.isfinite(value) for value in (left, right, top, bottom)):
            raise ValueError(f"visual node has invalid coordinates: {node.id}")
        if left < 0 or top < 0 or right > spec.width or bottom > spec.height:
            raise ValueError(f"visual node is outside the canvas: {node.id}")
    edge_ids: set[str] = set()
    for edge in spec.edges:
        if edge.id in edge_ids:
            raise ValueError("duplicate visual edge ID")
        edge_ids.add(edge.id)
        if edge.source_id not in nodes or edge.target_id not in nodes:
            raise ValueError(f"orphan visual edge: {edge.id}")
        if not edge.evidence_links:
            raise ValueError(f"visual edge has no evidence links: {edge.id}")
    focus = nodes[spec.focus_id]
    for node in spec.nodes:
        if node.id == focus.id:
            continue
        if (
            abs(node.x - focus.x) < (node.width + focus.width) / 2
            and abs(node.y - focus.y) < (node.height + focus.height) / 2
        ):
            raise ValueError(f"visual node overlaps focus label: {node.id}")
    return nodes


def render_svg(spec: PaperAtlasVisualSpec) -> RenderedAtlas:
    """Render an atlas spec without changing graph membership or evidence."""

    nodes = _validate_spec(spec)
    ordered_edges = tuple(sorted(spec.edges, key=lambda item: item.id))
    ordered_nodes = tuple(sorted(spec.nodes, key=lambda item: (item.id != spec.focus_id, item.id)))
    markers = "".join(
        _marker(claim_type, color)
        for claim_type, color in sorted(_EDGE_COLOR.items())
    )
    edges = "".join(_edge_svg(edge, nodes) for edge in ordered_edges)
    node_markup = "".join(_node_svg(node) for node in ordered_nodes)
    title_id = f"atlas-title-{spec.spec_sha256[:12]}"
    desc_id = f"atlas-desc-{spec.spec_sha256[:12]}"
    svg = "".join(
        (
            (
                f'<svg xmlns="http://www.w3.org/2000/svg" '
                f'width="{spec.width}" height="{spec.height}" '
                f'viewBox="0 0 {spec.width} {spec.height}" role="img" '
                f'aria-labelledby="{title_id} {desc_id}">'
            ),
            f'<title id="{title_id}">{escape(spec.view.replace("_", " ").title())}</title>',
            f'<desc id="{desc_id}">{escape(spec.accessible_description)}</desc>',
            (
                "<style>"
                ".node-label{font:600 14px ui-sans-serif,system-ui,sans-serif;fill:#202326}"
                ".node-meta{font:10px ui-sans-serif,system-ui,sans-serif;fill:#686E73}"
                ".edge-label{font:10px ui-sans-serif,system-ui,sans-serif;fill:#555D63;"
                "paint-order:stroke;stroke:#FCFCFA;stroke-width:4px;stroke-linejoin:round}"
                "</style>"
            ),
            f"<defs>{markers}</defs>",
            f'<rect width="{spec.width}" height="{spec.height}" fill="#FCFCFA"/>',
            f'<g id="edges">{edges}</g>',
            f'<g id="nodes">{node_markup}</g>',
            "</svg>",
        )
    )
    svg_bytes = svg.encode("utf-8")
    evidence_ids = tuple(
        sorted(
            {
                evidence_id
                for item in (*ordered_nodes, *ordered_edges)
                for evidence_id in item.evidence_ids
            }
        )
    )
    manifest = AtlasGraphManifest(
        atlas_id=spec.atlas_id,
        view=spec.view,
        focus_id=spec.focus_id,
        spec_sha256=spec.spec_sha256,
        node_ids=tuple(node.id for node in ordered_nodes),
        edge_ids=tuple(edge.id for edge in ordered_edges),
        evidence_ids=evidence_ids,
    )
    return RenderedAtlas(
        svg_bytes=svg_bytes,
        content_sha256=hashlib.sha256(svg_bytes).hexdigest(),
        manifest=manifest,
    )


__all__ = [
    "AtlasGraphManifest",
    "RenderedAtlas",
    "render_svg",
]
