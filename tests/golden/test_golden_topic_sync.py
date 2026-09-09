from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from getinfo.dossiers.topic_sync import (
    _analysis_evidence_ids,
    sync_active_topics_to_dossiers,
    sync_topic_to_dossier,
)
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
                },
                {
                    "id": "bound",
                    "question": "Which measured mechanism is supported by the paper?",
                    "evidence_ids": ["publication:paper_autoresearch:chunk:chunk_paper"],
                },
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

    assert result["projected_question_count"] == 1
    assert [
        row[0]
        for row in conn.execute(
            "SELECT question_text FROM dossier_questions ORDER BY question_text"
        ).fetchall()
    ] == ["Which measured mechanism is supported by the paper?"]


def test_topic_sync_translates_analysis_source_ids_to_frozen_chunk_evidence(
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
            "question_tree": [
                {
                    "id": "source_bound",
                    "question": "What does the paper establish?",
                    "answer_seed": "The source describes a measured research loop.",
                    "evidence_ids": ["paper_autoresearch"],
                }
            ],
            "invention_hypotheses": [
                {
                    "title": "Measured loop hypothesis",
                    "claim": "Verifier feedback improves evidence yield.",
                    "falsification": "Reject if the fixed baseline performs equally well.",
                    "confidence": 0.62,
                    "evidence_ids": ["paper_autoresearch"],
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
    question_evidence = json.loads(
        conn.execute(
            "SELECT evidence_ids_json FROM dossier_questions"
        ).fetchone()[0]
    )
    hypothesis_evidence = json.loads(
        conn.execute(
            "SELECT evidence_ids_json FROM dossier_hypotheses"
        ).fetchone()[0]
    )

    assert result["projected_question_count"] == 1
    assert result["projected_hypothesis_count"] == 1
    assert question_evidence == ["publication:paper_autoresearch:chunk:chunk_paper"]
    assert hypothesis_evidence == question_evidence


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
                    },
                    "question_tree": [
                        {
                            "id": "mechanism",
                            "question": "Which measured mechanism improves the research loop?",
                            "answer_seed": "The paper reports a verifier-guided loop.",
                            "evidence_ids": [
                                "publication:paper_autoresearch:chunk:chunk_paper"
                            ],
                        }
                    ],
                    "invention_hypotheses": [
                        {
                            "title": "Verifier-guided evidence yield",
                            "claim": "Verifier feedback improves evidence yield on held-out tasks.",
                            "falsification": "Reject when the fixed baseline matches or exceeds it.",
                            "confidence": 0.64,
                            "evidence_ids": [
                                "publication:paper_autoresearch:chunk:chunk_paper"
                            ],
                        }
                    ],
                }
            ),
            json.dumps({"status": "pass", "blockers": []}),
            now,
            now,
        ),
    )
    conn.execute(
        """
        INSERT INTO research_ideas
          (id, topic_id, run_id, title, status, innovation_score,
           evidence_ids_json, idea_json, created_at, updated_at)
        VALUES ('idea_autoresearch', 'topic_autoresearch', 'golden_topic_run',
                'Verifier-guided evidence yield', 'candidate', 0.84,
                '["publication:paper_autoresearch:chunk:chunk_paper"]', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title, status,
           dataset, code_plan, compute_estimate, evaluation_metric,
           falsification_criteria, blueprint_json, created_at, updated_at)
        VALUES ('blueprint_autoresearch', 'topic_autoresearch', 'idea_autoresearch',
                'smoke_test', 'controlled_comparison',
                'Verifier-guided evidence yield smoke test', 'candidate',
                'fixed held-out source corpus',
                'Run baseline and verifier-guided candidate with fixed seeds.',
                'CPU under ten minutes', 'accepted evidence per source',
                'Reject if the candidate does not exceed the frozen baseline.',
                '{"evidence_ids":["publication:paper_autoresearch:chunk:chunk_paper"]}',
                ?, ?)
        """,
        (now, now),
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
    snapshot_payload = json.loads(
        conn.execute(
            "SELECT snapshot_json FROM dossier_snapshots WHERE id=?",
            (result["snapshot_id"],),
        ).fetchone()[0]
    )

    assert result["publication_evidence_count"] == 1
    assert result["analysis_run_id"] == "analysis_run"
    assert result["projected_action_count"] == 1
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
    assert snapshot_payload["dossier"]["raw"]["source_analysis_run_id"] == "analysis_run"
    assert snapshot_payload["actions"][0]["target_ref_id"] == "blueprint_autoresearch"
    assert snapshot_payload["actions"][0]["raw"]["falsification_criteria"]


def test_topic_sync_rejects_semantically_empty_dossier_snapshot(tmp_path: Path) -> None:
    conn = _database(tmp_path)
    conn.execute(
        "UPDATE analysis_artifacts SET artifact_json='{}' WHERE id='analysis_artifact'"
    )
    conn.execute("DELETE FROM experiment_blueprints")
    conn.commit()

    with pytest.raises(ValueError, match="dossier_semantic_quality_gate_failed") as exc:
        sync_topic_to_dossier(
            conn,
            topic_id="topic_autoresearch",
            run_id="golden_topic_run",
        )

    message = str(exc.value)
    assert "missing_evidence_bound_research_question" in message
    assert "missing_evidence_bound_falsifiable_hypothesis" in message
    assert "missing_falsifiable_experiment_or_closed_research_action" in message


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


def test_active_topic_sync_selects_only_current_quality_passed_analysis(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    now = "2026-07-16T00:00:00Z"
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_backlog', 'Backlog topic', 'active', 'p0', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json,
           quality_json, source_event_ids_json, artifact_path, created_at,
           updated_at)
        VALUES ('analysis_backlog', 'analysis_run', 'golden_topic_run',
                'topic_backlog', 'accepted', '{}',
                '{"status":"fail","blockers":["shallow_analysis"]}',
                '[]', NULL, ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_other_run', 'Other run topic', 'active', 'p0', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json,
           quality_json, source_event_ids_json, artifact_path, created_at,
           updated_at)
        VALUES ('analysis_other_run', 'analysis_other_run', 'different_run',
                'topic_other_run', 'accepted', '{}',
                '{"status":"pass","blockers":[]}', '[]', NULL, ?, ?)
        """,
        (now, now),
    )
    conn.commit()

    result = sync_active_topics_to_dossiers(
        conn,
        run_id="golden_topic_run",
        limit=8,
    )

    assert result["status"] == "pass"
    assert result["eligible_topic_ids"] == ["topic_autoresearch"]
    assert result["synced_topic_count"] == 1
    assert result["failed_topic_count"] == 0
    assert len(result["dossier_ids"]) == 1
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM research_dossiers WHERE primary_topic_id='topic_backlog'"
        ).fetchone()[0]
        == 0
    )


def test_active_topic_sync_is_strictly_bounded_to_requested_topic_ids(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    now = "2026-07-16T00:00:00Z"
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_other_pass', 'Other passing topic', 'active', 'p0', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json,
           quality_json, source_event_ids_json, artifact_path, created_at,
           updated_at)
        VALUES ('analysis_other_pass', 'analysis_run', 'golden_topic_run',
                'topic_other_pass', 'accepted', '{}',
                '{"status":"pass","blockers":[]}', '[]', NULL, ?, ?)
        """,
        (now, now),
    )
    conn.commit()

    result = sync_active_topics_to_dossiers(
        conn,
        run_id="golden_topic_run",
        topic_ids=("topic_autoresearch",),
        limit=8,
    )

    assert result["status"] == "pass"
    assert result["eligible_topic_ids"] == ["topic_autoresearch"]
    assert result["synced_topic_count"] == 1
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM research_dossiers WHERE primary_topic_id='topic_other_pass'"
        ).fetchone()[0]
        == 0
    )


