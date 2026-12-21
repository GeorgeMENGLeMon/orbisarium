"""Deterministic URL canonicalization, content hashing, V1->V2 diff summaries, and public link extraction."""
from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_QUERY_KEYS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src", "spm", "s", "t",
})

DOMAIN_ALIASES = {
    "gabrieldwu.github.io": "gabrieldwu.com",
    "www.arxiv.org": "arxiv.org",
    "export.arxiv.org": "arxiv.org",
}

PRIVATE_HOST_SUFFIXES = (
    "zhihu.com",
    "x.com",
    "twitter.com",
    "weibo.com",
    "xiaohongshu.com",
    "mp.weixin.qq.com",
)

URL_RE = re.compile(r"https?://[^\s<>()\[\]\"'`]+", re.IGNORECASE)
ARXIV_ABS_RE = re.compile(r"^/(?:abs|pdf)/(\d{4}\.\d{4,5})(?:v(\d+))?(?:\.pdf)?$", re.IGNORECASE)


def canonicalize_v2_url(raw_url: str) -> str:
    """Normalize HTTP/HTTPS URLs deterministically for cross-channel dedup."""
    cleaned = raw_url.strip()
    parts = urlsplit(cleaned)
    scheme = (parts.scheme or "https").lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"Only http/https URLs are supported: {raw_url!r}")
    if parts.username or parts.password:
        raise ValueError("Credentials in URLs are forbidden")
    host = (parts.hostname or "").lower()
    if not host:
        raise ValueError(f"Missing host in URL: {raw_url!r}")
    host = DOMAIN_ALIASES.get(host, host)
    port = f":{parts.port}" if parts.port and not (
        (scheme == "http" and parts.port == 80) or (scheme == "https" and parts.port == 443)
    ) else ""
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    # Canonicalize arXiv URLs by stripping vN so v1 and v2 map to the SAME document_id!
    if host == "arxiv.org":
        m = ARXIV_ABS_RE.match(path)
        if m:
            path = f"/abs/{m.group(1)}"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in TRACKING_QUERY_KEYS
    ]
    query_pairs.sort()
    query = urlencode(query_pairs)
    return urlunsplit((scheme, f"{host}{port}", path, query, ""))


def extract_arxiv_version(raw_url: str) -> tuple[str | None, int | None]:
    """Return (arxiv_id, version_num) if raw_url is an arXiv abs/pdf link."""
    parts = urlsplit(raw_url.strip())
    host = DOMAIN_ALIASES.get((parts.hostname or "").lower(), (parts.hostname or "").lower())
    if host != "arxiv.org":
        return None, None
    m = ARXIV_ABS_RE.match(parts.path or "")
    if not m:
        return None, None
    return m.group(1), (int(m.group(2)) if m.group(2) else None)


def document_id_for_url(canonical_url: str) -> str:
    digest = hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:16]
    return f"doc_{digest}"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def normalize_body_text(text: str) -> str:
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(lines).strip()


def compute_diff_summary(old_body: str, new_body: str) -> str:
    """Deterministic paragraph-level summary when a document revises from V(N) -> V(N+1)."""
    old_paras = [p.strip() for p in re.split(r"\n\s*\n", old_body.strip()) if p.strip()]
    new_paras = [p.strip() for p in re.split(r"\n\s*\n", new_body.strip()) if p.strip()]
    old_set = set(old_paras)
    new_set = set(new_paras)
    added = [p for p in new_paras if p not in old_set]
    removed = [p for p in old_paras if p not in new_set]
    delta_chars = len(new_body) - len(old_body)
    parts: list[str] = []
    if added:
        preview = added[0].splitlines()[0][:80]
        parts.append(f"+{len(added)} 段新增（如：“{preview}”）")
    if removed:
        parts.append(f"-{len(removed)} 段变更/移除")
    if not parts:
        parts.append("文本格式或细微措辞修订")
    sign = "+" if delta_chars >= 0 else ""
    parts.append(f"字数变化 {sign}{delta_chars}")
    return "；".join(parts)


def classify_public_link_kind(url: str) -> str:
    parts = urlsplit(url)
    host = DOMAIN_ALIASES.get((parts.hostname or "").lower(), (parts.hostname or "").lower())
    path = (parts.path or "").lower()
    if host == "arxiv.org":
        return "arxiv"
    if host == "github.com":
        return "github_release" if "/releases" in path else "github_repo"
    if host in {"openalex.org", "api.openalex.org", "semanticscholar.org"}:
        return "academic_index"
    if path.endswith((".xml", ".atom", "/feed", "/rss")):
        return "feed"
    return "web_article"


def extract_public_links(body: str, *, source_url: str | None = None) -> list[dict[str, str]]:
    """Extract distinct public non-login links from clipped text for candidate discovery."""
    source_canon = None
    if source_url:
        try:
            source_canon = canonicalize_v2_url(source_url)
        except ValueError:
            source_canon = None

    seen: set[str] = set()
    extracted: list[dict[str, str]] = []
    for raw in URL_RE.findall(body):
        cleaned = raw.rstrip(".,;:!?。，；：！？）】>\"'")
        try:
            canon = canonicalize_v2_url(cleaned)
        except ValueError:
            continue
        if canon == source_canon or canon in seen:
            continue
        host = (urlsplit(canon).hostname or "").lower()
        if any(host == sfx or host.endswith("." + sfx) for sfx in PRIVATE_HOST_SUFFIXES):
            continue
        seen.add(canon)
        extracted.append({
            "url": canon,
            "kind": classify_public_link_kind(canon),
        })
    return extracted
