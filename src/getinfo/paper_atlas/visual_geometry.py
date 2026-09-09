"""Deterministic, fail-closed geometry for Paper Atlas visual projections."""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Sequence


@dataclass(frozen=True)
class LabelLayout:
    lines: tuple[str, ...]
    width: float
    height: float
    line_height: float = 17.0


@dataclass(frozen=True)
class NodeBox:
    id: str
    x: float
    y: float
    width: float
    height: float

    @property
    def left(self) -> float:
        return self.x - self.width / 2

    @property
    def right(self) -> float:
        return self.x + self.width / 2

    @property
    def top(self) -> float:
        return self.y - self.height / 2

    @property
    def bottom(self) -> float:
        return self.y + self.height / 2


@dataclass(frozen=True)
class RouteSeed:
    id: str
    source_id: str
    target_id: str
    label: str


@dataclass(frozen=True)
class EdgeRoute:
    source_id: str
    target_id: str
    points: tuple[tuple[float, float], ...]
    label_x: float
    label_y: float
    label_width: float
    label_height: float


def _glyph_width(char: str, font_size: float) -> float:
    if unicodedata.combining(char):
        return 0.0
    if char.isspace():
        return font_size * 0.34
    east_asian = unicodedata.east_asian_width(char)
    if east_asian in {"W", "F"}:
        return font_size
    if char in "MW@#%&":
        return font_size
    if char.isupper():
        return font_size * 0.8
    if char.isdigit():
        return font_size * 0.68
    if unicodedata.category(char).startswith("P"):
        return font_size * 0.52
    return font_size * 0.7


def _line_width(value: str, font_size: float) -> float:
    return sum(_glyph_width(char, font_size) for char in value)


def measure_label(
    label: str,
    *,
    max_width: float,
    font_size: float = 14.0,
    max_lines: int = 3,
) -> LabelLayout:
    """Conservatively wrap Unicode text without relying on code-point counts."""

    normalized = " ".join(unicodedata.normalize("NFC", label).split()) or "Untitled"
    if max_width <= 0 or max_lines <= 0:
        raise ValueError("text bounds must be positive")
    lines: list[str] = []
    current = ""
    for token in normalized.split(" "):
        parts = [token]
        while parts:
            part = parts.pop(0)
            proposed = part if not current else f"{current} {part}"
            if _line_width(proposed, font_size) <= max_width:
                current = proposed
                continue
            if current:
                lines.append(current)
                current = ""
                if len(lines) == max_lines:
                    break
                parts.insert(0, part)
                continue
            chunk = ""
            remainder = ""
            for index, char in enumerate(part):
                candidate = chunk + char
                if chunk and _line_width(candidate, font_size) > max_width:
                    remainder = part[index:]
                    break
                chunk = candidate
            lines.append(chunk)
            if len(lines) == max_lines:
                break
            if remainder:
                parts.insert(0, remainder)
        if len(lines) == max_lines:
            break
    if current and len(lines) < max_lines:
        lines.append(current)
    if not lines:
        lines.append("Untitled")
    if len(lines) == max_lines and (
        current or normalized not in " ".join(lines)
    ):
        ellipsis = "…"
        last = lines[-1]
        while last and _line_width(last + ellipsis, font_size) > max_width:
            last = last[:-1]
        lines[-1] = (last or ellipsis) + ellipsis
    width = max(_line_width(line, font_size) for line in lines)
    return LabelLayout(tuple(lines), round(width, 3), round(len(lines) * 17.0, 3))


def layout_nodes(
    node_ids: Sequence[str],
    *,
    focus_id: str,
    width: float,
    height: float,
) -> dict[str, tuple[float, float]]:
    """Lay out at most twelve one-hop neighbours around the focus without overlap."""

    others = sorted(item for item in node_ids if item != focus_id)
    if len(others) > 12:
        raise ValueError("visual projection is too dense for collision-free layout")
    positions = {focus_id: (round(width / 2, 3), round(height / 2, 3))}
    if not others:
        return positions
    radius_x = min(width * 0.36, 430.0)
    radius_y = min(height * 0.375, 270.0)
    for index, node_id in enumerate(others):
        angle = -math.pi / 2 + (2 * math.pi * index / len(others))
        positions[node_id] = (
            round(width / 2 + radius_x * math.cos(angle), 3),
            round(height / 2 + radius_y * math.sin(angle), 3),
        )
    return positions


def _boundary_point_toward(
    source: NodeBox,
    destination: tuple[float, float],
) -> tuple[float, float]:
    """Return the exact rectangle-boundary point facing a destination."""

    dx = destination[0] - source.x
    dy = destination[1] - source.y
    distance = math.hypot(dx, dy)
    if distance == 0:
        raise ValueError(f"edge endpoints overlap: {source.id}")
    scale = min(
        source.width / (2 * abs(dx)) if dx else math.inf,
        source.height / (2 * abs(dy)) if dy else math.inf,
    )
    return (
        source.x + dx * scale,
        source.y + dy * scale,
    )


