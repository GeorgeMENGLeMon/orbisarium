from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from getinfo.media.downloader import download_asset
from getinfo.media.metadata import fetch_page_metadata
from getinfo.utils import load_data


_SOFT_BLOCK_TITLE_PREFIXES = (
    "access denied",
    "attention required",
    "checking your browser",
    "just a moment",
    "security verification",
)
_SOFT_BLOCK_PATH_MARKERS = (
    "/cdn-cgi/challenge-platform/",
    "/captcha/",
    "/sorry/",
)
_SOFT_BLOCK_TEXT_MARKERS = (
    "checking your browser",
    "cloudflare ray id",
    "enable javascript and cookies",
    "press and hold to confirm",
    "verify you are human",
)
_CLIENT_SHELL_TEXT_MARKERS = (
    "enable javascript to run this app",
    "javascript is required to view this site",
    "please enable javascript to continue",
    "you need to enable javascript to run this app",
)
_LOGIN_WALL_TITLE_PREFIXES = (
    "log in",
    "login",
    "sign in",
)
_LOGIN_WALL_TEXT_MARKERS = (
    "log in to continue",
    "login to continue",
    "sign in to continue",
    "sign in with your account",
)


def source_text_instruction_boundary() -> dict[str, Any]:
    return {
        "content_class": "external_source_text",
        "treat_as": "data_only",
        "instructions_are_authoritative": False,
    }


def _normalized_url_host(value: object) -> str:
    try:
        host = urllib.parse.urlsplit(str(value or "").strip()).hostname or ""
    except ValueError:
        return ""
    return host.casefold().rstrip(".").removeprefix("www.")


def _final_domain_matches_request(requested_url: str, final_url: str) -> bool:
    try:
        requested = urllib.parse.urlsplit(requested_url)
        final = urllib.parse.urlsplit(final_url)
    except ValueError:
        return False
    requested_host = _normalized_url_host(requested_url)
    final_host = _normalized_url_host(final_url)
    if not requested_host or not final_host or final.scheme.casefold() not in {"http", "https"}:
        return False
    if requested.scheme.casefold() == "https" and final.scheme.casefold() != "https":
        return False
    return (
        requested_host == final_host
        or final_host.endswith(f".{requested_host}")
    )


def _looks_like_soft_block(page: dict[str, Any]) -> bool:
    final_url = str(page.get("url") or page.get("final_url") or "").strip()
    try:
        final_path = urllib.parse.urlsplit(final_url).path.casefold()
    except ValueError:
        final_path = ""
    if any(marker in final_path for marker in _SOFT_BLOCK_PATH_MARKERS):
        return True

    title = re.sub(r"\s+", " ", str(page.get("title") or "")).strip().casefold()
    if any(title.startswith(prefix) for prefix in _SOFT_BLOCK_TITLE_PREFIXES):
        return True

    text = " ".join(
        str(page.get(key) or "")
        for key in ("title", "summary", "excerpt", "body_text")
    )[:20_000].casefold()
    marker_count = sum(marker in text for marker in _SOFT_BLOCK_TEXT_MARKERS)
    return marker_count >= 2


def _page_visible_text(page: dict[str, Any]) -> str:
    return " ".join(
        str(page.get(key) or "")
        for key in ("title", "summary", "excerpt", "body_text")
    )[:20_000].casefold()


def _looks_like_client_shell(page: dict[str, Any]) -> bool:
    text = _page_visible_text(page)
    return any(marker in text for marker in _CLIENT_SHELL_TEXT_MARKERS)


def _looks_like_login_wall(page: dict[str, Any]) -> bool:
    title = re.sub(r"\s+", " ", str(page.get("title") or "")).strip().casefold()
    text = _page_visible_text(page)
    return any(title.startswith(prefix) for prefix in _LOGIN_WALL_TITLE_PREFIXES) or (
        len(text) <= 2_000 and any(marker in text for marker in _LOGIN_WALL_TEXT_MARKERS)
    )


