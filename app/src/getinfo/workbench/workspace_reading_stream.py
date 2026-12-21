"""Read-only personal workspace projection for the Orbisarium Reading Stream.

Architectural invariants:
1. D1/D2 decoupling: `source_root` (e.g. `~/.local/share/getinformation/lean-v01/state`)
   is opened strictly read-only (`sqlite3` URI `mode=ro`); zero mutations or write locks
   ever touch the personal archive.
2. Separate writable overlay (`overlay_root`, default `~/.local/share/orbisarium/overlay`):
   stores all interactive reading state (read/saved/bookmarks/notes, UTF-16 passage
   highlights, followed Source-Atlas profiles & channels, manual RSS refresh deltas,
   Ion audit logs, and fail-closed budget ledger), keyed by exact `(itemId, versionId, bodyHash)`.
3. Privacy boundary: items with `privacyScope="private"` (such as local
   `historical_recovery` records) remain 100% readable, searchable, and annotatable offline,
   while external paid model calls are hard-blocked (HTTP 403) before touching budget or network.
4. Honest provenance: Source-Atlas (`catalog.jsonl` + 9 researcher dossiers) keeps
   `auto_capture="unverified"` and `missingChannels` explicit; network refresh is strictly
   user-triggered (manual only, zero background timers).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
import sqlite3
from threading import Event, Lock
from typing import Any, Callable, Literal
from urllib.parse import urlsplit
from uuid import uuid4
from xml.etree import ElementTree as ET

from fastapi import HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from getinfo.sources.identity import canonicalize_url
from getinfo.utils import utc_now
from getinfo.workbench.agent_runtime import (
    OpenAIAgentsApiRuntime,
    build_agent_model_catalog,
)
from getinfo.workbench.agent_tools import (
    AgentToolHarness,
    FailClosedBudgetGuard,
)
from getinfo.workbench.demo_reading_stream import (
    PORTABLE_SVG_LOGOS,
    ToolInvokeRequest,
    _install_portable_agents_api_tools,
    _install_portable_notes,
)
from getinfo.workbench.ingest import Article, capture as capture_article, public_asset_url, published_date
from getinfo.workbench.kernel_scoring import score_stream_items
from getinfo.workbench.observatory import (
    CURATED_DOSSIERS,
    OBSERVATORY_RELATIONS,
    enrich_profile_with_observatory,
)
from getinfo.workbench.observatory_routes import (
    OBSERVATORY_OVERLAY_SCHEMA,
    apply_channel_meta,
    install_observatory_routes,
    load_all_custom_dossiers,
    load_all_reading_progress,
    load_channel_meta,
    load_custom_dossier,
    load_reading_progress,
)
from getinfo.workbench.presets import discover as discover_preset, load_presets
from getinfo.workbench.reading_library import (
    CHANNEL_PATH,
    ManualProfile,
    ObservatoryProfile,
    PRESET_PATH as DEMO_LIBRARY_PRESET_PATH,
    PROFILES_PATH,
    REFRESH_PATH,
    SCHEMA as LIBRARY_SCHEMA,
    ChannelInput,
    channel_key,
    fetch_reviewed_feed,
)
from getinfo.workbench.reading_navigation import install_open_tool
from getinfo.workbench.reading_stream import (
    OUTLINE_EN,
    OUTLINE_ZH,
    PREFIX,
    Action,
    ArticleNotHandled,
    ArticleOutline,
    ArticleRequest,
    ContextPage,
    OutlineSection,
    PageRef,
    ReadingStreamContext,
    section_views,
    split_source_sections,
)
from getinfo.workbench.store import WorkbenchStore, annotation_blocks
from getinfo.workbench.stream_highlights import (
    Command as HighlightCommand,
    CreatePassage,
    DeletePassage,
    UpdatePassage,
    _source_spans,
)
from getinfo.workbench.stream_tools import StreamSearchTool

logger = logging.getLogger("uvicorn.error")

APP_ROOT = Path(__file__).resolve().parents[3]
SOURCE_ATLAS_DIR = APP_ROOT / "docs/research/source-atlas"
DEFAULT_PERSONAL_SOURCE_ROOT = Path.home() / ".local/share/getinformation/lean-v01/state"
DEFAULT_PERSONAL_OVERLAY_ROOT = Path.home() / ".local/share/orbisarium/overlay"
PROTECTED_PERSONAL_DIR = Path.home() / ".local/share/getinformation"

INLINE_SECTIONS_LIMIT = 15

# The 11 curated researcher/source deep notes in app/docs/research/source-atlas/
SOURCE_ATLAS_NOTES: tuple[tuple[str, str, str, Literal["person", "organization"]], ...] = (
    ("song-han.md", "atlas_person_song_han", "Song Han", "person"),
    ("yang-gao.md", "person_yang_gao", "Yang Gao (高阳)", "person"),
    ("dayi-fan.md", "person_dayi_fan", "Dayi Fan", "person"),
    ("fai-seminar.md", "lab_fai_seminar", "FAI Seminar", "organization"),
    ("frontiers-and-ahead-of-ai.md", "org_frontiers_ahead_of_ai", "Frontiers & Ahead of AI", "organization"),
    ("gabriel-wu.md", "person_gabriel_wu", "Gabriel Wu", "person"),
    ("shunyu-yao-alfred.md", "person_shunyu_yao_alfred", "Shunyu Yao (姚顺宇 / Alfred)", "person"),
    ("shunyu-yao-ysymyth.md", "person_shunyu_yao", "Shunyu Yao (姚顺雨 / ysymyth)", "person"),
    ("steph-ango.md", "person_steph_ango", "Steph Ango", "person"),
    ("thinking-machines.md", "atlas_neo_thinking_machines", "Thinking Machines Lab", "organization"),
    ("yann-lecun.md", "person_yann_lecun", "Yann LeCun", "person"),
)

# Starter followed profiles seeded ONLY once on a brand-new empty overlay DB
STARTER_FOLLOW_IDS: tuple[str, ...] = (
    "person_lilian_weng",
    "person_steph_ango",
    "atlas_neo_thinking_machines",
    "person_shunyu_yao",
    "person_yann_lecun",
    "org_anthropic",
    "org_openai",
    "org_google_deepmind",
)

# Map verified public-presets.json feed URLs to known Library profile IDs
PRESET_FEED_BY_PROFILE: dict[str, str] = {
    "person_lilian_weng": "https://lilianweng.github.io/index.xml",
    "org_openai": "https://openai.com/news/rss.xml",
    "org_google_deepmind": "https://deepmind.google/blog/rss.xml",
    "lab_google_research": "https://research.google/blog/rss/",
    "org_google_research": "https://research.google/blog/rss/",
}

OVERLAY_HIGHLIGHTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS wb_workspace_highlights (
    id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    body_hash TEXT NOT NULL,
    section_id TEXT NOT NULL,
    block_id TEXT NOT NULL,
    start_offset INTEGER NOT NULL,
    end_offset INTEGER NOT NULL,
    quote_text TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS wb_workspace_highlights_item
  ON wb_workspace_highlights(item_id, version_id, body_hash);
CREATE TABLE IF NOT EXISTS wb_workspace_preset_receipts (
    preset_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    fetched_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT
);
"""

_ATOM = "{http://www.w3.org/2005/Atom}"


class WorkspaceContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: PageRef
    open: list[PageRef] = Field(default_factory=list, max_length=32)
    includeOpen: bool


class SourceRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    presetId: str | None = Field(default=None, max_length=120)
    maxArticles: int = Field(default=3, ge=1, le=10)


def assert_safe_overlay_root(overlay_root: Path, source_root: Path) -> None:
    """Hard programmatic barrier: overlay writes must NEVER land inside source_root or ~/.local/share/getinformation."""
    overlay = overlay_root.expanduser().resolve()
    source = source_root.expanduser().resolve()
    protected = PROTECTED_PERSONAL_DIR.expanduser().resolve()
    if overlay == source or overlay.is_relative_to(source):
        raise ValueError(
            f"Overlay directory ({overlay}) must be strictly outside read-only source workspace ({source})."
        )
    if overlay == protected or overlay.is_relative_to(protected):
        raise ValueError(
            f"Overlay directory ({overlay}) must be outside protected personal archive ({protected})."
        )


def _publisher_logo_key(publisher: str, url: str | None) -> str | None:
    text = f"{publisher} {url or ''}".casefold()
    if "openai" in text:
        return "openai"
    if "azure" in text or "microsoft" in text:
        return "azure"
    if "news.mit.edu" in text or "mit news" in text:
        return "mit"
    if "arxiv.org" in text:
        return "paper"
    return None


def _classify_item_kind(
    *,
    url: str | None,
    origin: str | None,
    source_label: str | None,
    title: str,
) -> Literal["original", "paper", "report", "idea"]:
    lower_url = (url or "").casefold()
    lower_label = (source_label or "").casefold()
    if origin == "historical_recovery" or origin == "source_atlas":
        return "report"
    if "arxiv.org" in lower_url or "openreview.net" in lower_url or "paper" in lower_label:
        return "paper"
    if lower_url.endswith(".pdf") or title.startswith("[Paper]"):
        return "paper"
    return "original"


def _normalize_sections(body: str) -> list[dict[str, str]]:
    text = (body or "").strip()
    if not text:
        return [{"id": "s1", "heading": "正文", "body": "（本版本暂无可提取正文）"}]
    sections = section_views(split_source_sections(text))
    if not sections:
        return [{"id": "s1", "heading": "正文", "body": text}]
    return sections


def _safe_read_object(objects_root: Path, object_path: str | None) -> str | None:
    if not object_path:
        return None
    root = objects_root.resolve()
    candidate = (root / object_path).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    try:
        return candidate.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _extract_markdown_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip() or fallback
    return fallback


def _extract_checked_on(text: str) -> str | None:
    match = re.search(r"核查日期[：:]\s*(\d{4}-\d{2}-\d{2})", text)
    if match:
        return match.group(1)
    match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text[:1200])
    return match.group(1) if match else None


def _extract_markdown_urls(text: str, limit: int = 12) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"\]\((https://[^)\s]+)\)", text):
        url = match.group(1).rstrip(".,;:")
        key = url.casefold()
        if key not in seen:
            seen.add(key)
            urls.append(url)
            if len(urls) >= limit:
                break
    return urls


