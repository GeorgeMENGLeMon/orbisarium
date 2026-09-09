from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.experiment_context import experiment_result_context_for_topic
from getinfo.intelligence.daily_heavy import _build_analysis_artifact
from getinfo.storage.sqlite_capsule import init_sqlite


def _insert_experiment(
    conn: sqlite3.Connection,
    *,
    experiment_id: str,
    run_id: str,
    topic_id: str,
    measurement_class: str,
) -> None:
    now = "2026-07-22T00:00:00Z"
    plan = {
        "evidence_ids": [f"evidence:{experiment_id}"],
        "execution": {
            "mode": "deterministic_metric",
            "measurement_class": measurement_class,
        },
    }
    conn.execute(
        """
        INSERT INTO experiment_runs
          (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
           title, plan_json, started_at, finished_at, raw_json)
        VALUES (?, ?, NULL, ?, 'executed_passed', 'smoke_test', ?, ?, ?, ?, ?)
        """,
        (
            experiment_id,
            run_id,
            topic_id,
            f"Experiment {experiment_id}",
            json.dumps(plan),
            now,
            now,
            json.dumps({"measurement_class": measurement_class}),
        ),
    )
    metric = {
        "measurement_class": measurement_class,
        "metric_name": "quality_score",
        "baseline_score": 0.5,
        "candidate_score": 0.8,
        "delta": 0.3,
        "passed_threshold": True,
        "evidence_ids": [f"evidence:{experiment_id}"],
    }
    conn.execute(
        """
        INSERT INTO result_evaluations
          (id, experiment_run_id, status, metric_json, finding, raw_json, created_at)
        VALUES (?, ?, 'passed', ?, 'Measured candidate improved over baseline.', ?, ?)
        """,
        (
            f"evaluation_{experiment_id}",
            experiment_id,
            json.dumps(metric),
            json.dumps({"source": "guarded_experiment_executor", **metric}),
            now,
        ),
    )
    conn.execute(
        """
        INSERT INTO experiment_decisions
          (id, experiment_run_id, topic_id, decision_type, status, metric_json,
           rationale, proposal_uri, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, 'keep_proposal', 'proposal', ?, 'candidate_improves_metric',
                NULL, '{}', ?, ?)
        """,
        (
            f"decision_{experiment_id}",
            experiment_id,
            topic_id,
            json.dumps(metric),
            now,
            now,
        ),
    )


def test_experiment_context_is_run_topic_bound_and_separates_measurement_classes(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "experiment-context.sqlite")
    with sqlite3.connect(db_path) as conn:
        _insert_experiment(
            conn,
            experiment_id="current_outcome",
            run_id="current_run",
            topic_id="topic_target",
            measurement_class="research_outcome",
        )
        _insert_experiment(
            conn,
            experiment_id="current_blueprint",
            run_id="current_run",
            topic_id="topic_target",
            measurement_class="blueprint_validation",
        )
        _insert_experiment(
            conn,
            experiment_id="old_outcome",
            run_id="old_run",
            topic_id="topic_target",
            measurement_class="research_outcome",
        )
        _insert_experiment(
            conn,
            experiment_id="other_topic",
            run_id="current_run",
            topic_id="topic_other",
            measurement_class="research_outcome",
        )
        conn.commit()

        context = experiment_result_context_for_topic(
            conn,
            run_id="current_run",
            topic_id="topic_target",
        )

    assert context["counts"] == {
        "total": 2,
        "research_outcome": 1,
        "implementation_validation": 0,
        "blueprint_validation": 1,
        "passed": 2,
        "failed_or_blocked": 0,
        "decided": 2,
    }
    assert [item["experiment_run_id"] for item in context["research_outcomes"]] == [
        "current_outcome"
    ]
    assert context["blueprint_validations"][0]["interpretation"].startswith(
        "Blueprint readiness"
    )
    assert context["research_outcomes"][0]["evidence_ids"] == [
        "evidence:current_outcome"
    ]


def test_analysis_artifact_embeds_bound_experiment_results(tmp_path: Path) -> None:
    experiment_results = {
        "run_id": "analysis_run",
        "topic_id": "topic_target",
        "counts": {"total": 1, "research_outcome": 1},
        "research_outcomes": [
            {
                "experiment_run_id": "experiment_current",
                "measurement_class": "research_outcome",
                "finding": "Candidate beat the baseline on the declared metric.",
                "evidence_ids": ["evidence:source"],
            }
        ],
        "implementation_validations": [],
        "blueprint_validations": [],
        "records": [],
    }
    artifact = _build_analysis_artifact(
        topic={"id": "topic_target", "title": "Target topic"},
        context={
            "signals": [
                {
                    "normalized_event_id": "evidence:source",
                    "title": "Primary source",
                    "summary": "Grounded source summary",
                    "url": "https://example.com/source",
                    "source_type": "official_blog",
                    "source_platform": "official",
                    "strength": 90,
                    "layer": "fact",
                    "privacy_level": "public",
                }
            ],
            "timeline": [],
            "publications": [],
            "edges": [],
            "source_documents": [],
        },
        lane_payloads={
            "teaching_agent": {"summary": "Mechanism", "implementation_steps": ["Run the baseline."]},
            "synthesis_forecast_agent": {"summary": "Synthesis", "forecast_seed": {}},
            "paper_research_agent": {},
            "people_graph_agent": {},
            "market_finance_agent": {},
            "skeptical_qa_agent": {},
        },
        quality={"status": "pass", "blockers": [], "weighted_score": 0.9},
        artifact_dir=tmp_path,
        run_id="analysis_run",
        ai_mode="off",
        experiment_results=experiment_results,
    )

    assert artifact["experiment_results"] == experiment_results
    experiment_question = next(
        item for item in artifact["question_tree"] if item["id"] == "experiment_results"
    )
    assert '"research_outcome": 1' in experiment_question["answer_seed"]


