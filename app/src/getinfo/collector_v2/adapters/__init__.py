"""Compliant deterministic Collector V2 adapters (RSS/Atom, arXiv, GitHub Releases, OpenAlex).

All adapters accept an injectable `fetcher` so deterministic zero-network unit tests
can replay exact XML/JSON fixtures and HTTP 304/429/403 status codes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html import unescape
import re
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

USER_AGENT = "OrbisariumCollectorV2/0.1 (+https://github.com/GeorgeMENGLeMon/orbisarium; polite-manual-refresh)"
HTML_TAG_RE = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class FetchResponse:
    status: int
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)


HttpFetcher = Callable[[str, dict[str, str]], FetchResponse]


@dataclass(frozen=True)
class CollectedEntry:
    url: str
    title: str
    body: str
    source_kind: str
    author: str | None = None
    published_at: str | None = None
    raw_payload: bytes | None = None
    raw_ext: str = "xml"
    metadata: dict[str, Any] = field(default_factory=dict)
    candidate_entities: list[dict[str, Any]] = field(default_factory=list)
    candidate_edges: list[dict[str, Any]] = field(default_factory=list)


def strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = HTML_TAG_RE.sub(" ", raw)
    text = unescape(text)
    return re.sub(r"[ \t]+", " ", text).strip()


def default_http_fetch(url: str, headers: dict[str, str], *, timeout: float = 12.0) -> FetchResponse:
    """Polite stdlib HTTP GET with explicit conditional headers and zero anti-bot evasion."""
    req_headers = {"User-Agent": USER_AGENT, **headers}
    req = Request(url, headers=req_headers, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:  # noqa: S310 (URL validated before adapter call)
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return FetchResponse(status=int(resp.status), body=resp.read(), headers=hdrs)
    except HTTPError as err:
        hdrs = {k.lower(): v for k, v in (err.headers.items() if err.headers else [])}
        try:
            body = err.read()
        except Exception:
            body = b""
        return FetchResponse(status=int(err.code), body=body, headers=hdrs)
    except URLError as err:
        raise ConnectionError(f"Network error fetching {url}: {err.reason}") from err
