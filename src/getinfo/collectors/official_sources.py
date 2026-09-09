from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from getinfo.media.downloader import download_asset
from getinfo.media.metadata import fetch_page_metadata
from getinfo.utils import load_data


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
        "form",
        "header",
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
        self._ignored_tags: list[str] = []
        self._preferred_depth = 0
        self._body_parts: list[str] = []
        self._preferred_parts: list[str] = []

    def _append(self, value: str) -> None:
        if self._body_depth <= 0 or self._ignored_tags:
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
            self._body_depth += 1
            return
        if self._body_depth <= 0:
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
        if self._body_depth <= 0:
            return
        if tag in self._BLOCK_TAGS:
            self._append("\n")
        if tag in self._PREFERRED_TAGS:
            self._preferred_depth = max(0, self._preferred_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._body_depth <= 0 or self._ignored_tags:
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
        preferred = self._normalize(self._preferred_parts)
        return preferred if len(preferred) >= 80 else self._normalize(self._body_parts)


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


def _extract_pdf_payload(path: Path) -> dict[str, str | None]:
    try:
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
        }
    except Exception:
        return {"title": None, "summary": None, "excerpt": ""}


def collect_page(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict[str, Any]:
    metadata = fetch_page_metadata(url, html_dir, save_html=True, prefer_curl_fallback=True)
    is_pdf = "pdf" in metadata.content_type.lower() or metadata.final_url.lower().endswith(".pdf")
    image_path: str | None = None
    if is_pdf:
        pdf_payload = _extract_pdf_payload(Path(metadata.html_path) if metadata.html_path else Path(stem))
        excerpt = pdf_payload["excerpt"] or ""
        body_text = excerpt
        parser_dates: list[str] = []
        published_at = _pick_published_at("", parser_dates, metadata.final_url)
        title = pdf_payload["title"] or metadata.title or _humanize_url_title(metadata.final_url)
        summary = pdf_payload["summary"] or metadata.description or title
    else:
        html = _read_html(metadata.html_path)
        excerpt, parser_dates = _extract_excerpt_and_dates(html)
        body_text = _extract_body_text(html)
        published_at = _pick_published_at(html, parser_dates, metadata.final_url)
        title = metadata.title or _humanize_url_title(metadata.final_url)
        summary = _normalize_summary(metadata.description, excerpt) or title
        if metadata.image_url:
            try:
                downloaded = download_asset(metadata.image_url, asset_dir, stem=stem)
                image_path = downloaded.storage_path
            except Exception:
                image_path = None
    return {
        "url": metadata.final_url,
        "title": title,
        "summary": summary,
        "excerpt": excerpt,
        "body_text": body_text,
        "published_at": published_at,
        "image_path": image_path,
        "html_path": metadata.html_path,
        "fetch_method": metadata.fetch_method,
        "status_code": metadata.status_code,
        "error": metadata.error,
    }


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
    for item in plan_items:
        try:
            page = collect_page(item.url, html_dir=html_dir, asset_dir=asset_dir, stem=item.id)
        except Exception as exc:  # pragma: no cover - network dependent
            page = {
                "url": item.url,
                "title": _humanize_url_title(item.url),
                "summary": _humanize_url_title(item.url),
                "excerpt": "",
                "published_at": None,
                "image_path": None,
                "html_path": None,
                "fetch_method": "error",
                "error": f"{type(exc).__name__}: {exc}",
            }
        history_points: list[CollectedHistoryPoint] = []
        for idx, history_url in enumerate(item.history_urls):
            try:
                history_page = collect_page(
                    history_url,
                    html_dir=html_dir,
                    asset_dir=asset_dir,
                    stem=f"{item.id}-history-{idx+1}",
                )
            except Exception:  # pragma: no cover - network dependent
                history_page = {
                    "url": history_url,
                    "title": _humanize_url_title(history_url),
                    "published_at": None,
                }
            history_points.append(
                CollectedHistoryPoint(
                    url=history_page["url"],
                    title=history_page["title"],
                    published_at=history_page["published_at"],
                )
            )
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

    return {
        "meta": plan_data.get("meta", {}),
        "defaults": plan_data.get("defaults", {}),
        "items": [item.to_dict() for item in collected],
    }
