from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, is_dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Self
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from getinfo.paper_atlas.integrity import normalize_external_identifier


QueueStatus = Literal["ready_for_sync", "queued_handoff"]
HandoffReason = Literal["zotero_credentials_missing", "zotero_api_unavailable"]

_FULL_TEXT_KEYS = frozenset(
    {
        "body",
        "content",
        "document_text",
        "full_text",
        "fulltext",
        "private_full_text",
        "raw_private_full_text",
        "source_text",
    }
)
_HANDOFF_REASON_ORDER = {
    "zotero_credentials_missing": 0,
    "zotero_api_unavailable": 1,
}


def _plain(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [_plain(item) for item in value]
    return value


def _canonical_json(value: object) -> str:
    return json.dumps(
        _plain(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _canonical_json_bytes(value: object) -> bytes:
    return (_canonical_json(value) + "\n").encode("utf-8")


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _text(value: object) -> str:
    return " ".join(str(value or "").split())


def _as_mapping(value: object | None) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, BaseModel):
        return value.model_dump(mode="python")
    if isinstance(value, Mapping):
        return {str(key): item for key, item in value.items()}
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    names = (
        "id",
        "topic_id",
        "topic_ids",
        "dossier_id",
        "dossier_ids",
        "privacy_scope",
        "studyos_note_path",
        "evidence_ids",
        "provenance_ids",
        "publications",
    )
    return {
        name: getattr(value, name)
        for name in names
        if hasattr(value, name)
    }


def _json_mapping(value: object) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return {str(key): item for key, item in value.items()}
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return _as_mapping(parsed)


def _metadata_layers(publication: object) -> tuple[dict[str, Any], ...]:
    direct = _as_mapping(publication)
    raw_json = _json_mapping(direct.get("raw_json"))
    raw = _json_mapping(direct.get("raw"))
    return direct, raw_json, raw


def _first(layers: Iterable[Mapping[str, Any]], *names: str) -> object | None:
    for layer in layers:
        for name in names:
            if name in layer and layer[name] is not None:
                return layer[name]
    return None


def _iter_strings(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)):
        values: Iterable[object] = (value,)
    elif isinstance(value, Iterable):
        values = value
    else:
        values = (value,)
    return tuple(_text(item) for item in values if _text(item))


def _sorted_strings(*values: object) -> tuple[str, ...]:
    return tuple(sorted({item for value in values for item in _iter_strings(value)}))


def _authors(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)):
        values: Iterable[object] = (value,)
    elif isinstance(value, Iterable):
        values = value
    else:
        values = (value,)
    result: list[str] = []
    for item in values:
        if isinstance(item, Mapping):
            nested_author = item.get("author")
            if isinstance(nested_author, Mapping):
                candidate = nested_author.get("display_name") or nested_author.get("name")
            else:
                candidate = item.get("name") or item.get("display_name") or item.get("full_name")
        else:
            candidate = item
        normalized = _text(candidate)
        if normalized and normalized not in result:
            result.append(normalized)
    return tuple(result)


def _external_ids(layers: tuple[dict[str, Any], ...]) -> dict[str, object]:
    value = _first(layers, "external_ids")
    if isinstance(value, Mapping):
        return {str(key).strip().casefold(): item for key, item in value.items()}
    if isinstance(value, Iterable) and not isinstance(value, (str, bytes)):
        result: dict[str, object] = {}
        for item in value:
            if (
                isinstance(item, Sequence)
                and not isinstance(item, (str, bytes))
                and len(item) == 2
            ):
                result[str(item[0]).strip().casefold()] = item[1]
        return result
    return {}


def _identifier(
    layers: tuple[dict[str, Any], ...],
    kind: Literal["doi", "arxiv"],
) -> str | None:
    direct_names = ("doi",) if kind == "doi" else ("arxiv_id", "arxiv")
    raw = _first(layers, *direct_names)
    if raw is None:
        raw = _external_ids(layers).get(kind)
    if not _text(raw):
        return None
    normalized, version = normalize_external_identifier(kind, raw)
    return version or normalized


