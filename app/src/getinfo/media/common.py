from __future__ import annotations

import re
from urllib.parse import urlparse

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 GetInformationMedia/0.1"
)


def safe_slug(value: str, max_len: int = 96) -> str:
    value = value.strip().lower()
    value = re.sub(r"^https?://", "", value)
    value = value.replace("/", "-")
    value = re.sub(r"[^a-z0-9_.-]+", "-", value)
    value = re.sub(r"-+", "-", value).strip("-")
    return value[:max_len] or "asset"


def slug_from_url(url: str, max_len: int = 96) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.replace("www.", "")
    path = parsed.path.strip("/")
    return safe_slug(f"{host}-{path}", max_len=max_len)
