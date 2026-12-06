from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.runtime.state import (
    export_capsule_to_runtime_state,
    import_runtime_state_to_capsule,
)
from getinfo.storage.sqlite_capsule import init_sqlite


def _seed_document(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    topic_id: str,
    suffix: str,
    text: str,
) -> dict[str, str]:
    raw_id = f"raw_{suffix}"
    event_id = f"norm_{suffix}"
    document_id = f"doc_{suffix}"
    chunk_id = f"chunk_{suffix}"
    conn.execute(
        """
        INSERT INTO raw_events
          (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES (?, ?, ?, ?, '2026-07-22T00:00:00Z', '{}', ?)
        """,
        (raw_id, source_id, f"https://example.test/{suffix}", suffix, json.dumps({"body": text})),
    )
    conn.execute(
        """
        INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            event_id,
            raw_id,
            f"https://example.test/{suffix}",
            f"fingerprint_{suffix}",
            json.dumps({"source_id": source_id, "title": suffix}),
        ),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, 'research_page', 'public', 'public_web', 'fixture', ?,
                '2026-07-22T00:00:00Z', '2026-07-22T00:00:00Z')
        """,
        (
            document_id,
            event_id,
            raw_id,
            f"https://example.test/{suffix}",
            suffix,
            json.dumps({"text": text}),
        ),
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', '2026-07-22T00:00:00Z')
        """,
        (chunk_id, document_id, text, len(text), f"hash_{suffix}"),
    )
    conn.execute(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
           layer, privacy_level, observed_at, raw_json)
        VALUES (?, ?, 'normalized_event', ?, ?, ?, 0.9, 'fact', 'public',
                '2026-07-22T00:00:00Z', '{}')
        """,
        (
            f"topic_evidence_{suffix}",
            topic_id,
            event_id,
            source_id,
            f"https://example.test/{suffix}",
        ),
    )
    return {
        "raw_id": raw_id,
        "event_id": event_id,
        "document_id": document_id,
        "chunk_id": chunk_id,
    }


