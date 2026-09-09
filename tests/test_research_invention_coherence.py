from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence import research_invention as invention
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def test_method_transfer_lane_contract_requires_structured_experiment() -> None:
    contract = invention._lane_contract("method_transfer_agent")

    candidate = contract["method_transfer_candidates"][0]

    assert isinstance(candidate, dict)
    assert {
        "method",
        "source_domain",
        "target_domain",
        "mechanism",
        "how_to_try",
        "validation",
        "falsification_criteria",
    } <= set(candidate)


def _coherent_candidate() -> dict[str, Any]:
    return {
        "topic_id": "topic_ai_capital",
        "topic_title": "AI Capital",
        "research_problem_reframe": {
            "research_question": (
                "Did a frontier-lab funding announcement produce abnormal returns "
                "in a preregistered AI-infrastructure equity basket?"
            ),
            "why_this_is_research": "The design separates announcement effects from market and sector factors.",
        },
        "novelty_gap_map": {
            "gaps": ["Private-lab funding events are rarely tested with a preregistered public-market event study."],
            "ignored_variables": ["sector beta", "overlapping earnings announcements"],
            "unresolved_questions": ["Does the effect persist after factor adjustment?"],
        },
        "method_transfer_candidates": [
            {
                "method": "factor-adjusted event study",
                "target_domain": "frontier-lab capital allocation",
                "how_to_try": "Freeze the event window and equity basket before estimating abnormal returns.",
            }
        ],
        "invention_hypotheses": [
            {
                "id": "h_event",
                "title": "Funding announcements reprice AI infrastructure",
                "claim": "A verified frontier-lab funding event raises cumulative abnormal returns in the fixed basket.",
                "evidence_ids": ["event_anthropic_funding"],
                "confidence": 0.55,
                "predicted_observation": "Positive factor-adjusted CAR in the preregistered event window.",
                "disconfirming_evidence": "CAR is indistinguishable from zero after market and sector controls.",
            }
        ],
        "experiment_blueprints": [
            {
                "experiment_id": "e_event_study",
                "tier": "smoke_test",
                "title": "Preregistered funding-event study",
                "target_hypothesis_ids": ["h_event"],
                "research_question_alignment": (
                    "Directly estimates the abnormal-return outcome named in the research question "
                    "under fixed event, basket, and factor controls."
                ),
                "dataset": "Daily adjusted closes for the fixed AI-infrastructure basket and factor returns.",
                "baseline": "Market plus semiconductor-sector factor model estimated before the event.",
                "code_plan": "Create a frozen event manifest, fetch prices, fit the baseline window, and calculate CAR.",
                "evaluation_metric": "Three-day cumulative abnormal return with a bootstrap confidence interval.",
                "compute_estimate": "CPU-only; under 30 minutes.",
                "falsification_criteria": "Reject the hypothesis if the 95% CAR interval includes zero.",
                "steps": ["Freeze event manifest", "Estimate factor model", "Calculate CAR"],
                "expected_artifacts": ["event_manifest.json", "car_results.parquet", "event_study.md"],
            }
        ],
        "implementation_architecture": {
            "build_path": ["Freeze event and basket manifests", "Run factor-adjusted event study"],
            "components": ["event registry", "price loader", "factor model", "result ledger"],
            "interfaces": ["event_manifest.json", "car_results.parquet"],
            "supports_experiment_ids": ["e_event_study"],
        },
        "personal_research_fit": {
            "why_it_matters_for_user": "Builds a reusable bridge between AI-lab strategy signals and finance research.",
            "study_path": ["event studies", "factor models"],
            "project_seed": "AI lab capital-allocation event ledger",
        },
        "failure_modes": [
            {
                "mode": "confounded event",
                "test": "Exclude windows overlapping earnings or macro announcements.",
            }
        ],
        "method_patterns": [],
        "coherence_review": {
            "status": "pass",
            "alignment_summary": "The hypothesis, experiment, and implementation all test the same event-study question.",
            "unresolved_mismatches": [],
        },
    }