def _normalize_channel_kind(raw_key: str, url: str) -> Literal["website", "blog", "x", "scholar", "github", "rss", "other"]:
    key = raw_key.casefold().strip()
    host = (urlsplit(url).hostname or "").casefold()
    if key in {"rss", "feed", "atom"} or url.casefold().endswith((".xml", ".rss", "/feed", "/feed/")):
        return "rss"
    if key == "github" or "github.com" in host:
        return "github"
    if key in {"x", "twitter"} or host in {"x.com", "twitter.com"}:
        return "x"
    if key == "scholar" or "scholar.google.com" in host:
        return "scholar"
    if key in {"blog", "research"}:
        return "blog"
    if key in {"website", "homepage", "identity"}:
        return "website"
    return "other"


def _normalize_profile_kind(raw_kind: str | None) -> Literal["person", "organization"]:
    if (raw_kind or "").casefold() in {"person", "researcher"}:
        return "person"
    return "organization"


def _parse_generic_feed(payload: bytes, feed_url: str, *, max_items: int = 25) -> list[dict[str, str]]:
    """Safe RSS 2.0 / Atom XML parser with DTD/XXE guard and public HTTPS URL validation."""
    xml = payload.decode("utf-8-sig", errors="replace")
    if "\x00" in xml or re.search(r"<!\s*(DOCTYPE|ENTITY)\b", xml, re.IGNORECASE):
        raise ValueError("Unsafe XML declaration in feed")
    root = ET.fromstring(xml)
    atom = root.tag == _ATOM + "feed"
    if not atom and (root.tag != "rss" or root.find("channel") is None):
        raise ValueError("Expected an RSS or Atom feed")

    rows: dict[str, dict[str, str]] = {}
    items = root.iterfind(_ATOM + "entry" if atom else "./channel/item")
    for entry in items:
        if atom:
            link = next(
                (
                    tag.get("href")
                    for tag in entry.findall(_ATOM + "link")
                    if tag.get("rel", "alternate") == "alternate"
                ),
                None,
            )
            title = " ".join((entry.findtext(_ATOM + "title") or "").split())
            pub_raw = entry.findtext(_ATOM + "published") or entry.findtext(_ATOM + "updated")
        else:
            link = entry.findtext("link")
            title = " ".join((entry.findtext("title") or "").split())
            pub_raw = entry.findtext("pubDate")
        url = public_asset_url(feed_url, link)
        if not url or not title:
            continue
        canon = canonicalize_url(url)
        if canon in rows:
            continue
        pub_day = published_date(pub_raw) or datetime.now(timezone.utc).date().isoformat()
        rows[canon] = {
            "title": title[:400],
            "url": url,
            "publishedAt": pub_day[:10],
            "sourceUrl": feed_url,
        }
        if len(rows) >= max_items:
            break
    return list(rows.values())


@dataclass
class _ReadOnlySnapshot:
    items: list[dict[str, Any]]
    bodies_by_id: dict[str, str]
    body_hash_by_id: dict[str, str]
    annotations_by_item: dict[str, list[dict[str, Any]]]
    entities: dict[str, dict[str, Any]]
    directory_records: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    event_entities: list[dict[str, Any]]


def _read_readonly_source_workspace(source_root: Path) -> _ReadOnlySnapshot:
    """Open source_root/data/runtime.sqlite strictly read-only (`mode=ro`) and load all grounded projections."""
    root = source_root.expanduser().resolve()
    db_path = root / "data/runtime.sqlite"
    objects_root = root / "data/source-objects"
    if not db_path.is_file():
        raise FileNotFoundError(f"Personal workspace SQLite database not found: {db_path}")

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        item_rows = conn.execute(
            """
            SELECT i.id, i.url, i.document_id, i.version_id, i.title, i.author,
                   i.source_id, i.source_label, i.published_at, i.captured_at, i.origin,
                   i.entities_json,
                   d.privacy_scope, d.publisher,
                   r.object_path, r.representation_sha256
            FROM wb_items i
            LEFT JOIN source_document_records_v2 d ON d.id = i.document_id
            LEFT JOIN source_document_representations_v2 r
              ON r.original_version_id = i.version_id AND r.representation_type = 'clean_markdown'
            ORDER BY COALESCE(i.published_at, i.captured_at) DESC, i.id ASC
            """
        ).fetchall()

        entity_rows = conn.execute(
            "SELECT id, entity_type, display_name, canonical_url, status, priority, raw_json FROM entities"
        ).fetchall()
        entities = {
            r["id"]: {
                "id": r["id"],
                "entityType": r["entity_type"],
                "name": r["display_name"],
                "url": r["canonical_url"],
                "status": r["status"],
                "raw": json.loads(r["raw_json"] or "{}"),
            }
            for r in entity_rows
        }

        directory_records: list[dict[str, Any]] = []
        for r in conn.execute("SELECT record_id, entity_id, payload_json, imported_at FROM wb_directory_records"):
            try:
                payload = json.loads(r["payload_json"])
            except json.JSONDecodeError:
                continue
            payload.setdefault("record_id", r["record_id"])
            payload.setdefault("entity_id", r["entity_id"])
            directory_records.append(payload)

        sources: list[dict[str, Any]] = []
        for r in conn.execute("SELECT id, name, type, platform, status, tier, parent_person_id, raw_json FROM sources"):
            try:
                raw = json.loads(r["raw_json"] or "{}")
            except json.JSONDecodeError:
                raw = {}
            sources.append({
                "id": r["id"],
                "name": r["name"],
                "type": r["type"],
                "platform": r["platform"],
                "status": r["status"],
                "tier": r["tier"],
                "parentPersonId": r["parent_person_id"],
                "url": raw.get("url") or raw.get("canonical_url"),
                "raw": raw,
            })

        event_entities = [
            {
                "eventId": r["event_id"],
                "entityId": r["entity_id"],
                "role": r["role"],
                "confidence": r["confidence"],
                "evidence": r["evidence"],
            }
            for r in conn.execute("SELECT event_id, entity_id, role, confidence, evidence FROM event_entities")
        ]

        annotations_by_item: dict[str, list[dict[str, Any]]] = {}
        for r in conn.execute(
            """SELECT id, event_id, version_id, body_hash, block_id, start_offset, end_offset, quote_text, note
               FROM wb_annotations ORDER BY created_at ASC, rowid ASC"""
        ):
            annotations_by_item.setdefault(r["event_id"], []).append({
                "id": r["id"],
                "eventId": r["event_id"],
                "versionId": r["version_id"],
                "bodyHash": r["body_hash"],
                "blockId": r["block_id"],
                "startOffset": int(r["start_offset"]),
                "endOffset": int(r["end_offset"]),
                "quoteText": r["quote_text"],
                "note": r["note"],
                "readOnly": True,
            })
    finally:
        conn.close()

    items: list[dict[str, Any]] = []
    bodies_by_id: dict[str, str] = {}
    body_hash_by_id: dict[str, str] = {}
    for row in item_rows:
        body = _safe_read_object(objects_root, row["object_path"]) or ""
        body_hash = row["representation_sha256"] or hashlib.sha256(body.encode("utf-8")).hexdigest()
        publisher = row["source_label"] or row["publisher"] or "Personal Archive"
        origin = row["origin"] or "archive"
        privacy_scope: Literal["public", "private"] = (
            "private" if (row["privacy_scope"] == "private" or origin == "historical_recovery") else "public"
        )
        kind = _classify_item_kind(
            url=row["url"],
            origin=origin,
            source_label=publisher,
            title=row["title"] or "",
        )
        logo_key = _publisher_logo_key(publisher, row["url"])
        pub_at = row["published_at"] or (row["captured_at"][:10] if row["captured_at"] else None)
        sections = _normalize_sections(body)
        item_id = row["id"]
        version_id = row["version_id"]
        items.append({
            "id": item_id,
            "versionId": version_id,
            "kind": kind,
            "publisher": publisher,
            "title": row["title"] or "(Untitled)",
            "url": row["url"] if privacy_scope == "public" else None,
            "publishedAt": pub_at,
            "author": row["author"],
            "avatarUrl": f"{PREFIX}/logos/{logo_key}" if logo_key else None,
            "versionLabel": f"{origin} · {'仅本地' if privacy_scope == 'private' else '只读归档'}",
            "privacyScope": privacy_scope,
            "origin": origin,
            "sourceId": row["source_id"],
            "sections": sections,
            "sectionsLoaded": True,
            "citations": [],
        })
        bodies_by_id[item_id] = body
        body_hash_by_id[item_id] = body_hash

    return _ReadOnlySnapshot(
        items=items,
        bodies_by_id=bodies_by_id,
        body_hash_by_id=body_hash_by_id,
        annotations_by_item=annotations_by_item,
        entities=entities,
        directory_records=directory_records,
        sources=sources,
        event_entities=event_entities,
    )


def _load_source_atlas_notes(atlas_dir: Path) -> tuple[list[dict[str, Any]], dict[str, str], dict[str, str], dict[str, dict[str, Any]]]:
    """Load the 9 rescued source-atlas researcher deep notes as readable public report items."""
    items: list[dict[str, Any]] = []
    bodies: dict[str, str] = {}
    hashes: dict[str, str] = {}
    meta_by_profile: dict[str, dict[str, Any]] = {}
    if not atlas_dir.is_dir():
        return items, bodies, hashes, meta_by_profile

    for filename, profile_id, profile_name, profile_kind in SOURCE_ATLAS_NOTES:
        path = atlas_dir / filename
        if not path.is_file():
            continue
        body = path.read_text(encoding="utf-8", errors="replace").strip()
        if not body:
            continue
        slug = path.stem
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        item_id = f"atlas-note-{slug}"
        version_id = f"atlas-{slug}-{digest[:12]}"
        title = _extract_markdown_title(body, profile_name)
        checked_on = _extract_checked_on(body) or "2026-11-03"
        urls = _extract_markdown_urls(body, limit=8)
        items.append({
            "id": item_id,
            "versionId": version_id,
            "kind": "report",
            "publisher": "Source Atlas",
            "title": title,
            "url": urls[0] if urls else None,
            "publishedAt": checked_on,
            "author": "Orbisarium Research Atlas",
            "avatarUrl": None,
            "versionLabel": f"Source Atlas · 核查 {checked_on}",
            "privacyScope": "public",
            "origin": "source_atlas",
            "sections": _normalize_sections(body),
            "sectionsLoaded": True,
            "citations": [],
        })
        bodies[item_id] = body
        hashes[item_id] = digest
        meta_by_profile[profile_id] = {
            "profileId": profile_id,
            "name": profile_name,
            "kind": profile_kind,
            "noteItemId": item_id,
            "noteVersionId": version_id,
            "noteTitle": title,
            "checkedOn": checked_on,
            "urls": urls,
        }
    return items, bodies, hashes, meta_by_profile


