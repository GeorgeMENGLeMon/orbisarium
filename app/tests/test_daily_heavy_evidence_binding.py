from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.intelligence.daily_heavy import _resolve_context_evidence_ids
from getinfo.storage.sqlite_capsule import init_sqlite


def _conn(tmp_path: Path) -> sqlite3.Connection:
    path = tmp_path / "daily-heavy-evidence.sqlite"
    init_sqlite(path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def test_daily_heavy_prefers_frozen_dossier_evidence_ids_for_analysis(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO research_topics
              (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_bound', 'Evidence binding', 'active', 'p0', '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type,
               privacy_scope, license_status, extraction_method, original_artifact_id,
               original_path, raw_json, created_at, updated_at)
            VALUES ('document_bound', 'event_bound', NULL, 'https://example.test/bound',
                    'Bound evidence', 'research_page', 'public', 'private_review_required',
                    'fixture', NULL, NULL, '{}', 'now', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES ('chunk_bound', 'document_bound', 0, '[]',
                    'A complete evidence-bound source chunk.', 39, 'hash_bound', '{}', 'now')
            """
        )
        conn.execute(
            """
            INSERT INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority, privacy_scope,
               primary_topic_id, version, created_at, updated_at, raw_json)
            VALUES ('dossier_bound', 'dossier-bound', 'Evidence binding', 'Test binding',
                    'active', 'live_topic_sync', 'p0', 'private', 'topic_bound', 1,
                    'now', 'now', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, position, added_at, raw_json)
            VALUES ('dossier_evidence_row', 'dossier_bound',
                    'topic:topic_evidence_bound:chunk:chunk_bound', 'source_document',
                    'topic_evidence', 'topic_evidence_bound', 'document_bound',
                    'chunk_bound', 'topic_source_chunk', 'fact', 0.95, 'public', 0,
                    'now', '{}')
            """
        )
        conn.commit()

        evidence_ids = _resolve_context_evidence_ids(
            conn,
            topic_id="topic_bound",
            source_documents=[
                {"document_id": "document_bound", "chunk_id": "chunk_bound"}
            ],
            signals=[{"normalized_event_id": "event_bound"}],
        )

    assert evidence_ids == ["topic:topic_evidence_bound:chunk:chunk_bound"]


def test_daily_heavy_falls_back_to_normalized_event_ids_without_a_dossier(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        evidence_ids = _resolve_context_evidence_ids(
            conn,
            topic_id="topic_without_dossier",
            source_documents=[],
            signals=[
                {"normalized_event_id": "event_a"},
                {"normalized_event_id": "event_a"},
                {"normalized_event_id": "event_b"},
            ],
        )

    assert evidence_ids == ["event_a", "event_b"]