def _year(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and 1000 <= value <= 2999:
        return value
    text = _text(value)
    match = re.search(r"(?<!\d)([12]\d{3})(?!\d)", text)
    return int(match.group(1)) if match else None


def _citekey(publication_id: str, supplied: object) -> str:
    value = _text(supplied).removeprefix("@").strip()
    if value:
        normalized = re.sub(r"[^A-Za-z0-9_:.+\-]+", "_", value).strip("_")
        if normalized:
            return normalized
    identifier = re.sub(
        r"[^a-z0-9]+",
        "_",
        publication_id.casefold(),
    ).strip("_")
    return f"getinfo_{identifier or _digest(publication_id)[:16]}"


def _contains_full_text(value: object) -> bool:
    if isinstance(value, Mapping):
        for raw_key, item in value.items():
            key = re.sub(r"[^a-z0-9]+", "_", str(raw_key).casefold()).strip("_")
            if key in _FULL_TEXT_KEYS and item not in (None, "", (), [], {}):
                return True
            if key == "raw_json" and isinstance(item, str):
                if _contains_full_text(_json_mapping(item)):
                    return True
            elif _contains_full_text(item):
                return True
    elif isinstance(value, Iterable) and not isinstance(value, (str, bytes)):
        return any(_contains_full_text(item) for item in value)
    return False


def _canonical_pdf_reference(value: object) -> tuple[str | None, str | None]:
    text = str(value or "").strip()
    if not text:
        return None, None
    parsed = urlparse(text)
    if parsed.scheme or parsed.netloc:
        if parsed.scheme.casefold() in {"http", "https"}:
            return None, "remote_pdf_path_omitted"
        return None, "non_local_pdf_path_omitted"
    path = PurePosixPath(text)
    if not path.is_absolute() or ".." in path.parts:
        return None, "noncanonical_pdf_path_omitted"
    if path.suffix.casefold() != ".pdf":
        return None, "non_pdf_canonical_path_omitted"
    return str(path), None


class ZoteroSyncRecord(BaseModel):
    """One metadata-only, replayable Zotero synchronization request."""

    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    publication_id: str = Field(min_length=1)
    doi: str | None = None
    arxiv_id: str | None = None
    title: str = Field(min_length=1)
    authors: tuple[str, ...]
    year: int | None = Field(default=None, ge=1000, le=2999)
    citekey: str = Field(min_length=1)
    canonical_pdf_path: str | None = None
    canonical_url: str | None = None
    pdf_url: str | None = None
    venue: str | None = None
    published_at: str | None = None
    dossier_id: str = Field(min_length=1)
    topic_ids: tuple[str, ...] = ()
    reading_state: str = Field(min_length=1)
    studyos_note_path: str | None = None
    evidence_ids: tuple[str, ...] = ()
    provenance_ids: tuple[str, ...] = ()
    privacy_scope: str = Field(min_length=1)
    content_policy: Literal["bibliographic_metadata_only"] = "bibliographic_metadata_only"
    full_text_included: Literal[False] = False
    boundary_reasons: tuple[str, ...] = ()
    record_id: str = ""
    record_sha256: str = ""

    @field_validator("topic_ids", "evidence_ids", "provenance_ids", "boundary_reasons")
    @classmethod
    def normalize_unordered_values(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _sorted_strings(value)

    @field_validator("authors")
    @classmethod
    def normalize_authors(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _authors(value)

    @model_validator(mode="after")
    def populate_identity_and_hash(self) -> Self:
        identity_payload = self.model_dump(
            mode="json",
            exclude={"record_id", "record_sha256"},
        )
        expected_id = f"zotero_sync_{_digest(identity_payload)[:24]}"
        if self.record_id and self.record_id != expected_id:
            raise ValueError("record_id does not match canonical Zotero metadata")
        if not self.record_id:
            object.__setattr__(self, "record_id", expected_id)
        expected_hash = _digest(
            self.model_dump(mode="json", exclude={"record_sha256"})
        )
        if self.record_sha256 and self.record_sha256 != expected_hash:
            raise ValueError("record_sha256 does not match canonical Zotero record")
        if not self.record_sha256:
            object.__setattr__(self, "record_sha256", expected_hash)
        return self

    @property
    def id(self) -> str:
        return self.record_id

    @property
    def dossier_ids(self) -> tuple[str, ...]:
        return (self.dossier_id,)


class ZoteroImportPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    mode: Literal["queue_only", "handoff_only"]
    mutates_zotero_database: Literal[False] = False
    copies_full_text: Literal[False] = False
    requires_human_or_sync_worker: Literal[True] = True


class ZoteroSyncHandoff(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["queued_non_blocking"] = "queued_non_blocking"
    reason_codes: tuple[HandoffReason, ...] = Field(min_length=1)
    blocks_research: Literal[False] = False
    next_action: Literal["configure_zotero_sync_worker_and_replay_manifest"] = (
        "configure_zotero_sync_worker_and_replay_manifest"
    )

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(
        cls,
        value: tuple[HandoffReason, ...],
    ) -> tuple[HandoffReason, ...]:
        return tuple(
            sorted(
                set(value),
                key=lambda item: _HANDOFF_REASON_ORDER[item],
            )
        )


class ZoteroQueueManifest(BaseModel):
    """Deterministic queue payload; execution belongs to a separate sync worker."""

    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    schema_version: Literal[2] = 2
    queue_kind: Literal["studyos_zotero_queue"] = "studyos_zotero_queue"
    status: QueueStatus
    records: tuple[ZoteroSyncRecord, ...]
    credentials_available: bool
    api_available: bool
    research_blocking: Literal[False] = False
    import_policy: ZoteroImportPolicy
    handoff: ZoteroSyncHandoff | None
    run_id: str | None = None
    topic_id: str | None = None
    dossier_id: str | None = None
    queue_id: str = ""
    manifest_sha256: str = ""

    @field_validator("records")
    @classmethod
    def normalize_records(
        cls,
        value: tuple[ZoteroSyncRecord, ...],
    ) -> tuple[ZoteroSyncRecord, ...]:
        unique = {item.record_sha256: item for item in value}
        return tuple(
            sorted(
                unique.values(),
                key=lambda item: (
                    item.publication_id,
                    item.dossier_id,
                    item.record_sha256,
                ),
            )
        )

    @model_validator(mode="after")
    def validate_state_and_populate_hash(self) -> Self:
        ready = self.credentials_available and self.api_available
        expected_status: QueueStatus = "ready_for_sync" if ready else "queued_handoff"
        if self.status != expected_status:
            raise ValueError("Zotero queue status does not match declared capabilities")
        if ready:
            if self.handoff is not None or self.import_policy.mode != "queue_only":
                raise ValueError("ready Zotero queue cannot carry a handoff-only policy")
        else:
            expected_reasons: tuple[HandoffReason, ...] = tuple(
                reason
                for available, reason in (
                    (self.credentials_available, "zotero_credentials_missing"),
                    (self.api_available, "zotero_api_unavailable"),
                )
                if not available
            )
            if (
                self.handoff is None
                or self.handoff.reason_codes != expected_reasons
                or self.import_policy.mode != "handoff_only"
            ):
                raise ValueError("queued Zotero handoff does not describe missing capabilities")

        payload = self.model_dump(
            mode="json",
            exclude={"queue_id", "manifest_sha256"},
        )
        expected_hash = _digest(payload)
        expected_id = f"zotero_queue_{expected_hash[:24]}"
        if self.queue_id and self.queue_id != expected_id:
            raise ValueError("queue_id does not match canonical Zotero manifest")
        if self.manifest_sha256 and self.manifest_sha256 != expected_hash:
            raise ValueError("manifest_sha256 does not match canonical Zotero manifest")
        if not self.queue_id:
            object.__setattr__(self, "queue_id", expected_id)
        if not self.manifest_sha256:
            object.__setattr__(self, "manifest_sha256", expected_hash)
        return self

    @property
    def batch_id(self) -> str:
        return self.queue_id

    @property
    def batch_hash(self) -> str:
        return self.manifest_sha256


class ZoteroQueueReceipt(BaseModel):
    """Replay receipt for an atomically persisted metadata-only queue."""

    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    schema_version: Literal[1] = 1
    receipt_kind: Literal["zotero_queue_artifact"] = "zotero_queue_artifact"
    run_id: str = Field(min_length=1)
    topic_id: str = Field(min_length=1)
    dossier_id: str = Field(min_length=1)
    record_count: int = Field(ge=0)
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    queue_manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    queue_id: str = Field(min_length=1)
    artifact_path: str = Field(min_length=1)
    receipt_path: str = Field(min_length=1)
    status: QueueStatus
    research_blocking: Literal[False] = False


def _context_id(context: Mapping[str, Any], *names: str) -> str | None:
    value = _first((context,), *names)
    normalized = _text(value)
    return normalized or None


def _publication_id(
    layers: tuple[dict[str, Any], ...],
    doi: str | None,
    arxiv_id: str | None,
) -> str:
    supplied = _text(_first(layers, "publication_id", "id", "record_id"))
    if supplied:
        return supplied
    title = _text(_first(layers, "title"))
    identity = doi or arxiv_id or title
    if not identity:
        raise ValueError("publication_id or bibliographic identity is required")
    return f"publication_{_digest(identity)[:24]}"


def _record_from_metadata(
    publication: object,
    *,
    topic: Mapping[str, Any],
    dossier: Mapping[str, Any],
    dossier_id: str | None,
    studyos_note_path: str | None,
    reading_state: str,
) -> ZoteroSyncRecord:
    layers = _metadata_layers(publication)
    doi = _identifier(layers, "doi")
    arxiv_id = _identifier(layers, "arxiv")
    publication_id = _publication_id(layers, doi, arxiv_id)
    title = _text(_first(layers, "title", "display_name"))
    if not title:
        raise ValueError(f"publication title is required: {publication_id}")

    publication_dossier_id = _text(_first(layers, "dossier_id"))
    resolved_dossier_id = dossier_id or _context_id(dossier, "dossier_id", "id")
    if (
        publication_dossier_id
        and resolved_dossier_id
        and publication_dossier_id != resolved_dossier_id
    ):
        raise ValueError(
            f"publication {publication_id} belongs to a different dossier"
        )
    resolved_dossier_id = publication_dossier_id or resolved_dossier_id
    if not resolved_dossier_id:
        publication_dossier_ids = _iter_strings(_first(layers, "dossier_ids"))
        if len(publication_dossier_ids) == 1:
            resolved_dossier_id = publication_dossier_ids[0]
    if not resolved_dossier_id:
        raise ValueError(f"dossier_id is required for publication {publication_id}")

    published_at = _text(
        _first(layers, "published_at", "publication_date", "date", "issued")
    ) or None
    year = _year(_first(layers, "year")) or _year(published_at)
    canonical_pdf_path, path_boundary = _canonical_pdf_reference(
        _first(layers, "canonical_pdf_path", "local_pdf_path", "pdf_path")
    )
    boundary_reasons: list[str] = []
    if path_boundary:
        boundary_reasons.append(path_boundary)
    if canonical_pdf_path and _first(layers, "pdf_storage_authorized") is False:
        canonical_pdf_path = None
        boundary_reasons.append("copyright_restricted_pdf_path_omitted")
    if _contains_full_text(_as_mapping(publication)):
        boundary_reasons.append("private_full_text_omitted")

    publication_evidence = _first(layers, "evidence_ids", "source_evidence_ids")
    publication_provenance = _first(
        layers,
        "provenance_ids",
        "source_provenance_ids",
        "source_event_ids",
    )
    evidence_ids = _sorted_strings(
        publication_evidence
        if _iter_strings(publication_evidence)
        else dossier.get("evidence_ids") or topic.get("evidence_ids")
    )
    provenance_ids = _sorted_strings(
        publication_provenance
        if _iter_strings(publication_provenance)
        else dossier.get("provenance_ids") or topic.get("provenance_ids")
    )
    topic_ids = _sorted_strings(
        _first(layers, "topic_ids", "topic_id"),
        _context_id(topic, "topic_id", "id"),
    )
    note_path = _text(
        _first(layers, "studyos_note_path")
        or studyos_note_path
        or dossier.get("studyos_note_path")
    ) or None
    scope = _text(
        _first(layers, "privacy_scope")
        or dossier.get("privacy_scope")
        or topic.get("privacy_scope")
        or "private"
    ).casefold()

    return ZoteroSyncRecord(
        publication_id=publication_id,
        doi=doi,
        arxiv_id=arxiv_id,
        title=title,
        authors=_authors(_first(layers, "authors", "authorships")),
        year=year,
        citekey=_citekey(publication_id, _first(layers, "citekey", "citation_key")),
        canonical_pdf_path=canonical_pdf_path,
        canonical_url=_text(_first(layers, "canonical_url", "url")) or None,
        pdf_url=_text(_first(layers, "pdf_url")) or None,
        venue=_text(_first(layers, "venue", "journal", "conference")) or None,
        published_at=published_at,
        dossier_id=resolved_dossier_id,
        topic_ids=topic_ids,
        reading_state=_text(_first(layers, "reading_state") or reading_state),
        studyos_note_path=note_path,
        evidence_ids=evidence_ids,
        provenance_ids=provenance_ids,
        privacy_scope=scope,
        boundary_reasons=tuple(boundary_reasons),
    )


def _required_text(value: object, *, field_name: str) -> str:
    normalized = _text(value)
    if not normalized:
        raise ValueError(f"{field_name} is required")
    return normalized


def _sqlite_rows(
    connection: sqlite3.Connection,
    statement: str,
    parameters: Sequence[object] = (),
) -> list[dict[str, Any]]:
    cursor = connection.execute(statement, tuple(parameters))
    columns = tuple(item[0] for item in cursor.description or ())
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def _sqlite_dossier_context(
    connection: sqlite3.Connection,
    *,
    topic_id: str,
    dossier_id: str,
) -> dict[str, Any]:
    topic_rows = _sqlite_rows(
        connection,
        "SELECT id FROM research_topics WHERE id=?",
        (topic_id,),
    )
    if not topic_rows:
        raise ValueError(f"unknown research topic: {topic_id}")

    dossier_rows = _sqlite_rows(
        connection,
        """
        SELECT id, primary_topic_id, privacy_scope, raw_json
        FROM research_dossiers
        WHERE id=?
        """,
        (dossier_id,),
    )
    if not dossier_rows:
        raise ValueError(f"unknown research dossier: {dossier_id}")
    dossier = dossier_rows[0]
    if _text(dossier.get("primary_topic_id")) != topic_id:
        raise ValueError(
            f"dossier {dossier_id} is not bound to research topic {topic_id}"
        )

    raw = _json_mapping(dossier.get("raw_json"))
    return {
        "id": dossier_id,
        "privacy_scope": _text(dossier.get("privacy_scope")) or "private",
        "studyos_note_path": _text(raw.get("studyos_note_path")) or None,
    }


def _sqlite_public_dossier_publications(
    connection: sqlite3.Connection,
    *,
    topic_id: str,
    dossier_id: str,
) -> tuple[dict[str, Any], ...]:
    rows = _sqlite_rows(
        connection,
        """
        WITH exact_dossier_evidence AS (
          SELECT
            de.id AS dossier_evidence_id,
            de.evidence_id AS dossier_evidence_anchor_id,
            de.ref_type AS dossier_ref_type,
            de.ref_id AS dossier_ref_id,
            de.source_document_id,
            de.document_chunk_id,
            de.position
          FROM dossier_evidence de
          WHERE de.dossier_id=?
            AND lower(trim(de.privacy_scope))='public'
        ),
        public_topic_evidence AS (
          SELECT
            de.dossier_evidence_id,
            de.dossier_evidence_anchor_id,
            de.dossier_ref_id,
            de.source_document_id,
            de.document_chunk_id,
            de.position,
            te.id,
            te.ref_id,
            te.source_id,
            te.evidence_url
          FROM exact_dossier_evidence de
          JOIN topic_evidence te ON te.id=de.dossier_evidence_anchor_id
          WHERE te.topic_id=?
            AND lower(trim(te.privacy_level))='public'
        ),
        direct_links AS (
          SELECT
            de.dossier_evidence_id,
            de.dossier_evidence_anchor_id,
            de.dossier_ref_id,
            de.source_document_id,
            de.document_chunk_id,
            NULL AS topic_evidence_id,
            NULL AS topic_evidence_ref_id,
            NULL AS topic_evidence_source_id,
            p.id AS publication_id,
            0 AS link_priority
          FROM exact_dossier_evidence de
          JOIN publications p
            ON lower(trim(de.dossier_ref_type))='publication'
           AND de.dossier_ref_id=p.id
        ),
        url_links AS (
          SELECT
            te.dossier_evidence_id,
            te.dossier_evidence_anchor_id,
            te.dossier_ref_id,
            te.source_document_id,
            te.document_chunk_id,
            te.id AS topic_evidence_id,
            te.ref_id AS topic_evidence_ref_id,
            te.source_id AS topic_evidence_source_id,
            p.id AS publication_id,
            1 AS link_priority
          FROM public_topic_evidence te
          JOIN publications p
            ON NULLIF(trim(te.evidence_url), '') IS NOT NULL
           AND (
                te.evidence_url=p.canonical_url
                OR te.evidence_url=p.pdf_url
           )
        ),
        fallback_links AS (
          SELECT DISTINCT
            te.dossier_evidence_id,
            te.dossier_evidence_anchor_id,
            te.dossier_ref_id,
            te.source_document_id,
            te.document_chunk_id,
            te.id AS topic_evidence_id,
            te.ref_id AS topic_evidence_ref_id,
            te.source_id AS topic_evidence_source_id,
            p.id AS publication_id,
            CASE WHEN te.ref_id=p.id THEN 2 ELSE 3 END AS link_priority
          FROM public_topic_evidence te
          LEFT JOIN event_entities ee
            ON ee.event_id=te.ref_id
           AND lower(trim(ee.role))='publication'
          JOIN publications p
            ON te.ref_id=p.id
            OR ee.entity_id=p.id
            OR (
                 NULLIF(trim(p.entity_id), '') IS NOT NULL
                 AND ee.entity_id=p.entity_id
            )
          WHERE NOT EXISTS (
            SELECT 1
            FROM publications exact_publication
            WHERE NULLIF(trim(te.evidence_url), '') IS NOT NULL
              AND (
                   te.evidence_url=exact_publication.canonical_url
                   OR te.evidence_url=exact_publication.pdf_url
              )
          )
        ),
        links AS (
          SELECT * FROM direct_links
          UNION ALL
          SELECT * FROM url_links
          UNION ALL
          SELECT * FROM fallback_links
        )
        SELECT
          p.id,
          p.entity_id,
          p.title,
          p.canonical_url,
          p.pdf_url,
          p.venue,
          p.published_at,
          p.doi,
          p.arxiv_id,
          p.raw_json,
          links.dossier_evidence_id,
          links.dossier_evidence_anchor_id,
          links.dossier_ref_id,
          links.source_document_id,
          links.document_chunk_id,
          links.topic_evidence_id,
          links.topic_evidence_ref_id,
          links.topic_evidence_source_id,
          links.link_priority
        FROM links
        JOIN publications p ON p.id=links.publication_id
        ORDER BY
          p.id ASC,
          links.link_priority ASC,
          links.topic_evidence_id ASC,
          links.topic_evidence_ref_id ASC
        """,
        (dossier_id, topic_id),
    )

    publications: dict[str, dict[str, Any]] = {}
    evidence_ids: dict[str, set[str]] = {}
    provenance_ids: dict[str, set[str]] = {}
    for row in rows:
        publication_id = _required_text(row.get("id"), field_name="publication id")
        publications.setdefault(
            publication_id,
            {
                "id": publication_id,
                "entity_id": row.get("entity_id"),
                "title": row.get("title"),
                "canonical_url": row.get("canonical_url"),
                "pdf_url": row.get("pdf_url"),
                "venue": row.get("venue"),
                "published_at": row.get("published_at"),
                "doi": row.get("doi"),
                "arxiv_id": row.get("arxiv_id"),
                "raw_json": row.get("raw_json"),
                "privacy_scope": "public",
            },
        )
        topic_evidence_id = _text(row.get("topic_evidence_id"))
        if topic_evidence_id:
            evidence_ids.setdefault(publication_id, set()).add(topic_evidence_id)
            provenance_keys = (
                "topic_evidence_ref_id",
                "topic_evidence_source_id",
            )
        else:
            for key in ("dossier_evidence_id", "dossier_evidence_anchor_id"):
                evidence_id = _text(row.get(key))
                if evidence_id:
                    evidence_ids.setdefault(publication_id, set()).add(evidence_id)
            provenance_keys = (
                "dossier_ref_id",
                "source_document_id",
                "document_chunk_id",
            )
        for key in provenance_keys:
            provenance_id = _text(row.get(key))
            if provenance_id:
                provenance_ids.setdefault(publication_id, set()).add(provenance_id)

    result: list[dict[str, Any]] = []
    for publication_id in sorted(publications):
        publication = publications[publication_id]
        publication["evidence_ids"] = sorted(evidence_ids.get(publication_id, set()))
        publication["provenance_ids"] = sorted(
            provenance_ids.get(publication_id, set())
        )
        result.append(publication)
    return tuple(result)


def _safe_artifact_directory(
    artifact_dir: str | Path,
    *,
    identity: Mapping[str, str],
) -> Path:
    root = Path(artifact_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"artifact_dir is not a directory: {root}")

    queue_directory = root / f"zotero-queue-{_digest(identity)[:24]}"
    if queue_directory.is_symlink():
        raise ValueError("Zotero queue artifact directory cannot be a symlink")
    queue_directory.mkdir(parents=False, exist_ok=True)
    queue_directory = queue_directory.resolve()
    if not queue_directory.is_relative_to(root):
        raise ValueError("Zotero queue artifact path escapes artifact_dir")
    return queue_directory


def _safe_artifact_path(directory: Path, filename: str) -> Path:
    path = directory / filename
    if path.is_symlink():
        raise ValueError(f"Zotero queue artifact cannot be a symlink: {path}")
    if not path.resolve().is_relative_to(directory.resolve()):
        raise ValueError("Zotero queue artifact path escapes its queue directory")
    return path


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    if path.exists():
        if not path.is_file():
            raise ValueError(f"Zotero queue artifact is not a file: {path}")
        if path.read_bytes() == payload:
            return

    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
        temporary_path.replace(path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


class ZoteroBibliographicQueueAdapter:
    """Build and persist metadata queues without secrets, network, or Zotero mutation."""

    def __init__(
        self,
        *,
        credentials_available: bool = False,
        api_available: bool = False,
    ) -> None:
        self.credentials_available = bool(credentials_available)
        self.api_available = bool(api_available)

    def build(
        self,
        publications: Iterable[object] | None = None,
        *,
        topic: object | None = None,
        dossier: object | None = None,
        dossier_id: str | None = None,
        studyos_note_path: str | None = None,
        reading_state: str = "unread",
        run_id: str | None = None,
    ) -> ZoteroQueueManifest:
        topic_metadata = _as_mapping(topic)
        dossier_metadata = _as_mapping(dossier)
        source_publications = publications
        if source_publications is None:
            source_publications = (
                topic_metadata.get("publications")
                or dossier_metadata.get("publications")
                or ()
            )
        if isinstance(source_publications, (str, bytes, Mapping)):
            source_publications = (source_publications,)

        records = tuple(
            _record_from_metadata(
                publication,
                topic=topic_metadata,
                dossier=dossier_metadata,
                dossier_id=_text(dossier_id) or None,
                studyos_note_path=_text(studyos_note_path) or None,
                reading_state=_text(reading_state) or "unread",
            )
            for publication in source_publications
        )
        ready = self.credentials_available and self.api_available
        reason_codes: tuple[HandoffReason, ...] = tuple(
            reason
            for available, reason in (
                (self.credentials_available, "zotero_credentials_missing"),
                (self.api_available, "zotero_api_unavailable"),
            )
            if not available
        )
        handoff = (
            None
            if ready
            else ZoteroSyncHandoff(reason_codes=reason_codes)
        )
        return ZoteroQueueManifest(
            status="ready_for_sync" if ready else "queued_handoff",
            records=records,
            credentials_available=self.credentials_available,
            api_available=self.api_available,
            import_policy=ZoteroImportPolicy(
                mode="queue_only" if ready else "handoff_only"
            ),
            handoff=handoff,
            run_id=_text(run_id) or None,
            topic_id=_context_id(topic_metadata, "topic_id", "id"),
            dossier_id=(
                _text(dossier_id)
                or _context_id(dossier_metadata, "dossier_id", "id")
            ),
        )

    def build_from_sqlite(
        self,
        connection: sqlite3.Connection,
        *,
        topic_id: str,
        dossier_id: str,
        run_id: str,
        studyos_note_path: str | None = None,
        reading_state: str = "unread",
    ) -> ZoteroQueueManifest:
        """Build from exact, public topic evidence using read-only SQLite queries."""

        resolved_topic_id = _required_text(topic_id, field_name="topic_id")
        resolved_dossier_id = _required_text(dossier_id, field_name="dossier_id")
        resolved_run_id = _required_text(run_id, field_name="run_id")
        dossier = _sqlite_dossier_context(
            connection,
            topic_id=resolved_topic_id,
            dossier_id=resolved_dossier_id,
        )
        publications = _sqlite_public_dossier_publications(
            connection,
            topic_id=resolved_topic_id,
            dossier_id=resolved_dossier_id,
        )
        return self.build(
            publications,
            topic={"id": resolved_topic_id},
            dossier=dossier,
            dossier_id=resolved_dossier_id,
            studyos_note_path=studyos_note_path,
            reading_state=reading_state,
            run_id=resolved_run_id,
        )

    def persist(
        self,
        connection: sqlite3.Connection,
        *,
        topic_id: str,
        dossier_id: str,
        run_id: str,
        artifact_dir: str | Path,
        studyos_note_path: str | None = None,
        reading_state: str = "unread",
    ) -> ZoteroQueueReceipt:
        """Atomically persist a deterministic manifest and replay receipt."""

        resolved_topic_id = _required_text(topic_id, field_name="topic_id")
        resolved_dossier_id = _required_text(dossier_id, field_name="dossier_id")
        resolved_run_id = _required_text(run_id, field_name="run_id")
        manifest = self.build_from_sqlite(
            connection,
            topic_id=resolved_topic_id,
            dossier_id=resolved_dossier_id,
            run_id=resolved_run_id,
            studyos_note_path=studyos_note_path,
            reading_state=reading_state,
        )
        queue_directory = _safe_artifact_directory(
            artifact_dir,
            identity={
                "run_id": resolved_run_id,
                "topic_id": resolved_topic_id,
                "dossier_id": resolved_dossier_id,
                "queue_id": manifest.queue_id,
            },
        )
        manifest_path = _safe_artifact_path(queue_directory, "manifest.json")
        receipt_path = _safe_artifact_path(queue_directory, "receipt.json")

        manifest_bytes = _canonical_json_bytes(manifest.model_dump(mode="json"))
        _atomic_write_bytes(manifest_path, manifest_bytes)
        persisted_manifest = manifest_path.read_bytes()
        if persisted_manifest != manifest_bytes:
            raise OSError("persisted Zotero manifest does not match canonical bytes")

        receipt = ZoteroQueueReceipt(
            run_id=resolved_run_id,
            topic_id=resolved_topic_id,
            dossier_id=resolved_dossier_id,
            record_count=len(manifest.records),
            manifest_sha256=hashlib.sha256(persisted_manifest).hexdigest(),
            queue_manifest_sha256=manifest.manifest_sha256,
            queue_id=manifest.queue_id,
            artifact_path=str(manifest_path),
            receipt_path=str(receipt_path),
            status=manifest.status,
        )
        receipt_bytes = _canonical_json_bytes(receipt.model_dump(mode="json"))
        _atomic_write_bytes(receipt_path, receipt_bytes)
        if receipt_path.read_bytes() != receipt_bytes:
            raise OSError("persisted Zotero receipt does not match canonical bytes")
        return receipt


def _validated_queue_artifact_path(
    value: str,
    *,
    artifact_dir: str | Path,
    kind: str,
) -> tuple[Path | None, str | None]:
    root = Path(artifact_dir).resolve()
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = root / candidate
    if candidate.is_symlink():
        return None, f"zotero_{kind}_symlink"
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        return None, f"zotero_{kind}_outside_artifact_dir"
    if not resolved.is_file():
        return None, f"zotero_{kind}_missing"
    return resolved, None


def validate_zotero_queue_artifacts(
    receipt_payload: Mapping[str, Any],
    *,
    artifact_dir: str | Path,
    connection: sqlite3.Connection | None = None,
) -> str | None:
    """Return a stable invalidation reason, or ``None`` for a replayable queue."""

    try:
        expected_receipt = ZoteroQueueReceipt.model_validate(receipt_payload)
    except (TypeError, ValueError):
        return "zotero_receipt_payload_invalid"

    manifest_path, reason = _validated_queue_artifact_path(
        expected_receipt.artifact_path,
        artifact_dir=artifact_dir,
        kind="manifest",
    )
    if reason:
        return reason
    receipt_path, reason = _validated_queue_artifact_path(
        expected_receipt.receipt_path,
        artifact_dir=artifact_dir,
        kind="receipt",
    )
    if reason:
        return reason
    assert manifest_path is not None
    assert receipt_path is not None

    try:
        receipt_bytes = receipt_path.read_bytes()
        persisted_receipt = ZoteroQueueReceipt.model_validate_json(receipt_bytes)
    except (OSError, ValueError):
        return "zotero_receipt_unreadable"
    expected_receipt_bytes = _canonical_json_bytes(
        expected_receipt.model_dump(mode="json")
    )
    if receipt_bytes != expected_receipt_bytes or persisted_receipt != expected_receipt:
        return "zotero_receipt_content_mismatch"

    try:
        manifest_bytes = manifest_path.read_bytes()
    except OSError:
        return "zotero_manifest_unreadable"
    if hashlib.sha256(manifest_bytes).hexdigest() != expected_receipt.manifest_sha256:
        return "zotero_manifest_sha256_mismatch"
    try:
        manifest = ZoteroQueueManifest.model_validate_json(manifest_bytes)
    except ValueError:
        return "zotero_manifest_invalid"
    if manifest_bytes != _canonical_json_bytes(manifest.model_dump(mode="json")):
        return "zotero_manifest_noncanonical"
    if manifest.manifest_sha256 != expected_receipt.queue_manifest_sha256:
        return "zotero_queue_manifest_sha256_mismatch"
    if manifest.queue_id != expected_receipt.queue_id:
        return "zotero_queue_id_mismatch"
    if manifest.run_id != expected_receipt.run_id:
        return "zotero_run_id_mismatch"
    if manifest.topic_id != expected_receipt.topic_id:
        return "zotero_topic_id_mismatch"
    if manifest.dossier_id != expected_receipt.dossier_id:
        return "zotero_dossier_id_mismatch"
    if manifest.status != expected_receipt.status:
        return "zotero_queue_status_mismatch"
    if len(manifest.records) != expected_receipt.record_count:
        return "zotero_record_count_mismatch"
    if any(
        record.dossier_id != expected_receipt.dossier_id
        or expected_receipt.topic_id not in record.topic_ids
        for record in manifest.records
    ):
        return "zotero_record_database_binding_mismatch"
    if connection is not None:
        try:
            dossier = _sqlite_dossier_context(
                connection,
                topic_id=expected_receipt.topic_id,
                dossier_id=expected_receipt.dossier_id,
            )
            publications = _sqlite_public_dossier_publications(
                connection,
                topic_id=expected_receipt.topic_id,
                dossier_id=expected_receipt.dossier_id,
            )
            records_by_publication = {
                record.publication_id: record for record in manifest.records
            }
            if len(records_by_publication) != len(manifest.records):
                return "zotero_database_snapshot_mismatch"
            if set(records_by_publication) != {
                _required_text(publication.get("id"), field_name="publication id")
                for publication in publications
            }:
                return "zotero_database_snapshot_mismatch"
            for publication in publications:
                publication_id = _required_text(
                    publication.get("id"),
                    field_name="publication id",
                )
                persisted_record = records_by_publication[publication_id]
                current_record = _record_from_metadata(
                    publication,
                    topic={"id": expected_receipt.topic_id},
                    dossier=dossier,
                    dossier_id=expected_receipt.dossier_id,
                    studyos_note_path=None,
                    reading_state="unread",
                )
                if current_record != persisted_record:
                    return "zotero_database_snapshot_mismatch"
        except (sqlite3.Error, TypeError, ValueError):
            return "zotero_database_revalidation_failed"
    return None


def build_zotero_queue_manifest(
    publications: Iterable[object] | None = None,
    *,
    topic: object | None = None,
    dossier: object | None = None,
    dossier_id: str | None = None,
    studyos_note_path: str | None = None,
    reading_state: str = "unread",
    credentials_available: bool = False,
    api_available: bool = False,
    run_id: str | None = None,
) -> ZoteroQueueManifest:
    """Build a replayable Zotero queue manifest from publication metadata."""

    return ZoteroBibliographicQueueAdapter(
        credentials_available=credentials_available,
        api_available=api_available,
    ).build(
        publications,
        topic=topic,
        dossier=dossier,
        dossier_id=dossier_id,
        studyos_note_path=studyos_note_path,
        reading_state=reading_state,
        run_id=run_id,
    )


def build_zotero_queue_manifest_from_sqlite(
    connection: sqlite3.Connection,
    *,
    topic_id: str,
    dossier_id: str,
    run_id: str,
    studyos_note_path: str | None = None,
    reading_state: str = "unread",
    credentials_available: bool = False,
    api_available: bool = False,
) -> ZoteroQueueManifest:
    """Build a deterministic Zotero queue from public topic evidence."""

    return ZoteroBibliographicQueueAdapter(
        credentials_available=credentials_available,
        api_available=api_available,
    ).build_from_sqlite(
        connection,
        topic_id=topic_id,
        dossier_id=dossier_id,
        run_id=run_id,
        studyos_note_path=studyos_note_path,
        reading_state=reading_state,
    )


def persist_zotero_queue(
    connection: sqlite3.Connection,
    *,
    topic_id: str,
    dossier_id: str,
    run_id: str,
    artifact_dir: str | Path,
    studyos_note_path: str | None = None,
    reading_state: str = "unread",
    credentials_available: bool = False,
    api_available: bool = False,
) -> ZoteroQueueReceipt:
    """Persist the public-topic Zotero queue and its non-blocking receipt."""

    return ZoteroBibliographicQueueAdapter(
        credentials_available=credentials_available,
        api_available=api_available,
    ).persist(
        connection,
        topic_id=topic_id,
        dossier_id=dossier_id,
        run_id=run_id,
        artifact_dir=artifact_dir,
        studyos_note_path=studyos_note_path,
        reading_state=reading_state,
    )


ZoteroAdapter = ZoteroBibliographicQueueAdapter
ZoteroSyncManifest = ZoteroQueueManifest
write_zotero_queue_artifacts = persist_zotero_queue


__all__ = [
    "ZoteroAdapter",
    "ZoteroBibliographicQueueAdapter",
    "ZoteroImportPolicy",
    "ZoteroQueueManifest",
    "ZoteroQueueReceipt",
    "ZoteroSyncHandoff",
    "ZoteroSyncManifest",
    "ZoteroSyncRecord",
    "build_zotero_queue_manifest",
    "build_zotero_queue_manifest_from_sqlite",
    "persist_zotero_queue",
    "validate_zotero_queue_artifacts",
    "write_zotero_queue_artifacts",
]