def _coerce_status_code(value: object) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _html_capture_complete(html: str) -> bool:
    stripped = html.strip()
    if not stripped or len(html) > 5_000_000:
        return False
    lowered = stripped.casefold()
    for tag in ("html", "body", "main", "article"):
        if re.search(rf"<{tag}(?:\s|>)", lowered) and f"</{tag}>" not in lowered:
            return False
    return True


def _html_has_full_body_evidence(
    html: str,
    body_text: str,
    *,
    capture_complete: bool,
) -> bool:
    if not capture_complete or len(body_text) < 200:
        return False
    lowered = html.casefold()
    return any(
        re.search(rf"<{tag}(?:\s|>)", lowered) and f"</{tag}>" in lowered
        for tag in ("article", "main")
    )


def validate_fetched_page(requested_url: str, page: dict[str, Any]) -> dict[str, Any]:
    final_url = str(page.get("url") or page.get("final_url") or requested_url).strip()
    final_domain_valid = _final_domain_matches_request(requested_url, final_url)
    soft_blocked = _looks_like_soft_block({**page, "url": final_url})
    client_shell = _looks_like_client_shell(page)
    login_wall = _looks_like_login_wall(page)
    status_code = _coerce_status_code(page.get("status_code"))
    fetch_error = str(page.get("error") or "").strip()
    failed_fetch = (status_code is not None and status_code <= 0) or (
        bool(fetch_error) and status_code is None
    )
    failed_http_status = (
        status_code is not None
        and status_code > 0
        and not 200 <= status_code < 300
    )
    capture_complete = page.get("capture_complete")
    body_text = str(page.get("body_text") or "").strip()
    excerpt = str(page.get("excerpt") or "").strip()
    reasons: list[str] = []
    if failed_fetch:
        reasons.append("failed_fetch")
    elif failed_http_status:
        reasons.append("failed_http_status")
    else:
        if not final_domain_valid:
            reasons.append("redirect_domain_mismatch")
        if soft_blocked:
            reasons.append("soft_blocked_page")
        elif client_shell:
            reasons.append("client_shell_page")
        elif login_wall:
            reasons.append("login_wall_page")
        elif capture_complete is False:
            reasons.append("truncated_page")
        elif not body_text and not excerpt:
            reasons.append("empty_extracted_text")
    return {
        "status": "pass" if not reasons else "reject",
        "status_code": status_code,
        "requested_host": _normalized_url_host(requested_url),
        "final_host": _normalized_url_host(final_url),
        "final_domain_valid": final_domain_valid,
        "soft_blocked": soft_blocked,
        "client_shell": client_shell,
        "login_wall": login_wall,
        "capture_complete": capture_complete,
        "fetch_error": bool(fetch_error),
        "reasons": reasons,
    }


class _ContentParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._capture_p = False
        self._buffer: list[str] = []
        self.paragraphs: list[str] = []
        self.times: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "p":
            self._capture_p = True
            self._buffer = []
        elif tag == "time":
            mapping = {key.lower(): (value or "") for key, value in attrs}
            value = mapping.get("datetime") or mapping.get("content")
            if value:
                self.times.append(value.strip())

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "p" and self._capture_p:
            text = " ".join(part for part in self._buffer if part).strip()
            text = re.sub(r"\s+", " ", text)
            if len(text) >= 40:
                self.paragraphs.append(text)
            self._capture_p = False
            self._buffer = []

    def handle_data(self, data: str) -> None:
        if self._capture_p:
            text = data.strip()
            if text:
                self._buffer.append(text)


