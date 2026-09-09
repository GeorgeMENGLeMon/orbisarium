from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from getinfo.dossiers.topic_sync import _analysis_evidence_ids, sync_topic_to_dossier
from getinfo.dossiers.golden_runtime import finalize_golden_dossier_run
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.storage.sqlite_capsule import init_sqlite


ROOT = Path(__file__).resolve().parents[2]


def test_analysis_evidence_does_not_fall_back_to_unrelated_dossier_evidence() -> None:
    dossier_evidence = [
        SimpleNamespace(
            evidence_id="evidence_unrelated",
            source_document_id="document_unrelated",
            document_chunk_id="chunk_unrelated",
        )
    ]

    assert _analysis_evidence_ids({}, dossier_evidence) == ()


def test_topic_sync_does_not_attach_artifact_evidence_to_unbound_question(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    artifact = json.loads(
        conn.execute(
            "SELECT artifact_json FROM analysis_artifacts WHERE id='analysis_artifact'"
        ).fetchone()[0]
    )
    artifact.update(
        {
            "source_evidence_ids": ["publication:paper_autoresearch:chunk:chunk_paper"],
            "question_tree": [
                {
                    "id": "unbound",
                    "question": "This question has no claim-level evidence reference.",
                }
            ],
        }
    )
    conn.execute(
        "UPDATE analysis_artifacts SET artifact_json=? WHERE id='analysis_artifact'",
        (json.dumps(artifact),),
    )
    conn.commit()

    result = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )

    assert result["projected_question_count"] == 0
    assert conn.execute("SELECT COUNT(*) FROM dossier_questions").fetchone()[0] == 0


