from __future__ import annotations

import hashlib
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

from getinfo.media.common import DEFAULT_USER_AGENT, slug_from_url


@dataclass(frozen=True)
class DownloadedAsset:
    source_url: str
    storage_path: str
    content_sha256: str
    content_type: str
    size_bytes: int
    width: int | None
    height: int | None
    image_format: str | None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _extension_for_type(content_type: str) -> str:
    content_type = content_type.lower()
    if "png" in content_type:
        return ".png"
    if "jpeg" in content_type or "jpg" in content_type:
        return ".jpg"
    if "webp" in content_type:
        return ".webp"
    if "gif" in content_type:
        return ".gif"
    return ".bin"


def _probe_image(path: Path) -> tuple[int | None, int | None, str | None]:
    try:
        from PIL import Image
    except Exception:
        return None, None, None

    try:
        with Image.open(path) as image:
            return image.width, image.height, image.format
    except Exception:
        return None, None, None


def download_asset(url: str, out_dir: Path, *, stem: str | None = None, timeout: float = 25) -> DownloadedAsset:
    out_dir.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        content_type = response.headers.get("content-type", "")
        body = response.read()

    digest = hashlib.sha256(body).hexdigest()
    filename_stem = stem or slug_from_url(url)
    path = out_dir / f"{filename_stem}-{digest[:16]}{_extension_for_type(content_type)}"
    path.write_bytes(body)
    width, height, image_format = _probe_image(path)
    return DownloadedAsset(
        source_url=url,
        storage_path=str(path),
        content_sha256=digest,
        content_type=content_type,
        size_bytes=len(body),
        width=width,
        height=height,
        image_format=image_format,
    )