def _load_atlas_catalog_rows(atlas_dir: Path) -> list[dict[str, Any]]:
    path = atlas_dir / "catalog.jsonl"
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _build_unified_library_catalog(
    snapshot: _ReadOnlySnapshot,
    atlas_dir: Path,
    note_meta_by_profile: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Merge Source Atlas (100 objects + 9 deep notes), local directory records (140), and reviewed presets."""
    catalog: dict[str, dict[str, Any]] = {}

    def ensure_profile(
        pid: str,
        *,
        name: str,
        kind: Literal["person", "organization"],
        origin: str = "observatory",
        checked_on: str | None = None,
        status: str | None = None,
        auto_capture: str = "unverified",
        why: str | None = None,
        topics: list[str] | None = None,
        atlas_kind: str | None = None,
    ) -> dict[str, Any]:
        entry = catalog.get(pid)
        if entry is None:
            entry = {
                "id": pid,
                "name": name,
                "kind": kind,
                "origin": "observatory" if origin != "manual" else "manual",
                "checkedOn": checked_on,
                "status": status or "candidate",
                "autoCapture": auto_capture,
                "why": why,
                "topics": list(topics or []),
                "atlasKind": atlas_kind,
                "linkedNoteItemId": None,
                "channels": [],
                "activity": [],
            }
            catalog[pid] = entry
        else:
            if checked_on and not entry.get("checkedOn"):
                entry["checkedOn"] = checked_on
            if status == "deep_reviewed":
                entry["status"] = "deep_reviewed"
            if why and not entry.get("why"):
                entry["why"] = why
            if topics:
                existing = set(entry["topics"])
                entry["topics"].extend(t for t in topics if t not in existing)
            if atlas_kind and not entry.get("atlasKind"):
                entry["atlasKind"] = atlas_kind
        return entry

    def append_channel(
        entry: dict[str, Any],
        *,
        channel_id: str,
        kind: Literal["website", "blog", "x", "scholar", "github", "rss", "other"],
        url: str | None,
        evidence_url: str | None = None,
    ) -> None:
        if not url or not str(url).startswith(("http://", "https://")):
            return
        canon = canonicalize_url(str(url))
        if any(canonicalize_url(ch["url"]) == canon for ch in entry["channels"]):
            return
        entry["channels"].append({
            "id": channel_id,
            "kind": kind,
            "url": str(url),
            "evidenceUrl": evidence_url,
        })

    # 1. Demo reviewed Observatory profiles (Lilian Weng, Steph Ango) with verified channels/activity
    if DEMO_LIBRARY_PRESET_PATH.is_file():
        for row in json.loads(DEMO_LIBRARY_PRESET_PATH.read_text(encoding="utf-8")):
            entry = ensure_profile(
                row["id"],
                name=row["name"],
                kind=_normalize_profile_kind(row.get("kind")),
                origin="observatory",
                checked_on=row.get("checkedOn"),
                status="deep_reviewed",
                auto_capture="manual_rss_verified" if row["id"] == "person_lilian_weng" else "unverified",
            )
            for ch in row.get("channels") or []:
                append_channel(
                    entry,
                    channel_id=ch["id"],
                    kind=_normalize_channel_kind(ch.get("kind", "other"), ch["url"]),
                    url=ch["url"],
                    evidence_url=ch.get("evidenceUrl"),
                )
            entry["activity"] = list(row.get("activity") or [])

    # 2. Source-Atlas 100 machine-readable catalog entries
    for row in _load_atlas_catalog_rows(atlas_dir):
        pid = row.get("id")
        name = row.get("name")
        if not pid or not name:
            continue
        entry = ensure_profile(
            pid,
            name=name,
            kind=_normalize_profile_kind(row.get("kind")),
            origin="observatory",
            checked_on=row.get("checked_on"),
            status=row.get("status") or "candidate",
            auto_capture=row.get("auto_capture") or "unverified",
            why=row.get("why"),
            topics=row.get("topics") if isinstance(row.get("topics"), list) else [],
            atlas_kind=row.get("kind"),
        )
        if row.get("open_questions") and not entry.get("openQuestionsText"):
            entry["openQuestionsText"] = str(row["open_questions"])
        id_url = row.get("identity_url")
        if id_url:
            append_channel(
                entry,
                channel_id=f"atlas_{pid}_identity",
                kind=_normalize_channel_kind("website", id_url),
                url=id_url,
                evidence_url=id_url,
            )
        channels = row.get("channels")
        if isinstance(channels, dict):
            for ch_key, ch_url in channels.items():
                if ch_url:
                    append_channel(
                        entry,
                        channel_id=f"atlas_{pid}_{ch_key}",
                        kind=_normalize_channel_kind(ch_key, ch_url),
                        url=ch_url,
                        evidence_url=id_url or ch_url,
                    )

    # 3. Local personal workspace directory records (40 baseline + 100 imported atlas records)
    for rec in snapshot.directory_records:
        pid = rec.get("entity_id") or rec.get("id")
        name = rec.get("name")
        if not pid or not name:
            continue
        entry = ensure_profile(
            pid,
            name=name,
            kind=_normalize_profile_kind(rec.get("kind")),
            origin="observatory",
            checked_on=rec.get("checked_on"),
            status=rec.get("status") or "candidate",
            auto_capture=rec.get("auto_capture") or "unverified",
            why=rec.get("why"),
            topics=rec.get("topics") if isinstance(rec.get("topics"), list) else [],
            atlas_kind=rec.get("kind"),
        )
        id_url = rec.get("identity_url")
        if id_url:
            append_channel(
                entry,
                channel_id=f"dir_{pid}_identity",
                kind=_normalize_channel_kind("website", id_url),
                url=id_url,
                evidence_url=id_url,
            )
        channels = rec.get("channels")
        if isinstance(channels, dict):
            for ch_key, ch_url in channels.items():
                if ch_url:
                    append_channel(
                        entry,
                        channel_id=f"dir_{pid}_{ch_key}",
                        kind=_normalize_channel_kind(ch_key, ch_url),
                        url=ch_url,
                        evidence_url=id_url or ch_url,
                    )

    # 4. Ensure key entities referenced by event_entities or core labs exist in Library
    for eid in ("org_anthropic", "org_openai", "org_google_deepmind"):
        ent = snapshot.entities.get(eid)
        if ent:
            entry = ensure_profile(
                eid,
                name=ent["name"],
                kind="organization",
                origin="observatory",
                status="deep_reviewed",
                auto_capture="manual_rss_verified" if eid in PRESET_FEED_BY_PROFILE else "unverified",
            )
            if ent.get("url"):
                append_channel(
                    entry,
                    channel_id=f"ent_{eid}_site",
                    kind="website",
                    url=ent["url"],
                    evidence_url=ent["url"],
                )

    # 5. Attach the 11 Source-Atlas deep researcher notes & ensure all curated Observatory subjects exist
    for pid, meta in note_meta_by_profile.items():
        entry = ensure_profile(
            pid,
            name=meta["name"],
            kind=meta["kind"],
            origin="observatory",
            checked_on=meta["checkedOn"],
            status="deep_reviewed",
        )
        entry["linkedNoteItemId"] = meta["noteItemId"]
        for idx, url in enumerate(meta["urls"][:4]):
            append_channel(
                entry,
                channel_id=f"note_{pid}_{idx}",
                kind=_normalize_channel_kind("website", url),
                url=url,
                evidence_url=url,
            )

    # 5b. Ensure every curated Observatory dossier subject (e.g. Julian Shun for talk_host) is present
    for pid, dossier in CURATED_DOSSIERS.items():
        entry = ensure_profile(
            pid,
            name=dossier["name"],
            kind=dossier["kind"],
            origin="observatory",
            checked_on=dossier["checkedOn"],
            status=dossier["status"],
            auto_capture=dossier["autoCapture"],
            why=dossier["why"],
            topics=dossier["topics"],
        )
        if dossier.get("noteItemId") and not entry.get("linkedNoteItemId") and pid in note_meta_by_profile:
            entry["linkedNoteItemId"] = dossier["noteItemId"]

    # 6. Attach verified manual RSS feed URLs from public-presets.json where applicable
    for pid, feed_url in PRESET_FEED_BY_PROFILE.items():
        if pid in catalog:
            catalog[pid]["refreshFeedUrl"] = feed_url
            append_channel(
                catalog[pid],
                channel_id=f"preset_rss_{pid}",
                kind="rss",
                url=feed_url,
                evidence_url=feed_url,
            )

    return catalog


class WorkspaceReadingStream:
    """Real personal-workspace Reading Stream backed by read-only D1 source + writable D2 overlay."""

    def __init__(
        self,
        source_root: Path,
        overlay_root: Path,
        *,
        atlas_dir: Path | None = None,
    ) -> None:
        self.source_root = Path(source_root).expanduser().resolve()
        self.overlay_root = Path(overlay_root).expanduser().resolve()
        assert_safe_overlay_root(self.overlay_root, self.source_root)
        self.atlas_dir = Path(atlas_dir).resolve() if atlas_dir else SOURCE_ATLAS_DIR

        # Writable D2 overlay store (never inside ~/.local/share/getinformation)
        self.store = WorkbenchStore(self.overlay_root)
        with self.store.connection() as c:
            c.executescript(OVERLAY_HIGHLIGHTS_SCHEMA)
            c.executescript(LIBRARY_SCHEMA)
            c.executescript(OBSERVATORY_OVERLAY_SCHEMA)
            c.execute(
                "CREATE TABLE IF NOT EXISTS wb_stream_view (id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL)"
            )

        self._lock = Lock()
        self._catalog_rev = 0
        self._score_cache_key: Any = None
        self._score_cache_val: dict[str, Any] | None = None

        self.snapshot: _ReadOnlySnapshot = _read_readonly_source_workspace(self.source_root)
        self.atlas_notes, self.atlas_note_bodies, self.atlas_note_hashes, self.note_meta_by_profile = (
            _load_source_atlas_notes(self.atlas_dir)
        )
        self.library_catalog: dict[str, dict[str, Any]] = _build_unified_library_catalog(
            self.snapshot, self.atlas_dir, self.note_meta_by_profile
        )
        self._seed_initial_follows()
        self.logos: dict[str, Any] = {k: ("image/svg+xml", v) for k, v in PORTABLE_SVG_LOGOS.items()}
        self._reload_catalog(reveal_all_initial=True)

    def _seed_initial_follows(self) -> None:
        with self.store.connection() as c:
            existing = c.execute("SELECT COUNT(*) FROM wb_stream_library_profiles").fetchone()[0]
            if existing > 0:
                return
            for pid in STARTER_FOLLOW_IDS:
                entry = self.library_catalog.get(pid)
                if entry is not None:
                    c.execute(
                        "INSERT OR IGNORE INTO wb_stream_library_profiles VALUES (?, ?, ?)",
                        (entry["id"], entry["name"], entry["kind"]),
                    )

    def _load_overlay_items(self) -> tuple[list[dict[str, Any]], dict[str, str], dict[str, str]]:
        """Read newly manually refreshed public articles persisted in overlay_store."""
        items: list[dict[str, Any]] = []
        bodies: dict[str, str] = {}
        hashes: dict[str, str] = {}
        with self.store.connection() as c:
            rows = c.execute(
                """
                SELECT i.id, i.url, i.version_id, i.title, i.author, i.source_id, i.source_label,
                       i.published_at, i.captured_at, i.origin,
                       d.privacy_scope, d.publisher,
                       r.object_path, r.representation_sha256
                FROM wb_items i
                LEFT JOIN source_document_records_v2 d ON d.id = i.document_id
                LEFT JOIN source_document_representations_v2 r
                  ON r.original_version_id = i.version_id AND r.representation_type = 'clean_markdown'
                ORDER BY COALESCE(i.published_at, i.captured_at) DESC, i.id ASC
                """
            ).fetchall()
        for row in rows:
            body = _safe_read_object(self.store.objects, row["object_path"]) or ""
            body_hash = row["representation_sha256"] or hashlib.sha256(body.encode("utf-8")).hexdigest()
            publisher = row["source_label"] or row["publisher"] or "Public Web"
            origin = row["origin"] or "workspace_refresh"
            privacy_scope: Literal["public", "private"] = (
                "private" if row["privacy_scope"] == "private" else "public"
            )
            kind = _classify_item_kind(
                url=row["url"],
                origin=origin,
                source_label=publisher,
                title=row["title"] or "",
            )
            logo_key = _publisher_logo_key(publisher, row["url"])
            pub_at = row["published_at"] or (row["captured_at"][:10] if row["captured_at"] else None)
            item_id = row["id"]
            items.append({
                "id": item_id,
                "versionId": row["version_id"],
                "kind": kind,
                "publisher": publisher,
                "title": row["title"] or "(Untitled)",
                "url": row["url"],
                "publishedAt": pub_at,
                "author": row["author"],
                "avatarUrl": f"{PREFIX}/logos/{logo_key}" if logo_key else None,
                "versionLabel": "手动刷新 · 增量副本",
                "privacyScope": privacy_scope,
                "origin": origin,
                "sourceId": row["source_id"],
                "sections": _normalize_sections(body),
                "sectionsLoaded": True,
                "citations": [],
            })
            bodies[item_id] = body
            hashes[item_id] = body_hash
        return items, bodies, hashes

    def _reload_catalog(self, *, reveal_all_initial: bool = False) -> None:
        overlay_items, overlay_bodies, overlay_hashes = self._load_overlay_items()
        overlay_urls = {
            canonicalize_url(it["url"]) for it in overlay_items if it.get("url")
        }

        merged: list[dict[str, Any]] = []
        bodies: dict[str, str] = {}
        hashes: dict[str, str] = {}

        # 1. Newly manually refreshed overlay items first (superseding any older archive URL)
        for it in overlay_items:
            merged.append(it)
            bodies[it["id"]] = overlay_bodies[it["id"]]
            hashes[it["id"]] = overlay_hashes[it["id"]]

        # 2. Read-only personal workspace items (151 items in lean-v01)
        for it in self.snapshot.items:
            url = it.get("url")
            if url and canonicalize_url(url) in overlay_urls:
                continue
            merged.append(it)
            bodies[it["id"]] = self.snapshot.bodies_by_id[it["id"]]
            hashes[it["id"]] = self.snapshot.body_hash_by_id[it["id"]]

        # 3. 9 rescued Source-Atlas deep researcher notes
        for it in self.atlas_notes:
            merged.append(it)
            bodies[it["id"]] = self.atlas_note_bodies[it["id"]]
            hashes[it["id"]] = self.atlas_note_hashes[it["id"]]

        # Sort cleanly: public items (including newly refreshed) newest first, then local-only private items
        public_items = [x for x in merged if x.get("privacyScope") != "private"]
        private_items = [x for x in merged if x.get("privacyScope") == "private"]
        public_items.sort(
            key=lambda x: (
                1 if x.get("origin") == "workspace_refresh" else 0,
                str(x.get("publishedAt") or ""),
                x["id"],
            ),
            reverse=True,
        )
        private_items.sort(key=lambda x: (str(x.get("publishedAt") or ""), x["id"]), reverse=True)
        ordered = [*public_items, *private_items]

        # Build lightweight stream graph (publishers + event_entities + atlas note links)
        nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, Any]] = []
        pub_node_ids: dict[str, str] = {}
        for it in ordered:
            pub = it["publisher"]
            pub_id = pub_node_ids.get(pub)
            if pub_id is None:
                pub_id = "org-" + hashlib.sha256(pub.encode("utf-8")).hexdigest()[:12]
                pub_node_ids[pub] = pub_id
                nodes[pub_id] = {
                    "id": pub_id,
                    "label": pub,
                    "kind": "publisher",
                    "entityType": "organization",
                    "avatarUrl": it.get("avatarUrl"),
                }
            it["sourceOrganizationId"] = pub_id
            nodes[it["id"]] = {
                "id": it["id"],
                "label": it["title"],
                "kind": it["kind"],
            }
            edges.append({
                "source": pub_id,
                "target": it["id"],
                "kind": "published",
                "label": "发布",
                "citation": None,
            })

        self.items = ordered
        self.bodies_by_id = bodies
        self.body_hash_by_id = hashes
        self.by_id = {it["id"]: it for it in ordered}
        self.ids = list(self.by_id)
        self.known_urls = {
            canonicalize_url(it["url"]) for it in ordered if it.get("url")
        }
        self.graph = {"nodes": list(nodes.values()), "edges": edges}
        self.search_tool = StreamSearchTool(self.items)
        self._catalog_rev += 1
        self._score_cache_key = None

        with self.store.connection() as c:
            row = c.execute("SELECT state FROM wb_stream_view WHERE id=1").fetchone()
            if row is None:
                initial = {
                    "revealedIds": list(self.ids),
                    "readIds": [],
                    "savedIds": [],
                    "bookmarks": [],
                    "notes": [],
                    "hand": "right",
                }
                c.execute("INSERT INTO wb_stream_view VALUES(1, ?)", (json.dumps(initial, ensure_ascii=False),))
            elif reveal_all_initial:
                # Ensure all archive/source-atlas items already present on startup are revealed
                st = json.loads(row[0])
                revealed = set(st.get("revealedIds") or [])
                changed = False
                for it in self.items:
                    if it.get("origin") != "workspace_refresh" and it["id"] not in revealed:
                        st.setdefault("revealedIds", []).append(it["id"])
                        revealed.add(it["id"])
                        changed = True
                if changed:
                    c.execute("UPDATE wb_stream_view SET state=? WHERE id=1", (json.dumps(st, ensure_ascii=False),))

    def state(self, c: sqlite3.Connection) -> dict[str, Any]:
        return json.loads(c.execute("SELECT state FROM wb_stream_view WHERE id=1").fetchone()[0])

    def _serialize_item_for_view(self, item: dict[str, Any], *, include_sections: bool) -> dict[str, Any]:
        if include_sections:
            return {**item, "sectionsLoaded": True}
        return {
            **item,
            "sections": [],
            "sectionsLoaded": False,
        }

    def workspace_summary(self) -> dict[str, Any]:
        pub_count = sum(1 for i in self.items if i.get("privacyScope") != "private")
        priv_count = sum(1 for i in self.items if i.get("privacyScope") == "private")
        atlas_count = len(_load_atlas_catalog_rows(self.atlas_dir))
        return {
            "mode": "workspace",
            "sourceRoot": str(self.source_root),
            "overlayRoot": str(self.overlay_root),
            "readOnlySource": True,
            "totalItems": len(self.items),
            "publicItems": pub_count,
            "privateItems": priv_count,
            "sourceAtlasCount": atlas_count,
            "sourceAtlasNotesCount": len(self.atlas_notes),
            "presetCount": len(load_presets()),
        }

    def view(self, *, active_id: str | None = None, include_all_sections: bool = False) -> dict[str, Any]:
        with self.store.connection() as c:
            st = self.state(c)
        inline_ids = set(self.ids[:INLINE_SECTIONS_LIMIT])
        if active_id and active_id in self.by_id:
            inline_ids.add(active_id)
        for saved_id in (st.get("savedIds") or [])[:5]:
            if saved_id in self.by_id:
                inline_ids.add(saved_id)
        serialized = [
            self._serialize_item_for_view(it, include_sections=include_all_sections or it["id"] in inline_ids)
            for it in self.items
        ]
        return {
            "items": serialized,
            "graph": self.graph,
            "state": st,
            "workspace": self.workspace_summary(),
        }

    def item_detail(self, item_id: str, version_id: str | None = None) -> dict[str, Any]:
        item = self.by_id.get(item_id)
        if item is None:
            raise HTTPException(404, "Unknown item")
        if version_id is not None and version_id != item["versionId"]:
            raise HTTPException(409, "This page belongs to a different version")
        return {**item, "sectionsLoaded": True}

    def exact_item(self, ref: PageRef) -> dict[str, Any]:
        item = self.by_id.get(ref.itemId)
        if item is None:
            raise HTTPException(404, "Unknown item")
        if ref.versionId != item["versionId"]:
            raise HTTPException(409, "This page belongs to a different version")
        return item

    def article(self, request: ArticleRequest) -> ArticleOutline | ArticleNotHandled:
        item = self.exact_item(request.active)
        query = " ".join(request.query.rstrip("。？?！!.").split())
        if not (OUTLINE_ZH.fullmatch(query) or OUTLINE_EN.fullmatch(query)):
            return ArticleNotHandled()
        return ArticleOutline(
            active=request.active,
            title=item["title"],
            sections=[OutlineSection(sectionId=s["id"], heading=s["heading"]) for s in item["sections"]],
        )

    def context(self, request: WorkspaceContextRequest) -> ReadingStreamContext:
        if request.open and not request.includeOpen:
            raise HTTPException(422, "Open pages require explicit consent")

        def resolve(ref: PageRef) -> ContextPage:
            item = self.exact_item(ref)
            return ContextPage(
                itemId=item["id"],
                versionId=item["versionId"],
                title=item["title"],
                kind=item["kind"],
                publisher=item["publisher"],
                url=item.get("url"),
            )

        active = resolve(request.active)
        others: dict[str, ContextPage] = {}
        for ref in request.open:
            page = resolve(ref)
            if page.itemId != active.itemId:
                others[page.itemId] = page
        return ReadingStreamContext(active=active, open=list(others.values()), includeOpen=request.includeOpen)

    def action(self, a: Action) -> dict[str, Any]:
        with self.store.connection() as c:
            c.execute("BEGIN IMMEDIATE")
            state = self.state(c)
            if a.type == "reveal":
                state["revealedIds"].extend(i for i in self.ids if i not in state["revealedIds"])
            elif a.type == "hand":
                if a.value not in ("left", "right"):
                    raise HTTPException(422, "Expected left or right")
                state["hand"] = a.value
            else:
                item = self.by_id.get(a.itemId)
                if item is None:
                    raise HTTPException(404, "Unknown item")
                if a.versionId != item["versionId"]:
                    raise HTTPException(409, "This action belongs to a different version")
                target = {"itemId": item["id"], "versionId": item["versionId"]}
                if a.type == "note":
                    if not isinstance(a.value, str) or len(a.value) > 4000:
                        raise HTTPException(422, "Expected a draft of at most 4000 characters")
                    state["notes"] = [n for n in state["notes"] if not all(n[k] == v for k, v in target.items())]
                    if text := a.value.strip():
                        state["notes"].append({**target, "text": text})
                else:
                    enabled = True if a.type == "read" and a.value is None else a.value
                    if type(enabled) is not bool:
                        raise HTTPException(422, "Expected an explicit boolean")
                    if a.type == "bookmark":
                        if a.sectionId not in {s["id"] for s in item["sections"]}:
                            raise HTTPException(404, "Section not found on this version")
                        field, value = "bookmarks", {**target, "sectionId": a.sectionId}
                    else:
                        field, value = ("readIds" if a.type == "read" else "savedIds"), item["id"]
                    values = state[field]
                    if enabled and value not in values:
                        values.append(value)
                    if not enabled and value in values:
                        values.remove(value)
            c.execute("UPDATE wb_stream_view SET state=? WHERE id=1", (json.dumps(state, ensure_ascii=False),))
        return {"state": state}

    def read_library_snapshot(self) -> dict[str, Any]:
        """Return followed profiles (persisted in overlay) and Source-Atlas / directory candidates."""
        profiles: list[dict[str, Any]] = []
        saved_ids: set[str] = set()
        with self.store.connection() as c:
            all_progress = load_all_reading_progress(c)
            all_custom = load_all_custom_dossiers(c)
            rows = c.execute("SELECT id, name, kind FROM wb_stream_library_profiles ORDER BY rowid").fetchall()
            for row in rows:
                pid = row["id"]
                saved_ids.add(pid)
                profiles.append(
                    self._materialize_profile(
                        c,
                        pid,
                        fallback_row=dict(row),
                        followed=True,
                        progress_override=all_progress.get(pid),
                        custom_dossier_override=all_custom.get(pid),
                    )
                )

        candidates: list[dict[str, Any]] = []
        for pid, entry in self.library_catalog.items():
            if pid not in saved_ids:
                candidates.append(
                    enrich_profile_with_observatory(
                        {**entry, "followed": False},
                        profiles_by_id=self.library_catalog,
                        reading_progress=all_progress.get(pid),
                        custom_dossier=all_custom.get(pid),
                    )
                )
        # Put deep_reviewed and linked-note entries ahead of bare candidates
        candidates.sort(
            key=lambda p: (
                0 if p.get("linkedNoteItemId") else 1,
                0 if p.get("status") == "deep_reviewed" else 1,
                p["name"].casefold(),
            )
        )
        return {"profiles": profiles, "candidates": candidates}

    def materialize_profile_any(self, profile_id: str) -> dict[str, Any]:
        """Materialize either a followed overlay profile or a catalog candidate with live progress."""
        with self.store.connection() as c:
            rec = c.execute(
                "SELECT id, name, kind FROM wb_stream_library_profiles WHERE id=?",
                (profile_id,),
            ).fetchone()
            if rec is not None:
                return self._materialize_profile(c, profile_id, fallback_row=dict(rec), followed=True)
            entry = self.library_catalog.get(profile_id)
            if entry is None:
                raise HTTPException(404, "Library object not found.")
            return enrich_profile_with_observatory(
                {**entry, "followed": False},
                profiles_by_id=self.library_catalog,
                reading_progress=load_reading_progress(c, profile_id),
                custom_dossier=load_custom_dossier(c, profile_id),
            )

    def _materialize_profile(
        self,
        c: sqlite3.Connection,
        profile_id: str,
        *,
        fallback_row: dict[str, Any] | None = None,
        followed: bool = True,
        progress_override: dict[str, bool] | None = None,
        custom_dossier_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        row = fallback_row
        if row is None:
            rec = c.execute("SELECT id, name, kind FROM wb_stream_library_profiles WHERE id=?", (profile_id,)).fetchone()
            if rec is None:
                raise HTTPException(404, "Library object not found.")
            row = dict(rec)
        channel_meta = load_channel_meta(c, profile_id)
        extra_channels = apply_channel_meta(
            [
                dict(r, evidenceUrl=None)
                for r in c.execute(
                    "SELECT id, kind, url FROM wb_stream_library_channels WHERE profile_id=? ORDER BY rowid",
                    (profile_id,),
                )
            ],
            channel_meta,
        )
        feed_activity = [
            json.loads(r[0])
            for r in c.execute(
                "SELECT entry FROM wb_stream_library_feed_activity WHERE profile_id=?",
                (profile_id,),
            )
        ]
        progress = progress_override if progress_override is not None else load_reading_progress(c, profile_id)
        custom_dossier = (
            custom_dossier_override
            if custom_dossier_override is not None
            else load_custom_dossier(c, profile_id)
        )
        preset = self.library_catalog.get(profile_id)
        if preset:
            channels = [*preset["channels"], *extra_channels]
            refresh_feed = preset.get("refreshFeedUrl") or next(
                (ch["url"] for ch in channels if ch.get("kind") == "rss"),
                None,
            )
            activity = sorted(
                [*preset.get("activity", []), *feed_activity],
                key=lambda e: str(e.get("publishedAt") or ""),
                reverse=True,
            )
            result = {
                **preset,
                "channels": channels,
                "activity": activity,
                "followed": followed,
            }
            if refresh_feed:
                result["refreshFeedUrl"] = refresh_feed
            return enrich_profile_with_observatory(
                result,
                profiles_by_id=self.library_catalog,
                reading_progress=progress,
                custom_dossier=custom_dossier,
            )

        refresh_feed = next(
            (
                ch["url"]
                for ch in extra_channels
                if ch.get("kind") == "rss" and ch.get("captureStatus") == "rss_verified"
            ),
            next((ch["url"] for ch in extra_channels if ch.get("kind") == "rss"), None),
        )
        result = {
            "id": row["id"],
            "name": row["name"],
            "kind": row["kind"],
            "origin": (custom_dossier or {}).get("origin") or "manual",
            "checkedOn": (custom_dossier or {}).get("checkedOn"),
            "status": (custom_dossier or {}).get("status") or "candidate",
            "autoCapture": (custom_dossier or {}).get("autoCapture") or "unverified",
            "why": (custom_dossier or {}).get("why"),
            "topics": (custom_dossier or {}).get("topics") or [],
            "channels": extra_channels,
            "activity": sorted(feed_activity, key=lambda e: str(e.get("publishedAt") or ""), reverse=True),
            "followed": followed,
        }
        if refresh_feed:
            result["refreshFeedUrl"] = refresh_feed
        return enrich_profile_with_observatory(
            result,
            profiles_by_id=self.library_catalog,
            reading_progress=progress,
            custom_dossier=custom_dossier,
        )

    def score_items_cached(self) -> dict[str, Any]:
        with self.store.connection() as c:
            st = self.state(c)
        lib = self.read_library_snapshot()
        cache_key = (
            self._catalog_rev,
            tuple(sorted(st.get("savedIds") or [])),
            len(st.get("bookmarks") or []),
            len(st.get("notes") or []),
            tuple(p["id"] for p in lib["profiles"]),
        )
        if self._score_cache_key == cache_key and self._score_cache_val is not None:
            return self._score_cache_val
        scored = score_stream_items(
            self.items,
            self.graph,
            st,
            library_profiles=lib["profiles"],
        )
        self._score_cache_key = cache_key
        self._score_cache_val = scored
        return scored

    def build_entity_graph(self, *, center: str | None = None) -> dict[str, Any]:
        """Build a bounded, honest entity & watched-object graph over real personal workspace data."""
        lib = self.read_library_snapshot()
        followed_profiles = lib["profiles"]
        enriched_by_id = {p["id"]: p for p in [*lib["profiles"], *lib["candidates"]]}
        scores_report = self.score_items_cached()
        score_by_id = {row["itemId"]: row for row in scores_report["items"]}

        nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, Any]] = []
        seen_edges: set[tuple[str, str, str]] = set()

        def add_edge(
            eid: str,
            source: str,
            target: str,
            *,
            kind: str,
            epistemic: Literal["supported", "inference", "semantic", "candidate", "hypothesis"],
            perspectives: list[str],
            label: str,
            note: str,
            citation: dict[str, Any] | None = None,
            relation_type: str | None = None,
            source_url: str | None = None,
            checked_on: str | None = None,
            is_collaboration: bool | None = None,
        ) -> None:
            key = (source, target, relation_type or kind)
            if key in seen_edges or source == target:
                return
            seen_edges.add(key)
            edge_obj: dict[str, Any] = {
                "id": eid,
                "source": source,
                "target": target,
                "kind": kind,
                "epistemic": epistemic,
                "perspectives": perspectives,
                "label": label,
                "note": note,
                "citation": citation,
            }
            if relation_type is not None:
                edge_obj["relationType"] = relation_type
            if source_url is not None:
                edge_obj["sourceUrl"] = source_url
            if checked_on is not None:
                edge_obj["checkedOn"] = checked_on
            if is_collaboration is not None:
                edge_obj["isCollaboration"] = is_collaboration
            edges.append(edge_obj)

        def add_item_node(item: dict[str, Any]) -> None:
            nid = item["id"]
            if nid in nodes:
                return
            sc = score_by_id.get(nid)
            priv_tag = " · 仅本地" if item.get("privacyScope") == "private" else ""
            nodes[nid] = {
                "id": nid,
                "label": item["title"],
                "kind": item["kind"],
                "subtitle": f"{item['publisher']} · {item.get('publishedAt') or ''}{priv_tag}",
                "versionId": item["versionId"],
                "url": item.get("url"),
                "avatarUrl": item.get("avatarUrl"),
                "kernelScore": sc["probability"] if sc else None,
                "tier": sc["tier"] if sc else None,
                "kernelSummary": sc["summary"] if sc else None,
            }

        def add_profile_node(prof: dict[str, Any]) -> None:
            pid = prof["id"]
            channels = prof.get("channels") or []
            activity = prof.get("activity") or []
            followed = bool(prof.get("followed"))
            missing: list[str] = []
            kinds_present = {ch.get("kind") for ch in channels}
            if prof.get("autoCapture", "unverified") == "unverified":
                missing.append("自动采集状态：unverified（需核验公开 RSS/API 与 robots）")
            if "rss" not in kinds_present and not prof.get("refreshFeedUrl"):
                missing.append("未绑定可手动刷新的公开 RSS/Atom 源")
            if "github" not in kinds_present:
                missing.append("GitHub 仓库渠道未核验")
            if "scholar" not in kinds_present and prof.get("kind") == "person":
                missing.append("Google Scholar 档案未绑定")
            status_label = "精核档案" if prof.get("status") == "deep_reviewed" else "候选对象"
            subtitle = (
                f"{'已关注' if followed else status_label} · {len(channels)} 个渠道"
                + (f" · {prof['why']}" if prof.get("why") else "")
            )
            nodes[pid] = {
                "id": pid,
                "label": prof["name"],
                "kind": prof.get("kind", "person"),
                "subtitle": subtitle[:180],
                "watched": followed,
                "origin": prof.get("origin"),
                "checkedOn": prof.get("checkedOn"),
                "channels": channels,
                "activity": activity,
                "missingChannels": missing,
            }

        # 1. Include all followed Library profiles + all curated Observatory dossier subjects
        featured_profiles: dict[str, dict[str, Any]] = {p["id"]: p for p in followed_profiles}
        for pid in (*self.note_meta_by_profile.keys(), *CURATED_DOSSIERS.keys()):
            if pid not in featured_profiles and pid in enriched_by_id:
                featured_profiles[pid] = enriched_by_id[pid]
        if center and center not in featured_profiles and center in enriched_by_id:
            featured_profiles[center] = enriched_by_id[center]

        for prof in featured_profiles.values():
            add_profile_node(prof)

        # 1b. Explainable Observatory cross-object relationships (thematic_contrast, talk_host, homonym_distinction, source_lineage)
        for rel in OBSERVATORY_RELATIONS:
            src_id, tgt_id = rel["source"], rel["target"]
            if src_id in nodes and tgt_id in nodes:
                note_item = self.by_id.get(rel.get("noteItemId") or "")
                citation = None
                if note_item and note_item.get("sections"):
                    first_sec = note_item["sections"][0]
                    quote = (first_sec["body"].splitlines()[0][:140] if first_sec.get("body") else "").strip()
                    if quote:
                        citation = {
                            "itemId": note_item["id"],
                            "versionId": note_item["versionId"],
                            "sectionId": first_sec["id"],
                            "quote": quote,
                            "label": note_item["title"],
                        }
                add_edge(
                    rel["id"],
                    src_id,
                    tgt_id,
                    kind=rel["relationType"],
                    epistemic=rel["epistemic"],
                    perspectives=list(rel["perspectives"]),
                    label=rel["label"],
                    note=rel["note"],
                    citation=citation,
                    relation_type=rel["relationType"],
                    source_url=rel["sourceUrl"],
                    checked_on=rel["checkedOn"],
                    is_collaboration=rel["isCollaboration"],
                )

        # 2. Grounded event_entities links from lean-v01 read-only DB (e.g. Anthropic articles -> org_anthropic)
        for idx, ee in enumerate(self.snapshot.event_entities):
            item = self.by_id.get(ee["eventId"])
            eid = ee["entityId"]
            if not item:
                continue
            if eid not in nodes:
                if eid in enriched_by_id:
                    add_profile_node(enriched_by_id[eid])
                elif eid in self.snapshot.entities:
                    ent = self.snapshot.entities[eid]
                    nodes[eid] = {
                        "id": eid,
                        "label": ent["name"],
                        "kind": _normalize_profile_kind(ent.get("entityType")),
                        "subtitle": f"本地档案实体 · {ent.get('entityType')}",
                        "url": ent.get("url"),
                        "watched": False,
                        "missingChannels": ["自动采集状态：unverified"],
                    }
            if eid in nodes:
                add_item_node(item)
                add_edge(
                    f"e_ee_{idx}",
                    eid,
                    item["id"],
                    kind="published",
                    epistemic="supported",
                    perspectives=["evidence", "knowledge"],
                    label="官方来源归属",
                    note=f"依据本地数据库 event_entities（role={ee.get('role') or 'source'}）与精确版本 {item['versionId']}。",
                    citation=None,
                    relation_type="official_source",
                    source_url=item.get("url"),
                    checked_on=item.get("publishedAt"),
                )

        # 3. Curated Source-Atlas deep notes (supported links: profile -> atlas-note-*)
        for pid, meta in self.note_meta_by_profile.items():
            note_item = self.by_id.get(meta["noteItemId"])
            if note_item and pid in nodes:
                add_item_node(note_item)
                first_sec = note_item["sections"][0] if note_item["sections"] else None
                quote = (first_sec["body"].splitlines()[0][:140] if first_sec else "") if first_sec else ""
                citation = (
                    {
                        "itemId": note_item["id"],
                        "versionId": note_item["versionId"],
                        "sectionId": first_sec["id"],
                        "quote": quote,
                        "label": note_item["title"],
                    }
                    if first_sec and quote
                    else None
                )
                add_edge(
                    f"e_atlas_note_{pid}",
                    pid,
                    note_item["id"],
                    kind="cites",
                    epistemic="supported",
                    perspectives=["knowledge", "evidence", "progress"],
                    label="Source Atlas 深研档案",
                    note=f"来自仓库人工核查档案（核查日 {meta['checkedOn']}），点击可回到原文版本。",
                    citation=citation,
                    relation_type="official_source",
                    source_url=meta["urls"][0] if meta["urls"] else None,
                    checked_on=meta["checkedOn"],
                )

        # 4. Top publishers & their saved articles (plus any requested center item's publisher)
        items_by_pub: dict[str, list[dict[str, Any]]] = {}
        for it in self.items:
            items_by_pub.setdefault(it["publisher"], []).append(it)
        top_pubs = sorted(
            items_by_pub.items(),
            key=lambda kv: (0 if kv[0] != "Historical recovery / Private local" else 1, -len(kv[1]), kv[0]),
        )[:12]
        top_pub_names = {name for name, _ in top_pubs}
        if center and center in self.by_id:
            top_pub_names.add(self.by_id[center]["publisher"])
            add_item_node(self.by_id[center])

        for pub_name in top_pub_names:
            pub_items = items_by_pub.get(pub_name) or []
            if not pub_items:
                continue
            pub_id = pub_items[0].get("sourceOrganizationId") or (
                "org-" + hashlib.sha256(pub_name.encode("utf-8")).hexdigest()[:12]
            )
            if pub_id not in nodes:
                avatar = next((i["avatarUrl"] for i in pub_items if i.get("avatarUrl")), None)
                nodes[pub_id] = {
                    "id": pub_id,
                    "label": pub_name,
                    "kind": "organization",
                    "subtitle": f"本地归档来源 · {len(pub_items)} 篇收录",
                    "avatarUrl": avatar,
                    "watched": False,
                    "channels": (
                        [{"kind": "website", "url": pub_items[0]["url"], "evidenceUrl": pub_items[0]["url"]}]
                        if pub_items[0].get("url")
                        else []
                    ),
                    "missingChannels": ["自动轮询未开启（仅手动刷新）"],
                }
            for idx, it in enumerate(pub_items[:6]):
                add_item_node(it)
                add_edge(
                    f"e_pub_{pub_id}_{idx}",
                    pub_id,
                    it["id"],
                    kind="published",
                    epistemic="supported",
                    perspectives=["knowledge", "evidence"],
                    label="收录原文",
                    note=f"来自本地工作区只读归档（版本 {it['versionId']}）。",
                    citation=None,
                )

        # 5. Honest candidate attention links between followed profiles and matching archived items
        for prof in followed_profiles:
            pid = prof["id"]
            name_token = prof["name"].split("(")[0].strip().casefold()
            channel_hosts = {
                (urlsplit(ch["url"]).hostname or "").casefold()
                for ch in (prof.get("channels") or [])
                if ch.get("url")
            }
            channel_hosts -= {"github.com", "x.com", "twitter.com", "scholar.google.com", "arxiv.org", ""}
            matched_count = 0
            for it in self.items:
                if it.get("origin") == "source_atlas":
                    continue
                it_host = (urlsplit(it.get("url") or "").hostname or "").casefold()
                haystack = f"{it['title']} {it['publisher']} {it.get('author') or ''}".casefold()
                domain_match = bool(it_host and it_host in channel_hosts)
                name_match = len(name_token) >= 5 and name_token in haystack
                if not (domain_match or name_match):
                    continue
                add_item_node(it)
                add_edge(
                    f"e_cand_{pid}_{it['id']}",
                    pid,
                    it["id"],
                    kind="watched_topic",
                    epistemic="candidate",
                    perspectives=["attention", "knowledge"],
                    label="候选信源关联" if domain_match else "候选人物/机构线索",
                    note=(
                        f"域名 {it_host} 与关注档案渠道一致；属候选关联，尚未做人工身份复核。"
                        if domain_match
                        else f"标题/发布方包含「{prof['name'].split('(')[0].strip()}」线索；属候选关联，非已证事实边。"
                    ),
                    citation=None,
                )
                matched_count += 1
                if matched_count >= 5:
                    break

        default_center = (
            center
            if center and center in nodes
            else next((pid for pid in ("org_anthropic", "person_lilian_weng", "atlas_neo_thinking_machines") if pid in nodes), "")
            or next(iter(nodes), "")
        )
        return {
            "contractVersion": "orbisarium-entity-graph.v1",
            "defaultCenterId": default_center,
            "perspectives": [
                {"id": "all", "label": "全部视角"},
                {"id": "evidence", "label": "证据视角"},
                {"id": "knowledge", "label": "知识视角"},
                {"id": "progress", "label": "研究进度"},
                {"id": "attention", "label": "个人关注"},
            ],
            "nodes": list(nodes.values()),
            "edges": edges,
            "kernelScores": scores_report,
        }


def _install_workspace_highlights(app, stream: WorkspaceReadingStream, prefix: str) -> None:
    """Version-bound UTF-16 passage highlights stored strictly in overlay DB, projecting source annotations read-only."""

    def block_index(item: dict[str, Any]) -> tuple[str, dict[tuple[str, str], tuple[str, str]], dict[str, tuple[str, str]]]:
        body = stream.bodies_by_id.get(item["id"], "")
        body_hash = stream.body_hash_by_id.get(item["id"]) or hashlib.sha256(body.encode("utf-8")).hexdigest()
        sections = item["sections"]
        try:
            spans = _source_spans(body, sections)
            blocks = {
                spans[line]: (line, text)
                for line, text in annotation_blocks(body).items()
                if line in spans
            }
            return body_hash, blocks, spans
        except HTTPException:
            # Fallback to section-local block offsets when source markdown has edge formatting
            blocks = {
                (s["id"], line): (line, text)
                for s in sections
                for line, text in annotation_blocks(s["body"]).items()
            }
            return body_hash, blocks, {}

    def list_highlights(
        item: dict[str, Any],
        body_hash: str,
        blocks: dict[tuple[str, str], tuple[str, str]],
        spans: dict[str, tuple[str, str]],
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        # 1. Read-only annotations from source_root (never mutated)
        for src_ann in stream.snapshot.annotations_by_item.get(item["id"], []):
            current = (src_ann["versionId"], src_ann["bodyHash"]) == (item["versionId"], body_hash)
            section_id, rel_line = spans.get(src_ann["blockId"], (None, None)) if current else (None, None)
            rows.append({
                "id": src_ann["id"],
                "versionId": src_ann["versionId"],
                "sectionId": section_id,
                "blockId": rel_line,
                "startOffset": src_ann["startOffset"],
                "endOffset": src_ann["endOffset"],
                "quoteText": src_ann["quoteText"],
                "note": src_ann["note"],
                "stale": not current,
                "readOnly": True,
            })

        # 2. Writable highlights stored in overlay_store
        with stream.store.connection() as db:
            overlay_rows = db.execute(
                """SELECT id, version_id, body_hash, section_id, block_id, start_offset, end_offset, quote_text, note
                   FROM wb_workspace_highlights WHERE item_id=? ORDER BY rowid ASC""",
                (item["id"],),
            ).fetchall()
        for r in overlay_rows:
            current = (r["version_id"], r["body_hash"]) == (item["versionId"], body_hash)
            rows.append({
                "id": r["id"],
                "versionId": r["version_id"],
                "sectionId": r["section_id"] if current else None,
                "blockId": r["block_id"] if current else None,
                "startOffset": int(r["start_offset"]),
                "endOffset": int(r["end_offset"]),
                "quoteText": r["quote_text"],
                "note": r["note"],
                "stale": not current,
            })

        for row in rows:
            block = blocks.get((row["sectionId"], row["blockId"])) if row["sectionId"] and row["blockId"] else None
            row["blockText"] = block[1] if block and not row["stale"] else None
        return rows

    @app.post(prefix + "/highlights")
    def highlights(request: HighlightCommand):
        item = stream.exact_item(request)
        body_hash, blocks, spans = block_index(item)
        if isinstance(request, CreatePassage):
            block = blocks.get((request.sectionId, request.blockId))
            if not block or hashlib.sha256(block[1].encode("utf-8")).hexdigest() != request.blockHash:
                raise HTTPException(409, "Rendered block does not match this source block")
            raw = block[1].encode("utf-16-le")
            start, end = request.startOffset * 2, request.endOffset * 2
            if end > len(raw) or start >= end or raw[start:end] != request.quoteText.encode("utf-16-le"):
                raise HTTPException(409, "Passage does not match this exact source version")
            now = utc_now()
            with stream.store.connection() as db:
                db.execute(
                    """INSERT INTO wb_workspace_highlights (
                        id, item_id, version_id, body_hash, section_id, block_id,
                        start_offset, end_offset, quote_text, note, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)""",
                    (
                        uuid4().hex,
                        item["id"],
                        item["versionId"],
                        body_hash,
                        request.sectionId,
                        request.blockId,
                        request.startOffset,
                        request.endOffset,
                        request.quoteText,
                        now,
                        now,
                    ),
                )
        elif isinstance(request, (UpdatePassage, DeletePassage)):
            with stream.store.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                scope = "id=? AND item_id=? AND version_id=? AND body_hash=?"
                owner = (request.id, request.itemId, request.versionId, body_hash)
                where = f" WHERE {scope} AND note IS ?"
                params = (*owner, request.expectedNote)
                if isinstance(request, DeletePassage):
                    result = db.execute("DELETE FROM wb_workspace_highlights" + where, params)
                else:
                    result = db.execute(
                        "UPDATE wb_workspace_highlights SET note=?, updated_at=?" + where,
                        (request.note, utc_now(), *params),
                    )
                if not result.rowcount:
                    if db.execute(f"SELECT 1 FROM wb_workspace_highlights WHERE {scope}", owner).fetchone():
                        raise HTTPException(409, "Highlight note changed since it was opened")
                    raise HTTPException(404, "Highlight not found in writable overlay for this version")
        return list_highlights(item, body_hash, blocks, spans)


def _install_workspace_library_and_refresh(
    app,
    stream: WorkspaceReadingStream,
    prefix: str,
    *,
    feed_fetcher: Callable[[str], bytes] | None = None,
    preset_discoverer: Callable[[dict[str, Any], Any], list[dict[str, Any]]] | None = None,
    article_fetcher: Callable[..., Article] | None = None,
) -> None:
    """Install Source-Atlas Library routes + controlled manual-only RSS/preset refresh routes."""
    refresh_lock = Lock()

    @app.get(prefix + PROFILES_PATH)
    def library_catalog():
        return stream.read_library_snapshot()

    @app.post(prefix + PROFILES_PATH)
    def add_profile(body: ManualProfile | ObservatoryProfile):
        if isinstance(body, ObservatoryProfile):
            row = stream.library_catalog.get(body.candidateId)
            if row is None:
                raise HTTPException(404, "Source Atlas / Observatory object not found.")
        else:
            row = {"id": "profile-" + uuid4().hex, "name": body.name, "kind": body.kind}
        with stream.store.connection() as c:
            c.execute(
                "INSERT INTO wb_stream_library_profiles VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING",
                (row["id"], row["name"], row["kind"]),
            )
            return stream._materialize_profile(c, row["id"], followed=True)

    @app.post(prefix + CHANNEL_PATH)
    def add_channel(profile_id: str, body: ChannelInput):
        if body.url.username is not None or body.url.password is not None:
            raise HTTPException(422, "Channel links cannot contain credentials.")
        url = str(body.url)
        key = channel_key(body.kind, url)
        with stream.store.connection() as c:
            c.execute("BEGIN IMMEDIATE")
            current = stream._materialize_profile(c, profile_id, followed=True)
            if any(
                channel_key(ch["kind"], ch["url"]) == key or canonicalize_url(ch["url"]) == canonicalize_url(url)
                for ch in current["channels"]
            ):
                raise HTTPException(409, "That channel is already linked to this object.")
            c.execute(
                "INSERT INTO wb_stream_library_channels VALUES (?, ?, ?, ?, ?)",
                ("channel-" + uuid4().hex, profile_id, body.kind, url, key),
            )
            return stream._materialize_profile(c, profile_id, followed=True)

    @app.delete(prefix + CHANNEL_PATH + "/{channel_id}")
    def remove_channel(profile_id: str, channel_id: str):
        with stream.store.connection() as c:
            result = c.execute(
                "DELETE FROM wb_stream_library_channels WHERE profile_id=? AND id=?",
                (profile_id, channel_id),
            )
            if not result.rowcount:
                raise HTTPException(404, "No user-linked channel on this object.")
            return stream._materialize_profile(c, profile_id, followed=True)

    @app.post(prefix + REFRESH_PATH)
    def refresh_profile_feed(profile_id: str):
        with stream.store.connection() as c:
            current = stream._materialize_profile(c, profile_id, followed=True)
        feed_url = current.get("refreshFeedUrl")
        if not feed_url:
            raise HTTPException(404, "该档案尚未配置可手动刷新的公开 RSS/Atom 源。")
        rss_channel_id = next(
            (ch["id"] for ch in current["channels"] if ch.get("url") == feed_url),
            next((ch["id"] for ch in current["channels"] if ch.get("kind") == "rss"), f"rss_{profile_id}"),
        )
        if not refresh_lock.acquire(blocking=False):
            raise HTTPException(409, "已有手动刷新正在进行，请稍候。")
        try:
            try:
                raw_payload = (feed_fetcher or fetch_reviewed_feed)(feed_url)
                parsed_entries = _parse_generic_feed(raw_payload, feed_url, max_items=25)
            except (ValueError, ET.ParseError, OSError, PermissionError) as exc:
                raise HTTPException(502, f"未能抓取该 RSS 源（本地记录未改动）：{exc}") from exc

            checked = utc_now()
            with stream.store.connection() as c:
                c.execute("BEGIN IMMEDIATE")
                latest = stream._materialize_profile(c, profile_id, followed=True)
                known = {canonicalize_url(row["url"]) for row in latest["activity"] if row.get("url")}
                added: list[tuple[str, dict[str, Any]]] = []
                for entry in parsed_entries:
                    url_key = canonicalize_url(entry["url"])
                    if url_key in known:
                        continue
                    known.add(url_key)
                    added.append((
                        url_key,
                        {
                            "title": entry["title"],
                            "url": entry["url"],
                            "publishedAt": entry["publishedAt"],
                            "channelId": rss_channel_id,
                            "sourceUrl": feed_url,
                            "discoveredAt": checked,
                        },
                    ))
                if added:
                    capture_id = hashlib.sha256(raw_payload).hexdigest()
                    c.execute(
                        "INSERT OR IGNORE INTO wb_stream_library_feed_captures VALUES (?, ?)",
                        (capture_id, raw_payload),
                    )
                    c.executemany(
                        "INSERT OR IGNORE INTO wb_stream_library_feed_activity VALUES (?, ?, ?, ?)",
                        [(profile_id, k, capture_id, json.dumps(row, ensure_ascii=False)) for k, row in added],
                    )
                updated_profile = stream._materialize_profile(c, profile_id, followed=True)

            return {
                "status": "updated" if added else "unchanged",
                "checkedAt": checked,
                "newUrls": [row["url"] for _, row in added],
                "profile": updated_profile,
            }
        finally:
            refresh_lock.release()

    @app.get(prefix + "/sources/presets")
    def list_source_presets():
        presets = load_presets()
        with stream.store.connection() as c:
            receipts = {
                r["preset_id"]: dict(r)
                for r in c.execute("SELECT * FROM wb_workspace_preset_receipts").fetchall()
            }
        return {
            "presets": [
                {
                    **p,
                    "lastReceipt": receipts.get(p["id"]),
                }
                for p in presets
            ]
        }

    @app.post(prefix + "/sources/refresh")
    def refresh_public_sources(req: SourceRefreshRequest):
        """Explicit manual-only refresh of verified public presets into overlay_store (never touches source_root)."""
        presets = load_presets()
        if req.presetId:
            targets = [p for p in presets if p["id"] == req.presetId]
            if not targets:
                raise HTTPException(404, f"Unknown public preset: {req.presetId}")
        else:
            targets = [p for p in presets if p.get("enabled")]

        if not refresh_lock.acquire(blocking=False):
            raise HTTPException(409, "已有手动信源刷新正在执行，请等待完成。")
        try:
            from getinfo.workbench.collection import PublicSession

            session = PublicSession(Event(), request_timeout=10)
            discover = preset_discoverer or discover_preset
            fetch_doc = article_fetcher or (lambda url: capture_article(url, fetcher=session))

            checked = utc_now()
            results: list[dict[str, Any]] = []
            new_item_ids: list[str] = []
            total_fetched = 0
            total_skipped = 0
            total_failed = 0

            for preset in targets:
                pid = preset["id"]
                fetched_here = 0
                skipped_here = 0
                error_msg: str | None = None
                try:
                    discovered = discover(preset, session)
                except Exception as exc:
                    error_msg = str(exc)
                    total_failed += 1
                    results.append({
                        "presetId": pid,
                        "name": preset["name"],
                        "status": "error",
                        "fetched": 0,
                        "skippedExisting": 0,
                        "error": error_msg,
                    })
                    with stream.store.connection() as c:
                        c.execute(
                            """INSERT INTO wb_workspace_preset_receipts
                               (preset_id, status, checked_at, fetched_count, skipped_count, error_message)
                               VALUES (?, 'error', ?, 0, 0, ?)
                               ON CONFLICT(preset_id) DO UPDATE SET
                                 status='error', checked_at=excluded.checked_at,
                                 fetched_count=0, skipped_count=0, error_message=excluded.error_message""",
                            (pid, checked, error_msg),
                        )
                    continue

                for candidate in discovered:
                    if fetched_here >= req.maxArticles:
                        break
                    cand_url = candidate.get("url")
                    if not cand_url:
                        continue
                    canon = canonicalize_url(cand_url)
                    if canon in stream.known_urls:
                        skipped_here += 1
                        continue
                    try:
                        article = fetch_doc(cand_url)
                        if not article.source_label or article.source_label == "Public web":
                            article.source_label = preset["name"]
                        if not article.published_at and candidate.get("published_at"):
                            article.published_at = candidate["published_at"]
                        if not article.author and candidate.get("author"):
                            article.author = candidate["author"]
                        saved = stream.store.save_article(
                            article,
                            origin="workspace_refresh",
                            privacy_scope="public",
                        )
                        new_item_ids.append(saved["id"])
                        stream.known_urls.add(canon)
                        fetched_here += 1
                    except Exception as exc:
                        logger.warning("Manual refresh skipped %s: %s", cand_url, exc)
                        total_failed += 1

                total_fetched += fetched_here
                total_skipped += skipped_here
                status = "updated" if fetched_here > 0 else "unchanged"
                results.append({
                    "presetId": pid,
                    "name": preset["name"],
                    "status": status,
                    "fetched": fetched_here,
                    "skippedExisting": skipped_here,
                    "error": None,
                })
                with stream.store.connection() as c:
                    c.execute(
                        """INSERT INTO wb_workspace_preset_receipts
                           (preset_id, status, checked_at, fetched_count, skipped_count, error_message)
                           VALUES (?, ?, ?, ?, ?, NULL)
                           ON CONFLICT(preset_id) DO UPDATE SET
                             status=excluded.status, checked_at=excluded.checked_at,
                             fetched_count=excluded.fetched_count, skipped_count=excluded.skipped_count,
                             error_message=NULL""",
                        (pid, status, checked, fetched_here, skipped_here),
                    )

            if new_item_ids:
                stream._reload_catalog(reveal_all_initial=False)

            return {
                "status": "updated" if total_fetched > 0 else ("error" if total_failed and not results else "unchanged"),
                "checkedAt": checked,
                "fetchedCount": total_fetched,
                "skippedExistingCount": total_skipped,
                "failedCount": total_failed,
                "newItemIds": new_item_ids,
                "results": results,
            }
        finally:
            refresh_lock.release()


def install_workspace_reading_stream(
    app,
    source_root: Path,
    overlay_root: Path,
    *,
    atlas_dir: Path | None = None,
    external_runtime: OpenAIAgentsApiRuntime | None = None,
    feed_fetcher: Callable[[str], bytes] | None = None,
    preset_discoverer: Callable[[dict[str, Any], Any], list[dict[str, Any]]] | None = None,
    article_fetcher: Callable[..., Article] | None = None,
) -> WorkspaceReadingStream:
    """Mount the real personal-workspace Reading Stream API on a Workbench FastAPI app."""
    stream = WorkspaceReadingStream(source_root, overlay_root, atlas_dir=atlas_dir)
    provider = "openai" if external_runtime is not None else None
    budget_guard = FailClosedBudgetGuard(stream.store.db)
    harness = AgentToolHarness(
        stream,
        library_provider=stream.read_library_snapshot,
        graph_provider=stream.build_entity_graph,
        budget_guard=budget_guard,
    )
    app.state.tool_harness = harness
    app.state.reading_stream = stream

    install_open_tool(app, stream, PREFIX)
    _install_portable_notes(app, stream, PREFIX)
    _install_workspace_highlights(app, stream, PREFIX)
    _install_workspace_library_and_refresh(
        app,
        stream,
        PREFIX,
        feed_fetcher=feed_fetcher,
        preset_discoverer=preset_discoverer,
        article_fetcher=article_fetcher,
    )
    install_observatory_routes(
        app,
        stream.store,
        PREFIX,
        get_catalog=stream.read_library_snapshot,
        materialize_profile=stream.materialize_profile_any,
    )
    _install_portable_agents_api_tools(app, stream, harness, PREFIX, external_runtime)

    @app.get(PREFIX)
    def reading_view(active: str | None = Query(default=None)):
        models = build_agent_model_catalog(external_runtime)
        view_data = stream.view(active_id=active)
        scores = stream.score_items_cached()
        return {
            **view_data,
            "assistedSearchAvailable": provider is not None,
            "assistedSearchProvider": provider,
            "agentModels": models,
            "defaultAgentModel": "ion-sol" if provider is not None else "local",
            "kernelScores": scores,
        }

    @app.get(PREFIX + "/items/{item_id}")
    def reading_item(item_id: str, version: str | None = Query(default=None)):
        return stream.item_detail(item_id, version_id=version)

    @app.get(PREFIX + "/entity-graph")
    def entity_graph(center: str | None = Query(default=None)):
        return stream.build_entity_graph(center=center)

    @app.get(PREFIX + "/tools/catalog")
    def tools_catalog():
        return harness.catalog()

    @app.post(PREFIX + "/tools/invoke")
    def tools_invoke(req: ToolInvokeRequest):
        try:
            data, receipt = harness.invoke(req.tool, req.args)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        return {"data": data, "receipt": receipt.to_dict()}

    app.post(PREFIX + "/actions")(stream.action)
    app.post(PREFIX + "/context")(stream.context)
    app.post(PREFIX + "/tools/article", operation_id="read_current_article_outline")(stream.article)
    app.post(PREFIX + "/tools/search", operation_id="search_reading_stream")(stream.search_tool.search)

    @app.get(PREFIX + "/logos/{key}")
    def logo(key: str):
        asset = stream.logos.get(key)
        if asset is None:
            raise HTTPException(404, "No publisher asset")
        if isinstance(asset, tuple):
            mime, data = asset
            return Response(
                data,
                media_type=mime,
                headers={
                    "X-Content-Type-Options": "nosniff",
                    "Cross-Origin-Resource-Policy": "same-origin",
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                },
            )
        return FileResponse(asset)

    return stream
