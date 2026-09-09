from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
import sqlite3
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from getinfo.media.common import DEFAULT_USER_AGENT
from getinfo.utils import utc_now


class PublicURLSafetyError(ValueError):
    """Raised when an autonomous public-source fetch is not network-safe."""


def validate_public_http_url(url: str) -> str:
    """Reject URLs that can reach local, private, link-local, or reserved hosts."""

    parsed = urllib.parse.urlsplit(str(url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        raise PublicURLSafetyError("public fetch requires http or https")
    if parsed.username or parsed.password:
        raise PublicURLSafetyError("public fetch does not allow URL credentials")
    hostname = (parsed.hostname or "").rstrip(".").casefold()
    if not hostname:
        raise PublicURLSafetyError("public fetch requires a hostname")
    if hostname == "localhost" or hostname.endswith((".localhost", ".local")):
        raise PublicURLSafetyError("public fetch cannot access a local hostname")

    try:
        literal = ipaddress.ip_address(hostname)
        addresses = [literal]
    except ValueError:
        try:
            resolved = socket.getaddrinfo(
                hostname,
                parsed.port or (443 if parsed.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
        except socket.gaierror as exc:
            raise PublicURLSafetyError(f"public hostname did not resolve: {hostname}") from exc
        addresses = []
        for item in resolved:
            try:
                addresses.append(ipaddress.ip_address(item[4][0]))
            except (IndexError, ValueError):
                continue
        if not addresses:
            raise PublicURLSafetyError(f"public hostname had no usable addresses: {hostname}")
    if any(not address.is_global for address in addresses):
        raise PublicURLSafetyError(
            f"public hostname resolved to a non-public address: {hostname}"
        )
    return urllib.parse.urlunsplit(parsed)


class _PublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        validate_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _public_urlopen(request: urllib.request.Request, *, timeout: float):
    opener = urllib.request.build_opener(_PublicRedirectHandler())
    return opener.open(request, timeout=timeout)


def fetch_public_url_bytes(
    url: str,
    *,
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
    max_bytes: int = 8 * 1024 * 1024,
) -> bytes:
    """Fetch a bounded public response and revalidate every redirect target."""

    safe_url = validate_public_http_url(url)
    request_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(safe_url, headers=request_headers)
    with _public_urlopen(request, timeout=timeout) as response:
        content_length = None
        response_headers = getattr(response, "headers", None)
        if response_headers is not None:
            try:
                content_length = int(response_headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                content_length = None
        if content_length and content_length > max_bytes:
            raise PublicURLSafetyError(
                f"public response exceeds byte limit: {content_length}>{max_bytes}"
            )
        data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise PublicURLSafetyError(
            f"public response exceeds byte limit: >{max_bytes}"
        )
    return data


def fetch_public_url_text(
    url: str,
    *,
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
    max_bytes: int = 8 * 1024 * 1024,
) -> str:
    return fetch_public_url_bytes(
        url,
        timeout=timeout,
        headers=headers,
        max_bytes=max_bytes,
    ).decode("utf-8", errors="replace")


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        text = data.strip()
        if text:
            self.parts.append(text)


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def fetch_url_bytes(
    url: str,
    *,
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
) -> bytes:
    request_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def fetch_url_text(
    url: str,
    *,
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
) -> str:
    return fetch_url_bytes(url, timeout=timeout, headers=headers).decode(
        "utf-8",
        errors="ignore",
    )


def fetch_json(
    url: str,
    *,
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
) -> Any:
    text = fetch_url_text(url, timeout=timeout, headers=headers)
    return json.loads(text)


def fetch_xml(url: str, *, timeout: float = 20.0) -> ET.Element:
    text = fetch_url_text(url, timeout=timeout)
    return ET.fromstring(text)


def strip_html(text: str | None) -> str:
    if not text:
        return ""
    parser = _HTMLTextExtractor()
    parser.feed(text)
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def trim_text(text: str | None, limit: int = 400) -> str:
    compact = re.sub(r"\s+", " ", (text or "")).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def record_source_markdown_artifact(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    raw_event_id: str,
    normalized_event_id: str,
    title: str,
    source_url: str,
    summary: str | None = None,
    body: str | None = None,
    raw: dict[str, Any] | None = None,
) -> str | None:
    """Persist readable source text as a markdown artifact for grounding.

    Collectors should call this when they have original text, extracted article
    body, paper abstract, or a strong official excerpt. `document_grounding`
    later promotes these files into source_documents/document_chunks.
    """

    content = "\n\n".join(part.strip() for part in (summary or "", body or "") if part and part.strip())
    if not content:
        return None
    now = utc_now()
    artifact_id = f"source_markdown_{_digest(normalized_event_id, source_url)}"
    artifact_metadata = raw or {}
    privacy_scope = str(
        artifact_metadata.get("privacy_scope")
        or artifact_metadata.get("privacy_level")
        or "public"
    ).strip()
    out_dir = artifact_dir
    if privacy_scope != "public":
        out_dir = out_dir / "private-sources"
    out_dir = out_dir / "source-documents"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{normalized_event_id}.original.md"
    markdown = "\n\n".join(
        part
        for part in (
            f"# {title}",
            source_url,
            summary.strip() if summary and summary.strip() else "",
            body.strip() if body and body.strip() and body.strip() != (summary or "").strip() else "",
        )
        if part
    )
    path.write_text(markdown + "\n", encoding="utf-8")
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, ?, 'source_markdown', ?, NULL, 'text/markdown', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          size_bytes=excluded.size_bytes,
          created_at=excluded.created_at,
          raw_json=excluded.raw_json
        """,
        (
            artifact_id,
            artifact_dir.name,
            raw_event_id,
            str(path),
            path.stat().st_size,
            now,
            json.dumps(
                {
                    "normalized_event_id": normalized_event_id,
                    "source_url": source_url,
                    "source": "collector_source_markdown",
                    **artifact_metadata,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        ),
    )
    return artifact_id


def slugify_handle(handle: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]+", "_", handle).strip("_").lower()


def canonicalize_person_name(name: str | None) -> str:
    compact = re.sub(r"\s+", " ", (name or "")).strip()
    compact = compact.replace("\u2019", "'").replace("\u2018", "'")
    compact = compact.replace("\u2013", "-").replace("\u2014", "-")
    return compact


def normalize_person_alias(alias: str | None) -> str:
    canonical = canonicalize_person_name(alias).lower()
    canonical = canonical.removeprefix("@")
    return canonical


def candidate_person_entity_id(author_name: str) -> str:
    """Build a stable candidate identity without collapsing non-Latin names."""

    canonical = canonicalize_person_name(author_name)
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", canonical).strip("_").lower()
    if slug:
        return f"entity_person_{slug}"
    return f"entity_person_unicode_{_digest(normalize_person_alias(canonical), size=24)}"


def source_raw(conn: sqlite3.Connection, source_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT raw_json FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not row or not row[0]:
        return {}
    try:
        data = json.loads(row[0])
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    normalized = dict(data)
    source_url = str(normalized.get("source_url") or "").strip()
    if source_url and not str(normalized.get("url") or "").strip():
        normalized["url"] = source_url
    return normalized


def source_family_from_raw(raw: dict[str, Any]) -> str:
    """Return an explicitly configured source family without hostname inference."""

    candidates: list[Any] = [raw.get("source_family")]
    for key in ("source_universe", "candidate_raw", "_import_metadata", "provenance"):
        nested = raw.get(key)
        if not isinstance(nested, dict):
            continue
        candidates.extend(
            [
                nested.get("source_family"),
                nested.get("family_id"),
                nested.get("family"),
            ]
        )
    for candidate in candidates:
        value = str(candidate or "").strip()
        if value:
            return value
    return ""


def ensure_runtime_source(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    name: str,
    source_type: str,
    platform: str,
    collector: str,
    status: str = "candidate",
    tier: int = 2,
    parent_person_id: str | None = None,
    raw: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          name=excluded.name,
          type=excluded.type,
          platform=excluded.platform,
          status=excluded.status,
          tier=excluded.tier,
          parent_person_id=excluded.parent_person_id,
          collector=excluded.collector,
          raw_json=excluded.raw_json
        """,
        (
            source_id,
            name,
            source_type,
            platform,
            status,
            tier,
            parent_person_id,
            collector,
            json.dumps(raw or {}, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO source_health (source_id, updated_at)
        VALUES (?, ?)
        ON CONFLICT(source_id) DO NOTHING
        """,
        (source_id, utc_now()),
    )
    conn.commit()


def upsert_entity(
    conn: sqlite3.Connection,
    *,
    entity_id: str,
    entity_type: str,
    display_name: str,
    canonical_url: str | None = None,
    status: str = "candidate",
    priority: str | None = None,
    trust_score: int | None = None,
    raw: dict[str, Any] | None = None,
) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO entities
          (id, entity_type, display_name, canonical_url, status, priority, trust_score,
           raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          entity_type=excluded.entity_type,
          display_name=excluded.display_name,
          canonical_url=excluded.canonical_url,
          status=excluded.status,
          priority=excluded.priority,
          trust_score=excluded.trust_score,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            entity_id,
            entity_type,
            display_name,
            canonical_url,
            status,
            priority,
            trust_score,
            json.dumps(raw or {}, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )


def upsert_entity_channel(
    conn: sqlite3.Connection,
    *,
    channel_id: str,
    entity_id: str,
    platform: str,
    channel_type: str,
    url: str | None = None,
    handle: str | None = None,
    collector: str | None = None,
    status: str = "candidate",
    verification_status: str = "needs_url_check",
    raw: dict[str, Any] | None = None,
) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO entity_channels
          (id, entity_id, platform, channel_type, url, handle, collector, status,
           verification_status, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          url=excluded.url,
          handle=excluded.handle,
          collector=excluded.collector,
          status=excluded.status,
          verification_status=excluded.verification_status,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            channel_id,
            entity_id,
            platform,
            channel_type,
            url,
            handle,
            collector,
            status,
            verification_status,
            json.dumps(raw or {}, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )


def upsert_entity_alias(
    conn: sqlite3.Connection,
    *,
    alias_id: str,
    entity_id: str,
    alias: str,
    alias_type: str | None = None,
    source_id: str | None = None,
) -> None:
    now = utc_now()
    canonical_alias = canonicalize_person_name(alias)
    existing = conn.execute(
        """
        SELECT id
        FROM entity_aliases
        WHERE entity_id = ? AND alias = ?
        """,
        (entity_id, canonical_alias),
    ).fetchone()
    if existing is not None:
        conn.execute(
            """
            UPDATE entity_aliases
            SET alias_type=COALESCE(?, alias_type),
                source_id=COALESCE(?, source_id),
                last_seen_at=?
            WHERE id=?
            """,
            (alias_type, source_id, now, existing[0]),
        )
        return

    occupied = conn.execute(
        "SELECT entity_id, alias FROM entity_aliases WHERE id = ?",
        (alias_id,),
    ).fetchone()
    if occupied is not None:
        alias_id = f"alias_{_digest(entity_id, canonical_alias, size=32)}"

    conn.execute(
        """
        INSERT INTO entity_aliases
          (id, entity_id, alias, alias_type, source_id, first_seen_at, last_seen_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(entity_id, alias) DO UPDATE SET
          alias_type=excluded.alias_type,
          source_id=COALESCE(excluded.source_id, entity_aliases.source_id),
          last_seen_at=excluded.last_seen_at
        """,
        (
            alias_id,
            entity_id,
            canonical_alias,
            alias_type,
            source_id,
            now,
            now,
        ),
    )


def upsert_entity_edge(
    conn: sqlite3.Connection,
    *,
    from_entity_id: str,
    to_entity_id: str,
    edge_type: str,
    confidence: float = 0.8,
    evidence_url: str | None = None,
    evidence_event_id: str | None = None,
    raw: dict[str, Any] | None = None,
) -> str:
    now = utc_now()
    edge_id = f"ent_edge_{_digest(from_entity_id, to_entity_id, edge_type)}"
    conn.execute(
        """
        INSERT INTO entity_edges
          (id, from_entity_id, to_entity_id, edge_type, confidence, evidence_url,
           evidence_event_id, raw_json, first_seen_at, last_seen_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(from_entity_id, to_entity_id, edge_type) DO UPDATE SET
          confidence=excluded.confidence,
          evidence_url=excluded.evidence_url,
          evidence_event_id=excluded.evidence_event_id,
          raw_json=excluded.raw_json,
          last_seen_at=excluded.last_seen_at
        """,
        (
            edge_id,
            from_entity_id,
            to_entity_id,
            edge_type,
            confidence,
            evidence_url,
            evidence_event_id,
            json.dumps(raw or {}, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return edge_id


def sync_people_to_entities(conn: sqlite3.Connection) -> dict[str, str]:
    conn.row_factory = sqlite3.Row
    people = conn.execute("SELECT * FROM people").fetchall()
    mapping: dict[str, str] = {}
    for person in people:
        raw = json.loads(person["raw_json"]) if person["raw_json"] else {}
        entity_id = str(person["id"])
        display_name = canonicalize_person_name(person["display_name"])
        upsert_entity(
            conn,
            entity_id=entity_id,
            entity_type="person",
            display_name=display_name,
            canonical_url=None,
            status=person["status"],
            priority=person["priority"],
            trust_score=person["trust_score"],
            raw=raw,
        )
        upsert_entity_alias(
            conn,
            alias_id=f"alias_{_digest(entity_id, display_name)}",
            entity_id=entity_id,
            alias=display_name,
            alias_type="display_name",
            source_id=None,
        )
        mapping[normalize_person_alias(display_name)] = entity_id
        handles = raw.get("handles", {}) if isinstance(raw, dict) else {}
        if isinstance(handles, dict):
            for platform, handle in handles.items():
                if not handle:
                    continue
                upsert_entity_alias(
                    conn,
                    alias_id=f"alias_{_digest(entity_id, platform, handle)}",
                    entity_id=entity_id,
                    alias=str(handle),
                    alias_type=f"{platform}_handle",
                    source_id=None,
                )
                upsert_entity_alias(
                    conn,
                    alias_id=f"alias_{_digest(entity_id, platform, '@'+str(handle))}",
                    entity_id=entity_id,
                    alias=f"@{handle}",
                    alias_type=f"{platform}_handle",
                    source_id=None,
                )
                mapping[normalize_person_alias(str(handle))] = entity_id
                url = f"https://x.com/{handle}" if platform == "x" else None
                upsert_entity_channel(
                    conn,
                    channel_id=f"{entity_id}_{platform}",
                    entity_id=entity_id,
                    platform=platform,
                    channel_type="profile",
                    url=url,
                    handle=str(handle),
                    collector="people_registry",
                    status=person["status"],
                    verification_status="verified" if url else "needs_url_check",
                    raw={"platform": platform, "handle": handle, "source": "people_registry"},
                )
    return mapping


def build_person_entity_lookup(conn: sqlite3.Connection) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for row in conn.execute("SELECT entity_id, alias FROM entity_aliases").fetchall():
        lookup[normalize_person_alias(row["alias"])] = row["entity_id"]
    for row in conn.execute("SELECT id, display_name FROM entities WHERE entity_type = 'person'").fetchall():
        lookup.setdefault(normalize_person_alias(row["display_name"]), row["id"])
    return lookup


def insert_event_entity(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    entity_id: str,
    role: str,
    confidence: float = 0.9,
    evidence: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(event_id, entity_id, role) DO UPDATE SET
          confidence=excluded.confidence,
          evidence=excluded.evidence
        """,
        (event_id, entity_id, role, confidence, evidence),
    )


def insert_raw_normalized_event(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    url: str,
    title: str,
    normalized: dict[str, Any],
    raw_payload: dict[str, Any],
    provenance: dict[str, Any],
    canonical_url: str | None = None,
    event_key: str | None = None,
) -> tuple[str, str]:
    event_key = event_key or canonical_url or url or title
    raw_id = f"raw_{_digest(source_id, event_key, 'raw')}"
    normalized_id = f"norm_{_digest(source_id, event_key, 'norm')}"
    canonical = canonical_url or url
    normalized_fingerprint = normalized.get("fingerprint") or canonical or event_key
    conn.execute(
        """
        INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          source_id=excluded.source_id,
          url=excluded.url,
          title=excluded.title,
          fetched_at=excluded.fetched_at,
          provenance_json=excluded.provenance_json,
          raw_json=excluded.raw_json
        """,
        (
            raw_id,
            source_id,
            url,
            title,
            utc_now(),
            json.dumps(provenance, ensure_ascii=False, sort_keys=True),
            json.dumps(raw_payload, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          raw_event_id=excluded.raw_event_id,
          canonical_url=excluded.canonical_url,
          fingerprint=excluded.fingerprint,
          normalized_json=excluded.normalized_json
        """,
        (
            normalized_id,
            raw_id,
            canonical,
            normalized_fingerprint,
            json.dumps(normalized, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.commit()
    return raw_id, normalized_id


def ensure_publication(
    conn: sqlite3.Connection,
    *,
    publication_id: str,
    entity_id: str | None,
    title: str,
    canonical_url: str,
    pdf_url: str | None,
    venue: str | None,
    published_at: str | None,
    doi: str | None,
    arxiv_id: str | None,
    raw: dict[str, Any],
) -> None:
    conn.execute(
        """
        INSERT INTO publications (id, entity_id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          entity_id=excluded.entity_id,
          title=excluded.title,
          canonical_url=excluded.canonical_url,
          pdf_url=excluded.pdf_url,
          venue=excluded.venue,
          published_at=excluded.published_at,
          doi=excluded.doi,
          arxiv_id=excluded.arxiv_id,
          raw_json=excluded.raw_json
        """,
        (
            publication_id,
            entity_id,
            title,
            canonical_url,
            pdf_url,
            venue,
            published_at,
            doi,
            arxiv_id,
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
        ),
    )


def append_artifact(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def add_query_params(url: str, params: dict[str, Any]) -> str:
    encoded = urllib.parse.urlencode(params, doseq=True)
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}{encoded}"