def route_edges(
    edges: Sequence[RouteSeed],
    nodes: Sequence[NodeBox],
    *,
    width: float,
    height: float,
) -> dict[str, EdgeRoute]:
    """Assign deterministic lanes to parallel edges and reserve measured label boxes."""

    by_id = {node.id: node for node in nodes}
    groups: dict[tuple[str, str], list[RouteSeed]] = {}
    for edge in edges:
        key = tuple(sorted((edge.source_id, edge.target_id)))
        groups.setdefault(key, []).append(edge)
    routes: dict[str, EdgeRoute] = {}
    for group in groups.values():
        ordered = sorted(group, key=lambda item: item.id)
        if len(ordered) > 6:
            raise ValueError(
                "parallel visual relations exceed the collision-free lane policy"
            )
        for index, edge in enumerate(ordered):
            source = by_id[edge.source_id]
            target = by_id[edge.target_id]
            dx = target.x - source.x
            dy = target.y - source.y
            distance = math.hypot(dx, dy)
            if distance == 0:
                raise ValueError(f"edge endpoints overlap: {source.id}")
            ux, uy = dx / distance, dy / distance
            lane = index - (len(ordered) - 1) / 2
            offset = lane * 22.0
            px, py = -uy * offset, ux * offset
            midpoint_x = (source.x + target.x) / 2 + px
            midpoint_y = (source.y + target.y) / 2 + py
            sx, sy = _boundary_point_toward(
                source,
                (midpoint_x, midpoint_y),
            )
            tx, ty = _boundary_point_toward(
                target,
                (midpoint_x, midpoint_y),
            )
            points = ((round(sx, 3), round(sy, 3)),)
            if offset:
                points += ((round(midpoint_x, 3), round(midpoint_y, 3)),)
            points += ((round(tx, 3), round(ty, 3)),)
            label = measure_label(edge.label.replace("_", " "), max_width=150.0, font_size=10.0)
            # Dense radial views need more circumference; parallel relations
            # additionally stagger labels along the route instead of stacking
            # wide labels on adjacent lanes.
            if len(ordered) > 1:
                label_progress = 0.5 + lane * 0.12
            else:
                label_progress = 0.62 if len(edges) >= 8 else 0.5
            label_x = sx + (tx - sx) * label_progress
            label_y = sy + (ty - sy) * label_progress
            if len(ordered) > 1:
                normal_x, normal_y = -uy, ux
                group_half_span = (len(ordered) - 1) * 11.0
                projected_half_extent = (
                    abs(normal_x) * (label.width + 8.0) / 2
                    + abs(normal_y) * (label.height + 4.0) / 2
                )
                side = -1.0 if index % 2 == 0 else 1.0
                desired_normal_offset = side * (
                    group_half_span + projected_half_extent + 8.0
                )
                centerline_x = source.x + (target.x - source.x) * label_progress
                centerline_y = source.y + (target.y - source.y) * label_progress
                label_x = centerline_x + normal_x * desired_normal_offset
                label_y = centerline_y + normal_y * desired_normal_offset
            routes[edge.id] = EdgeRoute(
                source_id=edge.source_id,
                target_id=edge.target_id,
                points=points,
                label_x=round(label_x, 3),
                label_y=round(label_y, 3),
                label_width=label.width + 8.0,
                label_height=label.height + 4.0,
            )
    validate_geometry(nodes, routes, width=width, height=height)
    return routes


def _overlap(left: NodeBox, right: NodeBox) -> bool:
    return not (
        left.right <= right.left
        or right.right <= left.left
        or left.bottom <= right.top
        or right.bottom <= left.top
    )


def _segment_hits_box(
    start: tuple[float, float], end: tuple[float, float], box: NodeBox) -> bool:
    x1, y1 = start
    x2, y2 = end
    dx, dy = x2 - x1, y2 - y1
    p = (-dx, dx, -dy, dy)
    q = (x1 - box.left, box.right - x1, y1 - box.top, box.bottom - y1)
    lower, upper = 0.0, 1.0
    for numerator, denominator in zip(q, p, strict=True):
        if denominator == 0:
            if numerator < 0:
                return False
            continue
        ratio = numerator / denominator
        if denominator < 0:
            lower = max(lower, ratio)
        else:
            upper = min(upper, ratio)
    return lower <= upper and upper >= 0 and lower <= 1


def _label_box(edge_id: str, route: EdgeRoute) -> NodeBox:
    return NodeBox(
        id=f"edge-label:{edge_id}",
        x=route.label_x,
        y=route.label_y,
        width=route.label_width,
        height=route.label_height,
    )


def _point_is_on_boundary(
    point: tuple[float, float],
    box: NodeBox,
    *,
    tolerance: float = 0.02,
) -> bool:
    x, y = point
    within_x = box.left - tolerance <= x <= box.right + tolerance
    within_y = box.top - tolerance <= y <= box.bottom + tolerance
    on_vertical = (
        abs(x - box.left) <= tolerance or abs(x - box.right) <= tolerance
    )
    on_horizontal = (
        abs(y - box.top) <= tolerance or abs(y - box.bottom) <= tolerance
    )
    return (within_y and on_vertical) or (within_x and on_horizontal)