def test_analysis_artifact_preserves_only_complete_evidence_bound_forecasts(
    tmp_path: Path,
) -> None:
    artifact = _build_analysis_artifact(
        topic={"id": "topic_forecast", "title": "Forecast topic"},
        context={
            "signals": [
                {
                    "normalized_event_id": "evidence:forecast",
                    "title": "Primary source",
                    "summary": "Grounded source summary",
                    "url": "https://example.com/source",
                    "source_type": "official_blog",
                    "source_platform": "official",
                    "strength": 90,
                    "layer": "fact",
                    "privacy_level": "public",
                }
            ],
            "timeline": [],
            "publications": [],
            "edges": [],
            "source_documents": [],
        },
        lane_payloads={
            "teaching_agent": {
                "summary": "Mechanism",
                "implementation_steps": ["Run the baseline."],
            },
            "synthesis_forecast_agent": {
                "summary": "Synthesis",
                "forecasts": [
                    {
                        "forecast_text": "Two independent implementations will report the same gain.",
                        "horizon": "30-90d",
                        "trigger_conditions": ["two public result bundles"],
                        "disconfirming_conditions": ["no gain under the frozen baseline"],
                        "evidence_ids": ["evidence:forecast"],
                        "uncertainty": "medium",
                        "confidence": 0.66,
                    },
                    {
                        "forecast_text": "This incomplete item must not survive normalization.",
                        "horizon": "30-90d",
                        "trigger_conditions": ["one announcement"],
                        "evidence_ids": ["evidence:forecast"],
                    },
                ],
            },
            "paper_research_agent": {},
            "people_graph_agent": {},
            "market_finance_agent": {},
            "skeptical_qa_agent": {},
        },
        quality={"status": "pass", "blockers": [], "weighted_score": 0.9},
        artifact_dir=tmp_path,
        run_id="analysis_forecast_run",
        ai_mode="off",
    )

    assert artifact["forecasts"] == [
        {
            "forecast_text": "Two independent implementations will report the same gain.",
            "horizon": "30-90d",
            "trigger_conditions": ["two public result bundles"],
            "disconfirming_conditions": ["no gain under the frozen baseline"],
            "evidence_ids": ["evidence:forecast"],
            "uncertainty": "medium",
            "confidence": 0.66,
            "title": "",
        }
    ]


def test_analysis_artifact_binds_each_question_to_its_lane_evidence(
    tmp_path: Path,
) -> None:
    context = {
        "signals": [
            {
                "normalized_event_id": "event_primary",
                "title": "Primary source",
                "summary": "Grounded source summary",
                "url": "https://example.com/source",
                "source_type": "official_blog",
                "source_platform": "official",
                "strength": 90,
                "layer": "fact",
                "privacy_level": "public",
            }
        ],
        "timeline": [],
        "publications": [],
        "edges": [],
        "analysis_evidence_ids": ["evidence_primary", "evidence_people"],
        "analysis_evidence_index": {
            "by_chunk": {"chunk_primary": ["evidence_primary"]},
            "by_document": {"document_primary": ["evidence_primary"]},
        },
        "source_documents": [
            {
                "document_id": "document_primary",
                "chunk_id": "chunk_primary",
                "normalized_event_id": "event_primary",
                "title": "Primary source",
                "source_url": "https://example.com/source",
                "chunk_index": 0,
                "chunk_text": "Original evidence explains the mechanism.",
                "privacy_scope": "public",
            }
        ],
    }
    artifact = _build_analysis_artifact(
        topic={"id": "topic_bound_questions", "title": "Bound questions"},
        context=context,
        lane_payloads={
            "teaching_agent": {
                "summary": "Mechanism",
                "implementation_steps": ["Run the baseline."],
                "evidence_ids": ["evidence_primary"],
            },
            "synthesis_forecast_agent": {
                "summary": "Synthesis",
                "evidence_ids": ["evidence_primary"],
                "forecasts": [
                    {
                        "forecast_text": "A public replication will appear.",
                        "horizon": "30-90d",
                        "trigger_conditions": ["a public result bundle"],
                        "disconfirming_conditions": ["no replication under the fixed baseline"],
                        "evidence_ids": ["evidence_primary"],
                        "uncertainty": "medium",
                        "confidence": 0.64,
                    }
                ],
            },
            "paper_research_agent": {"evidence_ids": ["evidence_primary"]},
            "people_graph_agent": {
                "summary": "People graph finding",
                "evidence_ids": ["evidence_people"],
            },
            "market_finance_agent": {"evidence_ids": []},
            "skeptical_qa_agent": {"evidence_ids": ["evidence_primary"]},
        },
        quality={"status": "pass", "blockers": [], "weighted_score": 0.9},
        artifact_dir=tmp_path,
        run_id="bound_question_run",
        ai_mode="off",
    )

    questions = {item["id"]: item for item in artifact["question_tree"]}
    assert questions["what_happened"]["evidence_ids"] == ["evidence_primary"]
    assert questions["background_primer"]["evidence_ids"] == ["evidence_primary"]
    assert questions["people_labs_graph"]["evidence_ids"] == ["evidence_people"]
    assert questions["forecast_watchpoints"]["evidence_ids"] == ["evidence_primary"]
    assert questions["what_happened"]["source_document_context"]["chunks"] == [
        {
            "document_id": "document_primary",
            "chunk_id": "chunk_primary",
        }
    ]
