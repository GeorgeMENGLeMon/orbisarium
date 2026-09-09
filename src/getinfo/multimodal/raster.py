from __future__ import annotations

from io import BytesIO
from threading import RLock

from PIL import Image, ImageFile


MAX_RASTER_DIMENSION = 4096
_FORMAT_BY_MEDIA_TYPE = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/webp": "WEBP",
}
_DECODER_LOCK = RLock()


def decode_raster_dimensions(
    content: bytes,
    media_type: str,
) -> tuple[int, int]:
    expected_format = _FORMAT_BY_MEDIA_TYPE.get(media_type)
    if expected_format is None:
        raise ValueError(f"unsupported raster media type: {media_type}")
    if not content:
        raise ValueError("raster image is empty")

    with _DECODER_LOCK:
        previous_truncated_setting = ImageFile.LOAD_TRUNCATED_IMAGES
        ImageFile.LOAD_TRUNCATED_IMAGES = False
        try:
            with Image.open(BytesIO(content)) as image:
                if image.format != expected_format:
                    raise ValueError("raster decoder format differs from media type")
                width, height = image.size
                _validate_dimensions(width, height)
                image.verify()

            with Image.open(BytesIO(content)) as decoded:
                if decoded.format != expected_format or decoded.size != (
                    width,
                    height,
                ):
                    raise ValueError("raster decode metadata changed between passes")
                frame_count = int(getattr(decoded, "n_frames", 1))
                if frame_count <= 0:
                    raise ValueError("raster image contains no decodable frames")
                for frame_index in range(frame_count):
                    decoded.seek(frame_index)
                    decoded.load()
        except Exception as exc:
            raise ValueError(
                "raster image failed deterministic full decode"
            ) from exc
        finally:
            ImageFile.LOAD_TRUNCATED_IMAGES = previous_truncated_setting
    return width, height


def _validate_dimensions(width: int, height: int) -> None:
    if (
        width <= 0
        or height <= 0
        or width > MAX_RASTER_DIMENSION
        or height > MAX_RASTER_DIMENSION
    ):
        raise ValueError("raster image dimensions are outside the bounded policy")


__all__ = [
    "MAX_RASTER_DIMENSION",
    "decode_raster_dimensions",
]