def _orientation(
    left: tuple[float, float],
    middle: tuple[float, float],
    right: tuple[float, float],
) -> float:
    return (
        (middle[1] - left[1]) * (right[0] - middle[0])
        - (middle[0] - left[0]) * (right[1] - middle[1])
    )


def _segments_intersect(
    left_start: tuple[float, float],
    left_end: tuple[float, float],
    right_start: tuple[float, float],
    right_end: tuple[float, float],
) -> bool:
    epsilon = 1e-7
    orientations = (
        _orientation(left_start, left_end, right_start),
        _orientation(left_start, left_end, right_end),
        _orientation(right_start, right_end, left_start),
        _orientation(right_start, right_end, left_end),
    )
    return (
        orientations[0] * orientations[1] < -epsilon
        and orientations[2] * orientations[3] < -epsilon
    )


def _segments(route: EdgeRoute) -> tuple[
    tuple[tuple[float, float], tuple[float, float]], ...
]:
    return tuple(zip(route.points, route.points[1:]))


def validate_geometry(
    nodes: Iterable[NodeBox],
    routes: dict[str, EdgeRoute],
    *,
    width: float,
    height: float,
) -> None:
    boxes = tuple(nodes)
    by_id = {node.id: node for node in boxes}
    if len(by_id) != len(boxes):
        raise ValueError("visual geometry contains duplicate node IDs")
    for node in boxes:
        if not all(math.isfinite(value) for value in (node.x, node.y, node.width, node.height)):
            raise ValueError(f"visual node has invalid geometry: {node.id}")
        if node.left < 0 or node.top < 0 or node.right > width or node.bottom > height:
            raise ValueError(f"visual node is outside the canvas: {node.id}")
    for index, node in enumerate(boxes):
        for other in boxes[index + 1 :]:
            if _overlap(node, other):
                raise ValueError(f"visual nodes overlap: {node.id}, {other.id}")
    label_boxes: dict[str, NodeBox] = {}
    for edge_id, route in routes.items():
        if (
            route.source_id not in by_id
            or route.target_id not in by_id
            or route.source_id == route.target_id
        ):
            raise ValueError(f"visual route has invalid endpoints: {edge_id}")
        if len(route.points) < 2:
            raise ValueError(f"visual route is incomplete: {edge_id}")
        if not _point_is_on_boundary(
            route.points[0],
            by_id[route.source_id],
        ):
            raise ValueError(
                f"visual route source endpoint is disconnected from its "
                f"node boundary: {edge_id}"
            )
        if not _point_is_on_boundary(
            route.points[-1],
            by_id[route.target_id],
        ):
            raise ValueError(
                f"visual route target endpoint is disconnected from its "
                f"node boundary: {edge_id}"
            )
        if not all(
            math.isfinite(value)
            for point in route.points
            for value in point
        ):
            raise ValueError(f"visual route has non-finite points: {edge_id}")
        if not all(
            0 <= x <= width and 0 <= y <= height
            for x, y in route.points
        ):
            raise ValueError(f"visual route is outside the canvas: {edge_id}")
        label_box = _label_box(edge_id, route)
        if (
            label_box.left < 0
            or label_box.top < 0
            or label_box.right > width
            or label_box.bottom > height
        ):
            raise ValueError(f"visual route label is outside the canvas: {edge_id}")
        for node in boxes:
            if node.id not in {route.source_id, route.target_id} and any(
                _segment_hits_box(start, end, node)
                for start, end in _segments(route)
            ):
                raise ValueError(
                    f"visual route intersects non-endpoint node: "
                    f"{edge_id}, {node.id}"
                )
            if _overlap(label_box, node):
                raise ValueError(
                    f"visual route label intersects node: {edge_id}, {node.id}"
                )
        label_boxes[edge_id] = label_box

    route_items = tuple(sorted(routes.items()))
    for index, (edge_id, route) in enumerate(route_items):
        for other_id, other in route_items[index + 1 :]:
            if _overlap(label_boxes[edge_id], label_boxes[other_id]):
                raise ValueError(
                    f"visual route labels overlap: {edge_id}, {other_id}"
                )
            for start, end in _segments(route):
                if _segment_hits_box(
                    start, end, label_boxes[other_id]
                ):
                    raise ValueError(
                        f"visual route intersects another label: "
                        f"{edge_id}, {other_id}"
                    )
            for start, end in _segments(other):
                if _segment_hits_box(
                    start, end, label_boxes[edge_id]
                ):
                    raise ValueError(
                        f"visual route intersects another label: "
                        f"{other_id}, {edge_id}"
                    )
            if {
                route.source_id,
                route.target_id,
            }.intersection({other.source_id, other.target_id}):
                continue
            if any(
                _segments_intersect(left_start, left_end, right_start, right_end)
                for left_start, left_end in _segments(route)
                for right_start, right_end in _segments(other)
            ):
                raise ValueError(
                    f"visual routes intersect: {edge_id}, {other_id}"
                )


__all__ = [
    "EdgeRoute",
    "LabelLayout",
    "NodeBox",
    "RouteSeed",
    "layout_nodes",
    "measure_label",
    "route_edges",
    "validate_geometry",
]
