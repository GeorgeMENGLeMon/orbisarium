from __future__ import annotations

import http.client
import subprocess
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path

from getinfo.media.common import DEFAULT_USER_AGENT


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: list[dict[str, str]] = []
        self.title_parts: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "title":
            self._in_title = True
            return
        if tag.lower() != "meta":
            return
        values = {key.lower(): value for key, value in attrs if key and value}
        self.meta.append(values)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data.strip())


@dataclass(frozen=True)
class PageMetadata:
    url: str
    final_url: str
    status_code: int
    content_type: str
    html_path: str | None
    title: str | None
    description: str | None
    image_url: str | None
    fetch_method: str
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def extract_metadata(html: str) -> dict[str, str | None]:
    parser = _MetaParser()
    parser.feed(html[:750_000])

    def pick(*keys: str) -> str | None:
        for key in keys:
            for item in parser.meta:
                if item.get("property") == key or item.get("name") == key:
                    content = item.get("content")
                    if content:
                        return content.strip()
        return None

    title = pick("og:title", "twitter:title") or " ".join(parser.title_parts).strip() or None
    return {
        "title": title,
        "description": pick("og:description", "twitter:description", "description"),
        "image_url": pick("og:image", "twitter:image", "twitter:image:src"),
    }


def _fetch_with_urllib(url: str, timeout: float) -> tuple[int, str, str, bytes]:
    request = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        status = getattr(response, "status", 200)
        final_url = response.geturl()
        content_type = response.headers.get("content-type", "")
        return status, final_url, content_type, response.read()


def _fetch_with_curl(url: str, timeout: float) -> tuple[int, str, str, bytes]:
    process = subprocess.run(
        [
            "curl",
            "-L",
            "--compressed",
            "--retry",
            "2",
            "--max-time",
            str(int(timeout)),
            "-A",
            DEFAULT_USER_AGENT,
            "-w",
            "\n__GETINFO_STATUS__:%{http_code}\n__GETINFO_FINAL__:%{url_effective}\n__GETINFO_TYPE__:%{content_type}\n",
            url,
        ],
        check=False,
        capture_output=True,
    )
    blob = process.stdout
    marker = b"\n__GETINFO_STATUS__:"
    if marker not in blob:
        raise RuntimeError(process.stderr.decode("utf-8", errors="ignore")[:500])
    body, trailer = blob.rsplit(marker, 1)
    trailer_text = trailer.decode("utf-8", errors="ignore")
    lines = dict(
        line.split(":", 1)
        for line in trailer_text.splitlines()
        if line.startswith(("__GETINFO_FINAL__", "__GETINFO_TYPE__"))
    )
    status_text = trailer_text.splitlines()[0].strip()
    return (
        int(status_text or 0),
        lines.get("__GETINFO_FINAL__", url),
        lines.get("__GETINFO_TYPE__", ""),
        body,
    )


def fetch_page_metadata(
    url: str,
    out_dir: Path,
    *,
    timeout: float = 25,
    save_html: bool = True,
    prefer_curl_fallback: bool = True,
) -> PageMetadata:
    out_dir.mkdir(parents=True, exist_ok=True)
    error: str | None = None
    method = "urllib"
    try:
        status, final_url, content_type, body = _fetch_with_urllib(url, timeout)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, http.client.IncompleteRead) as exc:
        error = f"{type(exc).__name__}: {exc}"
        if not prefer_curl_fallback:
            return PageMetadata(url, url, 0, "", None, None, None, None, method, error)
        method = "curl"
        try:
            status, final_url, content_type, body = _fetch_with_curl(url, timeout)
        except Exception as curl_exc:  # pragma: no cover - platform/network dependent
            return PageMetadata(
                url,
                url,
                0,
                "",
                None,
                None,
                None,
                None,
                method,
                f"{error}; curl fallback failed: {type(curl_exc).__name__}: {curl_exc}",
            )

    html_path: Path | None = None
    html = body.decode("utf-8", errors="ignore")
    if save_html:
        from getinfo.media.common import slug_from_url

        html_path = out_dir / f"{slug_from_url(final_url)}.html"
        html_path.write_bytes(body)
    metadata = extract_metadata(html)
    return PageMetadata(
        url=url,
        final_url=final_url,
        status_code=status,
        content_type=content_type,
        html_path=str(html_path) if html_path else None,
        title=metadata["title"],
        description=metadata["description"],
        image_url=metadata["image_url"],
        fetch_method=method,
        error=error,
    )
