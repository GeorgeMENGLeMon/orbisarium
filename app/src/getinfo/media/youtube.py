from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

from getinfo.media.common import DEFAULT_USER_AGENT
from getinfo.media.downloader import DownloadedAsset, download_asset


@dataclass(frozen=True)
class YouTubeMetadata:
    url: str
    video_id: str
    title: str | None
    author_name: str | None
    author_url: str | None
    thumbnail_url: str
    thumbnail_width: int | None
    thumbnail_height: int | None
    fetch_method: str
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def extract_youtube_video_id(url: str) -> str | None:
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower().replace("www.", "")
    if host in {"youtu.be"}:
        return parsed.path.strip("/").split("/")[0] or None
    if host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        if parsed.path == "/watch":
            values = urllib.parse.parse_qs(parsed.query).get("v", [])
            return values[0] if values else None
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 2 and parts[0] in {"embed", "shorts", "live"}:
            return parts[1]
    return None


def canonical_youtube_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def thumbnail_candidates(video_id: str) -> list[str]:
    return [
        f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg",
        f"https://i.ytimg.com/vi/{video_id}/sddefault.jpg",
        f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
        f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg",
        f"https://i.ytimg.com/vi/{video_id}/default.jpg",
    ]


def fetch_youtube_oembed(url: str, timeout: float = 20) -> dict[str, object]:
    endpoint = "https://www.youtube.com/oembed?" + urllib.parse.urlencode(
        {"url": url, "format": "json"}
    )
    request = urllib.request.Request(endpoint, headers={"User-Agent": DEFAULT_USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_youtube_metadata(url: str, timeout: float = 20) -> YouTubeMetadata:
    video_id = extract_youtube_video_id(url)
    if not video_id:
        return YouTubeMetadata(
            url=url,
            video_id="",
            title=None,
            author_name=None,
            author_url=None,
            thumbnail_url="",
            thumbnail_width=None,
            thumbnail_height=None,
            fetch_method="none",
            error="Could not extract YouTube video id",
        )

    canonical_url = canonical_youtube_url(video_id)
    try:
        data = fetch_youtube_oembed(canonical_url, timeout=timeout)
        thumbnail_url = str(data.get("thumbnail_url") or thumbnail_candidates(video_id)[0])
        return YouTubeMetadata(
            url=canonical_url,
            video_id=video_id,
            title=str(data["title"]) if data.get("title") else None,
            author_name=str(data["author_name"]) if data.get("author_name") else None,
            author_url=str(data["author_url"]) if data.get("author_url") else None,
            thumbnail_url=thumbnail_url,
            thumbnail_width=int(data["thumbnail_width"]) if data.get("thumbnail_width") else None,
            thumbnail_height=int(data["thumbnail_height"]) if data.get("thumbnail_height") else None,
            fetch_method="youtube_oembed",
        )
    except Exception as exc:
        return YouTubeMetadata(
            url=canonical_url,
            video_id=video_id,
            title=None,
            author_name=None,
            author_url=None,
            thumbnail_url=thumbnail_candidates(video_id)[0],
            thumbnail_width=None,
            thumbnail_height=None,
            fetch_method="thumbnail_url_rule",
            error=f"{type(exc).__name__}: {exc}",
        )


def download_best_youtube_thumbnail(
    video_id: str,
    out_dir: Path,
    *,
    min_width: int = 320,
    timeout: float = 20,
) -> DownloadedAsset:
    """Download the highest valid YouTube thumbnail from stable URL candidates."""

    last_error: Exception | None = None
    for url in thumbnail_candidates(video_id):
        try:
            asset = download_asset(
                url,
                out_dir,
                stem=f"youtube-{video_id}-thumbnail",
                timeout=timeout,
            )
            if asset.width and asset.width >= min_width:
                return asset
        except Exception as exc:
            last_error = exc
            continue
    if last_error:
        raise last_error
    raise RuntimeError(f"No valid YouTube thumbnail found for {video_id}")