def test_active_topic_sync_projects_only_the_requested_analysis_batch(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    now = "2026-07-16T00:00:00Z"
    conn.executemany(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json,
           started_at, finished_at, raw_json)
        VALUES (?, 'golden_topic_run', 'daily-heavy-intelligence', 'completed',
                '["topic_autoresearch"]', ?, ?, ?)
        """,
        (
            (
                "analysis_pre_batch",
                now,
                now,
                '{"analysis_phase":"pre_experiment"}',
            ),
            (
                "analysis_post_batch",
                "2026-07-16T00:01:00Z",
                "2026-07-16T00:02:00Z",
                '{"analysis_phase":"post_experiment"}',
            ),
        ),
    )
    for artifact_id, analysis_run_id, question in (
        ("artifact_pre_batch", "analysis_pre_batch", "PRE CONTENT MUST NOT APPEAR"),
        ("artifact_post_batch", "analysis_post_batch", "POST CONTENT IS CURRENT"),
    ):
        conn.execute(
            """
            INSERT INTO analysis_artifacts
              (id, analysis_run_id, run_id, topic_id, status, artifact_json,
               quality_json, source_event_ids_json, artifact_path, created_at,
               updated_at)
            VALUES (?, ?, 'golden_topic_run', 'topic_autoresearch', 'accepted',
                    ?, '{"status":"pass","blockers":[]}', '[]', NULL, ?, ?)
            """,
            (
                artifact_id,
                analysis_run_id,
                json.dumps(
                    {
                        "question_tree": [
                            {
                                "id": "batch_question",
                                "question": question,
                                "answer_seed": "Measured answer.",
                                "source_document_context": {
                                    "chunks": [
                                        {
                                            "document_id": "doc_paper",
                                            "chunk_id": "chunk_paper",
                                        }
                                    ]
                                },
                            }
                        ],
                        "invention_hypotheses": [
                            {
                                "title": "Current batch hypothesis",
                                "claim": "The current batch improves measured evidence yield.",
                                "falsification": "Reject if it does not beat the frozen baseline.",
                                "evidence_ids": [
                                    "publication:paper_autoresearch:chunk:chunk_paper"
                                ],
                            }
                        ],
                    }
                ),
                now,
                now,
            ),
        )
    conn.commit()

    result = sync_active_topics_to_dossiers(
        conn,
        run_id="golden_topic_run",
        topic_ids=("topic_autoresearch",),
        analysis_run_id="analysis_post_batch",
        limit=1,
    )

    assert result["status"] == "pass"
    assert result["analysis_run_id"] == "analysis_post_batch"
    dossier_id = result["dossier_ids"][0]
    questions = [
        row[0]
        for row in conn.execute(
            "SELECT question_text FROM dossier_questions WHERE dossier_id=?",
            (dossier_id,),
        ).fetchall()
    ]
    assert questions == ["POST CONTENT IS CURRENT"]
    dossier_raw = json.loads(
        conn.execute(
            "SELECT raw_json FROM research_dossiers WHERE id=?",
            (dossier_id,),
        ).fetchone()[0]
    )
    assert dossier_raw["source_analysis_run_id"] == "analysis_post_batch"


def test_active_topic_sync_isolates_one_topic_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _database(tmp_path)
    now = "2026-07-16T00:00:00Z"
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_secondary', 'Secondary topic', 'active', 'p1', '{}', ?, ?)
        """,
        (now, now),
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json,
           quality_json, source_event_ids_json, artifact_path, created_at,
           updated_at)
        VALUES ('analysis_secondary', 'analysis_secondary_run', 'golden_topic_run',
                'topic_secondary', 'accepted', '{}',
                '{"status":"pass","blockers":[]}', '[]', NULL, ?, ?)
        """,
        (now, now),
    )
    conn.commit()
    calls: list[str] = []

    def fake_sync(
        connection: sqlite3.Connection,
        *,
        topic_id: str,
        run_id: str,
        golden_case_id: str | None = None,
    ) -> dict[str, object]:
        calls.append(topic_id)
        if topic_id == "topic_autoresearch":
            raise RuntimeError("one topic is temporarily inconsistent")
        return {
            "status": "pass",
            "topic_id": topic_id,
            "dossier_id": f"dossier_{topic_id}",
            "projected_forecast_candidate_count": 2,
        }

    monkeypatch.setattr(
        "getinfo.dossiers.topic_sync.sync_topic_to_dossier",
        fake_sync,
    )

    result = sync_active_topics_to_dossiers(
        conn,
        run_id="golden_topic_run",
        limit=8,
    )

    assert calls == ["topic_autoresearch", "topic_secondary"]
    assert result["status"] == "partial"
    assert result["synced_topic_count"] == 1
    assert result["failed_topic_count"] == 1
    assert result["forecast_candidate_count"] == 2
    assert result["failures"] == [
        {
            "topic_id": "topic_autoresearch",
            "error_type": "RuntimeError",
            "error": "one topic is temporarily inconsistent",
        }
    ]


def test_topic_sync_preserves_source_observation_time_in_snapshot(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)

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
    evidence = snapshot["evidence"][0]

    assert evidence["raw"]["observed_at"] == "2026-07-01T00:00:00Z"
    assert evidence["raw"]["source_id"] == "src_arxiv"


def test_topic_sync_quarantines_ungoverned_forecast_as_candidate(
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
    forecast_candidates = conn.execute(
        """
        SELECT candidate_type, ref_type, ref_id, status, evidence_json
        FROM candidate_items
        WHERE candidate_type='foresight_forecast'
        """
    ).fetchall()

    assert first["projected_question_count"] == 3
    assert first["projected_hypothesis_count"] == 3
    assert first["projected_forecast_count"] == 0
    assert first["projected_forecast_candidate_count"] == 1
    assert second["projected_question_count"] == 0
    assert second["projected_hypothesis_count"] == 0
    assert second["projected_forecast_count"] == 0
    assert second["projected_forecast_candidate_count"] == 0
    assert max(row["depth"] for row in question_rows) == 2
    assert all(json.loads(row["evidence_ids_json"]) for row in question_rows)
    assert all(row["falsification_criteria"] for row in hypothesis_rows)
    assert all(json.loads(row["evidence_ids_json"]) for row in hypothesis_rows)
    assert forecast_rows == []
    assert len(forecast_candidates) == 1
    assert forecast_candidates[0]["ref_type"] == "analysis_artifact"
    assert forecast_candidates[0]["ref_id"] == "analysis_artifact"
    assert forecast_candidates[0]["status"] == "candidate"
    candidate_evidence = json.loads(forecast_candidates[0]["evidence_json"])
    assert candidate_evidence["promotion_path"] == "governed_foresight_orchestrator"
    assert candidate_evidence["claim_local_evidence_ids"] == evidence_ids
    assert len(candidate_evidence["candidate_sha256"]) == 64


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
    assert len(commits) <= 12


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
