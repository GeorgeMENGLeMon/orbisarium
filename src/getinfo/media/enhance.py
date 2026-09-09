from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps


@dataclass(frozen=True)
class EnhancedAsset:
    source_path: str
    storage_path: str
    method: str
    scale: int
    source_width: int
    source_height: int
    width: int
    height: int
    content_sha256: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe_enhance_image(
    input_path: Path,
    output_path: Path,
    *,
    scale: int = 3,
    sharpness: float = 1.22,
    contrast: float = 1.06,
    color: float = 1.03,
) -> EnhancedAsset:
    """Create a conservative non-generative enhancement.

    This is intended for evidence images such as video thumbnails, screenshots, and blog cards.
    It deliberately avoids generative redraws so text, people, logos, and slide content are not
    hallucinated.
    """

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(input_path) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
        source_width, source_height = image.size
        target_size = (source_width * scale, source_height * scale)
        image = image.resize(target_size, Image.Resampling.LANCZOS)
        image = image.filter(ImageFilter.SMOOTH_MORE)
        image = ImageEnhance.Contrast(image).enhance(contrast)
        image = ImageEnhance.Color(image).enhance(color)
        image = ImageEnhance.Sharpness(image).enhance(sharpness)
        image = image.filter(ImageFilter.UnsharpMask(radius=1.2, percent=95, threshold=4))
        image.save(output_path, quality=94, optimize=True)

    with Image.open(output_path) as enhanced:
        width, height = enhanced.size

    return EnhancedAsset(
        source_path=str(input_path),
        storage_path=str(output_path),
        method="safe_pillow_lanczos_unsharp_v1",
        scale=scale,
        source_width=source_width,
        source_height=source_height,
        width=width,
        height=height,
        content_sha256=_sha256(output_path),
    )