def test_projected_runtime_import_keeps_dossier_context_and_excludes_unrelated_bulk(
    tmp_path: Path,
) -> None:
    runtime = tmp_path / "runtime.sqlite"
    capsule = tmp_path / "run.sqlite"
    init_sqlite(runtime)
    large_unrelated_text = "unrelated-history-" * 250_000
    with sqlite3.connect(runtime) as conn:
        conn.executemany(
            """
            INSERT INTO sources (id, name, type, status, raw_json)
            VALUES (?, ?, 'research_page', 'active', '{}')
            """,
            [
                ("src_focus", "Focus source"),
                ("src_unrelated", "Unrelated source"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO research_topics
              (id, title, status, raw_json, created_at, updated_at)
            VALUES (?, ?, 'active', '{}', '2026-07-22T00:00:00Z', '2026-07-22T00:00:00Z')
            """,
            [
                ("topic_focus", "Focus topic"),
                ("topic_unrelated", "Unrelated topic"),
            ],
        )
        focus = _seed_document(
            conn,
            source_id="src_focus",
            topic_id="topic_focus",
            suffix="focus",
            text="small but complete focus evidence",
        )
        unrelated = _seed_document(
            conn,
            source_id="src_unrelated",
            topic_id="topic_unrelated",
            suffix="unrelated",
            text=large_unrelated_text,
        )
        conn.execute(
            """
            INSERT INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority, privacy_scope,
               primary_topic_id, created_at, updated_at, raw_json)
            VALUES ('dossier_focus', 'focus', 'Focus dossier', 'Test thesis', 'active',
                    'developing', 'p0', 'public', 'topic_focus',
                    '2026-07-22T00:00:00Z', '2026-07-22T00:00:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO dossier_evidence
              (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
               source_document_id, document_chunk_id, relation_type, claim_type,
               confidence, privacy_scope, added_at, raw_json)
            VALUES ('dossier_evidence_focus', 'dossier_focus', 'evidence_focus',
                    'document_chunk', 'normalized_event', ?, ?, ?, 'supports', 'fact',
                    0.9, 'public', '2026-07-22T00:00:00Z', '{}')
            """,
            (focus["event_id"], focus["document_id"], focus["chunk_id"]),
        )
        conn.execute(
            """
            INSERT INTO expert_corpus_documents
              (id, lens_id, source_person_id, source_id, source_url, document_type,
               trust_tier, title, abstract_or_summary, citation_metadata_json,
               raw_json, created_at, updated_at)
            VALUES ('expert_focus', 'lens_focus', 'person_focus', 'src_focus',
                    'https://example.test/expert', 'paper', 'primary', 'Expert focus',
                    'A verified method artifact', '{}', '{}',
                    '2026-07-22T00:00:00Z', '2026-07-22T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO expert_corpus_documents
              (id, lens_id, source_person_id, source_id, source_url, document_type,
               trust_tier, title, abstract_or_summary, citation_metadata_json,
               raw_json, created_at, updated_at)
            VALUES ('expert_unrelated', 'lens_unrelated', 'person_unrelated',
                    'src_unrelated', 'https://example.test/unrelated-expert', 'paper',
                    'primary', 'Unrelated expert', 'Unrelated method artifact', '{}', '{}',
                    '2026-07-22T00:00:00Z', '2026-07-22T00:00:00Z')
            """
        )
        conn.commit()

    result = import_runtime_state_to_capsule(
        runtime_state_db=runtime,
        capsule_db=capsule,
        projection={
            "mode": "projected",
            "topic_ids": ["topic_focus"],
            "source_ids": ["src_focus"],
            "lens_ids": ["lens_focus"],
        },
    )

    with sqlite3.connect(capsule) as conn:
        assert conn.execute("SELECT id FROM research_topics").fetchall() == [("topic_focus",)]
        assert conn.execute("SELECT id FROM raw_events").fetchall() == [(focus["raw_id"],)]
        assert conn.execute("SELECT id FROM source_documents").fetchall() == [(focus["document_id"],)]
        assert conn.execute("SELECT id FROM document_chunks").fetchall() == [(focus["chunk_id"],)]
        assert conn.execute("SELECT id FROM research_dossiers").fetchall() == [("dossier_focus",)]
        assert conn.execute("SELECT id FROM dossier_evidence").fetchall() == [
            ("dossier_evidence_focus",)
        ]
        assert conn.execute("SELECT id FROM expert_corpus_documents").fetchall() == [
            ("expert_focus",)
        ]
        assert conn.execute(
            "SELECT COUNT(*) FROM document_chunks WHERE id=?",
            (unrelated["chunk_id"],),
        ).fetchone()[0] == 0

    assert result["mode"] == "projected"
    assert result["projection"]["topic_ids"] == ["topic_focus"]
    assert result["projection"]["source_ids"] == ["src_focus"]
    assert runtime.stat().st_size > capsule.stat().st_size * 3


def test_projected_capsule_exports_new_rows_without_deleting_unrelated_runtime_state(
    tmp_path: Path,
) -> None:
    runtime = tmp_path / "runtime.sqlite"
    capsule = tmp_path / "run.sqlite"
    init_sqlite(runtime)
    with sqlite3.connect(runtime) as conn:
        conn.executemany(
            """
            INSERT INTO research_topics
              (id, title, status, raw_json, created_at, updated_at)
            VALUES (?, ?, 'active', '{}', '2026-07-22T00:00:00Z', '2026-07-22T00:00:00Z')
            """,
            [
                ("topic_focus", "Focus topic"),
                ("topic_unrelated", "Unrelated topic"),
            ],
        )
        conn.commit()

    import_runtime_state_to_capsule(
        runtime_state_db=runtime,
        capsule_db=capsule,
        projection={"mode": "projected", "topic_ids": ["topic_focus"]},
    )
    with sqlite3.connect(capsule) as conn:
        conn.execute(
            """
            INSERT INTO research_hypotheses
              (id, topic_id, title, evidence_ids_json, hypothesis_json, created_at, updated_at)
            VALUES ('hypothesis_new', 'topic_focus', 'New measured hypothesis', '[]', '{}',
                    '2026-07-22T01:00:00Z', '2026-07-22T01:00:00Z')
            """
        )
        conn.commit()

    export_capsule_to_runtime_state(capsule_db=capsule, runtime_state_db=runtime)

    with sqlite3.connect(runtime) as conn:
        assert conn.execute(
            "SELECT title FROM research_hypotheses WHERE id='hypothesis_new'"
        ).fetchone() == ("New measured hypothesis",)
        assert conn.execute(
            "SELECT title FROM research_topics WHERE id='topic_unrelated'"
        ).fetchone() == ("Unrelated topic",)


def test_capsule_export_does_not_replace_newer_durable_runtime_row(
    tmp_path: Path,
) -> None:
    runtime = tmp_path / "runtime.sqlite"
    capsule = tmp_path / "run.sqlite"
    init_sqlite(runtime)
    init_sqlite(capsule)
    task_sql = """
        INSERT INTO exploration_tasks
          (id, topic_id, task_type, status, priority, privacy_scope, query,
           rationale, task_json, created_at, updated_at)
        VALUES
          ('task_freshness_guard', 'topic_runtime', 'paper_lineage_search', ?,
           'p0', 'public', 'freshness guard', 'prevent stale rollback', '{}',
           '2026-08-24T00:00:00Z', ?)
    """
    with sqlite3.connect(runtime) as conn:
        conn.execute(task_sql, ("completed", "2026-08-24T02:00:00Z"))
        conn.commit()
    with sqlite3.connect(capsule) as conn:
        conn.execute(task_sql, ("queued", "2026-08-24T01:00:00Z"))
        conn.commit()

    result = export_capsule_to_runtime_state(
        capsule_db=capsule,
        runtime_state_db=runtime,
    )

    with sqlite3.connect(runtime) as conn:
        row = conn.execute(
            "SELECT status, updated_at FROM exploration_tasks "
            "WHERE id='task_freshness_guard'"
        ).fetchone()

    assert row == ("completed", "2026-08-24T02:00:00Z")
    assert result["stale_rows_skipped"] == {"exploration_tasks": 1}


def test_topic_derived_shared_source_does_not_fan_out_unrelated_history(
    tmp_path: Path,
) -> None:
    runtime = tmp_path / "runtime.sqlite"
    capsule = tmp_path / "run.sqlite"
    init_sqlite(runtime)
    with sqlite3.connect(runtime) as conn:
        conn.execute(
            """
            INSERT INTO sources (id, name, type, status, raw_json)
            VALUES ('src_shared_agent', 'Shared research agent', 'deep_research_agent',
                    'active', '{}')
            """
        )
        conn.executemany(
            """
            INSERT INTO research_topics
              (id, title, status, raw_json, created_at, updated_at)
            VALUES (?, ?, 'active', '{}', '2026-07-22T00:00:00Z',
                    '2026-07-22T00:00:00Z')
            """,
            [
                ("topic_focus", "Focus topic"),
                ("topic_other", "Other topic"),
            ],
        )
        focus = _seed_document(
            conn,
            source_id="src_shared_agent",
            topic_id="topic_focus",
            suffix="shared_focus",
            text="one topic-specific synthesis document",
        )
        unrelated = _seed_document(
            conn,
            source_id="src_shared_agent",
            topic_id="topic_other",
            suffix="shared_unrelated",
            text="unrelated shared-source history " * 100_000,
        )
        conn.commit()

    result = import_runtime_state_to_capsule(
        runtime_state_db=runtime,
        capsule_db=capsule,
        projection={"mode": "projected", "topic_ids": ["topic_focus"]},
    )

    with sqlite3.connect(capsule) as conn:
        assert conn.execute("SELECT id FROM raw_events").fetchall() == [
            (focus["raw_id"],)
        ]
        assert conn.execute("SELECT id FROM normalized_events").fetchall() == [
            (focus["event_id"],)
        ]
        assert conn.execute("SELECT id FROM source_documents").fetchall() == [
            (focus["document_id"],)
        ]
        assert conn.execute(
            "SELECT COUNT(*) FROM source_documents WHERE id=?",
            (unrelated["document_id"],),
        ).fetchone()[0] == 0

    assert result["projection"]["expanded_source_ids"] == ["src_shared_agent"]
    assert result["projection"]["derived_counts"]["documents"] == 1
    assert runtime.stat().st_size > capsule.stat().st_size * 3
