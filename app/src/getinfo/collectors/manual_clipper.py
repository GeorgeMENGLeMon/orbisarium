from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlsplit

import yaml

from getinfo.collectors.common import (
    candidate_person_entity_id,
    ensure_runtime_source,
    insert_event_entity,
    insert_raw_normalized_event,
    upsert_entity,
    upsert_entity_alias,
    upsert_entity_channel,
)
from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.source_documents.versioning import CapturedPage
from getinfo.sources.identity import canonicalize_url
from getinfo.utils import append_jsonl, utc_now


_DEFAULT_PRIVACY_SCOPE = "private_personalized"
_DEFAULT_RIGHTS_BASIS = "private_review_required"
_DEFAULT_CAPTURE_METHOD = "obsidian_web_clipper"
_IGNORED_FILENAMES = {"readme.md", "qa_log.md", "_manifest.md"}


def _digest(*parts: object, size: int = 24) -> str:
    material = "\n".join(str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(material).hexdigest()[:size]


def _safe_slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-._")
    return slug[:80] or "manual-clip"


def _json_safe(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---\n"):
        return {}, text.strip()
    boundary = text.find("\n---\n", 4)
    if boundary < 0:
        return {}, text.strip()
    raw = text[4:boundary]
    try:
        loaded = yaml.safe_load(raw) or {}
    except yaml.YAMLError:
        return {}, text.strip()
    metadata = _json_safe(loaded) if isinstance(loaded, dict) else {}
    return metadata, text[boundary + 5 :].strip()


def _plain_author(value: Any) -> str:
    if isinstance(value, list):
        value = next((item for item in value if str(item).strip()), "")
    text = str(value or "").strip()
    if text.startswith("[[") and text.endswith("]]" ):
        text = text[2:-2]
    if "|" in text:
        text = text.rsplit("|", 1)[-1]
    return re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text).strip()


def _metadata_url(metadata: dict[str, Any]) -> str:
    for key in ("source_url", "source", "url", "original_url"):
        value = metadata.get(key)
        if isinstance(value, list):
            value = next((item for item in value if str(item).strip()), "")
        text = str(value or "").strip().strip('"')
        if text.startswith(("http://", "https://")):
            return canonicalize_url(text)
    return ""


def _platform(source_url: str, metadata: dict[str, Any]) -> str:
    declared = str(metadata.get("platform") or "").strip().lower()
    if declared:
        return declared
    hostname = (urlsplit(source_url).hostname or "").lower()
    if hostname == "x.com" or hostname.endswith(".x.com") or hostname.endswith("twitter.com"):
        return "x"
    if hostname.endswith("zhihu.com"):
        return "zhihu"
    if hostname.endswith("github.com"):
        return "github"
    return hostname.removeprefix("www.") or "web"


def _title(metadata: dict[str, Any], body: str, path: Path) -> str:
    declared = str(metadata.get("title") or "").strip()
    if declared:
        return declared
    for line in body.splitlines():
        match = re.match(r"^#\s+(.+)$", line.strip())
        if match:
            return match.group(1).strip()
    return path.stem


def _clean_markdown(title: str, body: str) -> str:
    cleaned = body.strip()
    if not re.match(r"^#\s+", cleaned):
        cleaned = f"# {title}\n\n{cleaned}"
    return cleaned.rstrip() + "\n"


def _candidate_paths(
    paths: Sequence[str | Path],
    *,
    roots: Sequence[str | Path] = (),
    include_globs: Sequence[str] = ("**/*.md",),
    require_explicit_selection: bool = True,
) -> list[Path]:
    selected: set[Path] = set()
    for value in paths:
        path = Path(value).expanduser()
        if path.is_file() and path.suffix.lower() == ".md":
            selected.add(path.resolve())
    if require_explicit_selection:
        return sorted(selected)
    for root_value in roots:
        root = Path(root_value).expanduser()
        if not root.is_dir():
            continue
        for pattern in include_globs:
            for path in root.glob(pattern):
                if path.is_file() and path.suffix.lower() == ".md":
                    selected.add(path.resolve())
    return sorted(
        path
        for path in selected
        if path.name.lower() not in _IGNORED_FILENAMES
        and not path.name.startswith(".")
    )


def paths_from_environment(
    *,
    paths_env: str = "GETINFO_MANUAL_CAPTURE_PATHS_JSON",
    root_env: str = "GETINFO_STUDYOS_DROPZONE",
) -> tuple[list[Path], list[Path]]:
    paths: list[Path] = []
    raw_paths = os.environ.get(paths_env, "").strip()
    if raw_paths:
        try:
            loaded = json.loads(raw_paths)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{paths_env} must contain a JSON array") from exc
        if not isinstance(loaded, list):
            raise ValueError(f"{paths_env} must contain a JSON array")
        paths = [Path(str(value)).expanduser() for value in loaded]

    roots: list[Path] = []
    configured_root = os.environ.get(root_env, "").strip()
    if configured_root:
        roots.append(Path(configured_root).expanduser())
    return paths, roots


def ingest_manual_clipper_notes(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    paths: Sequence[str | Path],
    object_root: str | Path,
    run_id: str,
    roots: Sequence[str | Path] = (),
    include_globs: Sequence[str] = ("**/*.md",),
    require_explicit_selection: bool = True,
    topic_ids: Sequence[str] = (),
    research_priority: float | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Import explicitly selected Obsidian Web Clipper notes as research evidence.

    The original note is versioned in the content-addressed document store. A clean
    Markdown snapshot is registered as a legacy artifact so the existing grounding and
    research pipeline can consume it without duplicating the full text in event JSON.
    """

    candidates = _candidate_paths(
        paths,
        roots=roots,
        include_globs=include_globs,
        require_explicit_selection=require_explicit_selection,
    )
    trace_path = artifact_dir / "manual-clipper-intake.jsonl"
    repository = (
        None
        if dry_run
        else SourceDocumentRepository(
            conn,
            object_root=object_root,
            dialect="sqlite",
        )
    )
    planned = 0
    ingested = 0
    deduplicated = 0
    skipped = 0
    failed = 0
    versioned_originals = 0
    records: list[dict[str, Any]] = []
    configured_topic_ids = list(
        dict.fromkeys(
            str(topic_id).strip()
            for topic_id in topic_ids
            if str(topic_id).strip().startswith("topic_")
        )
    )

    for path in candidates:
        try:
            original_text = path.read_text(encoding="utf-8")
            metadata, body = _frontmatter(original_text)
            source_url = _metadata_url(metadata)
            if not source_url:
                skipped += 1
                record = {
                    "path": str(path),
                    "status": "skipped_missing_source_url",
                }
                records.append(record)
                append_jsonl(trace_path, {**record, "at": utc_now()})
                continue
            title = _title(metadata, body, path)
            clean_markdown = _clean_markdown(title, body)
            content_sha256 = hashlib.sha256(original_text.encode("utf-8")).hexdigest()
            clean_sha256 = hashlib.sha256(clean_markdown.encode("utf-8")).hexdigest()
            platform = _platform(source_url, metadata)
            privacy_scope = str(
                metadata.get("privacy_scope") or _DEFAULT_PRIVACY_SCOPE
            )
            rights_basis = str(
                metadata.get("rights_basis")
                or metadata.get("license_status")
                or _DEFAULT_RIGHTS_BASIS
            )
            capture_method = str(
                metadata.get("capture_method") or _DEFAULT_CAPTURE_METHOD
            )
            author_name = _plain_author(metadata.get("author"))
            author_url = str(metadata.get("author_url") or "").strip() or None
            captured_at = str(
                metadata.get("created") or metadata.get("published") or utc_now()
            )
            metadata_topic_ids = metadata.get("getinfo_topics") or metadata.get(
                "topic_ids"
            )
            if not isinstance(metadata_topic_ids, list):
                metadata_topic_ids = []
            pinned_topic_ids = list(
                dict.fromkeys(
                    [
                        *configured_topic_ids,
                        *(
                            str(topic_id).strip()
                            for topic_id in metadata_topic_ids
                            if str(topic_id).strip().startswith("topic_")
                        ),
                    ]
                )
            )
            raw_priority = (
                research_priority
                if research_priority is not None
                else metadata.get("getinfo_research_priority")
            )
            try:
                effective_research_priority = (
                    max(0.0, min(100.0, float(raw_priority)))
                    if raw_priority is not None
                    else None
                )
            except (TypeError, ValueError):
                effective_research_priority = None

            if dry_run:
                planned += 1
                record = {
                    "path": str(path),
                    "source_url": source_url,
                    "title": title,
                    "status": "planned",
                    "platform": platform,
                    "content_sha256": content_sha256,
                    "topic_ids": pinned_topic_ids,
                    "research_priority": effective_research_priority,
                }
                records.append(record)
                append_jsonl(trace_path, {**record, "at": utc_now()})
                continue

            assert repository is not None
            version = repository.store_capture(
                CapturedPage.from_text(
                    source_url=source_url,
                    title=title,
                    text=original_text,
                    content_type="text/markdown",
                    privacy_scope=privacy_scope,
                    rights_basis=rights_basis,
                    capture_method=capture_method,
                    author=author_name or None,
                    publisher=platform,
                    captured_at=captured_at,
                    raw={
                        "user_curated": True,
                        "source_path": str(path),
                        "frontmatter": metadata,
                    },
                )
            )
            repository.store_clean_representation(
                document_id=version.document_id,
                original_version_id=version.id,
                cleaner_version="manual-clipper-intake-v1",
                markdown=clean_markdown,
            )
            versioned_originals += 1

            source_id = f"source_manual_clipper_{_safe_slug(platform)}"
            ensure_runtime_source(
                conn,
                source_id=source_id,
                name=f"Manual {platform} clips",
                source_type="manual_clipper",
                platform=platform,
                collector="manual_clipper",
                status="active",
                tier=1,
                raw={
                    "privacy_scope": privacy_scope,
                    "user_curated": True,
                    "capture_method": capture_method,
                },
            )
            normalized = {
                "title": title,
                "canonical_url": source_url,
                "source_type": "manual_clipper",
                "platform": platform,
                "privacy_level": privacy_scope,
                "fact_type": "private_prior",
                "user_curated": True,
                "author_name": author_name or None,
                "author_url": author_url,
                "summary": str(metadata.get("description") or "").strip(),
                "tags": metadata.get("tags") if isinstance(metadata.get("tags"), list) else [],
                "content_char_count": len(clean_markdown),
                "content_sha256": clean_sha256,
                "source_document_record_id": version.document_id,
                "source_document_version_id": version.id,
                "extraction_method": capture_method,
                "publishable": False,
            }
            if pinned_topic_ids:
                normalized.update(
                    {
                        "topic_ids": pinned_topic_ids,
                        "topic_assignment_mode": "pinned",
                        "topic_assignment_source": "user_curated_manual_capture",
                    }
                )
            if effective_research_priority is not None:
                normalized["research_priority"] = effective_research_priority
                normalized["research_target"] = effective_research_priority >= 80
            provenance = {
                "collector_id": "manual_clipper",
                "source_type": "manual_clipper",
                "platform": platform,
                "privacy_scope": privacy_scope,
                "capture_method": capture_method,
                "license_status": rights_basis,
                "user_curated": True,
                "manual_selection": True,
                "publishable": False,
                "topic_assignment_mode": (
                    "pinned" if pinned_topic_ids else "inferred"
                ),
                "research_priority": effective_research_priority,
            }
            raw_id, normalized_id = insert_raw_normalized_event(
                conn,
                source_id=source_id,
                url=source_url,
                title=title,
                normalized=normalized,
                raw_payload={
                    "source_path": str(path),
                    "content_sha256": content_sha256,
                    "source_document_version_id": version.id,
                    "frontmatter": metadata,
                },
                provenance=provenance,
                canonical_url=source_url,
                event_key=source_url,
            )

            artifact_id = f"manual_clipper_markdown_{_digest(source_url, clean_sha256)}"
            snapshot_dir = artifact_dir / "private-sources" / "manual-clips"
            snapshot_dir.mkdir(parents=True, exist_ok=True)
            snapshot_path = snapshot_dir / (
                f"{_safe_slug(title)}-{clean_sha256[:12]}.md"
            )
            if not snapshot_path.exists():
                snapshot_path.write_text(clean_markdown, encoding="utf-8")
            existed = conn.execute(
                "SELECT 1 FROM artifacts WHERE id=?",
                (artifact_id,),
            ).fetchone() is not None
            conn.execute(
                """
                INSERT INTO artifacts
                  (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
                   media_type, size_bytes, created_at, raw_json)
                VALUES (?, ?, ?, 'manual_clipper_markdown', ?, ?, 'text/markdown', ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  run_id=excluded.run_id,
                  raw_event_id=excluded.raw_event_id,
                  uri=excluded.uri,
                  content_sha256=excluded.content_sha256,
                  size_bytes=excluded.size_bytes,
                  raw_json=excluded.raw_json
                """,
                (
                    artifact_id,
                    run_id,
                    raw_id,
                    str(snapshot_path),
                    clean_sha256,
                    snapshot_path.stat().st_size,
                    utc_now(),
                    json.dumps(
                        {
                            "normalized_event_id": normalized_id,
                            "source_url": source_url,
                            "source_path": str(path),
                            "source_document_version_id": version.id,
                            "user_curated": True,
                            "privacy_scope": privacy_scope,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                ),
            )

            if author_name:
                entity_id = candidate_person_entity_id(author_name)
                upsert_entity(
                    conn,
                    entity_id=entity_id,
                    entity_type="person",
                    display_name=author_name,
                    canonical_url=author_url,
                    status="candidate",
                    priority="P1",
                    trust_score=55,
                    raw={
                        "source": "manual_clipper",
                        "identity_status": "unverified_profile_claim",
                        "evidence_url": source_url,
                    },
                )
                upsert_entity_alias(
                    conn,
                    alias_id=f"alias_{_digest(entity_id, author_name)}",
                    entity_id=entity_id,
                    alias=author_name,
                    alias_type="display_name",
                    source_id=source_id,
                )
                if author_url:
                    upsert_entity_channel(
                        conn,
                        channel_id=f"channel_{_digest(entity_id, platform, author_url)}",
                        entity_id=entity_id,
                        platform=platform,
                        channel_type="profile",
                        url=author_url,
                        collector="manual_clipper",
                        status="candidate",
                        verification_status="candidate_profile_claim",
                        raw={"evidence_url": source_url, "user_curated": True},
                    )
                insert_event_entity(
                    conn,
                    event_id=normalized_id,
                    entity_id=entity_id,
                    role="author",
                    confidence=0.65,
                    evidence=source_url,
                )

            conn.commit()
            if existed:
                deduplicated += 1
                status = "deduplicated"
            else:
                ingested += 1
                status = "ingested"
            record = {
                "path": str(path),
                "source_url": source_url,
                "title": title,
                "status": status,
                "artifact_id": artifact_id,
                "normalized_event_id": normalized_id,
                "source_document_version_id": version.id,
            }
            records.append(record)
            append_jsonl(trace_path, {**record, "at": utc_now()})
        except Exception as exc:
            failed += 1
            record = {
                "path": str(path),
                "status": "failed",
                "error_type": type(exc).__name__,
                "error": str(exc),
            }
            records.append(record)
            append_jsonl(trace_path, {**record, "at": utc_now()})

    status = "pass" if failed == 0 else "partial_failure"
    if not candidates:
        status = "skipped_no_inputs"
    return {
        "status": status,
        "selected": len(candidates),
        "planned": planned,
        "ingested": ingested,
        "deduplicated": deduplicated,
        "skipped": skipped,
        "failed": failed,
        "versioned_originals": versioned_originals,
        "records": records,
        "trace_path": str(trace_path),
    }