def _database(tmp_path: Path) -> sqlite3.Connection:
    path = init_sqlite(tmp_path / "topic-sync.sqlite")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    now = "2026-07-16T00:00:00Z"
    paper_url = "https://arxiv.org/abs/2607.00001"
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_autoresearch', 'Autoresearch', 'active', 'p0', ?, ?, ?)
        """,
        (json.dumps({"thesis": "Measured autonomous research loops can improve systems."}), now, now),
    )
    conn.execute(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
           layer, privacy_level, observed_at, raw_json)
        VALUES ('topic_evidence_paper', 'topic_autoresearch', 'paper',
                'paper_autoresearch', 'src_arxiv', ?, 91, 'fact', 'public', ?, '{}')
        """,
        (paper_url, now),
    )
    conn.execute(
        """
        INSERT INTO publications
          (id, entity_id, title, canonical_url, pdf_url, venue, published_at,
           doi, arxiv_id, raw_json)
        VALUES ('paper_autoresearch', NULL, 'Measured Autoresearch Loops', ?,
                'https://arxiv.org/pdf/2607.00001', 'arXiv', '2026-07-01',
                NULL, '2607.00001', ?)
        """,
        (paper_url, json.dumps({"topic_ids": ["topic_autoresearch"]})),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_paper', NULL, NULL, ?, 'Measured Autoresearch Loops', 'paper',
                'public', 'private_review_required', 'arxiv_html_fulltext', NULL,
                NULL, ?, ?, ?)
        """,
        (paper_url, json.dumps({"publication_id": "paper_autoresearch"}), now, now),
    )
    paper_text = "Abstract method benchmark ablation result limitation. " * 24
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_paper', 'doc_paper', 0, '[]', ?, ?, 'hash-paper', '{}', ?)
        """,
        (paper_text, len(paper_text), now),
    )
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json,
           started_at, finished_at, raw_json)
        VALUES ('analysis_run', 'golden_topic_run', 'daily-heavy', 'completed',
                '["topic_autoresearch"]', ?, ?, '{}')
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
           source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES ('analysis_artifact', 'analysis_run', 'golden_topic_run',
                'topic_autoresearch', 'accepted', ?, ?, '[]', NULL, ?, ?)
        """,
        (
            json.dumps(
                {
                    "paper_lineage": {
                        "nodes": [
                            {
                                "publication_id": "paper_autoresearch",
                                "title": "Measured Autoresearch Loops",
                                "url": paper_url,
                                "node_type": "focal_paper",
                                "evidence_ids": [],
                            }
                        ],
                        "edges": [],
                    }
                }
            ),
            json.dumps({"status": "pass", "blockers": []}),
            now,
            now,
        ),
    )
    conn.commit()
    return conn


def test_topic_sync_materializes_paper_evidence_updates_lineage_and_snapshots(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)

    result = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )

    dossier_id = result["dossier_id"]
    evidence = conn.execute(
        """
        SELECT evidence_id, ref_type, ref_id, source_document_id, document_chunk_id
        FROM dossier_evidence
        WHERE dossier_id=? AND ref_type='publication'
        """,
        (dossier_id,),
    ).fetchone()
    source_artifact = json.loads(
        conn.execute(
            "SELECT artifact_json FROM analysis_artifacts WHERE id='analysis_artifact'"
        ).fetchone()[0]
    )
    derivation = conn.execute(
        """
        SELECT source_artifact_id, dossier_id, derivation_type,
               base_artifact_sha256, derived_artifact_sha256, artifact_json,
               receipt_json
        FROM analysis_artifact_derivations
        WHERE source_artifact_id='analysis_artifact'
        """
    ).fetchone()
    derived_artifact = json.loads(derivation["artifact_json"])
    snapshots = conn.execute(
        "SELECT COUNT(*) FROM dossier_snapshots WHERE dossier_id=?",
        (dossier_id,),
    ).fetchone()[0]

    assert result["publication_evidence_count"] == 1
    assert result["lineage_nodes_updated"] == 1
    assert evidence["ref_id"] == "paper_autoresearch"
    assert evidence["source_document_id"] == "doc_paper"
    assert evidence["document_chunk_id"] == "chunk_paper"
    assert source_artifact["paper_lineage"]["nodes"][0]["evidence_ids"] == []
    assert derivation["dossier_id"] == dossier_id
    assert derivation["derivation_type"] == "dossier_evidence_reconciliation"
    assert len(derivation["base_artifact_sha256"]) == 64
    assert len(derivation["derived_artifact_sha256"]) == 64
    assert json.loads(derivation["receipt_json"])["snapshot_sha256"] == result[
        "snapshot_sha256"
    ]
    assert derived_artifact["paper_lineage"]["nodes"][0]["evidence_ids"] == [
        evidence["evidence_id"]
    ]
    assert snapshots == 1


def test_topic_sync_freezes_agent_systems_branch_coverage_with_exact_evidence(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    now = "2026-07-16T00:00:00Z"
    conn.execute(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
           layer, privacy_level, observed_at, raw_json)
        VALUES ('topic_evidence_branch', 'topic_autoresearch',
                'agent_systems_branch_document', 'paper_autoresearch', NULL,
                'https://arxiv.org/abs/2607.00001', 95, 'fact', 'public', ?, ?)
        """,
        (
            now,
            json.dumps(
                {
                    "projection": "agent_systems_branch_pack",
                    "document_id": "doc_paper",
                    "branch_ids": ["reasoning_and_planning"],
                    "selected_chunk_ids": ["chunk_paper"],
                }
            ),
        ),
    )
    conn.commit()

    result = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )
    snapshot = json.loads(
        conn.execute(
            "SELECT snapshot_json FROM dossier_snapshots WHERE id=?",
            (result["snapshot_id"],),
        ).fetchone()[0]
    )

    assert result["branch_coverage_count"] == 1
    assert snapshot["branch_coverage"] == [
        {
            "branch_id": "reasoning_and_planning",
            "status": "covered",
            "document_ids": ["doc_paper"],
            "chunk_ids": ["chunk_paper"],
            "evidence_ids": [
                "publication:paper_autoresearch:chunk:chunk_paper"
            ],
        }
    ]


def test_topic_sync_is_idempotent_for_the_same_topic_and_run(tmp_path: Path) -> None:
    conn = _database(tmp_path)

    first = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )
    second = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )

    assert second["dossier_id"] == first["dossier_id"]
    assert conn.execute("SELECT COUNT(*) FROM research_dossiers").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM dossier_evidence").fetchone()[0] == 1
    assert (
        conn.execute("SELECT COUNT(*) FROM analysis_artifact_derivations").fetchone()[0]
        == 1
    )