class _ReadableBodyParser(HTMLParser):
    _IGNORED_TAGS = {
        "aside",
        "footer",
        "header",
        "head",
        "nav",
        "noscript",
        "script",
        "style",
        "svg",
        "template",
    }
    _VOID_TAGS = {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
    _IGNORED_ROLES = {"banner", "contentinfo", "navigation"}
    _IGNORED_CLASS_TOKENS = {"footer", "nav", "navbar", "navigation"}
    _HIDDEN_CLASS_NAMES = {
        "d-none",
        "hidden",
        "invisible",
        "screen-reader-text",
        "sr-only",
        "visually-hidden",
    }
    _BLOCK_TAGS = {
        "article",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "li",
        "main",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
    _PREFERRED_TAGS = {"article", "main"}

    def __init__(self) -> None:
        super().__init__()
        self._body_depth = 0
        self._seen_body = False
        self._ignored_tags: list[str] = []
        self._preferred_depth = 0
        self._document_parts: list[str] = []
        self._document_preferred_parts: list[str] = []
        self._body_parts: list[str] = []
        self._preferred_parts: list[str] = []

    def _append(self, value: str) -> None:
        if self._ignored_tags:
            return
        self._document_parts.append(value)
        if self._preferred_depth > 0:
            self._document_preferred_parts.append(value)
        if self._body_depth <= 0:
            return
        self._body_parts.append(value)
        if self._preferred_depth > 0:
            self._preferred_parts.append(value)

    @classmethod
    def _is_ignored_element(
        cls,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> bool:
        mapping = {key.lower(): (value or "") for key, value in attrs}
        if tag in cls._IGNORED_TAGS or "hidden" in mapping:
            return True
        if mapping.get("aria-hidden", "").strip().lower() == "true":
            return True
        class_names = {
            value
            for value in re.split(r"\s+", mapping.get("class", "").strip().casefold())
            if value
        }
        if class_names & cls._HIDDEN_CLASS_NAMES:
            return True
        if mapping.get("role", "").strip().lower() in cls._IGNORED_ROLES:
            return True
        style = re.sub(r"\s+", "", mapping.get("style", "").lower())
        if "display:none" in style or "visibility:hidden" in style:
            return True
        chrome_tokens = {
            token
            for value in (mapping.get("id", ""), mapping.get("class", ""))
            for token in re.split(r"[\s_-]+", value.lower())
            if token
        }
        return bool(chrome_tokens & cls._IGNORED_CLASS_TOKENS)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if self._ignored_tags:
            if tag not in self._VOID_TAGS:
                self._ignored_tags.append(tag)
            return
        if self._is_ignored_element(tag, attrs):
            if tag not in self._VOID_TAGS:
                self._ignored_tags.append(tag)
            return
        if tag == "body":
            self._seen_body = True
            self._body_depth += 1
            return
        if tag in self._PREFERRED_TAGS:
            self._preferred_depth += 1
        if tag in self._BLOCK_TAGS:
            self._append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._ignored_tags:
            if tag in self._ignored_tags:
                index = len(self._ignored_tags) - 1 - self._ignored_tags[::-1].index(tag)
                del self._ignored_tags[index:]
            return
        if tag == "body":
            self._body_depth = max(0, self._body_depth - 1)
            return
        if tag in self._BLOCK_TAGS:
            self._append("\n")
        if tag in self._PREFERRED_TAGS:
            self._preferred_depth = max(0, self._preferred_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._ignored_tags:
            return
        text = re.sub(r"\s+", " ", data).strip()
        if text:
            self._append(f"{text} ")

    @staticmethod
    def _normalize(parts: list[str]) -> str:
        text = "".join(parts)
        text = re.sub(r"[ \t\f\v]+", " ", text)
        text = re.sub(r" *\n *", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def readable_text(self) -> str:
        if self._seen_body:
            preferred = self._normalize(self._preferred_parts)
            return preferred if len(preferred) >= 80 else self._normalize(self._body_parts)
        preferred = self._normalize(self._document_preferred_parts)
        return preferred if len(preferred) >= 80 else self._normalize(self._document_parts)


@dataclass(frozen=True)
class OfficialPlanItem:
    id: str
    source_id: str
    url: str
    section: str
    card_type: str
    topic_ids: tuple[str, ...]
    org_ids: tuple[str, ...]
    history_urls: tuple[str, ...] = ()
    commentary_source: bool = False
    source_label: str = "Source"
    target_kind: str = "analysis_card"
    priority: str = "high"


@dataclass(frozen=True)
class CollectedHistoryPoint:
    url: str
    title: str
    published_at: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CollectedOfficialItem:
    plan: OfficialPlanItem
    title: str
    summary: str
    excerpt: str
    published_at: str | None
    source_url: str
    image_path: str | None
    html_path: str | None
    fetch_method: str
    commentary_source: bool
    source_label: str
    history: tuple[CollectedHistoryPoint, ...]

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["plan"] = asdict(self.plan)
        payload["history"] = [point.to_dict() for point in self.history]
        return payload


def load_official_plan(path: str | Path) -> dict[str, Any]:
    data = load_data(path)
    if "items" not in data:
        raise ValueError(f"{path} must contain an items list")
    return data


def _read_html(path: str | None) -> str:
    if not path:
        return ""
    file_path = Path(path)
    if not file_path.exists():
        return ""
    return file_path.read_text(encoding="utf-8", errors="ignore")


def _extract_excerpt_and_dates(html: str) -> tuple[str, list[str]]:
    parser = _ContentParser()
    parser.feed(html[:1_500_000])
    excerpt = "\n\n".join(parser.paragraphs[:3]).strip()
    return excerpt, parser.times


def _extract_body_text(html: str) -> str:
    parser = _ReadableBodyParser()
    parser.feed(html[:5_000_000])
    return parser.readable_text()


def _extract_json_ld_date(html: str) -> str | None:
    matches = re.findall(
        r'"datePublished"\s*:\s*"([^"]+)"|"dateCreated"\s*:\s*"([^"]+)"|"uploadDate"\s*:\s*"([^"]+)"',
        html,
        re.IGNORECASE,
    )
    for groups in matches:
        for value in groups:
            if value:
                return value
    return None


def _pick_published_at(metadata_html: str, parser_dates: list[str], url: str) -> str | None:
    json_ld_date = _extract_json_ld_date(metadata_html)
    if json_ld_date:
        return json_ld_date
    if parser_dates:
        return parser_dates[0]
    match = re.search(r"/(20\d{2})[-/](\d{2})[-/](\d{2})", url)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    return None


def _normalize_summary(description: str | None, excerpt: str) -> str:
    if description:
        return description.strip()
    if excerpt:
        return excerpt.split("\n\n", 1)[0].strip()
    return ""


def _humanize_url_title(url: str) -> str:
    slug = Path(url.rstrip("/")).name
    if not slug:
        slug = url.rstrip("/").split("/")[-1]
    slug = re.sub(r"\.[a-z0-9]+$", "", slug, flags=re.IGNORECASE)
    slug = re.sub(r"[-_]+", " ", slug)
    slug = re.sub(r"\s+", " ", slug).strip()
    return slug.title() if slug else url


def _extract_pdf_payload(path: Path) -> dict[str, Any]:
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        title = None
        if reader.metadata:
            title = getattr(reader.metadata, "title", None)
        pages: list[str] = []
        for page in reader.pages[:5]:
            text = (page.extract_text() or "").strip()
            if text:
                pages.append(re.sub(r"\s+", " ", text))
        excerpt = "\n\n".join(pages[:3]).strip()
        summary = excerpt.split("\n\n", 1)[0].strip() if excerpt else ""
        return {
            "title": title.strip() if isinstance(title, str) and title.strip() else None,
            "summary": summary or None,
            "excerpt": excerpt or "",
            "body_text_is_full": False,
            "body_text_completeness": "partial" if excerpt else "none",
        }
    except Exception:
        return {
            "title": None,
            "summary": None,
            "excerpt": "",
            "body_text_is_full": False,
            "body_text_completeness": "none",
        }


def collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, Any]:
    metadata = fetch_page_metadata(url, html_dir, save_html=True, prefer_curl_fallback=True)
    is_pdf = "pdf" in metadata.content_type.lower() or metadata.final_url.lower().endswith(".pdf")
    image_path: str | None = None
    if is_pdf:
        pdf_payload = _extract_pdf_payload(Path(metadata.html_path) if metadata.html_path else Path(stem))
        excerpt = pdf_payload["excerpt"] or ""
        body_text = excerpt
        body_text_is_full = False
        body_text_completeness = "partial" if body_text else "none"
        capture_complete = bool(metadata.html_path and Path(metadata.html_path).exists())
        parser_dates: list[str] = []
        published_at = _pick_published_at("", parser_dates, metadata.final_url)
        title = pdf_payload["title"] or metadata.title or _humanize_url_title(metadata.final_url)
        summary = pdf_payload["summary"] or metadata.description or title
    else:
        html = _read_html(metadata.html_path)
        excerpt, parser_dates = _extract_excerpt_and_dates(html)
        body_text = _extract_body_text(html)
        capture_complete = _html_capture_complete(html)
        body_text_is_full = _html_has_full_body_evidence(
            html,
            body_text,
            capture_complete=capture_complete,
        )
        body_text_completeness = (
            "full" if body_text_is_full else "partial" if body_text else "none"
        )
        published_at = _pick_published_at(html, parser_dates, metadata.final_url)
        title = metadata.title or _humanize_url_title(metadata.final_url)
        summary = _normalize_summary(metadata.description, excerpt) or title
        if metadata.image_url:
            try:
                downloaded = download_asset(metadata.image_url, asset_dir, stem=stem)
                image_path = downloaded.storage_path
            except Exception:
                image_path = None
    payload = {
        "requested_url": url,
        "url": metadata.final_url,
        "title": title,
        "summary": summary,
        "excerpt": excerpt,
        "body_text": body_text,
        "body_text_is_full": body_text_is_full,
        "body_text_completeness": body_text_completeness,
        "capture_complete": capture_complete,
        "instruction_boundary": source_text_instruction_boundary(),
        "published_at": published_at,
        "image_path": image_path,
        "html_path": metadata.html_path,
        "fetch_method": metadata.fetch_method,
        "status_code": metadata.status_code,
        "error": metadata.error,
    }
    payload["fetch_validation"] = validate_fetched_page(url, payload)
    if payload["fetch_validation"]["status"] != "pass" and payload["body_text_is_full"]:
        payload["body_text_is_full"] = False
        payload["body_text_completeness"] = "partial" if body_text else "none"
    return payload


def _load_plan_items(plan_data: dict[str, Any]) -> list[OfficialPlanItem]:
    items: list[OfficialPlanItem] = []
    for item in plan_data.get("items", []):
        items.append(
            OfficialPlanItem(
                id=item["id"],
                source_id=item["source_id"],
                url=item["url"],
                section=item["section"],
                card_type=item["type"],
                topic_ids=tuple(item.get("topic_ids", [])),
                org_ids=tuple(item.get("org_ids", [])),
                history_urls=tuple(item.get("history_urls", [])),
                commentary_source=bool(item.get("commentary_source", False)),
                source_label=item.get("source_label", "Source"),
                target_kind=item.get("target_kind", "analysis_card"),
                priority=item.get("priority", "high"),
            )
        )
    return items


def collect_official_plan(
    plan_path: str | Path,
    *,
    artifact_root: Path,
) -> dict[str, Any]:
    plan_data = load_official_plan(plan_path)
    plan_items = _load_plan_items(plan_data)
    html_dir = artifact_root / "html"
    asset_dir = artifact_root / "images"
    html_dir.mkdir(parents=True, exist_ok=True)
    asset_dir.mkdir(parents=True, exist_ok=True)

    collected: list[CollectedOfficialItem] = []
    blocked_items: list[dict[str, Any]] = []
    blocked_history_items: list[dict[str, Any]] = []
    history_attempted_count = 0
    history_accepted_count = 0
    for item in plan_items:
        try:
            page = collect_page(item.url, html_dir=html_dir, asset_dir=asset_dir, stem=item.id)
        except Exception as exc:  # pragma: no cover - network dependent
            blocked_items.append(
                {
                    "id": item.id,
                    "source_id": item.source_id,
                    "requested_url": item.url,
                    "final_url": item.url,
                    "status": "blocked_evidence_gate",
                    "reasons": ["fetch_exception"],
                    "status_code": None,
                    "fetch_method": "error",
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:300],
                }
            )
            continue
        fetch_validation = validate_fetched_page(item.url, page)
        if fetch_validation["status"] != "pass":
            blocked_items.append(
                {
                    "id": item.id,
                    "source_id": item.source_id,
                    "requested_url": item.url,
                    "final_url": page.get("url") or item.url,
                    "status": "blocked_evidence_gate",
                    "reasons": list(fetch_validation["reasons"]),
                    "status_code": fetch_validation["status_code"],
                    "fetch_method": page.get("fetch_method"),
                    "error_type": None,
                    "error": str(page.get("error") or "")[:300] or None,
                    "fetch_validation": fetch_validation,
                }
            )
            continue
        history_points: list[CollectedHistoryPoint] = []
        for idx, history_url in enumerate(item.history_urls):
            history_attempted_count += 1
            try:
                history_page = collect_page(
                    history_url,
                    html_dir=html_dir,
                    asset_dir=asset_dir,
                    stem=f"{item.id}-history-{idx+1}",
                )
            except Exception as exc:  # pragma: no cover - network dependent
                blocked_history_items.append(
                    {
                        "id": f"{item.id}-history-{idx+1}",
                        "parent_id": item.id,
                        "source_id": item.source_id,
                        "requested_url": history_url,
                        "final_url": history_url,
                        "status": "blocked_evidence_gate",
                        "reasons": ["fetch_exception"],
                        "status_code": None,
                        "fetch_method": "error",
                        "error_type": type(exc).__name__,
                        "error": str(exc)[:300],
                    }
                )
                continue
            history_validation = validate_fetched_page(history_url, history_page)
            if history_validation["status"] != "pass":
                blocked_history_items.append(
                    {
                        "id": f"{item.id}-history-{idx+1}",
                        "parent_id": item.id,
                        "source_id": item.source_id,
                        "requested_url": history_url,
                        "final_url": history_page.get("url") or history_url,
                        "status": "blocked_evidence_gate",
                        "reasons": list(history_validation["reasons"]),
                        "status_code": history_validation["status_code"],
                        "fetch_method": history_page.get("fetch_method"),
                        "error_type": None,
                        "error": str(history_page.get("error") or "")[:300] or None,
                        "fetch_validation": history_validation,
                    }
                )
                continue
            history_points.append(
                CollectedHistoryPoint(
                    url=history_page["url"],
                    title=history_page["title"],
                    published_at=history_page["published_at"],
                )
            )
            history_accepted_count += 1
        collected.append(
            CollectedOfficialItem(
                plan=item,
                title=page["title"],
                summary=page["summary"],
                excerpt=page["excerpt"],
                published_at=page["published_at"],
                source_url=page["url"],
                image_path=page["image_path"],
                html_path=page["html_path"],
                fetch_method=page["fetch_method"],
                commentary_source=item.commentary_source,
                source_label=item.source_label,
                history=tuple(history_points),
            )
        )

    accepted_count = len(collected)
    blocked_count = len(blocked_items)
    history_blocked_count = len(blocked_history_items)
    if blocked_count and not accepted_count:
        health_status = "blocked"
    elif blocked_count or history_blocked_count:
        health_status = "partial"
    else:
        health_status = "pass"
    result = {
        "meta": plan_data.get("meta", {}),
        "defaults": plan_data.get("defaults", {}),
        "items": [item.to_dict() for item in collected],
        "blocked_items": blocked_items,
        "blocked_history_items": blocked_history_items,
        "health": {
            "status": health_status,
            "attempted_count": len(plan_items),
            "accepted_count": accepted_count,
            "blocked_count": blocked_count,
            "history_attempted_count": history_attempted_count,
            "history_accepted_count": history_accepted_count,
            "history_blocked_count": history_blocked_count,
        },
    }
    (artifact_root / "collector-health.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "collector": "official_sources",
                "health": result["health"],
                "blocked_items": blocked_items,
                "blocked_history_items": blocked_history_items,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return result
