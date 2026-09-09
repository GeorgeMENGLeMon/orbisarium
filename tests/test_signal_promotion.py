from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.signal_promotion import (
    PROMOTION_VERSION,
    latest_analysis_run_id,
    promote_analysis_ready_signals,
)
from getinfo.storage.sqlite_capsule import init_sqlite


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "signal-promotion.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def _seed_scored_event(
    conn: sqlite3.Connection,
    *,
    norm_id: str = "norm_research_signal",
    topic_id: str = "topic_research_workflow",
    score_run_id: str = "score_run_earlier",
    score: float = 72.0,
    score_status: str = "shortlisted",
) -> None:
    conn.execute(
        """
        INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES ('src_research_blog', 'Research Blog', 'personal_blog', 'blog', 'probation', 1, NULL, 'fixture', '{}')
        """
    )
    conn.execute(
        """
        INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES ('raw_signal', 'src_research_blog', 'https://example.com/deep-signal',
                'Deep signal', '2026-06-18T00:00:00Z', '{}', '{}')
        """
    )
    normalized = {
        "title": "Deep signal with research invention potential",
        "summary": "A grounded research signal about agent workflow artifacts, experiments, and method transfer.",
        "topic_ids": [topic_id],
    }
    conn.execute(
        """
        INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES (?, 'raw_signal', 'https://example.com/deep-signal', 'https://example.com/deep-signal', ?)
        """,
        (norm_id, json.dumps(normalized, ensure_ascii=False, sort_keys=True)),
    )
    conn.execute(
        """
        INSERT INTO candidate_items
          (id, candidate_type, ref_type, ref_id, fingerprint, status, priority,
           evidence_json, evidence_count, first_seen_at, last_seen_at)
        VALUES ('cand_signal', 'event', 'normalized_event', ?, 'fp_signal', ?, 'p1',
                ?, 1, '2026-06-18T00:00:00Z', '2026-06-18T00:00:00Z')
        """,
        (
            norm_id,
            score_status,
            json.dumps({"source_id": "src_research_blog", "normalized": normalized}, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO signal_scores
          (id, candidate_id, run_id, algorithm_version, features_json, final_score,
           noise_penalty, llm_adjustment, llm_review_json, explanation, status, created_at)
        VALUES ('score_signal', 'cand_signal', ?, 'signal-ranker-v1', '{}', ?, 0, 0,
                NULL, 'fixture score', ?, '2026-06-18T00:00:00Z')
        """,
        (score_run_id, score, score_status),
    )
    conn.execute(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength, layer, privacy_level, observed_at, raw_json)
        VALUES ('te_signal', ?, 'normalized_event', ?, 'src_research_blog', 'https://example.com/deep-signal',
                72, 'fact', 'public', '2026-06-18T00:00:00Z', '{}')
        """,
        (topic_id, norm_id),
    )
    conn.commit()


def _seed_analysis_artifact(
    conn: sqlite3.Connection,
    *,
    topic_id: str = "topic_research_workflow",
    norm_id: str = "norm_research_signal",
    run_id: str = "analysis_run_later",
    analysis_run_id: str = "analysis_run",
    artifact_id: str = "analysis_ready",
    chunk_count: int = 2,
    quality_status: str = "backlog",
    blockers: list[str] | None = None,
    weighted_score: float = 0.81,
    updated_at: str = "2026-06-18T00:10:00Z",
) -> None:
    artifact = {
        "topic_id": topic_id,
        "topic_title": "Research Workflow",
        "source_evidence_ids": [norm_id],
        "source_document_context": {
            "chunk_count": chunk_count,
            "chunks": [
                {
                    "document_id": "doc_signal",
                    "chunk_id": "chunk_signal_0",
                    "source_url": "https://example.com/deep-signal",
                    "excerpt": "Original document chunk grounding the research signal.",
                }
            ]
            if chunk_count
            else [],
        },
        "research_problem_reframe": {"research_question": "How can artifacts improve long-running research agents?"},
        "invention_hypotheses": [{"title": "Artifact grounding improves recovery", "test": "ablate chunks"}],
        "experiment_blueprints": [
            {
                "title": "Artifact recovery benchmark",
                "tier": "smoke_test",
                "evaluation_metric": "recovery rate and missing-evidence count",
                "minimal_experiment": "Compare a chunk-grounded report against a topic-only report.",
            }
        ],
        "record_insights": {
            norm_id: {
                "normalized_event_id": norm_id,
                "source_document_reading": {
                    "chunk_count": chunk_count,
                    "key_claims": ["The original document chunk links artifacts to recovery and method transfer."],
                    "content_digest": "Record-local source reading for promotion fixture.",
                },
                "mechanism_explanation": (
                    "The record-specific mechanism is that source chunks preserve enough local context for a later agent "
                    "to reconstruct the research question, compare a baseline, and measure whether recovery improves."
                ),
                "research_problem_reframe": {
                    "research_question": "Can this exact source record reduce recovery cost compared with a topic-only report?"
                },
                "novelty_gap_map": {
                    "gaps": ["Most promotion fixtures do not check whether a record-specific card drives reusable experiments."],
                    "ignored_variables": ["personal build path", "method transfer quality", "follow-up evidence budget"],
                },
                "method_transfer_candidates": [
                    {
                        "source_domain": "research artifact recovery",
                        "target_domain": "private research operating system",
                        "how_to_try": "Reuse the record-local chunk gate on one paper walkthrough and measure missing-evidence repairs.",
                        "first_metric": "missing-evidence count and repair-loop completion rate",
                    }
                ],
                "invention_hypotheses": [
                    {"title": "Record-local chunks reduce topic drift", "claim": "Local chunks should reduce mismatched mechanisms."}
                ],
                "experiment_blueprints": [
                    {
                        "title": "Record-local promotion smoke test",
                        "tier": "smoke_test",
                        "evaluation_metric": "topic mismatch rate and missing-evidence count",
                        "minimal_experiment": "Render with and without record-local insight and compare mismatch count.",
                    }
                ],
                "implementation_architecture": {
                    "build_path": [
                        "Load the promoted signal's matching chunks before synthesis.",
                        "Render the same record through a topic-only baseline and record-local path.",
                        "Compare mismatch, missing-evidence, and experiment-specificity metrics.",
                    ],
                    "components": ["source chunk loader", "promotion gate", "report renderer"],
                },
                "personal_research_fit": {
                    "why_it_matters_for_user": "This prevents the private research OS from turning a valuable signal into a generic note and makes each card actionable.",
                    "study_path": ["analysis artifact design", "report gate evals", "record-local retrieval"],
                },
                "next_build_tasks": [
                    {
                        "task_type": "report_gate_eval",
                        "title": "Build a small eval set for record-local insight promotion",
                        "status": "candidate",
                    }
                ],
                "next_exploration_tasks": [
                    {
                        "task_type": "record_specific_deepening",
                        "query": "record local analysis artifact promotion gate experiment specificity",
                        "rationale": "Find concrete evaluation patterns before treating the promotion path as reliable.",
                        "status": "candidate",
                    }
                ],
                "_generation": {"source": "live_ai_record_refinement", "status": "pass"},
                "_ai": {"status": "pass", "provider": "fixture"},
                "_quality": {"status": "pass", "semantic_status": "pass", "semantic_score": 0.84},
            }
        },
        "lab_strategy_card": {
            "card_id": "lab_strategy_fixture",
            "topic_id": topic_id,
            "topic_title": "Research Workflow",
            "summary": "Research Workflow is a lab-strategy signal involving OpenAI and Anthropic.",
            "labs": [
                {
                    "lab_id": "openai",
                    "name": "OpenAI",
                    "evidence_count": 2,
                    "source_types": ["release_notes"],
                    "evidence_ids": [norm_id],
                    "confidence": "medium",
                }
            ],
            "current_research_vectors": [
                {
                    "vector_id": "agent_runtime",
                    "label": "Agent runtime and long-running coding/research workflows",
                    "evidence_count": 2,
                    "evidence_ids": [norm_id],
                    "confidence": "medium",
                }
            ],
            "confidence": "medium",
        },
        "cross_lab_movement_map": {
            "map_id": "cross_lab_fixture",
            "topic_id": topic_id,
            "summary": "Agent-runtime movement appears across frontier labs.",
            "movement_vectors": [
                {
                    "vector_id": "agent_runtime",
                    "label": "Agent runtime and long-running coding/research workflows",
                    "labs": ["OpenAI", "Anthropic"],
                    "evidence_count": 2,
                    "evidence_ids": [norm_id],
                    "confidence": "medium",
                }
            ],
            "lab_comparisons": [],
        },
        "resource_allocation_signal": {
            "summary": "Developer platform integration resources are visible.",
            "strongest_bucket": "product_integration",
            "compute_capex_signals": [],
            "hiring_signals": [],
            "product_integration_signals": [
                {
                    "evidence_id": norm_id,
                    "title": "Deep signal with research invention potential",
                    "source_url": "https://example.com/deep-signal",
                    "source_type": "personal_blog",
                }
            ],
            "financial_pressure_signals": [],
            "evidence_count": 1,
            "confidence": "low",
        },
        "developer_pain_points": [
            {
                "pain_point_id": "agent_reliability_traceability",
                "label": "Agent reliability, traceability, and recovery",
                "severity": "medium",
                "evidence_count": 1,
                "evidence_ids": [norm_id],
            }
        ],
    }
    quality = {
        "status": quality_status,
        "weighted_score": weighted_score,
        "blockers": blockers if blockers is not None else ["expert_lens_depth_below_9_5"],
    }
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
           source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
        """,
        (
            artifact_id,
            analysis_run_id,
            run_id,
            topic_id,
            quality_status,
            json.dumps(artifact, ensure_ascii=False, sort_keys=True),
            json.dumps(quality, ensure_ascii=False, sort_keys=True),
            json.dumps([norm_id], ensure_ascii=False),
            updated_at,
            updated_at,
        ),
    )
    conn.commit()


def test_promote_analysis_ready_signals_bridges_score_and_analysis_runs(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, score_run_id="score_run_earlier")
        _seed_analysis_artifact(conn, run_id="analysis_run_later")

        result = promote_analysis_ready_signals(
            conn,
            run_id="promotion_run",
            artifact_dir=tmp_path,
            min_score=65,
            min_analysis_score=0.75,
        )

        row = conn.execute("SELECT * FROM signal_events WHERE normalized_event_id = 'norm_research_signal'").fetchone()
        payload = json.loads(row["signal_json"])

    assert result["status"] == "pass"
    assert result["summary"]["promotedSignalEventCount"] == 1
    assert row is not None
    assert payload["promoted_by"] == PROMOTION_VERSION
    assert payload["score_run_id"] == "score_run_earlier"
    assert payload["analysis_run_id"] == "analysis_run"
    assert payload["analysis_contract_run_id"] == "analysis_run_later"
    assert payload["analysis_topic_id"] == "topic_research_workflow"
    assert payload["lab_strategy_card"]["card_id"] == "lab_strategy_fixture"
    assert payload["cross_lab_movement_map"]["movement_vectors"][0]["vector_id"] == "agent_runtime"
    assert payload["resource_allocation_signal"]["strongest_bucket"] == "product_integration"
    assert payload["developer_pain_points"][0]["pain_point_id"] == "agent_reliability_traceability"
    assert "lab_strategy_card" in payload["strategy_signal_fields"]
    assert (tmp_path / "analysis-ready-signal-promotion.json").exists()


def test_promote_analysis_ready_signals_allows_deep_analysis_override_for_mid_score_candidate(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_scored_event(
            conn,
            score_run_id="score_run_earlier",
            score=58.8,
            score_status="candidate",
        )
        _seed_analysis_artifact(conn, run_id="analysis_run_later")

        result = promote_analysis_ready_signals(
            conn,
            run_id="promotion_run",
            artifact_dir=tmp_path,
            min_score=65,
            analysis_floor_score=45,
            min_analysis_score=0.75,
        )

        row = conn.execute("SELECT * FROM signal_events WHERE normalized_event_id = 'norm_research_signal'").fetchone()
        payload = json.loads(row["signal_json"])

    assert result["status"] == "pass"
    assert result["summary"]["promotedSignalEventCount"] == 1
    assert payload["score_status"] == "candidate"
    assert payload["score_gate"] == "analysis_depth_override"
    assert payload["analysis_floor_score"] == 45


def test_promote_analysis_ready_signals_blocks_shallow_or_ungrounded_analysis(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn)
        _seed_analysis_artifact(
            conn,
            chunk_count=0,
            quality_status="backlog",
            blockers=["missing_source_document_chunks"],
            weighted_score=0.82,
        )

        result = promote_analysis_ready_signals(
            conn,
            run_id="promotion_run",
            artifact_dir=tmp_path,
            min_score=65,
            min_analysis_score=0.75,
        )
        count = conn.execute("SELECT COUNT(*) FROM signal_events").fetchone()[0]

    assert result["status"] == "repair_proposed"
    assert result["summary"]["promotedSignalEventCount"] == 0
    assert count == 0
    assert "missing_source_document_chunks" in result["skipped"][0]["reasons"]


def test_promote_analysis_ready_signals_requires_record_local_insight(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn)
        _seed_analysis_artifact(conn)
        row = conn.execute("SELECT artifact_json FROM analysis_artifacts WHERE id='analysis_ready'").fetchone()
        artifact = json.loads(row["artifact_json"])
        artifact.pop("record_insights", None)
        conn.execute(
            "UPDATE analysis_artifacts SET artifact_json=? WHERE id='analysis_ready'",
            (json.dumps(artifact, ensure_ascii=False, sort_keys=True),),
        )
        conn.commit()

        result = promote_analysis_ready_signals(
            conn,
            run_id="promotion_run",
            artifact_dir=tmp_path,
            min_score=65,
            min_analysis_score=0.75,
        )
        count = conn.execute("SELECT COUNT(*) FROM signal_events").fetchone()[0]

    assert result["status"] == "repair_proposed"
    assert result["summary"]["promotedSignalEventCount"] == 0
    assert count == 0
    assert "missing_record_specific_analysis" in result["skipped"][0]["reasons"]


def test_promote_analysis_ready_signals_requires_research_invention_depth(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn)
        _seed_analysis_artifact(conn)
        row = conn.execute("SELECT artifact_json FROM analysis_artifacts WHERE id='analysis_ready'").fetchone()
        artifact = json.loads(row["artifact_json"])
        insight = artifact["record_insights"]["norm_research_signal"]
        insight.pop("method_transfer_candidates", None)
        insight.pop("personal_research_fit", None)
        insight.pop("implementation_architecture", None)
        insight.pop("next_build_tasks", None)
        insight.pop("next_exploration_tasks", None)
        conn.execute(
            "UPDATE analysis_artifacts SET artifact_json=? WHERE id='analysis_ready'",
            (json.dumps(artifact, ensure_ascii=False, sort_keys=True),),
        )
        conn.commit()

        result = promote_analysis_ready_signals(
            conn,
            run_id="promotion_run",
            artifact_dir=tmp_path,
            min_score=65,
            min_analysis_score=0.75,
        )
        count = conn.execute("SELECT COUNT(*) FROM signal_events").fetchone()[0]

    assert result["status"] == "repair_proposed"
    assert result["summary"]["promotedSignalEventCount"] == 0
    assert count == 0
    reasons = set(result["skipped"][0]["reasons"])
    assert "missing_record_method_transfer" in reasons
    assert "missing_record_personal_or_build_path" in reasons
    assert "missing_record_next_exploration_task" in reasons


def test_promotion_does_not_fall_back_to_stale_analysis_outside_requested_analysis_run(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, score_run_id="production_run")
        _seed_analysis_artifact(
            conn,
            run_id="production_run",
            analysis_run_id="analysis_stale",
            artifact_id="analysis_stale_ready",
            updated_at="2026-06-18T00:20:00Z",
        )
        _seed_analysis_artifact(
            conn,
            run_id="production_run",
            analysis_run_id="analysis_current_post",
            artifact_id="analysis_current_blocked",
            chunk_count=0,
            quality_status="backlog",
            blockers=["missing_source_document_chunks"],
            updated_at="2026-06-18T00:10:00Z",
        )

        result = promote_analysis_ready_signals(
            conn,
            run_id="production_run",
            artifact_dir=tmp_path,
            min_score=65,
            min_analysis_score=0.75,
            current_run_only=True,
            analysis_run_id="analysis_current_post",
        )
        promoted_count = conn.execute("SELECT COUNT(*) FROM signal_events").fetchone()[0]

    assert result["status"] == "repair_proposed"
    assert result["analysisRunId"] == "analysis_current_post"
    assert result["summary"]["promotedSignalEventCount"] == 0
    assert promoted_count == 0
    assert "missing_source_document_chunks" in result["skipped"][0]["reasons"]


def test_latest_analysis_run_id_can_select_a_specific_analysis_phase(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        conn.executemany(
            """
            INSERT INTO analysis_runs
              (id, run_id, contract_id, status, selected_topics_json,
               started_at, finished_at, raw_json)
            VALUES (?, 'production_run', 'daily-heavy-intelligence', 'completed',
                    '["topic_research_workflow"]', ?, ?, ?)
            """,
            (
                (
                    "analysis_post",
                    "2026-06-18T00:10:00Z",
                    "2026-06-18T00:11:00Z",
                    '{"analysis_phase":"post_experiment"}',
                ),
                (
                    "analysis_pre_newer",
                    "2026-06-18T00:20:00Z",
                    "2026-06-18T00:21:00Z",
                    '{"analysis_phase":"pre_experiment"}',
                ),
            ),
        )
        conn.commit()

        selected = latest_analysis_run_id(
            conn,
            run_id="production_run",
            analysis_phase="post_experiment",
        )

    assert selected == "analysis_post"


def test_current_run_only_does_not_reuse_an_older_score_in_analysis_backfill(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        _seed_scored_event(conn, score_run_id="older_score_run")
        _seed_analysis_artifact(
            conn,
            run_id="production_run",
            analysis_run_id="analysis_current_post",
        )

        result = promote_analysis_ready_signals(
            conn,
            run_id="production_run",
            artifact_dir=tmp_path,
            current_run_only=True,
            analysis_run_id="analysis_current_post",
        )

    assert result["status"] == "repair_proposed"
    assert result["summary"]["promotedSignalEventCount"] == 0
