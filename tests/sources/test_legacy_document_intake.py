from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from getinfo.source_documents.legacy_intake import intake_legacy_documents
from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.storage.sqlite_capsule import init_sqlite
from scripts.intake_legacy_source_documents import main as intake_main


NOW = "2026-07-10T00:00:00+00:00"


def test_legacy_document_intake_preserves_payload_and_backlogs_missing_files(
    tmp_path: Path,
) -> None:
    source = sqlite3.connect(init_sqlite(tmp_path / "legacy.sqlite"))
    payload = b"# Original\n\nA complete research article."
    original_path = tmp_path / "original.md"
    original_path.write_bytes(payload)
    source.executemany(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
           media_type, size_bytes, created_at, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "artifact_present",
                "run_1",
                "raw_1",
                "source_markdown",
                str(original_path),
                hashlib.sha256(payload).hexdigest(),
                "text/markdown",
                len(payload),
                NOW,
                "{}",
            ),
            (
                "artifact_conflict",
                "run_1",
                "raw_4",
                "source_markdown",
                str(original_path),
                "0" * 64,
                "text/markdown",
                len(payload),
                NOW,
                "{}",
            ),
        ],
    )
    source.executemany(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "legacy_present",
                "event_1",
                "raw_1",
                "https://example.org/article",
                "Original Article",
                "personal_blog",
                "private_personalized",
                "private_research_copy",
                "authorized_browser_capture",
                "artifact_present",
                str(original_path),
                json.dumps({"author": "Researcher", "publisher": "Lab"}),
                NOW,
                NOW,
            ),
            (
                "legacy_missing",
                "event_2",
                "raw_2",
                "https://example.org/missing",
                "Missing Article",
                "personal_blog",
                "private_personalized",
                "private_research_copy",
                "authorized_browser_capture",
                "artifact_missing",
                str(tmp_path / "missing.md"),
                "{}",
                NOW,
                NOW,
            ),
            (
                "legacy_duplicate",
                "event_3",
                "raw_3",
                "https://example.org/article?utm_source=legacy&ref=duplicate",
                "Original Article Duplicate Reference",
                "personal_blog",
                "private_personalized",
                "private_research_copy",
                "authorized_browser_capture",
                "artifact_present",
                str(original_path),
                "{}",
                NOW,
                NOW,
            ),
            (
                "legacy_conflict",
                "event_4",
                "raw_4",
                "https://example.org/conflict",
                "Conflicting Artifact Receipt",
                "personal_blog",
                "private_personalized",
                "private_research_copy",
                "authorized_browser_capture",
                "artifact_conflict",
                str(original_path),
                "{}",
                NOW,
                NOW,
            ),
        ],
    )
    source.commit()
    target = sqlite3.connect(init_sqlite(tmp_path / "target.sqlite"))
    repository = SourceDocumentRepository(
        target,
        object_root=tmp_path / "objects",
        dialect="sqlite",
    )

    dry_run = intake_legacy_documents(source, repository, dry_run=True)
    applied = intake_legacy_documents(source, repository, dry_run=False)
    repeated = intake_legacy_documents(source, repository, dry_run=False)

    assert dry_run.planned_imports == 1
    assert dry_run.located_payloads == 3
    assert dry_run.resolved_payloads == 2
    assert dry_run.duplicate_source_payloads == 1
    assert dry_run.missing_payloads == 1
    assert dry_run.hash_conflicts == 1
    assert repository.count_documents() == 1
    assert applied.imported_versions == 1
    assert applied.duplicate_source_payloads == 1
    assert applied.missing_payloads == 1
    assert repeated.imported_versions == 0
    assert repeated.deduplicated_versions == 1
    assert repeated.duplicate_source_payloads == 1
    version = repository.find_version(
        "https://example.org/article", hashlib.sha256(payload).hexdigest()
    )
    assert version is not None
    assert version.privacy_scope == "private_personalized"
    assert repository.read_original_bytes(version.id) == payload
    assert any(
        record.legacy_document_id == "legacy_missing"
        and record.outcome == "missing_payload"
        for record in applied.records
    )
    duplicate_records = [
        record
        for record in applied.records
        if record.outcome == "duplicate_source_payload"
    ]
    assert len(duplicate_records) == 1
    assert duplicate_records[0].legacy_document_id in {
        "legacy_present",
        "legacy_duplicate",
    }
    source.close()
    target.close()


def test_cli_returns_nonzero_when_original_payloads_are_missing(tmp_path: Path) -> None:
    source_path = init_sqlite(tmp_path / "legacy.sqlite")
    with sqlite3.connect(source_path) as source:
        source.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type,
               privacy_scope, license_status, extraction_method, original_artifact_id,
               original_path, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy_missing_only",
                "event_missing",
                "raw_missing",
                "https://example.org/missing-only",
                "Missing Only",
                "personal_blog",
                "private_personalized",
                "private_research_copy",
                "authorized_browser_capture",
                None,
                str(tmp_path / "missing.md"),
                "{}",
                NOW,
                NOW,
            ),
        )

    exit_code = intake_main(
        [
            "--source",
            str(source_path),
            "--target",
            str(tmp_path / "target.sqlite"),
            "--object-root",
            str(tmp_path / "objects"),
            "--apply",
            "--report",
            str(tmp_path / "report.json"),
        ]
    )

    assert exit_code != 0
