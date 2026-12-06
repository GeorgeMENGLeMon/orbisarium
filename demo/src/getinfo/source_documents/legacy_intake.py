from __future__ import annotations

import hashlib
import json
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import unquote, urlsplit

from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.source_documents.versioning import CapturedPage
from getinfo.sources.identity import canonicalize_url


@dataclass(frozen=True)
class LegacyDocumentIntakeRecord:
    legacy_document_id: str
    source_url: str
    outcome: str
    target_version_id: str | None = None
    reason: str | None = None
    content_sha256: str | None = None


@dataclass
class LegacyDocumentIntakeReport:
    dry_run: bool
    scanned_documents: int = 0
    located_payloads: int = 0
    resolved_payloads: int = 0
    planned_imports: int = 0
    imported_versions: int = 0
    deduplicated_versions: int = 0
    duplicate_source_payloads: int = 0
    missing_payloads: int = 0
    hash_conflicts: int = 0
    failed: int = 0
    source_sha256: str = ""
    records: list[LegacyDocumentIntakeRecord] = field(default_factory=list)


def _loads(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _row_dict(cursor: Any, row: Sequence[Any]) -> dict[str, Any]:
    columns = [str(item[0]) for item in cursor.description or ()]
    return dict(zip(columns, row, strict=False))


def _candidate_path(value: Any) -> Path | None:
    if not value:
        return None
    text = str(value)
    if text.startswith("file://"):
        text = unquote(urlsplit(text).path)
    if "://" in text and not text.startswith("file://"):
        return None
    return Path(text).expanduser()


def _resolve_payload_path(
    row: dict[str, Any],
    path_rewrites: tuple[tuple[str, str], ...],
) -> Path | None:
    values = (row.get("original_path"), row.get("artifact_uri"))
    for value in values:
        candidate = _candidate_path(value)
        if candidate is None:
            continue
        candidates = [candidate]
        original_text = str(candidate)
        for old_root, new_root in path_rewrites:
            if original_text.startswith(old_root):
                candidates.append(Path(new_root + original_text[len(old_root) :]))
        for path in candidates:
            if path.is_file():
                return path.resolve()
    return None


def _content_type(row: dict[str, Any], path: Path) -> str:
    media_type = row.get("artifact_media_type")
    if media_type:
        return str(media_type)
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def intake_legacy_documents(
    source_connection: Any,
    repository: SourceDocumentRepository,
    *,
    dry_run: bool = True,
    path_rewrites: tuple[tuple[str, str], ...] = (),
) -> LegacyDocumentIntakeReport:
    cursor = source_connection.execute(
        """
        SELECT sd.*, a.uri AS artifact_uri,
               a.content_sha256 AS artifact_content_sha256,
               a.media_type AS artifact_media_type,
               a.size_bytes AS artifact_size_bytes
        FROM source_documents sd
        LEFT JOIN artifacts a ON a.id = sd.original_artifact_id
        ORDER BY sd.id
        """
    )
    rows = [_row_dict(cursor, row) for row in cursor.fetchall()]
    logical_source = json.dumps(
        rows,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    report = LegacyDocumentIntakeReport(
        dry_run=dry_run,
        scanned_documents=len(rows),
        source_sha256=hashlib.sha256(logical_source).hexdigest(),
    )
    seen_payloads: dict[tuple[str, str], str | None] = {}

    for row in rows:
        legacy_id = str(row["id"])
        source_url = str(row["source_url"])
        path = _resolve_payload_path(row, path_rewrites)
        if path is None:
            report.missing_payloads += 1
            report.records.append(
                LegacyDocumentIntakeRecord(
                    legacy_document_id=legacy_id,
                    source_url=source_url,
                    outcome="missing_payload",
                    reason="neither original_path nor artifact URI resolves to a file",
                )
            )
            continue
        try:
            payload = path.read_bytes()
            content_sha256 = hashlib.sha256(payload).hexdigest()
            report.located_payloads += 1
            expected_sha256 = row.get("artifact_content_sha256")
            if expected_sha256 and str(expected_sha256) != content_sha256:
                report.hash_conflicts += 1
                report.records.append(
                    LegacyDocumentIntakeRecord(
                        legacy_document_id=legacy_id,
                        source_url=source_url,
                        outcome="hash_conflict",
                        reason="payload hash differs from legacy artifact receipt",
                        content_sha256=content_sha256,
                    )
                )
                continue
            report.resolved_payloads += 1
            payload_key = (canonicalize_url(source_url), content_sha256)
            if payload_key in seen_payloads:
                report.duplicate_source_payloads += 1
                report.records.append(
                    LegacyDocumentIntakeRecord(
                        legacy_document_id=legacy_id,
                        source_url=source_url,
                        outcome="duplicate_source_payload",
                        target_version_id=seen_payloads[payload_key],
                        content_sha256=content_sha256,
                    )
                )
                continue
            existing = repository.find_version(source_url, content_sha256)
            if existing is not None:
                seen_payloads[payload_key] = existing.id
                report.deduplicated_versions += 1
                report.records.append(
                    LegacyDocumentIntakeRecord(
                        legacy_document_id=legacy_id,
                        source_url=source_url,
                        outcome="deduplicated",
                        target_version_id=existing.id,
                        content_sha256=content_sha256,
                    )
                )
                continue
            report.planned_imports += 1
            if dry_run:
                seen_payloads[payload_key] = None
                report.records.append(
                    LegacyDocumentIntakeRecord(
                        legacy_document_id=legacy_id,
                        source_url=source_url,
                        outcome="planned_import",
                        content_sha256=content_sha256,
                    )
                )
                continue
            raw = _loads(row.get("raw_json"), {})
            raw = raw if isinstance(raw, dict) else {}
            version = repository.store_capture(
                CapturedPage(
                    source_url=source_url,
                    title=str(row.get("title") or source_url),
                    payload=payload,
                    content_type=_content_type(row, path),
                    privacy_scope=str(row.get("privacy_scope") or "private"),
                    rights_basis=str(
                        row.get("license_status") or "private_review_required"
                    ),
                    capture_method=str(row.get("extraction_method") or "legacy_import"),
                    author=(str(raw["author"]) if raw.get("author") else None),
                    publisher=(
                        str(raw["publisher"]) if raw.get("publisher") else None
                    ),
                    captured_at=str(row.get("created_at")),
                    raw={
                        "legacy_document_id": legacy_id,
                        "legacy_artifact_id": row.get("original_artifact_id"),
                        "legacy_normalized_event_id": row.get("normalized_event_id"),
                        "legacy_raw": raw,
                    },
                )
            )
            seen_payloads[payload_key] = version.id
            report.imported_versions += 1
            report.records.append(
                LegacyDocumentIntakeRecord(
                    legacy_document_id=legacy_id,
                    source_url=source_url,
                    outcome="imported",
                    target_version_id=version.id,
                    content_sha256=content_sha256,
                )
            )
        except Exception as exc:
            report.failed += 1
            report.records.append(
                LegacyDocumentIntakeRecord(
                    legacy_document_id=legacy_id,
                    source_url=source_url,
                    outcome="failed",
                    reason=f"{type(exc).__name__}: {exc}",
                )
            )
    return report
