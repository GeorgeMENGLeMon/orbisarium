from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

from getinfo.utils import append_jsonl, file_integrity_receipt, utc_now, write_json


DEFAULT_ZOTERO_IMPORT_ROOT = (
    Path("/Users/mengqingliu/StudyOS")
    / "_Sys"
    / "Apps"
    / "Zotero"
    / "Imports"
    / "Zotero_Import"
)


@dataclass(frozen=True)
class ZoteroSyncRecord:
    publication_id: str
    citekey: str
    title: str
    authors: tuple[str, ...]
    published_at: str | None
    venue: str | None
    doi: str | None
    arxiv_id: str | None
    canonical_url: str | None
    pdf_url: str | None
    canonical_pdf_path: str | None
    dossier_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    snapshot_ids: tuple[str, ...]
    studyos_note_path: str | None
    reading_state: str

    def manifest_dict(self) -> dict[str, Any]:
        value = asdict(self)
        for field in (
            "authors",
            "dossier_ids",
            "evidence_ids",
            "snapshot_ids",
        ):
            value[field] = list(value[field])
        return value


def _digest(*parts: object, size: int = 16) -> str:
    payload = "\n".join(str(part or "") for part in parts).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:size]


def _load_json(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if raw in (None, ""):
        return default
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _write_if_changed(path: Path, content: str) -> None:
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def resolve_zotero_import_root(
    *,
    artifact_dir: Path,
    explicit_root: str | Path | None = None,
) -> tuple[Path, str]:
    if explicit_root is not None:
        return Path(explicit_root).expanduser().resolve(), "explicit"
    configured = os.environ.get("GETINFO_ZOTERO_IMPORT_ROOT")
    if configured:
        return Path(configured).expanduser().resolve(), "explicit_env"
    if DEFAULT_ZOTERO_IMPORT_ROOT.exists():
        return DEFAULT_ZOTERO_IMPORT_ROOT.resolve(), "studyos_zotero_queue"
    return (artifact_dir / "zotero-import").resolve(), "artifact_queue"


def _latest_dossiers(
    conn: sqlite3.Connection,
    *,
    dossier_ids: tuple[str, ...] | None,
    limit: int,
) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    params: list[Any] = []
    dossier_filter = ""
    if dossier_ids:
        dossier_filter = (
            " AND d.id IN (" + ",".join("?" for _ in dossier_ids) + ")"
        )
        params.extend(dossier_ids)
    params.append(max(1, int(limit)))
    rows = conn.execute(
        f"""
        SELECT
          d.id AS dossier_id,
          d.primary_topic_id,
          d.privacy_scope,
          ds.id AS snapshot_id,
          ds.snapshot_json,
          ds.content_sha256 AS snapshot_sha256,
          ds.created_at AS snapshot_created_at
        FROM research_dossiers d
        JOIN dossier_snapshots ds
          ON ds.id = (
            SELECT latest.id
            FROM dossier_snapshots latest
            WHERE latest.dossier_id=d.id
            ORDER BY latest.dossier_version DESC, latest.created_at DESC
            LIMIT 1
          )
        WHERE d.status <> 'superseded'
          {dossier_filter}
        ORDER BY
          CASE d.priority
            WHEN 'p0' THEN 0
            WHEN 'p1' THEN 1
            WHEN 'p2' THEN 2
            ELSE 3
          END,
          d.updated_at DESC,
          d.id
        LIMIT ?
        """,
        params,
    ).fetchall()
    dossiers: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        snapshot = _load_json(item.get("snapshot_json"), {})
        if not isinstance(snapshot, dict):
            continue
        if (
            hashlib.sha256(_canonical_json(snapshot).encode("utf-8")).hexdigest()
            != str(item.get("snapshot_sha256") or "")
        ):
            continue
        item["snapshot"] = snapshot
        dossiers.append(item)
    return dossiers


def _snapshot_publication_refs(snapshot: dict[str, Any]) -> dict[str, list[str]]:
    references: dict[str, list[str]] = {}
    evidence = snapshot.get("evidence")
    if not isinstance(evidence, list):
        return references
    for item in evidence:
        if not isinstance(item, dict):
            continue
        if str(item.get("ref_type") or "").strip().lower() != "publication":
            continue
        ref_id = str(item.get("ref_id") or "")
        if not ref_id:
            continue
        evidence_id = str(item.get("evidence_id") or item.get("id") or "")
        references.setdefault(ref_id, [])
        if evidence_id and evidence_id not in references[ref_id]:
            references[ref_id].append(evidence_id)
    return references


def _paper_ids_for_dossier(
    conn: sqlite3.Connection,
    dossier: dict[str, Any],
) -> tuple[set[str], dict[str, list[str]]]:
    refs = _snapshot_publication_refs(dossier["snapshot"])
    publication_ids: set[str] = set()
    for ref_id in refs:
        matched = conn.execute(
            "SELECT id FROM publications WHERE id=?",
            (ref_id,),
        ).fetchone()
        if matched is not None:
            publication_ids.add(str(matched[0]))
    return publication_ids, refs


def _snapshot_source_run_ids(snapshot: dict[str, Any]) -> tuple[str, ...]:
    run_ids: set[str] = set()

    def add(value: Any) -> None:
        candidate = str(value or "").strip()
        if candidate:
            run_ids.add(candidate)

    dossier = snapshot.get("dossier")
    if isinstance(dossier, dict):
        raw = dossier.get("raw")
        if isinstance(raw, dict):
            add(raw.get("sync_run_id"))
            rebase = raw.get("last_snapshot_rebase")
            if isinstance(rebase, dict):
                add(rebase.get("run_id"))
    evidence = snapshot.get("evidence")
    if isinstance(evidence, list):
        for item in evidence:
            if not isinstance(item, dict):
                continue
            raw = item.get("raw")
            if isinstance(raw, dict):
                add(raw.get("sync_run_id"))
    events = snapshot.get("events")
    if isinstance(events, list):
        for item in events:
            if not isinstance(item, dict):
                continue
            payload = item.get("payload")
            if isinstance(payload, dict):
                add(payload.get("run_id"))
    return tuple(sorted(run_ids))


_DOI_PATTERN = re.compile(r"^10\.\d{4,9}/\S+$", re.IGNORECASE)
_ARXIV_PATTERN = re.compile(
    r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$",
    re.IGNORECASE,
)


def _publication_identifier_types(publication: dict[str, Any]) -> tuple[str, ...]:
    identifiers: list[str] = []
    canonical_url = str(publication.get("canonical_url") or "").strip()
    parsed_url = urlsplit(canonical_url)
    if parsed_url.scheme in {"http", "https"} and parsed_url.netloc:
        identifiers.append("canonical_url")
    doi = str(publication.get("doi") or "").strip()
    if _DOI_PATTERN.fullmatch(doi):
        identifiers.append("doi")
    arxiv_id = re.sub(
        r"^arxiv:\s*",
        "",
        str(publication.get("arxiv_id") or "").strip(),
        flags=re.IGNORECASE,
    )
    if _ARXIV_PATTERN.fullmatch(arxiv_id):
        identifiers.append("arxiv_id")
    return tuple(sorted(identifiers))


def _dossier_representation_receipt(
    conn: sqlite3.Connection,
    *,
    dossier: dict[str, Any],
    run_id: str,
) -> dict[str, Any]:
    dossier_id = str(dossier["dossier_id"])
    publication_ids, refs = _paper_ids_for_dossier(conn, dossier)
    direct_publication_ids = sorted(refs)
    source_run_ids = _snapshot_source_run_ids(dossier["snapshot"])
    current_run_bound = run_id in source_run_ids
    representations: list[dict[str, Any]] = []
    missing_record = False
    missing_identifier = False
    if current_run_bound:
        for publication_id in sorted(publication_ids):
            row = conn.execute(
                "SELECT * FROM publications WHERE id=?",
                (publication_id,),
            ).fetchone()
            if row is None:
                missing_record = True
                continue
            publication = dict(row)
            identifier_types = _publication_identifier_types(publication)
            if not identifier_types:
                missing_identifier = True
                continue
            representations.append(
                {
                    "publication_id": publication_id,
                    "evidence_ids": sorted(refs.get(publication_id, [])),
                    "identifier_types": list(identifier_types),
                }
            )
    blockers: list[str] = []
    if not current_run_bound:
        blockers.append("snapshot_not_bound_to_current_run")
    elif not direct_publication_ids:
        blockers.append("direct_publication_reference_missing")
    elif not representations:
        if missing_record or len(publication_ids) < len(direct_publication_ids):
            blockers.append("direct_publication_record_missing")
        if missing_identifier or publication_ids:
            blockers.append("direct_publication_identifier_missing")
    represented_publication_ids = [
        str(item["publication_id"]) for item in representations
    ]
    return {
        "dossier_id": dossier_id,
        "snapshot_id": str(dossier["snapshot_id"]),
        "snapshot_sha256": str(dossier["snapshot_sha256"]),
        "source_run_id": (
            run_id
            if current_run_bound
            else (source_run_ids[-1] if source_run_ids else "")
        ),
        "status": "represented" if representations else "unrepresented",
        "direct_publication_ids": direct_publication_ids,
        "represented_publication_ids": represented_publication_ids,
        "representations": representations,
        "blockers": blockers,
    }


def _authors(raw: dict[str, Any]) -> tuple[str, ...]:
    values = raw.get("authors") or raw.get("author_names") or []
    if isinstance(values, str):
        values = [part.strip() for part in values.split(";")]
    if not isinstance(values, list):
        return ()
    output: list[str] = []
    for value in values:
        if isinstance(value, str):
            name = value.strip()
        elif isinstance(value, dict):
            name = str(
                value.get("name")
                or " ".join(
                    part
                    for part in (
                        str(value.get("given") or "").strip(),
                        str(value.get("family") or "").strip(),
                    )
                    if part
                )
            ).strip()
        else:
            name = ""
        if name and name not in output:
            output.append(name)
    return tuple(output)


def _citekey(publication_id: str, raw: dict[str, Any]) -> str:
    configured = str(
        raw.get("citekey")
        or raw.get("citation_key")
        or raw.get("better_bibtex_citekey")
        or ""
    ).strip()
    if configured:
        candidate = configured
    else:
        candidate = f"getinfo_{publication_id}"
    cleaned = re.sub(r"[^A-Za-z0-9_:+./-]+", "", candidate)
    return cleaned or f"getinfo_{_digest(publication_id, size=12)}"


def _local_pdf_path(
    conn: sqlite3.Connection,
    *,
    publication_id: str,
    raw: dict[str, Any],
) -> str | None:
    for key in (
        "canonical_pdf_path",
        "local_pdf_path",
        "pdf_path",
        "file_path",
    ):
        candidate = raw.get(key)
        if candidate and Path(str(candidate)).expanduser().exists():
            return str(Path(str(candidate)).expanduser().resolve())
    row = conn.execute(
        """
        SELECT original_path
        FROM source_documents
        WHERE original_path IS NOT NULL
          AND raw_json LIKE ?
        ORDER BY updated_at DESC, id
        LIMIT 1
        """,
        (f'%"{publication_id}"%',),
    ).fetchone()
    if row is not None and row[0]:
        candidate = Path(str(row[0])).expanduser()
        if candidate.exists():
            return str(candidate.resolve())
    return None


def _studyos_note_path(
    conn: sqlite3.Connection,
    *,
    dossier_id: str,
) -> str | None:
    row = conn.execute(
        """
        SELECT se.target_path
        FROM studyos_exports se
        JOIN report_outputs ro ON ro.id=se.report_output_id
        WHERE ro.product_id='dossier_research_note'
          AND ro.raw_json LIKE ?
          AND se.status='exported'
        ORDER BY se.updated_at DESC, se.id
        LIMIT 1
        """,
        (f"%{dossier_id}%",),
    ).fetchone()
    return str(row[0]) if row is not None and row[0] else None


def _records(
    conn: sqlite3.Connection,
    dossiers: list[dict[str, Any]],
    *,
    run_id: str,
) -> tuple[list[ZoteroSyncRecord], list[dict[str, Any]]]:
    links: dict[str, dict[str, set[str] | str | None]] = {}
    receipts: list[dict[str, Any]] = []
    for dossier in dossiers:
        dossier_id = str(dossier["dossier_id"])
        receipt = _dossier_representation_receipt(
            conn,
            dossier=dossier,
            run_id=run_id,
        )
        receipts.append(receipt)
        note_path = _studyos_note_path(conn, dossier_id=dossier_id)
        representations = receipt["representations"]
        for representation in representations:
            publication_id = str(representation["publication_id"])
            link = links.setdefault(
                publication_id,
                {
                    "dossier_ids": set(),
                    "evidence_ids": set(),
                    "snapshot_ids": set(),
                    "studyos_note_path": None,
                },
            )
            link["dossier_ids"].add(dossier_id)  # type: ignore[union-attr]
            link["snapshot_ids"].add(  # type: ignore[union-attr]
                str(dossier["snapshot_id"])
            )
            link["evidence_ids"].update(  # type: ignore[union-attr]
                representation["evidence_ids"]
            )
            if note_path:
                link["studyos_note_path"] = note_path

    records: list[ZoteroSyncRecord] = []
    for publication_id in sorted(links):
        row = conn.execute(
            "SELECT * FROM publications WHERE id=?",
            (publication_id,),
        ).fetchone()
        if row is None:
            continue
        publication = dict(row)
        raw = _load_json(publication.get("raw_json"), {})
        if not isinstance(raw, dict):
            raw = {}
        link = links[publication_id]
        records.append(
            ZoteroSyncRecord(
                publication_id=publication_id,
                citekey=_citekey(publication_id, raw),
                title=str(publication.get("title") or "Untitled publication"),
                authors=_authors(raw),
                published_at=(
                    str(publication["published_at"])
                    if publication.get("published_at")
                    else None
                ),
                venue=(
                    str(publication["venue"])
                    if publication.get("venue")
                    else None
                ),
                doi=(
                    str(publication["doi"])
                    if publication.get("doi")
                    else None
                ),
                arxiv_id=(
                    str(publication["arxiv_id"])
                    if publication.get("arxiv_id")
                    else None
                ),
                canonical_url=(
                    str(publication["canonical_url"])
                    if publication.get("canonical_url")
                    else None
                ),
                pdf_url=(
                    str(publication["pdf_url"])
                    if publication.get("pdf_url")
                    else None
                ),
                canonical_pdf_path=_local_pdf_path(
                    conn,
                    publication_id=publication_id,
                    raw=raw,
                ),
                dossier_ids=tuple(sorted(link["dossier_ids"])),  # type: ignore[arg-type]
                evidence_ids=tuple(sorted(link["evidence_ids"])),  # type: ignore[arg-type]
                snapshot_ids=tuple(sorted(link["snapshot_ids"])),  # type: ignore[arg-type]
                studyos_note_path=(
                    str(link["studyos_note_path"])
                    if link["studyos_note_path"]
                    else None
                ),
                reading_state=str(raw.get("reading_state") or "unread"),
            )
        )
    return records, receipts


def _bib_escape(value: str) -> str:
    return (
        value.replace("\\", "\\textbackslash{}")
        .replace("{", "\\{")
        .replace("}", "\\}")
        .replace("&", "\\&")
        .replace("%", "\\%")
    )


def _bibtex_entry(record: ZoteroSyncRecord) -> str:
    fields: list[tuple[str, str]] = [
        ("title", _bib_escape(record.title)),
    ]
    if record.authors:
        fields.append(("author", " and ".join(_bib_escape(item) for item in record.authors)))
    if record.published_at:
        fields.append(("date", _bib_escape(record.published_at)))
    if record.venue:
        fields.append(("howpublished", _bib_escape(record.venue)))
    if record.doi:
        fields.append(("doi", _bib_escape(record.doi)))
    if record.arxiv_id:
        fields.extend(
            [
                ("eprint", _bib_escape(record.arxiv_id)),
                ("eprinttype", "arXiv"),
            ]
        )
    if record.canonical_url:
        fields.append(("url", _bib_escape(record.canonical_url)))
    if record.canonical_pdf_path:
        fields.append(("file", _bib_escape(record.canonical_pdf_path)))
    fields.append(
        (
            "keywords",
            _bib_escape(
                ", ".join(
                    ("GetInformation",)
                    + tuple(f"dossier:{item}" for item in record.dossier_ids)
                )
            ),
        )
    )
    note_parts = [
        "GetInformation dossiers: " + ", ".join(record.dossier_ids),
        "reading state: " + record.reading_state,
    ]
    if record.studyos_note_path:
        note_parts.append("StudyOS note: " + record.studyos_note_path)
    fields.append(("note", _bib_escape("; ".join(note_parts))))
    body = ",\n".join(f"  {key} = {{{value}}}" for key, value in fields)
    return f"@misc{{{record.citekey},\n{body}\n}}"


def _render_bibtex(records: Iterable[ZoteroSyncRecord]) -> str:
    return "\n\n".join(_bibtex_entry(record) for record in records) + "\n"


def _render_ris(records: Iterable[ZoteroSyncRecord]) -> str:
    entries: list[str] = []
    for record in records:
        lines = ["TY  - JOUR", f"ID  - {record.citekey}", f"TI  - {record.title}"]
        lines.extend(f"AU  - {author}" for author in record.authors)
        if record.published_at:
            lines.append(f"PY  - {record.published_at[:4]}")
        if record.venue:
            lines.append(f"T2  - {record.venue}")
        if record.doi:
            lines.append(f"DO  - {record.doi}")
        if record.arxiv_id:
            lines.append(f"AN  - arXiv:{record.arxiv_id}")
        if record.canonical_url:
            lines.append(f"UR  - {record.canonical_url}")
        if record.canonical_pdf_path:
            lines.append(f"L1  - {record.canonical_pdf_path}")
        for dossier_id in record.dossier_ids:
            lines.append(f"N1  - GetInformation dossier: {dossier_id}")
        if record.studyos_note_path:
            lines.append(f"N1  - StudyOS note: {record.studyos_note_path}")
        lines.append("ER  -")
        entries.append("\n".join(lines))
    return "\n\n".join(entries) + "\n"


def _register_artifact(
    conn: sqlite3.Connection,
    *,
    artifact_id: str,
    run_id: str,
    artifact_type: str,
    path: Path,
    media_type: str,
    raw: dict[str, Any],
    created_at: str,
) -> None:
    payload = path.read_bytes()
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
           media_type, size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          run_id=excluded.run_id,
          artifact_type=excluded.artifact_type,
          uri=excluded.uri,
          content_sha256=excluded.content_sha256,
          media_type=excluded.media_type,
          size_bytes=excluded.size_bytes,
          raw_json=excluded.raw_json
        """,
        (
            artifact_id,
            run_id,
            artifact_type,
            str(path),
            hashlib.sha256(payload).hexdigest(),
            media_type,
            len(payload),
            created_at,
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
        ),
    )


def export_dossier_papers_to_zotero(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    dossier_ids: tuple[str, ...] | None = None,
    import_root: str | Path | None = None,
    limit: int = 8,
    dry_run: bool = False,
) -> dict[str, Any]:
    dossiers = _latest_dossiers(
        conn,
        dossier_ids=dossier_ids,
        limit=limit,
    )
    records, dossier_receipts = _records(conn, dossiers, run_id=run_id)
    selected_dossier_ids = tuple(
        str(item["dossier_id"])
        for item in dossiers
        if item.get("dossier_id")
    )
    requested_dossier_ids = tuple(
        dict.fromkeys(str(item) for item in (dossier_ids or selected_dossier_ids))
    )
    receipt_by_dossier = {
        str(receipt["dossier_id"]): receipt for receipt in dossier_receipts
    }
    for dossier_id in requested_dossier_ids:
        if dossier_id in receipt_by_dossier:
            continue
        receipt_by_dossier[dossier_id] = {
            "dossier_id": dossier_id,
            "snapshot_id": "",
            "snapshot_sha256": "",
            "source_run_id": "",
            "status": "unrepresented",
            "direct_publication_ids": [],
            "represented_publication_ids": [],
            "representations": [],
            "blockers": ["current_snapshot_missing_or_invalid"],
        }
    dossier_receipts = [
        receipt_by_dossier[dossier_id] for dossier_id in requested_dossier_ids
    ]
    represented_dossier_ids = {
        str(receipt["dossier_id"])
        for receipt in dossier_receipts
        if receipt["status"] == "represented"
    }
    unrepresented_dossier_ids = sorted(
        set(requested_dossier_ids) - represented_dossier_ids
    )
    root, queue_kind = resolve_zotero_import_root(
        artifact_dir=artifact_dir,
        explicit_root=import_root,
    )
    identity_payload = []
    for item in dossiers:
        source_run_ids = _snapshot_source_run_ids(item["snapshot"])
        identity_payload.append(
            {
                "dossier_id": item["dossier_id"],
                "snapshot_id": item["snapshot_id"],
                "snapshot_sha256": item["snapshot_sha256"],
                "source_run_ids": list(source_run_ids),
                "current_run_bound": run_id in source_run_ids,
            }
        )
    batch_hash = hashlib.sha256(
        _canonical_json(identity_payload).encode("utf-8")
    ).hexdigest()
    batch_id = f"getinformation_dossiers_{batch_hash[:12]}"
    batch_root = root / batch_id
    bibtex_path = batch_root / "dossier-papers.bib"
    ris_path = batch_root / "dossier-papers.ris"
    manifest_path = batch_root / "manifest.json"
    generated_at = max(
        (str(item.get("snapshot_created_at") or "") for item in dossiers),
        default=utc_now(),
    )
    manifest = {
        "schema_version": 2,
        "batch_id": batch_id,
        "batch_hash": batch_hash,
        "run_id": run_id,
        "generated_at": generated_at,
        "queue_kind": queue_kind,
        "import_policy": {
            "mode": "handoff_only",
            "mutates_zotero_database": False,
            "requires_human_or_zotero_import": True,
        },
        "dossier_snapshots": identity_payload,
        "dossier_representation_receipts": dossier_receipts,
        "records": [record.manifest_dict() for record in records],
    }
    if not dry_run and records:
        batch_root.mkdir(parents=True, exist_ok=True)
        _write_if_changed(bibtex_path, _render_bibtex(records))
        _write_if_changed(ris_path, _render_ris(records))
        _write_if_changed(
            manifest_path,
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
        )
        for kind, path, media_type in (
            ("bibtex", bibtex_path, "application/x-bibtex"),
            ("ris", ris_path, "application/x-research-info-systems"),
            ("manifest", manifest_path, "application/json"),
        ):
            _register_artifact(
                conn,
                artifact_id=f"zotero_{kind}_{_digest(batch_id)}",
                run_id=run_id,
                artifact_type=f"zotero_import_{kind}",
                path=path,
                media_type=media_type,
                raw={
                    "batch_id": batch_id,
                    "dossier_ids": sorted(
                        {
                            dossier_id
                            for record in records
                            for dossier_id in record.dossier_ids
                        }
                    ),
                    "publication_ids": [
                        record.publication_id for record in records
                    ],
                },
                created_at=generated_at,
            )
        conn.commit()
    if requested_dossier_ids and not unrepresented_dossier_ids:
        status = "pass"
    elif requested_dossier_ids:
        status = "partial_quality_failure"
    else:
        status = "skipped_no_dossier_publications"
    output_files = (
        [
            file_integrity_receipt(path)
            for path in (bibtex_path, ris_path, manifest_path)
        ]
        if not dry_run and records
        else []
    )
    result = {
        "status": status,
        "run_id": run_id,
        "batch_id": batch_id,
        "queue_kind": queue_kind,
        "publication_count": len(records),
        "dossier_count": len(dossiers),
        "requested_dossier_count": len(requested_dossier_ids),
        "representation_receipt_count": len(dossier_receipts),
        "current_run_bound_dossier_count": sum(
            1
            for receipt in dossier_receipts
            if receipt["source_run_id"] == run_id
        ),
        "direct_identifier_representation_count": sum(
            len(receipt["representations"])
            for receipt in dossier_receipts
        ),
        "represented_dossier_count": len(represented_dossier_ids),
        "unrepresented_dossier_ids": unrepresented_dossier_ids,
        "dossier_representation_receipts": dossier_receipts,
        "bibtex_path": str(bibtex_path),
        "ris_path": str(ris_path),
        "manifest_path": str(manifest_path),
        "dry_run": dry_run,
        "output_files": output_files,
        "output_file_count": len(output_files),
    }
    write_json(artifact_dir / "zotero-export-summary.json", result)
    append_jsonl(
        artifact_dir / "zotero-export.jsonl",
        {"event": "zotero_export.completed", **result, "at": utc_now()},
    )
    return result