def test_topic_sync_projects_quality_passed_analysis_into_dossier_research_objects(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    evidence_ids = ["publication:paper_autoresearch:chunk:chunk_paper"]
    artifact = json.loads(
        conn.execute(
            "SELECT artifact_json FROM analysis_artifacts WHERE id='analysis_artifact'"
        ).fetchone()[0]
    )
    artifact.update(
        {
            "question_tree": [
                {
                    "id": "root",
                    "question": "What mechanism drives measured autoresearch loops?",
                    "answer_seed": "The evidence points to frozen baselines and verifier feedback.",
                    "evidence_ids": evidence_ids,
                },
                {
                    "id": "evidence",
                    "parent_id": "root",
                    "question": "Which source chunks establish that mechanism?",
                    "answer_seed": "The focal paper chunk contains method and benchmark evidence.",
                    "evidence_ids": evidence_ids,
                },
                {
                    "id": "experiment",
                    "parent_id": "evidence",
                    "question": "Which experiment can falsify the transfer claim?",
                    "answer_seed": "Compare a fixed baseline against the governed loop.",
                    "evidence_ids": evidence_ids,
                },
            ],
            "invention_hypotheses": [
                {
                    "title": f"Governed loop hypothesis {index}",
                    "claim": f"Governed loop variant {index} improves validated evidence yield.",
                    "falsification": "Reject if the frozen baseline is not exceeded on the held-out corpus.",
                    "confidence": 0.65,
                    "evidence_ids": evidence_ids,
                }
                for index in range(3)
            ],
            "forecasts": [
                {
                    "text": "Evidence-bound autoresearch loops will appear in research harnesses.",
                    "horizon": "6-12 months",
                    "triggers": ["two independent open implementations"],
                    "disconfirming_conditions": ["no reproducible gain over frozen baselines"],
                    "evidence_ids": evidence_ids,
                }
            ],
        }
    )
    conn.execute(
        "UPDATE analysis_artifacts SET artifact_json=? WHERE id='analysis_artifact'",
        (json.dumps(artifact),),
    )
    conn.commit()

    first = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )
    second = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )

    question_rows = conn.execute(
        "SELECT depth, evidence_ids_json FROM dossier_questions WHERE dossier_id=?",
        (first["dossier_id"],),
    ).fetchall()
    hypothesis_rows = conn.execute(
        """
        SELECT falsification_criteria, evidence_ids_json
        FROM dossier_hypotheses
        WHERE dossier_id=?
        """,
        (first["dossier_id"],),
    ).fetchall()
    forecast_rows = conn.execute(
        """
        SELECT horizon, trigger_conditions_json, disconfirming_conditions_json,
               evidence_ids_json
        FROM dossier_forecasts
        WHERE dossier_id=?
        """,
        (first["dossier_id"],),
    ).fetchall()

    assert first["projected_question_count"] == 3
    assert first["projected_hypothesis_count"] == 3
    assert first["projected_forecast_count"] == 1
    assert second["projected_question_count"] == 0
    assert second["projected_hypothesis_count"] == 0
    assert second["projected_forecast_count"] == 0
    assert max(row["depth"] for row in question_rows) == 2
    assert all(json.loads(row["evidence_ids_json"]) for row in question_rows)
    assert all(row["falsification_criteria"] for row in hypothesis_rows)
    assert all(json.loads(row["evidence_ids_json"]) for row in hypothesis_rows)
    assert forecast_rows[0]["horizon"] == "6-12 months"
    assert json.loads(forecast_rows[0]["trigger_conditions_json"])
    assert json.loads(forecast_rows[0]["disconfirming_conditions_json"])
    assert json.loads(forecast_rows[0]["evidence_ids_json"])


