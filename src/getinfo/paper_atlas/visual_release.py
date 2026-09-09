"""Browser-observed release receipts for Paper Atlas SVG projections."""

from __future__ import annotations

import hashlib
import io
import json
import math
from typing import Self

from PIL import Image, ImageChops
from pydantic import BaseModel, ConfigDict, Field, model_validator

from getinfo.multimodal.capture import ChromiumCaptureBackend
from getinfo.paper_atlas.svg_renderer import (
    VISUAL_FONT_CONTRACT,
    RenderedAtlas,
    render_svg,
)
from getinfo.paper_atlas.visual_spec import PaperAtlasVisualSpec


def _canonical_sha256(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


class SvgTextBox(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: str
    owner_id: str = Field(min_length=1)
    x: float
    y: float
    width: float = Field(ge=0.0)
    height: float = Field(ge=0.0)

    @model_validator(mode="after")
    def require_finite_geometry(self) -> Self:
        if self.kind not in {"node", "edge"}:
            raise ValueError("SVG text box has an unsupported owner kind")
        if not all(
            math.isfinite(value)
            for value in (self.x, self.y, self.width, self.height)
        ):
            raise ValueError("SVG text box geometry must be finite")
        return self


class VisualReleaseReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    spec_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    capture_a_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    capture_b_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    changed_pixel_ratio: float = Field(ge=0.0, le=1.0)
    browser_version: str = Field(min_length=1)
    font_contract: str = Field(min_length=1)
    text_boxes: tuple[SvgTextBox, ...]
    text_boxes_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    baseline_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    release_sha256: str = ""

    @model_validator(mode="after")
    def verify_release_hashes(self) -> Self:
        box_hash = _canonical_sha256(
            [item.model_dump(mode="json") for item in self.text_boxes]
        )
        if box_hash != self.text_boxes_sha256:
            raise ValueError("visual release text-box hash is invalid")
        payload = self.model_dump(
            mode="json",
            exclude={"release_sha256"},
        )
        expected = _canonical_sha256(payload)
        if self.release_sha256 and self.release_sha256 != expected:
            raise ValueError("visual release receipt hash is invalid")
        if not self.release_sha256:
            object.__setattr__(self, "release_sha256", expected)
        return self


class VisualReleaseBaseline(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    spec_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    png_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    browser_version: str = Field(min_length=1)
    font_contract: str = Field(min_length=1)
    text_boxes_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    baseline_sha256: str = ""

    @model_validator(mode="after")
    def verify_baseline_hash(self) -> Self:
        expected = _canonical_sha256(
            self.model_dump(mode="json", exclude={"baseline_sha256"})
        )
        if self.baseline_sha256 and self.baseline_sha256 != expected:
            raise ValueError("visual release baseline hash is invalid")
        if not self.baseline_sha256:
            object.__setattr__(self, "baseline_sha256", expected)
        return self

    @classmethod
    def from_receipt(
        cls,
        receipt: VisualReleaseReceipt,
    ) -> "VisualReleaseBaseline":
        return cls(
            spec_sha256=receipt.spec_sha256,
            content_sha256=receipt.content_sha256,
            png_sha256=receipt.capture_a_sha256,
            browser_version=receipt.browser_version,
            font_contract=receipt.font_contract,
            text_boxes_sha256=receipt.text_boxes_sha256,
        )


def _changed_pixel_ratio(left: bytes, right: bytes) -> float:
    with Image.open(io.BytesIO(left)) as left_image, Image.open(
        io.BytesIO(right)
    ) as right_image:
        left_rgba = left_image.convert("RGBA")
        right_rgba = right_image.convert("RGBA")
        if left_rgba.size != right_rgba.size:
            raise ValueError("visual release captures have different dimensions")
        difference = ImageChops.difference(left_rgba, right_rgba)
        changed = sum(
            1
            for pixel in difference.get_flattened_data()
            if any(channel != 0 for channel in pixel)
        )
        return changed / (left_rgba.width * left_rgba.height)


def _validate_text_boxes(
    spec: PaperAtlasVisualSpec,
    text_boxes: tuple[SvgTextBox, ...],
) -> None:
    keyed = {(item.kind, item.owner_id): item for item in text_boxes}
    if len(keyed) != len(text_boxes):
        raise ValueError("visual release has duplicate text-box owners")
    expected = {
        *(("node", node.id) for node in spec.nodes),
        *(("edge", edge.id) for edge in spec.edges),
    }
    if set(keyed) != expected:
        raise ValueError("visual release text boxes do not match graph records")
    tolerance = 1.0
    for node in spec.nodes:
        box = keyed[("node", node.id)]
        left = node.x - node.width / 2
        right = node.x + node.width / 2
        top = node.y - node.height / 2
        bottom = node.y + node.height / 2
        if (
            box.x < left - tolerance
            or box.y < top - tolerance
            or box.x + box.width > right + tolerance
            or box.y + box.height > bottom + tolerance
            or box.width > node.label_width + tolerance
            or box.height > node.label_height + tolerance
        ):
            raise ValueError(
                f"browser-observed node label exceeds its contract: {node.id}"
            )
    for edge in spec.edges:
        box = keyed[("edge", edge.id)]
        label_left = edge.label_x - edge.label_width / 2
        label_right = edge.label_x + edge.label_width / 2
        label_top = edge.label_y - edge.label_height / 2
        label_bottom = edge.label_y + edge.label_height / 2
        if (
            box.x < label_left - tolerance
            or box.y < label_top - tolerance
            or box.x + box.width > label_right + tolerance
            or box.y + box.height > label_bottom + tolerance
        ):
            raise ValueError(
                f"browser-observed edge label exceeds its contract: {edge.id}"
            )


def _validate_baseline(
    receipt: VisualReleaseReceipt,
    baseline: VisualReleaseBaseline,
) -> None:
    observed = (
        receipt.spec_sha256,
        receipt.content_sha256,
        receipt.capture_a_sha256,
        receipt.browser_version,
        receipt.font_contract,
        receipt.text_boxes_sha256,
    )
    expected = (
        baseline.spec_sha256,
        baseline.content_sha256,
        baseline.png_sha256,
        baseline.browser_version,
        baseline.font_contract,
        baseline.text_boxes_sha256,
    )
    if observed != expected:
        raise ValueError("visual release differs from its pinned baseline")


def inspect_visual_release(
    *,
    spec: PaperAtlasVisualSpec,
    rendered: RenderedAtlas,
    baseline: VisualReleaseBaseline | None = None,
    backend: ChromiumCaptureBackend | None = None,
) -> VisualReleaseReceipt:
    """Create a fail-closed, browser-observed release receipt."""

    canonical_spec = PaperAtlasVisualSpec.model_validate(
        spec.model_dump(mode="python")
    )
    canonical_rendered = render_svg(canonical_spec)
    if rendered != canonical_rendered:
        raise ValueError("visual release did not receive canonical renderer output")
    first_backend = backend or ChromiumCaptureBackend()
    second_backend = ChromiumCaptureBackend(executable=first_backend.executable)
    first_png = first_backend.capture_exact(
        content=rendered.svg_bytes,
        media_type="image/svg+xml",
        width=spec.width,
        height=spec.height,
        use_cache=False,
    )
    second_png = second_backend.capture_exact(
        content=rendered.svg_bytes,
        media_type="image/svg+xml",
        width=spec.width,
        height=spec.height,
        use_cache=False,
    )
    changed_ratio = _changed_pixel_ratio(first_png, second_png)
    if changed_ratio != 0.0:
        raise ValueError("independent visual release captures are not deterministic")
    raw_boxes = second_backend.inspect_svg_text_bounds(
        content=rendered.svg_bytes,
        width=spec.width,
        height=spec.height,
    )
    text_boxes = tuple(
        sorted(
            (SvgTextBox.model_validate(item) for item in raw_boxes),
            key=lambda item: (item.kind, item.owner_id),
        )
    )
    _validate_text_boxes(spec, text_boxes)
    text_boxes_sha256 = _canonical_sha256(
        [item.model_dump(mode="json") for item in text_boxes]
    )
    receipt = VisualReleaseReceipt(
        spec_sha256=spec.spec_sha256,
        content_sha256=rendered.content_sha256,
        capture_a_sha256=hashlib.sha256(first_png).hexdigest(),
        capture_b_sha256=hashlib.sha256(second_png).hexdigest(),
        changed_pixel_ratio=changed_ratio,
        browser_version=first_backend.version(refresh=True),
        font_contract=VISUAL_FONT_CONTRACT,
        text_boxes=text_boxes,
        text_boxes_sha256=text_boxes_sha256,
        baseline_sha256=baseline.baseline_sha256 if baseline is not None else None,
    )
    if baseline is not None:
        _validate_baseline(receipt, baseline)
    return receipt


__all__ = [
    "SvgTextBox",
    "VisualReleaseBaseline",
    "VisualReleaseReceipt",
    "inspect_visual_release",
]
