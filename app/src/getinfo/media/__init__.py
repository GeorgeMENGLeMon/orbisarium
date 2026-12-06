"""Optional media facilities; importing public HTML collection needs no Pillow."""
from importlib import import_module

_EXPORTS = {
    "downloader": ("DownloadedAsset", "download_asset"),
    "enhance": ("EnhancedAsset", "safe_enhance_image"),
    "metadata": ("PageMetadata", "fetch_page_metadata"),
    "screenshot": ("ScreenshotResult", "capture_chrome_screenshot"),
    "youtube": ("YouTubeMetadata", "download_best_youtube_thumbnail", "fetch_youtube_metadata"),
}


def __getattr__(name):
    for module, names in _EXPORTS.items():
        if name in names:
            value = getattr(import_module(f"{__name__}.{module}"), name)
            globals()[name] = value
            return value
    raise AttributeError(name)

__all__ = [
    "DownloadedAsset",
    "EnhancedAsset",
    "PageMetadata",
    "ScreenshotResult",
    "YouTubeMetadata",
    "capture_chrome_screenshot",
    "download_best_youtube_thumbnail",
    "download_asset",
    "fetch_page_metadata",
    "fetch_youtube_metadata",
    "safe_enhance_image",
]
