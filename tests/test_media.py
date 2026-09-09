from __future__ import annotations

from getinfo.media.common import slug_from_url
from getinfo.media.enhance import safe_enhance_image
from getinfo.media.metadata import extract_metadata
from getinfo.media.youtube import extract_youtube_video_id, thumbnail_candidates


def test_extract_metadata_prefers_open_graph_fields() -> None:
    html = """
    <html>
      <head>
        <title>Fallback Title</title>
        <meta property="og:title" content="OG Title">
        <meta property="og:description" content="OG Description">
        <meta property="og:image" content="https://example.com/card.jpg">
      </head>
    </html>
    """

    metadata = extract_metadata(html)

    assert metadata == {
        "title": "OG Title",
        "description": "OG Description",
        "image_url": "https://example.com/card.jpg",
    }


def test_extract_metadata_falls_back_to_title_tag() -> None:
    metadata = extract_metadata("<html><head><title>Plain Page</title></head></html>")

    assert metadata["title"] == "Plain Page"
    assert metadata["description"] is None
    assert metadata["image_url"] is None


def test_slug_from_url_is_filesystem_safe() -> None:
    assert (
        slug_from_url("https://www.anthropic.com/research/glasswing-initial-update?xs=1")
        == "anthropic.com-research-glasswing-initial-update"
    )


def test_extract_youtube_video_id_from_common_urls() -> None:
    assert extract_youtube_video_id("https://www.youtube.com/watch?v=TDPqt7ONUCY") == "TDPqt7ONUCY"
    assert extract_youtube_video_id("https://youtu.be/TDPqt7ONUCY") == "TDPqt7ONUCY"
    assert extract_youtube_video_id("https://www.youtube.com/shorts/TDPqt7ONUCY") == "TDPqt7ONUCY"
    assert extract_youtube_video_id("https://www.youtube.com/embed/TDPqt7ONUCY") == "TDPqt7ONUCY"


def test_youtube_thumbnail_candidates_use_stable_url_shape() -> None:
    candidates = thumbnail_candidates("TDPqt7ONUCY")

    assert candidates[0] == "https://i.ytimg.com/vi/TDPqt7ONUCY/maxresdefault.jpg"
    assert candidates[-1] == "https://i.ytimg.com/vi/TDPqt7ONUCY/default.jpg"


def test_safe_enhance_image_scales_without_redraw(tmp_path) -> None:
    from PIL import Image

    source = tmp_path / "source.jpg"
    out = tmp_path / "enhanced.jpg"
    Image.new("RGB", (16, 9), (40, 80, 120)).save(source)

    result = safe_enhance_image(source, out, scale=2)

    assert out.exists()
    assert result.method == "safe_pillow_lanczos_unsharp_v1"
    assert result.source_width == 16
    assert result.source_height == 9
    assert result.width == 32
    assert result.height == 18