def test_topic_sync_advances_dossier_version_when_new_evidence_follows_a_snapshot(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    first = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )
    now = "2026-07-17T00:00:00Z"
    followup_url = "https://example.com/autoresearch-followup"
    conn.execute(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
           layer, privacy_level, observed_at, raw_json)
        VALUES ('topic_evidence_followup', 'topic_autoresearch', 'official_blog',
                'norm_followup', 'src_official', ?, 88, 'fact', 'public', ?, '{}')
        """,
        (followup_url, now),
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('doc_followup', 'norm_followup', NULL, ?, 'Autoresearch Follow-up',
                'official_blog', 'public', 'private_review_required', 'html', NULL,
                NULL, '{}', ?, ?)
        """,
        (followup_url, now, now),
    )
    text = "A new measured follow-up adds one evidence-bound research result. " * 8
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_followup', 'doc_followup', 0, '[]', ?, ?,
                'hash-followup', '{}', ?)
        """,
        (text, len(text), now),
    )
    conn.commit()

    second = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )
    third = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )

    versions = [
        row[0]
        for row in conn.execute(
            "SELECT dossier_version FROM dossier_snapshots WHERE dossier_id=? ORDER BY dossier_version",
            (first["dossier_id"],),
        ).fetchall()
    ]
    assert second["new_evidence_count"] == 1
    assert second["snapshot_id"] != first["snapshot_id"]
    assert third["snapshot_id"] == second["snapshot_id"]
    assert versions == [versions[0], versions[0] + 1]


def test_topic_sync_rebases_snapshot_after_event_only_drift(tmp_path: Path) -> None:
    conn = _database(tmp_path)
    first = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )
    repository = SQLiteDossierRepository(conn)
    repository.append_event(
        first["dossier_id"],
        event_type="dossier.external_research_progress",
        actor_type="pipeline",
        actor_id="research_expansion",
        payload={"run_id": "golden_topic_run", "stage": "expansion"},
    )

    second = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )
    third = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )

    snapshots = conn.execute(
        """
        SELECT dossier_version, id FROM dossier_snapshots
        WHERE dossier_id=? ORDER BY dossier_version
        """,
        (first["dossier_id"],),
    ).fetchall()
    assert second["snapshot_rebased"] is True
    assert second["snapshot_id"] != first["snapshot_id"]
    assert third["snapshot_rebased"] is False
    assert third["snapshot_id"] == second["snapshot_id"]
    assert [row["dossier_version"] for row in snapshots] == [
        snapshots[0]["dossier_version"],
        snapshots[0]["dossier_version"] + 1,
    ]


def test_topic_sync_batches_large_evidence_sets_into_bounded_transactions(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    now = "2026-07-16T00:00:00Z"
    paper_text = "Additional method benchmark ablation evidence. " * 8
    conn.executemany(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES (?, 'doc_paper', ?, '[]', ?, ?, ?, '{}', ?)
        """,
        [
            (
                f"chunk_paper_{index}",
                index,
                paper_text,
                len(paper_text),
                f"hash-paper-{index}",
                now,
            )
            for index in range(1, 81)
        ],
    )
    conn.commit()
    statements: list[str] = []
    conn.set_trace_callback(statements.append)

    result = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
    )
    conn.set_trace_callback(None)

    commits = [statement for statement in statements if statement.strip() == "COMMIT"]
    assert result["publication_evidence_count"] == 81
    assert conn.execute("SELECT COUNT(*) FROM dossier_evidence").fetchone()[0] == 81
    assert len(commits) <= 8


def test_golden_finalizer_reads_the_snapshot_bound_reconciled_derivation(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    synced = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
        golden_case_id="kernel_design_autoresearch",
    )

    result = finalize_golden_dossier_run(
        conn,
        run_id="golden_topic_run",
        case_id="kernel_design_autoresearch",
        dossier_id=synced["dossier_id"],
        artifact_dir=tmp_path / "golden-finalizer",
        config_path=ROOT / "config" / "golden-dossiers.yaml",
    )

    assert result["manifest"]["paper_atlas"]["factual_node_count"] == 1
    assert result["manifest"]["paper_atlas"]["evidence_resolved_node_count"] == 1
    assert result["producer_diagnostics"]["paper_atlas"]["blocked"] == []


def test_topic_sync_binds_the_dossier_to_an_explicit_golden_case(tmp_path: Path) -> None:
    conn = _database(tmp_path)

    result = sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
        golden_case_id="kernel_design_autoresearch",
    )

    raw = json.loads(
        conn.execute(
            "SELECT raw_json FROM research_dossiers WHERE id=?",
            (result["dossier_id"],),
        ).fetchone()[0]
    )
    assert raw["golden_case_id"] == "kernel_design_autoresearch"


def test_golden_topic_sync_rejects_a_topic_without_document_chunk_evidence(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    conn.execute("DELETE FROM document_chunks")
    conn.commit()

    with pytest.raises(ValueError, match="requires source document chunks"):
        sync_topic_to_dossier(
            conn,
            topic_id="topic_autoresearch",
            run_id="golden_topic_run",
            golden_case_id="kernel_design_autoresearch",
        )

    assert conn.execute("SELECT COUNT(*) FROM research_dossiers").fetchone()[0] == 0


def test_topic_sync_refuses_to_rebind_a_dossier_to_a_different_golden_case(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    sync_topic_to_dossier(
        conn,
        topic_id="topic_autoresearch",
        run_id="golden_topic_run",
        golden_case_id="kernel_design_autoresearch",
    )

    with pytest.raises(ValueError, match="already bound to golden case"):
        sync_topic_to_dossier(
            conn,
            topic_id="topic_autoresearch",
            run_id="golden_topic_run_2",
            golden_case_id="world_labs_trajectory",
        )