def test_lane_payload_receives_accepted_prior_lane_outputs(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_quality_agent(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            **dict(kwargs["fallback"]),
            "_ai": {"status": "completed"},
            "_quality": {"status": "pass"},
        }

    monkeypatch.setattr(invention, "run_quality_checked_ai_agent", fake_quality_agent)
    prior_outputs = {
        "research_problem_reframer_agent": {
            "research_question": "Can an event study isolate the funding announcement effect?"
        }
    }

    invention._ai_lane_payload(
        topic={"id": "topic_ai_capital", "title": "AI Capital"},
        context={"signals": [], "documents": []},
        lane_id="novelty_gap_miner_agent",
        fallback={
            "topic_id": "topic_ai_capital",
            "topic_title": "AI Capital",
            "lane_id": "novelty_gap_miner_agent",
            "summary": "fallback",
            "gaps": ["gap"],
            "ignored_variables": ["variable"],
            "unresolved_questions": ["question"],
        },
        invention=_coherent_candidate(),
        accepted_prior_outputs=prior_outputs,
        artifact_dir=tmp_path,
        run_id="coherence_test",
        ai_mode="dynamic",
    )

    assert captured["evidence_pack"]["accepted_prior_outputs"] == prior_outputs
    assert "Build on the accepted prior lane outputs" in captured["task"]


def test_relation_normalizer_produces_stable_hypothesis_and_experiment_links() -> None:
    normalized = invention._normalize_invention_relations(
        "topic_ai_capital",
        _coherent_candidate(),
    )

    hypothesis_id = normalized["invention_hypotheses"][0]["id"]
    experiment_id = normalized["experiment_blueprints"][0]["id"]
    assert hypothesis_id.startswith("research_hypothesis_")
    assert experiment_id.startswith("research_experiment_")
    assert normalized["experiment_blueprints"][0]["target_hypothesis_ids"] == [hypothesis_id]
    assert normalized["experiment_blueprints"][0]["domain_execution_spec"] == {
        "status": "blocked",
        "blocker": "domain_execution_spec_not_generated",
        "hypothesis_statement": "",
        "evidence_ids": [],
        "dataset": {},
        "metric": {},
        "baseline_program": "",
        "candidate_program": "",
        "falsification_criteria": "Reject the hypothesis if the 95% CAR interval includes zero.",
    }
    assert normalized["implementation_architecture"]["supports_experiment_ids"] == [experiment_id]
    assert normalized["hypothesis_to_experiment_map"] == [
        {
            "hypothesis_id": hypothesis_id,
            "experiment_ids": [experiment_id],
        }
    ]


def test_persistence_materializes_hypotheses_and_string_method_patterns(
    tmp_path: Path,
) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    now = utc_now()
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO research_topics
              (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_ai_capital', 'AI Capital', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO research_ideas
              (id, topic_id, run_id, title, status, innovation_score,
               evidence_ids_json, idea_json, created_at, updated_at)
            VALUES ('idea_ai_capital', 'topic_ai_capital', 'run', 'Capital event study',
                    'candidate', 0.8, '["event_anthropic_funding"]', '{}', ?, ?)
            """,
            (now, now),
        )

        hypothesis_count = invention._persist_hypotheses(
            conn,
            topic_id="topic_ai_capital",
            idea_id="idea_ai_capital",
            hypotheses=[
                {
                    "id": "research_hypothesis_fixed",
                    "title": "Funding announcements reprice infrastructure",
                    "claim": "The fixed basket has positive abnormal returns.",
                    "layer": "inference",
                    "confidence": 0.62,
                    "evidence_ids": ["event_anthropic_funding", "invented_evidence"],
                }
            ],
            evidence_ids=["event_anthropic_funding"],
        )
        pattern_count = invention._persist_method_patterns(
            conn,
            topic_id="topic_ai_capital",
            patterns=[
                "Paired forced-restart evaluation with matched no-interruption runs.",
                {
                    "name": "blind_dual_verifier",
                    "description": "Separate the in-loop verifier from the sealed evaluator.",
                },
            ],
        )

        assert hypothesis_count == 1
        assert pattern_count == 2
        hypothesis = conn.execute(
            "SELECT id, evidence_ids_json, hypothesis_json FROM research_hypotheses"
        ).fetchone()
        assert hypothesis[0] == "research_hypothesis_fixed"
        assert json.loads(hypothesis[1]) == ["event_anthropic_funding"]
        assert json.loads(hypothesis[2])["evidence_ids"] == [
            "event_anthropic_funding"
        ]
        edge = conn.execute(
            """
            SELECT to_ref_type, to_ref_id, edge_type
            FROM idea_edges
            WHERE from_idea_id='idea_ai_capital'
            """
        ).fetchone()
        assert edge == (
            "research_hypothesis",
            "research_hypothesis_fixed",
            "proposes",
        )
        assert {
            row[0]
            for row in conn.execute(
                "SELECT name FROM method_patterns WHERE topic_id='topic_ai_capital'"
            ).fetchall()
        } == {
            "Paired forced-restart evaluation with matched no-interruption runs.",
            "blind_dual_verifier",
        }


def test_candidate_blockers_reject_cross_lane_question_experiment_mismatch() -> None:
    candidate = _coherent_candidate()
    candidate["experiment_blueprints"][0] = {
        **candidate["experiment_blueprints"][0],
        "target_hypothesis_ids": ["h_unrelated_verifier"],
        "research_question_alignment": "",
        "title": "Generic evidence-verifier smoke test",
    }
    candidate["implementation_architecture"]["supports_experiment_ids"] = ["missing_experiment"]

    blockers = invention._candidate_content_blockers(
        invention._normalize_invention_relations("topic_ai_capital", candidate)
    )

    assert "experiment_missing_research_question_alignment" in blockers
    assert any(item.startswith("unknown_target_hypothesis_id:") for item in blockers)
    assert any(item.startswith("unknown_architecture_experiment_id:") for item in blockers)


def test_synthesizer_consumes_all_lane_outputs_and_requires_semantic_review(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured: dict[str, Any] = {}
    candidate = _coherent_candidate()
    lane_outputs = {
        "research_problem_reframer_agent": {
            **candidate["research_problem_reframe"],
            "summary": "Keep the event-study question fixed.",
        },
        "experiment_designer_agent": {
            "summary": "Bind the event-study experiment to h_event.",
            "invention_hypotheses": candidate["invention_hypotheses"],
            "experiment_blueprints": candidate["experiment_blueprints"],
        },
    }

    def fake_quality_agent(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            **candidate,
            "_ai": {"status": "completed"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.94,
            },
        }

    monkeypatch.setattr(invention, "run_quality_checked_ai_agent", fake_quality_agent)

    result = invention._ai_synthesis_payload(
        topic={"id": "topic_ai_capital", "title": "AI Capital"},
        context={"signals": [], "documents": []},
        accepted_lane_outputs=lane_outputs,
        candidate_invention=candidate,
        artifact_dir=tmp_path,
        run_id="coherence_test",
        ai_mode="dynamic",
    )

    assert captured["agent_id"] == "research_invention_synthesizer_agent"
    assert captured["semantic_review"] is True
    assert captured["allow_dispatch"] is False
    assert "A blocked domain_execution_spec does not by itself make the research program incoherent" in captured["task"]
    assert "follow-up exploration work, not synthesis-acceptance blockers" in captured["task"]
    assert captured["evidence_pack"]["accepted_prior_outputs"] == {
        "research_problem_reframer_agent": {
            "lane_id": "research_problem_reframer_agent",
            "summary": "Keep the event-study question fixed.",
            "research_question": candidate["research_problem_reframe"]["research_question"],
        },
        "experiment_designer_agent": {
            "lane_id": "experiment_designer_agent",
            "summary": "Bind the event-study experiment to h_event.",
            "relation_outline": [
                {
                    "experiment_id": "e_event_study",
                    "target_hypothesis_ids": ["h_event"],
                    "title": "Preregistered funding-event study",
                }
            ],
        },
    }
    assert captured["evidence_pack"]["deterministic_invention"] == candidate
    assert "accepted_lane_outputs" not in captured["evidence_pack"]
    assert "candidate_invention" not in captured["evidence_pack"]
    assert "domain_execution_spec" in captured["output_contract"]["experiment_blueprints"][0]
    assert result["coherence_review"]["status"] == "pass"


def test_lane_artifact_replaces_unwritable_file_from_earlier_privileged_run(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "lane-artifact.sqlite"
    init_sqlite(db_path)
    artifact_path = (
        tmp_path
        / "analysis"
        / "topic_ai_capital.research_problem_reframer_agent.research-invention.json"
    )
    artifact_path.parent.mkdir()
    artifact_path.write_text('{"stale": true}\n', encoding="utf-8")
    artifact_path.chmod(0o444)

    with sqlite3.connect(db_path) as conn:
        invention._write_lane_artifact(
            conn,
            run_id="coherence_pipeline",
            artifact_dir=tmp_path,
            analysis_run_id="analysis_run",
            topic_id="topic_ai_capital",
            lane_id="research_problem_reframer_agent",
            payload={"status": "fresh"},
        )

    assert json.loads(artifact_path.read_text(encoding="utf-8")) == {"status": "fresh"}


def test_dynamic_pipeline_persists_only_the_coherent_synthesis(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls: list[str] = []
    synthesis = _coherent_candidate()

    def fake_quality_agent(**kwargs: Any) -> dict[str, Any]:
        agent_id = str(kwargs["agent_id"])
        calls.append(agent_id)
        payload = synthesis if agent_id == invention.RESEARCH_INVENTION_SYNTHESIS_AGENT else dict(kwargs["fallback"])
        return {
            **payload,
            "_ai": {"status": "completed", "provider": "fixture", "model": "fixture-high"},
            "_quality": {
                "status": "pass",
                "semantic_status": "pass",
                "semantic_score": 0.94,
            },
        }

    monkeypatch.setattr(invention, "run_quality_checked_ai_agent", fake_quality_agent)
    db_path = tmp_path / "coherence.sqlite"
    init_sqlite(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        now = utc_now()
        conn.execute(
            """
            INSERT INTO research_topics
              (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES (?, ?, 'active', 'p0', '{}', ?, ?)
            """,
            ("topic_ai_capital", "AI Capital", now, now),
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, strength, layer, privacy_level,
               observed_at, raw_json)
            VALUES (?, ?, 'normalized_event', ?, 0.9, 'fact', 'public', ?, '{}')
            """,
            ("te_ai_capital", "topic_ai_capital", "event_anthropic_funding", now),
        )
        conn.commit()

        result = invention.run_research_invention(
            conn,
            run_id="coherence_pipeline",
            artifact_dir=tmp_path,
            topic_ids=("topic_ai_capital",),
            ai_mode="dynamic",
        )
        row = conn.execute(
            "SELECT idea_json FROM research_ideas WHERE topic_id='topic_ai_capital'"
        ).fetchone()

    assert invention.RESEARCH_INVENTION_SYNTHESIS_AGENT in calls
    assert result["accepted_topic_count"] == 1
    assert row is not None
    idea = json.loads(row["idea_json"])
    assert idea["coherence_review"]["status"] == "pass"
    assert idea["experiment_blueprints"][0]["target_hypothesis_ids"] == [
        idea["invention_hypotheses"][0]["id"]
    ]
